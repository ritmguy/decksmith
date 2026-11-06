"""Lane E1 of the brew merge (plans/brew-merge-build.md section 6): one tool
loop (`turn.py`), and Commander built in Brew's frame -- the command zone, a
legal commander, the colour identity, the 100 ceiling, M9's soft path, the
prompt split, tools per frame, seeds, the bill, an atomic batch -- plus the
state fields the contract declared, Ask's handoff on the brew side, and the
start box's reader.

The model is a SCRIPT (`test_brew.Script`), so every test is offline; measure,
audit and versions are the same small fakes `test_brew.py` uses.
"""
import json

import pytest

from decksmith import brew, db, formats as FM, legality as LG, tools, turn

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

from test_brew import (Script, _MADE, _new, _oid, _qty, _ts_fields, _turn,  # noqa: E402
                       call_args,
                       add, call, conn, engine, say)

MEREN = "Meren of Clan Nel Toth"          # B G


def _cmdr(conn, **kw):
    """A Commander brew led by Meren."""
    kw.setdefault("seed", {"kind": "commander", "text": "", "card": MEREN})
    return _new(conn, kw.pop("seed"), fmt=kw.pop("fmt", "commander"), **kw)


def _refused(script, step=1):
    res = script.seen[step]["messages"][-1]["result"]
    return {r["card"]: r["reason"] for r in res["refused"]}, res


# ------------------------------------------------------------- turn.py

class _P:
    """A provider for the loop alone: each step a list of neutral events."""
    tool_dialect = "anthropic"

    def __init__(self, *steps):
        self.steps, self.sent = list(steps), []

    def tool_events(self, system, messages, tools_, max_tokens):
        self.sent.append({"tools": [t["name"] for t in tools_], "messages": list(messages)})
        step = self.steps[min(len(self.sent) - 1, len(self.steps) - 1)]
        called = False
        for ev in step:
            called = called or ev["type"] == "tool_call"
            yield ev
        yield {"type": "stop", "reason": "tool_use" if called else "end_turn"}


def _drive(gen):
    evs = []
    try:
        while True:
            evs.append(next(gen))
    except StopIteration as e:
        return evs, e.value


def test_the_loop_offers_only_the_tools_it_was_given_and_answers_the_rest(conn):
    """A Commander turn is not offered `field`; if the model calls it from
    memory anyway, it hears so instead of the turn crashing."""
    ctx = tools.Ctx(conn=conn, deck_id=1, fmt="commander")
    p = _P([call("field")], [say("ok")])
    evs, out = _drive(turn.run(p, [], [{"role": "user", "text": "hi"}], ctx, ["card", "search"]))
    assert p.sent[0]["tools"] == ["card", "search"]
    tool_row = next(r for r in out.transcript if r["role"] == "tool")
    assert "no 'field' tool" in tool_row["result"]["error"]
    assert {"tool": "field", "summary": "reading the Commander field"} in evs
    assert not out.capped and not out.truncated


def test_a_hook_tool_streams_its_typed_event_after_its_result(conn):
    """Ask's `handoff` shape: a Tool the registry does not hold, answered by
    `on_write`, whose `Reply.events` ride the stream -- never `delta`."""
    hand = tools.Tool("handoff", "hand over", tools._obj({"summary": tools._STR}))
    ctx = tools.Ctx(conn=conn, deck_id=1, fmt="historic")
    got = []

    def on_write(name, args):
        got.append((name, args))
        return turn.Reply({"ok": True}, events=[{"handoff": {"summary": args["summary"]}}])

    p = _P([call("handoff", summary="swap two")], [say("Brew will make it.")])
    evs, out = _drive(turn.run(p, [], [{"role": "user", "text": "do it"}], ctx,
                               ["card", hand], on_write, max_steps=8))
    assert p.sent[0]["tools"] == ["card", "handoff"]
    assert got == [("handoff", {"summary": "swap two"})]
    i = evs.index({"handoff": {"summary": "swap two"}})
    assert evs[i - 1]["tool"] == "handoff" and {"delta": "Brew will make it."} in evs[i:]
    assert next(r for r in out.transcript if r["role"] == "tool")["result"] == {"ok": True}


def test_the_recheck_is_asked_once_and_then_marks_the_answer(conn):
    ctx = tools.Ctx(conn=conn, deck_id=1, fmt="historic")
    p = _P([say("I added it.")])
    evs, out = _drive(turn.run(p, [], [{"role": "user", "text": "x"}], ctx, ["card"],
                               recheck=lambda spoken: "CHECK" if "added" in spoken else None))
    assert len(p.sent) == 2 and p.sent[1]["messages"][-1] == {"role": "user", "text": "CHECK"}
    assert [r["role"] for r in out.transcript] == ["assistant", "engine", "assistant"]
    assert out.unwritten and out.transcript[-1]["unwritten"] is True


