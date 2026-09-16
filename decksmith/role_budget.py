"""Role role_budget.

A deck is a portfolio across functional roles. This compares a deck's actual
role distribution against a target band.

Targets come from two places and are labelled as such:
  * `empirical`  -- measured from the 190 labelled bracket-2 precons (lands,
    ramp, mana sources). These are facts about real WotC decks.
  * `heuristic`  -- widely-used Commander deckbuilding guidance for roles that
    need semantic annotation. These become empirical once the precon corpus is
    itself annotated, which needs a full LLM run.

Roles are read from LLM annotations (version 2). Any role with no annotation
coverage is reported as unknown rather than as zero -- absence of annotation is
not absence of the role.
"""
from __future__ import annotations

from . import formats
from . import magnitude
from .annotate import active_version

import sqlite3

from .cards import land_sql, nonland_sql
from . import db

LAND = land_sql("c")
NONLAND = nonland_sql("c")



# role -> (low, high, source)
TARGETS: dict[str, tuple[int, int, str]] = {
    "ramp":           (8, 12, "heuristic"),
    "card_advantage": (8, 12, "heuristic"),
    "removal_spot":   (6, 10, "heuristic"),
    "removal_mass":   (2, 4,  "heuristic"),
    "protection":     (2, 5,  "heuristic"),
    "recursion":      (2, 5,  "heuristic"),
    "tutor":          (0, 3,  "heuristic"),
    # Added 2026-09-12. Every creature tribe has a lord -- 130 cards in the
    # corpus read "Other <Tribe>s you control get +N/+N" and 82% carry this
    # role, the misses being until-end-of-turn pumps the definition excludes on
    # purpose. The band looks thin (player median 0, 0-2) because most
    # Commander decks are not tribal, NOT because the role is rare: 41% of the
    # 814 run at least one. A deck on 3+ is telling you it goes wide, which is
    # the thing worth surfacing.
    "anthem":         (0, 3,  "heuristic"),
}


# A deck only contributes to an empirical baseline if nearly all of its
# nonland cards are annotated. Partial coverage biases every role count DOWNWARD
# (unannotated cards contribute zero), and the bias is not correctable by
# scaling, because the cards you annotate first are staples -- disproportionately
# ramp and removal -- so scaling would overshoot exactly the roles you care about.
COVERAGE_GATE = 0.95


def deck_coverage(conn: sqlite3.Connection, deck_id: int, src: str = "") -> float:
    seen, total = coverage(conn, deck_id, src)
    return seen / total if total else 0.0


# Scanning 190 precons costs ~2s, and `evaluate()` needs it for every deck --
# so `audit` paid it once per deck and a single-deck audit spent most of its
# time deriving a corpus-wide constant. Keyed on the annotation version AND the
# predicate row count, so a run that writes annotations invalidates it rather
# than reading a stale baseline (the test suite does exactly that).
_BASELINE_CACHE: dict = {}


