"""The member's own field, tidied by hand (UI revamp U6, 2026-11-05).

A member's field (plans/brew-import.md D47) is the decks THEY face: lists they
pasted (`source='paste'`), decks they named in Brew or from their MTGA log
(`source='said'`, D54/D56), and the log's opponents themselves
(`source='log'`, one row per match, named or not). Names are free text and
stand as typed (U6: Chris named one "Azorious Control" and wanted it kept),
so two spellings of one deck become two decks -- and the member needs a way
to put that right that is not an AI turn. These are those ways:

- `rename`: one entry, a new name; the log matches filed under the old name
  follow it.
- `merge`: two entries become one, under the name the member picks; their
  `mentions` add up, their key cards are the union, and every match filed
  under either name moves to the one that is left.
- `forget`: the entry goes; the matches filed under it go back to "to name".
- `drop`: the log opponent nobody can name ("Don't know"). It is never asked
  about again and is listed nowhere, while its match stays in the record.

Builds (plans/opponents.md O3, 2026-11-19). A name can hold several named or
pasted rows, each one BUILD of it: Chris met a Heliod Weenie White and a Thune
one that showed no card in common, and had been giving the second a name of
its own to keep them apart. A log row says which build it was (`build_of`).
So rename and forget act on the whole NAME, every build of it, and three
actions move builds about. Each moves whole rows -- a build's cards and its
matches go together -- so each can be undone by another (D6):
- `make_build_of`: every build of this name becomes a build of another name,
  labelled with the old name where it had no label of its own, so
  `own_deck` can give it its name back;
- `own_deck`: one build leaves its name and becomes a deck of its own;
- `label_build`: names one build (D4), or clears the name so its cards stand in.
`merge` still means "these are one deck under two spellings": it joins two
single-build names into one build, or two builds of one name into one.

Each is called from the Your field tab directly (no cost), and from a Brew
turn's proposal only when the member presses it (brew `propose_field_edit`):
Brew never edits the field on its own.

How a log match follows a deck: a log row is filed under the NAME of a field
entry (`arenalog.place` names it from `paste`/`said` rows and the archetypes),
matched case-insensitively, as `arenalog.name_opponent` already matches
names. So renaming an entry renames those rows, and that is the whole of
"moving the matches". `arena_match.field_ref` points at the log row, which
keeps its id; only a match that pointed at a merged-away entry directly is
repointed.

ValueError means the request was wrong (the route's 400); LookupError means
no such entry for this member (404).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from difflib import SequenceMatcher

UNPLACED = "Unplaced"           # arenalog.UNPLACED, not imported to keep this leaf
MAX_NAME = 80                   # arenalog.name_opponent caps a name the same way
# Two entries "look like the same deck" when their names are this alike --
# "Azorious Control" / "Azorius Control" is 0.97, "Boros Energy" / "Mardu
# Energy" 0.75 -- or they share this many key cards. Only ever a SUGGESTION
# for Brew to put to the member; nothing merges on it.
LIKE_NAME = 0.85
LIKE_CARDS = 6


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _name(name) -> str:
    n = " ".join(str(name or "").split())[:MAX_NAME]
    if not n:
        raise ValueError("a deck needs a name")
    return n


def _entry(conn, field_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM field_deck WHERE id=? AND source IN ('said','paste')",
        (int(field_id),)).fetchone()
    if row is None:
        raise LookupError(f"no deck {field_id} in your field")
    return row


def _taken(conn, fmt: str, name: str, exclude: tuple[int, ...]) -> sqlite3.Row | None:
    q = ("SELECT id, name FROM field_deck WHERE format=? AND source IN ('said','paste') "
         f"AND lower(name)=lower(?) AND id NOT IN ({','.join('?' * len(exclude))})")
    return conn.execute(q, (fmt, name, *exclude)).fetchone()


def _builds(conn, fmt: str, name: str) -> list[sqlite3.Row]:
    """Every build of a name (its named and pasted rows), oldest first."""
    return conn.execute(
        """SELECT * FROM field_deck WHERE format=? AND source IN ('said','paste')
            AND lower(name)=lower(?) ORDER BY id""", (fmt, name)).fetchall()


def _cards(row) -> list[dict]:
    try:
        return json.loads(row["cards"] or "[]")
    except (TypeError, ValueError):
        return []


def _refile(conn, fmt: str, old: list[str], new: str) -> int:
    """The log rows filed under any of `old` (case-insensitive) take `new`."""
    olds = list({o.lower() for o in old})
    q = (f"UPDATE field_deck SET name=? WHERE source='log' AND format=? "
         f"AND lower(name) IN ({','.join('?' * len(olds))})")
    return conn.execute(q, (new, fmt, *olds)).rowcount


def entries(conn, fmt: str | None = None) -> list[dict]:
    """FieldEntry[]: the pasted and named decks, by format then name, each with
    how many of the member's MTGA matches are filed under it."""
    q = ("SELECT id, format, name, source, seen_at, mentions, complete, cards, note, build "
         "FROM field_deck WHERE source IN ('said','paste')")
    args: list = []
    if fmt:
        q += " AND format=?"
        args.append(fmt)
    rows = conn.execute(q + " ORDER BY format, lower(name), id", args).fetchall()
    counts: dict[tuple[str, str], int] = {}
    for r in conn.execute(
            """SELECT format, lower(name), COUNT(*) FROM field_deck WHERE source='log'
               AND dropped_at IS NULL GROUP BY format, lower(name)"""):
        counts[(r[0], r[1])] = r[2]
    builds: dict[tuple[str, str], int] = {}
    for r in rows:
        k = (r["format"], r["name"].lower())
        builds[k] = builds.get(k, 0) + 1
    out = []
    for r in rows:
        cards = _cards(r)
        e = {"id": r["id"], "format": r["format"], "name": r["name"], "source": r["source"],
             "seen": (r["seen_at"] or "")[:10], "mentions": r["mentions"],
             "matches": counts.get((r["format"], r["name"].lower()), 0),
             "build": r["build"], "builds": builds[(r["format"], r["name"].lower())]}
        if r["complete"]:
            e["key_cards"] = []
            e["cards"] = sum(int(c.get("quantity") or 0) for c in cards
                             if c.get("zone", "main") == "main")
        else:
            e["key_cards"] = [c.get("name") for c in cards if c.get("name")]
            e["cards"] = None
        out.append(e)
    return out


