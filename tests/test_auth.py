"""Accounts: the properties `plans/multi-user.md` decided, each one tested.

Every test points `db.USERS_DIR` at its own empty directory, so the copied
real users never take part and nothing here can sign anyone in as `chris`.
"""
import os
import sqlite3
import stat
import subprocess
import sys

import pytest

from decksmith import auth, db, usage

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")


@pytest.fixture(autouse=True)
def pod(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "USERS_DIR", tmp_path / "users")
    auth._FAILS.clear()
    yield tmp_path
    auth._FAILS.clear()


# ------------------------------------------------------------------ passwords

def test_a_password_verifies_and_a_wrong_one_does_not():
    h = auth.hash_password("correct horse")
    assert h.startswith("scrypt$16384$8$1$")
    assert auth.verify_password("correct horse", h)
    assert not auth.verify_password("correct horsE", h)
    assert h != auth.hash_password("correct horse"), "salts must differ"


@pytest.mark.parametrize("stored", [None, "", "plain", "scrypt$x$y$z$a$b", "md5$1$2$3$4$5"])
def test_a_damaged_hash_is_a_failed_login_not_an_exception(stored):
    assert auth.verify_password("anything", stored) is False


# -------------------------------------------------------------------- signup

def test_signup_lowercases_so_a_capital_cannot_make_a_second_person():
    name, ep = auth.signup("  Mike ", "hunter2hunter2")
    assert (name, ep) == ("mike", 1)
    assert db.user_path("mike").exists()
    with pytest.raises(auth.AuthError) as e:
        auth.signup("MIKE", "anotherpassword")
    assert e.value.kind == "taken"


@pytest.mark.parametrize("name,password", [
    ("../corpus", "longenough"), ("a b", "longenough"), ("", "longenough"),
    ("-lead", "longenough"), ("x" * 33, "longenough"), ("fine", "short"),
])
def test_signup_refuses_bad_names_and_short_passwords(name, password):
    with pytest.raises(auth.AuthError) as e:
        auth.signup(name, password)
    assert e.value.kind == "invalid"
    assert db.users() == []


def test_a_new_member_is_not_an_admin():
    auth.signup("sam", "longenough")
    assert auth.login("sam", "longenough") == ("sam", 1, False)


# --------------------------------------------------------------------- login

def test_login_says_the_same_thing_for_a_wrong_password_and_a_stranger():
    auth.signup("sam", "longenough")
    msgs = set()
    for name, pw in (("sam", "wrongwrong"), ("nobody", "longenough")):
        with pytest.raises(auth.AuthError) as e:
            auth.login(name, pw)
        assert e.value.kind == "denied"
        msgs.add(str(e.value))
    assert msgs == {auth.DENIED}


def test_a_passwordless_account_cannot_be_claimed_by_the_first_login():
    """`chris` predates passwords. The first person to type his name must not
    become him (D18)."""
    db.create_user("chris")
    for pw in ("", "anything-at-all"):
        with pytest.raises(auth.AuthError) as e:
            auth.login("chris", pw)
        assert e.value.kind == "denied"
    assert not auth.has_password(db.connect("chris"))


