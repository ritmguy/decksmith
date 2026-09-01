"""Deck audit -- emits typed findings, never prose.

Layers, in dependency order (see README): diagnosis -> measurement.
Prescription waits on the synergy graph.

Baselines are EMPIRICAL, derived from the 190 MTGJSON Commander precons,
which WotC's own definition makes a labelled bracket-2 corpus.
Bracket limits are read from `bracket_rule` -- rules are data, not code.
"""
from __future__ import annotations

import json
import sqlite3
import statistics as st

from . import budgets, coherence, combos, formats, mana, manafix
import uuid
from datetime import datetime, timezone

RAMP_SQL = """(c.oracle_text LIKE '%add {%' OR c.oracle_text LIKE '%Add {%'
    OR EXISTS(SELECT 1 FROM card_predicate p WHERE p.oracle_id=c.oracle_id
              AND p.predicate='tutor_land'))"""


def deck_stats(conn: sqlite3.Connection, deck_id: int, src: str = "") -> dict:
    """Stats for one deck. `src` names which database the deck lives in.

    Bare `deck_card` is the CALLER's deck_card, so a precon id passed without
    src="corpus." matches nothing and every stat comes back 0 -- with no error.
    That is not hypothetical: it is what `baselines()` did the moment the
    databases were split, and `n` stayed at 190 while every median went to zero.
    """
    one = lambda sql: conn.execute(sql, (deck_id,)).fetchone()[0] or 0
    base = f"""FROM {src}deck_card dc JOIN card c USING(oracle_id) WHERE dc.deck_id=?"""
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
                               (deck_id,)).fetchone()[0] or 0,
    }
    for pred in ("tutor_broad", "tutor_typed", "extra_turn", "mass_land_denial"):
        s[pred] = conn.execute(
            f"""SELECT COALESCE(SUM(dc.quantity),0) FROM {src}deck_card dc
                JOIN card_predicate p ON p.oracle_id=dc.oracle_id
                WHERE dc.deck_id=? AND p.predicate=?""", (deck_id, pred)).fetchone()[0]
    s["tutors"] = s["tutor_broad"] + s["tutor_typed"]
    s["sources"] = s["lands"] + s["ramp"]
    present = combos_present(conn, deck_id, src)
    s["combos"] = len(present)
    # bracket 1-2 forbid two-card infinites; bracket 3 forbids CHEAP ones.
    s["combo_2card_strong"] = sum(1 for k in present
                                  if k["n"] == 2 and k["tag"] in STRONG_TAGS)
    s["combo_cheap"] = sum(1 for k in present
                           if k["n"] == 2 and k["tag"] in STRONG_TAGS and (k["mv"] or 0) <= 5)
    return s


_BASELINE_CACHE: dict = {}


