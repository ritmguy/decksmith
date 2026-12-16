"""setup.sh and the helper it asks what is already done.

The script is the first thing a stranger runs, and its failures are the quiet
kind: a step skipped because a half-finished one looked done, a .env edited
behind someone's back, a message about Docker that names the wrong problem.
The first scripted install (2026-12-16) found one that had shipped: no command
ever fetched the creature types, so on every clone the rule pass refused.

Functions are called by sourcing the script; nothing here builds an image,
starts a container or reaches the network.
"""
import importlib.util
import os
import re
import shutil
import sqlite3
import stat
import subprocess
from pathlib import Path

import pytest

from decksmith import db

ROOT = Path(__file__).resolve().parent.parent
SETUP = ROOT / "setup.sh"
CODE = "\n".join(ln for ln in SETUP.read_text().splitlines()
                 if not ln.lstrip().startswith("#"))

_spec = importlib.util.spec_from_file_location("setup_state", ROOT / "scripts" / "setup_state.py")
setup_state = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(setup_state)


def _bash(cwd, script, path=None, **env):
    """Source setup.sh in `cwd`, then run `script`."""
    full = {"PATH": path or os.environ["PATH"], "HOME": str(cwd), **env}
    return subprocess.run(["bash", "-c", f"source {SETUP}\n{script}"], cwd=cwd, env=full,
                          capture_output=True, text=True, stdin=subprocess.DEVNULL)


# ------------------------------------------------------------- setup_state

@pytest.fixture
def corpus(tmp_path):
    p = tmp_path / "corpus.sqlite"
    conn = sqlite3.connect(p)
    db.init_schema(conn)
    db.apply_migrations(conn)
    conn.execute("INSERT INTO card (oracle_id, name) VALUES ('a', 'A')")
    conn.commit()
    return p, conn


def _log(conn, source, status, bulk=None):
    conn.execute("INSERT INTO ingest_log (source, bulk_type, status) VALUES (?,?,?)",
                 (source, bulk, status))
    conn.commit()


def test_nothing_is_done_before_there_is_a_corpus(tmp_path):
    assert setup_state.corpus_steps(tmp_path / "none.sqlite") == []
    assert setup_state.account_steps(tmp_path / "users") == []
    (tmp_path / "empty.sqlite").touch()
    assert setup_state.corpus_steps(tmp_path / "empty.sqlite") == []


def test_a_step_is_done_only_if_its_latest_run_worked(corpus):
    """`ingest oracle` logs ok for the cards and then failed when the rule pass
    refuses. Counting any `ok` would skip it on the re-run, for good."""
    path, conn = corpus
    _log(conn, "oracle", "ok")
    assert setup_state.corpus_steps(path) == ["oracle"]
    _log(conn, "oracle", "failed")
    assert setup_state.corpus_steps(path) == []
    _log(conn, "oracle", "ok")
    assert setup_state.corpus_steps(path) == ["oracle"]


def test_each_month_of_the_field_is_its_own_step(corpus):
    path, conn = corpus
    _log(conn, "metagame:modern", "ok", "2026-11")
    _log(conn, "metagame:modern", "failed", "2026-12")
    assert setup_state.corpus_steps(path) == ["modern:2026-11"]


def test_rule_rows_are_not_the_role_snapshot(corpus):
    """`ingest oracle` writes rule rows itself, so they can't stand for the
    snapshot: with them alone, a deck has no ramp or removal counts."""
    path, conn = corpus
    add = "INSERT INTO card_predicate (oracle_id, predicate, role, source, version) VALUES "
    conn.execute(add + "('a', 'extra_turn', 'is', 'rule:v1', 1)")
    conn.commit()
    assert "roles" not in setup_state.corpus_steps(path)
    conn.execute(add + "('a', 'ramp', 'is', 'llm:x', 18)")
    conn.commit()
    assert "roles" in setup_state.corpus_steps(path)


def test_an_account_without_a_password_is_not_finished(tmp_path):
    for name, meta in (("sam", {"password_hash": "x", "admin": "1"}), ("kit", {})):
        c = sqlite3.connect(tmp_path / f"{name}.sqlite")
        c.execute("CREATE TABLE user_meta (key TEXT, value TEXT)")
        c.executemany("INSERT INTO user_meta VALUES (?,?)", meta.items())
        c.commit()
    assert setup_state.account_steps(tmp_path) == ["file:kit", "user:sam", "admin:sam"]


