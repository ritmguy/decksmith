"""One real list behind a field archetype (plans/field-lists.md, D1-D7).

The Sideboard page's field bars say "Eldrazi, 12.4%". This module answers
"show me one", and the answer is the archetype's most TYPICAL recent list,
not its newest and not its "winningest". Measured 2026-11-06 over the five
biggest Modern archetypes, 14-day window (typicality is the percentile among
the window's lists, 100 = most typical):

    archetype (lists)       newest list: typicality, main cards off the mean
    Eldrazi (163)           32, 7     -> the most typical is 3 off
    Boros Energy (45)       23, 4     -> 2 off
    Affinity (66)           42, 8     -> 6 off
    Izzet Aggro (43)        50, 11    -> 8 off
    GoryoReanimator (18)    12, 5     -> 3 off

The newest list is luck: Boros Energy's last ten ran from the 0th to the 98th
percentile, and Eldrazi carries minority builds (37 of 340 lists in 30 days
run Thought-Knot Seer, 6 are Through the Breach) that the newest can be. A
"winningest" pick cannot be measured: every published list is a League 5-0
or a Challenge top-32, so ranking by result only picks a source.

The pick is always a REAL 75 someone played: it imports as-is and carries a
player, an event and a link. A list of rounded mean copies is a deck nobody
played, and it can half-merge two flex packages.
"""
from __future__ import annotations

import math
import re
import sqlite3
from collections import defaultdict

from . import sheet
from .sideboard import MIN_CARD_DECKS, MIN_DECKS

# Days back from the format's newest event, widened while the window holds
# fewer than MIN_DECKS lists; None is every list. Over 30 days Boros Energy's
# pick was from Oct 5; over 14 it is from Nov 1 -- the centre stays current.
WINDOWS = (14, 30, None)

# A main-deck card counts twice a sideboard card: the main deck is what makes
# a list the archetype, and the sideboard varies more from player to player.
ZONE_WEIGHT = {"main": 2.0, "side": 1.0}

# The "<Colour> Unknown" piles (`unmatched`, 25 names and 411 Modern decks)
# are mixtures, not a deck, so they have no list to show. `fallback` IS a
# deck: Badaro's common-card definitions, which is where Affinity (1,304
# Modern decks, third in the field) is filed (D6, as the build found it).
LISTED_KINDS = ("archetype", "fallback")

Key = tuple[str, str]          # (zone, oracle_id or "name:<raw name>")


def _key(zone: str, oracle_id: str | None, raw: str) -> Key:
    # An unresolved name is still a card a player wrote down, so it takes
    # part in the measure under its raw name rather than being dropped.
    return (zone, oracle_id or f"name:{raw}")


def typicality(lists: dict[int, dict[Key, int]]) -> dict[int, float]:
    """{list id: cosine similarity of its copy counts to the pool's mean}.

    Weighted by zone (ZONE_WEIGHT). 1.0 is a list that IS the average
    shape; a list from another build of the archetype sits far lower
    (Eldrazi's Through the Breach lists score ~0.3)."""
    n = len(lists)
    if not n:
        return {}
    mean: dict[Key, float] = defaultdict(float)
    for cards in lists.values():
        for k, q in cards.items():
            mean[k] += q / n
    w = lambda k: ZONE_WEIGHT.get(k[0], 1.0)  # noqa: E731
    mnorm = math.sqrt(sum((w(k) * v) ** 2 for k, v in mean.items()))
    out = {}
    for lid, cards in lists.items():
        norm = math.sqrt(sum((w(k) * q) ** 2 for k, q in cards.items()))
        dot = sum(w(k) ** 2 * q * mean[k] for k, q in cards.items())
        out[lid] = dot / (mnorm * norm) if mnorm and norm else 0.0
    return out


def pick(lists: dict[int, dict[Key, int]], dates: dict[int, str]) -> int | None:
    """The most typical list. A tie goes to the newer list, then the higher
    id -- a fixed answer, so the page cannot show two lists on two loads."""
    sims = typicality(lists)
    if not sims:
        return None
    return max(sims, key=lambda i: (round(sims[i], 12), dates.get(i, ""), i))


def flex(chosen: dict[Key, int], lists: dict[int, dict[Key, int]]) -> set[Key]:
    """The chosen list's cards that fewer than half of the pool play, in the
    same zone: the player's own choices, not the archetype's core. The
    complement of `manabase._archetype_cores`' "at least half its lists"."""
    n = len(lists)
    seen: dict[Key, int] = defaultdict(int)
    for cards in lists.values():
        for k in cards:
            seen[k] += 1
    return {k for k in chosen if seen[k] * 2 < n}


def result_label(result: str | None) -> str | None:
    """MTGO's result as a person says it. Its Challenge pages print "23th
    Place" and "31th Place" (both in the live corpus), so the ordinal is
    rebuilt from the number rather than shown as published."""
    if not result:
        return None
    m = re.fullmatch(r"\s*(\d+)\w*\s+place\s*", result, re.I)
    if not m:
        return result.strip()
    n = int(m.group(1))
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix} place"