def test_the_loop_stops_at_its_cap_and_runs_no_cut_off_call(conn):
    ctx = tools.Ctx(conn=conn, deck_id=1, fmt="historic")
    p = _P([call("my_decks")])
    _, out = _drive(turn.run(p, [], [{"role": "user", "text": "x"}], ctx, ["my_decks"],
                             max_steps=3))
    assert out.capped and len(p.sent) == 3
    cut = _P([call("my_decks"), {"type": "truncated"}])
    _, out = _drive(turn.run(cut, [], [{"role": "user", "text": "x"}], ctx, ["my_decks"]))
    assert out.truncated and not any(r["role"] == "tool" for r in out.transcript)


def test_a_commander_turn_is_not_offered_the_field_tools(conn, engine):
    """814 player decks over 617 commanders: there is no Commander field."""
    assert set(tools.TOOLS) - set(brew.frame_tools("commander")) == {
        "field", "archetype", "add_to_field", "propose_field_edit"}
    assert brew.frame_tools("historic") == list(tools.TOOLS)
    did = _cmdr(conn)
    script = Script("anthropic", [say("hello")])
    _turn(conn, did, "hi", script)
    assert script.seen    # the turn ran on the narrowed list without complaint


# --------------------------------------------------------- the commander

def _oids(conn, *names):
    return [{"oracle_id": _oid(conn, n)} for n in names]


@pytest.mark.parametrize("names,fmt,code", [
    ([MEREN], "commander", None),
    (["Grist, the Hunger Tide"], "commander", None),       # the data knows it leads
    (["Jace, the Mind Sculptor"], "commander", "NOT_A_COMMANDER"),
    (["Lightning Bolt"], "commander", "NOT_A_COMMANDER"),
    (["The Theorist, Jace Beleren"], "commander", "NOT_A_COMMANDER"),
    (["The Theorist, Jace Beleren"], "brawl", None),       # Brawl takes planeswalkers
    (["Thrasios, Triton Hero", "Tymna the Weaver"], "commander", None),     # Partner
    (["Pir, Imaginative Rascal", "Toothy, Imaginary Friend"], "commander", None),  # with
    (["Wilson, Refined Grizzly", "Raised by Giants"], "commander", None),    # Background
    (["Donatello, the Brains", "Raphael, the Muscle"], "commander", None),  # Partner--kind
    (["Thrasios, Triton Hero", MEREN], "commander", "NOT_A_PAIR"),
    (["Pir, Imaginative Rascal", "Thrasios, Triton Hero"], "commander", "NOT_A_PAIR"),
    (["Raised by Giants"], "commander", "NOT_A_COMMANDER"),  # a Background alone
    (["Lore Weaver", "Ley Weaver"], "commander", "NOT_A_COMMANDER"),  # not legendary
    (["Thrasios, Triton Hero", "Tymna the Weaver", MEREN], "commander", "TOO_MANY"),
    ([MEREN], "modern", "NO_COMMAND_ZONE"),
])
def test_a_legal_commander_and_legal_pairs(conn, names, fmt, code):
    got = FM.commander_problems(conn, fmt, _oids(conn, *names))
    assert [p["code"] for p in got][:1] == ([code] if code else []), got
    assert FM.commander_problems(conn, fmt, []) == []


def test_the_identity_check_is_the_one_build_used(conn):
    # Lifted from Build's `verify_draft` (E1); Build retired in Stage B.
    assert LG.identity_of(conn, [_oid(conn, MEREN)]) == "BG"
    assert LG.identity_of(conn, [_oid(conn, "Thrasios, Triton Hero"),
                                 _oid(conn, "Tymna the Weaver")]) == "WUBG"
    off = LG.outside_identity(conn, "BG", [_oid(conn, n) for n in (
        "Llanowar Elves", "Lightning Bolt", "Sol Ring", "Swamp")])
    assert [(x["name"], x["extra"]) for x in off] == [("Lightning Bolt", "R")]


# ----------------------------------------------------------------- create

