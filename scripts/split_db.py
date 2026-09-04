#!/usr/bin/env python3
"""Split the single database into a shared corpus and one file per user.

    split_db.py <source.sqlite> <outdir> <username>

Produces `<outdir>/corpus.sqlite` and `<outdir>/users/<username>.sqlite`.

**Why split at all.** Per-user data is a few hundred rows against ~480MB of
reference data -- six orders of magnitude. Duplicating the corpus per user is
absurd, and filtering rows by an `owner_id` would mean adding a predicate to
every population query in role_budget, audit, coherence and manafix, where each one
missed is a cross-tenant leak that no test catches. Attaching a read-only corpus
under the user's own database makes isolation structural instead: you cannot
read another user's deck because it is not attached.

**The one thing this costs.** `deck_card.oracle_id REFERENCES card(oracle_id)`
cannot survive, because SQLite enforces foreign keys only within a single
database and `card` now lives in the corpus. That clause is dropped on the user
side; `deck_id REFERENCES deck(id) ON DELETE CASCADE` is intra-database and is
kept. Card existence becomes an application invariant -- `fetch_cards` and every
join already fail loudly on a missing oracle_id, so this is a demotion from
"enforced" to "checked", not to "unchecked".

Reads the source read-only and never writes to it.
"""
import re
import sqlite3
import sys
from pathlib import Path

# Reference data. All of it is rebuildable by `decksmith ingest` EXCEPT
# `card_predicate`, which holds the hand baseline and a paid batch run and can
# be reproduced by nothing -- back it up with `decksmith annotations export`
# before deleting a corpus on the assumption that it is disposable.
CORPUS_TABLES = [
    "archetype", "bracket", "bracket_rule", "card", "card_face",
    "card_predicate", "card_score", "combo", "combo_card", "combo_legality",
    "combo_produces", "ingest_log", "legality", "meta_deck", "meta_deck_card",
    "meta_event", "meta_match", "meta_standing", "printing",
]
# Irreplaceable, and one person's. These are the tables a user would lose.
USER_TABLES = ["deck", "deck_card", "collection_item", "finding"]

# `deck` holds both the 190 MTGJSON precons -- a reference population that
# `role_budget` computes its bands from -- and the decks a person actually owns.
# The split runs along that line, which is why both sides carry a `deck` table.
PRECON = "mtgjson_precon"


def _ddl(src, table):
    """Every CREATE for a table, in dependency order (table, then its indexes)."""
    rows = src.execute(
        """SELECT type, sql FROM sqlite_master
           WHERE tbl_name=? AND sql IS NOT NULL
           ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END""", (table,)).fetchall()
    return [r[1] for r in rows]


def _strip_card_fk(sql):
    """Drop the one FK that cannot cross the database boundary."""
    return re.sub(r"\s+REFERENCES\s+card\s*\(\s*oracle_id\s*\)", "", sql, flags=re.I)


def _build(src, dest_path, tables, where=None, strip_fk=False):
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if dest_path.exists():
        dest_path.unlink()
    dest = sqlite3.connect(dest_path)
    dest.execute("PRAGMA journal_mode = WAL")
    src.execute("ATTACH DATABASE ? AS dest", (str(dest_path),))
    copied = {}
    for t in tables:
        for sql in _ddl(src, t):
            dest.execute(_strip_card_fk(sql) if strip_fk else sql)
    dest.commit()
    dest.close()
    for t in tables:
        clause = (where or {}).get(t, "")
        src.execute(f"INSERT INTO dest.{t} SELECT * FROM main.{t} {clause}")
        copied[t] = src.execute(f"SELECT COUNT(*) FROM dest.{t}").fetchone()[0]
    src.commit()
    src.execute("DETACH DATABASE dest")
    return copied


def main(argv):
    if len(argv) < 4:
        print(__doc__)
        return 1
    source, outdir, username = Path(argv[1]), Path(argv[2]), argv[3]
    if not source.exists():
        print(f"no such database: {source}")
        return 1

    src = sqlite3.connect(source)
    src.execute("PRAGMA foreign_keys = OFF")   # bulk copy, not row-by-row inserts

    corpus_path = outdir / "corpus.sqlite"
    user_path = outdir / "users" / f"{username}.sqlite"

    print(f"source  {source}  ({source.stat().st_size / 1e6:.0f} MB)")

    print(f"\ncorpus -> {corpus_path}")
    corpus = _build(src, corpus_path,
                    CORPUS_TABLES + ["deck", "deck_card"],
                    where={"deck": f"WHERE source = '{PRECON}'",
                           "deck_card": f"WHERE deck_id IN "
                                        f"(SELECT id FROM main.deck WHERE source='{PRECON}')"})
    for t, n in corpus.items():
        if n:
            print(f"    {t:<18} {n:>9,}")

    print(f"\nuser   -> {user_path}")
    user = _build(src, user_path, USER_TABLES, strip_fk=True,
                  where={"deck": f"WHERE source IS NULL OR source != '{PRECON}'",
                         "deck_card": f"WHERE deck_id IN "
                                      f"(SELECT id FROM main.deck WHERE source IS NULL "
                                      f"OR source != '{PRECON}')"})
    for t, n in user.items():
        print(f"    {t:<18} {n:>9,}")

    u = sqlite3.connect(user_path)
    u.execute("""CREATE TABLE IF NOT EXISTS user_meta (
                     key TEXT PRIMARY KEY, value TEXT)""")
    u.executemany("INSERT OR REPLACE INTO user_meta VALUES (?,?)",
                  [("username", username),
                   ("created_at", "migrated from " + source.name)])
    u.commit(); u.close()

    # Nothing may be lost in the split: every row of every table the source had
    # must land on exactly one side. A silent shortfall here is the whole risk.
    print("\nreconciliation")
    ok = True
    for t in CORPUS_TABLES + USER_TABLES:
        before = src.execute(f"SELECT COUNT(*) FROM main.{t}").fetchone()[0]
        after = corpus.get(t, 0) + user.get(t, 0)
        flag = "" if before == after else "   <-- MISMATCH"
        if before != after:
            ok = False
        if before or after:
            print(f"    {t:<18} {before:>9,} -> {after:>9,}{flag}")
    src.close()
    print("\n" + ("all rows accounted for" if ok else "ROWS LOST -- do not use this split"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