def rename(conn, field_id: int, name: str) -> dict:
    """{id, name, matches}: the entry's new name -- every build of it takes
    it -- and how many log matches moved with it."""
    row = _entry(conn, field_id)
    new = _name(name)
    if new == row["name"]:
        raise ValueError(f"it is already called {new}")
    mine = _builds(conn, row["format"], row["name"])
    clash = _taken(conn, row["format"], new, tuple(b["id"] for b in mine))
    if clash:
        raise ValueError(f"{clash['name']} is already in your field: merge the two instead")
    conn.execute(f"UPDATE field_deck SET name=? WHERE id IN ({','.join('?' * len(mine))})",
                 (new, *(b["id"] for b in mine)))
    moved = _refile(conn, row["format"], [row["name"]], new)
    conn.commit()
    return {"id": row["id"], "name": new, "matches": moved}


def merge(conn, keep_id: int, other_id: int, name: str | None = None) -> dict:
    """{id, name, mentions, key_cards, matches}: `other` folded into `keep`.

    The name is the member's pick (either one, or a new one). `mentions` add
    up and the key cards are the union, `keep`'s first. A pasted list stays a
    list only when both were lists; a list merged with a named deck is a named
    deck whose key cards are both sets. The other entry is deleted -- the one
    write here that cannot be taken back, which is why the page confirms."""
    if int(keep_id) == int(other_id):
        raise ValueError("pick two different decks to merge")
    keep, other = _entry(conn, keep_id), _entry(conn, other_id)
    if keep["format"] != other["format"]:
        raise ValueError("those two are in different formats")
    same = keep["name"].lower() == other["name"].lower()
    if not same:
        for e in (keep, other):
            if len(_builds(conn, e["format"], e["name"])) > 1:
                raise ValueError(f"{e['name']} has builds: to put it under another name, use "
                                 "\"make it a build of\" instead")
    new = _name(name or keep["name"])
    taken_ids = tuple(b["id"] for b in _builds(conn, keep["format"], keep["name"]))
    clash = _taken(conn, keep["format"], new, taken_ids + (other["id"],))
    if clash:
        raise ValueError(f"{clash['name']} is already in your field: merge that one too, "
                         "or pick another name")
    have: dict[str, dict] = {}
    for c in _cards(keep) + _cards(other):
        if c.get("oracle_id") and c["oracle_id"] not in have:
            have[c["oracle_id"]] = c
    complete = int(bool(keep["complete"] and other["complete"]))
    cards = list(have.values()) if complete else [
        {"oracle_id": c["oracle_id"], "name": c.get("name"), "zone": "main", "quantity": 0}
        for c in have.values()]
    conn.execute(
        """UPDATE field_deck SET name=?, mentions=?, cards=?, complete=?, seen_at=?
           WHERE id=?""",
        (new, (keep["mentions"] or 1) + (other["mentions"] or 1), json.dumps(cards),
         complete, max(keep["seen_at"] or "", other["seen_at"] or "") or _now(), keep["id"]))
    conn.execute("UPDATE arena_match SET field_ref=? WHERE field_ref=?", (keep["id"], other["id"]))
    conn.execute("UPDATE field_deck SET build_of=? WHERE build_of=?", (keep["id"], other["id"]))
    _repoint_lists(conn, other["id"], keep["id"])
    conn.execute("DELETE FROM field_deck WHERE id=?", (other["id"],))
    if same and new != keep["name"]:
        conn.execute("UPDATE field_deck SET name=? WHERE source IN ('said','paste') AND format=? "
                     "AND lower(name)=lower(?)", (new, keep["format"], keep["name"]))
    moved = _refile(conn, keep["format"], [keep["name"], other["name"]], new)
    conn.commit()
    return {"id": keep["id"], "name": new,
            "mentions": (keep["mentions"] or 1) + (other["mentions"] or 1),
            "key_cards": [c.get("name") for c in cards], "matches": moved}


