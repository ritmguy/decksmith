"""Engine guards for the 2026-09-15 sweep fixes (`plans/sweep-fixes.md`).

Each test names the item it pins. Scratch decks are written into conftest's
COPY of the user file and deleted again; nothing here touches `data/db`.
"""
import pytest

from decksmith import (audit as A, combos, db, findings as F, formats,
                       legality as L, role_budget, upgrade as U)
from decksmith.annotate import active_version
from decksmith.cards import nonland_sql

from fastapi.testclient import TestClient  # noqa: E402

_NP = "('token','double_faced_token','emblem','front_card')"


def _oid(conn, name):
    return conn.execute(
        f"""SELECT oracle_id FROM card WHERE name = ? AND layout NOT IN {_NP}
            ORDER BY (SELECT COUNT(*) FROM legality l WHERE l.oracle_id = card.oracle_id
                      AND l.status = 'legal') DESC LIMIT 1""", (name,)).fetchone()[0]


@pytest.fixture
def scratch(request):
    """Yield a function that makes a scratch deck from (qty, name, zone) rows,
    or from a live deck's cards plus extras; every deck is deleted after."""
    conn = db.connect()
    made = []

    def make(fmt, rows=(), copy_from=None, name="sweep probe"):
        conn.execute("INSERT INTO deck (name, format) VALUES (?, ?)", (name, fmt))
        did = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        made.append(did)
        if copy_from:
            conn.execute("""INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)
                SELECT ?, oracle_id, zone, quantity FROM deck_card WHERE deck_id=?""",
                         (did, copy_from))
        for qty, card, zone in rows:
            conn.execute("""INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)
                VALUES (?, ?, ?, ?)""", (did, _oid(conn, card), zone, qty))
        conn.commit()
        return did

    yield conn, make
    for did in made:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
    conn.commit()


def _live(conn, fmt):
    row = conn.execute("SELECT id FROM deck WHERE format=? ORDER BY id LIMIT 1",
                       (fmt,)).fetchone()
    if not row:
        pytest.skip(f"no {fmt} deck in the user file")
    return row[0]


# ------------------------------------------------------------------ C1 / S2

def test_banned_cards_and_copy_limits_are_error_findings(scratch):
    """C1. Checked nowhere a player could see until 2026-09-15."""
    conn, make = scratch
    did = make("modern", [(4, "Lightning Bolt", "main"), (1, "Lightning Bolt", "side"),
                          (1, "Phlage, Titan of Fire's Fury", "main"),
                          (20, "Mountain", "main")])
    found = {f["code"]: f for f in A.audit(conn, did)}
    assert found["ILLEGAL_CARD"]["severity"] == "error"
    assert found["ILLEGAL_CARD"]["claim"] == (
        "Phlage, Titan of Fire's Fury is banned in Modern")
    assert found["COPY_LIMIT"]["claim"] == "Lightning Bolt: 5 copies — Modern allows 4"
    card = F.normalise(found["COPY_LIMIT"] | {"id": None})
    assert card["kind"] == F.CARD_LIST
    assert card["payload"]["cards"][0]["name"] == "Lightning Bolt"
    assert card["payload"]["cards"][0]["detail"] == "5 copies — Modern allows 4"


def test_a_legal_live_deck_gets_no_legality_finding():
    conn = db.connect()
    for did, fmt in conn.execute("SELECT id, format FROM deck").fetchall():
        if L.problems(conn, fmt, L.deck_entries(conn, did)):
            continue
        codes = {f["code"] for f in A.audit(conn, did)}
        assert not codes & {"ILLEGAL_CARD", "COPY_LIMIT"}, did


# ---------------------------------------------------------------------- S13