def empirical_baselines(conn: sqlite3.Connection,
                        source: str = "mtgjson_precon") -> dict | None:
    """Median role counts across fully-annotated decks of `source`.

    Returns None when no deck clears COVERAGE_GATE -- an empirical claim needs
    complete decks, not a partial sweep of many.
    """
    import statistics as st
    ver = active_version(conn)
    key = (source, ver, db.corpus_epoch(conn))
    if key in _BASELINE_CACHE:
        return _BASELINE_CACHE[key]
    # corpus.deck -- the precon population, not the user's decks. See db.py.
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM corpus.deck WHERE source=?", (source,))]
    if not ids:
        return None
    # Two grouped queries over the whole precon population, not two queries per
    # deck. At 190 decks against a 85k-row card_predicate the per-deck loop cost
    # ~20s on a cold cache -- which is what every fresh process and every
    # service restart paid before rendering anything.
    marks = ",".join("?" * len(ids))
    cov = {r[0]: (r[1], r[2]) for r in conn.execute(f"""
        SELECT dc.deck_id, COUNT(*),
               COUNT(DISTINCT CASE WHEN EXISTS(
                   SELECT 1 FROM card_predicate p
                   WHERE p.oracle_id=dc.oracle_id AND p.version=?)
                 THEN dc.oracle_id END)
        FROM corpus.deck_card dc JOIN card c USING(oracle_id)
        WHERE dc.deck_id IN ({marks}) AND {NONLAND}
        GROUP BY dc.deck_id""", (ver, *ids))}
    usable = [i for i in ids
              if cov.get(i, (0, 0))[0] and cov[i][1] / cov[i][0] >= COVERAGE_GATE]
    if not usable:
        return None
    umarks = ",".join("?" * len(usable))
    tally: dict[int, dict[str, int]] = {i: {} for i in usable}
    for did, role, n in conn.execute(f"""
            SELECT dc.deck_id, p.predicate, COUNT(DISTINCT dc.oracle_id)
            FROM corpus.deck_card dc
            JOIN card_predicate p ON p.oracle_id=dc.oracle_id
            WHERE dc.deck_id IN ({umarks}) AND p.version=? AND p.predicate!='_annotated'
            GROUP BY dc.deck_id, p.predicate""", (*usable, ver)):
        tally[did][role] = n
    per_role: dict[str, list[int]] = {}
    for did in usable:
        for role in TARGETS:
            per_role.setdefault(role, []).append(tally[did].get(role, 0))
    out = {"n": len(usable), "of": len(ids), "source": source,
           "median": {r: st.median(v) for r, v in per_role.items()},
            "mean": {r: round(st.mean(v), 1) for r, v in per_role.items()},
            "range": {r: (min(v), max(v)) for r, v in per_role.items()},
            # kept so bands can be percentiles of the real shape rather than a
            # fraction of the median, which says nothing about spread
            "dist": {r: sorted(v) for r, v in per_role.items()}}
    _BASELINE_CACHE[key] = out
    return out


# ---------------------------------------------------------------- constructed
#
# Commander bands come from 190 precons and mean nothing in a 60-card format:
# `ramp 2 (below 10-16)` at a format that runs no ramp on purpose. The
# tournament field is the right population, but three things had to be
# MEASURED before reading bands out of it (2026-09-02, 13,277 Modern / 5,726
# Standard maindecks, annotation v18):
#
# 1. THE COVERAGE WORRY WAS AN ARTEFACT. The handoff put annotation coverage
#    over metagame maindecks at 82% (Modern) / 87% (Standard) and called it the
#    blocker. That figure counts DISTINCT CARDS INCLUDING LANDS, and the
#    annotation pipeline never annotates a land -- 270 of Modern's ~1,490
#    distinct cards are lands, which is the whole of the shortfall. Measured
#    the way a role budget actually reads its numbers, as the annotated share
#    of NONLAND MAINDECK COPIES, coverage is 99.9% / 98.8%, and 98.7% of Modern
#    decks clear COVERAGE_GATE. The gate stays anyway -- it costs 1.3% of the
#    population and is the difference between a measurement and an assumption.
#
# 2. A FORMAT-WIDE BAND IS USELESS, and that is the real obstacle. p20-p80 of
#    `ramp` across Modern is 0-18: Eldrazi runs 17-22, Temur Aggro runs 0-0,
#    and a band a third of the deck wide describes neither. Conditioning on the
#    archetype the engine already assigns shrinks band width by 75-100%.
#
# 3. THE FIELD IS NETDECKED, so the precon rule overcorrects the other way.
#    p20-p80 per archetype is DEGENERATE on 47% of role/archetype pairs -- a
#    0-0 band that flags a single tutor as "above band". Widening to p10-p90
#    and padding by one card in each direction leaves no zero-width band and
#    contains 97.7% (Modern) / 98.3% (Standard) of the decks it came from.
#    That is a much higher containment than the precons' 64-88% target, and it
#    should be: against near-identical lists, a band has to be loose before
#    falling outside it means anything. A deck that does fall out is out by a
#    median of 1-2 cards and a p90 of 3.
FIELD_BAND_LO, FIELD_BAND_HI = 0.10, 0.90

