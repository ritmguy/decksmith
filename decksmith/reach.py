"""Where a card can live, and finding cards by what they do (plans/brew.md).
Owned by P3a.

Chris, 2026-10-08, on The Theorist, Jace Beleren: read the abilities, and it is
"an obvious control version"; read the cost, "a 4 drop with only 2 blue", so
Dimir, Azorius or Esper. JOB and COST give REACH: the decks a card could live
in. It works for a card with zero decks; the field only says which of those
decks exist yet. Measured that day (scratch count): UU on turn 4 at the engine's
0.9 bar needs 20 blue sources, most of Modern's blue decks run 13-17, and no
Esper control deck exists in the field at all -- an empty spot worth naming.

The return shapes are the docstrings of the matching functions in tools.py.
Every function here only READS (tools.py's retry rule), and the two expensive
readings -- every deck's colours and sources, every card's roles -- are cached
per corpus epoch, the way `mechanics._POP_CACHE` is.

**The 1v1 reading of a Commander role.** The roles were annotated for
Commander, and `roles.ROLES` says so out loud: "An effect that hits ONE
permanent PER PLAYER counts here [removal_mass], not as removal_spot -- at a
multiplayer table it removes several." The Theorist's -2 bounces one creature
per opponent, so it reads `removal_mass`; across a 1v1 table it is one bounce.
Measured 2026-10-08: **125 of the 1,205 `removal_mass` cards legal in a 60-card
format** are per-opponent effects with no sweep in their text, and they are
not obscure -- Sheoldred's Edict runs in 750 Modern decks and Pick Your Poison
in 276. In a two-player format they are read here as `removal_spot`
(`_one_v_one`), and every result that does so says it did. For Theorist that
moves "cards like it" from 106 Modern-legal cards (14 of them played) to 207
(25 played): Jace, the Mind Sculptor, Brazen Borrower and Fire // Ice come in
(33, 103 and 68 decks), and the mass bounces nobody plays (Reduce to Dreams,
Riptide Gearhulk) go out. The annotations themselves are not touched: this is
a reading, said in the result. Kept by Chris, 2026-10-08.
"""
from __future__ import annotations

import difflib
import json
import re
import sqlite3
from itertools import combinations
from statistics import median

from . import db, formats, mana, names, prices
from .annotate import active_version
from .archetypes import GUILD, colour_name
from .cards import _FRONT, is_land
from .cardtext import cost_sql, fill_faces, text_sql
from .names import _NOT_PLAYABLE, _NP_Q
from .roles import ROLES
from .sideboard import MIN_CARD_DECKS, MIN_DECKS
from .tools import ToolError

# --- thresholds ---------------------------------------------------------------
#
# Reused, not invented: an archetype under `sideboard.MIN_DECKS` (25) is
# anecdote, and a count under `MIN_CARD_DECKS` (8) is noise. Both are the
# floors the Sideboard page and the scanner already refuse below.

# A card is "like" the seed when it shares at least this many of the seed's
# roles (all of them, when the seed has fewer). One shared role is every blue
# card-advantage spell at 3-5 mana -- a list of the format's blue decks, not of
# Theorist's job -- and two is where the job shows: for Theorist, 207 Modern-
# legal cards, 25 of them played, led by Teferi, Time Raveler (2,827 decks).
# Grixis Frog drops out of `played_by` altogether -- 2 of its 421 decks run
# one -- because its blue at 3-5 mana is Abhorrent Oculus and Quantum Riddler,
# one shared role each. Its mana would have failed anyway: a median 15 blue
# sources, UU on turn 4 78% of the time (`archetype` reports it).
LIKE_MIN_SHARED = 2
MV_WINDOW = 1
# What the model is SHOWN of like_it; played_by reads the whole set.
LIKE_SHOWN = 12
PLAYED_BY_SHOWN = 12

# A colour belongs to a deck when a playset of its spells needs that colour's
# pips. Read off the pips, not colour identity: the Theorist sketch's own rule
# ("decks running at least 4 copies of blue spells"), and identity puts a deck
# in a colour for a single shock land's sake. Measured on Modern: Esper
# Belcher reads mono-blue (its white and black are 0-3 copies of a splash),
# and Esper Blink reads Esper -- its red is in the lands alone (1% of decks).
# (It was "Yore Blink" until 2026-11-05: the archetype classifier read the
# sideboard, and found High Noon there.)
COLOUR_COPIES = 4

# An archetype is a HOME for the card -- a deck it could slot into today -- when
# most of its decks already play cards like it AND its median mana casts the
# card on time. The two filters are separate (the sketch's finding: Esper
# Belcher passes on mana and fails on job), and Esper Blink is why the second
# one matters: 96% of its 591 decks run Teferi, Time Raveler, at 13 blue
# sources, which casts UU on turn 4 70% of the time (2026-11-05).
HOME_PLAYING = 0.5

SEARCH_MAX = 40
# Slots of a search result kept for cards the field does NOT play (D14: the
# deep cuts are the point). Ordered purely by play, a 20-card search for blue
# card advantage in Modern is twenty cards everyone already runs.
SEARCH_UNPLAYED_SHARE = 0.4

# D15: the Historic field is magic.gg's last 12 months, every deck dated. Other
# formats read their whole ingested window, as every other page does.
FIELD_DAYS = {"historic": 365}
_SOURCE_WORDS = {"mtgo.com_limited_data": "MTGO results (MTGODecklistCache)",
                 "magic.gg": "magic.gg (Arena Championship and Qualifier lists)"}

_RARITY_ORDER = {"common": 0, "uncommon": 1, "rare": 2, "mythic": 3,
                 "special": 4, "bonus": 5}

# --- the 1v1 reading ------------------------------------------------------------
#
# Per-opponent removal, in the words the corpus prints it. Narrow on purpose:
# the measured false positives of a looser pattern were all "half", "a tenth",
# "that many" and "one ... then two ... then three" -- real sweeps that happen
# to start "each player sacrifices".
_PER_OPPONENT = re.compile(
    r"\beach (?:other )?(?:opponent|player) sacrifices (?:a|an|one)\b"
    r"|\bfor each (?:opponent|player)\b[^.]{0,90}?\btarget\b"
    r"|\beach opponent (?:chooses|returns|exiles) (?:a|an)\b"
    r"|\btarget (?:player|opponent) sacrifices (?:a|an)\b", re.I)
_SWEEP = re.compile(
    r"\b(?:destroy|exile|return|sacrifice)s? (?:all|each)\b"
    r"|\ball (?:other )?(?:creatures|permanents|nonland|artifacts|enchantments|attacking)"
    r"|\bto each (?:creature|other creature|non)|deals? (?:\d+|x) damage to each\b"
    r"|\bthe rest\b|\bthat many\b|\bhalf\b|\ba tenth\b|\bvotes?\b"
    r"|sacrifices? (?:two|three|x)\b|\brepeat\b|-\d/-\d|-x/-x"
    r"|sacrifices? an? \w+, an? \w+, an?", re.I)


def _one_v_one(roles: frozenset, text: str | None) -> frozenset:
    """A card's roles at a two-player table. See the module docstring."""
    if "removal_mass" not in roles:
        return roles
    t = text or ""
    if not _PER_OPPONENT.search(t) or _SWEEP.search(t):
        return roles
    return (roles - {"removal_mass"}) | {"removal_spot"}