def _pool(conn: sqlite3.Connection, fmt: str, archetype: str, since: str | None):
    """{deck id: {key: copies}} and the decks' own rows, for one window."""
    win = " AND e.date >= ?" if since else ""
    args = (fmt, archetype, *LISTED_KINDS) + ((since,) if since else ())
    marks = ",".join("?" * len(LISTED_KINDS))
    lists: dict[int, dict[Key, int]] = defaultdict(dict)
    for did, raw, oid, zone, q in conn.execute(
            f"""SELECT m.deck_id, m.card_name, m.oracle_id, m.zone, m.count
                FROM meta_deck_card m JOIN meta_deck d ON d.id = m.deck_id
                JOIN meta_event e ON e.id = d.event_id
                WHERE e.format = ? AND d.archetype = ?
                  AND d.archetype_kind IN ({marks}){win}""", args):
        k = _key(zone, oid, raw)
        lists[did][k] = lists[did].get(k, 0) + (q or 0)
    return dict(lists)


def representative(conn: sqlite3.Connection, fmt: str, archetype: str) -> dict | None:
    """The list the field modal shows, or None when the archetype has no
    list in this format (or is an "<Colour> Unknown" pile).

    `window_days` is 14, 30 or None (every list), the first holding at least
    MIN_DECKS lists. `typical` is False under MIN_CARD_DECKS: the list is
    still the most typical by the same measure, but "most typical of 3" is
    not a claim worth making, and neither is "fewer than half of 3 play it",
    so no card is marked flex."""
    newest = conn.execute(
        "SELECT MAX(date) FROM meta_event WHERE format = ?", (fmt,)).fetchone()[0]
    if not newest:
        return None
    lists: dict = {}
    window = None
    for window in WINDOWS:
        since = None
        if window is not None:
            since = conn.execute("SELECT date(?, ?)",
                                 (newest, f"-{window} days")).fetchone()[0]
        lists = _pool(conn, fmt, archetype, since)
        if len(lists) >= MIN_DECKS:
            break
    if not lists:
        return None

    ids = list(lists)
    marks = ",".join("?" * len(ids))
    rows = {r[0]: r for r in conn.execute(
        f"""SELECT d.id, d.player, d.result, d.anchor_uri, e.name, e.date
            FROM meta_deck d JOIN meta_event e ON e.id = d.event_id
            WHERE d.id IN ({marks})""", ids)}
    dates = {i: rows[i][5] or "" for i in ids}
    chosen = pick(lists, dates)
    typical = len(lists) >= MIN_CARD_DECKS
    marked = flex(lists[chosen], lists) if typical else set()

    cards = []
    for raw, oid, zone, q, name, type_line, cost in conn.execute(
            """SELECT m.card_name, m.oracle_id, m.zone, m.count,
                      c.name, c.type_line, c.mana_cost
               FROM meta_deck_card m LEFT JOIN card c ON c.oracle_id = m.oracle_id
               WHERE m.deck_id = ?""", (chosen,)):
        cards.append({"name": name or raw, "oracle_id": oid, "zone": zone,
                      "quantity": q, "mana_cost": cost,
                      # An unresolved card files under "Other", not a crash
                      # in `sheet.bucket`'s type-line read.
                      "type_line": type_line or "",
                      "flex": _key(zone, oid, raw) in marked})
    # Two raw spellings of one card (a printed name and the Oracle one) are
    # one line in a list.
    merged: dict[tuple, dict] = {}
    for c in cards:
        k = (c["zone"], c["oracle_id"] or c["name"])
        if k in merged:
            merged[k]["quantity"] += c["quantity"]
        else:
            merged[k] = c
    cards = sorted(merged.values(), key=lambda c: c["name"].casefold())
    groups = [{"label": g["label"], "n": g["n"],
               "cards": [{k: c[k] for k in ("name", "oracle_id", "quantity",
                                            "mana_cost", "flex")}
                         for c in g["cards"]]}
              for g in sheet.groups(cards)]

    d = rows[chosen]
    url = d[3] if d[3] and str(d[3]).startswith(("https://", "http://")) else None
    return {"format": fmt, "archetype": archetype,
            "window_days": window, "pool": len(lists), "typical": typical,
            "since": min(dates.values())[:10] if dates else None,
            "deck": {"id": chosen, "player": d[1], "event": d[4],
                     "date": (d[5] or "")[:10], "result": result_label(d[2]),
                     "url": url},
            "groups": groups,
            "flex": {z: sum(1 for c in cards if c["zone"] == z and c["flex"])
                     for z in ("main", "side")}}


def decklist(conn: sqlite3.Connection, meta_deck_id: int) -> tuple[str, str, str] | None:
    """(format, archetype, text) for importing one field list, or None.

    The text is `edit.format_decklist`'s, which is `parse_decklist`'s tested
    inverse, so the import goes through the paste path unchanged and reports
    an unresolved line exactly as a paste would. Names are the corpus's own
    where the card resolved, which is the spelling the parser reads back."""
    from .edit import format_decklist
    head = conn.execute(
        """SELECT e.format, d.archetype FROM meta_deck d
           JOIN meta_event e ON e.id = d.event_id WHERE d.id = ?""",
        (meta_deck_id,)).fetchone()
    if not head:
        return None
    rows = conn.execute(
        """SELECT COALESCE(c.name, m.card_name), m.zone, m.count
           FROM meta_deck_card m LEFT JOIN card c ON c.oracle_id = m.oracle_id
           WHERE m.deck_id = ?""", (meta_deck_id,)).fetchall()
    text = format_decklist([{"name": n, "zone": z, "quantity": q} for n, z, q in rows])
    return head[0], head[1], text
