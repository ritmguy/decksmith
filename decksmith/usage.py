"""What each member has spent on the model, in tokens.

Decided 2026-09-15 (`plans/multi-user.md` D4, D5, D16): no cap, but every call
is logged, so a cap -- if one is ever wanted -- is set from measured numbers
rather than a guess. Rows live in the member's OWN file, next to the decks the
calls were about.

`summary()` is the one place in the app that opens every member's file. It
reads `llm_usage` and nothing else; the admin page is an exception to "decks
are private" for usage, never for decks.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from . import db

FIELDS = ("input_tokens", "output_tokens", "cache_read", "cache_write")


def record(conn: sqlite3.Connection, route: str, rows: list[dict],
           ok: bool = True) -> int:
    """One row per model call. `rows` is a provider's `usage` list.

    Takes the connection rather than a name: the SSE routes must open theirs
    INSIDE the generator (guardrail 10), and this cannot see which thread it is
    on."""
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for r in rows:
        conn.execute(
            """INSERT INTO llm_usage (at, route, provider, model, input_tokens,
                   output_tokens, cache_read, cache_write, ok)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (at, route, r.get("provider"), r.get("model"),
             *(int(r.get(f) or 0) for f in FIELDS), 1 if ok else 0))
    conn.commit()
    return len(rows)


def _member(name: str) -> dict:
    out = {"user": name, "calls": 0, **{f: 0 for f in FIELDS},
           "last_at": None, "routes": {}}
    path = db.user_path(name)
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        # A member whose file has not been opened since llm_usage existed has
        # no table yet (`_migrate_user` creates it on connect). That is zero
        # usage, not an error -- and this read-only view must not migrate it.
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='llm_usage'"
                            ).fetchone():
            return out
        row = conn.execute(
            f"""SELECT COUNT(*), {', '.join(f'COALESCE(SUM({f}), 0)' for f in FIELDS)},
                       MAX(at) FROM llm_usage""").fetchone()
        out["calls"] = row[0]
        for i, f in enumerate(FIELDS, 1):
            out[f] = row[i]
        out["last_at"] = row[-1]
        out["routes"] = {route: n for route, n in conn.execute(
            "SELECT route, COUNT(*) FROM llm_usage GROUP BY route ORDER BY route")}
    finally:
        conn.close()
    return out


def summary() -> list[dict]:
    """Every member, including the ones who have never asked anything --
    a member at zero is a real answer on this page, not a missing row."""
    return [_member(name) for name in db.users() if db.USER_NAME.fullmatch(name)]