def forget(conn, field_id: int) -> dict:
    """{id, name, unplaced}: the entry deleted -- every build of its name --
    and how many log matches went back to "to name". Their matches stay in
    the record."""
    row = _entry(conn, field_id)
    for b in _builds(conn, row["format"], row["name"]):
        conn.execute("UPDATE arena_match SET field_ref=NULL WHERE field_ref=?", (b["id"],))
        _repoint_lists(conn, b["id"], None)
        conn.execute("DELETE FROM field_deck WHERE id=?", (b["id"],))
    back = conn.execute(
        """UPDATE field_deck SET name=?, dropped_at=NULL, build_of=NULL WHERE source='log'
           AND format=? AND lower(name)=lower(?)""",
        (UNPLACED, row["format"], row["name"])).rowcount
    conn.commit()
    return {"id": row["id"], "name": row["name"], "unplaced": back}


def make_build_of(conn, field_id: int, target: str) -> dict:
    """{id, name, builds, matches}: every build of this entry's name becomes a
    build of `target`, an existing name in the same format. A build with no
    label keeps its old name AS its label -- "Mono White Aggro" becomes
    Weenie White's "Mono White Aggro" build -- so `own_deck` can undo it.
    Its matches move with it; their builds don't change."""
    row = _entry(conn, field_id)
    to = _name(target)
    if to.lower() == row["name"].lower():
        raise ValueError(f"it is already {row['name']}")
    there = _builds(conn, row["format"], to)
    if not there:
        raise LookupError(f"no {to} in your field to put it under")
    mine = _builds(conn, row["format"], row["name"])
    spelled = there[0]["name"]
    for b in mine:
        conn.execute("UPDATE field_deck SET name=?, build=? WHERE id=?",
                     (spelled, b["build"] or b["name"], b["id"]))
    moved = _refile(conn, row["format"], [row["name"]], spelled)
    conn.commit()
    return {"id": row["id"], "name": spelled, "builds": len(there) + len(mine), "matches": moved}