def baselines(conn: sqlite3.Connection) -> dict:
    """Medians across the 190 labelled bracket-2 precons.

    Cached: this walks `deck_stats` for all 190, each of which runs a handful of
    queries plus a combo scan, and it came to 2.2s -- the dominant cost of every
    page and every single-deck audit, spent re-deriving a corpus-wide constant.
    Keyed on the precon card count so a re-ingest invalidates it rather than
    leaving a long-running server serving bands from the previous corpus.
    """
    key = conn.execute("SELECT COUNT(*) FROM corpus.deck_card").fetchone()[0]
    if key in _BASELINE_CACHE:
        return _BASELINE_CACHE[key]
    # `corpus.deck`, not `deck`: the precons are the reference population and
    # live in the shared corpus, while bare `deck` resolves to the user's own
    # decks. Unqualified this returns 0 rows and every band silently vanishes.
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM corpus.deck WHERE source='mtgjson_precon'")]
    if not ids:
        return {k: 0 for k in
                ("lands", "ramp", "sources", "avg_mv", "tutors", "gc", "salt")} | {"n": 0}

    # Two grouped queries over the whole population rather than `deck_stats`
    # once per deck. `deck_stats` also runs a combo scan these medians never
    # use, and 190 x ~11 queries cost 2.2s on every cold process.
    marks = ",".join("?" * len(ids))
    agg = {r[0]: r for r in conn.execute(f"""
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
        FROM corpus.deck_card dc JOIN card c USING(oracle_id)
        WHERE dc.deck_id IN ({marks})
        GROUP BY dc.deck_id""", ids)}
    # tutor_broad and tutor_typed are summed INDEPENDENTLY, so a card carrying
    # both counts twice -- matching what the per-deck version did.
    tut = dict(conn.execute(f"""
        SELECT dc.deck_id, COALESCE(SUM(dc.quantity), 0)
        FROM corpus.deck_card dc
        JOIN card_predicate p ON p.oracle_id = dc.oracle_id
        WHERE dc.deck_id IN ({marks})
          AND p.predicate IN ('tutor_broad', 'tutor_typed')
        GROUP BY dc.deck_id""", ids))

    rows = []
    for i in ids:
        a = agg.get(i)
        lands, ramp, gc, salt, avg_mv = (a[1], a[2], a[3], a[4], a[5]) if a else (0, 0, 0, 0, 0)
        rows.append({"lands": lands, "ramp": ramp, "sources": lands + ramp,
                     "avg_mv": avg_mv, "tutors": tut.get(i, 0),
                     "gc": gc, "salt": salt})
    keys = ("lands", "ramp", "sources", "avg_mv", "tutors", "gc", "salt")
    out = {k: st.median(r[k] for r in rows) for k in keys} | {"n": len(rows)}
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


TAG = {"R": "Ruthless", "S": "Spicy", "P": "Powerful", "O": "Oddball",
       "C": "Core", "E": "Exhibition", "B": "Banned"}
# Spellbook tags that represent real competitive combo power.
STRONG_TAGS = ("R", "S", "P")


def deck_identity(conn: sqlite3.Connection, deck_id: int) -> set[str]:
    """Union of card colour identities -- a lower bound on the commander's."""
    out: set[str] = set()
    for (ci,) in conn.execute("""SELECT c.color_identity FROM deck_card dc
            JOIN card c USING(oracle_id) WHERE dc.deck_id=?""", (deck_id,)):
        out |= set(json.loads(ci))
    return out


def combos_present(conn: sqlite3.Connection, deck_id: int, src: str = "") -> list[dict]:
    rows = conn.execute(f"""
      SELECT k.id, k.bracket_tag, k.card_count, k.mana_value_needed,
             (SELECT group_concat(c2.name,' + ') FROM combo_card cc2
              JOIN card c2 ON c2.oracle_id=cc2.oracle_id WHERE cc2.combo_id=k.id),
             (SELECT group_concat(feature,'; ') FROM combo_produces WHERE combo_id=k.id)
      FROM combo k JOIN combo_card cc ON cc.combo_id=k.id
      JOIN {src}deck_card dc ON dc.oracle_id=cc.oracle_id AND dc.deck_id=?
      WHERE k.template_count=0
        AND EXISTS(SELECT 1 FROM combo_legality WHERE combo_id=k.id AND format='commander')
      GROUP BY k.id HAVING COUNT(DISTINCT cc.oracle_id)=k.card_count
      ORDER BY k.popularity DESC""", (deck_id,)).fetchall()
    return [dict(zip(("id", "tag", "n", "mv", "pieces", "produces"), r)) for r in rows]