def _two_player(fmt: str) -> bool:
    """Every 60-card format is played 1v1; Commander is the multiplayer table
    the roles were written at."""
    return not formats.get(fmt).has_commander


_REREAD_NOTE = ("removal_mass is read as removal_spot here: it removes one "
                "permanent per opponent, which is one permanent in a two-player "
                "game (the roles were written for a four-player Commander table)")

# --- caches, per corpus epoch -----------------------------------------------------

_CARD_CACHE: dict = {}
_ROLE_CACHE: dict = {}
_LEGAL_CACHE: dict = {}
_FIELD_CACHE: dict = {}


def _cards(conn: sqlite3.Connection) -> dict[str, tuple]:
    """oracle_id -> (name, cost, mv, identity, type_line, is_land, produced,
    subtypes, source_text, pip_colours, edhrec_rank, cast_colours, legend,
    conditional) for every playable card.

    One read of `card` (~0.4s) instead of a join per deck: the field pass looks
    up 489,473 Modern deck rows, and parsing a JSON column per row was most of
    a 2.4s first draft. `source_text` is kept for lands and producers: the
    fetches `mana.fetch_types` reads, and the front faces `mana.count_sources`
    reads. The last three are what a conditional producer (Mox Amber,
    Reflecting Pool: `mana.conditional`) is read against -- the colours a deck
    casts and the colours of its legends -- with its class, so the field
    pass asks only of the decks holding one.
    """
    key = db.corpus_epoch(conn)
    hit = _CARD_CACHE.get("cards")
    if hit and hit[0] == key:
        return hit[1]
    out: dict[str, tuple] = {}
    idents: dict[str, frozenset] = {}
    for (oid, nm, cost, mv, ci, tl, layout, prod, subs, text, rank, colors, front,
         faces) in conn.execute(
            f"""SELECT c.oracle_id, c.name, {cost_sql('c')}, c.mana_value,
                       c.color_identity, c.type_line, c.layout, c.produced_mana,
                       c.subtypes, {mana.FRONT_TEXT_SQL}, c.edhrec_rank, c.colors,
                       {_FRONT.format(a='c')},
                       -- the face colours `cards.cast_colours` reads: only
                       -- for a back face never cast, or a card with no
                       -- colours of its own (a modal_dfc keeps them per face)
                       CASE WHEN c.layout IN ('transform', 'meld')
                              OR COALESCE(c.colors, '[]') = '[]'
                            THEN {mana.FACE_COLOURS_SQL} END
                FROM card c WHERE c.layout NOT IN ({_NP_Q})""", _NOT_PLAYABLE):
        land = is_land(tl, layout)
        produced = (tuple(x for x in json.loads(prod) if x in mana.COLORS)
                    if prod and prod != "[]" else ())
        pips = frozenset() if land else frozenset().union(
            *(f.keys() for f in mana.faces(cost)))
        ident = idents.get(ci or "")
        if ident is None:
            ident = idents[ci or ""] = frozenset(json.loads(ci or "[]"))
        cond = (mana.conditional(text) if produced and mana._is_conditional(produced, tl, text)
                else None)
        out[oid] = (nm, cost, mv, ident, tl, land, produced,
                    tuple(json.loads(subs or "[]")) if (produced or land) else (),
                    # A fetch's text, or a producer's front face, which
                    # `mana.count_sources` reads to tell a mana ability from
                    # Tamiyo's flipped-side -3 (`mana._casts_as_source`) and a
                    # conditional producer from a free one.
                    text if (land or produced) else None, pips, rank,
                    mana.card_cast_colours(layout, colors, faces or "[]", front),
                    mana.is_legend(tl), cond)
    _CARD_CACHE["cards"] = (key, out)
    return out


def _roles(conn: sqlite3.Connection) -> tuple[dict[str, frozenset], set[str], set[str]]:
    """({oracle_id: roles as annotated}, {annotated oracle_ids}, {oracle_ids
    whose removal_mass is per-opponent}) at `annotate.active_version`."""
    ver = active_version(conn)
    key = (db.corpus_epoch(conn), ver)
    hit = _ROLE_CACHE.get("roles")
    if hit and hit[0] == key:
        return hit[1]
    roles: dict[str, set[str]] = {}
    seen: set[str] = set()
    for oid, pred in conn.execute(
            "SELECT oracle_id, predicate FROM card_predicate WHERE version = ?"
            " AND role IN ('is', 'meta')", (ver,)):
        if pred == "_annotated":
            seen.add(oid)
        elif pred in ROLES:
            roles.setdefault(oid, set()).add(pred)
    per_opp = {oid for oid, text in conn.execute(
        f"""SELECT c.oracle_id, {text_sql('c')} FROM card c
            WHERE c.oracle_id IN (SELECT oracle_id FROM card_predicate
                                  WHERE version = ? AND predicate = 'removal_mass')""",
        (ver,)) if _one_v_one(frozenset({"removal_mass"}), text) != {"removal_mass"}}
    val = ({o: frozenset(r) for o, r in roles.items()}, seen | set(roles), per_opp)
    _ROLE_CACHE["roles"] = (key, val)
    return val


def _reading(conn: sqlite3.Connection, fmt: str):
    """A function oracle_id -> (roles in this format, re-read?)."""
    roles, _, per_opp = _roles(conn)
    two = _two_player(fmt)

    def read(oid: str) -> tuple[frozenset, bool]:
        r = roles.get(oid, frozenset())
        if two and oid in per_opp:
            return (r - {"removal_mass"}) | {"removal_spot"}, True
        return r, False
    return read


def _legal(conn: sqlite3.Connection, fmt: str) -> set[str]:
    """Oracle ids playable in `fmt`. `restricted` is playable (Vintage)."""
    key = (fmt, db.corpus_epoch(conn))
    hit = _LEGAL_CACHE.get(fmt)
    if hit and hit[0] == key:
        return hit[1]
    out = {o for (o,) in conn.execute(
        "SELECT oracle_id FROM legality WHERE format = ?"
        " AND status IN ('legal', 'restricted')", (fmt,))}
    _LEGAL_CACHE[fmt] = (key, out)
    return out


def _obtainable_sql(fmt: str) -> str:
    """Can a player actually get the card, in SQL over `c`.

    One rule, `mechanics.obtainable`: on Arena (Historic) legal is enough --
    922 Historic-legal cards have no USD price because they never had a paper
    printing, 216 of them `A-` rebalances -- and in a paper format no USD price
    on any printing means it cannot be bought. This module carried its own copy
    while the two were built in parallel; two copies of a rule is how one of
    them stops being the rule.
    """
    from .mechanics import obtainable
    return obtainable(fmt)


def _window(fmt: str) -> tuple[str, tuple]:
    """The SQL clause (over `e`) bounding the field's events in time."""
    days = FIELD_DAYS.get(fmt)
    if not days:
        return "", ()
    return " AND e.date >= date('now', ?)", (f"-{days} days",)


class _Field:
    """One format's field, read once per corpus epoch: every deck's archetype,
    colours and colour sources, and how many decks run each card.

    `deck[id]` is (archetype, kind, colours, sources, size, conditional):
    `sources` per colour in `mana.COLORS` order, and `conditional` how many of
    them are conditional producers (`mana.Sources.conditional`), which a
    turn-1 cast leaves out."""
    __slots__ = ("fmt", "n", "deck", "arch", "played", "since", "until", "sources")