def test_maybe_is_never_part_of_the_deck(scratch):
    """S13, the reproduction: three off-colour cards in `maybe` produced a
    false COLOR_IDENTITY error, identity pips BG -> BGUW, off-identity combo
    picks and a bracket jump. Thassa's Oracle + Demonic Consultation in `maybe`
    is a strong two-card combo that is not in the deck."""
    conn, make = scratch
    src = _live(conn, "commander")
    base = make("commander", copy_from=src)
    probe = make("commander", copy_from=src, rows=[
        (1, "Thassa's Oracle", "maybe"), (1, "Demonic Consultation", "maybe"),
        (1, "Swords to Plowshares", "maybe"), (1, "Counterspell", "maybe")])

    assert combos.deck_identity(conn, probe) == combos.deck_identity(conn, base)
    fa, fb = A.audit(conn, base), A.audit(conn, probe)
    codes_b = {f["code"] for f in fb}
    assert ("COLOR_IDENTITY" in codes_b) == ("COLOR_IDENTITY" in {f["code"] for f in fa})
    brk = lambda fs: next(f["evidence"]["bracket"] for f in fs
                          if f["code"] == "BRACKET_DETECTED")
    assert brk(fb) == brk(fa)
    assert A.combos_present(conn, probe, fmt="commander") == \
        A.combos_present(conn, base, fmt="commander")
    assert role_budget.role_counts(conn, probe) == role_budget.role_counts(conn, base)
    assert role_budget.coverage(conn, probe) == role_budget.coverage(conn, base)
    ident = combos.deck_identity(conn, probe)
    for r in combos.one_away(conn, probe, limit=40):
        assert set(r["pieces"]) and r["add"]
        ci = conn.execute("SELECT color_identity FROM card WHERE oracle_id=?",
                          (r["add_oracle_id"],)).fetchone()[0]
        import json
        assert set(json.loads(ci)) <= ident


# ----------------------------------------------------------------- E3 / S10

def test_a_full_deck_keeps_every_pick_in_one_block(monkeypatch):
    """E3. `cut_candidates` names only hard-to-cast spells, so a full deck can
    get fewer cuts than picks -- and the picks with no cut vanished."""
    conn = db.connect()
    did = next((d for (d,) in conn.execute("SELECT id FROM deck")
                if formats.slots(conn, d)[1] and U.plan(conn, d)["picks"]), None)
    if did is None:
        pytest.skip("no full deck with picks")
    real = U.manafix.cut_candidates
    monkeypatch.setattr(U.manafix, "cut_candidates",
                        lambda c, d, n: real(c, d, n)[:1] or
                        [{"name": "Some Spell", "p": 0.4}])
    plan = U.plan(conn, did)
    if len(plan["picks"]) < 2:
        pytest.skip("need two picks to leave one unpaired")
    assert len(plan["swaps"]) == 1
    assert plan["unpaired_picks"] == plan["picks"][1:]
    assert plan["unpaired"] == len(plan["picks"]) - 1
    sw = plan["swaps"][0]
    assert {"owned", "price"} <= set(sw)
    blocks = F.upgrade_lists(plan)
    assert blocks[0]["title"] == "swaps"
    # The panel's summary says "your deck is full"; the note used to repeat it.
    assert blocks[0]["note"] is None
    cards = blocks[0]["cards"]
    assert len(cards) == len(plan["picks"])
    assert cards[0]["detail"].startswith(f"cut {sw['cut']} — castable on curve only")
    assert all(c["detail"].startswith(
        "cut: your call — none of your spells is hard to cast") for c in cards[1:])


# ------------------------------------------------------------- S11 / E1 / E5