def own_deck(conn, field_id: int, name: str | None = None) -> dict:
    """{id, name, matches}: one build leaves its name and becomes a deck of its
    own, called `name`, else its label. The matches that were this build go
    with it; ones whose build was never settled stay with the old name."""
    row = _entry(conn, field_id)
    if len(_builds(conn, row["format"], row["name"])) < 2:
        raise ValueError(f"{row['name']} has no other build: it's a deck of its own already")
    new = _name(name or row["build"] or "")
    clash = _taken(conn, row["format"], new, (row["id"],))
    if clash:
        raise ValueError(f"{clash['name']} is already in your field: make it a build of that "
                         "one instead")
    conn.execute("UPDATE field_deck SET name=?, build=NULL WHERE id=?", (new, row["id"]))
    moved = conn.execute("UPDATE field_deck SET name=? WHERE source='log' AND build_of=?",
                         (new, row["id"])).rowcount
    conn.commit()
    return {"id": row["id"], "name": new, "matches": moved}


def label_build(conn, field_id: int, label: str | None) -> dict:
    """{id, name, build}: a build's own name (D4); empty clears it, and the
    cards only that build has shown stand in for it on the page."""
    row = _entry(conn, field_id)
    lab = " ".join(str(label or "").split())[:60] or None
    conn.execute("UPDATE field_deck SET build=? WHERE id=?", (lab, row["id"]))
    conn.commit()
    return {"id": row["id"], "name": row["name"], "build": lab}


def _repoint_lists(conn, old: int, new: int | None) -> None:
    """A pasted list filed as theirs points at its field entry (brew D47)."""
    try:
        conn.execute("UPDATE brew_list SET field_ref=? WHERE field_ref=?", (new, old))
    except sqlite3.OperationalError:
        pass                        # a file from before brew lists existed


def drop(conn, field_id: int, *, at: str | None = None) -> dict:
    """{field_id, dropped}: "Don't know" (U6). Only an opponent no list placed
    and nobody named can be dropped; it keeps its match, and is never put to
    the member again."""
    row = conn.execute("SELECT id, name, dropped_at FROM field_deck WHERE id=? AND source='log'",
                       (int(field_id),)).fetchone()
    if row is None:
        raise LookupError(f"no opponent {field_id} from your MTGA log")
    if row["name"] != UNPLACED:
        raise ValueError(f"that one is already named {row['name']}")
    if not row["dropped_at"]:
        conn.execute("UPDATE field_deck SET dropped_at=? WHERE id=?", (at or _now(), row["id"]))
        conn.commit()
    return {"field_id": row["id"], "dropped": True}


def likely_same(conn, fmt: str, limit: int = 5) -> list[dict]:
    """Pairs of entries in `fmt` that may be one deck under two names: names
    nearly the same, or LIKE_CARDS key cards in common. For Brew to ASK about
    ("Azorious Control and Azorius Control share 9 cards: same deck?"); the
    engine never merges on it."""
    rows = conn.execute(
        """SELECT id, name, cards FROM field_deck WHERE format=? AND source IN ('said','paste')
           ORDER BY id""", (fmt,)).fetchall()
    ids = [(r["id"], r["name"], {c.get("oracle_id") for c in _cards(r) if c.get("oracle_id")})
           for r in rows]
    out = []
    for i, (a, an, ac) in enumerate(ids):
        for b, bn, bc in ids[i + 1:]:
            if an.lower() == bn.lower():
                continue            # two builds of one name: kept apart on purpose (O3)
            shared = len(ac & bc)
            alike = SequenceMatcher(None, an.lower(), bn.lower()).ratio()
            if alike >= LIKE_NAME or shared >= LIKE_CARDS:
                out.append({"ids": [a, b], "names": [an, bn], "shared": shared,
                            "why": (f"share {shared} key cards" if shared >= LIKE_CARDS
                                    else "names nearly the same")})
    out.sort(key=lambda p: -p["shared"])
    return out[:limit]
