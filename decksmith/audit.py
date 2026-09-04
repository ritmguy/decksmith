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

from . import archetypes, coherence, combos, formats, mana, manafix, role_budget
# Combo vocabulary has ONE owner. `audit` carried its own copies of all four of
# these -- the tag table, the strong-tag tuple, the cheap-combo mana value as a
# bare `5`, and a byte-for-byte `deck_identity`. `deck_identity` is re-exported
# under its own name on purpose: `web/app.py` and `advisor` both call it as
# `A.deck_identity`, so importing it here keeps those untouched.
from .combos import CHEAP_MV, STRONG, TAG_NAME, deck_identity
import uuid
from datetime import datetime, timezone

RAMP_SQL = """(c.oracle_text LIKE '%add {%' OR c.oracle_text LIKE '%Add {%'
    OR EXISTS(SELECT 1 FROM card_predicate p WHERE p.oracle_id=c.oracle_id
              AND p.predicate='tutor_land'))"""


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
    one = lambda sql: conn.execute(sql, args).fetchone()[0] or 0
    base = (f"FROM {src}deck_card dc JOIN card c USING(oracle_id) "
            f"WHERE dc.deck_id=? AND dc.zone IN ({marks})")
    s = {
        "size":   one(f"SELECT SUM(dc.quantity) {base}"),
        "lands":  one(f"SELECT SUM(dc.quantity) {base} AND c.type_line LIKE '%Land%'"),
        "ramp":   one(f"SELECT SUM(dc.quantity) {base} AND c.type_line NOT LIKE '%Land%' AND {RAMP_SQL}"),
        "gc":     one(f"SELECT SUM(dc.quantity) {base} AND c.is_game_changer=1"),
        # Lands excluded: basics carry nonzero edhrecSaltiness (Island 0.92),
        # so total-salt-with-lands mostly measures land count, not oppression.
        "salt":   one(f"SELECT SUM(c.salt*dc.quantity) {base} AND c.salt IS NOT NULL"
                      f" AND c.type_line NOT LIKE '%Land%'"),
        "avg_mv": conn.execute(f"SELECT AVG(c.mana_value) {base} AND c.type_line NOT LIKE '%Land%'",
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
    out = dict(pre)
    for k in PLAYER_STATS:
        out[k] = ply[k]
    out["labels"] = {k: pre["label"] for k in PRECON_STATS} | {
        k: ply["label"] for k in PLAYER_STATS}
    # The band follows its statistic to the same population as the median,
    # or the strip would print a precon median beside a player band.
    out["bands"] = {k: pre["bands"][k] for k in PRECON_STATS} | {
        k: ply["bands"][k] for k in PLAYER_STATS}
    out["label"] = f"{pre['label']} (mana) + {ply['label']} (curve, salt, tutors)"
    out["n"] = pre["n"]
    out["player_n"] = ply["n"]
    return out


def _deck_source_baselines(conn: sqlite3.Connection, source: str,
                           label) -> dict:
    """Medians over every `corpus.deck` of one source. Joins on source rather
    than binding every deck id, for the reason `_field_baselines` learned."""
    key = ("deck_source", source,
           conn.execute("SELECT COUNT(*) FROM corpus.deck_card").fetchone()[0])
    if key in _BASELINE_CACHE:
        return _BASELINE_CACHE[key]
    # `corpus.deck`, not `deck`: these are reference populations living in the
    # shared corpus, while bare `deck` resolves to the USER's decks. Unqualified
    # this returns 0 rows and every band silently vanishes.
    scope = """FROM corpus.deck_card dc
               JOIN corpus.deck d ON d.id = dc.deck_id"""
    agg = conn.execute(f"""
        SELECT dc.deck_id,
               COALESCE(SUM(CASE WHEN c.type_line LIKE '%Land%'
                                 THEN dc.quantity END), 0),
               COALESCE(SUM(CASE WHEN c.type_line NOT LIKE '%Land%' AND {RAMP_SQL}
                                 THEN dc.quantity END), 0),
               COALESCE(SUM(CASE WHEN c.is_game_changer=1
                                 THEN dc.quantity END), 0),
               COALESCE(SUM(CASE WHEN c.salt IS NOT NULL
                                  AND c.type_line NOT LIKE '%Land%'
                                 THEN c.salt * dc.quantity END), 0),
               COALESCE(AVG(CASE WHEN c.type_line NOT LIKE '%Land%'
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


def _field_baselines(conn: sqlite3.Connection, fmt: str) -> dict:
    """Medians across the ingested tournament field for a constructed format.

    The maindeck only, and only lists that look complete: a truncated import
    would drag every median down, and `size >= 55` costs two decks out of
    13,277 while removing that whole class of error. Sideboards are excluded
    because the deck being audited is compared on its maindeck.

    A format with no ingested events returns n=0, which audit() reads as "do
    not compare" -- far better than comparing against zero and reporting every
    deck as infinitely over baseline.
    """
    key = (fmt, conn.execute(
        "SELECT COUNT(*) FROM meta_deck_card").fetchone()[0])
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
        return _empty_baseline()

    scope = """FROM meta_deck_card m
               JOIN meta_deck d ON d.id = m.deck_id
               JOIN meta_event e ON e.id = d.event_id"""
    agg = conn.execute(f"""
        SELECT m.deck_id,
          COALESCE(SUM(CASE WHEN c.type_line LIKE '%Land%' THEN m.count END), 0),
          COALESCE(SUM(CASE WHEN c.type_line NOT LIKE '%Land%' AND {RAMP_SQL}
                            THEN m.count END), 0),
          COALESCE(SUM(CASE WHEN c.is_game_changer = 1 THEN m.count END), 0),
          COALESCE(SUM(CASE WHEN c.salt IS NOT NULL
                             AND c.type_line NOT LIKE '%Land%'
                            THEN c.salt * m.count END), 0),
          COALESCE(AVG(CASE WHEN c.type_line NOT LIKE '%Land%'
                            THEN c.mana_value END), 0),
          COALESCE(SUM(m.count), 0)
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
             "avg_mv": a[5], "tutors": tut.get(a[0], 0), "gc": a[3], "salt": a[4]}
            for a in agg if a[6] >= 55]
    if len(rows) < MIN_POPULATION:
        return _empty_baseline()

    who = f"{len(rows):,} {formats.get(fmt).name} tournament decks"
    out = {k: st.median(r[k] for r in rows) for k in STAT_KEYS} | {
        "n": len(rows), "format": fmt, "label": who,
        # Every statistic comes from the one field, and saying so per stat is
        # what lets `_population()` and the deck page stop falling back to the
        # mixed-label path: `/api/deck/194` shipped `labels: {}` for months.
        "labels": {k: who for k in STAT_KEYS},
        # The field's rule: p10-p90 padded by a card, the same as its role
        # bands (D14). FORMAT-wide, matching the median it sits beside; a
        # per-archetype stat band is a later refinement.
        "bands": _stat_bands(rows, role_budget.FIELD_BAND_LO,
                             role_budget.FIELD_BAND_HI, role_budget.FIELD_BAND_PAD)}
    _BASELINE_CACHE[key] = out
    return out


def bracket_limits(conn: sqlite3.Connection) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for b, rule, kind, val in conn.execute(
            "SELECT bracket_id, rule, limit_kind, limit_value FROM bracket_rule"):
        out.setdefault(b, {})[rule] = (kind, val)
    return out


def detect_bracket(conn: sqlite3.Connection, s: dict) -> tuple[int, list[str]]:
    """Lowest bracket whose rules the list does not violate."""
    limits = bracket_limits(conn)
    observed = {"game_changers": s["gc"], "mass_land_denial": s["mass_land_denial"],
                "extra_turns": s["extra_turn"],
                "two_card_combo": s.get("combo_2card_strong", 0)}
    for b in sorted(limits):
        broke = []
        for rule, (kind, val) in limits[b].items():
            got = observed.get(rule)
            if got is None:
                continue
            if kind == "max_count" and got > val:
                broke.append(f"{rule}={got} exceeds max {val}")
            elif kind == "forbidden" and got > 0:
                broke.append(f"{rule}={got} not allowed")
        if not broke:
            # Brackets 1 and 2 impose the SAME hard constraints; WotC separates
            # them by stated intent, not by anything measurable in a list.
            # Reporting 1 would overclaim, so a clean list floors at "1-2".
            return b, ["brackets 1 and 2 are mechanically identical; "
                       "the difference is declared intent"] if b == 1 else []
        last = broke
    return 4, last


def combos_present(conn: sqlite3.Connection, deck_id: int, src: str = "",
                   *, fmt: str) -> list[dict]:
    """Combos fully assembled in the deck, legal IN THIS FORMAT.

    The format was hardcoded to commander, so a Modern deck was scored on
    combos that are only legal in Commander. `combo_legality` carries every
    format, so the fix is to ask it the right question."""
    rows = conn.execute(f"""
      SELECT k.id, k.bracket_tag, k.card_count, k.mana_value_needed,
             (SELECT group_concat(c2.name,' + ') FROM combo_card cc2
              JOIN card c2 ON c2.oracle_id=cc2.oracle_id WHERE cc2.combo_id=k.id),
             (SELECT group_concat(feature,'; ') FROM combo_produces WHERE combo_id=k.id)
      FROM combo k JOIN combo_card cc ON cc.combo_id=k.id
      JOIN {src}deck_card dc ON dc.oracle_id=cc.oracle_id AND dc.deck_id=?
      WHERE k.template_count=0
        AND EXISTS(SELECT 1 FROM combo_legality WHERE combo_id=k.id AND format=?)
      GROUP BY k.id HAVING COUNT(DISTINCT cc.oracle_id)=k.card_count
      ORDER BY k.popularity DESC""", (deck_id, fmt)).fetchall()
    return [dict(zip(("id", "tag", "n", "mv", "pieces", "produces"), r)) for r in rows]


class Finding(dict):
    pass


def _population(b: dict, stat: str) -> str:
    """Which population a given statistic's baseline came from.

    Commander now draws mana from the precons and curve/salt/tutors from the
    player sample, so `b["label"]` describes the MIX and is wrong for any one
    number. Two findings print this, and printing the wrong population is
    exactly the failure this codebase keeps rediscovering.
    """
    return (b.get("labels") or {}).get(stat) or b.get("label") or ""


def _role_claim(off: list[dict]) -> str:
    """The off-band roles as a sentence, for either population's band.

    `removal_spot` is an ontology key, not a phrase. The band meter beneath
    this claim already renders it as "removal spot"; the claim printing the
    raw key put two spellings of the same role two lines apart, and the
    readers are Magic players, not people who write predicates.
    """
    # "(above 5-10)" read to several players as a target they had beaten; the
    # word "band" makes it a range the deck sits outside of.
    return "; ".join(
        f"{r['role'].replace('_', ' ')} {r['count']} "
        f"({'below' if r['status'] == 'low' else 'above'} the "
        f"{r['low']}-{r['high']} band)" for r in off)


def _plural(n: int, word: str) -> str:
    """"1 spell" / "3 spells". `spell(s)` read as an unfinished sentence."""
    return f"{n} {word}" + ("" if n == 1 else "s")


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
    F: list[Finding] = []

    def add(layer, code, claim, severity="warn", subject=None, **ev):
        F.append(Finding(layer=layer, code=code, claim=claim, severity=severity,
                         subject=subject, evidence=ev))

    # ---- diagnosis -----------------------------------------------------
    # Brackets are a Commander construct end to end: the rules table, the
    # ceilings, the whole 1-5 scale. A Modern deck has no bracket.
    if cmdr_format:
        bracket, why = detect_bracket(conn, s)
        label = "1-2" if bracket == 1 else str(bracket)
        add("diagnosis", "BRACKET_DETECTED",
            f"Plays as bracket {label} by hard rules"
            + (f" — {'; '.join(why)}" if why else ""),
            "info", bracket=bracket, label=label, reasons=why)

        cmd = conn.execute("""SELECT c.name FROM deck_card dc JOIN card c USING(oracle_id)
            WHERE dc.deck_id=? AND dc.zone='commander'""", (deck_id,)).fetchone()
        if cmd:
            add("diagnosis", "COMMANDER", f"Commander: {cmd[0]}", "info", name=cmd[0])
        else:
            cands = conn.execute("""SELECT c.name FROM deck_card dc JOIN card c USING(oracle_id)
                WHERE dc.deck_id=? AND c.can_command=1""", (deck_id,)).fetchall()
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

    # Every comparison below needs a population. Without one, say so once
    # rather than measuring against zero.
    if not measured:
        add("measurement", "NO_BASELINE",
            f"No reference population for {rules.name} yet, so this deck is not "
            f"compared on mana, curve or salt — ingest a metagame for it "
            f"(`decksmith meta ingest YYYY MM {fmt}`)", "info", format=rules.name)

    deficit = b["sources"] - s["sources"]
    if measured and deficit >= 4:
        add("measurement", "MANA_SOURCES_LOW",
            f"{s['sources']} effective mana sources ({s['lands']} lands + {s['ramp']} ramp)"
            f" vs {_population(b, 'sources')} median {b['sources']:.0f}"
            f" — {deficit:.0f} short",
            "error" if deficit >= 8 else "warn",
            have=s["sources"], baseline=b["sources"], lands=s["lands"],
            ramp=s["ramp"], population=b["label"])

    if measured and s["avg_mv"] > b["avg_mv"] + 0.25 and deficit > 0:
        add("measurement", "CURVE_VS_MANA",
            f"Average mana value {s['avg_mv']:.2f} is above the "
            f"{_population(b, 'avg_mv')} median {b['avg_mv']:.2f} while mana "
            f"sources are below it — the worst pairing for consistency",
            "error", avg_mv=s["avg_mv"], baseline=b["avg_mv"],
            population=_population(b, "avg_mv"))

    # Salt is an EDHREC measure of how a card reads at a CASUAL COMMANDER
    # table. Scoring a tournament Modern deck on it says only that tournament
    # Modern is unfriendly, which is not news and not a defect.
    if cmdr_format and measured and s["salt"] > b["salt"] * 1.25:
        add("measurement", "SALT_HIGH",
            f"Total salt {s['salt']:.1f} vs {_population(b, 'salt')} median "
            f"{b['salt']:.1f} — reads as more oppressive than its bracket suggests",
            "warn", salt=s["salt"], baseline=b["salt"],
            population=_population(b, "salt"))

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
            f"{_plural(len(cp['picks']), 'combo')} one card away{ceil}, ${cp['spend']:.2f}"
            + (" — deck is full, each needs a cut" if cp["needs_cut"] else ""),
            "info", spend=cp["spend"], needs_cut=cp["needs_cut"],
            ceiling=cp["bracket_ceiling"],
            options=[{"add": k["add"], "with": k["pieces"], "tag": k["tag"],
                      "price": k["price"], "owned": k["owned"],
                      "anchor": k["anchor"], "bracket": k["bracket_floor"],
                      "produces": (k["produces"] or "")[:70]} for k in cp["picks"]])
    if cp["over_bracket"]:
        add("prescription", "COMBO_OVER_BRACKET",
            f"{_plural(len(cp['over_bracket']), 'further combo')} excluded as too powerful "
            f"for bracket {cp['bracket_ceiling']}",
            "info", options=[{"add": k["add"], "bracket": k["bracket_floor"],
                              "tag": k["tag"]} for k in cp["over_bracket"]])

    # ---- does the deck do what its commander asks? ----
    for pl in coherence.plan_alignment(conn, deck_id):
        if pl["density"] < pl["floor"]:
            add("diagnosis", "PLAN_UNSUPPORTED",
                f"Commander cares about {pl['cares_about']}s but only "
                f"{pl['count']}/{pl['of']} nonland cards ({pl['density']:.0%}) are one",
                "warn", **pl)
        else:
            add("diagnosis", "PLAN_SUPPORTED",
                f"Commander cares about {pl['cares_about']}s; deck runs "
                f"{pl['count']}/{pl['of']} ({pl['density']:.0%})", "info", **pl)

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
        elif cls["kind"] == "unavailable":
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
            add("measurement", "ROLE_BUDGET_UNAVAILABLE",
                "No LLM role annotations for this deck; run `decksmith annotate decks`",
                "info")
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
        add("measurement", "ROLE_BUDGET_UNAVAILABLE",
            "No LLM role annotations for this deck; run `decksmith annotate decks`",
            "info")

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
        add("measurement", "MANA_STRAINED",
            f"{_plural(len(weak), 'further spell')} between 50% and 75% castable on curve",
            "warn",
            spells=[{"name": r["name"], "cost": r["cost"], "p": round(r["p"], 3)}
                    for r in weak[:10]])

    # ---- prescription: a concrete land plan ----
    lp = manafix.plan(conn, deck_id)
    if lp["picks"]:
        verb = "fill the empty slots" if lp["mode"] == "fill" else "swap in"
        # Only promise cuts when there ARE cuts. A full deck whose spells are
        # all comfortably castable yields no cut candidates, and the sentence
        # went on saying "cutting the least castable spells" over an empty
        # list -- which only became reachable once source counting was fixed.
        add(("prescription"), "MANA_PLAN",
            f"{verb} with {_plural(len(lp['picks']), 'land')} for ${lp['spend']:.2f}"
            + (", cutting the least castable spells" if lp["cuts"] else
               ", but nothing here is a clear cut — the spells all cast"
               if lp["mode"] == "swap" else ""),
            "info", mode=lp["mode"], spend=lp["spend"],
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
        ids = conn.execute("""SELECT c.color_identity, c.can_command, c.name
            FROM deck_card dc JOIN card c USING(oracle_id) WHERE dc.deck_id=?""",
            (deck_id,)).fetchall()
        need = set()
        for ci, _, _ in ids:
            need |= set(json.loads(ci))
        covers = [n for ci, cmd, n in ids if cmd and set(json.loads(ci)) >= need]
        if need and not covers:
            add("measurement", "COLOR_IDENTITY",
                f"No legal commander in the list covers the deck's full color identity "
                f"{''.join(sorted(need))}", "error", identity=sorted(need))
    return F


def persist(conn: sqlite3.Connection, deck_id: int, findings: list[Finding]) -> str:
    run = uuid.uuid4().hex[:12]
    now = datetime.now(timezone.utc).isoformat()
    # The run row goes in FIRST and unconditionally. A clean audit writes no
    # finding rows, and while runs were derived from those rows a clean deck
    # produced an invisible run -- the page kept the previous run's findings
    # and its "last checked" time, so a deck that had just been fixed still
    # read as broken. This is the row that says "checked, nothing to say".
    conn.execute("INSERT INTO deck_run (run_id, deck_id, created_at) VALUES (?,?,?)",
                 (run, deck_id, now))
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
