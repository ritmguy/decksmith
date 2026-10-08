"""How much a card actually does, where that can be measured.

`card_predicate` classifies -- ramp, card_advantage, lifegain, token_maker --
and stops there. Its `value` column is a prose note, so a deck report can say
"13 ramp cards, median 13 for the population" and never "19 mana from 9 of
them, 4 unknown". This module fills that gap from `data/db/magic.db` and is
careful about one thing above all: **an unmeasured card is unknown, not zero.**

WHY ONLY FOUR ACTIONS. Measured against the v18 annotation on the 34,325-card
clean join, the share of each role's cards carrying a summable quantity:

    token_maker    CREATE_TOKEN            69.4%
    recursion      RETURN_TO_*             50.1%
    lifegain       GAIN_LIFE               48.4%
    card_advantage DRAW                    43.9%
    ramp           ADD_MANA                34.1%
    anthem         BUFF                    85.1%
    counterspell   COUNTER_SPELL           84.0%  <- excluded
    tutor          SEARCH                   2.3%  <- excluded

`counterspell` is excluded despite the yield: `units` is 1.0 on every row
(Counterspell, Cancel and Force of Will all 1.0), so it repeats what the
predicate already said. `tutor` is excluded because its `units` is a
search-breadth guess, not a quantity -- Vampiric Tutor reads 5.0 "cards" and
draws none. `recursion` is left out of the first pass only because three
actions map to it and the union needs its own decision.

WHY THE SHORTFALL IS NOT A BUG. decksmith's roles are FUNCTIONAL; magic.db's
actions are MECHANICAL. Of 1,366 ramp cards with no ADD_MANA row, the parse
files them under SEARCH (fetchlands), COST_REDUCTION, CREATE_TOKEN (Treasure)
and PLAY_EXTRA_LAND. Deciding a cost reducer is worth N mana is a judgment,
and this module refuses to make it -- those cards come back unknown.

WHAT IS DELIBERATELY NOT IMPORTED. magic.db also carries `per_mana`,
`per_horizon`, `per_gated`, `uses` and `toll` -- a value model. It is left
behind entirely. It scores a card's own drawback as upside (1,107 rows across
846 cards mark `trigger_side='both'` with `affects_side='you'`, so Howling Mine
rates 2.5 against Phyrexian Arena's 1.67 by counting opponents' draws as
yours), it ranks Tome Scour above every real draw spell because `unit='cards'
merges mill with draw, and it hardcodes a 5-6 turn game on ~32,000 rows.
decksmith's own numbers come from a population and are already empirical;
an a-priori rate would only dilute their provenance.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import NamedTuple

from . import db
from .metagame import _NOT_PLAYABLE

# art_series duplicates 2,243 real card names and planar collides on 2 ("Artist
# Alley", "No Way Out"). Neither can be played, and leaving them in would make
# those names ambiguous and drop the real card with them.
#
# This list USED to add those two itself. 2026-09-12 they moved into
# `_NOT_PLAYABLE` (with `scheme` and `vanguard`) because every other name-
# resolving module needed the same exclusion and none of them had it -- the
# editor's add box was offering art cards. Kept as an alias, not deleted: the
# name says what this module needs, and a future layout may again be worth
# skipping HERE before it is proven safe to skip everywhere.
_SKIP_LAYOUTS = _NOT_PLAYABLE

# The four in the table above that both clear a useful yield and say something
# the predicate does not.

# Marks a card magic.db's ability parse covered at all. Mirrors
# `card_predicate._annotated`, and for the same reason: without it, "no row"
# cannot be told apart from "parsed, and has no such ability".
INDEXED = "_indexed"

# A quantity is summable only when nothing about it was assumed. `amount_kind`
# looks like this gate and is NOT one -- it is 94% `fixed` on ADD_MANA and
# 0.03% on CREATE_TOKEN (1 row in 3,292), so it cannot separate Krenko, Mob
# Boss ("create X tokens", assumed "3 goblins") from Hordeling Outburst
# ("create three tokens"). Both read units=3.0, amount_kind='none'. The
# `assumed` / `scales_with` / `has_x` triple does separate them, and it holds
# back Selvala's ADD_MANA (declared "1 this turn" against a real 4-6) while
# keeping her DRAW.
_GATE = ("units IS NOT NULL AND COALESCE(assumed,'')='' "
         "AND COALESCE(scales_with,'')='' AND COALESCE(has_x,0)=0")


def name_index(conn: sqlite3.Connection) -> dict[str, str]:
    """Card name -> oracle_id, for names that resolve to exactly ONE playable
    card. Resolution happens once, HERE, and `card_magnitude` stores oracle_id
    -- joining on name at read time is the mistake that once pointed 2,881
    maindeck slots at token oracle_ids. 17 names stay ambiguous after the
    layout filter (`Everythingamajig` has six Unstable variants); they are
    dropped rather than guessed."""
    q = ",".join("?" * len(_SKIP_LAYOUTS))
    seen: dict[str, str | None] = {}
    for name, oid in conn.execute(
            f"SELECT name, oracle_id FROM card WHERE layout NOT IN ({q})", _SKIP_LAYOUTS):
        seen[name] = None if name in seen else oid
    return {n: o for n, o in seen.items() if o is not None}


def from_reading(payload: str | dict) -> list[tuple[str, str, float | None, str | None]]:
    """[(action, zone_from, units, unit)] for one card, from its JSON READING
    rather than the flat index. `units` None is a held row: the ability is
    there and its size is not knowable.

    WHY. The index build stopped three runs early: 4,215 cards have a reading
    and no index rows, ~2,400 of them with real effects -- 411 token makers,
    231 draw, 153 mana. They were reported as "never parsed" and counted as
    `unknown` under every role budget. They were parsed; they were never
    flattened.

    Only for cards the index does NOT cover. The index stays the source for
    the rest, so nothing already on a page moves.

    The mapping was read off the anchors and then MEASURED against every card
    the index does cover (2026-09-18, `tests/test_magnitude.py`), because the
    quantity lives in a different field per action and the index's own
    `amount_kind` is degenerate on tokens:

        ADD_MANA, DRAW, GAIN_LIFE   amount.value, when amount.kind is `fixed`
        CREATE_TOKEN                count.value when count.kind is `fixed`;
                                    "create a token" has no count and is 1
        BUFF                        |power| + |toughness| of `stat`: +1/+1 is 2

    Anything else -- `ref`, `x`, `all`, a multiplier, a measure -- is held,
    which is this module's one rule: a guessed size is worse than none.
    """
    import json
    d = json.loads(payload) if isinstance(payload, str) else payload
    out: list[tuple[str, str, float | None, str | None]] = []
    for a in d.get("abilities") or []:
        for e in a.get("effects") or []:
            action = e.get("action")
            if action not in ACTIONS:
                continue
            amount, count = e.get("amount") or {}, e.get("count") or {}
            zf = e.get("zone_from") or "none"
            units: float | None = None
            unit: str | None = None
            if action == "CREATE_TOKEN":
                tok = e.get("token") or {}
                pw, tg = tok.get("power"), tok.get("toughness")
                unit = (f"{pw}/{tg} tokens" if isinstance(pw, int) and isinstance(tg, int)
                        else f"{tok.get('name')} tokens" if tok.get("name") else "tokens")
                if count.get("kind") == "fixed" and isinstance(count.get("value"), (int, float)):
                    units = float(count["value"])
                elif count.get("kind") in (None, "none") and amount.get("kind") in (None, "none"):
                    units = 1.0
            elif action == "BUFF":
                st = e.get("stat") or {}
                pw, tg = st.get("power"), st.get("toughness")
                unit = "stat points"
                if amount.get("kind") in (None, "none", "fixed") \
                        and all(isinstance(v, (int, float)) for v in (pw, tg) if v is not None) \
                        and (pw is not None or tg is not None):
                    units = float(abs(pw or 0) + abs(tg or 0))
            else:
                unit = {"ADD_MANA": "mana", "DRAW": "cards", "GAIN_LIFE": "life"}[action]
                if amount.get("kind") == "fixed" and isinstance(amount.get("value"), (int, float)):
                    units = float(amount["value"])
            if amount.get("multiplier") or amount.get("scale") or count.get("scale"):
                units = None
            # One MODE of several is not something the card does every time:
            # Kozilek's Command draws OR makes tokens.
            if e.get("modal_group") is not None or e.get("either_group") is not None:
                units = None
            out.append((action, zf if action == "DRAW" else "none", units, unit))
    return out


def import_from(conn: sqlite3.Connection, path: str | Path) -> dict[str, int]:
    """Read `magic.db` into `card_magnitude`. Idempotent: replaces wholesale.

    magic.db is an INPUT, like the MTGJSON precon file -- it cannot be
    regenerated (no upstream, the pipeline is a co-worker's), so the corpus
    holds a derived copy and the artifact stays on disk to rebuild it from.
    """
    path = Path(path)
    if not path.exists():
        return {"cards": 0, "rows": 0, "missing": 1}
    idx = name_index(conn)
    # ATTACH and DETACH both refuse to run inside a transaction, and a caller
    # that has written anything since its last commit is in one. Bracketing the
    # attach with commits is what lets this be called mid-session rather than
    # only from a fresh connection.
    conn.commit()
    conn.execute("ATTACH DATABASE ? AS mag", (f"file:{path}?mode=ro",))
    try:
        marks = ",".join("?" * len(ACTIONS))
        # Aggregated in SQL and read EAGERLY -- a StreamingResponse generator
        # runs on another thread and sqlite connections do not cross threads.
        agg = conn.execute(f"""
            SELECT card_name, action, COALESCE(NULLIF(zone_from,''),'none') AS zf,
                   SUM(CASE WHEN {_GATE} THEN units END)      AS units,
                   SUM(CASE WHEN {_GATE} THEN 1 ELSE 0 END)   AS abilities,
                   SUM(CASE WHEN {_GATE} THEN 0 ELSE 1 END)   AS held,
                   MIN(CASE WHEN {_GATE} THEN unit END)       AS unit
              FROM mag.ability_index
             WHERE action IN ({marks})
             GROUP BY card_name, action, zf""", ACTIONS).fetchall()
        covered = [r[0] for r in conn.execute(
            "SELECT DISTINCT card_name FROM mag.ability_index").fetchall()]
        # Cards the index never reached but the source DID read. See
        # `from_reading`. Absent table: an older or synthetic file, and the
        # index alone is what there is.
        try:
            late = conn.execute(
                "SELECT card_name, payload FROM mag.card_reading_current"
                " WHERE card_name NOT IN (SELECT DISTINCT card_name FROM mag.ability_index)"
            ).fetchall()
        except sqlite3.OperationalError:
            late = []
    finally:
        conn.commit()
        conn.execute("DETACH DATABASE mag")

    src = f"magic.db:{path.name}"
    rows = []
    for name, action, zf, units, abilities, held, unit in agg:
        oid = idx.get(name)
        if oid is None:
            continue
        # `units` is NULL when every row for this action was held back: the
        # ability exists and its size is not knowable. That is not zero.
        rows.append((oid, action, zf, units, unit, abilities or 0, held or 0, src))
    seen = {r[0] for r in rows}
    for name in covered:
        oid = idx.get(name)
        if oid is not None:
            rows.append((oid, INDEXED, "none", None, None, 0, 0, src))
            seen.add(oid)

    # The same aggregation the SQL above does for the index, per (action, zone).
    rsrc, recovered = f"{src}#reading", 0
    for name, payload in late:
        oid = idx.get(name)
        if oid is None or oid in seen:
            continue
        acc: dict[tuple[str, str], list] = {}
        for action, zf, units, unit in from_reading(payload):
            a = acc.setdefault((action, zf), [None, 0, 0, None])
            if units is None:
                a[2] += 1
            else:
                a[0] = (a[0] or 0.0) + units
                a[1] += 1
                a[3] = unit if a[3] is None else min(a[3], unit)
        rows.extend((oid, action, zf, u, unit, n, held, rsrc)
                    for (action, zf), (u, n, held, unit) in acc.items())
        # Read is read, with or without an ability of these kinds: this is what
        # moves the card from `unknown` to `elsewhere` under a role budget.
        rows.append((oid, INDEXED, "none", None, None, 0, 0, rsrc))
        seen.add(oid)
        recovered += 1

    conn.execute("DELETE FROM card_magnitude")
    conn.executemany(
        "INSERT OR REPLACE INTO card_magnitude"
        " (oracle_id, action, zone_from, units, unit, abilities, held, source)"
        " VALUES (?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    db.touch_corpus()   # DELETE-then-INSERT wholesale
    return {"cards": len(seen), "rows": len(rows), "missing": 0,
            "recovered": recovered}


# A whole-deck `deck_totals()` lived here and was DELETED 2026-09-11 rather
# than wired into anything. It summed `units` per action across a deck, and the
# number could not be made honest:
#
#   * **It omitted every basic land while reporting `unknown: 0`.** Deck 196
#     runs 10 Swamps and 12 Forests; a basic's mana ability is intrinsic, not
#     printed, so magic.db has no text to parse and the cards carry no row at
#     all. `ADD_MANA` came back "27 mana, 0 unknown" for a deck whose basics
#     alone make 22. A floor is publishable when it is labelled as one; a
#     completeness claim that is false is not.
#   * **There is no honest denominator for a whole-deck action total.** `unknown`
#     only counted cards whose row existed with NULL units, because "every card
#     in the deck" is not a sensible denominator for ADD_MANA -- Lightning Bolt
#     is not an unmeasured mana source. `role_magnitude` works precisely
#     because the ROLE supplies the denominator.
#   * **The mana question is already answered correctly elsewhere.** The strip's
#     `sources` is lands + ramp (deck 196: 48 against a precon 45), measured
#     against a population, with no parse in the path.
#
# If a whole-deck total is ever wanted, it needs a role or a type to scope it.


def unindexed(conn: sqlite3.Connection, deck_id: int, src: str = "",
              zones: tuple[str, ...] = ("main",)) -> int:
    """Cards in the deck magic.db's ability INDEX never covered. Its build is
    truncated -- 4,237 text-bearing cards, Panharmonicon and Deflecting Swat
    among them. (They were parsed: 4,215 have a JSON reading and no index rows,
    which is why `mechanics.py` reads the JSON. See docs/magnitude.md.)

    KEPT, unwired, 2026-09-11. `role_magnitude` already folds "never parsed"
    into its per-role `unknown`, so nothing calls this today. It stays because
    it answers a different and honest question -- how much of a deck this
    source has never seen at all -- in eight lines that cannot mislead: it
    counts absence, so there is no total for it to overstate."""
    marks = ",".join("?" * len(zones))
    return conn.execute(f"""
        SELECT COUNT(*) FROM {src}deck_card dc
         WHERE dc.deck_id=? AND dc.zone IN ({marks})
           AND NOT EXISTS(SELECT 1 FROM card_magnitude m
                          WHERE m.oracle_id=dc.oracle_id AND m.action=?)""",
        (deck_id, *zones, INDEXED)).fetchone()[0]


# decksmith predicate -> magic.db tag(s) meaning roughly the same thing. Every
# pair is HAND-VALIDATED and there is no mechanical way to derive them: tested
# mechanically on `mass_land_denial`, a DESTROY-plus-land match produced 131
# false "misses" by sweeping up every Stone Rain in the game, while decksmith's
# 36 correctly include Back to Basics and Choke -- which are RESTRICTION, not
# DESTROY. `predicates.py` already says why: "spot land destruction must NOT
# match". Pairs whose two sides mean different things are left out entirely.
OVERLAP: dict[str, tuple[str, ...]] = {
    "counterspell":   ("counterspell",),
    "token_maker":    ("tokens",),
    "lifegain":       ("lifegain",),
    "theft":          ("theft",),
    "sac_outlet":     ("sac outlet",),
    "graveyard_hate": ("graveyard hate",),
    "recursion":      ("recursion",),
    "ramp":           ("ramp",),
    "anthem":         ("anthem",),
    "card_advantage": ("draw",),
    "removal_spot":   ("removal", "creature removal"),
    "protection":     ("protection",),
    "evasion_grant":  ("evasion",),
    "stax":           ("stax",),
    "tutor":          ("tutor", "creature tutor"),
}


def disagreements(conn: sqlite3.Connection, path: str | Path
                  ) -> list[tuple[str, str, int, int, int]]:
    """[(predicate, tag, both, ds_only, magicdb_only)] over the clean join.

    Scoped to cards BOTH pipelines actually saw -- comparing against cards the
    LLM pass never covered would count decksmith's silence as a disagreement,
    which is the mistake `annotation_agreement.annotated()` exists to avoid.
    """
    from .annotate import active_version
    ver = active_version(conn)
    idx = name_index(conn)
    conn.commit()
    conn.execute("ATTACH DATABASE ? AS mag", (f"file:{Path(path)}?mode=ro",))
    try:
        scope = {oid for (oid,) in conn.execute(
            "SELECT DISTINCT oracle_id FROM card_predicate WHERE version=?", (ver,))}
        scope &= {idx[n] for (n,) in conn.execute(
            "SELECT DISTINCT oracle_name FROM mag.card_tag") if n in idx}
        out = []
        for pred, tags in OVERLAP.items():
            marks = ",".join("?" * len(tags))
            # `extra_turn` and the other rule:v1 predicates carry no version of
            # their own, so this reads whatever version each predicate has --
            # the same thing audit.py does.
            ds = {oid for (oid,) in conn.execute(
                "SELECT DISTINCT oracle_id FROM card_predicate WHERE predicate=?",
                (pred,))} & scope
            mb = {idx[n] for (n,) in conn.execute(
                f"SELECT DISTINCT oracle_name FROM mag.card_tag WHERE tag IN ({marks})",
                tags) if n in idx} & scope
            out.append((pred, tags[0], len(ds & mb), len(ds - mb), len(mb - ds)))
    finally:
        conn.commit()
        conn.execute("DETACH DATABASE mag")
    return sorted(out, key=lambda r: -(r[2] / max(r[2] + r[3] + r[4], 1)))


class Mapping(NamedTuple):
    """How a decksmith ROLE is measured out of magic.db's parse.

    `zone_from` is not decoration. `recursion` is defined by a zone rather than
    a verb -- "moves a card out of YOUR OWN graveyard" -- and the verb is not a
    safe proxy for it: **RETURN_TO_HAND is 768 rows from the battlefield
    against 721 from a graveyard**, so a total built on the action alone counts
    every Unsummon in the format as recursion. That is the same shape as the
    `mass_land_denial` mapping that produced 131 false misses, and it is why
    these pairs stay hand-validated.

    `unit` overrides the row's own label where the actions disagree about a
    word for the same thing: RETURN_TO_HAND calls its quantity "targets" and
    RETURN_TO_BATTLEFIELD calls it "cards", and both count cards leaving a
    graveyard, so the role names it once.
    """
    actions: tuple[str, ...]
    zone_from: str | None = None
    unit: str | None = None


# Only roles that BOTH clear a useful yield and say something the predicate
# does not. `counterspell` reads 1.0 on every row and `tutor`'s units are a
# search-breadth guess; neither is here. See the yield table above.
ROLE_ACTION: dict[str, Mapping] = {
    "ramp":           Mapping(("ADD_MANA",)),
    "card_advantage": Mapping(("DRAW",)),
    "lifegain":       Mapping(("GAIN_LIFE",)),
    "token_maker":    Mapping(("CREATE_TOKEN",)),
    # `BUFF` counts STAT POINTS, uniformly across all 4,191 of its rows, so
    # +1/+1 is 2 and +2/+2 is 4 -- the only one of these that tells five small
    # anthems from two large ones.
    "anthem":         Mapping(("BUFF",)),
}

# RECURSION IS DELIBERATELY ABSENT. Attempted 2026-09-12 and rejected on the
# measurement, which is worth keeping because the reason is not obvious and the
# role otherwise looks like the best remaining candidate (2,391 cards, 47.8%
# with a summable graveyard-origin row).
#
# `RETURN_TO_BATTLEFIELD`'s `units` is **not a count of cards**. It is a
# valuation keyed to what comes back: of its 507 undeclared graveyard rows,
# **237 return a creature card and read 4.0, while the 1.0 rows are lands and
# artifacts** -- Animate Dead returns exactly one creature and reads 4, Goblin
# Welder returns one artifact and reads 1. `RETURN_TO_HAND` meanwhile is an
# honest count: Regrowth 1, Eternal Witness 1.
#
# So the two halves of the role are in different units with no stated
# conversion, and summing them is the `unit='cards'` merge that put Tome Scour
# above every draw spell. Taking only the hand half is worse than nothing: it
# would report Meren, a reanimator deck, as "4 cards back" while filing its
# eight reanimation spells under `elsewhere`, inverting the deck's whole plan.
#
# **THE GATE DOES NOT CATCH THIS**, and that is the lesson. `assumed` is empty
# on all 507 rows, so `assumed`/`scales_with`/`has_x` passes a number that was
# silently substituted for a count. The gate guards DECLARED uncertainty only.
# Every action in the mapping above was hand-verified against a known card for
# exactly this reason -- Sol Ring 2 mana, Divination 2 cards, Hordeling
# Outburst 3 tokens, Glorious Anthem 2 stat points -- and any new one must be.

# Every action any mapping reads, which is what `import_from` pulls.
ACTIONS: tuple[str, ...] = tuple(dict.fromkeys(
    a for m in ROLE_ACTION.values() for a in m.actions))


def role_magnitude(conn: sqlite3.Connection, deck_id: int, roles: tuple[str, ...],
                   src: str = "", copies: bool = False, zone: str = "",
                   version: int | None = None) -> dict[str, dict]:
    """{role: {units, unit, cards, unknown}} for the deck, scoped to the role.

    SCOPED, and that is the whole correctness of it. Summing every `ADD_MANA`
    row in a deck answers a different question: 15 of deck 196's 21 such cards
    are LANDS (Command Tower and friends carry a printed mana ability, basics
    do not). "Your 13 ramp cards produce 19 mana" has to count the ramp cards.

    **The signature mirrors `role_counts` deliberately** -- same `copies`,
    `zone` and land exclusion -- because this number is printed NEXT TO that
    one. Commander counts distinct cards across every zone (the commander is in
    its own), constructed sums copies of the maindeck. Drift between the two
    and `6 measured, 7 unknown` stops adding up to the 13 beside it, which is
    the one thing a reader will check.

    The remainder splits in two, because they do NOT mean the same thing to a
    reader and calling both "unknown" is wrong on screen:

      * `elsewhere` -- the card was parsed and simply does this role by another
        mechanism. A fetchland ramps without ever adding mana; True Conviction
        is an anthem that grants double strike and lifelink and zero stat
        points. We know exactly what these do. 7% of anthems are this.
      * `unknown` -- the size genuinely cannot be known: the gate held a
        scaling quantity back, or magic.db never parsed the card at all.

    A caller that prints `units` without both is printing a floor as a total.
    """
    from .annotate import active_version
    from .cards import nonland_sql
    ver = active_version(conn) if version is None else version
    # Blank is the DECK, not every zone -- the same `_zones` rule as
    # `role_counts`, or `maybe` cards would be counted here and not there (S13).
    from .role_budget import _zones
    z, za = _zones(zone)
    mult = "dc.quantity" if copies else "1"
    agg = "SUM(dc.quantity)" if copies else "COUNT(DISTINCT dc.oracle_id)"
    def tally(expr: str) -> str:
        """The role-card count, restricted to those matching `expr`."""
        return (agg.replace("dc.quantity", f"CASE WHEN {expr} THEN dc.quantity END")
                   .replace("DISTINCT dc.oracle_id",
                            f"DISTINCT CASE WHEN {expr} THEN dc.oracle_id END"))

    # `elsewhere` is "parsed, and has no ability of this kind"; the `_indexed`
    # marker is what tells that apart from "never parsed".
    seen = ("EXISTS(SELECT 1 FROM card_magnitude i WHERE i.oracle_id=dc.oracle_id"
            f" AND i.action='{INDEXED}')")
    out: dict[str, dict] = {}
    for role in roles:
        spec = ROLE_ACTION.get(role)
        if spec is None:
            continue
        # A role may span several actions (recursion returns a card to hand,
        # to the battlefield or to the library) and may require a zone.
        amarks = ",".join("?" * len(spec.actions))
        zf = " AND m.zone_from = ?" if spec.zone_from else ""
        zargs = (spec.zone_from,) if spec.zone_from else ()
        try:
            row = conn.execute(f"""
            SELECT COALESCE(SUM(CASE WHEN m.units IS NOT NULL
                                     THEN m.units * {mult} END), 0),
                   {tally("m.units IS NOT NULL")},
                   CASE WHEN COUNT(DISTINCT m.unit)=1 THEN MIN(m.unit) END,
                   {agg},
                   {tally(f"m.oracle_id IS NULL AND {seen}")}
              FROM {src}deck_card dc
              JOIN card c ON c.oracle_id = dc.oracle_id
              JOIN card_predicate p ON p.oracle_id = dc.oracle_id
                   AND p.predicate = ? AND p.version = ?
              LEFT JOIN card_magnitude m ON m.oracle_id = dc.oracle_id
                   AND m.action IN ({amarks}){zf}
             WHERE dc.deck_id = ?{z} AND {nonland_sql("c")}""",
                (role, ver, *spec.actions, *zargs, deck_id, *za)).fetchone()
        except sqlite3.OperationalError as e:
            # Graceful absence, the same posture as `advisor.available()`: a
            # corpus built before migration 009, or one whose owner never
            # received magic.db, has no `card_magnitude`. That is a missing
            # OPTIONAL source, not a broken deck -- the role budget must still
            # render, just without the second clause. Caught rather than probed
            # because `sqlite_master` is per-SCHEMA: the table lives in the
            # ATTACHed corpus, so a check against `main` (the user's file) says
            # "missing" on every healthy deployment.
            if "no such table: card_magnitude" not in str(e):
                raise
            return {}
        units, measured, unit, total = row[0], row[1] or 0, row[2], row[3] or 0
        elsewhere = row[4] or 0
        if not total:
            continue
        # `units` is None, not 0, when NOTHING was measurable. Deck 192 runs
        # two anthems and neither carries a summable quantity: reporting that
        # as `0 stat points from 0` states a measurement of zero where there
        # is no measurement at all, which is the one thing this module exists
        # to avoid. The unknown count still rides along, so the reader learns
        # the cards are there and the size is not knowable.
        out[role] = {"units": units if measured else None,
                     # The mapping names the unit where its actions disagree
                     # about a word for the same thing ("targets" vs "cards").
                     "unit": spec.unit or unit, "cards": measured,
                     "elsewhere": elsewhere,
                     "unknown": total - measured - elsewhere,
                     "action": "/".join(spec.actions)}
    return out