def test_commander_create_is_no_longer_refused_and_seeds_the_command_zone(conn, engine):
    did = _cmdr(conn, budget=100, bracket=2)
    s = brew.state(conn, did)
    assert s["frame"] == "commander" and s["deck"]["format"] == "commander"
    assert s["commander"] == [{"oracle_id": _oid(conn, MEREN), "name": MEREN,
                               "identity": ["B", "G"]}]
    assert s["budget"] == 100 and s["bracket"] == {"target": 2, "detected": "1-2"}
    assert _qty(conn, did, MEREN, "commander") == 1 and s["batches"] == []
    assert s["packages"][0]["name"] == brew.COMMANDER_PACKAGE
    assert s["thesis"]["job"]["card"] == MEREN
    # M10: medium for Commander, high for 60-card; bo means nothing here.
    assert s["effort"] == "medium" and s["bo"] == 1
    assert brew.state(conn, _new(conn))["effort"] == "high"


def test_create_refuses_what_a_commander_cannot_be(conn, engine):
    with pytest.raises(ValueError, match="cannot be your commander"):
        brew.create(conn, {"kind": "commander", "text": "Lightning Bolt"}, "commander")
    with pytest.raises(ValueError, match="has no commander"):
        brew.create(conn, {"kind": "commander", "text": MEREN}, "historic")
    with pytest.raises(ValueError, match="bracket"):
        brew.create(conn, {"kind": "idea", "text": "x"}, "historic", bracket=2)
    with pytest.raises(ValueError, match="bracket is 1 to 5"):
        brew.create(conn, {"kind": "idea", "text": "x"}, "commander", bracket=9)
    with pytest.raises(ValueError, match="budget"):
        brew.create(conn, {"kind": "idea", "text": "x"}, "commander", budget=-1)


def test_the_commander_setting_leads_an_idea_start(conn, engine):
    """The start page reads "Meren for the pod" and sends `commander`."""
    did = _new(conn, {"kind": "idea", "text": "Meren for the pod, sacrifice loops"},
               fmt="commander", commander="meren of clan nel toth", prefer_owned=True)
    s = brew.state(conn, did)
    assert [c["name"] for c in s["commander"]] == [MEREN] and s["prefer_owned"] is True
    assert "COMMANDER: Meren of Clan Nel Toth -- colour identity BG" in \
        brew.turn_setup(conn, did, "go")["system"][1]["text"]


def _meren_deck(conn) -> int:
    """A member's 100-card Meren deck, not brewed."""
    import time
    from decksmith import edit as E
    src = E.create_deck(conn, f"Meren original {time.monotonic_ns()}", "commander")
    _MADE.append(src)
    conn.executemany("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
                     [(src, _oid(conn, MEREN), "commander", 1),
                      (src, _oid(conn, "Swamp"), "main", 50),
                      (src, _oid(conn, "Forest"), "main", 49)])
    conn.commit()
    return src


def _of_a_deck(conn) -> tuple[int, int]:
    """(a brew, its original): the Meren deck, brewed from the deck page."""
    src = _meren_deck(conn)
    return _new(conn, {"kind": "list", "text": "", "deck_id": src}, fmt="commander"), src


def test_a_commander_apply_preview_has_no_bo(conn, engine):
    """A Commander brew is stored as bo 1, and the Apply panel read it as Bo1:
    "This best-of-one build holds no wishboard, so Meren's sideboard stays as
    it is" on deck 196 (Chris's preview, 2026-11-06)."""
    did, src = _of_a_deck(conn)
    p = brew.preview(conn, did)
    assert p["original"]["id"] == src and p["bo"] is None


def test_a_list_seed_copies_the_command_zone_and_counts_it(conn, engine):
    """The acceptance line of 6 E1: a full Commander brew reads 100 of 100."""
    did, src = _of_a_deck(conn)
    s = brew.state(conn, did)
    assert [c["name"] for c in s["commander"]] == [MEREN]
    count = next(i for i in s["strip"] if i["key"] == "count")
    assert (count["value"], count["of"]) == ("100", "100") and s["empty"] == 0
    assert s["guide"]["main"] == 100
    assert s["packages"][0]["name"] == brew.COMMANDER_PACKAGE
    assert [c["zone"] for c in s["packages"][0]["cards"]] == ["commander"]


def test_apply_writes_the_command_zone_back(conn, engine):
    did, src = _of_a_deck(conn)
    _turn(conn, did, "swap", Script("anthropic", [call("propose", add=[add("Llanowar Elves")],
        remove=[{"card": "Swamp", "qty": 1, "zone": "main", "why": "room"}])], [say("ok")]))
    # A new commander, pencilled after striking the old one out of the zone.
    _turn(conn, did, "new commander", Script("anthropic", [call("propose",
        remove=[{"card": MEREN, "qty": 1, "zone": "commander", "why": "x"}],
        add=[add("Wilson, Refined Grizzly", zone="commander", package="Commander")])],
        [say("ok")]))
    out = brew.apply(conn, did)
    assert out["applied"] and _qty(conn, src, "Wilson, Refined Grizzly", "commander") == 1
    assert _qty(conn, src, MEREN, "commander") == 0 and _qty(conn, src, "Llanowar Elves") == 1