def _field(conn: sqlite3.Connection, fmt: str) -> _Field:
    """The field for `fmt`. Cold, ~1.4s for Modern's 15,409 decks (489,473
    rows, 357,002 of them maindeck); after that a dict lookup. Measured cold,
    a whole Theorist reach is 2.2s with the name index warm and 3.0s without;
    warm, 0.05s.

    Sources are `mana.count_sources` per deck -- copies and fetchlands counted
    exactly as the deck page counts them -- so "Azorius Control runs 20 blue
    sources" here and on its own deck page cannot disagree.
    """
    key = (fmt, db.corpus_epoch(conn))
    hit = _FIELD_CACHE.get(fmt)
    if hit and hit[0] == key:
        return hit[1]
    cards = _cards(conn)
    win, wargs = _window(fmt)
    f = _Field()
    f.fmt = fmt
    f.deck, f.arch, f.played = {}, {}, {}
    dates: dict[int, str] = {}
    for did, arch, kind, date in conn.execute(
            f"""SELECT d.id, d.archetype, d.archetype_kind, e.date
                FROM meta_deck d JOIN meta_event e ON e.id = d.event_id
                WHERE e.format = ?{win}""", (fmt, *wargs)):
        f.deck[did] = (arch, kind)
        dates[did] = date or ""
    rows: dict[int, list] = {}
    for did, oid, n, zone in conn.execute(
            f"""SELECT m.deck_id, m.oracle_id, m.count, m.zone
                FROM meta_deck_card m JOIN meta_deck d ON d.id = m.deck_id
                JOIN meta_event e ON e.id = d.event_id
                WHERE e.format = ?{win} AND m.oracle_id IS NOT NULL""", (fmt, *wargs)):
        lst = rows.get(did)
        if lst is None:
            lst = rows[did] = []
        lst.append((oid, n, zone))
    played: dict[str, int] = {}
    # Identical mana bases are common inside an archetype, so a deck's
    # source-relevant rows are counted once per distinct base.
    counted: dict[tuple, tuple] = {}
    for did, (arch, kind) in f.deck.items():
        lst = rows.get(did, ())
        for oid in {r[0] for r in lst}:
            played[oid] = played.get(oid, 0) + 1
        base, need, size, cond = [], {}, 0, False
        for oid, n, zone in lst:
            if zone != "main":
                continue
            size += n
            c = cards.get(oid)
            if c is None:
                continue
            if c[6] or c[5]:                  # produces mana, or is a land
                base.append((oid, n))
                cond = cond or c[13] is not None
            for col in c[9]:
                need[col] = need.get(col, 0) + n
        sig = tuple(sorted(base))
        if cond:
            # A conditional producer reads this deck's colours, exactly as
            # `mana.source_counts` reads a deck page's (`mana.deck_colours`);
            # main only, the zones a field deck has besides its sideboard.
            mains = [cards[o] for o, _, z in lst if z == "main" and o in cards]
            sig = (sig, frozenset().union(*(c[11] for c in mains)),
                   frozenset().union(*(c[11] for c in mains if c[12])))
        hit = counted.get(sig)
        if hit is None:
            base_rows, allowed, legends = sig if cond else (sig, None, None)
            got = mana.count_sources(
                ((n, cards[o][6], cards[o][7], cards[o][4], cards[o][8]) for o, n in base_rows),
                allowed=allowed, legends=legends)
            hit = counted[sig] = (tuple(got[k] for k in mana.COLORS),
                                  tuple(got.conditional[k] for k in mana.COLORS))
        src, csrc = hit
        cols = frozenset(k for k, v in need.items() if v >= COLOUR_COPIES)
        f.deck[did] = (arch, kind, cols, src, size, csrc)
    f.played = played
    for did, (arch, kind, *_rest) in f.deck.items():
        a = f.arch.setdefault(arch, [0, kind, ""])
        a[0] += 1
        a[2] = max(a[2], dates[did])
    f.n = len(f.deck)
    ds = [d for d in dates.values() if d]
    f.since, f.until = (min(ds)[:10], max(ds)[:10]) if ds else (None, None)
    f.sources = tuple(r[0] for r in conn.execute(
        f"""SELECT DISTINCT e.source FROM meta_event e
            WHERE e.format = ?{win} ORDER BY 1""", (fmt, *wargs)))
    _FIELD_CACHE[fmt] = (key, f)
    return f


# --- names and colours ------------------------------------------------------------

def _resolve(conn: sqlite3.Connection, name: str) -> str:
    """Through `names.index`, the one resolver every decklist uses. An unknown
    name is the model's to fix, so it comes back with the closest real names."""
    idx = names.index(conn)
    oid = names.resolve_in(idx, name or "")
    if oid and oid in _cards(conn):
        return oid
    near = _close(conn, idx, name or "")
    hint = f" Did you mean: {'; '.join(near)}?" if near else ""
    raise ToolError(f"no card called {name!r}.{hint} Use the exact English "
                    "card name; a card printed after your training is still "
                    "here if it has been released.")


def _close(conn: sqlite3.Connection, idx: dict[str, str], name: str) -> list[str]:
    """Up to five real card names near `name`. Substring first (a partial
    name -- "Theorist" -- is the commonest miss), most popular first, then
    difflib over the keys sharing a first letter, which keeps it to a few
    thousand comparisons rather than 60k."""
    q = names.fold(" ".join(name.split()))
    if not q:
        return []
    cards = _cards(conn)
    hits: list[str] = []
    if len(q) >= 4:
        hits = sorted((k for k in idx if q in k),
                      key=lambda k: (cards.get(idx[k], (None,) * 11)[10] or 10**9, len(k)))[:5]
    if not hits:
        pool = [k for k in idx if k[:1] == q[:1]]
        hits = difflib.get_close_matches(q, pool, n=5, cutoff=0.75)
    out: list[str] = []
    for k in hits:
        nm = cards.get(idx[k], (None,))[0]
        if nm and nm not in out:
            out.append(nm)
    return out


_GUILD_KEY = {v.lower(): k for k, v in GUILD.items()}


def _parse_colours(colours: str | None) -> frozenset[str]:
    """"UW", "wub", "Esper", "Azorius", "C"/"colourless" -> a colour set."""
    s = (colours or "").strip()
    low = s.lower()
    if low in ("c", "colorless", "colourless", ""):
        return frozenset()
    if low in _GUILD_KEY:
        return frozenset(_GUILD_KEY[low])
    letters = re.sub(r"[\s,/{}+-]", "", s.upper())
    if letters and set(letters) <= set(mana.COLORS):
        return frozenset(letters)
    raise ToolError(f"colours {colours!r} not understood: give letters from "
                    "WUBRG (e.g. \"UW\", \"WUB\"), a guild or shard name "
                    "(\"Azorius\", \"Esper\"), or \"C\" for colourless")


def _key(cols) -> str:
    return "".join(c for c in mana.COLORS if c in cols)


# --- card ---------------------------------------------------------------------------