def test_constructed_upgrades_carry_no_bracket():
    from web.app import app
    from decksmith import auth
    conn = db.connect()
    did = _live(conn, "modern")
    plan = U.plan(conn, did, max_bracket=2)
    for p in plan["picks"] + plan["over_budget"]:
        assert p.get("bracket") is None, p
    user = db.resolve_user()
    client = TestClient(app)
    client.cookies.set("ws_session", auth.issue(user, auth.epoch(db.connect(user))))
    body = client.get(f"/api/deck/{did}/upgrade?bracket=2").json()
    assert body["bracket"] is None
    bundle = client.get(f"/api/deck/{did}").json()
    assert bundle["bracket"] == {"detected": None, "label": None, "effective": None}
    assert "salt" not in {c["key"] for c in bundle["strip"]}
    # Commander: the label is the one spelling, and ceiling 1 means "1-2".
    cid = _live(conn, "commander")
    b = client.get(f"/api/deck/{cid}").json()["bracket"]
    det = conn.execute("SELECT detected_bracket FROM deck WHERE id=?", (cid,)).fetchone()[0]
    assert b == {"detected": det, "label": A.bracket_label(det),
                 "effective": A.effective_bracket(det)}
    assert client.get(f"/api/deck/{cid}/upgrade?bracket=1").json()["bracket"] == 2


def test_bracket_label_and_effective():
    assert A.bracket_label(1) == "1-2" and A.effective_bracket(1) == 2
    assert A.bracket_label(3) == "3" and A.effective_bracket(3) == 3
    assert A.bracket_label(None) is None and A.effective_bracket(None) is None


# ------------------------------------------------------------------------ S5

def test_stat_findings_fire_exactly_when_the_strip_says_so():
    """S5. On 2,991 of 3,020 Modern field decks MANA_SOURCES_LOW fired beside
    a strip cell reading "typical". The strip and the finding now read one
    baseline and one band."""
    conn = db.connect()
    for did, fmt in conn.execute("SELECT id, format FROM deck").fetchall():
        base = A.baselines(conn, fmt)
        if base["n"] < A.MIN_POPULATION:
            continue
        s = A.deck_stats(conn, did, fmt=fmt)
        sb = A.stat_baselines(conn, did, fmt)
        v = {k: A.stat_verdict(s[k], *sb["bands"][k]) for k in ("sources", "salt", "avg_mv")}
        codes = {f["code"]: f for f in A.audit(conn, did)}
        assert ("MANA_SOURCES_LOW" in codes) == (v["sources"] == "below"), did
        if formats.get(fmt).has_commander:
            assert ("SALT_HIGH" in codes) == (v["salt"] == "above"), did
        else:
            assert "SALT_HIGH" not in codes
        if "CURVE_VS_MANA" in codes:
            assert v["avg_mv"] == "above" or v["sources"] == "below"


def test_a_constructed_deck_is_banded_against_its_own_archetype():
    """S5: format-wide Modern `sources` read 17-42 on deck 194's strip."""
    conn = db.connect()
    from decksmith import archetypes
    for did, fmt in conn.execute("SELECT id, format FROM deck").fetchall():
        if formats.get(fmt).population != formats.FIELD:
            continue
        cls = archetypes.classify_deck(conn, did, fmt)
        ab = (A.archetype_baselines(conn, fmt, cls["archetype"])
              if cls["kind"] in ("archetype", "declared") else None)
        sb = A.stat_baselines(conn, did, fmt)
        if ab:
            assert sb["archetype"] == cls["archetype"]
            assert sb["n"] >= role_budget.MIN_FIELD_N
            assert cls["archetype"] in sb["label"]
        else:
            assert "archetype" not in sb


def test_mana_sources_low_draws_the_band_it_was_judged_on():
    row = {"code": "MANA_SOURCES_LOW", "layer": "measurement", "severity": "warn",
           "claim": "x", "evidence": {"have": 34, "baseline": 45, "low": 43, "high": 48}}
    r = F.normalise(row)["payload"]["rows"][0]
    assert (r["low"], r["high"], r["role"]) == (43, 48, None)
    # A finding stored before the change still draws.
    old = row | {"evidence": {"have": 34, "baseline": 45}}
    assert F.normalise(old)["payload"]["rows"][0]["low"] == 45


# ------------------------------------------------------------------------ S7

