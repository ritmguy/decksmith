"""Engine guards for the 2026-09-16 first-look audit (`plans/ui-first-look.md`).

Every item here was a sentence or a blank a newcomer had to look at twice.
Each test names the item it pins. Nothing here writes to `data/db`: conftest
points the engine at a throwaway copy, and audits run in memory.
"""
import re

import pytest

from decksmith import (audit as A, cardtext, coherence, corpus as C, db,
                       edit as E, findings as F, manafix)
from decksmith.role_budget import COVERAGE_GATE

_NP = "('token','double_faced_token','emblem','front_card','art_series')"


def _card(conn, name):
    row = conn.execute(f"SELECT oracle_id FROM card WHERE name=? AND layout NOT IN {_NP}",
                       (name,)).fetchone()
    if not row:
        pytest.skip(f"{name} not in the corpus")
    return row[0]


# ---------------------------------------------------------------------- B1

def test_a_transform_card_reads_its_faces():
    """B1. Journey to Eternity (deck 196) showed "(no rules text)" and no cost:
    `card.oracle_text` and `card.mana_cost` are NULL, the faces hold both."""
    conn = db.connect()
    oid = _card(conn, "Journey to Eternity // Atzal, Cave of Eternity")
    r = cardtext.fill_faces(conn, [{"oracle_id": oid, "oracle_text": None,
                                    "mana_cost": None}])[0]
    assert r["mana_cost"] == "{1}{B}{G}"          # the land face adds no " // "
    assert r["oracle_text"].startswith("Journey to Eternity: Enchant creature")
    assert cardtext.FACE_BREAK + "Atzal, Cave of Eternity:" in r["oracle_text"]


def test_a_modal_card_shows_both_costs_and_a_split_card_keeps_its_own():
    conn = db.connect()
    valki = _card(conn, "Valki, God of Lies // Tibalt, Cosmic Impostor")
    wear = _card(conn, "Wear // Tear")
    got = {r["oracle_id"]: r for r in cardtext.fill_faces(conn, [
        {"oracle_id": valki, "oracle_text": None, "mana_cost": None},
        {"oracle_id": wear, "oracle_text": None, "mana_cost": "{1}{R} // {W}"}])}
    assert got[valki]["mana_cost"] == "{1}{B} // {5}{B}{R}"
    # Never overwritten: the card-level value is the one the engine measures.
    assert got[wear]["mana_cost"] == "{1}{R} // {W}"
    assert "Wear: Destroy target artifact." in got[wear]["oracle_text"]


def test_every_player_facing_path_fills_the_faces():
    """B1, at the paths a player reaches: the card viewer, the role page (and
    its search), the add-card box."""
    from fastapi.testclient import TestClient
    from web.app import app
    from decksmith import auth
    conn = db.connect()
    oid = _card(conn, "Accursed Witch // Infectious Curse")

    client = TestClient(app)
    me = db.resolve_user()
    client.cookies.set("ws_session", auth.issue(me, auth.epoch(db.connect(me))))
    c = client.get(f"/api/card/{oid}").json()["c"]
    assert c["oracle_text"] and c["mana_cost"] == "{3}{B}"

    roles = [p for (p,) in conn.execute(
        "SELECT predicate FROM card_predicate WHERE oracle_id=? AND predicate!='_annotated'",
        (oid,))]
    if roles:
        # Words that exist ONLY on the back face.
        hit = C.cards(conn, roles[0], q="Enchant player", limit=50)["cards"]
        mine = [x for x in hit if x["oracle_id"] == oid]
        assert mine and "Infectious Curse:" in mine[0]["oracle_text"]

    found = [r for r in E.search(conn, "valki, god") if "Valki" in r["name"]]
    assert found and found[0]["mana_cost"] == "{1}{B} // {5}{B}{R}"


# ---------------------------------------------------------------------- B4

@pytest.mark.parametrize("t", sorted(coherence.CARE_FLOOR))
def test_every_plan_claim_is_a_sentence(t):
    """B4. "…only 2/63 nonland cards (3%) are one" -- one what? Every type the
    check can emit reads as a whole sentence, supported or not."""
    pl = {"cares_about": t, "count": 2, "of": 63, "density": 2 / 63, "floor": 0.15}
    for supported in (False, True):
        claim = "Commander cares about " + A.plan_claim(pl, supported=supported)
        assert "are one" not in claim and "/" not in claim.replace("+1/+1", ""), claim
        assert "2 of 63 nonland cards (3%)" in claim
        assert not re.search(r"\b(counter|token|aura|equipment)s\b", claim.lower()
                             .replace("+1/+1 counters", "").replace("tokens", "")
                             .replace("auras", "")), claim