def test_every_step_in_the_script_is_one_the_helper_can_report():
    """A word only one side knows is a step that runs again every time."""
    words = set(re.findall(r"^\s*(?:step|optional)\s+([a-z-]+)\s", CODE, re.M))
    assert {"oracle", "combos", "brackets", "historic"} <= words, "the pattern stopped matching"
    assert words <= set(setup_state.LOGGED.values()) | {"roles", "brackets"}
    for fmt in ("modern", "standard"):
        assert f"load_field {fmt}" in CODE
        assert f"classify:{fmt}" in setup_state.LOGGED.values()


# -------------------------------------------------------------- the script

def test_it_parses_and_stays_within_the_bash_that_macos_ships():
    assert subprocess.run(["bash", "-n", SETUP]).returncode == 0
    for newer in (r"declare -A", r"\bmapfile\b", r"\breadarray\b", r"\$\{\w+,,", r"\$\{\w+\^\^"):
        assert not re.search(newer, CODE), f"{newer} needs bash 4"


def test_it_installs_everything_a_clean_deploy_needs():
    for cmd in ("ingest oracle", "ingest printings", "ingest precons", "ingest combos",
                "annotations import", "seed_brackets.py", "seed-scan-assets.sh"):
        assert cmd in CODE, f"setup.sh never runs {cmd}"


@pytest.fixture
def checkout(tmp_path):
    shutil.copy(ROOT / ".env.example", tmp_path / ".env.example")
    return tmp_path


def _settings(path):
    return dict(ln.split("=", 1) for ln in path.read_text().splitlines()
                if ln and not ln.startswith("#"))


def test_write_env_fills_in_the_answers_and_nothing_else(checkout):
    r = _bash(checkout, "BIND=0.0.0.0 PORT=9000 API_KEY=sk-ant-x_1; write_env")
    assert r.returncode == 0, r.stderr
    env = checkout / ".env"
    got = _settings(env)
    assert (got["DECKSMITH_BIND"], got["DECKSMITH_PORT"]) == ("0.0.0.0", "9000")
    assert got["ANTHROPIC_API_KEY"] == "sk-ant-x_1"
    assert "COMPOSE_PROFILES" not in got and "DECKSMITH_DOMAIN" not in got
    assert stat.S_IMODE(env.stat().st_mode) == 0o600, "it holds the API key"
    assert not (checkout / ".env.new").exists()
    before, after = ((checkout / ".env.example").read_text().splitlines(),
                     env.read_text().splitlines())
    changed = {b.split("=")[0] for b, a in zip(before, after, strict=True) if a != b}
    assert changed <= {"DECKSMITH_BIND", "DECKSMITH_PORT", "DECKSMITH_UID", "DECKSMITH_GID",
                       "ANTHROPIC_API_KEY"}


def test_a_domain_turns_the_https_service_on_and_keeps_http_private(checkout):
    assert _bash(checkout, "DOMAIN=decks.example.com; write_env").returncode == 0
    got = _settings(checkout / ".env")
    assert got["COMPOSE_PROFILES"] == "https"
    assert got["DECKSMITH_DOMAIN"] == "decks.example.com"
    assert got["DECKSMITH_BIND"] == "127.0.0.1"


def _tailscale(tmp_path, status):
    """A stub that records what it was asked to serve."""
    stub = tmp_path / "bin" / "tailscale"
    stub.parent.mkdir(exist_ok=True)
    stub.write_text(f"""#!/bin/sh
if [ "$1 $2" = "serve status" ]; then cat <<'S'
{status}
S
else echo "$@" >> "{tmp_path}/served"; fi
""")
    stub.chmod(0o755)
    return f"{stub.parent}:{os.environ['PATH']}"


SERVING = """https://box.example.ts.net (tailnet only)
|-- / proxy http://127.0.0.1:{port}
"""


