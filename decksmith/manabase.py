"""The land base a 60-card draft's own spells ask for (plans/brew.md). Owned by
P3b.

Maths, not judgment, so the engine computes it and the model does not guess
it: colour sources from `mana.sources_needed` over each spell's pips and mana
value, the land count from the curve and the archetype's population where one
exists, and real lands legal in the format, ranked by play. `manafix` answers
"this deck is short"; this answers "what should the lands be" for a deck that
has none yet.

**Sources.** Every nonland spell's pips at its mana value, against the library
the deck is being built TO (`measure.target_library`: 60, not the 16 cards a
core holds), at `mana.TARGET`. The requirement per colour is the MAX over the
spells, not an average: the mana has to cast the hardest card, and a deck
with one UU four-drop needs 20 blue sources however many one-pip spells sit
beside it (plans/brew.md, measured 2026-10-08: 1 blue pip by turn 4 needs 12,
UU needs 20). Uncapped, unlike `manafix.deficits`: that one is choosing which
lands to buy for a finished deck; this is telling a builder what the card
costs, and the honest answer for UU on turn 4 is 20.

**Land count.** Two estimates, and the population one wins where it exists:

  * the ARCHETYPE -- the median land count of the deck's own archetype in the
    field (`audit.archetype_baselines`), when the matcher is sure of it or a
    person declared it and it has `role_budget.MIN_FIELD_N` decks;
  * the CURVE -- the median land count of the field's decks whose average
    cost sits within `CURVE_WINDOW` of this one's.

The curve is read off neighbours rather than a fitted line because the line
is not there in every format. Measured 2026-10-08 over complete maindecks,
average cost per distinct nonland card (the strip's unit): Standard, 6,615
decks, lands = 18.24 + 1.98 x avg, R^2 0.23; Modern, 15,409 decks, R^2 0.06 --
Modern's neighbour medians read 18 at an average of 1.0-1.5 and 21-23 all the
way from 1.75 to 4.0, because free and cost-reduced spells sit at the top of
its curve. A line fit to that predicts nothing; the neighbours' median says
what the field does.
The Standard line survives only as the fallback for a corpus with no field.
Constructed decks run 18-26 lands (`LAND_RANGE`), and the count is held there.

**Candidates.** Lands legal in the format that make a colour the spells need,
and no colour they don't (a Watery Grave is not a blue source for an Azorius
deck so much as a black one it cannot use); any-colour lands and fetches are
kept, a fetch being worth the basic types it can find. Ranked by how often the
decks most like this one play them -- see `_POPULATIONS` -- and `ranking` says
which population that was, because Historic's own field is magic.gg's thin,
dated one (D15).
"""
from __future__ import annotations

import json
import sqlite3
import statistics as st
from collections import Counter

from . import archetypes, audit, db, formats, mana, role_budget
from .cards import land_sql, nonland_sql
from .cardtext import cost_sql, text_sql
from .formats import SIZE_ZONES
from .manafix import _and, _costed_source, _tapped_penalty, colour_name, colours
from .names import _NOT_PLAYABLE, _NP_Q
from .tools import ToolError

LAND = land_sql("c")
NONLAND = nonland_sql("c")

# Where the constructed field sits, 2026-10-08: Modern p10-p90 18-24 over
# 15,409 decks, Standard 20-26 over 6,615 (its control decks run 26).
LAND_RANGE = (18, 26)

# How close an average cost has to be to count as "a curve like this one".
# Half a mana wide in all: narrow enough that Standard's medians still climb
# across it (21 at 1.5, 22 at 2.0, 23 at 2.5, 24 at 3.0, 26 at 3.25), wide
# enough that one format's field fills it -- 1,152 Modern decks sit within
# 0.25 of an average of 1.0, the thinnest window that format has.
CURVE_WINDOW = 0.25

# The no-field fallback: Standard's fitted line (see the module docstring).
_FALLBACK_LINE = (18.24, 1.98)