# Padding, in cards, added to each edge. This is what stops a netdecked
# archetype producing a band with no width at all.
FIELD_BAND_PAD = 1

# Below this an archetype's role distribution is anecdote, not a population.
# n>=30 covers 80% of the field in both formats.
MIN_FIELD_N = 30


def field_baselines(conn: sqlite3.Connection, fmt: str,
                    archetype: str) -> dict | None:
    """Role distributions for one archetype of one constructed format.

    Counted in COPIES, not distinct cards. The precon path counts distinct
    oracle_ids because Commander is singleton and the two are the same number;
    in a 60-card deck `4x Fatal Push` is four slots of removal and one distinct
    card, and only the first of those is a role budget.

    Maindeck only. A constructed sideboard is a different question with its own
    page, and folding 15 cards of it into the maindeck's roles would compare a
    75-card shape against a 60-card population.
    """
    ver = active_version(conn)
    key = ("field", fmt, archetype, ver, db.corpus_epoch(conn))
    if key in _BASELINE_CACHE:
        return _BASELINE_CACHE[key]

    # Only decks the matcher placed CONFIDENTLY. A colour fallback ("Azorius
    # Unknown") is a similarity bucket, not an archetype, and pooling its role
    # counts would rebuild the format-wide band that measurement 2 rejected.
    ids = [r[0] for r in conn.execute("""
        SELECT d.id FROM meta_deck d JOIN meta_event e ON e.id = d.event_id
        WHERE e.format = ? AND d.archetype = ? AND d.archetype_kind = 'archetype'
    """, (fmt, archetype))]
    if len(ids) < MIN_FIELD_N:
        return None
    marks = ",".join("?" * len(ids))

    # Coverage per deck, in copies, over nonland maindeck cards. An unresolved
    # card name (oracle_id NULL) joins nothing and so counts as uncovered,
    # which is correct: a card we cannot identify is a card we cannot judge.
    cov = {r[0]: (r[1], r[2]) for r in conn.execute(f"""
        SELECT m.deck_id, SUM(m.count),
               SUM(CASE WHEN EXISTS(SELECT 1 FROM card_predicate p
                                    WHERE p.oracle_id = m.oracle_id AND p.version = ?)
                        THEN m.count ELSE 0 END)
        FROM meta_deck_card m LEFT JOIN card c ON c.oracle_id = m.oracle_id
        WHERE m.deck_id IN ({marks}) AND m.zone = 'main'
          AND {NONLAND}
        GROUP BY m.deck_id""", (ver, *ids))}
    usable = [i for i in ids
              if cov.get(i, (0, 0))[0] and cov[i][1] / cov[i][0] >= COVERAGE_GATE]
    if len(usable) < MIN_FIELD_N:
        return None

    umarks = ",".join("?" * len(usable))
    tally: dict[int, dict[str, int]] = {i: {} for i in usable}
    for did, role, n in conn.execute(f"""
            SELECT m.deck_id, p.predicate, SUM(m.count)
            FROM meta_deck_card m
            JOIN card c ON c.oracle_id = m.oracle_id
            JOIN card_predicate p ON p.oracle_id = m.oracle_id
            WHERE m.deck_id IN ({umarks}) AND m.zone = 'main'
              AND {NONLAND}
              AND p.version = ? AND p.predicate != '_annotated'
            GROUP BY m.deck_id, p.predicate""", (*usable, ver)):
        tally[did][role] = n

    dist = {role: sorted(tally[d].get(role, 0) for d in usable) for role in TARGETS}
    out = {"n": len(usable), "of": len(ids), "format": fmt,
           "archetype": archetype, "dist": dist}
    _BASELINE_CACHE[key] = out
    return out


