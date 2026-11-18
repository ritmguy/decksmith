"""Accounts: passwords, sessions, and who is an admin. Standard library only.

Decided with Chris 2026-09-15 (`plans/multi-user.md`). The web had tenancy but
no identity -- `?user=` said whose decks to show and nothing said who was
asking -- and the app is reachable from the LAN as well as the tailnet, so
"reaching it is the login" stopped being true the day a second person joined.

**There is still no registry.** Everything an account needs lives in that
person's own `user_meta`: `password_hash`, `admin`, `session_epoch`. The file
is still the account, so `rm` still removes a person entirely and `cp` still
backs one up whole (D7).

**Sessions are stateless.** A cookie carries `name|epoch|issued` and an HMAC
over it. There is no session table to go stale, and signing someone out of
every device is bumping their `session_epoch`, which `set_password` does (D9).

Engine-side on purpose: `web/app.py` maps `AuthError.kind` to a status code,
and nothing here knows HTTP exists.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
import time

from . import db

MIN_PASSWORD = 8
SESSION_SECONDS = 180 * 86400

# scrypt at n=2^14, r=8, p=1 -- the parameters are written INTO the stored
# hash, so raising them later needs no migration: old hashes still verify under
# the parameters they were made with.
_N, _R, _P = 2 ** 14, 8, 1

# One message for an unknown name AND a wrong password. Which of the two was
# wrong is information a stranger at the login box should not get.
DENIED = "wrong name or password"

_clock = time.time            # patched by tests


class AuthError(Exception):
    """`kind` is one of: invalid, taken, denied, throttled."""

    def __init__(self, kind: str, message: str, retry_after: int = 0):
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after


# ------------------------------------------------------------------ passwords

def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str | None) -> bool:
    """False for anything unparseable, never an exception: a damaged hash is a
    failed login, not a 500 at the login box."""
    try:
        scheme, n, r, p, salt, digest = (stored or "").split("$")
        if scheme != "scrypt":
            return False
        want = _unb64(digest)
        got = hashlib.scrypt(password.encode(), salt=_unb64(salt),
                             n=int(n), r=int(r), p=int(p), dklen=len(want))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, want)


# A real hash of nothing anyone can type, verified against when the name does
# not exist -- so an unknown name costs the same ~50ms as a wrong password and
# the timing does not say which names are real.
_DUMMY = hash_password(secrets.token_hex(16))


# ------------------------------------------------------------------ user_meta

def _meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM user_meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def _set_meta(conn: sqlite3.Connection, key: str, value: str | None) -> None:
    if value is None:
        conn.execute("DELETE FROM user_meta WHERE key=?", (key,))
    else:
        conn.execute("INSERT OR REPLACE INTO user_meta (key, value) VALUES (?, ?)",
                     (key, value))
    conn.commit()


def has_password(conn: sqlite3.Connection) -> bool:
    return bool(_meta(conn, "password_hash"))


def is_admin(conn: sqlite3.Connection) -> bool:
    return _meta(conn, "admin") == "1"


def set_admin(conn: sqlite3.Connection, on: bool = True) -> None:
    """CLI only (D17). There is deliberately no web path to becoming admin."""
    _set_meta(conn, "admin", "1" if on else None)


def epoch(conn: sqlite3.Connection) -> int:
    return int(_meta(conn, "session_epoch") or 0)


def set_password(conn: sqlite3.Connection, password: str) -> int:
    """Store a new password and sign out every existing session. Returns the
    new epoch, which a fresh cookie for the device that asked must carry."""
    if len(password or "") < MIN_PASSWORD:
        raise AuthError("invalid", f"a password needs at least {MIN_PASSWORD} characters")
    new = epoch(conn) + 1
    conn.execute("INSERT OR REPLACE INTO user_meta (key, value) VALUES "
                 "('password_hash', ?), ('session_epoch', ?)",
                 (hash_password(password), str(new)))
    conn.commit()
    return new


def _open(name: str) -> sqlite3.Connection | None:
    """A user's file on its own, no corpus, no migration -- all an auth check
    reads is `user_meta`, and `db.connect` would ATTACH 600MB and run
    `_migrate_user` on every request just to read one row."""
    try:
        path = db.user_path(name)
    except SystemExit:
        return None
    if not path.exists():
        return None
    return sqlite3.connect(path)


# ------------------------------------------------------------------- sessions

_KEY: bytes | None = None
_KEY_LOCK = threading.Lock()


def _key() -> bytes:
    """`DECKSMITH_SESSION_KEY` if set, else a key generated ONCE into the data
    directory. Not generated per process: every deploy would sign the whole pod
    out, and Chris deploys after every change."""
    global _KEY
    with _KEY_LOCK:
        if _KEY is not None:
            return _KEY
        env = os.environ.get("DECKSMITH_SESSION_KEY")
        if env:
            _KEY = env.encode()
            return _KEY
        path = db.DB_DIR / "session.key"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            _KEY = path.read_bytes().strip()
        else:
            made = secrets.token_hex(32).encode()
            with os.fdopen(fd, "wb") as f:
                f.write(made)
            _KEY = made
        return _KEY


def _sign(payload: bytes) -> str:
    return _b64(hmac.new(_key(), payload, hashlib.sha256).digest())


def issue(name: str, session_epoch: int) -> str:
    payload = f"{name}|{session_epoch}|{int(_clock())}".encode()
    return f"{_b64(payload)}.{_sign(payload)}"


def read(token: str | None) -> tuple[str, int] | None:
    """(name, epoch) for a genuine, unexpired token; None for anything else."""
    try:
        body, sig = (token or "").split(".")
        payload = _unb64(body)
    except ValueError:
        return None
    # Bytes, not str: `compare_digest` RAISES on a non-ASCII str, and a
    # cookie is whatever the client sent -- that would be a 500, not a 401.
    if not hmac.compare_digest(_sign(payload).encode(), sig.encode()):
        return None
    try:
        name, ep, issued = payload.decode().split("|")
        ep, issued = int(ep), int(issued)
    except ValueError:
        return None
    now = _clock()
    if issued > now + 300 or now - issued > SESSION_SECONDS:
        return None
    return name, ep


def current_user(token: str | None) -> str | None:
    """Who a cookie belongs to, or None.

    The signature alone is not enough: the file must still exist (`rm` removed
    that person) and the epoch must still match (a password change signs every
    other device out)."""
    got = read(token)
    if not got:
        return None
    name, ep = got
    conn = _open(name)
    if conn is None:
        return None
    try:
        return name if epoch(conn) == ep else None
    finally:
        conn.close()


# -------------------------------------------------------------------- throttle
#
# In process memory, per name (D12): 5 failures, then 30s, doubling, capped at
# an hour. Lost on deploy, which is fine for a pod -- scrypt already costs ~50ms
# a try, so this is against a patient guesser, not a flood.
_FAILS: dict[str, tuple[int, float]] = {}
_FAILS_LOCK = threading.Lock()
FREE_TRIES = 5


def _throttled(name: str) -> int:
    with _FAILS_LOCK:
        _, until = _FAILS.get(name, (0, 0.0))
    left = int(until - _clock() + 0.999)
    return left if left > 0 else 0


def _failed(name: str) -> None:
    with _FAILS_LOCK:
        count, _ = _FAILS.get(name, (0, 0.0))
        count += 1
        until = 0.0
        if count >= FREE_TRIES:
            until = _clock() + min(30 * 2 ** (count - FREE_TRIES), 3600)
        _FAILS[name] = (count, until)


def _succeeded(name: str) -> None:
    with _FAILS_LOCK:
        _FAILS.pop(name, None)


# ------------------------------------------------------------ signup / login

def normalise(name: str | None) -> str:
    """Lowercased BEFORE the check, so "Mike" collides with "mike" instead of
    becoming a second person (D11)."""
    return (name or "").strip().lower()


_SIGNUP_OPEN = {"open", "on", "true", "yes", "1"}


def signup_open() -> bool:
    """Whether a stranger can make an account from the sign-in page.

    Open was D3 (2026-09-15): "reaching the network is the gate". That gate is
    wider than the pod, because the port answers on the LAN as well as the
    tailnet. Chris closed it 2026-11-18, before the first non-technical
    member, having made that member's account from the shell the day before.
    Closed unless `DECKSMITH_SIGNUP` says open, so a missing or mistyped value
    fails safe. `off`, `false`, `closed` and a typo all read as closed.
    The operator's `decksmith user add` never came through here and is
    unaffected. Read per request, so a restart is the only step to change it.
    """
    return (os.environ.get("DECKSMITH_SIGNUP") or "").strip().lower() in _SIGNUP_OPEN


def signup(name: str, password: str) -> tuple[str, int]:
    """Create an account. Returns (name, epoch) for the first session."""
    name = normalise(name)
    if not db.USER_NAME.fullmatch(name):
        raise AuthError("invalid", "a name is lowercase letters, digits, - or _ "
                                   "(at most 32, starting with a letter or digit)")
    if len(password or "") < MIN_PASSWORD:
        raise AuthError("invalid", f"a password needs at least {MIN_PASSWORD} characters")
    try:
        db.create_user(name)
    except SystemExit:
        raise AuthError("taken", f"the name {name} is taken") from None
    conn = _open(name)
    try:
        return name, set_password(conn, password)
    finally:
        conn.close()


def login(name: str, password: str) -> tuple[str, int, bool]:
    """(name, epoch, admin) for a correct password; AuthError otherwise.

    A passwordless account cannot sign in (D18). Never "the first login claims
    it": `chris` predates passwords, and that rule would hand his decks to
    whoever typed his name first."""
    name = normalise(name)
    wait = _throttled(name)
    if wait:
        # No number in the message: `retry_after` carries it, and the page says
        # "try again in Ns" from that -- a number here printed it twice.
        raise AuthError("throttled", "too many tries", retry_after=wait)
    conn = _open(name)
    if conn is None:
        verify_password(password or "", _DUMMY)
        _failed(name)
        raise AuthError("denied", DENIED)
    try:
        if not verify_password(password or "", _meta(conn, "password_hash")):
            if not has_password(conn):
                verify_password(password or "", _DUMMY)
            _failed(name)
            raise AuthError("denied", DENIED)
        _succeeded(name)
        return name, epoch(conn), is_admin(conn)
    finally:
        conn.close()


def change_password(name: str, current: str, new: str) -> tuple[int, bool]:
    """(new epoch, admin). The CURRENT password is checked through `login`, so
    a stolen session guessing at it is throttled like anyone at the login box.
    The new one is checked first, so a too-short attempt costs no try."""
    if len(new or "") < MIN_PASSWORD:
        raise AuthError("invalid", f"a password needs at least {MIN_PASSWORD} characters")
    _, _, is_admin_ = login(name, current)
    conn = _open(name)
    if conn is None:
        raise AuthError("denied", DENIED)
    try:
        return set_password(conn, new), is_admin_
    finally:
        conn.close()


def admin(name: str) -> bool:
    conn = _open(name)
    if conn is None:
        return False
    try:
        return is_admin(conn)
    finally:
        conn.close()