_TYPE_COLOUR = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R",
                "Forest": "G"}

CANDIDATES = 24


def _clamp(n: float, rules: formats.Format) -> int:
    if rules.has_commander:
        return int(round(n))
    lo, hi = LAND_RANGE
    return max(lo, min(hi, int(round(n))))


# --------------------------------------------------------------- sources

def _spells(conn: sqlite3.Connection, deck_id: int) -> list[tuple[str, str, float]]:
    """(name, cost, mana value) for the deck's nonland spells. The cost is
    filled from the faces (`cardtext.cost_sql`): a transform card keeps its
    cost on its front face only, and a NULL cost would read as free."""
    marks = ",".join("?" * len(SIZE_ZONES))
    return [(r[0], r[1], r[2]) for r in conn.execute(
        f"""SELECT c.name, {cost_sql('c')}, c.mana_value
            FROM deck_card dc JOIN card c USING(oracle_id)
            WHERE dc.deck_id=? AND dc.zone IN ({marks}) AND {NONLAND}""",
        (deck_id, *SIZE_ZONES))]


def sources_needed(spells: list[tuple[str, str, float]], pop: int
                   ) -> tuple[dict[str, int], dict[str, dict]]:
    """({colour: sources}, {colour: the spell that sets it}).

    A card is judged by its EASIEST face, as `mana.castability` judges it --
    an adventure's or a split card's other half is a choice, not a second
    cost. Hybrid and Phyrexian pips ask for nothing (`mana._face_pips`).
    """
    need: dict[str, int] = {}
    why: dict[str, dict] = {}
    for name, cost, mv in spells:
        turn = max(1, int(mv or 1))
        seen = mana.cards_seen(turn)
        best: dict[str, tuple[int, int]] | None = None
        for face in mana.faces(cost):
            if not face:
                continue
            req = {c: (mana.sources_needed(k, seen, pop), k) for c, k in face.items()}
            if best is None or max(v[0] for v in req.values()) < max(v[0] for v in best.values()):
                best = req
        for c, (n, k) in (best or {}).items():
            if n > need.get(c, 0):
                need[c] = n
                why[c] = {"card": name, "pips": c * k, "turn": turn}
    order = {c: i for i, c in enumerate(mana.COLORS)}
    need = dict(sorted(need.items(), key=lambda kv: order[kv[0]]))
    return need, {c: why[c] for c in need}


# ------------------------------------------------------------ land count

def _field_formats(conn: sqlite3.Connection) -> list[str]:
    """Every 60-card field format with decks ingested, so a format with none
    (Historic, today) can borrow what the rest of constructed does."""
    have = {r[0] for r in conn.execute("SELECT DISTINCT format FROM meta_event")}
    return [k for k, f in formats.FORMATS.items()
            if f.population == formats.FIELD and k in have]


def _curve_estimate(conn: sqlite3.Connection, fmt: str, avg: float
                    ) -> tuple[int, int, str, bool]:
    """(median lands, decks, words, from its own format) among field decks
    with a curve like this one: the deck's own format first, every ingested
    field when its own has fewer than `role_budget.MIN_FIELD_N` such decks,
    and the fallback line (0 decks) when there is no field at all."""
    name = formats.get(fmt).name
    near = lambda rows: [r["lands"] for r in rows if abs(r["avg_mv"] - avg) <= CURVE_WINDOW]
    own = near(audit._field_rows(conn, fmt)) if fmt in _field_formats(conn) else []
    if len(own) >= role_budget.MIN_FIELD_N:
        return (int(round(st.median(own))), len(own),
                f"{len(own):,} {name} decks with an average cost near {avg:.2f}", True)
    others = [f for f in _field_formats(conn) if f != fmt]
    pooled = own + [x for f in others for x in near(audit._field_rows(conn, f))]
    if len(pooled) >= role_budget.MIN_FIELD_N:
        where = _and([formats.get(f).name for f in others])
        return (int(round(st.median(pooled))), len(pooled),
                f"{len(pooled):,} tournament decks ({where}) with an average cost "
                f"near {avg:.2f}; {name} has {len(own)} of its own", False)
    a, b = _FALLBACK_LINE
    return (int(round(a + b * avg)), 0,
            f"no tournament field to read it from, so Standard's line: "
            f"{a} + {b} x average cost {avg:.2f}", False)