# ------------------------------------------------------ propose, Commander

def test_propose_refuses_outside_the_identity_and_a_sideboard(conn, engine):
    did = _cmdr(conn)
    script = Script("anthropic", [call("propose", add=[
        add("Llanowar Elves"), add("Lightning Bolt"), add("Sol Ring"),
        add("Grave Pact", zone="side")])], [say("ok")])
    events = _turn(conn, did, "go", script)
    reasons, res = _refused(script)
    assert "outside the commander's colour identity (BG): it is R" in reasons["Lightning Bolt"]
    assert "Commander has no sideboard" in reasons["Grave Pact"]
    assert res["identity"] == "BG" and res["size"]["deck"] == [1, 3]
    batch = next(e["batch"] for e in events if "batch" in e)
    assert sorted(c["name"] for c in batch["add"]) == ["Llanowar Elves", "Sol Ring"]


def test_propose_with_no_commander_cannot_check_colours_and_says_so(conn, engine):
    did = _new(conn, {"kind": "idea", "text": "punish card draw"}, fmt="commander")
    script = Script("anthropic", [call("propose", add=[add("Lightning Bolt")])], [say("ok")])
    _turn(conn, did, "go", script)
    _, res = _refused(script)
    assert not res["refused"] and "no commander yet" in res["identity_note"]


def test_a_legal_commander_goes_in_and_an_illegal_one_is_refused(conn, engine):
    did = _new(conn, {"kind": "idea", "text": "a sacrifice deck"}, fmt="commander")
    script = Script("anthropic", [call("propose", add=[
        add("Jace, the Mind Sculptor", zone="commander", package="Commander")])],
        [call("propose", add=[add(MEREN, zone="commander", package="Commander"),
                              add("Lightning Bolt")])], [say("ok")])
    _turn(conn, did, "go", script)
    reasons, _ = _refused(script, 1)
    assert "cannot be your commander" in reasons["Jace, the Mind Sculptor"]
    # The second call names Meren, and the colours follow him at once.
    reasons, res = _refused(script, 2)
    assert "it is R" in reasons["Lightning Bolt"] and res["size"]["commander"] == [MEREN]
    s = brew.state(conn, did)
    assert [c["name"] for c in s["commander"]] == [MEREN]
    b = s["batches"][-1]
    assert [(c["name"], c["zone"]) for c in b["add"]] == [(MEREN, "commander")]
    # The commander zone is struck like any pencilled card (5.3).
    brew.strike(conn, did, b["id"], _oid(conn, MEREN), "commander")
    assert brew.state(conn, did)["commander"] == []


def test_the_hundred_is_a_ceiling_with_the_commander_counted(conn, engine):
    did = _cmdr(conn)
    conn.execute("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
                 (did, _oid(conn, "Swamp"), "main", 98))
    conn.commit()
    script = Script("anthropic", [call("propose", add=[add("Forest", 2), add("Forest", 1)])],
                    [call("propose", add=[add("Llanowar Elves")],
                          remove=[{"card": "Swamp", "qty": 1, "zone": "main", "why": "room"}])],
                    [say("ok")])
    _turn(conn, did, "go", script)
    reasons, res = _refused(script, 1)
    assert "the deck would be 101 of 100" in reasons["Forest"] and res["size"]["deck"] == [99, 100]
    # A swap at 100 is one in, one out.
    reasons, res = _refused(script, 2)
    assert not reasons and res["size"]["deck"] == [100, 100]


def test_a_60_card_deck_has_no_command_zone(conn, engine):
    did = _new(conn)
    script = Script("anthropic", [call("propose", add=[add("Opt", zone="commander")])],
                    [say("ok")])
    _turn(conn, did, "go", script)
    reasons, _ = _refused(script)
    assert "Historic has no commander" in reasons["Opt"]


# --------------------------------------------------------------- M9

