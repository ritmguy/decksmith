"""`scripts/seed_brackets.py` is the only writer of `bracket_rule`.

No migration and no ingest fills that table, so a fresh install that cannot
run this script detects every Commander deck against no rules at all. Until
2026-12-10 it opened the corpus through `db.connect()`, which needs a member:
on an install where the corpus exists before the first account it exited
"no users yet", and with two members it refused to guess between them.
Found by running the install guide against an empty database.
"""
import os
import subprocess
import sys
from pathlib import Path

from decksmith import db

ROOT = Path(__file__).resolve().parent.parent

# The script WRITES the corpus. conftest points DECKSMITH_DB_DIR at a throwaway
# copy; refuse to run against anything else.
assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")


def _seed(users_dir: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "DECKSMITH_USERS": str(users_dir)}
    env.pop("DECKSMITH_USER", None)
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "seed_brackets.py")],
                          env=env, capture_output=True, text=True, timeout=60)


def test_seeds_with_no_member_at_all(tmp_path):
    r = _seed(tmp_path)
    assert r.returncode == 0, r.stderr
    assert "seeded 5 brackets, 25 rules" in r.stdout


def test_seeds_with_two_members(tmp_path):
    for name in ("a", "b"):
        (tmp_path / f"{name}.sqlite").touch()
    r = _seed(tmp_path)
    assert r.returncode == 0, r.stderr


def test_the_rules_land_in_the_corpus(tmp_path):
    assert _seed(tmp_path).returncode == 0
    conn = db.connect_corpus()
    n = conn.execute("SELECT COUNT(*) FROM bracket_rule "
                     "WHERE source_rev = 'brackets-beta-2025'").fetchone()[0]
    assert n == 25
