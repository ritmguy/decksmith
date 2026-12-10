"""Deck audit -- emits typed findings, never prose.

Layers, in dependency order (see README): diagnosis -> measurement.
Prescription waits on the synergy graph.

Baselines are EMPIRICAL and PER FORMAT. Commander is measured against the 190
MTGJSON precons, which WotC's own definition makes a labelled bracket-2
corpus; constructed is measured against the ingested tournament field. They
are not interchangeable: applying the precon medians to a 60-card deck called
its 22 lands "24 short of baseline 46" at ERROR severity, which is not a
strict measurement but a category error.

Findings gate on two separate questions. `formats.get(fmt).has_commander`
asks whether a finding MEANS anything here -- brackets, salt and the
commander findings are Commander constructs. `baselines()["n"]` asks whether
there is a population to compare against at all.

Bracket limits are read from `bracket_rule` -- rules are data, not code.
"""
from __future__ import annotations

import json
import sqlite3
import statistics as st

from . import (archetypes, coherence, combos, formats, legality, mana, manafix,
               prices, role_budget, role_names)
# Combo vocabulary has ONE owner. `audit` carried its own copies of all four of
# these -- the tag table, the strong-tag tuple, the cheap-combo mana value as a
# bare `5`, and a byte-for-byte `deck_identity`. `deck_identity` is re-exported
# under its own name on purpose: `web/app.py` and `advisor` both call it as
# `A.deck_identity`, so importing it here keeps those untouched.
from .combos import CHEAP_MV, STRONG, TAG_NAME, deck_identity
import uuid
from datetime import datetime, timezone

from .cards import cast_colours, land_sql, nonland_sql
from .cardtext import text_sql
from . import db


def deck_colours(conn: sqlite3.Connection, deck_id: int, fmt: str) -> list[str]:
    """The colours to SHOW for a deck, in WUBRG order: the pips on the deck
    page and on the Decks tiles (brew-polish item 3).

    Commander shows colour identity, which is its rule. Every other format
    shows the colours it casts (`cards.cast_colours`): identity made brew 216,
    a Dimir deck, read U B G for one Tamiyo. `deck_identity` itself is
    unchanged -- the colour-identity check and every identity filter rely on
    it -- and reach already reads a deck's colours off its spells, so this
    agrees with what the Brew model is told."""
    try:
        commander = formats.get(fmt).has_commander
    except ValueError:
        commander = True            # an unknown format: the conservative rule
    cols = deck_identity(conn, deck_id) if commander else cast_colours(conn, deck_id)
    return sorted(cols, key="WUBRG".index)

LAND = land_sql("c")
NONLAND = nonland_sql("c")

# The text `ramp_sql` falls back to for a card the annotation pass has not
# read. It reads the face a player CASTS: the front of a transform or modal
# card (an Ojer god's back is a land, not a mana rock; Search for Azcanta is an
# enchantment), every face otherwise. The old rule read `card.oracle_text`
# alone, which is empty on every double-faced card, said "add {" (no brace in
# "Add one mana of any color", so Arcane Signet, Fellwar Stone and Commander's
# Sphere were not ramp), and took `tutor_land` at ANY version (so Path to
# Exile, Assassin's Trophy and Erode were, though they fetch for the
# opponent). "Search YOUR library" and "put ... onto the battlefield" without
# "its controller"/"that player" keep those three out; a land put into your
# HAND (Woodland Investigation, Thaumatic Compass) is not ramp.
#
# Measured against the annotated `ramp` role over every annotated nonland
# card at v18 (2026-10-13): the old rule agreed on 960, said ramp alone on
# 196 and missed 1,315 -- precision 0.83, recall 0.42. This one: 1,656 / 98 /
# 699 -- precision 0.94, recall 0.70. Each clause past "add" was kept only at
# a marginal precision of 0.9 or better (Treasure 0.93, your land onto the
# battlefield 0.92, an extra land drop 0.91); untapping lands (0.39) and cost
# reduction (0.42) were not. The fallback itself reaches 728 legal nonland
# cards, 701 of them Historic (Alchemy and Arena-only printings, and the
# transform-to-land cards, none of which v18 annotated); it called 18 ramp
# and now calls 42.
_CAST_TEXT = f"""CASE WHEN c.layout IN ('transform', 'modal_dfc', 'meld')
    THEN (SELECT f.oracle_text FROM card_face f
          WHERE f.oracle_id = c.oracle_id AND f.face_index = 0)
    ELSE {text_sql('c')} END"""
RAMP_SQL = f"""EXISTS(SELECT 1 FROM (SELECT {_CAST_TEXT} AS t) rt WHERE
       rt.t LIKE '%add {{%' OR rt.t LIKE '%add one mana%' OR rt.t LIKE '%add two mana%'
    OR rt.t LIKE '%add three mana%' OR rt.t LIKE '%add x mana%'
    OR rt.t LIKE '%add an amount of%mana%'
    OR rt.t LIKE '%search your library for%land%onto the battlefield%'
    OR rt.t LIKE '%create%treasure token%'
    OR rt.t LIKE '%play an additional land%'
    OR (rt.t LIKE '%put%land card%onto the battlefield%'
        AND rt.t NOT LIKE '%its controller%' AND rt.t NOT LIKE '%that player%'))"""


def ramp_sql(conn: sqlite3.Connection) -> str:
    """ONE count of ramp (S7): the annotated `ramp` role at the active version.

    There were two, and they gave deck 191 opposite verdicts on one screen.
    The strip's `ramp` cell -- and `sources`, which is lands + ramp, and every
    precon/player/field band behind them -- counted `RAMP_SQL` above: any
    nonland card whose text says "add {" or that carries `tutor_land`. The role
    band under Findings counted the `ramp` role the annotation pass assigns.
    Measured 2026-09-15 at annotation v18, the text rule misses Arcane Signet,
    Fellwar Stone and Commander's Sphere ("Add one mana of any color" has no
    brace) and counts Path to Exile, Assassin's Trophy and Erode (they fetch a
    basic -- for the OPPONENT). Deck 191: text 5, role 7. The role is what the
    role bands, the advisor and the Corpus page already call ramp, and Chris
    settled it 2026-09-15: the role is the count.

    FALLBACK, and it is per card: a nonland card with NO annotation at the
    active version at all -- a card printed after the last annotation run --
    is judged by the text rule `RAMP_SQL` (re-measured against the role and
    rewritten 2026-10-13), so a new set does not read as zero ramp until the
    next paid run. A card that IS annotated and simply lacks the
    role is not ramp, whatever its text says.

    The version is interpolated as an integer, not bound: this fragment is
    spliced into grouped queries whose parameters are positional, and
    `active_version` is an int read from the table, never input.
    """
    from .annotate import active_version
    ver = int(active_version(conn))
    return f"""(EXISTS(SELECT 1 FROM card_predicate rp WHERE rp.oracle_id=c.oracle_id
                  AND rp.version={ver} AND rp.predicate='ramp')
        OR (NOT EXISTS(SELECT 1 FROM card_predicate ra WHERE ra.oracle_id=c.oracle_id
                       AND ra.version={ver})
            AND {RAMP_SQL}))"""


def deck_stats(conn: sqlite3.Connection, deck_id: int, src: str = "",
               *, fmt: str, zones: tuple[str, ...] = formats.SIZE_ZONES) -> dict:
    """Stats for one deck. `src` names which database the deck lives in.

    Bare `deck_card` is the CALLER's deck_card, so a precon id passed without
    src="corpus." matches nothing and every stat comes back 0 -- with no error.
    That is not hypothetical: it is what `baselines()` did the moment the
    databases were split, and `n` stayed at 190 while every median went to zero.

    `zones` is the part of the deck being measured, defaulting to the zones
    that count toward deck size (`formats.SIZE_ZONES`: main and commander).
    There was no zone predicate at all, so a constructed deck was measured on
    all 75 cards while `_field_baselines` measured its population on the
    maindeck. Deck 194 read size 75, avg_mv 2.09 and salt 35.25 with the
    sideboard counted, and 60 / 1.83 / 25.0 without -- the page's "2.09 vs
    field 2.36" read as a shade below average when 1.83 is the single most
    important fact about that deck. Commander was never affected (every card
    is in `main` or `commander`), which is why the bug had exactly one deck to
    show itself in. Pass `zones=("side",)` to measure the sideboard on its
    own. The user schema also has a `maybe` zone, which counts toward nothing.
    """
    marks = ",".join("?" * len(zones))
    args = (deck_id, *zones)
    ramp = ramp_sql(conn)
    one = lambda sql: conn.execute(sql, args).fetchone()[0] or 0
    base = (f"FROM {src}deck_card dc JOIN card c USING(oracle_id) "
            f"WHERE dc.deck_id=? AND dc.zone IN ({marks})")
    s = {
        "size":   one(f"SELECT SUM(dc.quantity) {base}"),
        "lands":  one(f"SELECT SUM(dc.quantity) {base} AND {LAND}"),
        "ramp":   one(f"SELECT SUM(dc.quantity) {base} AND {NONLAND} AND {ramp}"),
        "gc":     one(f"SELECT SUM(dc.quantity) {base} AND c.is_game_changer=1"),
        # Lands excluded: basics carry nonzero edhrecSaltiness (Island 0.92),
        # so total-salt-with-lands mostly measures land count, not oppression.
        "salt":   one(f"SELECT SUM(c.salt*dc.quantity) {base} AND c.salt IS NOT NULL"
                      f" AND {NONLAND}"),
        "avg_mv": conn.execute(f"SELECT AVG(c.mana_value) {base} AND {NONLAND}",
                               args).fetchone()[0] or 0,
    }
    for pred in ("tutor_broad", "tutor_typed", "extra_turn", "mass_land_denial"):
        s[pred] = conn.execute(
            f"""SELECT COALESCE(SUM(dc.quantity),0) FROM {src}deck_card dc
                JOIN card_predicate p ON p.oracle_id=dc.oracle_id
                WHERE dc.deck_id=? AND dc.zone IN ({marks}) AND p.predicate=?""",
            (*args, pred)).fetchone()[0]
    s["tutors"] = s["tutor_broad"] + s["tutor_typed"]
    s["sources"] = s["lands"] + s["ramp"]
    present = combos_present(conn, deck_id, src, fmt=fmt)
    s["combos"] = len(present)
    # bracket 1-2 forbid two-card infinites; bracket 3 forbids CHEAP ones.
    s["combo_2card_strong"] = sum(1 for k in present
                                  if k["n"] == 2 and k["tag"] in STRONG)
    s["combo_cheap"] = sum(1 for k in present
                           if k["n"] == 2 and k["tag"] in STRONG and (k["mv"] or 0) <= CHEAP_MV)
    return s


