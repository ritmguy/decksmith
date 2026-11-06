"""Lane E2 of the brew merge (plans/brew-merge-build.md section 6 E2): Build
the rest (M2) -- one turn fills every empty slot as one pencilled batch,
under M9's hard limits, re-asked once if it ends short -- and the contract
fields E2 added: each batch row's price or rarity, the drawer's bands, side,
owned, and the start box's `commander_options`.

The model is a SCRIPT (`test_brew.Script`), so every test is offline; measure,
audit and versions are `test_brew`'s fakes. The cards a fill proposes are
read from the test corpus, not typed in, so a price or a ranking moving under
a corpus refresh cannot make these flaky.
"""
import json

import pytest

from decksmith import advisor, audit as A, brew, db, shortlist as SL

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

from test_brew import (Script, _MADE, _new, _oid, _qty, _ts_fields, add, call,  # noqa: E402
                       conn, engine, say)
from test_brew_merge_e1 import MEREN, _cmdr  # noqa: E402


# ----------------------------------------------------------------- helpers

def _bg(conn, n, *, max_price=None, skip=()):
    """`n` cards a Meren deck can fill with and that no hard limit touches:
    nonland, inside B/G, legal in Commander, priced, no Game Changer, no
    combo piece, no extra turn or land denial. EDHREC order, as a fill would
    reach for them."""
    rows = conn.execute(
        """SELECT c.name, (SELECT MIN(pr.price_usd) FROM corpus.printing pr
                            WHERE pr.oracle_id=c.oracle_id AND pr.price_usd > 0) AS p
             FROM card c
            WHERE c.edhrec_rank IS NOT NULL AND c.type_line NOT LIKE '%Land%'
              AND c.layout = 'normal' AND COALESCE(c.is_game_changer, 0) = 0
              AND NOT EXISTS (SELECT 1 FROM json_each(c.color_identity) je
                               WHERE instr('BG', je.value) = 0)
              AND EXISTS (SELECT 1 FROM legality l WHERE l.oracle_id=c.oracle_id
                           AND l.format='commander' AND l.status='legal')
              AND NOT EXISTS (SELECT 1 FROM combo_card k WHERE k.oracle_id=c.oracle_id)
              AND NOT EXISTS (SELECT 1 FROM card_predicate cp WHERE cp.oracle_id=c.oracle_id
                               AND cp.predicate IN ('mass_land_denial', 'extra_turn'))
              AND c.name NOT IN ('Meren of Clan Nel Toth', 'Grave Pact')
            ORDER BY c.edhrec_rank LIMIT 400""").fetchall()
    out = [r["name"] for r in rows if r["p"] and (max_price is None or r["p"] <= max_price)
           and r["name"] not in skip]
    assert len(out) >= n, f"the test corpus has only {len(out)} such cards"
    return out[:n]


def _fill_batch(names, swamps, forests):
    rows = [add(n, package="Graveyard engine", kind="engine", why="loops") for n in names]
    return rows + [add("Swamp", swamps, package="Lands", kind="mana", why="basics"),
                   add("Forest", forests, package="Lands", kind="mana", why="basics")]


def _fill(conn, did, script):
    """Build the rest, as the route runs it: setup here, the stream on its own
    connection."""
    plan = brew.turn_setup(conn, did, "", fill=True)
    return plan, list(brew.turn_events(plan, script, db.connect))


def _count(conn, did, zones=("main", "commander")):
    marks = ",".join("?" * len(zones))
    return conn.execute(f"SELECT COALESCE(SUM(quantity), 0) FROM deck_card WHERE deck_id=? "
                        f"AND zone IN ({marks})", (did, *zones)).fetchone()[0]


def _result(script, step):
    """The tool result the model read at the start of call `step`."""
    return script.seen[step]["messages"][-1]["result"]


# --------------------------------------------------- Build the rest: fills