def test_five_failures_lock_the_name_and_the_lock_doubles(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(auth, "_clock", lambda: now[0])
    auth.signup("sam", "longenough")
    for _ in range(auth.FREE_TRIES):
        with pytest.raises(auth.AuthError):
            auth.login("sam", "wrongwrong")
    with pytest.raises(auth.AuthError) as e:
        auth.login("sam", "longenough")                # right password, still locked
    assert e.value.kind == "throttled" and e.value.retry_after == 30

    now[0] += 31
    with pytest.raises(auth.AuthError):
        auth.login("sam", "wrongwrong")                # sixth failure
    with pytest.raises(auth.AuthError) as e:
        auth.login("sam", "longenough")
    assert e.value.retry_after == 60

    now[0] += 61
    assert auth.login("sam", "longenough")[0] == "sam"
    assert "sam" not in auth._FAILS, "a success must reset the count"


# ------------------------------------------------------------------ sessions

def test_a_session_round_trips_and_a_tampered_one_does_not():
    name, ep = auth.signup("sam", "longenough")
    token = auth.issue(name, ep)
    assert auth.current_user(token) == "sam"
    body, sig = token.split(".")
    forged = auth._b64(b"chris|1|" + str(int(auth._clock())).encode())
    for bad in (None, "", "garbage", f"{forged}.{sig}", f"{body}.{sig[:-2]}xx",
                token + "."):
        assert auth.current_user(bad) is None, bad


def test_a_session_expires(monkeypatch):
    name, ep = auth.signup("sam", "longenough")
    token = auth.issue(name, ep)
    real = auth._clock()
    monkeypatch.setattr(auth, "_clock", lambda: real + auth.SESSION_SECONDS + 1)
    assert auth.current_user(token) is None


def test_changing_a_password_signs_out_every_other_device():
    name, ep = auth.signup("sam", "longenough")
    laptop = auth.issue(name, ep)
    new_ep = auth.set_password(db.connect("sam"), "newpassword")
    assert auth.current_user(laptop) is None
    assert auth.current_user(auth.issue(name, new_ep)) == "sam"


def test_removing_the_file_removes_the_person():
    """The file is the account (D7): `rm` must end every session too."""
    name, ep = auth.signup("sam", "longenough")
    token = auth.issue(name, ep)
    for p in db.USERS_DIR.glob("sam.sqlite*"):
        p.unlink()
    assert auth.current_user(token) is None


def test_the_key_is_made_once_private_and_survives_a_restart(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_DIR", tmp_path)
    monkeypatch.delenv("DECKSMITH_SESSION_KEY", raising=False)
    monkeypatch.setattr(auth, "_KEY", None)
    first = auth._key()
    path = tmp_path / "session.key"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    monkeypatch.setattr(auth, "_KEY", None)          # a new process
    assert auth._key() == first
    monkeypatch.setattr(auth, "_KEY", None)
    monkeypatch.setenv("DECKSMITH_SESSION_KEY", "from-doppler")
    assert auth._key() == b"from-doppler"


# --------------------------------------------------------------------- admin

def test_admin_is_set_and_cleared_on_the_file():
    auth.signup("chris", "longenough")
    conn = db.connect("chris")
    auth.set_admin(conn)
    assert auth.admin("chris") and auth.login("chris", "longenough")[2] is True
    auth.set_admin(conn, False)
    assert not auth.admin("chris")
    assert not auth.admin("../corpus") and not auth.admin("nobody")


# --------------------------------------------------------------------- usage

def test_usage_is_summed_per_member_and_a_quiet_member_is_zero_not_missing():
    auth.signup("chris", "longenough")
    auth.signup("sam", "longenough")
    usage.record(db.connect("chris"), "build", [
        {"provider": "anthropic", "model": "claude-opus-5", "input_tokens": 1000,
         "output_tokens": 200, "cache_read": 50, "cache_write": 5},
        {"provider": "anthropic", "model": "claude-opus-5", "input_tokens": 10,
         "output_tokens": 2}])
    usage.record(db.connect("chris"), "ask", [{"input_tokens": 1}])
    got = {m["user"]: m for m in usage.summary()}
    assert got["chris"]["calls"] == 3
    assert got["chris"]["input_tokens"] == 1011 and got["chris"]["output_tokens"] == 202
    assert got["chris"]["cache_read"] == 50 and got["chris"]["cache_write"] == 5
    assert got["chris"]["routes"] == {"ask": 1, "build": 2}
    assert got["sam"]["calls"] == 0 and got["sam"]["last_at"] is None


def test_summary_reads_an_unmigrated_file_without_migrating_it():
    """A member not seen since llm_usage existed has no table. The admin page
    reads their file read-only, so it reports zero and changes nothing."""
    auth.signup("old", "longenough")
    raw = sqlite3.connect(db.user_path("old"))
    raw.execute("DROP TABLE llm_usage")
    raw.commit()
    assert usage.summary()[0]["calls"] == 0
    assert not raw.execute("SELECT 1 FROM sqlite_master WHERE name='llm_usage'").fetchone()


# ----------------------------------------------------------------------- CLI

def test_cli_sets_a_password_from_a_pipe_and_marks_admin(pod):
    env = {**os.environ, "DECKSMITH_USERS": str(db.USERS_DIR)}
    db.create_user("chris")

    def run(*args, stdin=""):
        return subprocess.run([sys.executable, "-m", "decksmith", "user", *args],
                              input=stdin, capture_output=True, text=True, env=env,
                              cwd=db.ROOT)

    listed = run("list")
    assert "NO PASSWORD" in listed.stdout, listed.stdout + listed.stderr
    assert "not changed" in run("passwd", "chris", stdin="short\n").stdout
    assert "password set" in run("passwd", "chris", stdin="longenough\n").stdout
    assert "now an admin" in run("admin", "chris").stdout
    assert auth.login("chris", "longenough") == ("chris", 1, True)
    assert "[admin]" in run("list").stdout