def card_info(conn: sqlite3.Connection, fmt: str, name: str) -> dict:
    """One card as the model needs it. See `tools.card` for the shape.

    `roles_read` and `mechanics.read` are the honest remainders: no roles on a
    card the annotation pass never saw is not the same claim as "it does
    nothing", and the model has to be able to tell which it is holding.
    """
    oid = _resolve(conn, name)
    row = dict(conn.execute(
        """SELECT oracle_id, name, mana_cost, mana_value, type_line,
                  oracle_text, layout FROM card WHERE oracle_id = ?""",
        (oid,)).fetchone())
    fill_faces(conn, [row])
    _, annotated, _ = _roles(conn)
    roles, reread = _reading(conn, fmt)(oid)

    facts = {"wants": set(), "gives": set(), "hostile": set()}
    read = False
    # An UNCONFIRMED sweep is not stated: `agreed` is Forge's second opinion
    # (sql/013), and `mechanics.fit` reads only the sweeps it agrees with.
    for side, sub, how, broad, shared in conn.execute(
            """SELECT side, subject, how, broad, shared FROM card_mechanic
               WHERE oracle_id = ? AND NOT (how = 'sweeps' AND COALESCE(agreed, 0) = 0)""",
            (oid,)):
        if side == "_read":
            read = True
        elif side in facts:
            tags = ", ".join(t for t, on in (("broad", broad), ("one of several", shared)) if on)
            facts[side].add(f"{sub} ({how}{', ' + tags if tags else ''})")

    status = conn.execute("SELECT status FROM legality WHERE oracle_id = ? AND format = ?",
                          (oid, fmt)).fetchone()
    arena = conn.execute("SELECT 1 FROM legality WHERE oracle_id = ? AND format = 'historic'"
                         " AND status = 'legal'", (oid,)).fetchone() is not None
    mkt = prices.market(conn)
    price = conn.execute(f"SELECT {prices.cheapest_sql(mkt, '?', 'printing', 'p')}",
                         (oid,)).fetchone()[0]
    out = {"name": row["name"], "oracle_id": oid, "mana_cost": row["mana_cost"],
           "mana_value": row["mana_value"], "type_line": row["type_line"],
           "text": row["oracle_text"], "roles": sorted(roles),
           "roles_read": oid in annotated,
           "mechanics": {"read": read, **{k: sorted(v) for k, v in facts.items()}},
           "legal": status[0] if status else "unknown",
           "stats": _stats(conn, oid, row["name"]),
           "rarity": _rarity(conn, oid, arena=fmt == "historic"),
           "price": price, "currency": mkt.code,
           "arena": arena, **_history(conn, fmt, oid, row["name"])}
    if reread:
        out["roles_note"] = _REREAD_NOTE
    if not out["roles_read"]:
        out["roles_note"] = ("the engine has not annotated this card's roles yet: "
                             "read its text and say so")
    return out


def _stats(conn: sqlite3.Connection, oid: str, name: str) -> list[dict]:
    """[{face, power, toughness, loyalty, defense}] for each face that has a
    body, keys present only when printed; [] for a card with none. Brew 218's
    model would not price Traxos, Academy Guardian (2026-10-13) because `card`
    gave no power or toughness -- right not to guess, and the engine held
    1/5 all along. A card with faces reads them face by face, because the
    card row is blank for most of them (Tamiyo is 0/3 front, loyalty 2 back,
    and NULL on the card)."""
    faces = conn.execute("SELECT name, power, toughness, loyalty FROM card_face"
                         " WHERE oracle_id = ? ORDER BY face_index", (oid,)).fetchall()
    card = conn.execute("SELECT power, toughness, loyalty, defense FROM card"
                        " WHERE oracle_id = ?", (oid,)).fetchone()
    rows = ([(f[0], f[1], f[2], f[3], None) for f in faces] if faces
            else [(name, *card)])
    if faces and card[3] is not None:       # a battle's defense is on the card
        rows[0] = (*rows[0][:4], card[3])
    out = []
    for face, *vals in rows:
        got = {k: v for k, v in zip(("power", "toughness", "loyalty", "defense"), vals)
               if v is not None}
        if got:
            out.append({"face": face, **got})
    return out


def _rarity(conn: sqlite3.Connection, oid: str, arena: bool) -> str | None:
    """The LOWEST rarity the card was printed at -- what a player pays to get
    it. On Arena that is the lowest Arena printing, once `printing.games`
    (sql/014) exists and is filled; until the next `ingest printings` the
    column is absent or NULL and every printing counts."""
    clause = ""
    if arena:
        try:
            if conn.execute("SELECT 1 FROM printing WHERE oracle_id = ?"
                            " AND games LIKE '%arena%'", (oid,)).fetchone():
                clause = " AND games LIKE '%arena%'"
        except sqlite3.OperationalError:      # no `games` column yet
            pass
    rs = [r for (r,) in conn.execute(
        f"SELECT DISTINCT rarity FROM printing WHERE oracle_id = ?{clause}", (oid,)) if r]
    return min(rs, key=lambda r: _RARITY_ORDER.get(r, 9)) if rs else None


# --- card history ---------------------------------------------------------------------
#
# Brew 218's model invented Alchemy "reversions" for cards that never had a
# rebalance, and could not find Reality Fracture's cards by their set
# (2026-10-13): what a card's history is -- when and where it was printed,
# whether Arena ever rebalanced it -- the engine holds and the model does not.

_PRINT_CACHE: dict = {}

# Arena reverted every `A-` rebalance on this date and Scryfall deleted them;
# `ingest oracle` retires such a card (`card.retired_at`, sql/015).
REBALANCE_REVERTED = "2026-09-22"


def _arena(fmt: str) -> bool:
    from .mechanics import ARENA_FORMATS
    return (fmt or "").lower() in ARENA_FORMATS


def _firsts(conn: sqlite3.Connection) -> tuple[dict, dict, dict]:
    """({oracle_id: (set_code, set_name, date)} for each card's first
    printing; the same for its first ARENA printing; {set_code: (set_name,
    first date)}), read once per corpus epoch -- 118,795 printings, one scan.

    "First" orders by date, then non-promo before promo, then set code: the
    rule a `ROW_NUMBER() OVER (PARTITION BY oracle_id ...)` would give, kept in
    Python so one pass fills all three. Kappa Cannoneer is the case that
    needs two: Neon Dynasty Commander (nec, 2022-02-18) in paper, Modern
    Horizons 3 (2024) on Arena. Before `printing.games` (sql/014) there is
    no Arena reading and the second map is empty."""
    key = db.corpus_epoch(conn)
    hit = _PRINT_CACHE.get("firsts")
    if hit and hit[0] == key:
        return hit[1]
    try:
        rows = conn.execute("SELECT oracle_id, set_code, set_name, released_at, is_promo,"
                            " games FROM printing").fetchall()
    except sqlite3.OperationalError:          # no `games` column yet
        rows = [(*r, None) for r in conn.execute(
            "SELECT oracle_id, set_code, set_name, released_at, is_promo FROM printing")]
    first: dict[str, tuple] = {}
    on_arena: dict[str, tuple] = {}
    sets: dict[str, list] = {}
    best: dict[str, tuple] = {}
    best_arena: dict[str, tuple] = {}
    for oid, code, sname, date, promo, games in rows:
        if not code:
            continue
        rank = (date or "9999", promo or 0, code)
        val = (code, sname, date)
        if oid not in best or rank < best[oid]:
            best[oid], first[oid] = rank, val
        if games and "arena" in games and (oid not in best_arena or rank < best_arena[oid]):
            best_arena[oid], on_arena[oid] = rank, val
        s = sets.get(code)
        if s is None:
            sets[code] = [sname, date]
        elif date and (not s[1] or date < s[1]):
            s[1] = date
    val3 = (first, on_arena, {k: tuple(v) for k, v in sets.items()})
    _PRINT_CACHE["firsts"] = (key, val3)
    return val3