def field_targets(conn: sqlite3.Connection, fmt: str,
                  archetype: str) -> dict[str, tuple[int, int, str]] | None:
    """p10-p90 of the archetype's field, padded by a card each way."""
    base = field_baselines(conn, fmt, archetype)
    if not base:
        return None
    # A sentence, not notation. This printed "p10-p90 ±1, n=418" on the deck
    # page, and the readers are Magic players: "p10" is statistics, "n=" is a
    # lab notebook. The pad is real and is said in the reader's unit.
    src = (f"the middle {(FIELD_BAND_HI - FIELD_BAND_LO) * 100:.0f}% of "
           f"{base['n']:,} {formats.get(fmt).name} {archetype} decks, "
           f"give or take {'a card' if FIELD_BAND_PAD == 1 else f'{FIELD_BAND_PAD} cards'}")
    out = {}
    for role, v in base["dist"].items():
        lo = max(0, int(round(percentile(v, FIELD_BAND_LO))) - FIELD_BAND_PAD)
        hi = int(round(percentile(v, FIELD_BAND_HI))) + FIELD_BAND_PAD
        out[role] = (lo, hi, src)
    return out


def evaluate_field(conn: sqlite3.Connection, deck_id: int, fmt: str,
                   archetype: str) -> dict | None:
    """A constructed deck's maindeck roles against its archetype's field."""
    targets = field_targets(conn, fmt, archetype)
    if not targets:
        return None
    counts = role_counts(conn, deck_id, copies=True, zone="main")
    seen, total = coverage(conn, deck_id, zone="main", copies=True)
    mag = magnitude.role_magnitude(conn, deck_id, tuple(targets),
                                   copies=True, zone="main")
    rows = []
    for role, (lo, hi, src) in targets.items():
        n = counts.get(role, 0)
        status = "ok" if lo <= n <= hi else ("low" if n < lo else "high")
        rows.append({"role": role, "count": n, "low": lo, "high": hi,
                     "status": status, "source": src,
                     "magnitude": mag.get(role)})
    return {"coverage": seen, "nonland": total, "usable": seen > 0,
            "rows": rows, "counts": counts, "archetype": archetype,
            "n": field_baselines(conn, fmt, archetype)["n"]}


def _zones(zone: str) -> tuple[str, tuple[str, ...]]:
    """SQL and args for "the part of the deck being measured".

    `zone=""` used to mean EVERY zone, and the user schema has four: a card
    parked in `maybe` was counted as a role the deck fills (S13). Reproduced
    2026-09-15 with three off-colour cards in `maybe`: a false COLOR_IDENTITY
    error, identity pips BG -> BGUW, 12 off-identity combo picks and a bracket
    1 -> 3 jump. Blank now means `formats.SIZE_ZONES` -- main and commander,
    the deck -- and a named zone still means exactly that zone.
    """
    if zone:
        return " AND dc.zone=?", (zone,)
    marks = ",".join("?" * len(formats.SIZE_ZONES))
    return f" AND dc.zone IN ({marks})", formats.SIZE_ZONES


def coverage(conn: sqlite3.Connection, deck_id: int, src: str = "",
             zone: str = "", copies: bool = False) -> tuple[int, int]:
    """(annotated, total) nonland cards -- how much of the deck we can judge.

    `src` selects the database: "" for the user's decks, "corpus." for precons.
    `zone` restricts to one zone; "" means the deck (`formats.SIZE_ZONES`),
    which is right for Commander (main + commander) and wrong for constructed,
    where the maindeck alone is the thing being budgeted.

    `copies` must MATCH the unit the role counts were taken in. The finding
    prints coverage as the note above the band rows -- "12/12 annotated" beside
    a `removal_spot 15` read off 4-ofs is not a small inconsistency, it is two
    different units in one panel, and the reader has no way to tell.
    """
    z, za = _zones(zone)
    tot_expr = "SUM(dc.quantity)" if copies else "COUNT(*)"
    seen_expr = ("SUM(dc.quantity)" if copies else "COUNT(DISTINCT dc.oracle_id)")
    total = conn.execute(f"""SELECT COALESCE({tot_expr}, 0) FROM {src}deck_card dc
        JOIN card c USING(oracle_id)
        WHERE dc.deck_id=?{z} AND {NONLAND}""",
        (deck_id, *za)).fetchone()[0]
    seen = conn.execute(f"""SELECT COALESCE({seen_expr}, 0) FROM {src}deck_card dc
        JOIN card c USING(oracle_id)
        WHERE dc.deck_id=?{z} AND {NONLAND}
          AND EXISTS(SELECT 1 FROM card_predicate p
                     WHERE p.oracle_id=dc.oracle_id AND p.version=?)""",
        (deck_id, *za, active_version(conn))).fetchone()[0]
    return seen, total