_BASELINE_CACHE: dict = {}

# Below this a population is an anecdote, not a baseline. `n=0` is the signal
# audit() reads to skip every comparison rather than compare against nothing.
MIN_POPULATION = 30

# The statistics a baseline carries, in the order the strip shows them.
STAT_KEYS = ("lands", "ramp", "sources", "avg_mv", "tutors", "gc", "salt")
# The ones counted in cards. Their bands round to whole cards and take the
# field's one-card pad; `avg_mv` and `salt` are continuous and take neither.
COUNT_STATS = ("lands", "ramp", "sources", "tutors", "gc")


def _empty_baseline() -> dict:
    """A fresh dict each time: `labels` and `bands` are nested, and one shared
    module-level instance would let a caller's `|` merge leak between formats."""
    return {k: 0 for k in STAT_KEYS} | {"n": 0, "label": "", "format": None,
                                        "labels": {}, "bands": {}}


def _stat_bands(rows: list[dict], lo: float, hi: float, pad: int = 0) -> dict:
    """{stat: (low, high)} -- percentiles of the per-deck rows a baseline was
    already aggregating and then throwing away after taking the median.

    "Typical" is a MEASUREMENT (a claim about position in a population), so it
    is computed here and never asked of a model (D8). The rule follows each
    population's own band definition (D14): Commander p20-p80 like its role
    bands, the field p10-p90 padded by a card like its role bands -- one page,
    one band definition.

    The pad is in CARDS and is applied only to `COUNT_STATS`. It exists to stop
    a netdecked field producing a zero-width band, which a count can do and a
    continuous stat over 13,000 decks cannot: format-wide Modern `avg_mv` is
    p10 1.44 / p90 4.07 and `salt` 10.5 / 27.9, and padding either by 1.0
    would be adding a card to an average. Count bands round to whole cards
    (Modern lands 18-24 becomes 17-25); `avg_mv` keeps two decimals and `salt`
    one, matching how the strip prints them, so the verdict a reader can check
    against the printed band is the verdict the engine gave.
    """
    out = {}
    for k in STAT_KEYS:
        v = [r[k] for r in rows]
        a, b = role_budget.percentile(v, lo), role_budget.percentile(v, hi)
        if k in COUNT_STATS:
            out[k] = (max(0, int(round(a)) - pad), int(round(b)) + pad)
        elif k == "avg_mv":
            out[k] = (round(a, 2), round(b, 2))
        else:
            out[k] = (round(a, 1), round(b, 1))
    return out


def stat_verdict(value, low, high) -> str | None:
    """'below' | 'typical' | 'above', or None when there is no band to sit in.

    Inclusive at both edges: a deck AT the p20 edge is one of the population,
    not outside it.
    """
    if value is None or low is None or high is None:
        return None
    return "below" if value < low else "above" if value > high else "typical"


def baselines(conn: sqlite3.Connection, fmt: str) -> dict:
    """Medians across the reference population FOR THIS FORMAT.

    There are two populations, because there are two games. Commander compares
    against the 190 MTGJSON precons, which WotC's own definition makes a
    labelled bracket-2 corpus. Constructed compares against the ingested
    tournament field -- 13,000+ Modern decks, 5,000+ Standard -- which is the
    only honest answer to "what does a deck in this format actually run".

    This used to take no format at all, and the precon medians were applied to
    everything. A Modern deck was told its 22 lands were "24 short" of a
    baseline of 46 -- an ERROR-severity finding on a completely normal mana
    base, because the yardstick was 100-card singleton. Measure the right
    population or do not measure.
    """
    if not formats.get(fmt).has_commander:
        return _field_baselines(conn, fmt)

    # Cached: this walks `deck_stats` for all 190, each of which runs a handful of
    # queries plus a combo scan, and it came to 2.2s -- the dominant cost of every
    # page and every single-deck audit, spent re-deriving a corpus-wide constant.
    # Keyed on the precon card count so a re-ingest invalidates it rather than
    # leaving a long-running server serving bands from the previous corpus.
    return _commander_baselines(conn)


# Which population each Commander statistic is measured against.
#
# MEASURED 2026-09-02, 812 player decks (Archidekt, `source='archidekt'`)
# against the 190 precons. The precons are a designed product line -- built to
# a price, deliberately light on salt and tutors -- and that makes them a fine
# proxy for how people build MANA and a poor one for everything else:
#
#   lands   38.0 vs 36.0    ramp 13.0 vs 15.0   sources 45.5 vs 44.0
#   avg_mv  3.69 vs 3.09    tutors 0.0 vs 1.0   salt 20.3 vs 26.6
#
# So mana stays on the precons -- those numbers drive MANA_SOURCES_LOW, the
# finding that fires most, and a player population moves them by ~1 card while
# adding two selection effects. Curve, salt and tutors move to the players,
# where the precon values are describing WotC's product rules rather than
# Commander. `audit.py`'s own comment said this before there was data.
PRECON_STATS = ("lands", "ramp", "sources")
PLAYER_STATS = ("avg_mv", "tutors", "gc", "salt")
PRECON_SOURCE = "mtgjson_precon"
PLAYER_SOURCE = "archidekt"
_PRECON_LABEL = lambda n: f"{n} Commander precons"
_PLAYER_LABEL = lambda n: f"{n:,} player decks"


def commander_comparison(conn: sqlite3.Connection) -> dict:
    """Precons against player decks, statistic by statistic, for the Command
    Zone footnote -- which was hardcoded prose ("tutors banded 0-5 against the
    precon 0-1") and had rotted against the live bands it sat under (the band
    was 0-4, and player-derived). Every number here is read from the same two
    baseline calls the page's strip already makes, so it cannot rot again.

    Three counts travel with it because they are three different things: the
    190 precons, the 814 player decks every median is taken over, and the 812
    of those that clear `role_budget.COVERAGE_GATE` and so feed the role
    bands. 814 and 812 appeared on one screen as if one were a typo.
    """
    pre = _deck_source_baselines(conn, PRECON_SOURCE, _PRECON_LABEL)
    ply = _deck_source_baselines(conn, PLAYER_SOURCE, _PLAYER_LABEL)
    emp = role_budget.empirical_baselines(conn, role_budget.ROLE_SOURCE)
    keys = ("lands", "ramp", "sources", "avg_mv", "tutors", "salt")
    return {"precon": {k: pre[k] for k in keys},
            "player": {k: ply[k] for k in keys},
            "precon_n": pre["n"], "player_n": ply["n"],
            "annotated_n": emp["n"] if emp else 0}


def _commander_baselines(conn: sqlite3.Connection) -> dict:
    """Commander medians, drawn from TWO populations by statistic.

    Returns per-key provenance in `labels`, because two of the findings print
    the population they compared against and getting that wrong is the exact
    class of bug this codebase keeps producing -- the stat strip said "precon"
    for a Modern deck for months, and the LLM context said it for even longer.
    """
    pre = _deck_source_baselines(conn, PRECON_SOURCE, _PRECON_LABEL)
    ply = _deck_source_baselines(conn, PLAYER_SOURCE, _PLAYER_LABEL)
    # No player sample ingested: fall back to precons for everything rather
    # than reporting zeros, and say so in the label.
    if not ply["n"]:
        return pre
    # No PRECONS, the mirror case, and it was a 500 on every Commander page
    # (A1): `pre["bands"]` is empty, so the merge below raised
    # `KeyError: 'lands'`. The monthly precon refresh deleted all 190 before
    # fetching their replacements, so one failed fetch reached exactly this
    # state. The players are a worse population for mana, not no population --
    # the same degrade `role_budget.effective_targets` already makes -- and
    # every label names them, so the page says whose decks it is reading.
    if not pre["n"]:
        return ply
    out = dict(pre)
    for k in PLAYER_STATS:
        out[k] = ply[k]
    out["labels"] = {k: pre["label"] for k in PRECON_STATS} | {
        k: ply["label"] for k in PLAYER_STATS}
    # The band follows its statistic to the same population as the median,
    # or the strip would print a precon median beside a player band.
    out["bands"] = {k: pre["bands"][k] for k in PRECON_STATS} | {
        k: ply["bands"][k] for k in PLAYER_STATS}
    # A noun phrase, because every reader wraps it in its own words: the deck
    # page "Measured against {label}.", Import "Commander is measured against
    # {label}.", the advisor "deck vs {label}". It was "190 Commander precons
    # (mana) + 814 player decks (curve, salt, tutors)" -- shorthand, and
    # "curve" named no box on the strip, whose cell says avg cost (first-look L9).
    out["label"] = (f"{pre['label']} for mana, and {ply['label']} for avg cost, "
                    f"salt and tutors")
    out["n"] = pre["n"]
    out["player_n"] = ply["n"]
    return out