def _relevant_first(conn: sqlite3.Connection, fmt: str, oid: str) -> tuple | None:
    """The printing that made the card playable HERE: its first Arena
    printing in an Arena format, its first printing anywhere else."""
    first, on_arena, _ = _firsts(conn)
    return (on_arena if _arena(fmt) else first).get(oid)


def _rebalanced(conn: sqlite3.Connection) -> dict[str, str]:
    """{original name: retired `A-` name}. 216 rebalances were retired on
    2026-09-22, 13 of them split or double-faced (`A-Front // A-Back`, which
    the `replace` folds to `Front // Back`); every one of the 216 originals
    is a live card (measured 2026-10-13). `A-Town` is a real card, not a
    rebalance: its `retired_at` is NULL."""
    key = db.corpus_epoch(conn)
    hit = _PRINT_CACHE.get("rebalanced")
    if hit and hit[0] == key:
        return hit[1]
    out = {orig: a for a, orig in conn.execute(
        "SELECT name, replace(name, 'A-', '') FROM card"
        " WHERE name LIKE 'A-%' AND retired_at IS NOT NULL")}
    _PRINT_CACHE["rebalanced"] = (key, out)
    return out


def _history(conn: sqlite3.Connection, fmt: str, oid: str, name: str) -> dict:
    """`card_info`'s history fields: `printed` (the first printing),
    `on_arena` (the first Arena one, Arena formats only), `newer_than_you`
    (the printing that made it playable here is after `CHAT_CUTOFF`) and, in
    an Arena format, `rebalance`: a sentence, always present, because the
    model's own memory of Alchemy is exactly what went wrong."""
    from .advisor import CHAT_CUTOFF
    first, on_arena, _ = _firsts(conn)
    p = first.get(oid)
    out: dict = {"printed": {"set": p[0], "set_name": p[1], "date": p[2]} if p else None}
    rel = p
    if _arena(fmt):
        a = on_arena.get(oid)
        out["on_arena"] = {"set": a[0], "set_name": a[1], "date": a[2]} if a else None
        rel = a or p
        was = _rebalanced(conn).get(name)
        out["rebalance"] = (
            f"An Arena rebalance ({was}) existed and is retired: Arena reverted "
            f"every rebalance on {REBALANCE_REVERTED}, so this original is the live card."
            if was else "No Arena rebalance of this card ever existed.")
    out["newer_than_you"] = bool(rel and rel[2] and rel[2] > CHAT_CUTOFF)
    return out


_SETS_CACHE: dict = {}


def sets_since(conn: sqlite3.Connection, fmt: str, cutoff: str,
               today: str | None = None) -> list[dict]:
    """[{code, name, released}]: the sets first released after `cutoff` and on
    or before `today`, oldest first, that brought at least one card NEW to
    this format -- a card legal in `fmt` whose first printing (its first
    Arena printing, in an Arena format) is in that set.

    "New cards in it", not "any card legal": on 2026-10-13, 40 set codes
    started after 2026-06-30, most of them promo and Secret Lair runs of old
    cards. Four carry a new card legal in Historic: The Hobbit, The Hobbit
    Eternal, Reality Fracture and Reality Fracture Commander. Cached per
    corpus epoch and day: the per-turn context asks every turn."""
    from datetime import date
    today = today or date.today().isoformat()
    key = (fmt, cutoff, today, db.corpus_epoch(conn))
    hit = _SETS_CACHE.get(fmt)
    if hit and hit[0] == key:
        return hit[1]
    first, on_arena, sets = _firsts(conn)
    rel = on_arena if _arena(fmt) else first
    legal = _legal(conn, fmt)
    fresh = {code for code, (_, d) in sets.items() if d and cutoff < d <= today}
    have = {rel[o][0] for o in legal if o in rel and rel[o][0] in fresh}
    out = [{"code": code, "name": sets[code][0], "released": sets[code][1]}
           for code in sorted(have, key=lambda c: (sets[c][1], c))]
    _SETS_CACHE[fmt] = (key, out)
    return out


# --- search -------------------------------------------------------------------------

def _subjects(conn: sqlite3.Connection) -> set[str]:
    key = db.corpus_epoch(conn)
    hit = _CARD_CACHE.get("subjects")
    if hit and hit[0] == key:
        return hit[1]
    out = {s for (s,) in conn.execute(
        "SELECT DISTINCT subject FROM card_mechanic WHERE side <> '_read'")}
    _CARD_CACHE["subjects"] = (key, out)
    return out


def _subject(conn: sqlite3.Connection, s: str) -> tuple[str, ...]:
    """A requested mechanic or type -> the subjects it matches, or ToolError.
    `spellcast` takes in `instant` and `sorcery`, the fold `mechanics` makes
    when it reads a deck (one theme, said once)."""
    known = _subjects(conn)
    k = (s or "").strip().lower()
    for cand in (k, k[:-1] if k.endswith("s") else None,
                 k[:-2] if k.endswith("es") else None):
        if cand and cand in known:
            if cand == "spellcast":
                return ("spellcast", "instant", "sorcery")
            return (cand,)
    raise ToolError(
        f"no mechanic or type called {s!r}. Mechanics: graveyard, death, "
        "sacrifice, lifegain, landfall, spellcast, tokens, counters, etb, "
        "discard, attack" + (", draw" if "draw" in known else "")
        + ". Types: artifact, enchantment, instant, sorcery, planeswalker, "
        "legendary, and subtypes such as Equipment, Aura or a creature type "
        "(Wizard, Zombie).")