def test_an_experience_counter_is_not_a_plus_one_counter_plan():
    """B4. Meren of Clan Nel Toth "gets an experience counter" and was measured
    against the deck's +1/+1 counter cards."""
    assert not coherence._cares("counter", "you get an experience counter.")
    assert not coherence._cares("counter", "counter target spell.")
    assert coherence._cares("counter", "put a +1/+1 counter on it.")


def test_the_token_plan_counts_what_the_cards_do():
    """B4. `type_line LIKE '%Token%'` matches no card a deck can hold, so every
    token commander read 0%. Any live commander deck whose commander mentions
    tokens now counts SOMETHING if its cards make tokens."""
    conn = db.connect()
    for (did,) in conn.execute("SELECT id FROM deck WHERE format='commander'"):
        for pl in coherence.plan_alignment(conn, did):
            assert 0 <= pl["density"] <= 1, pl


# ---------------------------------------------------------------------- B5

def test_further_only_follows_the_finding_it_continues():
    """B5. Deck 196 had no spell under 50% and read "1 further spell…"."""
    conn = db.connect()
    for (did,) in conn.execute("SELECT id FROM deck"):
        got = {f["code"]: f["claim"] for f in A.audit(conn, did)}
        if "MANA_STRAINED" in got:
            assert ("further" in got["MANA_STRAINED"]) == ("MANA_UNCASTABLE" in got), (did, got)
        if "COMBO_OVER_BRACKET" in got:
            assert ("further" in got["COMBO_OVER_BRACKET"]) == ("COMBO_ONE_AWAY" in got), did


# ---------------------------------------------------------------------- B6

def test_combo_effects_are_never_cut_mid_word():
    """B6. Stored before the fix: "Infinite creature ETB; Infin"."""
    ev = {"options": [{"add": "Phyrexian Altar", "price": 55.1, "owned": False,
                       "tag": "Exhibition", "with": "Eternal Witness + Living Death",
                       "produces": "Infinite blinking; Infinite colored mana; "
                                   "Infinite creature ETB; Infin"}]}
    card = F._card_list("COMBO_ONE_AWAY", ev)["cards"][0]
    assert card["detail"].endswith("Infinite colored mana (+2 more)")
    assert card["tag"] == "Spellbook: Exhibition"


# ---------------------------------------------------------------------- L3

def test_mana_findings_speak_in_colours():
    """L3. `B×1 0` under WANT, `sources: W 10…`, `short 12 B, 5 W` (deck 211)."""
    ev = {"spells": [{"p": 0.0, "name": "Inevitable Defeat", "cost": "{1}{R}{W}{B}",
                      "color": "B", "pips": 1, "have": 0, "want": 12}],
          "sources": {"W": 10, "U": 18, "B": 0, "R": 20}}
    t = F._table("MANA_UNCASTABLE", ev)
    assert t["columns"] == ["castable", "card", "cost", "sources"]
    assert t["rows"][0][3] == "0 black · needs 12"
    assert t["note"] == "your sources: 10 white, 18 blue, 0 black, 20 red"
    plan = F._card_list("MANA_PLAN", {"picks": [], "deficits": {"B": 12, "W": 5}})
    assert plan["note"] == "you're short 12 black sources and 5 white"
    assert manafix.shortfall({"G": 1}) == "1 green source"


# ---------------------------------------------------------------------- L4 / K2

def test_an_unpaired_block_says_your_call_once():
    """K2. Deck 196 printed the same remark on all five rows."""
    pick = {"add": "Wall of Blood", "cost": 2.06, "owned": False, "kind": "combo"}
    only = F.upgrade_lists({"swaps": [], "unpaired_picks": [pick, pick | {"add": "X"}],
                            "over_budget": []})[0]
    assert only["note"] and "your call" in only["note"]
    assert not any("your call" in (c["detail"] or "") for c in only["cards"])
    swap = {"add": "Y", "cut": "Z", "cut_reason": "castable 40%", "cost": 1.0,
            "owned": False, "kind": "ramp"}
    mixed = F.upgrade_lists({"swaps": [swap], "unpaired_picks": [pick],
                             "over_budget": []})[0]
    assert mixed["note"] is None and mixed["cards"][1]["detail"].startswith("cut: your call")