def test_an_over_budget_batch_is_pencilled_flagged_and_kept_as_a_risk(conn, engine):
    """M9's soft path: Grave Pact ($24.58 on the corpus) takes a $20 budget
    over. It is pencilled anyway; the result says so for the model to say
    once; keeping it records a risk on `bill` with the number."""
    did = _cmdr(conn, budget=20)
    script = Script("anthropic", [call("propose", add=[add("Grave Pact")])], [say("ok")])
    events = _turn(conn, did, "go", script)
    _, res = _refused(script)
    assert res["over"]["budget"]["budget"] == 20 and res["over"]["budget"]["bill"] > 20
    assert "OVER THE LIMIT" in res["note"] and not res["refused"]
    assert _qty(conn, did, "Grave Pact") == 1
    bill = next(i for i in brew.state(conn, did)["strip"] if i["key"] == "bill")
    assert bill["of"] == "$20" and bill["tone"] == "warn"
    plan = brew.turn_setup(conn, did, "keep it")          # keeping it
    [risk] = brew.state(conn, did)["risks"]
    assert risk["metric"] == "bill" and risk["worse_if"] == "higher" and risk["value"] > 20
    assert "over the $20 budget" in risk["note"]
    assert "KEPT cards past a limit" in plan["system"][1]["text"]
    # Kept again, it is not recorded twice.
    brew.turn_setup(conn, did, "and again")
    assert len(brew.state(conn, did)["risks"]) == 1
    assert next(e for e in events if "batch" in e)


def test_a_struck_over_budget_card_records_no_risk(conn, engine):
    did = _cmdr(conn, budget=20)
    _turn(conn, did, "go", Script("anthropic", [call("propose", add=[add("Grave Pact")])],
                                  [say("ok")]))
    b = brew.state(conn, did)["batches"][-1]
    brew.strike(conn, did, b["id"], _oid(conn, "Grave Pact"), "main")
    brew.turn_setup(conn, did, "fine")
    assert brew.state(conn, did)["risks"] == []


def test_a_game_changer_above_the_target_bracket_is_flagged(conn, engine):
    did = _cmdr(conn, bracket=2)
    script = Script("anthropic", [call("propose", add=[add("Demonic Tutor")])], [say("ok")])
    _turn(conn, did, "go", script)
    _, res = _refused(script)
    assert res["over"]["bracket"]["target"] == 2 and res["over"]["bracket"]["detected"] == "3"
    assert _qty(conn, did, "Demonic Tutor") == 1


def test_the_hard_path_refuses_instead(conn, engine):
    """The hook E2 switches on in a fill turn: `plan["limits"] = "hard"`."""
    pending = {"add": [], "remove": [], "refused": []}
    plan = brew.turn_setup(conn, _cmdr(conn, budget=20), "build the rest")
    plan["limits"] = "hard"
    out = brew._check_propose(conn, plan, pending, {"add": [add("Grave Pact"), add("Forest")]})
    # M9's hard path, refined by lane E2 (2026-11-05): the DEAREST cards are
    # refused until the bill is back inside, not the whole batch -- as the
    # bracket path refuses only the cards that lift it -- so a 99-card fill
    # redoes the two cards that broke the budget, not all 99.
    assert [e["name"] for e in out["add"]] == ["Forest"]
    assert [r["card"] for r in out["refused"]] == ["Grave Pact"]
    assert "over the $20 budget" in out["refused"][0]["reason"]
    # Inside Build's 5% tolerance it stands: the bill 3% over its budget.
    bill = brew.bill_usd(conn, [{"oracle_id": _oid(conn, n), "zone": "main", "quantity": 1}
                                for n in (MEREN, "Grave Pact")])
    plan["budget"] = round(bill / 1.03, 2)
    assert brew._check_propose(conn, plan, pending, {"add": [add("Grave Pact")]})["add"]
    plan = brew.turn_setup(conn, _cmdr(conn, bracket=2), "build the rest")
    plan["limits"] = "hard"
    out = brew._check_propose(conn, plan, pending, {"add": [add("Demonic Tutor"), add("Forest")]})
    assert [e["name"] for e in out["add"]] == ["Forest"]
    assert "above the target 2" in out["refused"][0]["reason"]
    assert "over" not in out


# --------------------------------------------------------- the strip, the bill

def _keys(s):
    return [i["key"] for i in s["strip"]]


def test_the_strip_is_picked_per_frame(conn, engine):
    cmdr = brew.state(conn, _cmdr(conn))
    assert _keys(cmdr) == ["count", "lands", "waiting", "bill", "bracket"]
    hist = brew.state(conn, _new(conn, bo=1))
    assert _keys(hist) == ["count", "lands", "wincons", "side", "wildcards"]
    assert next(i for i in hist["strip"] if i["key"] == "side")["label"] == "wishboard"
    modern = brew.state(conn, _new(conn, fmt="modern"))
    assert _keys(modern)[-1] == "bill" and modern["frame"] == "constructed"
    for s in (cmdr, hist, modern):
        for i in s["strip"]:
            assert set(i) == _ts_fields("BrewStripItem") and isinstance(i["value"], str)