def search(conn: sqlite3.Connection, fmt: str, colours: str, *,
           roles=None, gives=None, wants=None, mv_min=None, mv_max=None,
           types=None, text=None, set_code: str | None = None,
           since: str | None = None, limit: int = 20) -> dict:
    """Capability search. See `tools.search` for the shape.

    Ordered by how many of the format's field decks run the card (EDHREC rank
    where there is no field), BUT `SEARCH_UNPLAYED_SHARE` of the slots are kept
    for cards the field has never run, by EDHREC rank. Those are the cards a
    metagame-only builder can never reach (Theorist itself had 0 decks the day
    it was asked about), and D14 says they are the point.

    `set_code` keeps cards with any printing in that set; `since` (a date)
    keeps cards whose printing that made them playable here -- the first
    Arena one in an Arena format, as `card`'s `newer_than_you` reads it -- is
    on or after it. Brew 218's model could not find Reality Fracture by its
    set (2026-10-13). A new set's cards are unplayed, and fill the limit.
    Each result says its `set` and `printed` date, by that same printing.
    """
    from .tools import _as_list
    roles, gives, wants, types = (_as_list(x) for x in (roles, gives, wants, types))
    allowed = _parse_colours(colours)
    want_roles = [r.strip().lower() for r in roles or [] if r and r.strip()]
    bad = [r for r in want_roles if r not in ROLES]
    if bad:
        raise ToolError(f"unknown role(s) {bad}; the roles are: "
                        + ", ".join(sorted(ROLES)))
    gives_s = [_subject(conn, s) for s in gives or [] if s]
    wants_s = [_subject(conn, s) for s in wants or [] if s]
    limit = max(1, min(int(limit or 20), SEARCH_MAX))

    where = [f"c.layout NOT IN ({_NP_Q})",
             "EXISTS (SELECT 1 FROM legality l WHERE l.oracle_id = c.oracle_id"
             " AND l.format = ? AND l.status IN ('legal', 'restricted'))",
             _obtainable_sql(fmt),
             "NOT EXISTS (SELECT 1 FROM json_each(c.color_identity) je"
             " WHERE instr(?, je.value) = 0)"]
    args: list = [*_NOT_PLAYABLE, fmt, _key(allowed)]
    if mv_min is not None:
        where.append("c.mana_value >= ?"); args.append(mv_min)
    if mv_max is not None:
        where.append("c.mana_value <= ?"); args.append(mv_max)
    for t in types or []:
        if t and t.strip():
            where.append("c.type_line LIKE ?"); args.append(f"%{t.strip()}%")
    if text and text.strip():
        where.append(f"({text_sql('c')} LIKE ? COLLATE NOCASE)")
        args.append(f"%{text.strip()}%")
    code = (set_code or "").strip().lower()
    if code:
        where.append("EXISTS (SELECT 1 FROM printing p WHERE p.oracle_id = c.oracle_id"
                     " AND lower(p.set_code) = ?)")
        args.append(code)
    since = (since or "").strip() or None
    # Broad wants ("artifact or creature") never qualify, as in
    # `mechanics.suggest`: a search for artifact payoffs that offers Deadly
    # Dispute is the text search this layer exists to beat.
    for side, groups in (("gives", gives_s), ("wants", wants_s)):
        for subs in groups:
            marks = ",".join("?" * len(subs))
            where.append(f"""EXISTS (SELECT 1 FROM card_mechanic m
                WHERE m.oracle_id = c.oracle_id AND m.side = ?
                  AND m.subject IN ({marks}) AND m.broad = 0)""")
            args += [side, *subs]
    rows = conn.execute(
        f"""SELECT c.oracle_id, c.name, {cost_sql('c')} AS cost, c.type_line,
                   c.edhrec_rank FROM card c WHERE {' AND '.join(where)}""",
        args).fetchall()

    read = _reading(conn, fmt)
    _, annotated, _ = _roles(conn)
    field = _field(conn, fmt)
    played = field.played if field.n else {}
    first, on_arena, _ = _firsts(conn)
    rel = on_arena if _arena(fmt) else first
    hits = []
    for oid, nm, cost, tl, rank in rows:
        r, reread = read(oid)
        if not set(want_roles) <= r:
            continue
        if since and not (rel.get(oid) and (rel[oid][2] or "") >= since):
            continue
        hits.append((oid, nm, cost, tl, rank, r, reread, played.get(oid, 0)))
    ranked_by = (f"decks in the {formats.get(fmt).name} field ({field.n})"
                 if field.n else "EDHREC rank (no field for this format)")

    def by_rank(h):
        return (h[4] is None, h[4] or 0, h[1])

    def pick(group: list, n: int) -> list:
        # The share RESERVES slots for unplayed cards and never caps them:
        # when too few played cards match -- every new set, under `set` or
        # `since` -- the unplayed fill the rest of the limit.
        on_ = sorted((h for h in group if h[7]), key=lambda h: (-h[7], *by_rank(h)))
        off_ = sorted((h for h in group if not h[7]), key=by_rank)
        keep = min(len(off_), max(1, round(n * SEARCH_UNPLAYED_SHARE))) if field.n else len(off_)
        got = on_[:n - keep]
        return got + off_[:n - len(got)]
    on = [h for h in hits if h[7]]
    off = [h for h in hits if not h[7]]
    if code:
        # A set's own cards before its reprints: asked for Reality Fracture,
        # the 268 cards new in it come before the Islands and Opts it also
        # prints, which led a plain ranking (Island, 49 Historic decks).
        new = [h for h in hits if (rel.get(h[0]) or ("",))[0].lower() == code]
        again = [h for h in hits if (rel.get(h[0]) or ("",))[0].lower() != code]
        picks = pick(new, limit)
        picks += pick(again, limit - len(picks)) if len(picks) < limit else []
    else:
        picks = pick(hits, limit)
    out = []
    for oid, nm, cost, tl, rank, r, reread, n in picks:
        why = [", ".join(sorted(set(want_roles) or r))
               or ("no roles" if oid in annotated else "roles not annotated yet")]
        if field.n:
            why.append(f"in {n} of {field.n} field decks" if n else "unplayed in the field")
        if reread:
            why.append("removal_mass read as removal_spot (one per opponent)")
        p = rel.get(oid) or first.get(oid)
        out.append({"name": nm, "mana_cost": cost, "type_line": tl,
                    "roles": sorted(r), "decks": n, "why": "; ".join(why),
                    "set": p[0] if p else None, "printed": p[2] if p else None})
    notes = []
    # `total` alone was not enough: brew 218's model asked for 40 of Reality
    # Fracture's 102 WU cards, got 40, and told the player "I read all 102"
    # (2026-10-13). What it did NOT see is said in words, first.
    if len(out) < len(hits):
        notes.append(f"showing {len(out)} of {len(hits)}: the other "
                     f"{len(hits) - len(out)} were not returned (at most {SEARCH_MAX} "
                     "per search); narrow with types, roles, mv_min/mv_max or text "
                     "to see them")
    if field.n and off:
        notes.append(f"{len(off)} of the {len(hits)} matches have never been "
                     "played in this field; some are kept on purpose")
    if gives_s or wants_s:
        # `card_mechanic` is read from magic.db, which stops at 2026-09-11
        # (`mechanics.themes`' `unread`), until P2's reading pass covers the
        # sets after it. A card it never read cannot match, which is not the
        # same as not doing the thing.
        notes.append("gives/wants only find cards the engine has read; a newer "
                     "card can still do it -- look it up with `card`")
    return {"cards": out, "shown": len(out), "total": len(hits),
            "played": len(on), "unplayed": len(off), "ranked_by": ranked_by,
            "note": "; ".join(notes) or None}


# --- reach --------------------------------------------------------------------------

def _like_it(conn: sqlite3.Connection, fmt: str, oid: str,
             seed_roles: frozenset) -> list[tuple[str, frozenset]]:
    """[(oracle_id, shared roles)]: legal cards sharing the seed's job at mana
    value +/- MV_WINDOW and sharing a colour (any colour, for a colourless
    seed). Lands are not "like" a spell."""
    if not seed_roles:
        return []
    cards, legal, read = _cards(conn), _legal(conn, fmt), _reading(conn, fmt)
    raw, _, _ = _roles(conn)
    _, _, mv, ident, *_ = cards[oid]
    mv = mv or 0
    need = min(LIKE_MIN_SHARED, len(seed_roles))
    out = []
    for o in raw:
        if o == oid or o not in legal or o not in cards:
            continue
        nm, cost, cmv, cident, tl, land, *_ = cards[o]
        if land or abs((cmv or 0) - mv) > MV_WINDOW:
            continue
        if ident and not (cident & ident):
            continue
        shared = read(o)[0] & seed_roles
        if len(shared) >= need:
            out.append((o, shared))
    return out


