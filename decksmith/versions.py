"""Deck history as snapshots (plans/brew.md D25). Owned by P3.

Before this, an edit overwrote the list and a deck had no past: Chris's decks
change as the meta does, and "what changed since the meta shifted" had nothing
to compare against. A version is saved when a list is REPLACED (re-import), at
a Brew checkpoint, and by hand -- not on every single-card edit, which would
bury the versions that matter under ones that do not.

**History holds the past; the deck is always the present.** A replace saves the
list it is about to overwrite, not the one it writes, so the newest version is
always "what this deck was before the last paste", and the deck itself never
needs a version to be read. A checkpoint and a manual save snapshot the deck as
it stands, because that is what the person is pointing at.

A version is `[{oracle_id, zone, quantity}]`, by oracle id rather than by name:
names are re-resolved as the index improves (CLAUDE.md, card-name resolution),
an oracle id is what `deck_card` holds, and `measure.measure_cards` measures a
version through the very code a deck goes through. The printing
(`scryfall_id`) is not kept: no measurement reads it.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from .formats import SIZE_ZONES

# `start` is the list a Brew build started from (D31): a deck or pasted list
# start saves it the moment its cards come in, so "how far has this drifted"
# has something to read against. Brew 218 started from deck 217 and went 15
# cards away from it one locally reasonable cut at a time; nothing could say so.
#
# `applied` is a brew's own list as Apply sent it to the deck it came from
# (brew-apply.md D41). It is the brew's new base: drift reads from it, and
# the next Apply checks the original against it. The ORIGINAL keeps what
# Apply overwrote as an ordinary `replace`, labelled with the brew's name --
# it is exactly what a replace is, and keeping `applied` to the brew's side
# means a base is never a list some other deck's Apply wrote.
REASONS = ("replace", "checkpoint", "manual", "start", "applied")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _list(conn: sqlite3.Connection, deck_id: int) -> list[dict]:
    """The deck's cards as a version holds them, in a fixed order so two
    snapshots of the same list are the same JSON."""
    return [{"oracle_id": o, "zone": z, "quantity": q} for o, z, q in conn.execute(
        """SELECT oracle_id, zone, quantity FROM deck_card WHERE deck_id=?
           ORDER BY zone, oracle_id""", (deck_id,))]


def snapshot(conn: sqlite3.Connection, deck_id: int, reason: str,
             label: str | None = None, *, cards: list[dict] | None = None,
             at: str | None = None) -> int:
    """Write a version of the deck as it stands and return its id, WITHOUT
    committing.

    Split from `save` for `edit.replace_from_text`, which promises one commit
    so no reader sees the deck half-replaced: the snapshot of the old list has
    to land in that same transaction, or a failed replace could leave a version
    describing a change that never happened.

    `cards` and `at` are for a version written after the fact
    (`scripts/brew_start_backfill.py`): brew 218 has no start version because
    it predates them, and its start is deck 217's list as it stood when the
    brew was created, dated then -- not the brew's own list, and not now.
    """
    if reason not in REASONS:
        raise ValueError(f"unknown version reason {reason!r}; one of {REASONS}")
    from .measure import _deck_row
    _deck_row(conn, deck_id)
    label = " ".join((label or "").split())[:120] or None
    if cards is None:
        cards = _list(conn, deck_id)
    else:
        cards = sorted(({"oracle_id": c["oracle_id"], "zone": c["zone"],
                         "quantity": int(c["quantity"])} for c in cards),
                       key=lambda c: (c["zone"], c["oracle_id"]))
    cur = conn.execute(
        "INSERT INTO deck_version (deck_id, at, reason, label, cards) VALUES (?,?,?,?,?)",
        (deck_id, at or _now(), reason, label, json.dumps(cards)))
    return cur.lastrowid


def save(conn: sqlite3.Connection, deck_id: int, reason: str,
         label: str | None = None) -> int:
    """Snapshot the deck's cards now; return the version id."""
    vid = snapshot(conn, deck_id, reason, label)
    conn.commit()
    return vid


def _size(cards: list[dict]) -> int:
    """The deck's size as the deck page counts it (`formats.SIZE_ZONES`): a
    Modern version reads 60, not 75 with its sideboard."""
    return sum(c["quantity"] for c in cards if c["zone"] in SIZE_ZONES)


def listing(conn: sqlite3.Connection, deck_id: int) -> list[dict]:
    """[{id, at, reason, label, cards: n}], newest first (DeckVersion)."""
    from .measure import _deck_row
    _deck_row(conn, deck_id)
    return [{"id": r["id"], "at": r["at"], "reason": r["reason"],
             "label": r["label"], "cards": _size(json.loads(r["cards"]))}
            for r in conn.execute(
                """SELECT id, at, reason, label, cards FROM deck_version
                   WHERE deck_id=? ORDER BY at DESC, id DESC""", (deck_id,))]


def get(conn: sqlite3.Connection, version_id: int) -> dict:
    """One version's row: {id, deck_id, at, reason, label, cards: [...]}.
    `measure.NotFound` (a ValueError) for an id this member does not hold."""
    from .measure import NotFound
    row = conn.execute("SELECT * FROM deck_version WHERE id=?", (version_id,)).fetchone()
    if not row:
        raise NotFound(f"no version {version_id} in this library")
    return dict(row) | {"cards": json.loads(row["cards"])}


def cards(conn: sqlite3.Connection, version_id: int) -> list[dict]:
    """[{oracle_id, zone, quantity}] as saved."""
    return get(conn, version_id)["cards"]