# The nearest field archetype is said beside the land estimate only when its
# lists share at least this much of the deck's nonland cards, by copies.
NEAREST_MIN_OVERLAP = 0.25

_CORE_CACHE: dict = {}


def _archetype_cores(conn: sqlite3.Connection, fmt: str) -> dict[str, tuple]:
    """{archetype: (decks, {oracle_id of a card in at least half its lists},
    median lands of its complete lists)} for the named archetypes of one
    format's field. Colour buckets and unmatched decks are not archetypes
    (`audit.archetype_baselines`' rule). Cached on `corpus_epoch`."""
    key = (fmt, db.corpus_epoch(conn))
    if key in _CORE_CACHE:
        return _CORE_CACHE[key]
    decks: dict[int, list] = {}
    for did, arch, oid, n, land in conn.execute(
            f"""SELECT d.id, d.archetype, m.oracle_id, m.count, {LAND}
                FROM meta_deck_card m JOIN meta_deck d ON d.id = m.deck_id
                JOIN meta_event e ON e.id = d.event_id
                JOIN card c ON c.oracle_id = m.oracle_id
                WHERE e.format = ? AND m.zone = 'main'
                  AND d.archetype IS NOT NULL AND d.archetype_kind = 'archetype'""",
            (fmt,)):
        d = decks.get(did)
        if d is None:
            d = decks[did] = [arch, 0, 0, set()]
        d[2] += n or 0
        if land:
            d[1] += n or 0
        else:
            d[3].add(oid)
    by_arch: dict[str, list] = {}
    for arch, lands, size, cards in decks.values():
        by_arch.setdefault(arch, []).append((lands, size, cards))
    out: dict[str, tuple] = {}
    for arch, rows in by_arch.items():
        seen = Counter(o for _, _, cards in rows for o in cards)
        core = frozenset(o for o, k in seen.items() if k * 2 >= len(rows))
        # Complete lists only, as `audit._field_rows` counts them.
        full = [lands for lands, size, _ in rows if size >= 55] or [r[0] for r in rows]
        out[arch] = (len(rows), core, st.median(full))
    for k in [k for k in _CORE_CACHE if k[0] == fmt]:
        del _CORE_CACHE[k]
    _CORE_CACHE[key] = out
    return out


