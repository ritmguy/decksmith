#!/usr/bin/env python3
"""Print which install steps are already done, one word each, for setup.sh.

    docker compose run --rm -T --entrypoint python decksmith scripts/setup_state.py
    -> oracle printings combos modern:2026-12 user:sam admin:sam

A first install is a dozen steps over about 2 GB of downloads, and the likeliest
failure is the network halfway through. setup.sh asks this before each run so a
second `./setup.sh` continues instead of downloading everything again.

"Done" is read from `ingest_log`, never from whether a table has rows: a source
logs `ok` only after it finishes, while a half-loaded table has rows too. Its
LATEST row counts, not any `ok`: when the rule pass inside `ingest oracle`
refuses, the log reads oracle ok, then oracle failed, and "any ok" would skip
the one step that needs running again (found on the first scripted install,
2026-12-16). The two steps that write no log row (the role snapshot and the bracket rules) are
each one transaction, so there a row does mean finished.

Read-only, and silent about what is missing: no corpus yet is the normal first
answer, not an error. Accounts count only once they have a password, because
`user add` makes the file before it asks for one, and two passwords that don't
match leave an account nobody can sign in to (`file:<name>` names those).
"""
import sqlite3
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db

# ingest_log.source -> the step's name in setup.sh.
LOGGED = {"oracle": "oracle", "printings": "printings", "precons": "precons",
          "combos": "combos", "arena-ids": "arena-ids",
          "metagame:historic": "historic",
          "archetypes:modern": "classify:modern",
          "archetypes:standard": "classify:standard"}


def _open(path: Path) -> sqlite3.Connection | None:
    if not path.exists():
        return None
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def _rows(conn, sql: str) -> list[tuple]:
    """No rows for a table that does not exist yet: an install that stopped
    before the schema was made has simply done nothing."""
    try:
        return conn.execute(sql).fetchall()
    except sqlite3.OperationalError:
        return []


def corpus_steps(path: Path) -> list[str]:
    conn = _open(path)
    if conn is None:
        return []
    done = []
    for source, status in _rows(conn, "SELECT source, status FROM ingest_log WHERE id IN "
                                      "(SELECT MAX(id) FROM ingest_log GROUP BY source)"):
        if source in LOGGED and status == "ok":
            done.append(LOGGED[source])
    # One log row per month, so each month is a step of its own.
    for source, month in _rows(conn, "SELECT DISTINCT source, bulk_type FROM ingest_log "
                                     "WHERE status='ok' AND source IN "
                                     "('metagame:modern', 'metagame:standard')"):
        done.append(f"{source.partition(':')[2]}:{month}")
    # The snapshot is the only writer of a non-rule role on a fresh install;
    # `ingest oracle` writes the rule ones itself.
    if _rows(conn, "SELECT 1 FROM card_predicate WHERE source NOT LIKE 'rule%' LIMIT 1"):
        done.append("roles")
    if _rows(conn, "SELECT 1 FROM bracket_rule LIMIT 1"):
        done.append("brackets")
    conn.close()
    return sorted(set(done))


def account_steps(users_dir: Path) -> list[str]:
    done = []
    for path in sorted(users_dir.glob("*.sqlite")) if users_dir.exists() else []:
        conn = _open(path)
        meta = dict(_rows(conn, "SELECT key, value FROM user_meta"))
        conn.close()
        done.append(("user:" if meta.get("password_hash") else "file:") + path.stem)
        if meta.get("admin") == "1":
            done.append(f"admin:{path.stem}")
    return done


if __name__ == "__main__":
    print(" ".join(corpus_steps(db.CORPUS_PATH) + account_steps(db.USERS_DIR)))