def combos_one_away(conn: sqlite3.Connection, deck_id: int, limit: int = 10) -> list[dict]:
    """Combos missing exactly one card, filtered to the deck's colour identity."""
    ident = deck_identity(conn, deck_id)
    rows = conn.execute("""
      SELECT k.id, k.bracket_tag, k.identity, k.mana_value_needed, k.popularity,
             (SELECT group_concat(c2.name,' + ') FROM combo_card cc2
              JOIN card c2 ON c2.oracle_id=cc2.oracle_id WHERE cc2.combo_id=k.id),
             (SELECT c3.name FROM combo_card cc3 JOIN card c3 ON c3.oracle_id=cc3.oracle_id
              WHERE cc3.combo_id=k.id AND cc3.oracle_id NOT IN
                (SELECT oracle_id FROM deck_card WHERE deck_id=?) LIMIT 1),
             (SELECT group_concat(feature,'; ') FROM combo_produces WHERE combo_id=k.id)
      FROM combo k JOIN combo_card cc ON cc.combo_id=k.id
      JOIN deck_card dc ON dc.oracle_id=cc.oracle_id AND dc.deck_id=?
      WHERE k.template_count=0 AND k.card_count<=3
        AND EXISTS(SELECT 1 FROM combo_legality WHERE combo_id=k.id AND format='commander')
      GROUP BY k.id HAVING COUNT(DISTINCT cc.oracle_id)=k.card_count-1
      ORDER BY k.popularity DESC LIMIT 200""", (deck_id, deck_id)).fetchall()
    out = []
    for r in rows:
        if set(r[2] or "") <= ident:      # colour-identity legal for this deck
            out.append(dict(zip(("id","tag","identity","mv","pop","pieces","missing","produces"), r)))
        if len(out) >= limit:
            break
    return out


class Finding(dict):
    pass