def role_counts(conn: sqlite3.Connection, deck_id: int, src: str = "",
                copies: bool = False, zone: str = "") -> dict[str, int]:
    """Role -> how much of the deck fills it.

    `copies=False` counts DISTINCT CARDS, which is what the Commander path
    wants and has always done: under singleton the two agree, and the deck's
    basic lands would otherwise arrive as `11x Plains`. `copies=True` sums
    quantity and is the only honest unit in constructed, where four copies of a
    removal spell occupy four slots. It excludes lands for the same reason the
    coverage query does -- the analysis universe is the nonland deck, and a
    future annotation version that labelled a utility land would otherwise
    swing a Commander count by eleven.

    THE AGGREGATE IS THE ONLY DIFFERENCE, and that is now structural rather
    than a promise. These were two separate statements, and only the `copies`
    one carried the land exclusion and the zone filter the paragraph above
    describes -- so the `copies=False` numerator counted lands and every zone
    while `coverage()`, its own denominator, counted neither. Numerator and
    denominator were different universes.

    Latent when found (2026-09-04): no annotated card is a land, because the
    annotation pipeline never annotates one, and no deck carries annotations
    outside `main`/`commander`. The docstring above names the trigger exactly,
    which is why this is worth fixing before it fires rather than after.
    """
    z, za = _zones(zone)
    agg = "SUM(dc.quantity)" if copies else "COUNT(DISTINCT dc.oracle_id)"
    return dict(conn.execute(f"""SELECT p.predicate, {agg}
        FROM {src}deck_card dc JOIN card c ON c.oracle_id=dc.oracle_id
        JOIN card_predicate p ON p.oracle_id=dc.oracle_id
        WHERE dc.deck_id=?{z} AND {NONLAND}
          AND p.version=? AND p.predicate!='_annotated'
        GROUP BY p.predicate""",
        (deck_id, *za, active_version(conn))).fetchall())


# Minimum fully-annotated decks before empirical targets displace the heuristics.
MIN_N = 8

# Bands are PERCENTILES of the observed distribution, not a fixed fraction of
# the median.
#
# The old rule was `median * 0.40`, which is proportional to the median and so
# says nothing about spread. It was absurdly narrow for low-median,
# high-variance roles and generous for high-median ones -- measured against the
# very 190 decks it was derived from, `protection` (median 3, range 0-14) got a
# 2-4 band that excluded 56% of them, while `removal_spot` passed 86%. A band
# centred on a population's own median that rejects half of it is not measuring
# anything. Percentiles follow the actual shape: every role now brackets a
# consistent 64-88%.
BAND_LO, BAND_HI = 0.20, 0.80


def percentile(values: list[float], p: float) -> float:
    """Linear-interpolated percentile. `statistics.quantiles` needs n>=2 and
    returns fixed cut points; this has to work on any n and any p."""
    if not values:
        return 0.0
    v = sorted(values)
    if len(v) == 1:
        return float(v[0])
    k = (len(v) - 1) * p
    f = int(k)
    c = min(f + 1, len(v) - 1)
    return v[f] + (v[c] - v[f]) * (k - f)