def test_brawl_pays_in_wildcards(conn, engine):
    did = _new(conn, {"kind": "commander", "text": "", "card": "The Theorist, Jace Beleren"},
               fmt="brawl")
    s = brew.state(conn, did)
    assert s["wildcards"] is not None and s["price"] is None
    assert _keys(s) == ["count", "lands", "waiting", "wildcards", "bracket"]


def test_commander_state_and_listing_match_the_contract(conn, engine):
    did = _cmdr(conn, budget=50)
    s = brew.state(conn, did)
    assert set(s) == _ts_fields("BrewState")
    assert set(s["commander"][0]) == _ts_fields("BrewCommander")
    [row] = [x for x in brew.listing(conn) if x["deck_id"] == did]
    assert set(row) == _ts_fields("BrewSummary")
    assert (row["frame"], row["bo"], row["count"], row["size"]) == ("commander", None, 1, 100)
    json.dumps(s)


def test_win_cons_read_later_in_commander(conn, engine):
    s = brew.state(conn, _cmdr(conn))
    assert set(s["wincons"]["p_by_turn"]) == {"6", "8", "10"}
    assert set(brew.state(conn, _new(conn))["wincons"]["p_by_turn"]) == {"4", "6", "8"}


# ------------------------------------------------------------ the prompt

def test_the_60_card_preamble_is_the_split_composed():
    """CORE + CONSTRUCTED, in the old order: every rule the 60-card tests pin
    is still in it, and the Commander preamble carries none of the duel's."""
    assert brew.preamble("historic") == brew.BREW_PREAMBLE == brew.preamble("modern")
    c = " ".join(brew.BREW_PREAMBLE_COMMANDER.split())
    for rule in ("you PROPOSE, the engine MEASURES, the player DECIDES",
                 "Propose in BATCHES", "make the case ONCE", "No flattery",
                 "`commander` zone", "colour identity", "exactly 100",
                 "turns 6, 8 and 10", "Brackets.", "The budget.", "Build the rest",
                 "multiplayer pod"):
        assert rule in c, rule
    for duel in ("Best-of-one has NO sideboarding", "WISHBOARD", "add_to_field",
                 "propose_field_edit", "full sixty", "turns 4, 6 and 8"):
        assert duel not in c, duel


def test_a_commander_turn_sends_its_frame(conn, engine):
    plan = brew.turn_setup(conn, _cmdr(conn, bracket=2), "go")
    cached, ctx = plan["system"][0]["text"], plan["system"][1]["text"]
    assert cached.startswith(brew.BREW_PREAMBLE_COMMANDER)
    assert "DECK RULES for Commander:" in cached and "BRACKETS (WotC's" in cached
    assert "best-of" not in cached.split("DECK RULES", 1)[1].split("\n", 1)[0]
    for want in ("exactly 100 cards with the commander", "BRACKET: target 2",
                 "BUDGET: none set", "THE DRAFT: 1 of 100 with the commander",
                 f"1x {MEREN}", "(commander)", "turn 6 "):
        assert want in ctx, want
    assert (plan["frame"], plan["identity"], plan["target"], plan["limits"]) == \
        ("commander", "BG", 2, "soft")


# ------------------------------------------------------- tools, by frame

def test_search_keeps_to_the_identity_and_reach_to_the_job(conn, monkeypatch):
    from decksmith import reach
    seen = {}
    monkeypatch.setattr(reach, "search", lambda c, f, colours, **kw:
                        seen.setdefault("colours", colours) and {"cards": []})
    ctx = tools.Ctx(conn=conn, deck_id=1, fmt="commander", identity="BG", commander=True)
    out = tools.call(ctx, "search", {"colours": "BRG"})
    assert seen["colours"] == "BG" and "R is outside it" in out["identity_note"]
    monkeypatch.setattr(reach, "reach", lambda c, f, card: {
        "like_it": [{"name": "x"}], "played_by": [{"archetype": "y"}], "open": [{"c": 1}],
        "notes": ["no Commander field is held yet"]})
    r = tools.call(ctx, "reach", {"card": MEREN})
    assert r["played_by"] == [] and r["open"] == [] and r["like_it"]
    assert any("no field" in n for n in r["notes"])


# ------------------------------------------------------- atomic batch