def nearest_archetype(conn: sqlite3.Connection, deck_id: int, fmt: str, *,
                      own: str | None) -> dict | None:
    """{name, decks, lands, overlap, reliable}: the field archetype in the
    deck's format, any colours, whose core -- the cards in at least half of
    its lists -- holds the most of this deck's nonland copies; None under
    `NEAREST_MIN_OVERLAP` or with no field.

    `own` is the deck's own archetype when it classified confidently
    ("archetype" or "declared"), else None. It wins an exact tie and nothing
    else. Required, so a caller cannot fall back to the deck-count tie-break
    without saying so: that fallback is what named Mardu Energy for deck 194.

    Said BESIDE the land estimate, never used for it. Historic has no
    archetype definitions, so every Historic deck classifies `unavailable`
    and its land count falls to the pooled curve line: brew 218 got 21, from
    3,158 Modern and Standard decks, where Historic's own Izzet Affinity --
    the deck it was built from -- runs a median 18. Five decks is not a
    population (`reliable` needs `role_budget.MIN_FIELD_N`), but it is the
    nearest thing to one and the model should see it."""
    cores = _archetype_cores(conn, fmt)
    if not cores:
        return None
    marks = ",".join("?" * len(SIZE_ZONES))
    mine = conn.execute(
        f"""SELECT dc.oracle_id, SUM(dc.quantity) FROM deck_card dc
            JOIN card c USING(oracle_id)
            WHERE dc.deck_id = ? AND dc.zone IN ({marks}) AND {NONLAND}
            GROUP BY dc.oracle_id""", (deck_id, *SIZE_ZONES)).fetchall()
    total = sum(q for _, q in mine)
    if not total:
        return None
    have = {o for o, _ in mine}
    # Chosen by overlap times the share of the archetype's core the deck
    # holds: overlap alone favours the archetype with the widest core. Deck
    # 194 (Boros Energy, 461 decks) read 97% inside Mardu Energy's core --
    # Mardu plays every Boros card and its black ones too -- and the black
    # half it lacks is what the second factor sees.
    #
    # Ties are exact, not rare. Measured 2026-11-05: Boros Energy (521 decks)
    # and Mardu Energy (985) have the SAME 11-card core, so deck 194 scored
    # 0.974 against both, bit for bit, and the deck-count tie-break named
    # Mardu -- which runs 22 lands to Boros's 23 -- for a deck that classifies
    # as Boros. (The cores match because 870 of Mardu's 985 lists cast no black
    # maindeck spell: a sideboard Surgical Extraction, {B/P}, puts black in
    # their colour identity, and `archetypes.assign` names the colours.) So on a
    # tie in score the deck's own archetype wins; otherwise overlap, then deck
    # count, as before.
    scored = []
    for arch, (n, core, lands) in cores.items():
        overlap = sum(q for o, q in mine if o in core) / total
        held = len(core & have) / len(core) if core else 0.0
        scored.append((overlap * held, own is not None and arch == own,
                       overlap, n, arch, lands))
    best = max(scored, default=None)
    if not best or best[2] < NEAREST_MIN_OVERLAP:
        return None
    _, _, overlap, n, arch, lands = best
    return {"name": arch, "decks": n, "lands": int(round(lands)),
            "overlap": round(overlap, 2), "reliable": n >= role_budget.MIN_FIELD_N}