def audit(conn: sqlite3.Connection, deck_id: int, base: dict | None = None) -> list[Finding]:
    s = deck_stats(conn, deck_id)
    b = base or baselines(conn)
    fmt = conn.execute("SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()[0]
    F: list[Finding] = []

    def add(layer, code, claim, severity="warn", subject=None, **ev):
        F.append(Finding(layer=layer, code=code, claim=claim, severity=severity,
                         subject=subject, evidence=ev))

    # ---- diagnosis -----------------------------------------------------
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
            add("diagnosis", "COMMANDER_AMBIGUOUS",
                f"{len(cands)} cards could legally be the commander; none assigned",
                "warn", candidates=[r[0] for r in cands][:15])

    # ---- measurement ---------------------------------------------------
    rules = formats.get(fmt)
    problem = formats.size_error(rules, s["size"])
    if problem:
        add("measurement", "DECK_SIZE", problem, "error",
            have=s["size"], want=rules.deck_size, format=rules.name)

    deficit = b["sources"] - s["sources"]
    if deficit >= 4:
        add("measurement", "MANA_SOURCES_LOW",
            f"{s['sources']} effective mana sources ({s['lands']} lands + {s['ramp']} ramp)"
            f" vs baseline {b['sources']:.0f} — {deficit:.0f} short",
            "error" if deficit >= 8 else "warn",
            have=s["sources"], baseline=b["sources"], lands=s["lands"], ramp=s["ramp"])

    if s["avg_mv"] > b["avg_mv"] + 0.25 and deficit > 0:
        add("measurement", "CURVE_VS_MANA",
            f"Average mana value {s['avg_mv']:.2f} is above baseline {b['avg_mv']:.2f}"
            f" while mana sources are below it — the worst pairing for consistency",
            "error", avg_mv=s["avg_mv"], baseline=b["avg_mv"])

    if s["salt"] > b["salt"] * 1.25:
        add("measurement", "SALT_HIGH",
            f"Total salt {s['salt']:.1f} vs casual baseline {b['salt']:.1f}"
            f" — reads as more oppressive than its bracket suggests",
            "warn", salt=s["salt"], baseline=b["salt"])

    present = combos_present(conn, deck_id)
    if present:
        add("diagnosis", "COMBO_PRESENT",
            f"{len(present)} assembled combo(s) in the list; "
            f"{s['combo_2card_strong']} are strong two-card lines",
            "warn" if s["combo_2card_strong"] else "info",
            combos=[{"pieces": k["pieces"], "tag": TAG.get(k["tag"], k["tag"]),
                     "produces": k["produces"]} for k in present[:8]])

    cp = combos.plan(conn, deck_id, limit=6)
    if cp["picks"]:
        ceil = (f" within bracket {cp['bracket_ceiling']}"
                if cp["bracket_ceiling"] else "")
        add("prescription", "COMBO_ONE_AWAY",
            f"{len(cp['picks'])} combo(s) one card away{ceil}, ${cp['spend']:.2f}"
            + (" — deck is full, each needs a cut" if cp["needs_cut"] else ""),
            "info", spend=cp["spend"], needs_cut=cp["needs_cut"],
            ceiling=cp["bracket_ceiling"],
            options=[{"add": k["add"], "with": k["pieces"], "tag": k["tag"],
                      "price": k["price"], "owned": k["owned"],
                      "anchor": k["anchor"], "bracket": k["bracket_floor"],
                      "produces": (k["produces"] or "")[:70]} for k in cp["picks"]])
    if cp["over_bracket"]:
        add("prescription", "COMBO_OVER_BRACKET",
            f"{len(cp['over_bracket'])} further combo(s) excluded as too powerful "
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
    bud = budgets.evaluate(conn, deck_id)
    if bud["usable"]:
        off = [r for r in bud["rows"] if r["status"] != "ok"]
        if off:
            # Worded as a COMPARISON, not a prescription. The band is where 190
            # WotC precons sit, and precons are bracket 2 by definition -- so
            # "outside it" means unusual for a precon, not wrong. `tutor` reads
            # 0-1 because precons avoid tutors; running three is a choice, and
            # "want 0-1" told you it was a fault.
            src = off[0]["source"]
            add("measurement", "ROLE_BUDGET",
                f"vs {src}: " + "; ".join(
                    f"{r['role']} {r['count']} "
                    f"({'below' if r['status'] == 'low' else 'above'} "
                    f"{r['low']}-{r['high']})" for r in off),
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
            f"{len(dead)} spell(s) castable on curve less than half the time; "
            f"worst is {dead[0]['name']} at {dead[0]['p']:.0%}",
            "error", subject=None,
            spells=[{"name": r["name"], "cost": r["cost"], "p": round(r["p"], 3),
                     "color": r["color"], "pips": r["pips"], "have": r["have"],
                     "want": r["want"]} for r in dead[:10]],
            sources={c: n for c, n in src.items() if c in ident})
    if weak:
        add("measurement", "MANA_STRAINED",
            f"{len(weak)} further spell(s) between 50% and 75% castable on curve",
            "warn",
            spells=[{"name": r["name"], "cost": r["cost"], "p": round(r["p"], 3)}
                    for r in weak[:10]])

    # ---- prescription: a concrete land plan ----
    lp = manafix.plan(conn, deck_id)
    if lp["picks"]:
        verb = "fill the empty slots" if lp["mode"] == "fill" else "swap in"
        add(("prescription"), "MANA_PLAN",
            f"{verb} with {len(lp['picks'])} land(s) for ${lp['spend']:.2f}"
            + (f", cutting the least castable spells" if lp["mode"] == "swap" else ""),
            "info", mode=lp["mode"], spend=lp["spend"],
            deficits=lp["deficits"],
            picks=[{"name": p["name"], "produces": p["produces"],
                    "price": p["price"], "owned": p["owned"]} for p in lp["picks"]],
            cuts=[{"name": c["name"], "p": c["p"]} for c in lp["cuts"]])

    # color identity: does any single legal commander cover every card?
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
    conn.executemany("""INSERT INTO finding (deck_id, layer, code, subject_oracle_id,
        claim, evidence, severity, confidence, run_id, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?)""",
        [(deck_id, f["layer"], f["code"], f.get("subject"), f["claim"],
          json.dumps(f["evidence"]), f["severity"], 1.0, run, now) for f in findings])
    # The audit works the bracket out every run and then threw it away, so
    # `deck.detected_bracket` stayed NULL and nothing downstream could read it.
    # Persisting it here keeps the derivation in one place.
    detected = next((f["evidence"].get("bracket") for f in findings
                     if f["code"] == "BRACKET_DETECTED"), None)
    if detected is not None:
        conn.execute("UPDATE deck SET detected_bracket=? WHERE id=?",
                     (detected, deck_id))
    conn.commit()
    return run