def _deck_source_baselines(conn: sqlite3.Connection, source: str,
                           label) -> dict:
    """Medians over every `corpus.deck` of one source. Joins on source rather
    than binding every deck id, for the reason `_field_baselines` learned."""
    # The annotation version is in the key because ramp is now a role count
    # (S7): a new annotation version moves every ramp and sources band.
    from .annotate import active_version
    key = ("deck_source", source, active_version(conn), db.corpus_epoch(conn))
    if key in _BASELINE_CACHE:
        return _BASELINE_CACHE[key]
    ramp = ramp_sql(conn)
    # `corpus.deck`, not `deck`: these are reference populations living in the
    # shared corpus, while bare `deck` resolves to the USER's decks. Unqualified
    # this returns 0 rows and every band silently vanishes.
    scope = """FROM corpus.deck_card dc
               JOIN corpus.deck d ON d.id = dc.deck_id"""
    agg = conn.execute(f"""
        SELECT dc.deck_id,
               COALESCE(SUM(CASE WHEN {LAND}
                                 THEN dc.quantity END), 0),
               COALESCE(SUM(CASE WHEN {NONLAND} AND {ramp}
                                 THEN dc.quantity END), 0),
               COALESCE(SUM(CASE WHEN c.is_game_changer=1
                                 THEN dc.quantity END), 0),
               COALESCE(SUM(CASE WHEN c.salt IS NOT NULL
                                  AND {NONLAND}
                                 THEN c.salt * dc.quantity END), 0),
               COALESCE(AVG(CASE WHEN {NONLAND}
                                 THEN c.mana_value END), 0)
        {scope} JOIN card c ON c.oracle_id = dc.oracle_id
        WHERE d.source = ?
        GROUP BY dc.deck_id""", (source,)).fetchall()
    # tutor_broad and tutor_typed are summed INDEPENDENTLY, so a card carrying
    # both counts twice -- matching what the per-deck version did.
    tut = dict(conn.execute(f"""
        SELECT dc.deck_id, COALESCE(SUM(dc.quantity), 0)
        {scope} JOIN card_predicate p ON p.oracle_id = dc.oracle_id
        WHERE d.source = ? AND p.predicate IN ('tutor_broad', 'tutor_typed')
        GROUP BY dc.deck_id""", (source,)))
    rows = [{"lands": a[1], "ramp": a[2], "sources": a[1] + a[2],
             "avg_mv": a[5], "tutors": tut.get(a[0], 0),
             "gc": a[3], "salt": a[4]} for a in agg]
    # READ the population's format rather than asserting it. Both sources here
    # (190 MTGJSON precons, 814 Archidekt player decks) are Commander and this
    # said so as a literal -- true, but true by coincidence. The moment a
    # non-Commander reference population is ingested into `corpus.deck` the
    # literal becomes a lie, and a baseline that mislabels its own population is
    # the bug `_field_baselines` and `deck_context` were both written to stop.
    pop_fmt = conn.execute(
        "SELECT format FROM corpus.deck WHERE source=? AND format IS NOT NULL "
        "GROUP BY format ORDER BY COUNT(*) DESC LIMIT 1", (source,)).fetchone()
    pop_fmt = pop_fmt[0] if pop_fmt else "commander"
    if not rows:
        out = _empty_baseline() | {"format": pop_fmt}
        _BASELINE_CACHE[key] = out
        return out
    who = label(len(rows))
    out = {k: st.median(r[k] for r in rows) for k in STAT_KEYS} | {
        "n": len(rows), "format": pop_fmt, "label": who,
        # One population, so every statistic names it -- populated here so
        # `_population()` never has to fall back to a mixed label.
        "labels": {k: who for k in STAT_KEYS},
        # Commander's rule: p20-p80, the same as its role bands (D14).
        "bands": _stat_bands(rows, role_budget.BAND_LO, role_budget.BAND_HI)}
    _BASELINE_CACHE[key] = out
    return out


def _field_rows(conn: sqlite3.Connection, fmt: str) -> list[dict]:
    """One stats row per complete maindeck in a constructed field, with the
    archetype the matcher gave it. Cached: both the format-wide baseline and
    every per-archetype baseline are cuts of this one scan.

    The maindeck only, and only lists that look complete: a truncated import
    would drag every median down, and `size >= 55` costs two decks out of
    13,277 while removing that whole class of error. Sideboards are excluded
    because the deck being audited is compared on its maindeck.
    """
    from .annotate import active_version
    key = ("field_rows", fmt, active_version(conn), db.corpus_epoch(conn))
    if key in _BASELINE_CACHE:
        return _BASELINE_CACHE[key]

    # JOIN to the format rather than pulling 13,277 ids into Python and binding
    # them back as `IN (?,?,...)`. That was not merely slow: SQLite's parameter
    # ceiling is 32,766, so at 2.5x the current Modern field the query stops
    # working altogether rather than getting slower -- and it was doing it
    # twice. The joins cost nothing the grouped scan was not already paying.
    if conn.execute("""SELECT COUNT(*) FROM meta_deck d JOIN meta_event e
                       ON e.id = d.event_id WHERE e.format = ?""",
                    (fmt,)).fetchone()[0] < MIN_POPULATION:
        return []

    ramp = ramp_sql(conn)
    scope = """FROM meta_deck_card m
               JOIN meta_deck d ON d.id = m.deck_id
               JOIN meta_event e ON e.id = d.event_id"""
    agg = conn.execute(f"""
        SELECT m.deck_id,
          COALESCE(SUM(CASE WHEN {LAND} THEN m.count END), 0),
          COALESCE(SUM(CASE WHEN {NONLAND} AND {ramp}
                            THEN m.count END), 0),
          COALESCE(SUM(CASE WHEN c.is_game_changer = 1 THEN m.count END), 0),
          COALESCE(SUM(CASE WHEN c.salt IS NOT NULL
                             AND {NONLAND}
                            THEN c.salt * m.count END), 0),
          COALESCE(AVG(CASE WHEN {NONLAND}
                            THEN c.mana_value END), 0),
          COALESCE(SUM(m.count), 0),
          d.archetype, d.archetype_kind
        {scope} JOIN card c ON c.oracle_id = m.oracle_id
        WHERE e.format = ? AND m.zone = 'main'
        GROUP BY m.deck_id""", (fmt,)).fetchall()
    tut = dict(conn.execute(f"""
        SELECT m.deck_id, COALESCE(SUM(m.count), 0)
        {scope} JOIN card_predicate p ON p.oracle_id = m.oracle_id
        WHERE e.format = ? AND m.zone = 'main'
          AND p.predicate IN ('tutor_broad', 'tutor_typed')
        GROUP BY m.deck_id""", (fmt,)))

    rows = [{"lands": a[1], "ramp": a[2], "sources": a[1] + a[2],
             "avg_mv": a[5], "tutors": tut.get(a[0], 0), "gc": a[3], "salt": a[4],
             "archetype": a[7], "kind": a[8]}
            for a in agg if a[6] >= 55]
    _BASELINE_CACHE[key] = rows
    return rows


def _rows_baseline(rows: list[dict], fmt: str, who: str) -> dict:
    """Medians and the field's band rule over a set of field rows."""
    return {k: st.median(r[k] for r in rows) for k in STAT_KEYS} | {
        "n": len(rows), "format": fmt, "label": who,
        # Every statistic comes from the one population, and saying so per
        # stat is what lets `_population()` and the deck page stop falling back
        # to the mixed-label path: `/api/deck/194` shipped `labels: {}` for
        # months.
        "labels": {k: who for k in STAT_KEYS},
        # The field's rule: p10-p90 padded by a card, the same as its role
        # bands (D14).
        "bands": _stat_bands(rows, role_budget.FIELD_BAND_LO,
                             role_budget.FIELD_BAND_HI, role_budget.FIELD_BAND_PAD)}


def _field_baselines(conn: sqlite3.Connection, fmt: str) -> dict:
    """Medians across the ingested tournament field for a constructed format.

    FORMAT-wide. A deck is judged against its own archetype where one is big
    enough -- see `archetype_baselines` and `stat_baselines` -- and this is the
    fallback and the format's headline population.

    A format with no ingested events returns n=0, which audit() reads as "do
    not compare" -- far better than comparing against zero and reporting every
    deck as infinitely over baseline.
    """
    # Cached like every other baseline: `_field_rows` is the scan, but taking
    # seven medians and fourteen percentiles over 14,572 rows is 70ms, and the
    # deck bundle asks for this three times per request.
    from .annotate import active_version
    key = ("field", fmt, active_version(conn), db.corpus_epoch(conn))
    if key in _BASELINE_CACHE:
        return _BASELINE_CACHE[key]
    rows = _field_rows(conn, fmt)
    if len(rows) < MIN_POPULATION:
        return _empty_baseline()
    out = _rows_baseline(rows, fmt,
                         f"{len(rows):,} {formats.get(fmt).name} tournament decks")
    _BASELINE_CACHE[key] = out
    return out