def test_a_batch_that_fails_halfway_writes_nothing(conn, engine, monkeypatch):
    from decksmith import edit as E
    did = _cmdr(conn)
    real, n = E.add_card, {"calls": 0}

    def flaky(*a, **kw):
        n["calls"] += 1
        if n["calls"] == 3:
            raise RuntimeError("disk on fire")
        return real(*a, **kw)
    monkeypatch.setattr(E, "add_card", flaky)
    script = Script("anthropic", [call("propose", add=[
        add("Llanowar Elves"), add("Sol Ring"), add("Cultivate"), add("Rampant Growth")])],
        [say("ok")])
    with pytest.raises(RuntimeError):
        _turn(conn, did, "go", script)
    fresh = db.connect()
    try:
        held = fresh.execute("SELECT COUNT(*) FROM deck_card WHERE deck_id=? AND zone='main'",
                             (did,)).fetchone()[0]
        batches = fresh.execute("SELECT COUNT(*) FROM brew_batch WHERE deck_id=?",
                                (did,)).fetchone()[0]
    finally:
        fresh.close()
    assert held == 0 and batches == 0


# --------------------------------------------------------- Ask's handoff

HANDOFF = {"summary": "4 turns about the mana",
           "agreed": {"add": [{"name": "Arcane Signet", "qty": 1}],
                      "remove": [{"name": "Swamp", "qty": 1}]},
           "said": ["keep 37 lands"], "readings": ["six five-drops are the problem"]}


def _ask(n=10):
    return {"transcript": [{"role": "user" if i % 2 == 0 else "assistant",
                            "content": f"turn {i}"} for i in range(n)],
            "handoff": HANDOFF}


def test_create_from_ask_stores_the_handoff_and_the_first_turn_proposes_it(conn, engine):
    did = _cmdr(conn, from_ask=_ask())
    [m] = brew.state(conn, did)["messages"]
    assert m["role"] == "ask" and m["text"] == "4 turns about the mana"
    assert m["handoff"]["agreed"]["add"] == [{"name": "Arcane Signet", "qty": 1}]
    assert [t["content"] for t in m["ask_transcript"]] == [f"turn {i}" for i in range(2, 10)]
    assert set(m) == _ts_fields("BrewMessage")
    ctx = brew.turn_setup(conn, did, "Brew these changes")["system"][1]["text"]
    for want in ("FROM ASK", "agreed: add 1 Arcane Signet; take out 1 Swamp",
                 "the player said: keep 37 lands", "Ask's readings: six five-drops",
                 "player: turn 2", "FIRST TURN AFTER THE HANDOFF"):
        assert want in ctx, want
    _turn(conn, did, "Brew these changes", Script("anthropic", [say("Done.")]))
    later = brew.turn_setup(conn, did, "next")
    assert "FROM ASK" in later["system"][1]["text"]
    assert "FIRST TURN AFTER" not in later["system"][1]["text"]
    assert all(h["role"] in ("user", "assistant") for h in later["history"])


def test_a_handoff_continues_the_open_brew_of_that_deck(conn, engine):
    did, src = _of_a_deck(conn)
    again = brew.create(conn, {"kind": "list", "text": "", "deck_id": src}, "commander",
                        from_ask=_ask(2))
    assert again == did
    assert [m["role"] for m in brew.state(conn, did)["messages"]] == ["ask"]
    # Ask on the brew itself hands off to the brew.
    assert brew.create(conn, {"kind": "list", "text": "", "deck_id": did}, "commander",
                       from_ask=_ask(2)) == did
    with pytest.raises(ValueError, match="from_ask"):
        brew.create(conn, {"kind": "list", "text": "", "deck_id": src}, "commander",
                    from_ask={"transcript": []})


# --------------------------------------------------------------- update

def test_patch_takes_budget_bracket_and_prefer_owned_and_refuses_bo(conn, engine):
    did = _cmdr(conn)
    brew.update(conn, did, budget=75, bracket=3, prefer_owned=True)
    s = brew.state(conn, did)
    assert (s["budget"], s["bracket"]["target"], s["prefer_owned"]) == (75, 3, True)
    brew.update(conn, did, budget=None, bracket=None)
    s = brew.state(conn, did)
    assert s["budget"] is None and s["bracket"]["target"] is None
    with pytest.raises(ValueError, match="no best-of"):
        brew.update(conn, did, bo=3)
    with pytest.raises(ValueError, match="bracket"):
        brew.update(conn, _new(conn), bracket=2)


# ------------------------------------------------------------ the reader