def _named(kind: str | None) -> bool:
    """A real archetype, as against a bucket. MTGO's decks are named by the
    Badaro matcher (`archetype`) or dropped in a colour bucket (`fallback`,
    `unmatched`); magic.gg's carry WotC's own label as `archetype` (P1 used
    that kind rather than `wotc` so every per-archetype path reads them)."""
    return kind is not None and kind not in ("fallback", "unmatched")


def _p_on_time(pips: dict[str, int], turn: int, src: dict[str, float], pop: int) -> float:
    """P(every coloured pip by `turn`), as the worst colour -- `mana.castability`'s rule."""
    if not pips:
        return 1.0
    seen = mana.cards_seen(turn)
    return min(mana.p_have(k, seen, int(src.get(c, 0)), pop) for c, k in pips.items())


def reach(conn: sqlite3.Connection, fmt: str, card: str) -> dict:
    """The engine's reading of a card's job and where it can live (D14).

    JOB is `like_it`: cards sharing its roles. COST is the pips and the
    sources they need. REACH is the two read against the field:

      `played_by`  the archetypes whose decks run cards like it, with the
                   median sources of the card's colours across those decks
                   and P(casting it on time) at that median. `home` marks the
                   ones it could slot into today (HOME_PLAYING and the 0.9 bar).
      `open`       2-3 colour combinations holding the card's colours where no
                   NAMED archetype is a home, and where the field shows the
                   mana can be built: at least MIN_CARD_DECKS decks in those
                   colours (or more colours, which is harder) already reach
                   the sources the card needs.

    Only a named archetype closes a spot. A colour fallback ("Esper
    GenericControl") is a similarity bucket, not an archetype --
    `archetypes.candidates` will not offer one as a choice either -- so it is
    named in the `why` as the nearest thing to an occupant, never counted as
    one.
    """
    oid = _resolve(conn, card)
    cards = _cards(conn)
    nm, cost, mv, ident, tl, *_ = cards[oid]
    pips = mana.pips(cost)
    turn = max(1, int(mv or 1))
    roles, reread = _reading(conn, fmt)(oid)
    _, annotated, _ = _roles(conn)
    rules = formats.get(fmt)
    notes = []
    if reread:
        notes.append(_REREAD_NOTE)
    if oid not in annotated:
        notes.append("the engine has not annotated this card's roles, so it "
                     "cannot find cards like it: read its text")

    like = _like_it(conn, fmt, oid, roles)
    field = _field(conn, fmt)
    seen = mana.cards_seen(turn)
    need = {c: mana.sources_needed(k, seen, rules.deck_size) for c, k in pips.items()}

    # Per deck: copies of like-it cards it runs, maindeck.
    per_deck: dict[int, int] = {}
    per_card: dict[str, dict[str, int]] = {}
    ids = [o for o, _ in like]
    if ids and field.n:
        marks = ",".join("?" * len(ids))
        for did, o, n in conn.execute(
                f"""SELECT deck_id, oracle_id, count FROM meta_deck_card
                    WHERE zone = 'main' AND oracle_id IN ({marks})""", ids):
            if did not in field.deck:
                continue
            per_deck[did] = per_deck.get(did, 0) + n
            arch = field.deck[did][0]
            per_card.setdefault(arch, {})
            per_card[arch][o] = per_card[arch].get(o, 0) + 1

    # --- played_by
    by_arch: dict[str, list[int]] = {}
    for did in per_deck:
        by_arch.setdefault(field.deck[did][0], []).append(did)
    played_by = []
    for arch, dids in by_arch.items():
        # An unclassified deck has no archetype to live in.
        if arch is None or len(dids) < MIN_CARD_DECKS:
            continue
        n_arch, kind, last = field.arch[arch]
        decks = [field.deck[d] for d in dids]
        cols = frozenset(c for c in mana.COLORS
                         if sum(c in d[2] for d in decks) * 2 >= len(decks))
        # Turn 1 leaves out conditional producers, as `mana.castability` does.
        med = {c: median(d[3][i] - (d[5][i] if turn == 1 else 0) for d in decks)
               for c in pips for i in (mana.COLORS.index(c),)}
        pop = int(median(d[4] for d in decks)) or rules.deck_size
        p = _p_on_time(pips, turn, med, pop)
        playing = len(dids) / n_arch
        home = (_named(kind) and n_arch >= MIN_DECKS
                and playing >= HOME_PLAYING and p >= mana.TARGET)
        top = sorted(per_card.get(arch, {}).items(), key=lambda x: -x[1])[:3]
        played_by.append({
            "archetype": arch, "kind": kind, "colours": _key(cols),
            "decks": n_arch, "share": round(n_arch / field.n, 4),
            "playing": round(playing, 3),
            "per_deck": round(sum(per_deck[d] for d in dids) / n_arch, 2),
            "sources_median": {c: (int(v) if v == int(v) else v) for c, v in med.items()},
            "castable": round(p, 3), "home": home,
            "plays": [cards[o][0] for o, _ in top],
            "reliable": n_arch >= MIN_DECKS})
    played_by.sort(key=lambda r: (not r["home"], -r["playing"] * r["decks"]))

    # --- open
    open_ = _open(field, pips, ident, need, played_by) if field.n else []

    # Most played first; where the field is silent (every card in Historic
    # today, and every unplayed card anywhere), the closest job first, then
    # EDHREC's rank -- the only popularity a card with no decks has.
    shown = sorted(like, key=lambda x: (-field.played.get(x[0], 0), -len(x[1]),
                                        cards[x[0]][10] or 10**9,
                                        cards[x[0]][0]))[:LIKE_SHOWN]
    out = {"card": nm, "cost": cost, "mana_value": mv, "turn": turn,
           "pips": pips, "needs": need, "roles": sorted(roles),
           "like_it": [{"name": cards[o][0], "mana_cost": cards[o][1],
                        "roles": sorted(sh), "decks": field.played.get(o, 0)}
                       for o, sh in shown],
           "like_it_total": len(like),
           "like_it_played": sum(1 for o, _ in like if field.played.get(o)),
           "played_by": played_by[:PLAYED_BY_SHOWN],
           "open": open_,
           "reliable": field.n >= MIN_DECKS and bool(like),
           "population": field.n}
    if not field.n:
        notes.append(f"no {rules.name} field is held yet, so nothing can be said "
                     "about which decks exist; the reading of the job still stands")
    elif field.n < MIN_DECKS:
        notes.append(f"the {rules.name} field is {field.n} decks, under the "
                     f"{MIN_DECKS}-deck floor: shares and medians are anecdote")
    if notes:
        out["notes"] = notes
    return out


def _open(field: _Field, pips: dict[str, int], ident: frozenset,
          need: dict[str, int], played_by: list[dict]) -> list[dict]:
    """Colour combinations with room for a deck built around the card."""
    base = frozenset(pips)
    combos = [frozenset(c) for k in (2, 3) for c in combinations(mana.COLORS, k)
              if base <= set(c) and (base or not ident or ident & set(c))]
    homes = {r["colours"] for r in played_by if r["home"]}
    out = []
    for cs in combos:
        key = _key(cs)
        if key in homes:
            continue
        # The mana: decks holding these colours (or more) that already reach
        # what the card needs. More colours is harder, so a WUBG deck at 20
        # blue sources is evidence a WUB one can get there too.
        wide = [d for d in field.deck.values() if cs <= d[2]]
        reach_n = sum(1 for d in wide
                      if all(d[3][mana.COLORS.index(c)] >= n for c, n in need.items()))
        if reach_n < MIN_CARD_DECKS:
            continue
        near = [r for r in played_by if r["colours"] == key]
        out.append({"colours": key, "name": colour_name(cs),
                    "why": _open_why(cs, need, near, reach_n, len(wide)),
                    "mana": {"decks": len(wide), "reaching": reach_n},
                    "nearest": [r["archetype"] for r in near][:3]})
    out.sort(key=lambda r: (len(r["colours"]), -bool(r["nearest"]),
                            -r["mana"]["reaching"]))
    return out