def archetype_baselines(conn: sqlite3.Connection, fmt: str,
                        archetype: str | None) -> dict | None:
    """The stat baseline for one archetype, or None below `MIN_FIELD_N`.

    S5 (Chris, 2026-09-15). A format-wide stat band spans every archetype at
    once, the same obstacle `role_budget` measured for roles: Modern `sources`
    read 17-42 across the field (deck 194's strip, 2026-09-15) because Eldrazi
    ramps and Temur Aggro does not, so a band that wide says "typical" about
    nearly anything. Measured the
    same day: 2,991 of the 3,020 Modern field decks that MANA_SOURCES_LOW would
    have fired on sat inside that format-wide band -- the finding and the strip
    disagreed on 99% of them. Conditioning on the archetype is the fix the role
    bands already made ("a constructed role band is meaningless until it is
    conditioned on archetype").

    Only decks the matcher placed CONFIDENTLY, for the reason
    `role_budget.field_baselines` gives: a colour fallback is a similarity
    bucket, and pooling it rebuilds the format-wide band.
    """
    if not archetype:
        return None
    from .annotate import active_version
    key = ("archetype", fmt, archetype, active_version(conn), db.corpus_epoch(conn))
    if key in _BASELINE_CACHE:
        return _BASELINE_CACHE[key]
    rows = [r for r in _field_rows(conn, fmt)
            if r["archetype"] == archetype and r["kind"] == "archetype"]
    if len(rows) < role_budget.MIN_FIELD_N:
        _BASELINE_CACHE[key] = None
        return None
    # "tournament", as the format-wide label says: "426 Modern Boros Energy
    # decks" left a newcomer to guess whose decks they were.
    b = _rows_baseline(rows, fmt,
                       f"{len(rows):,} {formats.get(fmt).name} {archetype} tournament decks")
    b["archetype"] = archetype
    _BASELINE_CACHE[key] = b
    return b


def stat_baselines(conn: sqlite3.Connection, deck_id: int, fmt: str,
                   base: dict | None = None) -> dict:
    """The ONE baseline a deck's stat strip and its stat findings both read.

    Commander: `baselines()`. Constructed: the deck's own archetype when it has
    one the matcher is sure of (or a person declared) with at least
    `MIN_FIELD_N` decks behind it, the whole field otherwise. `base`, when
    passed, is a format baseline the caller already holds.
    """
    b = base if (base or {}).get("format") == fmt else baselines(conn, fmt)
    if formats.get(fmt).population != formats.FIELD or not b["n"]:
        return b
    cls = archetypes.classify_deck(conn, deck_id, fmt)
    if cls["kind"] not in ("archetype", "declared"):
        return b
    return archetype_baselines(conn, fmt, cls["archetype"]) or b


def bracket_label(detected: int | None) -> str | None:
    """The ONE spelling of a detected bracket, for every surface that prints it.

    Detection can return 1, and bracket 1 cannot be told from bracket 2 by
    anything in a list that the rule table measures -- so a clean list reads
    "1-2". Before 2026-09-15 the deck header printed "bracket 1", the upgrade
    warning printed "1-2" and the advisor printed whatever the column held:
    three surfaces, two answers, one deck. None stays None (a constructed deck
    has no bracket at all).
    """
    if detected is None:
        return None
    return "1-2" if detected == 1 else str(detected)


def effective_bracket(detected: int | None) -> int | None:
    """What comparisons use: "1-2" compares as 2.

    A combo's bracket floor is never below 2 (`combos.bracket_floor`), so a
    deck detected at 1 and a pick with floor 2 were reported as "raising" the
    deck's bracket when the pick changes nothing a pod would agree on.
    """
    return None if detected is None else max(detected, 2)


def bracket_limits(conn: sqlite3.Connection) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for b, rule, kind, val in conn.execute(
            "SELECT bracket_id, rule, limit_kind, limit_value FROM bracket_rule"):
        out.setdefault(b, {})[rule] = (kind, val)
    return out


# How each bracket rule reads to a player. The rule keys are `bracket_rule`
# data; these are only their names in a sentence.
_RULE_NAME = {"mass_land_denial": "Mass land destruction",
              "extra_turns": "Extra turns",
              "two_card_combo": "A strong two-card combo"}


def _breaks(limits: dict, b: int, observed: dict) -> list[tuple[str, int]]:
    """(rule, observed count) for every hard rule the list breaks at bracket b.
    `discouraged` rules never count: they are advice, not a line."""
    out = []
    for rule, (kind, val) in limits[b].items():
        got = observed.get(rule)
        if got is None:
            continue
        if (kind == "max_count" and got > val) or (kind == "forbidden" and got > 0):
            out.append((rule, got))
    return out


def _break_reason(limits: dict, b: int, rule: str, got: int) -> str:
    """One broken rule as a sentence a player can check against the list.

    This printed `game_changers=4 exceeds max 3` -- the rule table's own key
    and operator -- on the deck page (E4). The bracket named is the one the
    rule rules OUT, so the reader learns both the fact and its consequence.
    """
    if rule == "game_changers":
        allowed = limits[b][rule][1] or 0
        return (f"{got} Game Changer{'' if got == 1 else 's'} — bracket {b} "
                f"allows {allowed if allowed else 'none'}")
    first_ok = min((x for x in limits
                    if limits[x].get(rule, ("allowed", None))[0] != "forbidden"),
                   default=b + 1)
    if rule == "two_card_combo" and got > 1:
        return f"{got} strong two-card combos — not allowed below bracket {first_ok}"
    return f"{_RULE_NAME.get(rule, rule)} — not allowed below bracket {first_ok}"


def _combo_reason(k: dict, floor: int) -> str:
    what = ("a cheap two-card infinite combo" if floor >= 4 else
            "a two-card infinite combo" if combos.is_infinite(k.get("produces"))
            else "a strong two-card combo")
    return f"{k.get('pieces')} — {what}, not allowed below bracket {floor}"


# Detected 1 means nothing in the list rules bracket 1 out. It is printed as
# "1-2" because what separates 1 from 2 beyond that is intent. NOT, as this
# used to say, "mechanically identical": extra turns are forbidden at bracket 1
# and only discouraged at 2 (`bracket_rule`), which is why a deck with one
# Time Warp detects as 2.
_ONE_TWO = ("No Game Changers, extra turns, mass land destruction or two-card "
            "combos, so nothing here rules out bracket 1 — whether it plays as "
            "1 or 2 is about intent, which a list can't show")


def detect_bracket(conn: sqlite3.Connection, s: dict,
                   present: list[dict] | None = None) -> tuple[int, list[str]]:
    """Lowest bracket the list can claim: the rule table AND its combos' effect.

    Two halves, because they answer two different questions and only the first
    existed. The rule table (`bracket_rule`) counts TAGS: Game Changers, mass
    land denial, extra turns, and "two-card combo" read as a Spellbook power
    tag of Ruthless/Spicy/Powerful. The upgrade ceiling, meanwhile, judged a
    combo by its EFFECT through `combos.bracket_floor` -- so the same deck got
    two answers. Deck 193 (Aggravated Assault + Neheb, tagged Spicy, mana value
    0: a cheap two-card infinite) detected as bracket 3 while the upgrade page
    held that exact combo back as bracket 4 (S3, Chris 2026-09-15: detection
    follows the effect). Detected = max(rule table, highest floor among the
    combos fully assembled in the deck).

    `present` is `combos_present(...)` when the caller already has it; `s`
    alone is enough for the rule table.
    """
    limits = bracket_limits(conn)
    observed = {"game_changers": s["gc"], "mass_land_denial": s["mass_land_denial"],
                "extra_turns": s["extra_turn"],
                "two_card_combo": s.get("combo_2card_strong", 0)}
    ruled = max(limits) if limits else 4
    for b in sorted(limits):
        if not _breaks(limits, b, observed):
            ruled = b
            break
    ruled = min(ruled, 4)

    # Only a floor ABOVE 2 says anything: `bracket_floor` never returns less
    # than 2, because the scale it answers for has no "safe below 2", so a
    # harmless three-card line would otherwise lift every clean 1-2 list to 2.
    floors = [(f, k) for k in (present or [])
              if (f := combos.bracket_floor(k.get("tag"), k.get("n") or 0,
                                            k.get("mv"), k.get("produces"))) > 2]
    detected = max([ruled] + [f for f, _ in floors])

    if detected == 1:
        return 1, [_ONE_TWO]
    combo_why = [_combo_reason(k, f) for f, k in floors if f == detected]
    rule_why = [_break_reason(limits, detected - 1, rule, got)
                for rule, got in _breaks(limits, detected - 1, observed)
                if not (combo_why and rule == "two_card_combo")] \
        if (detected - 1) in limits else []
    return detected, rule_why + combo_why[:3]