# The Commander role population. Precons were the only one available, and they
# are a designed product line: built to a price, deliberately light on salt and
# tutors. MEASURED 2026-09-02 against 812 fully-annotated player decks, every
# role band differs at at least one edge, and the bootstrap 95% intervals on
# p20/p80 (2,000 resamples) put the precon edge outside the player interval:
#
#   role             precon      players     what the precon band was saying
#   ramp             10-16       10-21       precons cap their ramp
#   card_advantage   13-20       11-21       ...and their draw
#   removal_spot     6-10        5-10        (upper edge agrees)
#   removal_mass     3-6         1-5         precons run more wraths
#   protection       1-6         1-8
#   recursion        3-8         2-7
#   tutor            0-1         0-4         THE one the audit already doubted
#
# `tutor` is why this mattered: the audit flagged a second tutor as "above
# band" because precons avoid tutors, not because running three is a fault --
# and its own comment said so before there was any data to check it against.
#
# The two selection effects DO NOT GO AWAY with more decks: this samples
# Archidekt users who saved a deck that week, and only the finished fraction.
# Anything printed from these bands has to say whose decks they are.
ROLE_SOURCE = "archidekt"


def effective_targets(conn: sqlite3.Connection) -> dict[str, tuple[int, int, str]]:
    """Empirical bands from the player population, falling back to the precons
    and then to the heuristics.

    These are DESCRIPTIVE: they say where a deck sits against decks people
    actually built, and `audit` words them as a comparison rather than a
    prescription for exactly that reason.
    """
    emp = empirical_baselines(conn, ROLE_SOURCE)
    if not emp or emp["n"] < MIN_N:
        # No player sample ingested (a fresh corpus). The precons are a worse
        # population, not no population -- and saying nothing here would drop
        # the role budget entirely rather than degrade it.
        emp = empirical_baselines(conn)
    if not emp or emp["n"] < MIN_N:
        return TARGETS
    dist = emp.get("dist") or {}
    out = {}
    for role in TARGETS:
        v = dist.get(role)
        if not v:                      # no distribution kept: fall back
            out[role] = TARGETS[role]
            continue
        # "player decks p20-p80, n=812" was the exact string on the deck page.
        # Same fact, in the reader's language: the population is named, the
        # count is said, and the band is "the middle 60%" rather than two
        # percentile labels a Magic player has no reason to know.
        who = "player decks" if emp.get("source") == ROLE_SOURCE else "precons"
        out[role] = (max(0, int(round(percentile(v, BAND_LO)))),
                     int(round(percentile(v, BAND_HI))),
                     f"the middle {(BAND_HI - BAND_LO) * 100:.0f}% of "
                     f"{emp['n']:,} {who}")
    return out


def evaluate(conn: sqlite3.Connection, deck_id: int) -> dict:
    seen, total = coverage(conn, deck_id)
    counts = role_counts(conn, deck_id)
    # Any annotated card contributes; a card annotated with no roles is a real
    # "this card fills no role" signal, not missing data.
    z, za = _zones("")
    annotated_any = conn.execute(f"""SELECT COUNT(DISTINCT dc.oracle_id) FROM deck_card dc
        WHERE dc.deck_id=?{z} AND EXISTS(SELECT 1 FROM card_predicate p
            WHERE p.oracle_id=dc.oracle_id AND p.version=?)""",
        (deck_id, *za, active_version(conn))).fetchone()[0]
    targets = effective_targets(conn)
    # How MUCH, beside how many. Only `ramp` and `card_advantage` of the seven
    # targets have a mechanical counterpart worth printing; the rest come back
    # absent and the row renders exactly as it did. Same `copies`/`zone` as
    # `role_counts` above, so `6 measured, 7 unknown` adds up to the 13 it sits
    # beside.
    mag = magnitude.role_magnitude(conn, deck_id, tuple(targets))
    rows = []
    for role, (lo, hi, src) in targets.items():
        n = counts.get(role, 0)
        status = "ok" if lo <= n <= hi else ("low" if n < lo else "high")
        rows.append({"role": role, "count": n, "low": lo, "high": hi,
                     "status": status, "source": src,
                     "magnitude": mag.get(role)})
    return {"coverage": annotated_any, "nonland": total,
            "usable": annotated_any > 0, "rows": rows, "counts": counts}