def test_build_the_rest_fills_a_commander_deck_to_exactly_100(conn, engine):
    did = _cmdr(conn)
    names = _bg(conn, 39)
    script = Script("anthropic", [call("propose", add=_fill_batch(names, 30, 30))],
                    [say("Filled: a graveyard engine of 39 and 60 lands.")])
    plan, events = _fill(conn, did, script)
    # The stage comes first (5.2), with the engine's count of the slots.
    assert events[0] == {"stage": "filling", "slots": 99}
    assert plan["limits"] == "hard" and plan["fill"] == {"slots": 99, "count": 1, "size": 100}
    assert _count(conn, did) == 100
    s = brew.state(conn, did)
    assert s["empty"] == 0
    assert next(i for i in s["strip"] if i["key"] == "count")["value"] == "100"
    # One batch, pencilled, grouped by the packages the model gave.
    [b] = [x for x in s["batches"] if x["status"] == "pencilled"]
    assert sum(e["qty"] for e in b["add"]) == 99
    assert {e["package"] for e in b["add"]} == {"Graveyard engine", "Lands"}
    # The member's line is exactly "Build the rest" (U2 italicises it).
    users = [m for m in s["messages"] if m["role"] == "user"]
    assert users[-1]["text"] == brew.FILL_LINE == "Build the rest"
    # No re-ask: one propose, one answer.
    assert len(script.seen) == 2
    assert _result(script, 1)["fill"] == {"slots": 99, "filled": 99, "left": 0}
    assert "every slot is filled" in _result(script, 1)["note"]
    # Every card is new, so the before/after echo is empty (it is re-sent on
    # each later call); the confirmation of what goes in stays.
    assert _result(script, 1)["after"] == [] and len(_result(script, 1)["pencilled"]) == 41
    # The model READ the block: slots, the lands, the gaps, the shortlists.
    ctx = script.seen[0]["system"][1]["text"]
    fill = ctx.split("BUILD THE REST --", 1)[1]
    for want in ("slots: 99 empty -- the draft is 1 of 100 with the commander",
                 "lands: 0 in the draft", "roles still under their band",
                 "SHORTLISTS FOR THE GAPS", "inside this identity",
                 "propose exactly 99 cards in ONE propose call", "budget: none set"):
        assert want in fill, want
    assert script.seen[0]["messages"][-1]["text"].startswith("Build the rest")


def test_a_fill_over_budget_is_refused_dearest_first_and_redone_in_the_turn(conn, engine):
    """M9 hard: Grave Pact takes the bill past the budget and 5%; it alone
    is refused -- the dearest card, not all 99 -- the model hears it in the
    same turn and replaces it, and the deck lands at 100 inside the cap."""
    did = _cmdr(conn)
    cheap = _bg(conn, 39, max_price=0.30)
    first = _fill_batch(cheap[:38], 30, 30) + [add("Grave Pact", package="Graveyard engine",
                                                   kind="engine", why="payoff")]
    rows = [{"oracle_id": _oid(conn, MEREN), "zone": "commander", "quantity": 1}] + [
        {"oracle_id": _oid(conn, e["card"]), "zone": "main", "quantity": e.get("qty", 1)}
        for e in first]
    bill = brew.bill_usd(conn, rows)
    budget = round(bill / 1.2, 2)           # over by 20%: past the 5% tolerance
    brew.update(conn, did, budget=budget)
    script = Script("anthropic", [call("propose", add=first)],
                    [call("propose", add=[add(cheap[38], package="Graveyard engine",
                                              kind="engine", why="cheaper")])],
                    [say("Filled inside the budget.")])
    _fill(conn, did, script)
    res = _result(script, 1)
    assert [r["card"] for r in res["refused"]] == ["Grave Pact"]
    reason = res["refused"][0]["reason"]
    assert f"over the ${budget:.0f} budget" in reason and "dearest" in reason
    assert res["fill"]["left"] == 1 and "1 slot still empty" in res["note"]
    assert _result(script, 2)["fill"]["left"] == 0 and not _result(script, 2)["refused"]
    assert _count(conn, did) == 100 and _qty(conn, did, "Grave Pact") == 0
    assert brew.state(conn, did)["price"] <= budget * brew.BUDGET_TOLERANCE
    # The FILL block said what there was to spend.
    fill = script.seen[0]["system"][1]["text"].split("BUILD THE REST --", 1)[1]
    assert f"budget: ${budget:.0f}" in fill and "HARD LIMIT" in fill
    assert "The shortlists stop at $" in fill