READS = [
    # (text, format, frame, bo, commander, budget, sure)
    ("Meren for the pod about $100", "commander", "commander", None, MEREN, 100, True),
    ("Meren for the pod, sacrifice loops, about $100", "commander", "commander", None, MEREN,
     100, True),
    ("Izzet prowess historic bo1", "historic", "constructed", 1, None, None, True),
    ("build around The Theorist", None, None, None, None, None, False),
    ("modern burn under $200", "modern", "constructed", None, None, 200, True),
    ("a Jace control deck for my playgroup", "commander", "commander", None, None, None, True),
    # The lead, 2026-11-05 (lane E2): a short name that fits more than one
    # legal commander is not guessed. E1 read these two as the lowest
    # `edhrec_rank`, which ranks a card across all decks, not as a commander.
    # The format stays sure; only the commander is left open, in
    # `commander_options` (test_brew_merge_e2.py pins the choices).
    ("Atraxa superfriends", "commander", "commander", None, None, None, True),
    ("an EDH deck with Korvold, 150 bucks", "commander", "commander", None, None, 150, True),
    ("cEDH Thrasios", "commander", "commander", None, "Thrasios, Triton Hero", None, True),
    ("historic brawl with Light-Paws", "brawl", "commander", None,
     "Light-Paws, Emperor's Voice", None, True),
    ("brawl deck around The Theorist", "brawl", "commander", None,
     "The Theorist, Jace Beleren", None, True),
    ("standard aggro, best of three", "standard", "constructed", 3, None, None, True),
    ("pioneer mono green best-of-one", "pioneer", "constructed", 1, None, None, True),
    ("pauper affinity", "pauper", "constructed", None, None, None, True),
    ("legacy reanimator on a budget of 300", "legacy", "constructed", None, None, 300, True),
    ("vintage cube", "vintage", "constructed", None, None, None, True),
    ("something for the ladder", None, None, 1, None, None, False),
    ("timeless control", None, "constructed", None, None, None, False),
    ("alchemy or historic, not sure", None, "constructed", None, None, None, False),
    ("modern or pioneer burn", None, "constructed", None, None, None, False),
    ("meren of clan nel toth", "commander", "commander", None, MEREN, None, True),
    ("I hope to build something cheap", None, None, None, None, None, False),
    ("Hope of Ghirapur for edh", "commander", "commander", None, "Hope of Ghirapur", None, True),
    ("Ragavan in modern", "modern", "constructed", None, None, None, True),
    ("a deck that punishes people for drawing cards", None, None, None, None, None, False),
    ("commander deck, $1.5k", "commander", "commander", None, None, 1500, True),
    ("a Jace deck", None, None, None, None, None, False),
    ("Bo3 Historic Azorius", "historic", "constructed", 3, None, None, True),
    ("Historic Brawl", "brawl", "commander", None, None, None, True),
    ("multiplayer zombies under 75 dollars", "commander", "commander", None, None, 75, True),
]


@pytest.mark.parametrize("text,fmt,frame,bo,lead,budget,sure", READS)
def test_the_box_reads_as(conn, text, fmt, frame, bo, lead, budget, sure):
    r = brew.read_intent(conn, text)
    assert set(r) == _ts_fields("BrewReads")
    assert (r["format"], r["frame"], r["bo"], (r["commander"] or {}).get("name"),
            r["budget"], r["sure"]) == (fmt, frame, bo, lead, budget, sure), r


def test_the_reader_says_what_it_read_in_order(conn):
    r = brew.read_intent(conn, "Meren for the pod about $100")
    assert r["said"] == ["Meren", "for the pod", "$100"]
    assert r["commander"] == {"name": MEREN, "identity": ["B", "G"]}
    assert len(READS) >= 25


def test_every_opener_reads_back_as_what_it_says(conn):
    """M5's three starters: each one, typed into the box, reads as sure."""
    out = brew.openers(conn)
    assert len(out) == 3 and "Commander" in out[0]
    for text in out:
        assert brew.read_intent(conn, text)["sure"], text


def test_a_start_from_a_commander_deck_sets_the_colours_for_the_turn(conn, engine):
    """`search` keeps to the identity of a commander the turn STARTED from,
    before anything is written -- not the empty draft the turn found."""
    src = _meren_deck(conn)
    did = _new(conn, {"kind": "idea", "text": "my Meren deck, but meaner"}, fmt="commander")
    script = Script("anthropic", [call_args("start_from", {"deck_id": src})],
                    [call("search", colours="BRG", roles=["ramp"])], [say("ok")])
    _turn(conn, did, "my Meren deck", script)
    started = script.seen[1]["messages"][-1]["result"]
    assert started["ok"] and started["commander"] == [MEREN]
    found = script.seen[2]["messages"][-1]["result"]
    assert "R is outside it" in found["identity_note"]