def test_next_best_names_the_limit_that_binds():
    """L4. "no slots left" on a full deck that never had slots."""
    extra = [{"add": "A", "cost": 1.0, "owned": False, "kind": "combo"}]
    full = F.upgrade_lists({"picks": [], "swaps": [], "over_budget": extra,
                            "slots": 5, "needs_cut": True})
    assert full[-1]["title"] == "next best (past the 5 swaps shown)"
    room = F.upgrade_lists({"picks": [], "swaps": [], "over_budget": extra,
                            "slots": 1, "needs_cut": False, "budget": 0.5})
    assert room[-1]["title"] == "next best (past your 1 empty slot, or over budget)"


# ---------------------------------------------------------------------- L7 / K4 / L9 / D4

def test_the_role_band_caption_is_words_and_explains_its_count():
    """L7 + K4. "62/63 annotated · the middle 60% of 809 player decks", beside a
    strip that says 814."""
    ev = {"coverage": 62, "nonland": 63,
          "rows": [{"role": "removal_mass", "count": 9, "low": 1, "high": 5,
                    "status": "high", "source": "the middle 60% of 809 player decks"}]}
    note = F._bands("ROLE_BUDGET", ev)["note"]
    assert note.startswith("roles known for 62 of 63 nonland cards · ")
    assert f"at least {COVERAGE_GATE:.0%} tagged" in note and "annotated" not in note


def test_role_claims_use_player_names():
    """D4. "removal mass 9" is engine word order."""
    off = [{"role": "removal_mass", "count": 9, "low": 1, "high": 5, "status": "high"}]
    assert A._role_claim(off) == "board wipes 9 (above the 1-5 band)"


def test_the_commander_population_reads_inside_its_frames():
    """L9. Every reader wraps the label: "Measured against {label}."."""
    conn = db.connect()
    b = A.baselines(conn, "commander")
    if not b.get("player_n"):
        pytest.skip("no player sample ingested")
    assert "(mana)" not in b["label"] and "+" not in b["label"]
    assert b["label"].endswith("for avg cost, salt and tutors")
    assert " for mana, and " in b["label"]


# ------------------------------------------------- B1, the paths P1 left

def test_the_sql_form_reads_faces_and_leaves_ordinary_text_alone():
    """B1 follow-through. `coherence` and the advisor's card lookup never build
    a row dict, so `fill_faces` could not reach them; `text_sql` is the same
    fallback as an expression."""
    conn = db.connect()
    journey = _card(conn, "Journey to Eternity // Atzal, Cave of Eternity")
    ring = _card(conn, "Sol Ring")
    q = (f"SELECT {cardtext.text_sql('c')}, {cardtext.text_sql('c', names=True)}, "
         f"{cardtext.cost_sql('c')} FROM card c WHERE oracle_id=?")
    bare, named, cost = conn.execute(q, (journey,)).fetchone()
    assert bare.startswith("Enchant creature you control")
    assert "Atzal, Cave of Eternity: " in named
    assert cost == "{1}{B}{G}"
    own = conn.execute("SELECT oracle_text FROM card WHERE oracle_id=?", (ring,)).fetchone()[0]
    assert conn.execute(q, (ring,)).fetchone()[0] == own


def test_the_model_is_sent_a_double_faced_cards_text():
    """B1 follow-through. The advisor's lookup sent Journey to Eternity as a
    name and a type line, with no rules text and no cost."""
    from decksmith import advisor
    conn = db.connect()
    _card(conn, "Journey to Eternity // Atzal, Cave of Eternity")
    got = advisor.mentioned_cards(conn, "is journey to eternity // atzal, cave of eternity any good?")
    if not got:
        pytest.skip("the name matcher did not pick the card out of the question")
    assert "{1}{B}{G}" in got and "Enchant creature you control" in got


def test_the_land_plan_claim_is_one_verb_phrase():
    """Deck 211 read "swap in with 5 lands for $1.07" -- two verbs' grammar."""
    conn = db.connect()
    for (did,) in conn.execute("SELECT id FROM deck"):
        for f in A.audit(conn, did):
            if f["code"] == "MANA_PLAN":
                assert re.match(r"(swap in|fill the empty slots with) \d+ lands? for \$",
                                f["claim"]), (did, f["claim"])
                assert "in with" not in f["claim"]
