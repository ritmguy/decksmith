"""Give a Brew build that started from one of the member's decks the `start`
version it would have saved had D31 existed when it began (brew-polish round
2, item 14), and its placeholder name the deck's.

Brew 218 started from deck 217 on 2026-10-13 and drifted 15 cards from it with
no number saying so; drift reads against a `start` version, and 218 predates
them. Deck 217 was last changed at 15:53:34 and the brew created at 15:55:07,
so 217 as it stands now IS the list the brew started from. When the seed deck
has changed SINCE the brew was created, its current list is not the start,
and the brew is skipped and said so -- a wrong baseline is worse than none.

The start holds what `start_from` brought in: the main deck, plus the
sideboard only for a best-of-three build (Bo1 leaves it out, as the turn did).
It is dated the brew's `created_at`.

Dry run by default: it says what it would do and writes nothing.

    .venv/bin/python scripts/brew_start_backfill.py            # every member, dry run
    .venv/bin/python scripts/brew_start_backfill.py --apply    # write it
    .venv/bin/python scripts/brew_start_backfill.py --user chris
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from decksmith import brew, db, edit, versions  # noqa: E402


def _when(at: str) -> datetime:
    """Deck rows are stamped `isoformat()` ("+00:00"), brews by `brew._now`
    ("Z"); both read as aware datetimes."""
    return datetime.fromisoformat(str(at).replace("Z", "+00:00"))


def backfill(conn: sqlite3.Connection, apply: bool = False, commit: bool = True) -> list[str]:
    """One line per brew with a `seed.deck_id` and no start version: what was
    (or would be) done. `commit=False` leaves the writes in the open
    transaction, for a caller that rolls back."""
    out: list[str] = []
    rows = conn.execute(
        """SELECT b.deck_id, b.bo, b.seed, b.created_at, d.name
             FROM brew b JOIN deck d ON d.id = b.deck_id
            WHERE NOT EXISTS (SELECT 1 FROM deck_version v
                               WHERE v.deck_id = b.deck_id AND v.reason = 'start')
            ORDER BY b.deck_id""").fetchall()
    for r in rows:
        seed = json.loads(r["seed"] or "{}") or {}
        src_id = seed.get("deck_id")
        if src_id is None:
            continue
        head = f"brew {r['deck_id']} ({r['name']})"
        src = conn.execute("SELECT id, name, updated_at FROM deck WHERE id=?",
                           (src_id,)).fetchone()
        if not src:
            out.append(f"{head}: skip -- its seed deck {src_id} no longer exists")
            continue
        if _when(src["updated_at"]) > _when(r["created_at"]):
            out.append(f"{head}: skip -- deck {src_id} changed at {src['updated_at']}, after "
                       f"the brew was created at {r['created_at']}, so its list now is not "
                       f"what the brew started from")
            continue
        zones = ("main", "side") if r["bo"] == 3 else ("main",)
        cards = [{"oracle_id": o, "zone": z, "quantity": q} for o, z, q in conn.execute(
            "SELECT oracle_id, zone, quantity FROM deck_card WHERE deck_id=?", (src_id,))
            if z in zones]
        label = f"start: {seed.get('deck') or src['name']}"
        main = sum(c["quantity"] for c in cards if c["zone"] == "main")
        side = sum(c["quantity"] for c in cards if c["zone"] == "side")
        verb = "saved" if apply else "would save"
        line = (f"{head}: {verb} '{label}' from deck {src_id} ({main} main"
                + (f", {side} side" if r["bo"] == 3 else "") + f"), dated {r['created_at']}")
        rename = None
        if brew._is_idea_name(r["name"], seed.get("text") or ""):
            rename = edit.unique_deck_name(conn, f"{seed.get('deck') or src['name']} (brew)",
                                           exclude_id=r["deck_id"])
            line += f"; {'renamed' if apply else 'would rename'} to '{rename}'"
        if apply:
            versions.snapshot(conn, r["deck_id"], "start", label, cards=cards,
                              at=r["created_at"])
            if rename:
                conn.execute("UPDATE deck SET name=? WHERE id=?", (rename, r["deck_id"]))
        out.append(line)
    if apply and commit:
        conn.commit()
    return out


def _readonly(user: str) -> sqlite3.Connection:
    """A dry run must not write even a migration: the member's file opened
    read-only, the corpus attached read-only."""
    c = sqlite3.connect(f"file:{db.user_path(user)}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    c.execute("ATTACH DATABASE ? AS corpus", (f"file:{db.CORPUS_PATH}?mode=ro",))
    return c


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    ap.add_argument("--user", help="one member (default: every member)")
    a = ap.parse_args(argv)
    for user in ([a.user] if a.user else db.users()):
        conn = db.connect(user) if a.apply else _readonly(user)
        try:
            lines = backfill(conn, apply=a.apply)
        finally:
            conn.close()
        print(f"{user}:" + ("" if lines else " nothing to backfill"))
        for line in lines:
            print(f"  {line}")
    if not a.apply:
        print("(dry run: nothing written; --apply to write)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
