"""Deck mutation. The only part of the engine that writes a user's deck.

Kept separate from `audit`/`upgrade` because those are pure readers, and because
every write here needs the same three guards and it is better to have them in
one place than repeated at each call site:

  * the deck exists **in this user's database** -- the whole tenancy design is
    that another user's deck is unreachable, and a mutation is where forgetting
    that would do real damage
  * the card exists in the corpus
  * quantity stays sane (a removal takes the row away rather than leaving a 0)

**Colour identity is reported, not enforced.** Commander legality says a card
outside the commander's identity cannot be in the deck, but refusing the write
would make the tool argue with someone mid-build who knows what they are doing.
`audit` already emits COLOR_IDENTITY, so the finding is the right channel: the
deck is allowed to be briefly wrong and be told so.
"""
from __future__ import annotations

import re
import sqlite3

from .cardtext import fill_faces
from .cards import land_sql, nonland_sql
from . import names, prices
from .names import _NOT_PLAYABLE, _NP_Q

LAND = land_sql("c")
NONLAND = nonland_sql("c")


class EditError(Exception):
    """A mutation that must not happen: unknown deck, unknown card, bad zone."""


ZONES = ("main", "side", "commander", "maybe")


def _deck(conn: sqlite3.Connection, deck_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM deck WHERE id=?", (deck_id,)).fetchone()
    if not row:
        raise EditError(f"no deck {deck_id} for this user")
    return row


def _card(conn: sqlite3.Connection, oracle_id: str) -> sqlite3.Row:
    """The corpus row to write, refusing anything that cannot go in a deck.

    The second of the module's three guards, and the LAST line of defence for
    the `_NOT_PLAYABLE` family: `search` and `resolve_entries` both filter
    below, but they resolve NAMES, and this takes an `oracle_id` straight off
    the wire. A token's id is a real id -- a deck holding one reads as merely
    an odd card, not as corrupt, because `reresolve()` heals NULL and
    non-playable-RESOLVED rows in `meta_deck_card` and has no counterpart for
    `deck_card`. Cheaper to refuse the write than to find it later.
    """
    row = conn.execute(
        f"""SELECT oracle_id, name, color_identity, type_line FROM card
            WHERE oracle_id=? AND layout NOT IN ({_NP_Q})""",
        (oracle_id, *_NOT_PLAYABLE)).fetchone()
    if not row:
        raise EditError(f"no card {oracle_id}")
    return row


def search(conn: sqlite3.Connection, q: str, limit: int = 20,
           deck_id: int | None = None) -> list[dict]:
    """Cards matching `q`, prefix matches first.

    Ranked so that typing "sol" surfaces Sol Ring rather than the 200 cards with
    "sol" somewhere in the middle of a longer name.

    `_NOT_PLAYABLE` excluded for the same reason `metagame._name_index()`
    excludes it, one step earlier: this is the ADD box, so an unfiltered search
    does not merely miscount a corpus, it offers the wrong thing with a button
    next to it. Measured 2026-09-12: "sol ring" returned 2 rows, the second
    being the Jumpstart divider `Sol Ring // Sol Ring`, type_line `Card // Card`
    -- no mana cost, no legality, no price. Same for "lightning bolt" and
    "forest". 1,369 such rows sit in `card`. Retired cards are left out too
    (sql/015): offering `A-Orcish Bowmasters` after Arena reverted it would be
    the same mistake with a newer card.
    """
    q = (q or "").strip()
    if len(q) < 2:
        return []
    like = f"%{q}%"
    rows = conn.execute(
        f"""SELECT oracle_id, name, mana_cost, type_line, color_identity
           FROM card WHERE name LIKE ? COLLATE NOCASE
             AND layout NOT IN ({_NP_Q}){names._retired_clause(conn)}
           ORDER BY CASE WHEN name LIKE ? COLLATE NOCASE THEN 0 ELSE 1 END,
                    length(name), name
           LIMIT ?""", (like, *_NOT_PLAYABLE, f"{q}%", limit)).fetchall()
    have = set()
    if deck_id is not None:
        have = {r[0] for r in conn.execute(
            "SELECT oracle_id FROM deck_card WHERE deck_id=?", (deck_id,))}
    # Faces fill the cost a transform or modal_dfc card keeps only per face, so
    # "Valki, God of Lies // Tibalt" offers itself with {1}{B} // {5}{B}{R}
    # rather than as a card that costs nothing.
    return [r | {"in_deck": r["oracle_id"] in have}
            for r in fill_faces(conn, [dict(r) for r in rows])]


def add_card(conn: sqlite3.Connection, deck_id: int, oracle_id: str,
             quantity: int = 1, zone: str = "main", *, commit: bool = True) -> dict:
    """Add copies, or increase an existing entry.

    `commit=False` leaves the write for the caller's one commit: a Brew
    batch writes every card of a turn together (brew-merge E1), and a fill
    of 37 cards that failed after 18 commits used to leave 18 behind."""
    if zone not in ZONES:
        raise EditError(f"unknown zone {zone!r}")
    if quantity < 1:
        raise EditError("quantity must be at least 1")
    _deck(conn, deck_id)
    card = _card(conn, oracle_id)
    row = conn.execute(
        "SELECT quantity FROM deck_card WHERE deck_id=? AND oracle_id=? AND zone=?",
        (deck_id, oracle_id, zone)).fetchone()
    now = (row[0] if row else 0) + quantity
    conn.execute(
        """INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)
           VALUES (?,?,?,?)
           ON CONFLICT(deck_id, oracle_id, zone)
           DO UPDATE SET quantity = excluded.quantity""",
        (deck_id, oracle_id, zone, now))
    if commit:
        conn.commit()
    return {"name": card["name"], "quantity": now, "zone": zone}


def remove_card(conn: sqlite3.Connection, deck_id: int, oracle_id: str,
                quantity: int | None = None, zone: str = "main", *,
                commit: bool = True) -> dict:
    """Remove copies; `quantity=None` removes the entry outright. `commit` as
    `add_card`.

    A depleted entry is DELETEd rather than left at 0: `deck_stats` sums
    quantity but `coverage` counts rows, so a 0-quantity row would keep counting
    toward the annotated-coverage denominator and quietly drag the gate down.
    """
    _deck(conn, deck_id)
    row = conn.execute(
        "SELECT quantity FROM deck_card WHERE deck_id=? AND oracle_id=? AND zone=?",
        (deck_id, oracle_id, zone)).fetchone()
    if not row:
        raise EditError("that card is not in this deck")
    left = 0 if quantity is None else max(0, row[0] - quantity)
    if left:
        conn.execute(
            "UPDATE deck_card SET quantity=? WHERE deck_id=? AND oracle_id=? AND zone=?",
            (left, deck_id, oracle_id, zone))
    else:
        conn.execute(
            "DELETE FROM deck_card WHERE deck_id=? AND oracle_id=? AND zone=?",
            (deck_id, oracle_id, zone))
    if commit:
        conn.commit()
    return {"quantity": left}


def swap_card(conn: sqlite3.Connection, deck_id: int, out_oid: str,
              in_oid: str, zone: str = "main", quantity: int = 1) -> dict:
    """Cut `quantity` of one card for the same number of another, in one call.

    Not sugar over `remove_card` + `add_card`. Two things only this can do:

    **It never shows the caller a deck that is not a deck.** Done as two
    mutations, the web layer re-audits between them -- `_mutate` persists an
    audit per call -- so a 100-card Commander deck is measured at 99 and every
    band that depends on size is briefly wrong. `audit` has no notion of "mid
    edit" and should not grow one.

    **It keeps the zone.** A swap in the command zone stays in the command
    zone, which is the only way to change a commander at all: the add path
    defaulted to `main`, so removing a commander left a deck that no affordance
    in the app could give one back.

    Both cards are validated BEFORE anything is written -- `_card` raises on an
    unknown or non-playable id, and discovering that after the cut would leave
    the deck short a card with nothing to put back.
    """
    if zone not in ZONES:
        raise EditError(f"unknown zone {zone!r}")
    if quantity < 1:
        raise EditError("quantity must be at least 1")
    if out_oid == in_oid:
        raise EditError("that is already the card in this slot")
    _deck(conn, deck_id)
    out_card, in_card = _card(conn, out_oid), _card(conn, in_oid)

    row = conn.execute(
        "SELECT quantity FROM deck_card WHERE deck_id=? AND oracle_id=? AND zone=?",
        (deck_id, out_oid, zone)).fetchone()
    if not row:
        raise EditError("that card is not in this deck")
    if row[0] < quantity:
        raise EditError(
            f"only {row[0]} copies of {out_card['name']} to cut, not {quantity}")

    left = row[0] - quantity
    if left:
        conn.execute(
            "UPDATE deck_card SET quantity=? WHERE deck_id=? AND oracle_id=? AND zone=?",
            (left, deck_id, out_oid, zone))
    else:
        conn.execute(
            "DELETE FROM deck_card WHERE deck_id=? AND oracle_id=? AND zone=?",
            (deck_id, out_oid, zone))
    conn.execute(
        """INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)
           VALUES (?,?,?,?)
           ON CONFLICT(deck_id, oracle_id, zone)
           DO UPDATE SET quantity = quantity + excluded.quantity""",
        (deck_id, in_oid, zone, quantity))
    conn.commit()
    return {"out": out_card["name"], "in": in_card["name"],
            "zone": zone, "quantity": quantity}


def _wanted(conn: sqlite3.Connection, text: str, fmt: str | None = None
            ) -> tuple[dict[tuple[str, str], int], list[str]]:
    """A pasted list as `{(oracle_id, zone): quantity}`, plus what did not
    resolve. The shape `deck_card` is already in, so a diff is a dict compare
    rather than a second parser."""
    entries = parse_decklist(text, fmt)
    if not entries:
        raise EditError("no cards found in that list")
    resolved, unresolved = resolve_entries(conn, entries)
    merged: dict[tuple[str, str], int] = {}
    for qty, oid, zone, _ in resolved:
        merged[(oid, zone)] = merged.get((oid, zone), 0) + qty
    return merged, unresolved


def _held(conn: sqlite3.Connection, deck_id: int) -> dict[tuple[str, str], int]:
    return {(o, z): q for o, z, q in conn.execute(
        "SELECT oracle_id, zone, quantity FROM deck_card WHERE deck_id=?",
        (deck_id,))}


def diff_text(conn: sqlite3.Connection, deck_id: int, text: str) -> dict:
    """What a pasted list WOULD change about this deck, changing nothing.

    The preview half of paste-to-update, and it exists because there is no undo
    anywhere in this application. `import_text` only ever CREATES, so the
    natural move after editing a physical deck -- "here is the new list" --
    produced a second deck instead of updating the first; this user already has
    two decks called "Aurelia" from a different instance of that same root
    cause. Replacing outright would have been the smaller change and the wrong
    one: a mis-pasted list would silently destroy an evening's work with
    nothing to restore it from.

    Reports `unresolved` the way `import_text` does, for the same reason -- a
    typo swallowed silently surfaces later as a deck mysteriously one card
    short, and here it would surface as a CUT nobody asked for.
    """
    deck = _deck(conn, deck_id)
    want, unresolved = _wanted(conn, text, deck["format"])
    have = _held(conn, deck_id)
    oids = sorted({o for o, _ in have} | {o for o, _ in want})
    names = dict(conn.execute(
        f"SELECT oracle_id, name FROM card WHERE oracle_id IN ({','.join('?' * len(oids))})",
        oids)) if oids else {}

    add, cut, change = [], [], []
    for key in sorted(set(have) | set(want), key=lambda k: (k[1], names.get(k[0], ""))):
        oid, zone = key
        was, now = have.get(key, 0), want.get(key, 0)
        if was == now:
            continue
        row = {"oracle_id": oid, "name": names.get(oid, oid), "zone": zone,
               "was": was, "now": now}
        (add if not was else cut if not now else change).append(row)

    return {"add": add, "cut": cut, "change": change,
            "unchanged": sum(1 for k, q in have.items() if want.get(k) == q),
            "unresolved": unresolved,
            "cards": sum(want.values()), "was_cards": sum(have.values()),
            "changes": len(add) + len(cut) + len(change)}


def replace_from_text(conn: sqlite3.Connection, deck_id: int, text: str) -> dict:
    """Make this deck BE the pasted list. The apply half of `diff_text`.

    Resolution is done again rather than carried over from the preview, so the
    apply cannot act on a list the caller edited between the two calls -- and
    the return is a fresh diff of what it actually did, not the one that was
    shown. If the corpus changed under it, the answer says so instead of
    claiming the preview.

    One commit, so no reader ever sees the deck half-replaced, and one audit
    afterwards from the caller rather than per card.

    The list being overwritten is kept as a version first (plans/brew.md D25),
    inside that same commit: a replace is the one edit that used to destroy a
    deck's past outright. Not when the paste changes nothing -- a version
    identical to the deck is a row that says nothing -- and not when the deck
    was empty, which has no past to keep.
    """
    deck = _deck(conn, deck_id)
    want, unresolved = _wanted(conn, text, deck["format"])
    # A list that parsed but resolved to NOTHING would otherwise delete every
    # row and insert none -- a paste of 100 misspelled lines silently emptying
    # a deck, which is the exact outcome the preview step exists to prevent.
    if not want:
        raise EditError(
            "not one line in that list matched a card — nothing was changed")
    for oid, _ in want:
        _card(conn, oid)            # refuse the whole paste, not part of it
    applied = diff_text(conn, deck_id, text)
    _write_list(conn, deck_id, want)
    conn.commit()
    return applied | {"unresolved": unresolved}


def _write_list(conn: sqlite3.Connection, deck_id: int,
                want: dict[tuple[str, str], int], zones: tuple[str, ...] | None = None,
                label: str | None = None) -> bool:
    """Make the deck's cards in `zones` (every zone when None) BE `want`,
    saving the list it overwrites as a `replace` version first. Does NOT
    commit: both callers promise one commit around it. Returns whether any
    card moved.

    No version when nothing changes -- a version identical to the deck is a
    row that says nothing -- and none for a deck that was empty, which has no
    past to keep. The version is the whole deck even when only some zones are
    written: it is what the deck WAS, and undoing from it is a paste of it.
    """
    held = _held(conn, deck_id)
    have = {k: q for k, q in held.items() if zones is None or k[1] in zones}
    if have == want:
        return False
    if held:
        from . import versions
        versions.snapshot(conn, deck_id, "replace", label)
    if zones is None:
        conn.execute("DELETE FROM deck_card WHERE deck_id=?", (deck_id,))
    else:
        conn.execute(f"DELETE FROM deck_card WHERE deck_id=? AND zone IN "
                     f"({','.join('?' * len(zones))})", (deck_id, *zones))
    conn.executemany(
        "INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
        [(deck_id, o, z, q) for (o, z), q in want.items()])
    return True


def replace_from_cards(conn: sqlite3.Connection, deck_id: int, cards: list[dict],
                       zones: tuple[str, ...], label: str | None = None,
                       *, commit: bool = True) -> bool:
    """`replace_from_text` for a list that is already oracle ids
    ([{oracle_id, zone, quantity}]), written into `zones` only: the other
    zones are left as they are.

    Brew's Apply (brew-apply.md D38) is the caller. A brew's cards are ids
    already, so a round trip through text would re-resolve names that need
    no resolving, and a Bo1 brew writes only the main deck (D40): its
    original's sideboard is not the brew's to wipe. `commit=False` lets Apply
    land the brew's own version and kept batches in the same commit.
    """
    _deck(conn, deck_id)
    want: dict[tuple[str, str], int] = {}
    for c in cards:
        if c["zone"] not in zones:
            continue
        key = (c["oracle_id"], c["zone"])
        want[key] = want.get(key, 0) + int(c["quantity"])
    moved = _write_list(conn, deck_id, want, zones, label)
    if commit:
        conn.commit()
    return moved


def reresolve_deck_cards(conn: sqlite3.Connection) -> list[dict]:
    """Repoint a user's deck rows that landed on a non-playable entity.

    The counterpart `metagame.reresolve()` never had. It could not exist before
    now for a structural reason: `meta_deck_card` keeps `card_name` RAW on
    purpose -- "the index improves over time while the data does not" -- and
    `deck_card` has no such column, so a damaged row carries no record of what
    was typed. The only handle left is the non-playable row's OWN name, and for
    this whole family that name is the real card's name (a token carries its
    creature's, an art card carries its card's, a Jumpstart divider carries the
    spell's). The bug's own signature is what makes the repair possible.

    Found live 2026-09-12 by the standing guard in `tests/test_edit.py`: deck
    193 "Aurelia" held `Needleverge Pathway // Needleverge Pathway`, layout
    `art_series`, type_line **`Card // Card` where `Land // Land` belonged** --
    so the deck measured 36 lands against a real 37, and every mana finding was
    computed on the wrong number. One row, one land, and nothing anywhere said
    so.

    Returns what it changed, and says nothing about rows it cannot place rather
    than guessing -- `refuse to report noise` applies to repairs too.
    """
    healed: list[dict] = []
    rows = conn.execute(
        f"""SELECT dc.deck_id, dc.oracle_id, dc.zone, dc.quantity, c.name, c.layout
            FROM deck_card dc JOIN card c ON c.oracle_id = dc.oracle_id
            WHERE c.layout IN ({_NP_Q})""", _NOT_PLAYABLE).fetchall()
    for deck_id, oid, zone, qty, name, layout in rows:
        front = name.split(" // ")[0]
        real = conn.execute(
            f"""SELECT oracle_id, name FROM card
                WHERE (name = ? OR name LIKE ?) AND layout NOT IN ({_NP_Q})
                ORDER BY length(name) LIMIT 1""",
            (front, front + " // %", *_NOT_PLAYABLE)).fetchone()
        if not real:
            continue
        # The real card may ALREADY be in this zone -- a deck holding both the
        # art card and the land it duplicates is the likeliest shape. Merge
        # rather than collide with the (deck_id, oracle_id, zone) unique index.
        conn.execute(
            """INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)
               VALUES (?,?,?,?)
               ON CONFLICT(deck_id, oracle_id, zone)
               DO UPDATE SET quantity = quantity + excluded.quantity""",
            (deck_id, real[0], zone, qty))
        conn.execute(
            "DELETE FROM deck_card WHERE deck_id=? AND oracle_id=? AND zone=?",
            (deck_id, oid, zone))
        healed.append({"deck_id": deck_id, "zone": zone, "quantity": qty,
                       "from": name, "layout": layout, "to": real[1]})
    if healed:
        conn.commit()
    return healed


def printings(conn: sqlite3.Connection, oracle_ids: list[str]) -> dict:
    """The printing to SHOW for each card: yours if you own one.

    A card has many printings and one `oracle_id` -- Enlightened Tutor has 14 --
    so something has to choose. `deck_card.scryfall_id` is empty (the ManaBox
    import never carried it through to decks) but `collection_item.scryfall_id`
    is populated, so the collection knows which version is in the box. Show
    that one; a player recognises their own card.

    Falling back to the newest non-promo with an image, which is deterministic
    and is roughly what Scryfall itself treats as a card's default face.
    """
    if not oracle_ids:
        return {}
    marks = ",".join("?" * len(oracle_ids))
    owned = {r[0]: r[1] for r in conn.execute(
        f"""SELECT p.oracle_id, ci.scryfall_id FROM collection_item ci
            JOIN corpus.printing p ON p.scryfall_id = ci.scryfall_id
            WHERE p.oracle_id IN ({marks})""", oracle_ids)}
    out: dict[str, dict] = {}
    # THIS printing's price, in the member's market (`prices`); the field was
    # `price_usd` until 2026-12-10.
    col = prices.market(conn).col
    for r in conn.execute(
            f"""SELECT oracle_id, scryfall_id, set_code, set_name,
                       collector_number, rarity, released_at, image_normal,
                       {col} AS price, is_promo
                FROM corpus.printing
                WHERE oracle_id IN ({marks}) AND image_normal IS NOT NULL
                ORDER BY is_promo, released_at DESC""", oracle_ids):
        oid = r["oracle_id"]
        # First row per oracle_id wins the fallback; an owned printing overrides.
        if oid not in out or r["scryfall_id"] == owned.get(oid):
            d = dict(r)
            d["owned"] = r["scryfall_id"] == owned.get(oid)
            if oid in out and not d["owned"]:
                continue
            out[oid] = d
    return out


def cards(conn: sqlite3.Connection, deck_id: int,
          zone: str | None = None) -> list[dict]:
    """The deck's cards, with the roles the active annotation gives them.

    All zones by default. Filtering to `main` made the editor report "94 cards"
    on a deck the header calls 95 -- the commander lives in its own zone, and a
    list you edit from has to show everything that is in the deck.
    """
    from .annotate import SEEN, active_version
    ver = active_version(conn)
    where, params = "dc.deck_id=?", [deck_id]
    if zone is not None:
        where += " AND dc.zone=?"
        params.append(zone)
    rows = conn.execute(
        f"""SELECT dc.oracle_id, dc.quantity, dc.zone, c.name, c.mana_cost,
                   c.type_line, c.mana_value, c.color_identity, c.oracle_text
            FROM deck_card dc JOIN card c USING(oracle_id)
            WHERE {where}
            ORDER BY dc.zone <> 'commander',
                     {LAND}, c.mana_value, c.name""",
        params).fetchall()
    roles: dict[str, list[str]] = {}
    for oid, pred in conn.execute(
            "SELECT oracle_id, predicate FROM card_predicate WHERE version=?", (ver,)):
        if pred != SEEN:
            roles.setdefault(oid, []).append(pred)
    art = printings(conn, [r["oracle_id"] for r in rows])
    # The text and cost a double-faced card keeps only on its faces (see
    # `cardtext`): the row showed Journey to Eternity with no cost at all.
    rows = fill_faces(conn, [dict(r) for r in rows])
    return [r | {"roles": sorted(roles.get(r["oracle_id"], [])),
                 "print": art.get(r["oracle_id"])} for r in rows]


# ------------------------------------------------------------------ import
# A pasted decklist is how a deck arrives from someone who will never run the
# CLI. The dialect zoo is real -- Arena appends "(SET) 123", Archidekt appends
# "*F*" and "[Category]", MTGO prefixes "SB:", Moxfield uses section headers --
# and every marker is noise around the same two facts: a count and a name.

_SECTIONS = {
    "commander": "commander", "commanders": "commander",
    "deck": "main", "mainboard": "main", "main": "main", "maindeck": "main",
    "sideboard": "side", "side": "side",
    # Arena writes a companion under its own header. It lives outside the
    # game in the sideboard, and read as a plain line it landed in `main` --
    # a 61st card in a 60-card deck.
    "companion": "side",
    "maybeboard": "maybe", "maybe": "maybe", "considering": "maybe",
    # Arena's "About" section holds "Name My Deck", which is not a card.
    "about": None,
}

# Order matters: the printing suffix is anchored to the end of the line, so
# the markers that can trail it ("*F*", "[Ramp]", "^Have^", comments) strip
# first.
_LINE_NOISE = (
    # ^Have,#37d67a^ Archidekt labels -- before the comment pass, which would
    # otherwise read the colour's `#` as a comment and leave `^Have,` behind.
    re.compile(r"\^[^^]*\^"),
    re.compile(r"\s*#.*$"),                    # trailing comment
    re.compile(r"\*[A-Za-z]{1,4}\*"),          # *F* foil (*CMDR* handled first)
    re.compile(r"\[[^\]]*\]"),                 # [Ramp] category tags
    # (SET) 123 printing suffix. `★` is a collector number too -- promo and
    # Secret Lair printings export as `(SLD) 123★` -- and without it the
    # suffix did not match, so the whole line failed to resolve.
    re.compile(r"\(\w{2,6}\)\s*[\w★-]*\s*$"),
)

# Archidekt puts the ZONE inside the category tag -- `[Commander{top}]`,
# `[Maybeboard{noDeck}{noPrice}]`, `[Removal,Sideboard{noDeck}]` -- and the
# noise pass above strips every tag. So a pasted Archidekt list put its
# commander, its sideboard and its maybeboard all in `main`: reproduced
# 2026-09-15, three off-colour maybeboard cards became a COLOR_IDENTITY error
# and a bracket 1 -> 3 jump on a deck that contained neither.
_TAG = re.compile(r"\[([^\]]*)\]")
_TAG_ZONES = {"commander": "commander", "commanders": "commander",
              "maybeboard": "maybe", "maybe": "maybe", "considering": "maybe",
              "sideboard": "side", "side": "side"}


def _tag_zone(line: str) -> str | None:
    """The zone an Archidekt category tag names, or None.

    `{noDeck}` on any other category is Archidekt's own "not part of the
    deck" flag (a `Tokens{noDeck}` or `Upgrades{noDeck}` category), so it
    reads as `maybe` -- the one zone that is never measured.
    """
    seen = set()
    for tag in _TAG.findall(line):
        for cat in tag.split(","):
            name = re.sub(r"\{[^}]*\}", "", cat).strip().lower()
            if name in _TAG_ZONES:
                seen.add(_TAG_ZONES[name])
            elif "{nodeck}" in cat.lower():
                seen.add("nodeck")
    for z in ("commander", "maybe", "side"):
        if z in seen:
            return z
    return "maybe" if "nodeck" in seen else None


def create_deck(conn: sqlite3.Connection, name: str, fmt: str,
                source: str = "web") -> int:
    name = (name or "").strip()
    if not name:
        raise EditError("a deck needs a name")
    from .formats import FORMATS
    if fmt not in FORMATS:
        # The format table is the allowlist. It was a hardcoded pair until the
        # builder needed Standard, which is Modern with a different legality
        # window -- exactly the difference formats.py exists to hold.
        raise EditError(f"unknown format {fmt!r}")
    from datetime import datetime, timezone
    # `updated_at` too: the trigger only fires on deck_card, so a deck created
    # and not yet filled would sort as NULL forever.
    now = datetime.now(timezone.utc).isoformat()
    cur = conn.execute(
        "INSERT INTO deck (id, name, format, source, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?)", (_next_deck_id(conn), name, fmt, source, now, now))
    conn.commit()
    return cur.lastrowid


def _next_deck_id(conn: sqlite3.Connection) -> int:
    """An id no deck has ever held. `INTEGER PRIMARY KEY` does NOT give you
    this, and the difference cost a real session.

    Without `AUTOINCREMENT` the column is a rowid alias, and SQLite hands the
    largest free rowid to the next insert -- so deleting the newest deck and
    making another gives the new one the dead deck's id. Measured live: deck
    199 was created, asked about, deleted, and the replacement came back as
    199. The Ask tab scopes its conversation by deck id and skips the reset
    when the id matches (`askbus.focus`), so the FIRST deck's chat surfaced
    under the second one, was posted back as history, and the model -- shown
    a deck that did not contain the cards it could see itself recommending --
    concluded it had got the card names wrong. It had not; the id had.

    A rebuild of `deck` to add AUTOINCREMENT would drag three cascading
    foreign keys through a live personal database for the same guarantee this
    buys in six lines. `MAX(id)` is read alongside the stored mark so a deck
    inserted by a path that does not come through here (the ManaBox and
    Archidekt ingests) cannot leave the sequence behind.
    """
    row = conn.execute(
        "SELECT value FROM user_meta WHERE key='deck_seq'").fetchone()
    mark = int(row[0]) if row and str(row[0]).lstrip("-").isdigit() else 0
    live = conn.execute("SELECT COALESCE(MAX(id), 0) FROM deck").fetchone()[0]
    nxt = max(mark, live) + 1
    conn.execute("INSERT INTO user_meta (key, value) VALUES ('deck_seq', ?)"
                 " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(nxt),))
    return nxt


def parse_decklist(text: str, fmt: str | None = None
                   ) -> list[tuple[int, str, str]]:
    """`(quantity, card name, zone)` per line, tolerant of export dialects.

    Kept separate from resolution so a parse is testable without a corpus.

    `fmt` is only needed for ONE dialect: MTGO's `.txt` export has no headers
    at all -- the maindeck, a blank line, the sideboard -- and Moxfield's
    MTGO-style Commander export does the same with the commander as the last
    line. Both used to land wholly in `main`: a Modern list read as 75 cards,
    a Commander list as 100 cards with no commander. Without `fmt` nothing is
    inferred (see `_trailing_block`).
    """
    out: list[tuple[int, str, str]] = []
    blocks: list[int] = []
    zone = "main"
    block, gap, explicit = 0, False, False
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            gap = True
            continue
        if line.startswith(("#", "//")):
            continue
        header = _SECTIONS.get(line.rstrip(":").strip().lower(), "")
        if header != "":
            zone, explicit = header, True
            continue
        if zone is None:                       # inside About: metadata, not cards
            continue
        z = zone
        if line.upper().startswith("SB:"):
            z, line, explicit = "side", line[3:].strip(), True
        if "*CMDR*" in line.upper():
            z, explicit = "commander", True
            line = re.sub(r"\*CMDR\*", "", line, flags=re.I).strip()
        tagged = _tag_zone(line)
        if tagged:
            z, explicit = tagged, True
        m = re.match(r"^(\d+)\s*[xX]?\s+(.*)$", line)
        qty, name = (int(m.group(1)), m.group(2)) if m else (1, line)
        for noise in _LINE_NOISE:
            name = noise.sub("", name).strip()
        if name:
            if gap and out:
                block += 1
            gap = False
            out.append((qty, name, z))
            blocks.append(block)
    if fmt and not explicit:
        out = _trailing_block(out, blocks, fmt)
    return out


def _trailing_block(out: list[tuple[int, str, str]], blocks: list[int],
                    fmt: str) -> list[tuple[int, str, str]]:
    """Re-zone the last blank-line block of a list that has NO zone markers.

    Deliberately narrow, because a blank line is also how a person groups a
    list by card type, and a guess that moves real cards out of the deck is
    worse than no guess:

    * exactly TWO blocks -- a list grouped creatures / spells / lands is three
      or more and is left alone;
    * Commander-shaped formats: the trailing block is the commander only when
      it is a single card at quantity 1 (Commander has no sideboard, so a
      larger block stays in `main`);
    * constructed: the trailing block is the sideboard only when it fits one
      (`formats.Format.sideboard`, 15) -- "36 spells, blank, 24 lands" is not a
      sideboard.
    """
    from .formats import FORMATS
    rules = FORMATS.get((fmt or "").lower())
    if not rules or not out or len(set(blocks)) != 2:
        return out
    last = blocks[-1]
    tail = [i for i, b in enumerate(blocks) if b == last]
    if rules.has_commander:
        if len(tail) == 1 and out[tail[0]][0] == 1:
            qty, name, _ = out[tail[0]]
            out[tail[0]] = (qty, name, "commander")
        return out
    if rules.sideboard and sum(out[i][0] for i in tail) <= rules.sideboard:
        for i in tail:
            qty, name, _ = out[i]
            out[i] = (qty, name, "side")
    return out


# Arena writes deck metadata in an `About` block, and `_SECTIONS` already maps
# it to None so the lines inside are skipped as the not-cards they are. That
# makes it the free place for a drafted deck's NAME to travel: the model emits
# a header the importer already ignores, and this reads it back out. No new
# dialect, no second parse of the list.
_ABOUT_NAME = re.compile(r"^name\s*:?\s*(.+)$", re.I)


def parse_deck_name(text: str) -> str:
    """The `About` block's `Name` line, or "" if the list carries none.

    Separate from `parse_decklist` because the two answer different questions
    and one of them must keep working when the other finds nothing: a list
    with no About block is a perfectly good list, and a deck named by its
    builder is not more valid than one named by its owner afterwards.
    """
    inside = False
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        key = line.rstrip(":").strip().lower()
        if key in _SECTIONS:
            inside = _SECTIONS[key] is None      # only the About block
            continue
        if not inside:
            continue
        m = _ABOUT_NAME.match(line)
        if m:
            return " ".join(m.group(1).split())[:MAX_DECK_NAME]
    return ""


# ----------------------------------------------------- a list inside words
#
# Brew's one box takes words AND decklists (plans/brew-import.md D45): "help me
# beef this up" above an Arena export, or "a new deck I'm seeing, how do I
# beat it?" below one. `parse_decklist` assumes the whole text IS a list, so
# words would arrive as unresolved card names. This finds the list-shaped runs
# of lines, keeps the words around them, and lets the same parser and resolver
# read each run -- one parser, on the server, so the page never needs its own.
#
# The bar (D45's defaults, agreed 2026-10-16): 8 or more `qty name` lines, of
# which 80% or more resolve. "I'd add 4 Lightning Bolt" is one line; a list
# typed from memory with typos still clears 80%; a column of prices or a
# tournament's standings does not.
LIST_MIN_LINES = 8
LIST_MIN_READ = 0.8
_QTY_LINE = re.compile(r"^\s*(?:SB:\s*)?\d+\s*[xX]?\s+\S")


def _listy(line: str, about: bool) -> bool:
    """Could this line belong to a decklist? A `qty name` line, a section
    header the parser knows, or a line inside Arena's About block."""
    s = line.strip()
    if _QTY_LINE.match(s):
        return True
    if s.rstrip(":").strip().lower() in _SECTIONS:
        return True
    return about and bool(_ABOUT_NAME.match(s))


def find_lists(conn: sqlite3.Connection, text: str, fmt: str | None = None) -> dict:
    """`text` split into words and decklists: {parts, lists, near}.

    `parts` is the text in order, `{"text": str}` or `{"list": i}` (an index
    into `lists`). Each list is {text, name, cards: [{oracle_id, name, zone,
    quantity}], unresolved: [str], main, side, lines, read}. `near` holds the
    runs that LOOKED like a list (8+ `qty name` lines) but resolved under 80%:
    they stay in the words, and the caller says so rather than dropping them.

    A blank line inside a run does not end it -- Arena puts one between `Deck`
    and `Sideboard` -- unless the next written line is not list-shaped.
    """
    lines = (text or "").splitlines()
    runs: list[tuple[int, int]] = []          # [start, end) of list-shaped runs
    i, about = 0, False
    while i < len(lines):
        if not lines[i].strip() or not _listy(lines[i], about):
            i += 1
            continue
        start = i
        while i < len(lines):
            s = lines[i].strip()
            key = s.rstrip(":").strip().lower()
            if key in _SECTIONS:
                about = _SECTIONS[key] is None
            if s and _listy(lines[i], about):
                i += 1
                continue
            if not s:
                j = i
                while j < len(lines) and not lines[j].strip():
                    j += 1
                if j < len(lines) and _listy(lines[j], about):
                    i = j
                    continue
            break
        runs.append((start, i))
        about = False

    parts: list[dict] = []
    lists: list[dict] = []
    near: list[dict] = []
    words: list[str] = []
    cursor = 0

    def flush():
        joined = "\n".join(words).strip("\n")
        if joined.strip():
            parts.append({"text": joined})
        words.clear()

    for start, end in runs:
        block = "\n".join(lines[start:end])
        qty_lines = sum(1 for ln in lines[start:end] if _QTY_LINE.match(ln.strip()))
        if qty_lines < LIST_MIN_LINES:
            continue
        entries = parse_decklist(block, fmt)
        resolved, unresolved = resolve_entries(conn, entries)
        read = len(resolved) / len(entries) if entries else 0.0
        if read < LIST_MIN_READ:
            near.append({"lines": len(entries), "read": len(resolved),
                         "unresolved": unresolved[:12]})
            continue
        words.extend(lines[cursor:start])
        flush()
        merged: dict[tuple[str, str], list] = {}
        for qty, oid, zone, cname in resolved:
            row = merged.setdefault((oid, zone), [cname, 0])
            row[1] += qty
        cards = [{"oracle_id": o, "name": n, "zone": z, "quantity": q}
                 for (o, z), (n, q) in merged.items()]
        lists.append({"text": block, "name": parse_deck_name(block), "cards": cards,
                      "unresolved": unresolved,
                      "main": sum(c["quantity"] for c in cards if c["zone"] == "main"),
                      "side": sum(c["quantity"] for c in cards if c["zone"] == "side"),
                      "lines": len(entries), "read": len(resolved)})
        parts.append({"list": len(lists) - 1})
        cursor = end
    words.extend(lines[cursor:])
    flush()
    return {"parts": parts, "lists": lists, "near": near}


def unique_deck_name(conn: sqlite3.Connection, wanted: str,
                     exclude_id: int | None = None) -> str:
    """`wanted`, or `wanted (2)`, `(3)`... -- whichever is free.

    Lives here because BOTH deck-creating paths need it and only one had it.
    The paste import guarded against a second "Aurelia"; the LLM build did
    not, and this user's file holds decks 193 and 195 **both named Aurelia**,
    same commander, same art, same card count, indistinguishable in the grid.
    A rule enforced on one of two write paths is not enforced.
    """
    wanted = " ".join((wanted or "").split())[:MAX_DECK_NAME] or "New deck"
    sql = "SELECT 1 FROM deck WHERE name=?" + (
        " AND id!=?" if exclude_id is not None else "")
    args = lambda n: (n, exclude_id) if exclude_id is not None else (n,)
    name, i = wanted, 2
    while conn.execute(sql, args(name)).fetchone():
        name, i = f"{wanted} ({i})", i + 1
    return name


# The words `_SECTIONS` reads back, in the order a deck is written down. An
# export nobody can re-import is a screenshot with extra steps, so the headers
# this writes are exactly the headers the parser above already knows.
_ZONE_HEADERS = (("commander", "Commander"), ("main", "Deck"),
                 ("side", "Sideboard"), ("maybe", "Maybeboard"))
assert {z for z, _ in _ZONE_HEADERS} == set(ZONES)


def format_decklist(cards) -> str:
    """A deck as the text every other site accepts, and `parse_decklist`'s
    inverse -- tested as one, because the round trip is the whole point.

    The dialect is the Moxfield/Arena one (`Commander` / `Deck` / `Sideboard`
    headers, `<qty> <name>` lines, a blank line between sections): the four
    places a list from here actually goes -- Moxfield, Archidekt, MTGGoldfish
    and this app's own import box -- all read it, and Arena reads it without
    the `(SET) 123` suffixes it emits.

    Headers only when the deck has more than one zone. A 60-card Modern deck
    with no sideboard is pasted somewhere bare far more often than sectioned,
    and a lone "Deck" line is a header standing for nothing.

    Alphabetical inside a section, NOT the `cards()` sheet order of commander,
    spells by cost, lands last. Two exports of the same 100 cards have to be
    the same 100 lines or diffing "what changed since Tuesday" is unreadable,
    and the sheet order moves a card the moment its mana value is re-read.
    Quantities are summed per name so a name can only appear once per section.
    """
    by: dict[str, dict[str, int]] = {}
    for c in cards:
        z = by.setdefault(c["zone"], {})
        z[c["name"]] = z.get(c["name"], 0) + (c["quantity"] or 0)
    zones = [(z, h) for z, h in _ZONE_HEADERS if by.get(z)]
    blocks = []
    for zone, header in zones:
        lines = [f"{qty} {name}" for name, qty in
                 sorted(by[zone].items(), key=lambda kv: kv[0].casefold())]
        if len(zones) > 1:
            lines.insert(0, header)
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


# A deck name is a heading, not free-form storage: it goes in a page title,
# a browser tab and a tile. Long enough for any real name, short enough that
# the grid cannot be broken by one entry.
MAX_DECK_NAME = 120


def rename_deck(conn: sqlite3.Connection, deck_id: int, name: str) -> dict:
    """Change a deck's name. Returns the old and new, so the caller can say so.

    `_deck` first: renaming a deck that is not this user's must be a 404 from
    the same guard every other mutation uses, not an UPDATE that quietly
    matches no rows and reports success.

    Newlines are stripped rather than rejected, because the way a name gets one
    is a paste, and failing a paste teaches nothing. Everything else is the
    caller's to type.
    """
    row = _deck(conn, deck_id)
    name = " ".join((name or "").split())
    if not name:
        raise EditError("a deck needs a name")
    if len(name) > MAX_DECK_NAME:
        raise EditError(f"a deck name is at most {MAX_DECK_NAME} characters "
                        f"({len(name)} given)")
    was = row["name"]
    if name == was:
        return {"deck_id": deck_id, "name": name, "was": was, "changed": False}
    # Renaming does not touch deck_card, so the trigger cannot see it.
    from datetime import datetime, timezone
    conn.execute("UPDATE deck SET name=?, updated_at=? WHERE id=?",
                 (name, datetime.now(timezone.utc).isoformat(), deck_id))
    conn.commit()
    return {"deck_id": deck_id, "name": name, "was": was, "changed": True}


def delete_deck(conn: sqlite3.Connection, deck_id: int) -> dict:
    """Remove a deck and everything hanging off it.

    One statement is enough: `deck_card` and `finding` both declare
    `ON DELETE CASCADE` and `db._tune` turns foreign keys on, so the rows go
    with it. The counts are read FIRST so the caller can say what it removed
    rather than reporting a bare success.
    """
    row = _deck(conn, deck_id)
    n = conn.execute("SELECT COALESCE(SUM(quantity), 0) FROM deck_card WHERE deck_id=?",
                     (deck_id,)).fetchone()[0]
    conn.execute("DELETE FROM deck WHERE id=?", (deck_id,))
    conn.commit()
    return {"deck_id": deck_id, "name": row["name"], "cards": n}


def resolve_entries(conn: sqlite3.Connection,
                    entries: list[tuple[int, str, str]]
                    ) -> tuple[list[tuple[int, str, str, str]], list[str]]:
    """`(quantity, oracle_id, zone, name)` for the lines the corpus knows, and
    the names it does not.

    Split out of `import_text` so a list can be checked WITHOUT writing
    anything. That is what lets the LLM builder verify a draft in memory: a
    card the model invented fails resolution here in exactly the same way a
    typo does, before any deck exists.
    """
    # `names.index` -- the resolver the tournament ingest uses. This path had
    # its own until 2026-09-15: a plain `dict()` over `card` where the LAST
    # row of a duplicated name won, plus front faces only. Before THAT it
    # admitted tokens (45 names where a real card existed and the token won,
    # 2026-09-12). Measured against the old dict across every playable name,
    # face and tournament spelling (36,468 strings): 919 now resolve that did
    # not -- back faces, `A/B`, MTGO printed names, `Nazgul` for `Nazgûl` --
    # 12 resolve to a different card, every one a duplicated exact name
    # (Unquenchable Fury was landing on its playtest twin), and 4 stop
    # resolving because two cards claim them: `Fire` (`Fire // Ice` and
    # `Start // Fire`), `Start`, `Monster`, `Royal`. Those four come back as
    # unresolved lines, which is the honest answer to an ambiguous name.
    idx = names.index(conn)
    resolved: list[tuple[int, str, str, str]] = []
    unresolved: list[str] = []
    for qty, cname, zone in entries:
        oid = names.resolve_in(idx, cname)
        if oid:
            resolved.append((qty, oid, zone, cname))
        else:
            unresolved.append(cname)
    return resolved, unresolved


def import_text(conn: sqlite3.Connection, name: str, fmt: str,
                text: str) -> dict:
    """Create a deck from a pasted list. All-or-nothing it is NOT: unresolved
    lines are reported back rather than failing the import, because a 99-card
    deck with one typo should arrive as 99 cards and one named complaint."""
    entries = parse_decklist(text, fmt)
    if not entries:
        raise EditError("no cards found in that list")

    resolved, unresolved = resolve_entries(conn, entries)

    deck_id = create_deck(conn, name, fmt)
    merged: dict[tuple[str, str], int] = {}
    commander = None
    for qty, oid, zone, cname in resolved:
        merged[(oid, zone)] = merged.get((oid, zone), 0) + qty
        if zone == "commander" and not commander:
            commander = cname
    conn.executemany(
        "INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
        [(deck_id, o, z, q) for (o, z), q in merged.items()])
    conn.commit()
    return {"deck_id": deck_id, "cards": sum(merged.values()),
            "distinct": len(merged), "unresolved": unresolved,
            "commander": commander}