def _short_of_home(r: dict) -> str:
    """Why a played_by row is not a home, in the order the tests apply."""
    if r["castable"] < mana.TARGET:
        src = ", ".join(f"{v} {c}" for c, v in r["sources_median"].items())
        return f"casts it on time {r['castable']:.0%} at a median {src} sources"
    if r["playing"] < HOME_PLAYING:
        return f"only {r['playing']:.0%} of its decks do"
    return f"{r['decks']} decks is too few to call it a home"


def _open_why(cs: frozenset, need: dict[str, int], near: list[dict],
              reach_n: int, wide: int) -> str:
    name = colour_name(cs)
    named = [r for r in near if _named(r["kind"])]
    buckets = [r for r in near if not _named(r["kind"])]
    parts = ["; ".join(f"{r['archetype']} ({r['decks']} decks) plays cards like "
                       f"it, but {_short_of_home(r)}" for r in named)
             if named else f"No named {name} archetype plays cards like it"]
    if buckets:
        parts.append("Closest unnamed: " + "; ".join(
            f"{round(r['playing'] * r['decks'])} {r['archetype']} decks"
            for r in buckets) + " (colour fallbacks, not archetypes)")
    want = " and ".join(f"{n}+ {c}" for c, n in need.items()) or "enough"
    parts.append(f"The mana exists: {reach_n} of the {wide} field decks in these "
                 f"colours or more already run {want} sources")
    return f"{name}. " + ". ".join(parts) + "."


# --- the field ----------------------------------------------------------------------

def field(conn: sqlite3.Connection, fmt: str) -> dict:
    """The format's field. See `tools.field` for the shape.

    Shares are of every deck held (classified or not), the denominator
    `sideboard.field_weights` uses, so the numbers match the Sideboard page.
    Each archetype carries its own `reliable` and the date it was last seen:
    Historic's field is a handful of dated events (D15), and "12% of the
    field" means something different from a deck last seen eleven months ago.
    """
    rules = formats.get(fmt)
    f = _field(conn, fmt)
    archs = sorted(f.arch.items(), key=lambda x: -x[1][0]) if f.n else []
    shown = archs[:30]
    out = {"format": rules.name, "decks": f.n,
           "archetypes": [{"name": a, "share": round(n / f.n, 4), "decks": n,
                           "kind": kind, "last_seen": (last or "")[:10] or None,
                           "reliable": n >= MIN_DECKS}
                          for a, (n, kind, last) in shown if a is not None],
           "since": f.since, "until": f.until,
           "source": ", ".join(_SOURCE_WORDS.get(s, s) for s in f.sources) or None,
           "reliable": f.n >= MIN_DECKS}
    if len(archs) > len(shown):
        out["others"] = {"archetypes": len(archs) - len(shown),
                         "decks": sum(n for _, (n, _, _) in archs[len(shown):])}
    if fmt in FIELD_DAYS:
        out["window_days"] = FIELD_DAYS[fmt]
    if not f.n:
        out["note"] = (f"no {rules.name} tournament decks are held: the engine "
                       "cannot say what the field plays")
    elif f.n < MIN_DECKS:
        out["note"] = (f"{f.n} decks is under the {MIN_DECKS}-deck floor: "
                       "shares are anecdote")
    return out


def _arch_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def archetype(conn: sqlite3.Connection, fmt: str, name: str) -> dict:
    """One archetype's typical list. See `tools.archetype` for the shape.

    Matched on case and separators only (`sideboard._key`'s rule: nobody types
    `GoryoReanimator` from memory). Anything looser is a guess, so a miss is a
    ToolError carrying the near names -- every archetype holding all the words
    asked for, so "Esper Control" finds "Esper GenericControl" -- and the
    format's biggest archetypes.

    Cards are named as the corpus names them, not as MTGO spelled them in the
    list (`Wear/Tear`), so every name here resolves through `card`.
    """
    f = _field(conn, fmt)
    rules = formats.get(fmt)
    k = _arch_key(name)
    hit = next((a for a in f.arch if a and _arch_key(a) == k), None)
    if hit is None:
        if not f.n:
            raise ToolError(f"no {rules.name} field is held, so there are no "
                            "archetypes to look up")
        words = re.findall(r"[a-z0-9]+", (name or "").lower())
        by_size = [a for a, _ in sorted(f.arch.items(), key=lambda x: -x[1][0]) if a]
        near = [a for a in by_size if words and all(w in _arch_key(a) for w in words)]
        raise ToolError(f"no {rules.name} archetype called {name!r}."
                        + (f" Close: {'; '.join(near[:8])}." if near else "")
                        + f" The biggest: {'; '.join(by_size[:25])}.")
    n, kind, last = f.arch[hit]
    win, wargs = _window(fmt)
    names_ = _cards(conn)
    cards = []
    for zone, cap in (("main", 45), ("side", 25)):
        for oid, raw, decks, avg in conn.execute(
                f"""SELECT m.oracle_id, MIN(m.card_name), COUNT(DISTINCT m.deck_id),
                           SUM(m.count) * 1.0 / COUNT(DISTINCT m.deck_id)
                    FROM meta_deck_card m JOIN meta_deck d ON d.id = m.deck_id
                    JOIN meta_event e ON e.id = d.event_id
                    WHERE e.format = ?{win} AND d.archetype = ? AND m.zone = ?
                    GROUP BY COALESCE(m.oracle_id, m.card_name)
                    ORDER BY 3 DESC, 2 LIMIT ?""",
                (fmt, *wargs, hit, zone, cap)):
            # A card in under a tenth of the lists is one player's choice, not
            # the archetype's -- and with fewer than MIN_CARD_DECKS behind it,
            # not even a pattern.
            if decks / n < 0.10 or decks < min(MIN_CARD_DECKS, n):
                continue
            cards.append({"name": names_.get(oid, (raw,))[0],
                          "play_rate": round(decks / n, 3),
                          "avg_copies": round(avg, 2), "zone": zone})
    decks = [d for d in f.deck.values() if d[0] == hit]
    cols = frozenset(c for c in mana.COLORS
                     if sum(c in d[2] for d in decks) * 2 >= len(decks))
    # The archetype's own colours only. A fetch counts toward every colour it
    # can find, so Azorius Control reads a median 10 RED sources off Arid Mesa
    # and Scalding Tarn reaching its one Steam Vents -- true, and noise here.
    med = {c: median(d[3][mana.COLORS.index(c)] for d in decks)
           for c in mana.COLORS if c in cols}
    return {"name": hit, "kind": kind, "decks": n,
            "share": round(n / f.n, 4) if f.n else 0,
            "colours": _key(cols),
            "sources_median": {c: (int(v) if v == int(v) else v) for c, v in med.items()},
            "last_seen": (last or "")[:10] or None,
            "cards": cards, "reliable": n >= MIN_DECKS}