def test_ramp_is_the_annotated_role_with_a_text_fallback():
    """S7. Deck 191 read text-ramp 5 against role-ramp 7 (2026-09-15): the
    text rule missed Arcane Signet and counted Path to Exile."""
    conn = db.connect()
    ver = active_version(conn)
    NL = nonland_sql("c")
    for did, fmt in conn.execute("SELECT id, format FROM deck").fetchall():
        want = conn.execute(f"""
            SELECT COALESCE(SUM(dc.quantity), 0) FROM deck_card dc JOIN card c USING(oracle_id)
            WHERE dc.deck_id=? AND dc.zone IN ('main','commander') AND {NL} AND (
              EXISTS(SELECT 1 FROM card_predicate p WHERE p.oracle_id=c.oracle_id
                     AND p.version=? AND p.predicate='ramp')
              OR (NOT EXISTS(SELECT 1 FROM card_predicate p WHERE p.oracle_id=c.oracle_id
                             AND p.version=?) AND {A.RAMP_SQL}))""",
            (did, ver, ver)).fetchone()[0]
        s = A.deck_stats(conn, did, fmt=fmt)
        assert s["ramp"] == want, did
        assert s["sources"] == s["lands"] + s["ramp"]


@pytest.mark.parametrize("name,ramp", [
    # "Add one mana of any color" has no brace: the old rule missed all three.
    ("Arcane Signet", True), ("Fellwar Stone", True), ("Commander's Sphere", True),
    ("Black Lotus", True), ("Sol Ring", True), ("Rampant Growth", True), ("Cultivate", True),
    # They fetch for the OPPONENT; the old rule counted them through `tutor_land`.
    ("Path to Exile", False), ("Assassin's Trophy", False), ("Erode", False),
    # A land into your HAND is not ramp; an Ojer god's back face is a land,
    # but the face you cast is a creature.
    ("Woodland Investigation", False),
    ("Ojer Taq, Deepest Foundation // Temple of Civilization", False),
])
def test_the_ramp_text_fallback_reads_the_face_you_cast(name, ramp):
    """`RAMP_SQL` judges only cards the annotation pass has not read
    (2026-10-13: 728 legal nonland cards, 701 of them Historic), so it is
    tested on the card row directly, whatever their annotation is today."""
    conn = db.connect_corpus()
    got = conn.execute(f"SELECT {A.RAMP_SQL} FROM card c WHERE c.name = ? AND c.layout NOT IN"
                       " ('token', 'double_faced_token', 'emblem', 'front_card', 'art_series')",
                       (name,)).fetchone()
    assert got is not None, name
    assert bool(got[0]) is ramp, name


def test_arcane_signet_is_ramp_and_path_to_exile_is_not(scratch):
    conn, make = scratch
    did = make("commander", [(1, "Arcane Signet", "main"), (1, "Path to Exile", "main")])
    assert A.deck_stats(conn, did, fmt="commander")["ramp"] == 1


# ------------------------------------------------------------------ E4 / E9

def test_player_facing_claims_carry_no_engine_words(scratch):
    """E4: "No LLM role annotations for this deck; run `decksmith annotate
    decks`" and a shell command in NO_BASELINE were on the deck page."""
    conn, make = scratch
    did = make("pioneer", [(4, "Lightning Bolt", "main"), (20, "Mountain", "main")])
    for f in A.audit(conn, did):
        assert "`" not in f["claim"] and "LLM" not in f["claim"], f["claim"]
        if f["code"] == "NO_BASELINE":
            assert f["claim"] == ("No Pioneer tournament results are loaded yet, so "
                                  "this deck isn't compared on mana or curve.")


def test_role_band_rows_carry_their_role():
    rows = F.band_rows([{"role": "removal_spot", "count": 3, "low": 5, "high": 9,
                         "status": "low"}])
    assert rows[0]["role"] == "removal_spot" and rows[0]["label"] == "removal_spot"
    size = F.normalise({"code": "DECK_SIZE", "layer": "m", "severity": "error",
                        "claim": "x", "evidence": {"have": 99, "want": 100,
                                                   "format": "Commander"}})
    assert size["payload"]["rows"][0]["role"] is None