def combos_present(conn: sqlite3.Connection, deck_id: int, src: str = "",
                   *, fmt: str) -> list[dict]:
    """Combos fully assembled in the deck, legal IN THIS FORMAT.

    The format was hardcoded to commander, so a Modern deck was scored on
    combos that are only legal in Commander. `combo_legality` carries every
    format, so the fix is to ask it the right question."""
    # Assembled means IN THE DECK (S13): main + commander. A piece in `maybe`
    # completed a combo here and raised the detected bracket; a piece in a
    # Modern sideboard is not in the game-one deck either.
    marks = ",".join("?" * len(formats.SIZE_ZONES))
    rows = conn.execute(f"""
      SELECT k.id, k.bracket_tag, k.card_count, k.mana_value_needed,
             (SELECT group_concat(c2.name,' + ') FROM combo_card cc2
              JOIN card c2 ON c2.oracle_id=cc2.oracle_id WHERE cc2.combo_id=k.id),
             (SELECT group_concat(feature,'; ') FROM combo_produces WHERE combo_id=k.id)
      FROM combo k JOIN combo_card cc ON cc.combo_id=k.id
      JOIN {src}deck_card dc ON dc.oracle_id=cc.oracle_id AND dc.deck_id=?
                            AND dc.zone IN ({marks})
      WHERE k.template_count=0
        AND EXISTS(SELECT 1 FROM combo_legality WHERE combo_id=k.id AND format=?)
      GROUP BY k.id HAVING COUNT(DISTINCT cc.oracle_id)=k.card_count
      ORDER BY k.popularity DESC""", (deck_id, *formats.SIZE_ZONES, fmt)).fetchall()
    return [dict(zip(("id", "tag", "n", "mv", "pieces", "produces"), r)) for r in rows]


class Finding(dict):
    pass


# ---- the draft-aware audit (plans/brew.md, Defaults) ----------------------
#
# A Brew build is a real deck from its first turn, and it is built in pieces:
# the core first, the mana base last (the plan's phase 4, which the engine
# computes). Audited as a finished deck, a 16-card Historic core read
# "16 cards; Historic requires at least 60 (-44)" at ERROR, "16 mana sources
# (0 lands + 0 ramp)" below the field band, and every spell castable 0% of the
# time -- six findings describing a deck nobody has built yet, over the one
# fact the guide strip already says ("no lands").
#
# Held back are exactly the findings computed from the deck's SIZE or its
# LANDS, because on a draft under size both are unfinished by definition:
#
#   DECK_SIZE                   the size itself
#   MANA_SOURCES_LOW            lands + ramp against the field band
#   CURVE_VS_MANA               the same sources, against the curve
#   MANA_UNCASTABLE / _STRAINED hypergeometric over a library that is not
#                               the deck yet, with sources not yet added
#   MANA_PLAN                   "fill the empty slots with N lands" -- 44 of
#                               them on that core; `manabase` answers this
#
# Everything else is reported as usual -- legality, copy limits, combos, the
# role bands (a draft BELOW its removal band is being told what is still to
# do, which is the point of measuring it) -- and the hold lifts the moment the
# main deck reaches the format's size or Chris marks the build done.
DRAFT_HELD = {"DECK_SIZE": "deck size",
              "MANA_SOURCES_LOW": "how many mana sources it runs",
              "CURVE_VS_MANA": "its curve against its mana",
              "MANA_UNCASTABLE": "whether each spell can be cast on time",
              "MANA_STRAINED": "whether each spell can be cast on time",
              "MANA_PLAN": "which lands to add"}


def draft_under_size(conn: sqlite3.Connection, deck_id: int,
                     rules: formats.Format, size: int) -> bool:
    """A Brew draft (`brew.status = 'draft'`) whose deck is under its format's
    size: the one state the findings above are held back in.

    Reads the `brew` table directly rather than importing `brew.py`, which is
    the model loop and has no business in the audit's import graph. A database
    with no `brew` table -- `connect_shared`'s in-memory user, or a member file
    from before Brew that has not been migrated -- has no drafts.
    """
    if size >= rules.deck_size:
        return False
    try:
        row = conn.execute("SELECT status FROM brew WHERE deck_id=?",
                           (deck_id,)).fetchone()
    except sqlite3.OperationalError as e:
        if "no such table" not in str(e):
            raise
        return False
    return bool(row) and row[0] == "draft"


def _population(b: dict, stat: str) -> str:
    """Which population a given statistic's baseline came from.

    Commander now draws mana from the precons and curve/salt/tutors from the
    player sample, so `b["label"]` describes the MIX and is wrong for any one
    number. Two findings print this, and printing the wrong population is
    exactly the failure this codebase keeps rediscovering.
    """
    return (b.get("labels") or {}).get(stat) or b.get("label") or ""


# What each `coherence.CARE_FLOOR` type is called, and what a card has to do to
# count toward it. "…only 2/63 nonland cards (3%) are one" was the sentence on
# deck 196: "one" what? A counter is not a thing a card can BE, and neither is
# a token, so those two say what the counted cards do instead.
_CARES = {
    "enchantment": ("enchantments", "are enchantments"),
    "artifact": ("artifacts", "are artifacts"),
    "equipment": ("Equipment", "are Equipment"),
    "aura": ("Auras", "are Auras"),
    "token": ("tokens", "make tokens"),
    "counter": ("+1/+1 counters", "use +1/+1 counters"),
}


def plan_claim(pl: dict, supported: bool = False) -> str:
    """The rest of "Commander cares about …" for one `plan_alignment` row."""
    t = pl["cares_about"]
    noun, does = _CARES.get(t, (f"{t}s", f"are {t}s"))
    share = f"{pl['count']} of {pl['of']} nonland cards ({pl['density']:.0%}) {does}"
    return f"{noun}; {share}" if supported else f"{noun}, but only {share}"


def _role_claim(off: list[dict]) -> str:
    """The off-band roles as a sentence, for either population's band.

    `removal_spot` is an ontology key, not a phrase. The band meter beneath
    this claim already renders it as "removal spot"; the claim printing the
    raw key put two spellings of the same role two lines apart, and the
    readers are Magic players, not people who write predicates. Swapping the
    underscore for a space was half of that: "removal spot", "removal mass"
    and "neutralise" are still engine word order, so the claim now says what a
    player calls them (`role_names`, first-look D4).
    """
    # "(above 5-10)" read to several players as a target they had beaten; the
    # word "band" makes it a range the deck sits outside of.
    return "; ".join(
        f"{role_names.display(r['role'])} {r['count']} "
        f"({'below' if r['status'] == 'low' else 'above'} the "
        f"{r['low']}-{r['high']} band)" for r in off)


# E4: "No LLM role annotations for this deck; run `decksmith annotate decks`"
# was the sentence on the deck page -- an engine term and a shell command, to
# Magic players. The command survives in the evidence as `fix`.
_NOT_SORTED = ("None of this deck's cards have been sorted into roles yet, so "
               "its roles can't be compared.")


def _plural(n: int, word: str) -> str:
    """"1 spell" / "3 spells". `spell(s)` read as an unfinished sentence."""
    return f"{n} {word}" + ("" if n == 1 else "s")


def _has_field(conn: sqlite3.Connection, fmt: str | None) -> bool:
    """Whether any tournament decks of this format are ingested at all."""
    return conn.execute(
        """SELECT 1 FROM meta_deck d JOIN meta_event e ON e.id = d.event_id
           WHERE e.format = ? LIMIT 1""", ((fmt or "").lower(),)).fetchone() is not None