@pytest.mark.parametrize("status,served,says", [
    ("No serve config", "serve --bg 8811\n", "Sharing"),
    (SERVING.format(port=8811), None, "Open https://box.example.ts.net from"),
    (SERVING.format(port=3000), None, "left it alone"),
])
def test_the_tailnet_answer_survives_a_run_that_stopped(checkout, status, served, says):
    """Sharing comes last, after downloads that can fail. A second run finds a
    .env and asks nothing, so the choice has to be read back from there."""
    assert _bash(checkout, "SHARE=tailnet; write_env").returncode == 0
    r = _bash(checkout, "configure; share_on_tailnet; finish", path=_tailscale(checkout, status))
    assert r.returncode == 0, r.stderr
    assert says in r.stdout
    log = checkout / "served"
    assert (log.read_text() if log.exists() else None) == served


def test_nothing_is_shared_unless_it_was_chosen(checkout):
    assert _bash(checkout, "write_env").returncode == 0
    assert "DECKSMITH_SHARE" not in (checkout / ".env").read_text()
    r = _bash(checkout, "share_on_tailnet; finish", path=_tailscale(checkout, "No serve config"))
    assert r.returncode == 0 and "Open http://localhost:8811" in r.stdout
    assert not (checkout / "served").exists()


def test_an_existing_env_is_never_touched(checkout):
    env = checkout / ".env"
    env.write_text("DECKSMITH_PORT=1234\n# mine\n")
    r = _bash(checkout, "configure; setting DECKSMITH_PORT 8811")
    assert r.returncode == 0 and r.stdout.endswith("1234")
    assert env.read_text() == "DECKSMITH_PORT=1234\n# mine\n"


def test_without_a_terminal_it_asks_for_an_env_instead_of_guessing(checkout):
    r = _bash(checkout, "configure")
    assert r.returncode == 1 and ".env.example" in r.stderr
    assert not (checkout / ".env").exists()


@pytest.mark.parametrize("today,want", [
    ("2026 12", ["2026 10", "2026 11", "2026 12"]),
    ("2027 01", ["2026 11", "2026 12", "2027 01"]),
    ("2026 09", ["2026 07", "2026 08", "2026 09"]),      # 08 and 09 are not octal
])
def test_the_last_three_months_cross_a_new_year(tmp_path, today, want):
    y, m = today.split()
    r = _bash(tmp_path, f'date() {{ if [ "$1" = +%Y ]; then echo {y}; else echo {m}; fi; }}\nmonths')
    assert r.stdout.splitlines() == want, r.stderr


# What the checks say about Docker. Each message is the only help a person
# gets, so each failure must name its own cause.
DOCKER = {
    "not running": ('echo "Cannot connect to the Docker daemon" >&2; exit 1', "isn't running"),
    "no permission": ('echo "permission denied while trying to connect" >&2; exit 1',
                      "isn't allowed to use it"),
    "no compose": ('[ "$1" = version ] && echo 29.0 || exit 1', "Compose plugin is missing"),
}


@pytest.mark.parametrize("case", DOCKER)
def test_each_docker_problem_is_named(tmp_path, case):
    body, says = DOCKER[case]
    stub = tmp_path / "bin" / "docker"
    stub.parent.mkdir()
    stub.write_text(f"#!/bin/sh\n{body}\n")
    stub.chmod(0o755)
    r = _bash(tmp_path, 'check_docker; echo "problems=$PROBLEMS"',
              path=f"{stub.parent}:{os.environ['PATH']}")
    assert says in r.stdout and "problems=1" in r.stdout, r.stdout + r.stderr


def test_a_failed_check_stops_before_anything_changes(checkout):
    """No Docker at all: exit 1, say where to get it, leave no file behind."""
    tools = checkout / "bin"
    tools.mkdir()
    for t in ("bash", "uname", "df", "du", "awk", "sed", "tail", "grep", "id", "dirname", "tr"):
        (tools / t).symlink_to(shutil.which(t))
    (tools / "curl").symlink_to(shutil.which("true"))
    shutil.copy(SETUP, checkout / "setup.sh")
    before = sorted(p.name for p in checkout.iterdir())
    r = subprocess.run([tools / "bash", "setup.sh"], cwd=checkout, env={"PATH": str(tools)},
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 1
    assert "Docker isn't installed" in r.stdout and "docs.docker.com" in r.stdout
    assert "Nothing was changed" in r.stderr
    assert sorted(p.name for p in checkout.iterdir()) == before