def test_a_game_changer_above_bracket_2_is_refused_and_redone(conn, engine):
    did = _cmdr(conn, bracket=2)
    names = _bg(conn, 39)
    first = _fill_batch(names[:38], 30, 30) + [add("Demonic Tutor", package="Tutors",
                                                   kind="other", why="finds the loop")]
    script = Script("anthropic", [call("propose", add=first)],
                    [call("propose", add=[add(names[38], package="Graveyard engine",
                                              kind="engine", why="instead")])],
                    [say("Filled at bracket 2.")])
    _fill(conn, did, script)
    res = _result(script, 1)
    assert [r["card"] for r in res["refused"]] == ["Demonic Tutor"]
    assert "above the target 2" in res["refused"][0]["reason"]
    assert "over" not in res                 # hard: refused, never flagged
    assert _count(conn, did) == 100 and _qty(conn, did, "Demonic Tutor") == 0
    # Bracket 2 allows no Game Changer, so the shortlists offered none.
    fill = script.seen[0]["system"][1]["text"].split("BUILD THE REST --", 1)[1]
    assert "Game Changers: 0 more allowed, so the shortlists leave them out" in fill
    listed = [n.split(" $")[0].replace(" *owned*", "")
              for line in fill.split("SHORTLISTS FOR THE GAPS", 1)[1].splitlines()[1:]
              if ": " in line for n in line.split(": ", 1)[1].split("; ")]
    assert listed
    gc = {r[0] for r in conn.execute("SELECT name FROM card WHERE is_game_changer=1")}
    assert not gc & set(listed)


def test_an_under_fill_is_re_asked_once(conn, engine):
    did = _cmdr(conn)
    names = _bg(conn, 39)
    script = Script("anthropic", [call("propose", add=_fill_batch(names[:30], 30, 30))],
                    [say("Done.")],
                    [call("propose", add=[add(n, package="Graveyard engine", kind="engine",
                                              why="more") for n in names[30:]])],
                    [say("All 99 now.")])
    _fill(conn, did, script)
    asked = script.seen[2]["messages"][-1]
    assert asked["role"] == "user" and asked["text"] == brew.FILL_CHECK.format(
        count=91, size=100, left=9)
    assert len(script.seen) == 4 and _count(conn, did) == 100
    # Recorded as the engine's, never as something the player said.
    rows = [json.loads(r[0]) for r in conn.execute(
        "SELECT content FROM brew_turn WHERE deck_id=? AND role='engine'", (did,))]
    assert [r["text"][:10] for r in rows] == ["FILL CHECK"]


def test_still_short_after_the_re_ask_it_stops_and_is_not_called_unwritten(conn, engine):
    did = _cmdr(conn)
    names = _bg(conn, 30)
    script = Script("anthropic", [call("propose", add=_fill_batch(names, 30, 30))],
                    [say("Done.")], [say("That is all I would add.")], [say("never sent")])
    _fill(conn, did, script)
    assert len(script.seen) == 3               # asked once, not twice
    assert _count(conn, did) == 91
    last = json.loads(conn.execute(
        "SELECT content FROM brew_turn WHERE deck_id=? AND role='assistant' ORDER BY id DESC",
        (did,)).fetchone()[0])
    assert not last.get("unwritten")             # it wrote; it fell short
    assert brew.state(conn, did)["empty"] == 9   # Build the rest is still on the strip


def test_a_fill_takes_out_nothing_the_player_kept(conn, engine):
    """A fill may redo its own pencil, never a kept card."""
    did = _cmdr(conn)
    names = _bg(conn, 40)
    script = Script("anthropic", [call("propose", add=_fill_batch(names[:39], 30, 30))],
                    [call("propose",
                          remove=[{"card": MEREN, "qty": 1, "zone": "commander", "why": "x"},
                                  {"card": names[0], "qty": 1, "zone": "main", "why": "y"}],
                          add=[add(names[39], package="Graveyard engine", kind="engine")])],
                    [say("ok")])
    _fill(conn, did, script)
    res = _result(script, 2)
    assert [r["card"] for r in res["refused"]] == [MEREN]
    assert "takes out nothing the player has kept" in res["refused"][0]["reason"]
    assert _qty(conn, did, MEREN, "commander") == 1
    assert _qty(conn, did, names[0]) == 0 and _qty(conn, did, names[39]) == 1
    assert _count(conn, did) == 100