def land_count(conn: sqlite3.Connection, deck_id: int) -> dict:
    """{lands, basis, estimates: {archetype, curve, nearest}, population,
    reliable, why} -- how many lands, and which population said so.
    `nearest` (`nearest_archetype`) is shown, not used."""
    fmt = conn.execute("SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()[0]
    rules = formats.get(fmt)
    s = audit.deck_stats(conn, deck_id, fmt=fmt)
    if rules.has_commander:
        b = audit.baselines(conn, fmt)
        n = b.get("n") or 0
        # No precons loaded: their median when last measured (38.0, audit.py,
        # 2026-09-02), said as a default rather than as a population.
        lands = _clamp(b["lands"], rules) if n else 38
        return {"lands": lands, "basis": "precons" if n else "default",
                "estimates": {"archetype": None, "curve": None, "nearest": None},
                "population": n, "reliable": n >= audit.MIN_POPULATION,
                "why": (f"the median of {audit._population(b, 'lands')}" if n
                        else "no Commander population loaded")}

    arch = None
    cls = archetypes.classify_deck(conn, deck_id, fmt)
    if cls["kind"] in ("archetype", "declared"):
        ab = audit.archetype_baselines(conn, fmt, cls["archetype"])
        if ab:
            arch = (int(round(ab["lands"])), ab["n"], f"the median of {ab['label']}")
    has_spells = conn.execute(
        f"""SELECT 1 FROM deck_card dc JOIN card c USING(oracle_id) WHERE dc.deck_id=?
            AND dc.zone IN ({','.join('?' * len(SIZE_ZONES))}) AND {NONLAND}""",
        (deck_id, *SIZE_ZONES)).fetchone()
    curve = _curve_estimate(conn, fmt, s["avg_mv"]) if has_spells else None
    # Reliable when a population of this deck's own format said it: its
    # archetype, or its own decks with this curve. A borrowed format and the
    # fallback line are estimates, and say so.
    if arch:
        lands, n, why, basis = arch[0], arch[1], arch[2], "archetype"
        reliable = True
    elif curve:
        lands, n, why, own = curve
        basis, reliable = ("curve" if n else "formula"), own
    else:
        base = audit.baselines(conn, fmt)
        n = base.get("n") or 0
        lands = base["lands"] if n else sum(LAND_RANGE) / 2
        why = (f"no spells yet, so the median of {base['label']}" if n
               else "no spells and no field yet, so the middle of 18-26")
        basis, reliable = "format", False
    # The same two kinds that may read the archetype's median above.
    own = cls["archetype"] if cls["kind"] in ("archetype", "declared") else None
    near = nearest_archetype(conn, deck_id, fmt, own=own) if has_spells else None
    if near and not (arch and cls.get("archetype") == near["name"]):
        why += (f"; the nearest field archetype, {near['name']} ({near['decks']} "
                f"decks, {near['overlap']:.0%} overlap), runs {near['lands']}")
    return {"lands": _clamp(lands, rules), "basis": basis,
            "estimates": {"archetype": arch[0] if arch else None,
                          "curve": curve[0] if curve else None,
                          "nearest": near},
            "population": n, "reliable": reliable, "why": why}


# ------------------------------------------------------------ candidates

_FIELD_CACHE: dict = {}


def _field_lands(conn: sqlite3.Connection, fmt: str
                 ) -> tuple[dict[int, frozenset], dict[int, list[str]]]:
    """({deck: its colours}, {deck: the lands in its maindeck}) for one
    format's field. A deck's colours are its nonland cards' colour identity,
    so a land never makes a deck look like a colour it does not cast.
    Cached on `corpus_epoch`: ~2s cold for Modern's 15,409 decks."""
    key = (fmt, db.corpus_epoch(conn))
    if key in _FIELD_CACHE:
        return _FIELD_CACHE[key]
    scope = """FROM meta_deck_card m JOIN meta_deck d ON d.id = m.deck_id
               JOIN meta_event e ON e.id = d.event_id
               JOIN card c ON c.oracle_id = m.oracle_id
               WHERE e.format = ? AND m.zone = 'main'"""
    has = ", ".join(f"MAX(c.color_identity LIKE '%\"{c}\"%')" for c in mana.COLORS)
    cols = {r[0]: frozenset(c for c, f in zip(mana.COLORS, r[1:]) if f)
            for r in conn.execute(f"SELECT m.deck_id, {has} {scope} AND {NONLAND}"
                                  " GROUP BY m.deck_id", (fmt,))}
    lands: dict[int, list[str]] = {}
    for did, oid in conn.execute(f"SELECT m.deck_id, m.oracle_id {scope} AND {LAND}", (fmt,)):
        lands.setdefault(did, []).append(oid)
    for k in [k for k in _FIELD_CACHE if k[0] == fmt]:
        del _FIELD_CACHE[k]
    _FIELD_CACHE[key] = (cols, lands)
    return cols, lands


# Who to rank lands by, first match with `role_budget.MIN_FIELD_N` decks:
# decks of exactly these colours in this format, then any that cast these
# colours and more, then the same two across every ingested field (Historic
# borrowing Modern and Standard), then whole fields. Measured 2026-10-08:
# 3,927 Modern decks cast white and blue; Flooded Strand is in 84% of them
# and Hallowed Fountain 72%, where format-wide they trail every Boros land.
_POPULATIONS = (("own", "exact"), ("own", "superset"), ("all", "exact"),
                ("all", "superset"), ("own", "any"), ("all", "any"))


def _play(conn: sqlite3.Connection, fmt: str, need: set[str]
          ) -> tuple[Counter, int, str] | None:
    """(decks running each land, population size, words) for the first
    population in `_POPULATIONS` big enough to rank by, or None."""
    fields = _field_formats(conn)
    if not fields:
        return None
    want = frozenset(need)
    cache = {f: _field_lands(conn, f) for f in fields}
    name = formats.get(fmt).name
    for scope, match in _POPULATIONS:
        fs = [fmt] if scope == "own" else fields
        fs = [f for f in fs if f in cache]
        ok = {"exact": lambda c: c == want, "superset": lambda c: c >= want,
              "any": lambda c: True}[match]
        pop = [(f, d) for f in fs for d, c in cache[f][0].items() if ok(c)]
        if len(pop) < role_budget.MIN_FIELD_N:
            continue
        counts = Counter(o for f, d in pop for o in set(cache[f][1].get(d, ())))
        where = name if scope == "own" else _and([formats.get(f).name for f in fs])
        who = {"exact": f"that cast exactly {colours(''.join(sorted(want, key='WUBRG'.index)))}",
               "superset": f"that cast {colours(''.join(sorted(want, key='WUBRG'.index)))} and more",
               "any": "of every colour"}[match]
        words = f"by play in the {len(pop):,} {where} tournament decks {who}"
        if scope == "all" and fmt not in fields:
            words += f" ({name} has no field of its own loaded)"
        elif scope == "all":
            words += f" (too few {name} decks of these colours to rank by)"
        return counts, len(pop), words
    return None


def _tapped_word(text: str | None) -> str | None:
    pen = _tapped_penalty(text)
    return {1.0: "tapped", 0.5: "tapped unless", 0.25: "pay 2 life"}.get(pen)


def candidates(conn: sqlite3.Connection, deck_id: int, need: set[str],
               limit: int = CANDIDATES) -> tuple[list[dict], str]:
    """Real lands for these colours, legal in the deck's format, ranked, and
    the words for how they were ranked."""
    fmt = conn.execute("SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()[0]
    rules = formats.get(fmt)
    if not need:
        return [], "no coloured spells yet, so no colours to make"
    # Main and command zone (brew-merge E1): what the deck plays, whatever
    # leads it -- the same zones `formats.SIZE_ZONES` counts.
    in_deck = dict(conn.execute(
        "SELECT oracle_id, SUM(quantity) FROM deck_card WHERE deck_id=?"
        " AND zone IN ('main', 'commander') GROUP BY oracle_id", (deck_id,)))
    rows = conn.execute(f"""
        SELECT c.oracle_id, c.name, c.produced_mana, {text_sql('c')} text, c.edhrec_rank
        FROM card c JOIN legality l ON l.oracle_id = c.oracle_id
        WHERE l.format = ? AND l.status = 'legal' AND {LAND}
          AND c.layout NOT IN ({_NP_Q})""", (fmt, *_NOT_PLAYABLE)).fetchall()
    out = []
    for oid, name, produced, text, rank in rows:
        makes = {c for c in json.loads(produced or "[]") if c in mana.COLORS}
        fetch = False
        if not makes:
            found = mana.fetch_types(text)
            if not found:
                continue
            makes, fetch = {_TYPE_COLOUR[t] for t in found[0]}, True
        hit = makes & need
        # An off-colour dual is a land for a different deck. Any-colour lands
        # (City of Brass, Mana Confluence) and fetches -- whose other land
        # type is merely one this deck does not fetch -- are not.
        if not hit or (makes - need and len(makes) < 5 and not fetch):
            continue
        out.append({"oracle_id": oid, "name": name,
                    "produces": "".join(c for c in mana.COLORS if c in hit),
                    "fetch": fetch, "tapped": _tapped_word(text),
                    "in_deck": in_deck.get(oid, 0), "_rank": rank,
                    "_score": (len(hit) * 2.0 - _tapped_penalty(text)
                               - (2.5 if _costed_source(text) else 0.0))})

    play = _play(conn, fmt, need) if rules.population == formats.FIELD else None
    if play:
        counts, n, words = play
        for c in out:
            c["play_rate"] = round(counts.get(c["oracle_id"], 0) / n, 3)
        out.sort(key=lambda c: (-c["play_rate"], -c["_score"], c["name"]))
    else:
        # Commander has no field: EDHREC's rank IS its measure of play.
        # A 60-card format with no field at all ranks on the land itself.
        for c in out:
            c["play_rate"] = None
        if rules.population == formats.FIELD:
            words = "no tournament field loaded: by colours made, then entering untapped"
            out.sort(key=lambda c: (-c["_score"], c["name"]))
        else:
            words = "by EDHREC rank"
            out.sort(key=lambda c: (c["_rank"] is None, c["_rank"] or 0, -c["_score"]))
    for c in out:
        del c["_rank"], c["_score"]
    return out[:limit], words


# ---------------------------------------------------------------- the tool

def manabase(conn: sqlite3.Connection, deck_id: int,
             lands: int | None = None) -> dict:
    """{lands, sources: {colour: need}, candidates: [{name, produces,
    play_rate}], note} (tools.manabase), plus the working: `basis` and
    `estimates` (where the count came from), `have` (sources now),
    `driven_by` (the spell that sets each colour's number), `multicolour`
    (see below), `ranking`, `library`, `target`, `population` and
    `reliable`. `lands` overrides the count ("what if 24?").

    `multicolour` is how many colours the lands must make BEYOND one each to
    reach every colour's number at once: the sum of the needs minus the
    lands. In two colours it is the number of duals. It can exceed the land
    count -- Standard's Jeskai Control, deck 211, asks 64 sources of 26 lands
    -- and then two colours per land is not enough, which the note says.
    These are the numbers at `mana.TARGET` on curve, on the play, with no
    mulligan: mana.py calls that bar strict, and the note says so too.
    """
    from .measure import _deck_row, target_library
    row = _deck_row(conn, deck_id)
    rules = formats.get(row["format"])
    pop = target_library(conn, deck_id, rules)
    if lands is not None and not (0 <= int(lands) <= pop):
        raise ToolError(f"lands must be between 0 and {pop}, not {lands}")

    need, driven = sources_needed(_spells(conn, deck_id), pop)
    count = land_count(conn, deck_id)
    chosen = int(lands) if lands is not None else count["lands"]
    have = mana.source_counts(conn, deck_id)
    cands, ranking = candidates(conn, deck_id, set(need))
    multi = max(0, sum(need.values()) - chosen) if len(need) > 1 else 0

    # The note is the answer in one paragraph, for a model that reads it
    # first and the working only if it has to.
    parts = [f"{chosen} lands"
             + (f" (you asked; {count['why']} says {count['lands']})"
                if lands is not None else f": {count['why']}")]
    if need:
        parts.append("; ".join(
            f"{colour_name(c)} needs {n} sources ({driven[c]['card']}: "
            f"{driven[c]['pips']} by turn {driven[c]['turn']})"
            for c, n in need.items())
            + f", to cast on curve {mana.TARGET:.0%} of the time on the play, a strict bar")
        short = [c for c, n in need.items() if n > chosen]
        if short:
            parts.append(f"more {' and '.join(colour_name(c) for c in short)} sources "
                         f"than lands: only mana creatures or rocks can close that")
        if multi and multi <= chosen:
            parts.append(f"at least {multi} of the lands must make two of these colours")
        elif multi:
            parts.append(f"even every land making two of these colours leaves "
                         f"{multi - chosen} short: it takes lands that make three or more")
    else:
        parts.append("no coloured spells yet, so no colour requirements")
    parts.append(f"lands ranked {ranking}")
    return {"lands": chosen, "basis": "asked" if lands is not None else count["basis"],
            "estimates": count["estimates"],
            "sources": need, "have": {c: have.get(c, 0) for c in need},
            "driven_by": driven, "multicolour": multi,
            "candidates": cands, "ranking": ranking,
            "library": pop, "target": mana.TARGET,
            "population": count["population"], "reliable": count["reliable"],
            "note": ". ".join(p[:1].upper() + p[1:] for p in parts) + "."}