def audit(conn: sqlite3.Connection, deck_id: int, base: dict | None = None) -> list[Finding]:
    fmt = conn.execute("SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()[0]
    rules = formats.get(fmt)
    s = deck_stats(conn, deck_id, fmt=fmt)
    # A baseline carries the format it was measured on, and one that does not
    # match this deck is DISCARDED rather than used. Every caller that hoists
    # `baselines(conn)` out of a loop -- the default format is commander --
    # would otherwise measure a 60-card deck against 190 hundred-card singleton
    # decks and report its 22 lands as "24 short of 46". That was a live bug in
    # scripts/audit.py, and `baselines()` had already fixed the same mistake
    # inside itself once (see its docstring). Making the mismatch unusable is
    # the only version of the fix that stays fixed.
    b = base if (base or {}).get("format") == fmt else baselines(conn, fmt)
    # Two gates, and they answer different questions. `rules.has_commander`
    # decides whether a finding is even MEANINGFUL here -- brackets, salt and
    # the commander findings are Commander concepts, and emitting them against
    # a 60-card deck is a category error, not a strict measurement. `b["n"]`
    # decides whether there is a population to compare against at all.
    cmdr_format = rules.has_commander
    measured = b["n"] >= MIN_POPULATION
    # Whose prices: the member's market (`prices`). A priced finding stores it
    # in its evidence, so the note the normaliser writes on READ uses the
    # symbol the numbers were measured in -- but only when it is NOT dollars.
    # Evidence without one reads as dollars (`prices.of_evidence`), and adding
    # the key for everyone would change every stored priced finding's
    # evidence, so `refresh` would file a "new" run for each of those decks
    # that differed from the old one in nothing a player can see.
    mkt = prices.market(conn)
    priced = {} if mkt is prices.USD else {"market": mkt.key}
    F: list[Finding] = []

    def add(layer, code, claim, severity="warn", subject=None, **ev):
        F.append(Finding(layer=layer, code=code, claim=claim, severity=severity,
                         subject=subject, evidence=ev))

    # ---- diagnosis -----------------------------------------------------
    # Brackets are a Commander construct end to end: the rules table, the
    # ceilings, the whole 1-5 scale. A Modern deck has no bracket.
    if cmdr_format:
        bracket, why = detect_bracket(conn, s, combos_present(conn, deck_id, fmt=fmt))
        label = bracket_label(bracket)
        # The reasons are bullets, and only bullets. They were ALSO joined onto
        # the claim, so every renderer printed the 1-2 sentence twice (E4).
        add("diagnosis", "BRACKET_DETECTED", f"Plays as bracket {label}",
            "info", bracket=bracket, label=label, reasons=why)

        cmd = conn.execute("""SELECT c.name FROM deck_card dc JOIN card c USING(oracle_id)
            WHERE dc.deck_id=? AND dc.zone='commander'""", (deck_id,)).fetchone()
        if cmd:
            add("diagnosis", "COMMANDER", f"Commander: {cmd[0]}", "info", name=cmd[0])
        else:
            cands = conn.execute(f"""SELECT c.name FROM deck_card dc JOIN card c USING(oracle_id)
                WHERE dc.deck_id=? AND c.can_command=1 AND {coherence.IN_DECK}""",
                (deck_id,)).fetchall()
            if len(cands) > 1:
                # "2 cards could legally be the commander" is useful advice in
                # Commander and nonsense in Modern, where Ragavan is just a
                # one-drop.
                add("diagnosis", "COMMANDER_AMBIGUOUS",
                    f"{len(cands)} cards could legally be the commander; none assigned",
                    "warn", candidates=[r[0] for r in cands][:15])

    # ---- measurement ---------------------------------------------------
    problem = formats.size_error(rules, s["size"])
    if problem:
        add("measurement", "DECK_SIZE", problem, "error",
            have=s["size"], want=rules.deck_size, format=rules.name)

    # Legality and copy limits, on every deck however it arrived (S2). The
    # builder's prompt and the help text both promised this check for months
    # while nothing ran it; `legality.py` is the one implementation, shared
    # with Brew's `propose` check (Build's `verify_draft` until Stage B) so a
    # pencilled card and a pasted list are refused for the same reasons.
    probs = legality.problems(conn, fmt, legality.deck_entries(conn, deck_id))
    illegal = [p for p in probs if p["code"] == legality.ILLEGAL_CARD]
    over = [p for p in probs if p["code"] == legality.COPY_LIMIT]
    pending = [p for p in probs if p["code"] == legality.UNRELEASED_CARD]
    if illegal:
        add("measurement", legality.ILLEGAL_CARD,
            f"{illegal[0]['name']} is {illegal[0]['detail']}" if len(illegal) == 1
            else f"{len(illegal)} cards aren't allowed in {rules.name}",
            "error", format=rules.name,
            cards=[{k: p[k] for k in ("name", "oracle_id", "detail")} for p in illegal])
    if over:
        add("measurement", legality.COPY_LIMIT,
            f"{over[0]['name']}: {over[0]['detail']}" if len(over) == 1
            else f"{len(over)} cards are over {rules.name}'s copy limit",
            "error", format=rules.name,
            cards=[{k: p[k] for k in ("name", "oracle_id", "detail")} for p in over])
    # `warn`, not `error`: a deck built the week before a set drops is early,
    # not broken, and the date is the entire answer. Reported separately from
    # ILLEGAL_CARD so the one-line claim cannot say "12 cards aren't allowed in
    # Standard" about twelve cards that will be allowed on 2026-10-02.
    if pending:
        add("measurement", legality.UNRELEASED_CARD,
            f"{pending[0]['name']} is {pending[0]['detail']}" if len(pending) == 1
            else f"{len(pending)} cards aren't released yet",
            "warn", format=rules.name,
            cards=[{k: p[k] for k in ("name", "oracle_id", "detail")} for p in pending])

    # Every comparison below needs a population. Without one, say so once
    # rather than measuring against zero.
    if not measured:
        # Player words (E4). The command to fix it rode in the claim, on the
        # deck page, to a pod that does not run commands; it stays in the
        # evidence for the CLI and the docs. "Salt" only where salt is judged
        # (S11), and "tournament results" only where the population IS one.
        what = "mana, curve or salt" if cmdr_format else "mana or curve"
        pop = ("tournament results are" if rules.population == formats.FIELD
               else "reference decks are")
        add("measurement", "NO_BASELINE",
            f"No {rules.name} {pop} loaded yet, so this deck isn't compared on "
            f"{what}.", "info", format=rules.name,
            fix=f"decksmith meta ingest YYYY MM {fmt}")

    # ONE judgement (S5): a stat finding fires only when the strip cell for
    # that stat says `below`/`above`. They used to be two different rules --
    # the strip read a band, the finding read "4 short of the MEDIAN" -- and on
    # 2,991 of 3,020 Modern field decks the finding fired beside a strip cell
    # reading "typical". `sb` is the very baseline the strip reads
    # (`stat_baselines`: the deck's own archetype where it is big enough).
    # Severity keeps its old escalation: an error where the old median
    # threshold is ALSO crossed.
    sb = stat_baselines(conn, deck_id, fmt, b) if measured else b
    bands = sb.get("bands") or {}

    def verdict(stat):
        lo, hi = bands.get(stat, (None, None))
        return stat_verdict(s[stat], lo, hi)

    def band_text(stat, fmt_num=lambda v: f"{v:g}"):
        lo, hi = bands[stat]
        return f"the {fmt_num(lo)}-{fmt_num(hi)} band for {_population(sb, stat)}"

    deficit = sb["sources"] - s["sources"]
    if measured and verdict("sources") == "below":
        lo, hi = bands["sources"]
        add("measurement", "MANA_SOURCES_LOW",
            f"{s['sources']} mana sources ({s['lands']} lands + {s['ramp']} ramp)"
            f" — below {band_text('sources')}",
            "error" if deficit >= 8 else "warn",
            have=s["sources"], baseline=sb["sources"], low=lo, high=hi,
            lands=s["lands"], ramp=s["ramp"],
            population=_population(sb, "sources"))

    # A JOINT check and it stays one: a heavy curve is fine on a deep mana
    # base, and a light mana base is fine under a low curve. It now also needs
    # the strip to agree that at least one half is out of band, and it names
    # both numbers, so the reader can find both cells it is talking about.
    if (measured and s["avg_mv"] > sb["avg_mv"] + 0.25 and deficit > 0
            and (verdict("avg_mv") == "above" or verdict("sources") == "below")):
        add("measurement", "CURVE_VS_MANA",
            f"Average cost {s['avg_mv']:.2f} is above the median of "
            f"{sb['avg_mv']:.2f} while {s['sources']} mana sources is below the "
            f"median of {sb['sources']:g}, for {_population(sb, 'avg_mv')} — "
            f"the worst pairing for consistency",
            "error", avg_mv=s["avg_mv"], baseline=sb["avg_mv"],
            sources=s["sources"], sources_baseline=sb["sources"],
            population=_population(sb, "avg_mv"))

    # Salt is an EDHREC measure of how a card reads at a CASUAL COMMANDER
    # table. Scoring a tournament Modern deck on it says only that tournament
    # Modern is unfriendly, which is not news and not a defect.
    if cmdr_format and measured and verdict("salt") == "above":
        add("measurement", "SALT_HIGH",
            f"Total salt {s['salt']:.1f} — above "
            f"{band_text('salt', lambda v: f'{v:.1f}')}, so it reads as more "
            f"oppressive than its bracket suggests",
            "warn", salt=s["salt"], baseline=sb["salt"],
            low=bands["salt"][0], high=bands["salt"][1],
            population=_population(sb, "salt"))

    present = combos_present(conn, deck_id, fmt=fmt)
    if present:
        add("diagnosis", "COMBO_PRESENT",
            f"{_plural(len(present), 'assembled combo')} in the list; "
            f"{s['combo_2card_strong']} are strong two-card lines",
            "warn" if s["combo_2card_strong"] else "info",
            combos=[{"pieces": k["pieces"], "tag": TAG_NAME.get(k["tag"], k["tag"]),
                     "produces": k["produces"]} for k in present[:8]])

    # `combos.plan` is bracket-ceilinged, and brackets are Commander's. The
    # assembled-combo finding above is format-correct and stays for everyone.
    cp = combos.plan(conn, deck_id, limit=6) if cmdr_format else {
        "picks": [], "over_bracket": []}
    if cp["picks"]:
        ceil = (f" within bracket {cp['bracket_ceiling']}"
                if cp["bracket_ceiling"] else "")
        add("prescription", "COMBO_ONE_AWAY",
            f"{_plural(len(cp['picks']), 'combo')} one card away{ceil}, {mkt.money(cp['spend'])}"
            + (" — deck is full, each needs a cut" if cp["needs_cut"] else ""),
            "info", spend=cp["spend"], **priced, needs_cut=cp["needs_cut"],
            ceiling=cp["bracket_ceiling"],
            options=[{"add": k["add"], "with": k["pieces"], "tag": k["tag"],
                      "price": k["price"], "owned": k["owned"],
                      "anchor": k["anchor"], "bracket": k["bracket_floor"],
                      # Whole, not `[:70]`: the fixed cut stored "Infinite
                      # creature ETB; Infin" and "…colorless m" on deck 196
                      # (first-look B6). `findings` trims on READ, on the `;`
                      # boundary, which also hides the half-word in findings
                      # stored before this.
                      "produces": k["produces"] or ""} for k in cp["picks"]])
    if cp["over_bracket"]:
        # "further" only beside the one-card-away finding it continues (B5).
        combo = "further combo" if cp["picks"] else "combo"
        add("prescription", "COMBO_OVER_BRACKET",
            f"{_plural(len(cp['over_bracket']), combo)} excluded as too powerful "
            f"for bracket {cp['bracket_ceiling']}",
            "info", options=[{"add": k["add"], "bracket": k["bracket_floor"],
                              "tag": k["tag"]} for k in cp["over_bracket"]])

    # ---- does the deck do what its commander asks? ----
    for pl in coherence.plan_alignment(conn, deck_id):
        if pl["density"] < pl["floor"]:
            add("diagnosis", "PLAN_UNSUPPORTED",
                f"Commander cares about {plan_claim(pl)}", "warn", **pl)
        else:
            add("diagnosis", "PLAN_SUPPORTED",
                f"Commander cares about {plan_claim(pl, supported=True)}",
                "info", **pl)

    mr = coherence.mentor_reach(conn, deck_id)
    if mr and mr["at_base"] < 0.40:
        add("diagnosis", "MENTOR_REACH",
            f"Mentor hits only {mr['at_base']:.0%} of creatures at printed power "
            f"{mr['base_power']}, but {mr['at_pumped']:.0%} once self-pumped to "
            f"{mr['pumped_power']} — evaluate the plan, not the printed card",
            "info", **mr)

    anti = coherence.targeting_anti_synergy(conn, deck_id)
    if anti:
        add("diagnosis", "ANTI_SYNERGY_SHROUD",
            f"{', '.join(anti['shroud_sources'])} grants SHROUD, which blocks your "
            f"own targeting too — locks out {anti['equipment']} equipment / "
            f"{anti['auras']} auras"
            + (" and the commander's self-targeting ability"
               if anti["commander_self_targets"] else ""),
            "warn", **anti)

    # ---- role budget (requires LLM annotations) ----
    # Two populations, and which one applies is a property of the FORMAT.
    #
    # Commander compares against the 190 precons, because there is no
    # Commander field to measure. Constructed compares against the tournament
    # field, PER ARCHETYPE -- measured 2026-09-02, and the archetype
    # conditioning is not a refinement but the whole thing: format-wide, Modern
    # `ramp` is p20-p80 0-18, because Eldrazi runs 17-22 and Temur Aggro runs
    # 0-0. See the block above `field_baselines` in role_budget.py for the three
    # measurements that fixed the rule, including why the "82% annotation
    # coverage" that blocked this was counting lands.
    if rules.population == formats.FIELD:
        cls = archetypes.classify_deck(conn, deck_id, fmt)
        # "declared" is a person naming the deck; "archetype" is the matcher
        # being sure. Both are a real population. A colour fallback is not.
        bud = (role_budget.evaluate_field(conn, deck_id, fmt, cls["archetype"])
               if cls["kind"] in ("archetype", "declared") else None)
        if bud and bud["usable"]:
            off = [r for r in bud["rows"] if r["status"] != "ok"]
            if off:
                # Same wording discipline as the Commander finding below: this
                # is where the deck sits against decks people took to
                # tournaments, not a specification. The field is netdecked, so
                # the band is p10-p90 padded by a card and still contains 98%
                # of it -- being outside means being in the tail, which is
                # worth saying, and is not a fault.
                add("measurement", "ROLE_BUDGET",
                    f"Against {off[0]['source']}: " + _role_claim(off),
                    "warn", coverage=bud["coverage"], nonland=bud["nonland"],
                    rows=off, archetype=bud["archetype"], format=rules.name,
                    archetype_kind=cls["kind"])
        elif cls["kind"] == "unavailable" and not _has_field(conn, fmt):
            # No archetype definitions ingested for this format at all. Only
            # Modern and Standard have been ingested; Pioneer and Legacy are
            # rows in formats.py with nothing behind them, and telling a
            # Pioneer deck it "matches no archetype" would blame the deck for
            # a gap in the data.
            add("measurement", "ROLE_BUDGET_UNAVAILABLE",
                f"No {rules.name} tournament field has been ingested, so there "
                f"is nothing to compare this deck's roles against",
                "info", format=rules.name,
                fix=formats.ingest_hint(rules, (fmt or "").lower()))
        elif cls["kind"] != "archetype":
            # Also reached by a format with a field but no DEFINITIONS to match
            # against: Historic's field is magic.gg's WotC-labelled event lists
            # (plans/brew.md D15) and MTGOFormatData has no Historic file, so
            # `classify_deck` answers "unavailable" while 109 named decks sit
            # in the field. Saying "no field ingested" there was false; saying
            # "say which one it is" is true, because declaring one works.
            #
            # A colour fallback ("Azorius Unknown") is a similarity bucket, not
            # an archetype. Pooling those decks would rebuild the format-wide
            # band that the measurement rejected, so say nothing instead.
            # The deck is the thing we cannot name, not the format -- so this
            # one is ANSWERABLE, and says so. `candidates` is what the deck
            # page offers as a picker; naming the closest colour bucket first
            # gives the reader something to recognise.
            add("measurement", "ROLE_BUDGET_UNAVAILABLE",
                f"No {rules.name} archetype matched this deck automatically — "
                f"say which one it is and its roles get compared against those "
                f"decks (format-wide bands span a third of a deck, so they are "
                f"not offered)",
                "info", format=rules.name, archetype=cls["archetype"],
                kind=cls["kind"], askable=True)
        elif bud is None:
            add("measurement", "ROLE_BUDGET_UNAVAILABLE",
                f"Fewer than {role_budget.MIN_FIELD_N} {cls['archetype']} decks in "
                f"the ingested {rules.name} field — too few to read a band from",
                "info", format=rules.name, archetype=cls["archetype"],
                kind=cls["kind"], askable=True)
        else:
            add("measurement", "ROLE_BUDGET_UNAVAILABLE", _NOT_SORTED, "info",
                fix="decksmith annotate decks")
    elif (bud := role_budget.evaluate(conn, deck_id))["usable"]:
        off = [r for r in bud["rows"] if r["status"] != "ok"]
        if off:
            # Worded as a COMPARISON, not a prescription. The band is where 190
            # WotC precons sit, and precons are bracket 2 by definition -- so
            # "outside it" means unusual for a precon, not wrong. `tutor` reads
            # 0-1 because precons avoid tutors; running three is a choice, and
            # "want 0-1" told you it was a fault.
            src = off[0]["source"]
            add("measurement", "ROLE_BUDGET",
                f"Against {src}: " + _role_claim(off),
                "warn", coverage=bud["coverage"], nonland=bud["nonland"], rows=off)
    else:
        add("measurement", "ROLE_BUDGET_UNAVAILABLE", _NOT_SORTED, "info",
            fix="decksmith annotate decks")

    # ---- mana: can the deck cast its own cards? ----
    cast = mana.castability(conn, deck_id)
    src = mana.source_counts(conn, deck_id)
    ident = deck_identity(conn, deck_id)
    dead = [r for r in cast if r["p"] < 0.50]
    weak = [r for r in cast if 0.50 <= r["p"] < 0.75]
    if dead:
        add("measurement", "MANA_UNCASTABLE",
            f"{_plural(len(dead), 'spell')} castable on curve less than half the time; "
            f"worst is {dead[0]['name']} at {dead[0]['p']:.0%}",
            "error", subject=None,
            spells=[{"name": r["name"], "cost": r["cost"], "p": round(r["p"], 3),
                     "color": r["color"], "pips": r["pips"], "have": r["have"],
                     "want": r["want"]} for r in dead[:10]],
            sources={c: n for c, n in src.items() if c in ident})
    if weak:
        # "further" only when the error finding above it exists. Deck 196 has no
        # spell under 50% and read "1 further spell between 50% and 75%
        # castable on curve" -- further than what? (first-look B5)
        spell = "further spell" if dead else "spell"
        add("measurement", "MANA_STRAINED",
            f"{_plural(len(weak), spell)} castable on curve only 50–75% of the time",
            "warn",
            spells=[{"name": r["name"], "cost": r["cost"], "p": round(r["p"], 3)}
                    for r in weak[:10]])

    # ---- prescription: a concrete land plan ----
    lp = manafix.plan(conn, deck_id)
    if lp["picks"]:
        # "swap in with 5 lands" was two verbs' grammar in one phrase, and a
        # newcomer read deck 211's claim twice (first-look, 2026-09-16).
        lands = _plural(len(lp['picks']), 'land')
        lead = (f"fill the empty slots with {lands}" if lp["mode"] == "fill"
                else f"swap in {lands}")
        # Only promise cuts when there ARE cuts. A full deck whose spells are
        # all comfortably castable yields no cut candidates, and the sentence
        # went on saying "cutting the least castable spells" over an empty
        # list -- which only became reachable once source counting was fixed.
        add(("prescription"), "MANA_PLAN",
            f"{lead} for {mkt.money(lp['spend'])}"
            + (", cutting the spells hardest to cast" if lp["cuts"] else
               ", but nothing here is a clear cut — the spells all cast"
               if lp["mode"] == "swap" else ""),
            "info", mode=lp["mode"], spend=lp["spend"], **priced,
            deficits=lp["deficits"],
            picks=[{"name": p["name"], "produces": p["produces"],
                    "price": p["price"], "owned": p["owned"]} for p in lp["picks"]],
            cuts=[{"name": c["name"], "p": c["p"]} for c in lp["cuts"]])

    # color identity: does any single legal commander cover every card?
    #
    # Commander-only, and it had no gate. Colour identity is a rule of THIS
    # FORMAT -- it exists because a commander bounds what the 99 may contain --
    # and Modern has no commander to bound anything. Ungated, whether a Modern
    # deck got an ERROR about its commander came down to whether the list
    # happened to include a legendary creature covering its own colours: deck
    # 194 did and stayed silent, a burn deck did not and was told its mana base
    # was illegal.
    if cmdr_format:
        # The deck's zones only (S13). Three off-colour cards in `maybe` made
        # this an ERROR on a legal deck, reproduced 2026-09-15.
        ids = conn.execute(f"""SELECT c.color_identity, c.can_command, c.name
            FROM deck_card dc JOIN card c USING(oracle_id)
            WHERE dc.deck_id=? AND {coherence.IN_DECK}""",
            (deck_id,)).fetchall()
        need = set()
        for ci, _, _ in ids:
            need |= set(json.loads(ci))
        covers = [n for ci, cmd, n in ids if cmd and set(json.loads(ci)) >= need]
        if need and not covers:
            add("measurement", "COLOR_IDENTITY",
                f"No legal commander in the list covers the deck's full color identity "
                f"{''.join(sorted(need))}", "error", identity=sorted(need))

    # ---- a Brew draft under size: see DRAFT_HELD ----
    # Filtered after the fact rather than skipped at each site, so the six
    # sites above stay exactly what a finished deck runs, and the one finding
    # left in their place says what is waiting -- an empty Mana section must
    # not read as a verdict that the mana is fine.
    if draft_under_size(conn, deck_id, rules, s["size"]):
        waiting = list(dict.fromkeys(DRAFT_HELD[f["code"]] for f in F
                                     if f["code"] in DRAFT_HELD))
        F[:] = [f for f in F if f["code"] not in DRAFT_HELD]
        add("measurement", "BREW_DRAFT",
            f"Still a draft: {s['size']} of {rules.deck_size} cards, so its size "
            f"and mana are checked once it's full or marked finished",
            "info", have=s["size"], want=rules.deck_size, format=rules.name,
            waiting=waiting)
    return F


def persist(conn: sqlite3.Connection, deck_id: int, findings: list[Finding]) -> str:
    run = uuid.uuid4().hex[:12]
    now = datetime.now(timezone.utc).isoformat()
    # The run row goes in FIRST and unconditionally. A clean audit writes no
    # finding rows, and while runs were derived from those rows a clean deck
    # produced an invisible run -- the page kept the previous run's findings
    # and its "last checked" time, so a deck that had just been fixed still
    # read as broken. This is the row that says "checked, nothing to say".
    conn.execute("INSERT INTO deck_run (run_id, deck_id, created_at, engine, checked_at)"
                 " VALUES (?,?,?,?,?)", (run, deck_id, now, engine_version(), now))
    conn.executemany("""INSERT INTO finding (deck_id, layer, code, subject_oracle_id,
        claim, evidence, severity, confidence, run_id, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?)""",
        [(deck_id, f["layer"], f["code"], f.get("subject"), f["claim"],
          json.dumps(f["evidence"]), f["severity"], 1.0, run, now) for f in findings])
    # The audit works the bracket out every run and then threw it away, so
    # `deck.detected_bracket` stayed NULL and nothing downstream could read it.
    # Persisting it here keeps the derivation in one place.
    # Cleared, not just skipped, when the run emits no bracket: a deck that
    # was audited as Commander and is now Modern would otherwise keep wearing
    # its old bracket forever, and the page prints whatever is in the column.
    detected = next((f["evidence"].get("bracket") for f in findings
                     if f["code"] == "BRACKET_DETECTED"), None)
    conn.execute("UPDATE deck SET detected_bracket=? WHERE id=?",
                 (detected, deck_id))
    conn.commit()
    return run


# --- staleness (plans/stale-findings.md) ---------------------------------------------
#
# A deck's findings are rows, recomputed only when something WROTE to the deck,
# and nothing said what produced them. After the 2026-09-15 deploy every deck
# page showed the pre-sweep findings (193 read bracket 3; the engine said 4)
# until each deck was re-audited by hand, and both builds of 2026-10-13 needed
# the same hand pass over all 10 decks. A run now carries the engine that made
# it and when it was last confirmed, and `refresh_stale` brings stale ones up
# to date. It is never called from a GET: `api_audit` is "the one write a read
# never triggers", so the web warmer calls it at startup and cron hourly.

_ENGINE: str | None = None


def engine_version() -> str:
    """12 hex of a sha256 over every `decksmith/*.py`, once per process.

    Deliberately over-inclusive: which modules a finding depends on is most of
    the package (audit reads mana, manafix, combos, legality, mechanics, ...),
    and a list of them would rot the first time one grew an import. Any code
    change re-audits every deck, at 0.1-2.6s a deck cold (measured 2026-10-13
    on decks 196, 194 and 218) -- seconds, and the safe direction to be wrong."""
    global _ENGINE
    if _ENGINE is None:
        import hashlib
        from pathlib import Path
        h = hashlib.sha256()
        root = Path(__file__).resolve().parent
        for p in sorted(root.rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            h.update(str(p.relative_to(root)).encode())
            h.update(p.read_bytes())
        _ENGINE = h.hexdigest()[:12]
    return _ENGINE


def _when(at: str | None) -> datetime | None:
    if not at:
        return None
    d = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def last_ingest(conn: sqlite3.Connection) -> datetime | None:
    """When the corpus last changed on purpose: the newest `ok` row in the
    corpus's `ingest_log` (which a member connection attaches as `corpus`).
    The daily ingests run 04:15-05:45, so the data under a deck moves every
    day; a run checked before this time measured yesterday's corpus."""
    for src in ("corpus.", ""):
        try:
            row = conn.execute(f"SELECT MAX(finished_at) FROM {src}ingest_log"
                               " WHERE status = 'ok'").fetchone()
            return _when(row[0])
        except sqlite3.OperationalError:
            continue
    return None


# The findings whose claims and evidence carry money (`prices`).
PRICED = ("COMBO_ONE_AWAY", "MANA_PLAN")


def _priced_elsewhere(conn: sqlite3.Connection, deck_id: int, run_id: str,
                      mkt: prices.Market) -> bool:
    """Was this run's money counted in another market than the member reads
    now? A member who switches to euros would otherwise read "$59.58" in a
    stored land plan until the next ingest made it stale -- up to a day."""
    return any(prices.carried(json.loads(ev or "{}")) is not mkt
               for (ev,) in conn.execute(
                   f"SELECT evidence FROM finding WHERE deck_id=? AND run_id=?"
                   f" AND code IN ({','.join('?' * len(PRICED))})",
                   (deck_id, run_id, *PRICED)))


def stale(conn: sqlite3.Connection, deck_id: int,
          since: datetime | None = None, mkt: prices.Market | None = None) -> bool:
    """Is this deck's latest run from another engine, older than the last
    ingest, or priced in a market the member no longer reads? A deck that was
    never audited is not stale: it has no findings to be wrong, and its first
    audit is the import's job, not the refresher's."""
    run = conn.execute(
        "SELECT engine, COALESCE(checked_at, created_at) AS at, run_id FROM deck_run"
        " WHERE deck_id=? ORDER BY created_at DESC LIMIT 1", (deck_id,)).fetchone()
    if run is None:
        return False
    if run[0] != engine_version():
        return True
    since = since if since is not None else last_ingest(conn)
    at = _when(run[1])
    if since and at and at < since:
        return True
    return _priced_elsewhere(conn, deck_id, run[2], mkt or prices.market(conn))


def _same(conn: sqlite3.Connection, run_id: str, deck_id: int,
          findings: list[Finding]) -> bool:
    """Would a new run hold exactly the stored one's findings, evidence and
    all? A price that moved is a change -- MANA_PLAN's picks print it."""
    def key(rows):
        return sorted(rows)
    new = key((f["layer"], f["code"], f.get("subject") or "", f["claim"],
               json.dumps(f["evidence"]), f["severity"]) for f in findings)
    old = key((r[0], r[1], r[2] or "", r[3], r[4], r[5]) for r in conn.execute(
        "SELECT layer, code, subject_oracle_id, claim, evidence, severity FROM finding"
        " WHERE deck_id=? AND run_id=?", (deck_id, run_id)))
    return new == old


def refresh(conn: sqlite3.Connection, deck_id: int) -> str:
    """Re-audit one deck: a NEW run only when its findings changed ("new"),
    otherwise the latest run is stamped as checked by this engine now
    ("same"). The page's history ("older checks", "Since the check before this
    one") is then a record of changes, not of an hourly clock -- all 10 of
    Chris's decks audited identically to their stored runs on 2026-10-13."""
    findings = audit(conn, deck_id)
    run = conn.execute("SELECT run_id FROM deck_run WHERE deck_id=?"
                       " ORDER BY created_at DESC LIMIT 1", (deck_id,)).fetchone()
    if run and _same(conn, run[0], deck_id, findings):
        conn.execute("UPDATE deck_run SET engine=?, checked_at=? WHERE run_id=?",
                     (engine_version(), datetime.now(timezone.utc).isoformat(), run[0]))
        conn.commit()
        return "same"
    persist(conn, deck_id, findings)
    return "new"


def stale_decks(conn: sqlite3.Connection) -> list[int]:
    """Every deck in this member's file whose findings are stale."""
    since, mkt = last_ingest(conn), prices.market(conn)
    return [d for (d,) in conn.execute("SELECT id FROM deck ORDER BY id")
            if stale(conn, d, since, mkt)]


def refresh_stale(conn: sqlite3.Connection, between=None) -> dict[int, str]:
    """`refresh` every stale deck: {deck_id: "same" | "new" | "failed: why"}.
    `between()` runs before each deck and returns False to stop -- the web
    warmer passes one that waits out live requests and honours shutdown. One
    deck failing never stops the rest."""
    out: dict[int, str] = {}
    for d in stale_decks(conn):
        if between is not None and between() is False:
            break
        try:
            out[d] = refresh(conn, d)
        except Exception as e:                  # one bad deck is not every deck
            conn.rollback()
            out[d] = f"failed: {e}"
    return out