def test_a_60_card_fill_fills_the_main_deck_to_60_only(conn, engine):
    did = _new(conn, {"kind": "card", "text": "", "card": "The Theorist, Jace Beleren"})
    script = Script("anthropic",
                    [call("propose", add=[add("Opt", 4), add("Island", 56),
                                          add("Negate", 2, zone="side")])],
                    [call("propose", add=[add("Island", 55)])],
                    [say("Sixty.")])
    plan, events = _fill(conn, did, script)
    assert events[0] == {"stage": "filling", "slots": 59}
    reasons = {r["card"]: r["reason"] for r in _result(script, 1)["refused"]}
    assert "fills the main deck only" in reasons["Negate"]
    assert "fills the main deck to 60: it would be 61" in reasons["Island"]
    assert _count(conn, did, ("main",)) == 60 and _count(conn, did, ("side",)) == 0
    fill = script.seen[0]["system"][1]["text"].split("BUILD THE REST --", 1)[1]
    assert "the draft is 1 of 60 in the main deck. The sideboard is not part of this" in fill
    assert "no archetype ranges" in fill        # Historic: one event, no archetype field


def test_a_full_deck_has_nothing_to_fill_and_keeps_nothing(conn, engine):
    did = _new(conn, {"kind": "card", "text": "", "card": "The Theorist, Jace Beleren"})
    conn.execute("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
                 (did, _oid(conn, "Island"), "main", 59))
    conn.commit()
    with pytest.raises(ValueError, match="the deck is full"):
        brew.turn_setup(conn, did, "", fill=True)
    # The seed's pencilled batch was not kept by a fill that never started.
    assert {b["status"] for b in brew.state(conn, did)["batches"]} == {"pencilled"}


def test_a_turn_of_words_is_unchanged(conn, engine):
    """`turn_setup(conn, id, message)` still means words, limits soft."""
    plan = brew.turn_setup(conn, _cmdr(conn), "hello")
    assert (plan["limits"], plan["fill"], plan["said"]) == ("soft", None, "hello")
    assert "BUILD THE REST" not in plan["system"][1]["text"]
    with pytest.raises(ValueError, match="say something"):
        brew.turn_setup(conn, _cmdr(conn), "  ")


def test_a_fill_whose_kept_cards_spent_the_budget_is_soft_on_it(conn, engine):
    """The member kept Grave Pact over a $10 budget: no batch could keep it
    inside, so the fill pencils, flags it once, and says so -- rather than
    refusing every card that costs a cent."""
    did = _cmdr(conn, budget=10)
    conn.execute("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
                 (did, _oid(conn, "Grave Pact"), "main", 1))
    conn.commit()
    names = _bg(conn, 38)
    script = Script("anthropic", [call("propose", add=_fill_batch(names, 30, 30))], [say("ok")])
    plan, _ = _fill(conn, did, script)
    assert plan["budget_spent"] is True
    res = _result(script, 1)
    assert not res["refused"] and res["over"]["budget"]["budget"] == 10
    assert _count(conn, did) == 100
    fill = script.seen[0]["system"][1]["text"].split("BUILD THE REST --", 1)[1]
    assert "cannot keep it inside" in fill


# ------------------------------------------------------------ the shortlists

def test_ask_reads_the_neutral_shortlists_now_builds_copy_is_gone(conn):
    """`shortlist.shortlists` was `advisor._shortlists` moved, byte for byte,
    pinned here against advisor's copy until Stage B deleted it with
    `build_deck` (2026-11-05). What that parity protected is Ask's prompt:
    `corpus_context` must still carry the block, for the deck's own colours."""
    from decksmith import audit as A
    did = conn.execute("""SELECT d.id FROM deck d WHERE d.format = 'commander'
                            AND EXISTS (SELECT 1 FROM deck_card dc WHERE dc.deck_id = d.id
                                        AND dc.zone = 'commander')
                          ORDER BY d.id LIMIT 1""").fetchone()
    if not did:
        pytest.skip("no Commander deck with a commander in the test copy")
    ident = "".join(sorted(A.deck_identity(conn, did[0]), key="WUBRG".index))
    block = SL.shortlists(conn, ident, "commander", None, False)
    assert block and block.strip() in advisor.corpus_context(conn, did[0])


def test_a_fill_shortlist_skips_the_draft_and_keeps_its_rules(conn):
    sol = _oid(conn, "Sol Ring")
    full = SL.by_role(conn, "BG", "commander", roles=["ramp"])
    assert "Sol Ring" in [c["name"] for c in full["ramp"]]
    out = SL.by_role(conn, "BG", "commander", roles=["ramp"], exclude=[sol], ceiling=1.0)
    names = [c["name"] for c in out["ramp"]]
    assert "Sol Ring" not in names and len(names) == SL.SHORTLIST_PER_ROLE
    assert all(c["price"] is None or c["price"] <= 1.0 for c in out["ramp"])
    # "" is a COLOURLESS commander here; None is no colour filter.
    colourless = SL.by_role(conn, "", "commander", roles=["ramp"])["ramp"]
    ident = {r[0]: json.loads(r[1] or "[]") for r in conn.execute(
        "SELECT name, color_identity FROM card WHERE name IN (%s)"
        % ",".join("?" * len(colourless)), [c["name"] for c in colourless])}
    assert all(not v for v in ident.values())
    assert SL.by_role(conn, "BG", "commander", roles=[]) == {}


# ------------------------------------------------- the contract fields (E2)

def test_batch_rows_carry_price_on_paper_and_rarity_on_arena(conn, engine):
    did = _cmdr(conn)
    names = _bg(conn, 1)
    _fill_script = Script("anthropic", [call("propose", add=[add(names[0]), add("Swamp", 2)])],
                          [say("ok")])
    plan = brew.turn_setup(conn, did, "two swamps and a card")
    events = list(brew.turn_events(plan, _fill_script, db.connect))
    streamed = next(e["batch"] for e in events if "batch" in e)
    b = brew.state(conn, did)["batches"][-1]
    for batch in (streamed, b):
        assert set(batch["add"][0]) == _ts_fields("BrewBatchCard")
        row = {e["name"]: e for e in batch["add"]}
        price = conn.execute("SELECT MIN(price_usd) FROM corpus.printing WHERE oracle_id=? "
                             "AND price_usd > 0", (_oid(conn, names[0]),)).fetchone()[0]
        assert row[names[0]]["price"] == round(price, 2) and row[names[0]]["rarity"] is None
    # Arena: the rarity wildcards count, never a price; a basic has none.
    hist = _new(conn, {"kind": "card", "text": "", "card": "The Theorist, Jace Beleren"})
    plan = brew.turn_setup(conn, hist, "go")
    list(brew.turn_events(plan, Script("anthropic", [call("propose", add=[
        add("Opt", 4), add("Island", 4)], remove=[{"card": "The Theorist, Jace Beleren",
                                                     "qty": 1, "zone": "main", "why": "x"}])],
        [say("ok")]), db.connect))
    b = brew.state(conn, hist)["batches"][-1]
    row = {e["name"]: e for e in b["add"] + b["remove"]}
    assert row["Opt"]["price"] is None and row["Opt"]["rarity"] in ("common", "uncommon")
    assert row["Island"]["rarity"] is None
    assert row["The Theorist, Jace Beleren"]["rarity"] == "mythic"   # removes too


def test_bands_are_the_deck_pages_numbers_and_say_whose(conn, engine):
    did = _cmdr(conn)
    # A commander alone: nothing to measure yet, so no chips rather than a
    # row of confident "low"s.
    s = brew.state(conn, did)
    assert (s["bands"], s["bands_source"]) == ([], None)
    _fill(conn, did, Script("anthropic", [call("propose", add=_fill_batch(_bg(conn, 39), 30, 30))],
                            [say("ok")]))
    s = brew.state(conn, did)
    assert all(set(b) == _ts_fields("BrewBand") for b in s["bands"])
    keys = [b["key"] for b in s["bands"]]
    assert keys[:6] == ["lands", "ramp", "sources", "avg_mv", "tutors", "salt"]
    assert "tutor" not in keys and keys.count("ramp") == 1     # one chip per name
    assert {"card_advantage", "removal_spot"} <= set(keys)
    base = A.baselines(conn, "commander")
    st = A.deck_stats(conn, did, fmt="commander")
    lands = next(b for b in s["bands"] if b["key"] == "lands")
    assert (lands["value"], lands["low"], lands["high"]) == (st["lands"], *base["bands"]["lands"])
    assert lands["status"] == A.stat_verdict(st["lands"], *base["bands"]["lands"]).replace(
        "below", "low").replace("above", "high").replace("typical", "in")
    # Computed, never typed: the strip's own sentence, then the roles'.
    assert s["bands_source"].startswith(base["label"])
    assert "Commander precons for mana" in s["bands_source"]
    assert "; roles against the middle 60% of" in s["bands_source"]
    # A Historic brew: one event, no archetype with enough decks -> none.
    hist = brew.state(conn, _new(conn, {"kind": "card", "text": "",
                                        "card": "The Theorist, Jace Beleren"}))
    assert (hist["bands"], hist["bands_source"]) == ([], None)


def test_side_and_owned(conn, engine):
    did = _new(conn, {"kind": "card", "text": "", "card": "The Theorist, Jace Beleren"})
    conn.execute("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
                 (did, _oid(conn, "Negate"), "side", 3))
    conn.commit()
    s = brew.state(conn, did)
    assert (s["side"], s["owned"]) == (3, None) and s["side"] == s["guide"]["side"]
    cmd = _cmdr(conn, prefer_owned=True)
    assert brew.state(conn, cmd)["owned"] == 0
    conn.execute("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
                 (cmd, _oid(conn, "Swamp"), "main", 10))
    # Owned on top of whatever the member's collection already holds: the
    # count is distinct cards, so a second row of one is still one card.
    added = [conn.execute("INSERT INTO collection_item (oracle_id, quantity) VALUES (?, 1)",
                          (_oid(conn, name),)).lastrowid for name in (MEREN, "Swamp")]
    conn.commit()
    try:
        s = brew.state(conn, cmd)
        # Meren is owned; the basic Swamp is not counted, owned or not.
        assert s["owned"] == 1 and s["side"] == 0
        assert brew.state(conn, _cmdr(conn))["owned"] is None     # not asked for
    finally:
        for i in added:
            conn.execute("DELETE FROM collection_item WHERE id=?", (i,))
        conn.commit()


@pytest.mark.parametrize("text,options", [
    ("Krenko goblins for the pod", ["Krenko, Baron of Tin Street", "Krenko, Mob Boss",
                                    "Krenko, Tin Street Kingpin"]),
    ("Atraxa superfriends", ["Atraxa, Grand Unifier", "Atraxa, Praetors' Voice"]),
    ("an EDH deck with Korvold, 150 bucks", ["Korvold, Fae-Cursed King",
                                             "Korvold, Gleeful Glutton"]),
])
def test_a_short_name_with_two_commanders_is_left_open(conn, text, options):
    """The lead, 2026-11-05: not guessed by `edhrec_rank` (Tin Street Kingpin
    930 against Mob Boss 1089 read "Krenko" as the less-played commander).
    The format stays read and sure; the commander is the line's question."""
    r = brew.read_intent(conn, text)
    assert set(r) == _ts_fields("BrewReads")
    assert (r["format"], r["frame"], r["sure"], r["commander"]) == (
        "commander", "commander", True, None)
    assert [o["name"] for o in r["commander_options"]] == options
    assert all(set(o) == {"name", "identity"} for o in r["commander_options"])


def test_a_full_name_or_a_single_commander_is_still_read(conn):
    r = brew.read_intent(conn, "Krenko, Mob Boss tokens")
    assert r["commander"] == {"name": "Krenko, Mob Boss", "identity": ["R"]}
    assert r["commander_options"] == []
    r = brew.read_intent(conn, "Meren for the pod about $100")
    assert r["commander"]["name"] == MEREN and r["commander_options"] == []
    # A 60-card word: a card to build around, no commander and no choices.
    assert brew.read_intent(conn, "Krenko in modern")["commander_options"] == []


def test_the_tool_line_counts_a_row_with_no_qty_as_one_copy():
    """`_check_propose` reads a missing qty as 1; the stream's tool line said
    0, and a 99-card fill read "pencilling in 37 cards"."""
    from decksmith import turn
    rows = [{"card": "Sol Ring"}, {"card": "Arcane Signet", "qty": None},
            {"card": "Swamp", "qty": 30}, {"card": "Forest", "qty": "four"}]
    assert turn.summary("propose", {"add": rows}) == "pencilling in 32 cards"
