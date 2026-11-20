"""Brew's model loop (plans/brew.md): create, state, strike and reopen, and the
turn -- reads as the model asks, writes once at the end, the whole turn
retried down the chain, overruled risks re-raised on evidence.

The model is a SCRIPT here (`Script`, a fake provider speaking the neutral
`tool_events` seam), so every test is offline and free. The engine modules
being written in parallel -- measure, wildcards, versions, reach -- are
replaced with small fakes, so these tests pin the LOOP and not their numbers;
their own suites pin those.
"""
import copy
import json
import sqlite3
import threading

import pytest

from decksmith import advisor, brew, db, tools

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

THEORIST = "The Theorist, Jace Beleren"


# ------------------------------------------------------------- the fakes

class Script:
    """A provider whose model is a list of steps, one per model call. A step
    is a list of neutral events, or a function of the messages it was sent
    that returns one. "DIE" raises mid-step, as a provider failing would."""

    tool_dialect = "anthropic"

    def __init__(self, name, *steps):
        self.name, self.steps = name, list(steps)
        self.usage: list[dict] = []
        self.seen: list[dict] = []

    def tool_events(self, system, messages, tools_, max_tokens):
        i = len(self.seen)
        self.seen.append({"system": copy.deepcopy(system),
                          "messages": copy.deepcopy(messages)})
        self.usage.append(advisor.usage_row(self.name, "scripted", 10, 5))
        step = self.steps[min(i, len(self.steps) - 1)]
        if callable(step):
            step = step(messages)
        called = False
        for ev in step:
            if ev == "DIE":
                raise RuntimeError(f"{self.name} died")
            called = called or ev["type"] == "tool_call"
            yield ev
        yield {"type": "stop", "reason": "tool_use" if called else "end_turn"}


_ids = iter(range(1, 10_000))


def call(name, **args):
    return {"type": "tool_call", "id": f"toolu_{next(_ids)}", "name": name, "input": args}


def call_args(name, args):
    """`call` for a tool whose arguments include `name` (start_from, add_to_field)."""
    return {"type": "tool_call", "id": f"toolu_{next(_ids)}", "name": name, "input": args}


def say(text):
    return {"type": "text", "text": text}


def think(text):
    return {"type": "thinking", "text": text}


def add(card, qty=1, zone="main", package="Card flow", kind="cardflow", why="digs"):
    return {"card": card, "qty": qty, "zone": zone, "package": package,
            "kind": kind, "why": why}


class Engine:
    """Stand-ins for the parallel packages' modules. `sources_u` is what the
    fake `measure` reports, so a test can move a risk's number."""

    def __init__(self):
        self.sources_u = 15
        self.reach_calls: list[dict] = []
        self.saved: list[tuple] = []
        self.audited: list[int] = []


@pytest.fixture
def engine(monkeypatch):
    from decksmith import audit, measure, versions, wildcards
    e = Engine()

    def fake_measure(conn, deck_id):
        main = conn.execute("SELECT COALESCE(SUM(quantity),0) FROM deck_card "
                            "WHERE deck_id=? AND zone='main'", (deck_id,)).fetchone()[0]
        return {"size": {"main": main, "side": 0, "target": 60},
                "sources": {"U": e.sources_u}, "findings": []}

    def fake_metric(result, path):
        cur = result
        for part in path.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return None
            cur = cur[part]
        return cur if isinstance(cur, (int, float)) else None

    def fake_reach(ctx, card):
        e.reach_calls.append({"card": card, "conn": ctx.conn,
                              "thread": threading.get_ident()})
        return {"card": card, "like_it": [{"name": "Memory Deluge"}],
                "played_by": [{"archetype": "Azorius Control", "share": 0.034,
                               "castable": 0.92}],
                "open": [{"colours": "WUB", "why": "nobody plays it"}],
                "reliable": False, "population": 109}

    monkeypatch.setattr(measure, "measure", fake_measure)
    monkeypatch.setattr(measure, "metric", fake_metric)
    monkeypatch.setattr(wildcards, "deck_cost",
                        lambda conn, did: {"mythic": 1, "rare": 0, "uncommon": 0,
                                           "common": 3, "unknown": 0})
    monkeypatch.setattr(versions, "save",
                        lambda conn, did, reason, label=None: e.saved.append(
                            (did, reason, label)) or len(e.saved))
    monkeypatch.setattr(audit, "audit", lambda conn, did: [])
    monkeypatch.setattr(audit, "persist", lambda conn, did, rows: e.audited.append(did))
    old = tools.TOOLS["reach"]
    monkeypatch.setitem(tools.TOOLS, "reach",
                        tools.Tool("reach", old.description, old.params, fn=fake_reach))
    return e


_MADE: list[int] = []        # decks a test created; the fixture deletes them


@pytest.fixture
def conn():
    c = db.connect()
    yield c
    for did in _MADE:
        # brew, brew_turn, brew_batch, deck_card_note and brew_risk all
        # cascade from deck; finding does too, but say it.
        c.execute("DELETE FROM finding WHERE deck_id=?", (did,))
        c.execute("DELETE FROM deck WHERE id=?", (did,))
    c.commit()
    c.close()
    _MADE.clear()


def _new(conn, seed=None, fmt="historic", **kw) -> int:
    did = brew.create(conn, seed or {"kind": "idea", "text": "punish people for drawing"},
                      fmt, **kw)
    _MADE.append(did)
    return did


def _turn(conn, did, message, provider):
    """setup on this connection, the stream on its own -- as the route will."""
    plan = brew.turn_setup(conn, did, message)
    return list(brew.turn_events(plan, provider, db.connect))


def _qty(conn, did, name, zone="main"):
    r = conn.execute("""SELECT dc.quantity FROM deck_card dc JOIN card c USING(oracle_id)
                         WHERE dc.deck_id=? AND c.name=? AND dc.zone=?""",
                     (did, name, zone)).fetchone()
    return r[0] if r else 0


def _oid(conn, name):
    return conn.execute("SELECT oracle_id FROM card WHERE name=?", (name,)).fetchone()[0]


# --------------------------------------------------------------- create

def test_a_card_seed_makes_a_real_deck_with_the_card_pencilled_in(conn, engine):
    did = _new(conn, {"kind": "card", "text": "I just opened Theorist",
                      "card": "the theorist, jace beleren"})
    d = conn.execute("SELECT name, format, source FROM deck WHERE id=?", (did,)).fetchone()
    assert d["name"].startswith(THEORIST) and d["format"] == "historic"
    assert d["source"] == "brew"
    s = brew.state(conn, did)
    assert (s["bo"], s["effort"], s["status"]) == (3, "high", "draft")
    assert s["seed"]["card"] == THEORIST
    assert s["thesis"]["job"]["card"] == THEORIST and s["thesis"]["job"]["mine"] is None
    [batch] = s["batches"]
    assert batch["status"] == "pencilled" and batch["add"][0]["name"] == THEORIST
    [pkg] = s["packages"]
    assert pkg["cards"][0]["pencilled"] and pkg["cards"][0]["qty"] == 1
    assert s["guide"]["main"] == 1 and s["guide"]["size"] == 60
    assert s["guide"]["sideboard"] == 15 and s["guide"]["thesis"] is False
    # Arena pays in wildcards, not dollars (D16)
    assert s["wildcards"]["mythic"] == 1 and s["price"] is None


def test_create_refuses_what_brew_does_not_build(conn, engine):
    # brew-merge M1 (2026-11-05): Brew builds Commander too, so the refusal of
    # a Commander format that stood first here is gone; what a Commander
    # create refuses is pinned in tests/test_brew_merge_e1.py.
    with pytest.raises(ValueError, match="unknown format"):
        brew.create(conn, {"kind": "idea", "text": "x"}, "pinochle")
    with pytest.raises(ValueError, match="no card called"):
        brew.create(conn, {"kind": "card", "text": "", "card": "Not A Real Card Name"},
                    "historic")
    with pytest.raises(ValueError):
        brew.create(conn, {"kind": "vibes", "text": "x"}, "historic")
    with pytest.raises(ValueError, match="bo"):
        brew.create(conn, {"kind": "idea", "text": "x"}, "historic", bo=2)
    with pytest.raises(ValueError, match="effort"):
        brew.create(conn, {"kind": "idea", "text": "x"}, "historic", effort="max")


def test_a_list_seed_copies_the_deck_in_kept_not_pencilled(conn, engine):
    src = conn.execute("SELECT id, name FROM deck WHERE format='modern' LIMIT 1").fetchone()
    if not src:
        pytest.skip("no modern deck in the fixture database")
    did = _new(conn, {"kind": "list", "text": "", "deck_id": src["id"]}, fmt="modern")
    s = brew.state(conn, did)
    assert s["deck"]["name"] == f"{src['name']} (brew)"
    assert s["batches"] == []
    assert [p["name"] for p in s["packages"]] == [brew.UNSORTED]
    have = conn.execute("""SELECT SUM(quantity) FROM deck_card WHERE deck_id=?
                            AND zone IN ('main','side')""", (src["id"],)).fetchone()[0]
    assert s["guide"]["main"] + s["guide"]["side"] == have
    assert not any(c["pencilled"] for p in s["packages"] for c in p["cards"])


def test_a_pasted_list_keeps_the_names_it_could_not_read(conn, engine):
    did = _new(conn, {"kind": "list", "text": "4 Opt\n2 Notacard Atall\n20 Island"})
    s = brew.state(conn, did)
    assert s["seed"]["unresolved"] == ["Notacard Atall"]
    assert s["guide"]["main"] == 24 and s["guide"]["lands"] == 20
    assert "Notacard Atall" in brew.turn_setup(conn, did, "go")["system"][1]["text"]


def test_two_brews_of_one_card_do_not_share_a_name(conn, engine):
    a = _new(conn, {"kind": "card", "text": "", "card": THEORIST})
    b = _new(conn, {"kind": "card", "text": "", "card": THEORIST})
    names = [conn.execute("SELECT name FROM deck WHERE id=?", (i,)).fetchone()[0]
             for i in (a, b)]
    assert names[0] != names[1]
    listed = [x["deck_id"] for x in brew.listing(conn)]
    assert a in listed and b in listed


def test_update_checks_its_fields_and_the_person_writes_their_own_reading(conn, engine):
    did = _new(conn, {"kind": "card", "text": "", "card": THEORIST})
    brew.update(conn, did, bo=1, effort="medium",
                thesis={"intent": "control", "job": {"mine": "a card-draw engine"}})
    s = brew.state(conn, did)
    assert (s["bo"], s["effort"]) == (1, "medium")
    assert s["thesis"]["job"] == {"card": THEORIST, "engine": None, "model": None,
                                  "mine": "a card-draw engine"}
    assert s["guide"]["sideboard"] == 7                  # Bo1: a wishboard (D53)
    for bad in ({"bo": 2}, {"effort": "max"}, {"status": "lost"}, {"name": "x"}):
        with pytest.raises(ValueError):
            brew.update(conn, did, **bad)
    with pytest.raises(LookupError):
        brew.state(conn, 987654321)


# ------------------------------------------------------------- the turn

def test_reads_run_as_asked_and_writes_wait_for_the_end_of_the_turn(conn, engine):
    did = _new(conn, {"kind": "card", "text": "", "card": THEORIST})

    def check_nothing_written_yet(messages):
        # Mid-turn, after propose was ANSWERED: the result says what will be
        # pencilled, and the deck has not been touched.
        result = next(m["result"] for m in messages
                      if m.get("role") == "tool" and m["name"] == "propose")
        assert [c["card"] for c in result["pencilled"]] == ["Opt"]
        probe = db.connect()
        assert _qty(probe, did, "Opt") == 0
        probe.close()
        return [say("Opt is in. The engine sees an open Esper slot.")]

    script = Script("anthropic",
                    [think("weighing blue cantrips"), say("Looking it up. "),
                     call("reach", card=THEORIST),
                     call("propose", add=[add("Opt", 4)]),
                     call("thesis", intent="Esper control", job_model="a draw engine")],
                    check_nothing_written_yet)
    events = _turn(conn, did, "Build around Theorist", script)

    tool_lines = [e for e in events if "tool" in e]
    assert tool_lines[0] == {"tool": "reach",
                             "summary": f"looking up reach for {THEORIST}"}
    assert tool_lines[1]["summary"] == "pencilling in 4 cards"
    assert _qty(conn, did, "Opt") == 4
    batch = next(e["batch"] for e in events if "batch" in e)
    assert batch["status"] == "pencilled" and batch["add"][0]["qty"] == 4
    thesis = next(e["thesis"] for e in events if "thesis" in e)
    assert thesis["intent"] == "Esper control"
    assert thesis["job"]["model"] == "a draw engine"
    # D14: reach on the seed card files the engine's reading of its job
    assert "Azorius Control" in thesis["job"]["engine"]
    assert "thin field" in thesis["job"]["engine"]
    assert events[-1] == {"done": True}
    # Reasoning never rides on `delta` (guardrail 9).
    deltas = "".join(e.get("delta", "") for e in events)
    assert "weighing" not in deltas and "Looking it up." in deltas
    assert any(e.get("thinking") == "weighing blue cantrips" for e in events)
    assert engine.audited == [did]                  # the deck page is not left stale
    # The seed batch was KEPT by the message (D11); this turn's is pencilled.
    s = brew.state(conn, did)
    assert [b["status"] for b in s["batches"]] == ["kept", "pencilled"]
    opt = next(c for p in s["packages"] for c in p["cards"] if c["name"] == "Opt")
    assert opt["pencilled"] and opt["why"] == "digs" and opt["package"] == "Card flow"


def test_the_turn_runs_on_its_own_connection_on_the_streaming_thread(conn, engine):
    """Guardrail 10: setup reads on the request thread; the stream opens its
    own connection, so a lookup on the streaming thread never touches the
    request's. The plan carries no connection at all."""
    did = _new(conn, {"kind": "card", "text": "", "card": THEORIST})
    plan = brew.turn_setup(conn, did, "where can it live?")

    def no_conn(x):
        if isinstance(x, sqlite3.Connection):
            return False
        if isinstance(x, dict):
            return all(no_conn(v) for v in x.values())
        if isinstance(x, list):
            return all(no_conn(v) for v in x)
        return True
    assert no_conn(plan)

    made: list = []

    def connect():
        c = db.connect()
        made.append(c)
        return c

    out: list = []
    worker = threading.Thread(target=lambda: out.extend(brew.turn_events(
        plan, Script("anthropic", [call("reach", card=THEORIST)], [say("ok")]), connect)))
    worker.start()
    worker.join(30)
    assert out and out[-1] == {"done": True}, out
    [r] = engine.reach_calls
    assert r["conn"] is made[0] and r["thread"] != threading.get_ident()


def test_a_mid_turn_failure_reruns_the_whole_turn_and_writes_once(conn, engine):
    """D10. The first provider proposes, talks, and dies on its next call:
    nothing it asked for was written, the page is told to drop what it
    showed, and the second provider's turn is the one that lands -- once."""
    did = _new(conn)
    dying = Script("anthropic",
                   [say("Pencilling the core. "), call("propose", add=[add("Opt", 4)])],
                   ["DIE"])
    ok = Script("groq", [call("propose", add=[add("Opt", 4)])], [say("Done.")])
    chain = advisor.FallbackProvider([dying, ok])
    events = _turn(conn, did, "start the core", chain)

    assert {"stage": "retry", "provider": "groq"} in events
    retry = events.index({"stage": "retry", "provider": "groq"})
    assert any(e.get("delta") == "Pencilling the core. " for e in events[:retry])
    assert sum(1 for e in events if "batch" in e) == 1
    assert _qty(conn, did, "Opt") == 4                     # not 8
    assert conn.execute("SELECT COUNT(*) FROM brew_batch WHERE deck_id=?",
                        (did,)).fetchone()[0] == 1
    said = " ".join(r[0] for r in conn.execute(
        "SELECT content FROM brew_turn WHERE deck_id=?", (did,)))
    assert "Pencilling the core" not in said and "Done." in said
    # both providers' calls are on the chain's usage, the failed one too
    assert {u["provider"] for u in chain.usage} == {"anthropic", "groq"}


def test_a_turn_no_provider_can_finish_raises_with_every_reason(conn, engine):
    did = _new(conn)
    chain = advisor.FallbackProvider([Script("anthropic", ["DIE"]), Script("groq", ["DIE"])])
    plan = brew.turn_setup(conn, did, "hello")
    with pytest.raises(RuntimeError) as e:
        list(brew.turn_events(plan, chain, db.connect))
    assert "anthropic: anthropic died" in str(e.value) and "groq: groq died" in str(e.value)
    assert conn.execute("SELECT COUNT(*) FROM brew_turn WHERE deck_id=?",
                        (did,)).fetchone()[0] == 0


def test_the_engine_refuses_what_it_should_and_the_model_hears_why(conn, engine):
    banned = conn.execute(
        """SELECT c.name FROM legality l JOIN card c USING(oracle_id)
            WHERE l.format='historic' AND l.status='banned'
              AND c.type_line NOT LIKE '%Land%' ORDER BY c.name LIMIT 1""").fetchone()[0]
    did = _new(conn, bo=1)
    script = Script("anthropic",
                    [call("propose", add=[add("Opt", 4), add("Consider", 5),
                                          add("Not A Real Card Name"), add(banned, 2),
                                          add("Counterspell", 8, zone="side")])],
                    [say("Fixed.")])
    events = _turn(conn, did, "go", script)
    answered = script.seen[1]["messages"][-1]["result"]
    reasons = {r["card"]: r["reason"] for r in answered["refused"]}
    assert "Consider" in reasons and "allows 4" in reasons["Consider"]
    assert "no card by that name" in reasons["Not A Real Card Name"]
    assert "banned" in reasons[banned]
    # D53: Bo1's sideboard is a wishboard, capped at 7.
    assert reasons["Counterspell"].startswith("a best-of-one wishboard holds 7")
    batch = next(e["batch"] for e in events if "batch" in e)
    assert [c["name"] for c in batch["add"]] == ["Opt"]
    assert {r["card"] for r in batch["refused"]} == set(reasons)
    assert _qty(conn, did, "Consider") == 0 and _qty(conn, did, banned) == 0


def test_strike_reopen_and_the_next_message_keeping_the_rest(conn, engine):
    did = _new(conn, {"kind": "list", "text": "2 Opt\n10 Island"})
    conn.execute("""INSERT INTO deck_card_note (deck_id, oracle_id, zone, package, kind, why)
                    VALUES (?,?,?,?,?,?)""",
                 (did, _oid(conn, "Island"), "main", "Mana", "mana", "blue"))
    conn.commit()
    _turn(conn, did, "go", Script("anthropic", [call("propose",
        add=[add("Opt", 2, package="Cantrips", why="smooths draws"),
             add("Consider", 3)],
        remove=[{"card": "Island", "qty": 2, "zone": "main", "why": "too many"}])],
        [say("Pencilled.")]))
    bid = conn.execute("SELECT MAX(id) FROM brew_batch WHERE deck_id=?", (did,)).fetchone()[0]
    opt, island = _oid(conn, "Opt"), _oid(conn, "Island")
    assert (_qty(conn, did, "Opt"), _qty(conn, did, "Island")) == (4, 8)

    # Strike the ADD: the two new copies go, the two kept ones stay, filed as before.
    brew.strike(conn, did, bid, opt, "main")
    assert _qty(conn, did, "Opt") == 2
    assert brew._note(conn, did, opt, "main") is None          # it had no note before
    # Strike again: back in, filed as the batch filed it.
    brew.strike(conn, did, bid, opt, "main")
    assert _qty(conn, did, "Opt") == 4
    assert brew._note(conn, did, opt, "main")["package"] == "Cantrips"
    # Strike the REMOVE: the Islands come back with their old note.
    brew.strike(conn, did, bid, island, "main")
    assert _qty(conn, did, "Island") == 10
    assert brew._note(conn, did, island, "main")["why"] == "blue"
    s = brew.state(conn, did)
    assert s["batches"][-1]["struck"] == [{"oracle_id": island, "zone": "main"}]

    # The next message keeps the batch, tells the model what was struck...
    plan = brew.turn_setup(conn, did, "looks good")
    ctx = plan["system"][1]["text"]
    # ...by the number the page shows (batch 1 of this build), never the
    # database id: Chris's "Striking batch 13" met a model reading DB ids.
    assert "Batch 1 was pencilled in; this message keeps it, except what they " \
           "struck: -2 Island" in ctx
    assert f"#{bid}" not in ctx
    assert brew.state(conn, did)["batches"][-1]["status"] == "kept"
    with pytest.raises(ValueError, match="reopen"):
        brew.strike(conn, did, bid, opt, "main")

    # ...and a kept batch can be reopened, struck, and the model hears of it.
    brew.reopen(conn, did, bid)
    assert brew.state(conn, did)["batches"][-1]["status"] == "reopened"
    brew.strike(conn, did, bid, _oid(conn, "Consider"), "main")
    assert _qty(conn, did, "Consider") == 0
    ctx = brew.turn_setup(conn, did, "one more change")["system"][1]["text"]
    assert "The player REOPENED batch 1" in ctx and "+3 Consider" in ctx
    brew.reopen(conn, did, bid)
    with pytest.raises(ValueError, match="not in batch"):
        brew.strike(conn, did, bid, _oid(conn, "Plains"), "main")
    with pytest.raises(LookupError):
        brew.reopen(conn, did, 987654321)


def test_an_overruled_risk_comes_back_only_when_its_number_gets_worse(conn, engine):
    """D13. Recorded with the ENGINE's number, re-raised once when that number
    moves the wrong way, with both numbers in front of the model."""
    did = _new(conn)
    engine.sources_u = 15
    events = _turn(conn, did, "I'll keep 15 blue sources", Script("anthropic", [
        call("risk", note="UU on turn four is shaky", metric="sources.U", value=14,
             worse_if="lower")], [say("Noted.")]))
    risk = next(e["risk"] for e in events if "risk" in e)
    assert risk["value"] == 15 and risk["now"] == 15        # the engine's, not the 14
    assert risk["overruled_at"] and not risk["reraised_at"]

    engine.sources_u = 16                                   # better: nothing said
    plan = brew.turn_setup(conn, did, "add a land")
    assert plan["reraised"] == [] and "RE-RAISED" not in plan["system"][1]["text"]

    engine.sources_u = 13                                   # worse: raised again
    plan = brew.turn_setup(conn, did, "cut two islands")
    [again] = plan["reraised"]
    assert again["reraised_at"] and again["now"] == 13
    text = plan["system"][1]["text"]
    assert "RISK RE-RAISED: UU on turn four is shaky" in text
    assert "was 15 when" in text and "is 13 now" in text
    first = next(brew.turn_events(plan, Script("anthropic", [say("x")]), db.connect))
    assert first == {"risk": again}

    plan = brew.turn_setup(conn, did, "and again")          # once, not every turn
    assert plan["reraised"] == []


def test_a_risk_on_a_metric_the_engine_cannot_measure_is_sent_back(conn, engine):
    did = _new(conn)
    script = Script("anthropic", [call("risk", note="x", metric="vibes.U", value=1,
                                       worse_if="lower")], [say("ok")])
    events = _turn(conn, did, "go", script)
    assert "measure has no number" in script.seen[1]["messages"][-1]["result"]["error"]
    assert not any("risk" in e for e in events)


def test_the_model_writes_its_own_reading_never_the_persons(conn, engine):
    did = _new(conn, {"kind": "card", "text": "", "card": THEORIST})
    brew.update(conn, did, thesis={"job": {"mine": "the control finisher"}})
    script = Script("anthropic",
                    [call("thesis", job_model="card advantage", win_cons=["ultimate"]),
                     call("thesis", job={"mine": "overwritten"})], [say("ok")])
    events = _turn(conn, did, "go", script)
    assert "unknown thesis fields" in script.seen[1]["messages"][-1]["result"]["error"]
    thesis = next(e["thesis"] for e in events if "thesis" in e)
    assert thesis["job"]["mine"] == "the control finisher"
    assert thesis["job"]["model"] == "card advantage"
    # A bare sentence (the pre-2026-10-08 shape) is still understood.
    assert thesis["win_cons"] == [{"text": "ultimate", "cards": []}]


def test_a_checkpoint_saves_a_version_after_the_batch_lands(conn, engine, monkeypatch):
    """Asked for BEFORE the propose in the same turn, and still saved after
    it: the version is the deck the person is now looking at."""
    from decksmith import versions
    did = _new(conn)
    seen_qty: list[int] = []
    recorder = versions.save

    def save(c, d, reason, label=None):
        seen_qty.append(_qty(c, d, "Opt"))
        return recorder(c, d, reason, label)

    monkeypatch.setattr(versions, "save", save)
    _turn(conn, did, "settle the core", Script("anthropic", [
        call("checkpoint", label="core settled"), call("propose", add=[add("Opt", 4)])],
        [say("Saved.")]))
    assert engine.saved == [(did, "checkpoint", "core settled")] and seen_qty == [4]


def test_a_runaway_loop_is_capped_and_says_so(conn, engine):
    did = _new(conn)
    script = Script("anthropic", [call("propose", add=[add("Opt", 1)]),
                                  call("field")])
    events = _turn(conn, did, "go", script)
    assert len(script.seen) == brew.MAX_STEPS
    err = next(e["error"] for e in events if "error" in e)
    assert f"after {brew.MAX_STEPS} rounds" in err
    # what it proposed before it ran away still lands, before the error
    assert events.index(next(e for e in events if "batch" in e)) < \
        events.index(next(e for e in events if "error" in e))
    assert events[-1] == {"done": True}


def test_a_cut_off_answer_keeps_what_it_proposed_and_says_so(conn, engine):
    did = _new(conn)

    class Cut(Script):
        def tool_events(self, system, messages, tools_, max_tokens):
            if self.seen:
                self.seen.append({})
                yield say("Half an ans")
                yield {"type": "truncated", "text": ""}
                yield {"type": "stop", "reason": "max_tokens"}
                return
            yield from super().tool_events(system, messages, tools_, max_tokens)

    events = _turn(conn, did, "go", Cut("anthropic", [call("propose", add=[add("Opt", 2)])]))
    assert _qty(conn, did, "Opt") == 2
    assert "length limit" in next(e["error"] for e in events if "error" in e)


def test_the_transcript_shows_lookups_as_lines_and_the_model_gets_words_only(conn, engine):
    did = _new(conn, {"kind": "card", "text": "", "card": THEORIST})
    _turn(conn, did, "where does it live?", Script(
        "anthropic", [say("Checking."), call("reach", card=THEORIST),
                      call("propose", add=[add("Opt", 2)])], [say("Azorius, mostly.")]))
    msgs = brew.state(conn, did)["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    answer = msgs[1]
    assert answer["text"] == "Checking.\n\nAzorius, mostly."
    assert answer["tools"][0] == {"name": "reach",
                                  "summary": f"looking up reach for {THEORIST}"}
    assert "{" not in "".join(t["summary"] for t in answer["tools"])
    assert answer["batch_id"] == brew.state(conn, did)["batches"][-1]["id"]

    # The next turn's model sees the words, not last turn's lookups.
    plan = brew.turn_setup(conn, did, "and the mana?")
    assert plan["history"] == [{"role": "user", "text": "where does it live?"},
                               {"role": "assistant", "text": "Checking.\n\nAzorius, mostly."}]


def test_history_is_the_last_messages_starting_on_the_persons(conn, engine):
    did = _new(conn)
    for i in range(brew.HISTORY_TURNS):           # twice as many messages as kept
        conn.execute("INSERT INTO brew_turn (deck_id, at, role, content) VALUES (?,?,?,?)",
                     (did, "t", "user", f'{{"role": "user", "text": "q{i}"}}'))
        conn.execute("INSERT INTO brew_turn (deck_id, at, role, content) VALUES (?,?,?,?)",
                     (did, "t", "assistant",
                      f'{{"role": "assistant", "text": "a{i}", "tool_calls": []}}'))
    conn.commit()
    hist = brew.turn_setup(conn, did, "now")["history"]
    assert len(hist) == brew.HISTORY_TURNS and hist[0]["role"] == "user"
    assert hist[-1] == {"role": "assistant", "text": f"a{brew.HISTORY_TURNS - 1}"}


def test_the_state_block_is_the_long_term_memory(conn, engine):
    did = _new(conn, {"kind": "card", "text": "I just opened it", "card": THEORIST})
    brew.update(conn, did, thesis={"intent": "Esper control", "win_cons": ["Theorist"],
                                   "job": {"mine": "the finisher"}})
    plan = brew.turn_setup(conn, did, "next")
    system = plan["system"]
    assert system[0]["cache_control"] and "cache_control" not in system[1]
    assert system[0]["text"].startswith(brew.BREW_PREAMBLE)
    assert "DECK RULES for Historic, best-of-3" in system[0]["text"]
    ctx = system[1]["text"]
    for want in ("STARTED FROM (card): The Theorist", "intent: Esper control",
                 "the player's reading (it LEADS): the finisher",
                 f"1x {THEORIST}", "MEASURED NOW", "sources: U 15"):
        assert want in ctx, want
    assert plan["effort"] == "high" and plan["seed_oid"] == _oid(conn, THEORIST)


def test_the_preamble_carries_the_rules_of_the_build():
    p = " ".join(brew.BREW_PREAMBLE.split())       # wrapping is not content
    for rule in ("you PROPOSE, the engine MEASURES, the player DECIDES",   # D3
                 "guides, not gates",                                      # D5
                 "intent and how it wins",                                 # D5
                 "Propose in BATCHES",                                     # D11
                 "Never ask permission card by card",                      # D11
                 "make the case ONCE",                                     # D13
                 "The player's leads",                                     # D14
                 "Never guess a mana base",
                 "`mechanics.read` is false",
                 "Best-of-one has NO sideboarding",                        # D8
                 "WISHBOARD of up to 7",                                   # D53
                 "never present it as fact",
                 "No flattery"):
        assert rule in p, rule


# ------------------------------------------------- the contract with the page

def _ts_fields(name: str) -> set[str]:
    """The top-level field names of `export type <name>` in types.ts, read from
    the file itself: the page and this module were written by different hands
    against that file, and a field renamed on one side only is a page that
    silently draws nothing."""
    import re
    src = (db.ROOT / "webapp" / "src" / "lib" / "types.ts").read_text()
    head = re.search(rf"^export type {name} = (?:Base & )?\{{(.*)$", src, re.M)
    assert head, name
    if head.group(1).rstrip().endswith("}"):            # the one-line form
        body = head.group(1).rstrip()[:-1]
        return {f.split(":")[0].strip().rstrip("?") for f in body.split(";") if ":" in f}
    start = head.end()
    end = src.index("\n}", start)
    fields = set()
    for line in src[start:end].splitlines():
        fm = re.match(r"^  (\w+)\??:", line)              # two-space indent: top level
        if fm:
            fields.add(fm.group(1))
    return fields


def test_state_and_listing_match_the_types_the_page_reads(conn, engine):
    did = _new(conn, {"kind": "card", "text": "", "card": THEORIST})
    _turn(conn, did, "go", Script("anthropic", [
        call("propose", add=[add("Opt", 2)],
             remove=[{"card": THEORIST, "qty": 1, "zone": "main", "why": "x"}]),
        call("risk", note="n", metric="sources.U", value=15, worse_if="lower")],
        [say("ok")]))
    s = brew.state(conn, did)
    assert set(s) == _ts_fields("BrewState")
    assert set(s["deck"]) == {"id", "name", "format", "archetype"}
    assert set(s["thesis"]) == _ts_fields("Thesis")
    assert set(s["thesis"]["job"]) == _ts_fields("JobReading")
    assert set(s["packages"][0]) == _ts_fields("BrewPackage")
    assert set(s["packages"][0]["cards"][0]) == _ts_fields("BrewCard")
    batch = s["batches"][-1]
    assert set(batch) == _ts_fields("BrewBatch")
    assert set(batch["add"][0]) == set(batch["remove"][0]) == _ts_fields("BrewBatchCard")
    assert set(s["risks"][0]) == _ts_fields("BrewRisk")
    assert {set(m) == _ts_fields("BrewMessage") for m in s["messages"]} == {True}
    assert set(s["guide"]) == _ts_fields("BrewGuide")
    assert set(s["wildcards"]) == _ts_fields("Wildcards")
    [mine] = [x for x in brew.listing(conn) if x["deck_id"] == did]
    assert set(mine) == _ts_fields("BrewSummary")
    import json
    json.dumps(s)                                     # it is a response body as-is


def test_the_compact_measure_reads_the_shapes_measure_returns():
    """P3b's shapes: a theme is {subject, label, payoffs, enablers, underfed}
    -- reading `name` printed "None" into every turn's state block."""
    text = brew._measure_text({
        "size": {"main": 28, "side": 0, "target": 60}, "draft": True,
        "lands": {"n": 12, "band": [22, 26]},
        "archetype": {"kind": "archetype", "archetype": "Azorius Control"},
        "curve": {"buckets": [0, 4, 8], "avg": 1.67, "band": [2.1, 2.9]},
        "sources": {"W": 4, "U": 12},
        "castability": [{"card": THEORIST, "pips": "UU", "colour": "U", "turn": 4,
                         "p": 0.701, "have": 12, "need": 20}],
        "roles": {"counterspell": {"n": 8, "band": None}},
        "themes": [{"subject": "draw", "label": "Drawing cards", "payoffs": 2,
                    "enablers": 9, "underfed": False}],
        "wildcards": None, "findings": [{"code": "X", "severity": "warn", "claim": "c"}],
        "population": 109, "population_label": "109 Historic decks", "reliable": False})
    assert "None" not in text
    for want in ("main 28 of 60", "draft under size", "Azorius Control (matched",
                 "lands: 12 (band 22-26)", "average 1.67 (band 2.1-2.9)",
                 f"{THEORIST} UU by turn 4 70% (12 sources, 20 wanted)",
                 "counterspell 8", "Drawing cards (2 payoffs, 9 enablers)",
                 "109 Historic decks -- NOT reliable"):
        assert want in text, want


def test_the_state_block_reads_the_real_measure(conn):
    """No fakes: whatever `measure` returns today renders without a crash and
    without a "None" where a name should be."""
    did = _new(conn, {"kind": "list", "text": "4 Opt\n4 Consider\n20 Island"})
    ctx = brew.turn_setup(conn, did, "go")["system"][1]["text"]
    measured = ctx.split("MEASURED NOW", 1)[1]
    assert "main 28 of 60" in measured and "None" not in measured


def test_text_resuming_after_a_lookup_streams_as_a_new_paragraph(conn, engine):
    """Found on the first live turn (2026-10-08): the stream ran a step's text
    straight on from the previous one -- "...can actually live.**Where it
    lives" -- while the stored transcript joins steps with a blank line, so the
    page read differently before and after a reload. One break, only between
    steps that both spoke; never before the turn's first word."""
    did = _new(conn)
    script = Script("anthropic",
                    [say("Reading the card first."), call("field")],
                    [say("**Where it lives.**"), say(" Dimir.")])
    deltas = [e["delta"] for e in _turn(conn, did, "where does it go?", script)
              if "delta" in e]
    assert "".join(deltas) == "Reading the card first.\n\n**Where it lives.** Dimir."
    shown = brew.state(conn, did)["messages"][-1]["text"]
    assert shown == "".join(deltas)


# ------------------------------------------------- brew-polish (2026-10-08)

SHEOLDRED = "Sheoldred, the Apocalypse"
FROG = "Psychic Frog"
KAITO = "Kaito, Bane of Nightmares"


def _wincon_build(conn, engine):
    """Brew 216's shape in miniature: a filed win condition, a card-flow card
    the thesis says wins, and a win con on a card the person then strikes."""
    did = _new(conn)
    _turn(conn, did, "build it", Script("anthropic", [
        call("propose", add=[add(SHEOLDRED, 2, package="Drain", kind="wincon"),
                             add(FROG, 4, package="Threats", kind="cardflow"),
                             add(KAITO, 2, package="Threats", kind="other")]),
        call("thesis", intent="Dimir tempo",
             win_cons=[{"text": "Frog grows and flies over", "cards": [FROG]},
                       {"text": "Kaito attacks as a hexproof 3/4", "cards": [KAITO]}])],
        [say("Pencilled.")]))
    [batch] = brew.state(conn, did)["batches"]
    brew.strike(conn, did, batch["id"], _oid(conn, KAITO), "main")
    return did


def test_a_win_con_names_its_cards_and_a_struck_one_is_flagged(conn, engine):
    did = _wincon_build(conn, engine)
    s = brew.state(conn, did)
    frog, kaito = s["thesis"]["win_cons"]
    assert frog["cards"] == [{"oracle_id": _oid(conn, FROG), "name": FROG,
                              "copies": 4, "lost": None}]
    assert kaito["cards"][0]["lost"] == "struck in turn 1"
    assert kaito["cards"][0]["copies"] == 0
    # ...and the model is told, every turn, rather than the thesis silently
    # going on listing a card the deck no longer plays.
    ctx = brew.turn_setup(conn, did, "next")["system"][1]["text"]
    assert f"WIN CON LOST: {KAITO} (struck in turn 1)" in ctx


def test_the_win_con_count_is_one_count_everywhere(conn, engine):
    """The strip, the thesis summary and the packages agree: Frog counts
    because the thesis names it, Sheoldred because it is filed as one, Kaito
    not at all because it is gone. Brew 216 said 2, 4 and 'card flow'."""
    did = _wincon_build(conn, engine)
    s = brew.state(conn, did)
    # D34: two conditions written (Frog, Kaito) over two cards still counted.
    assert s["guide"]["win_cons"] == {"conditions": 2, "cards": 2, "copies": 6}
    assert (s["wincons"]["cards"], s["wincons"]["copies"]) == (2, 6)
    assert [c["name"] for c in s["wincons"]["filed"]] == [SHEOLDRED]
    marked = {c["name"] for p in s["packages"] for c in p["cards"] if c["wincon"]}
    assert marked == {SHEOLDRED, FROG}
    ctx = brew.turn_setup(conn, did, "next")["system"][1]["text"]
    assert "win-con coverage (measure: wincons): 2 cards, 6 copies" in ctx


def test_win_con_odds_are_the_mana_checks_hypergeometric(conn, engine):
    from decksmith import mana
    did = _wincon_build(conn, engine)
    p = brew.state(conn, did)["wincons"]["p_by_turn"]
    assert set(p) == {"4", "6", "8"}
    for t in (4, 6, 8):
        assert p[str(t)] == round(mana.p_have(1, mana.cards_seen(t), 6, 60), 3)
    # The plan's own figure for brew 216's four copies, so the numbers the
    # pod reads are the ones the decision was argued from.
    assert round(mana.p_have(1, mana.cards_seen(4), 4, 60), 3) == 0.528


def test_a_win_con_naming_an_unknown_card_is_sent_back_unrecorded(conn, engine):
    did = _new(conn)
    script = Script("anthropic", [call("thesis", win_cons=[
        {"text": "x", "cards": ["Not A Real Card Atall"]}])], [say("ok")])
    events = _turn(conn, did, "go", script)
    assert "Not A Real Card Atall" in script.seen[1]["messages"][-1]["result"]["error"]
    assert not any("thesis" in e for e in events)
    assert brew.state(conn, did)["thesis"]["win_cons"] == []


def test_a_win_con_on_a_card_not_in_the_deck_is_said_back(conn, engine):
    did = _new(conn)
    script = Script("anthropic", [call("thesis", win_cons=[
        {"text": "drain", "cards": [SHEOLDRED]}])], [say("ok")])
    _turn(conn, did, "go", script)
    res = script.seen[1]["messages"][-1]["result"]
    assert res["ok"] and res["not_in_main_deck"] == [SHEOLDRED]
    [w] = brew.state(conn, did)["thesis"]["win_cons"]
    assert w["cards"][0]["lost"] == "not in the deck"


def test_an_old_sentence_win_con_counts_the_cards_it_names(conn, engine):
    """Brews before 2026-10-08 stored sentences. Brew 216's read
    "Sheoldred draining 2 per opponent draw step": a short name, matched
    against the cards the build has held -- and "Sheoldred's Edict" in the
    same build must not be read as Sheoldred."""
    import json
    did = _new(conn)
    _turn(conn, did, "go", Script("anthropic", [call("propose", add=[
        add(SHEOLDRED, 2, kind="engine"), add("Sheoldred's Edict", 2, kind="interaction")])],
        [say("ok")]))
    conn.execute("UPDATE brew SET thesis=? WHERE deck_id=?", (json.dumps({
        "intent": "x", "win_cons": ["Sheoldred draining 2 per opponent draw step",
                                    "Sheoldred's Edict clears the way"]}), did))
    conn.commit()
    s = brew.state(conn, did)
    drain, edict = s["thesis"]["win_cons"]
    assert [c["name"] for c in drain["cards"]] == [SHEOLDRED]
    assert [c["name"] for c in edict["cards"]] == ["Sheoldred's Edict"]
    assert s["guide"]["win_cons"] == {"conditions": 2, "cards": 2, "copies": 4}


def test_a_person_editing_win_cons_keeps_the_cards_of_unchanged_lines(conn, engine):
    did = _wincon_build(conn, engine)
    brew.update(conn, did, thesis={"win_cons": ["Frog grows and flies over",
                                               "Sheoldred drains them out"]})
    frog, drain = brew.state(conn, did)["thesis"]["win_cons"]
    assert [c["name"] for c in frog["cards"]] == [FROG]          # kept as written
    assert [c["name"] for c in drain["cards"]] == [SHEOLDRED]    # read from the words


def test_measure_carries_wincons_for_a_brew_and_none_for_a_plain_deck(conn):
    """A `measure` path, so a risk can be recorded on it (D13) and Compare
    shows it; null on a deck that is not a brew, where zero would read as
    'cannot win'. Real measure, no fakes."""
    from decksmith import compare, measure
    did = _new(conn, {"kind": "card", "text": "", "card": SHEOLDRED})
    brew.update(conn, did, thesis={"win_cons": ["Sheoldred drains them out"]})
    m = measure.measure(conn, did)
    assert m["wincons"]["cards"] == 1 and m["wincons"]["copies"] == 1
    assert measure.metric(m, "wincons.p_by_turn.6") == m["wincons"]["p_by_turn"]["6"]
    assert "wincons.copies" in dict(compare.leaves(m))
    plain = conn.execute("SELECT id FROM deck WHERE id NOT IN (SELECT deck_id FROM brew) "
                         "AND format='modern' LIMIT 1").fetchone()
    if plain:
        assert measure.measure(conn, plain[0])["wincons"] is None


# --------------------------------------------------------- the one start box

def test_the_model_names_the_seed_card_out_of_free_text(conn, engine):
    """The page sends an idea seed now (item 1). The model reads the card out
    of the words and names it; the engine then knows the build's card, and
    the three readings (D14) work as they did for a card seed -- including a
    reach made in the SAME turn, before the card was named."""
    did = _new(conn, {"kind": "idea", "text": f"Build around {THEORIST}"})
    _turn(conn, did, f"Build around {THEORIST}", Script("anthropic", [
        call("reach", card=THEORIST),
        call("thesis", seed_card="the theorist, jace beleren", job_model="an engine")],
        [say("ok")]))
    s = brew.state(conn, did)
    assert s["seed"]["card"] == THEORIST and s["seed"]["kind"] == "idea"
    job = s["thesis"]["job"]
    assert job["card"] == THEORIST and job["model"] == "an engine"
    assert job["engine"] and "Memory Deluge" in job["engine"]
    assert brew.turn_setup(conn, did, "next")["seed_oid"] == _oid(conn, THEORIST)


def _a_modern_deck(conn):
    src = conn.execute("""SELECT d.id, d.name FROM deck d WHERE d.format='modern'
                           AND d.id NOT IN (SELECT deck_id FROM brew)
                           AND (SELECT COUNT(*) FROM deck_card WHERE deck_id=d.id) > 5
                         LIMIT 1""").fetchone()
    if not src:
        pytest.skip("no modern deck in the fixture database")
    return src


def test_start_from_copies_the_members_deck_in_kept(conn, engine):
    src = _a_modern_deck(conn)
    did = _new(conn, {"kind": "idea", "text": f"Start from my deck {src['name']}"},
               fmt="modern")
    first = conn.execute("""SELECT c.name, dc.quantity FROM deck_card dc
                             JOIN card c USING(oracle_id) WHERE dc.deck_id=?
                             AND dc.zone='main' ORDER BY c.name LIMIT 1""",
                         (src["id"],)).fetchone()
    script = Script("anthropic", [
        call("start_from", deck_id=src["id"]),
        # proposed on top of the deck being started from, in the same turn
        call("propose", remove=[{"card": first["name"], "qty": 1, "zone": "main",
                                 "why": "trim"}])], [say("Started.")])
    events = _turn(conn, did, "go", script)
    assert script.seen[1]["messages"][-2]["result"]["ok"]
    assert script.seen[1]["messages"][-1]["result"]["removed"], "the copied card was seen"
    want = conn.execute("""SELECT SUM(quantity) FROM deck_card WHERE deck_id=?
                            AND zone IN ('main','side')""", (src["id"],)).fetchone()[0]
    s = brew.state(conn, did)
    assert s["guide"]["main"] + s["guide"]["side"] == want - 1
    assert s["seed"]["kind"] == "list" and s["seed"]["deck"] == src["name"]
    [batch] = s["batches"]                 # only the removal is pencilled
    assert batch["add"] == [] and batch["remove"][0]["name"] == first["name"]
    assert engine.audited == [did]
    assert any(e.get("tool") == "start_from" and src["name"] in e["summary"] for e in events)


def test_start_from_refuses_what_is_not_a_start(conn, engine):
    src = _a_modern_deck(conn)
    did = _new(conn, {"kind": "card", "text": "", "card": "Opt"}, fmt="modern")
    script = Script("anthropic", [call("start_from", deck_id=999999),
                                  call("start_from", deck_id=did),
                                  call("start_from", deck_id=src["id"])], [say("ok")])
    _turn(conn, did, "go", script)
    errs = [m["result"]["error"] for m in script.seen[1]["messages"] if m["role"] == "tool"]
    assert "no deck 999999" in errs[0]
    assert "this draft itself" in errs[1]
    assert "already has cards" in errs[2]       # Opt is pencilled in


def test_the_preamble_says_how_to_read_the_start_and_hold_the_win_cons():
    p = " ".join(brew.BREW_PREAMBLE.split())
    for rule in ("Reading the start", "`start_from`", "seed_card",
                 "If two of their decks could be meant, ask which",
                 "Every win condition names the cards it rests on",
                 "WIN CON LOST",
                 "Before you call a checkpoint at the full sixty"):
        assert rule in p, rule


# ------------------------------------------------------- the deck page's chip

def test_the_chip_counts_what_waits_on_the_person(conn, engine):
    did = _new(conn, {"kind": "card", "text": "", "card": THEORIST})
    assert brew.chip(conn, did) == {"status": "draft", "pencilled": 1, "reraised": 0,
                                    "original": None}
    [batch] = brew.state(conn, did)["batches"]
    brew.strike(conn, did, batch["id"], _oid(conn, THEORIST), "main")
    assert brew.chip(conn, did)["pencilled"] == 0, "a struck card waits on nobody"
    plain = conn.execute("SELECT id FROM deck WHERE id NOT IN (SELECT deck_id FROM brew) "
                         "LIMIT 1").fetchone()
    if plain:
        assert brew.chip(conn, plain[0]) is None


def test_a_reraised_risk_shows_until_the_person_answers_it(conn, engine):
    did = _new(conn)
    t = "2026-10-08T12:00:00.000Z"
    conn.execute("""INSERT INTO brew_risk (deck_id, note, metric, value, worse_if,
                    raised_at, overruled_at, reraised_at) VALUES (?,?,?,?,?,?,?,?)""",
                 (did, "blue is thin", "sources.U", 15, "lower", t, t, t))
    conn.commit()
    assert brew.chip(conn, did)["reraised"] == 1        # its turn failed: still news
    for at in ("2026-10-08T12:01:00.000Z", "2026-10-08T12:05:00.000Z"):
        conn.execute("INSERT INTO brew_turn (deck_id, at, role, content) VALUES (?,?,?,?)",
                     (did, at, "user", '{"role": "user", "text": "x"}'))
        conn.commit()
        if at.endswith("01:00.000Z"):
            assert brew.chip(conn, did)["reraised"] == 1, "argued in that turn's answer"
    assert brew.chip(conn, did)["reraised"] == 0, "the person has answered it"


# ---------------------------------------------------------------- Bo3 -> Bo1

def test_bo1_keeps_the_sideboard_unless_the_person_says_clear_it(conn, engine):
    from decksmith import versions
    did = _new(conn, {"kind": "card", "text": "", "card": "Opt"})
    conn.execute("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
                 (did, _oid(conn, "Negate"), "side", 3))
    conn.commit()
    assert brew.update(conn, did, bo=1) is False
    assert _qty(conn, did, "Negate", "side") == 3, "switching never clears by itself"
    assert brew.update(conn, did, bo=1, clear_side=True) is True
    assert _qty(conn, did, "Negate", "side") == 0
    [v] = versions.listing(conn, did)
    assert v["reason"] == "replace" and "sideboard" in v["label"]
    assert brew.update(conn, did, clear_side=True) is False, "nothing left to clear"


# ------------------------------------------- brew-polish round 2 (2026-10-13)
#
# Live test 2 (brew 218, a deck start in best-of-one) found a turn that could
# not measure its own proposal, prose that contradicted its batch, two turns
# that described changes they never made, and a deck that drifted 15 cards
# from where it started without a number saying so.

def _result(script, step, name):
    """The result the model was handed for its last `name` call, as seen at
    the start of model call `step`."""
    return next(m["result"] for m in reversed(script.seen[step]["messages"])
                if m.get("role") == "tool" and m["name"] == name)


def test_a_measure_after_a_propose_in_the_same_turn_sees_it(conn, engine):
    """6a, 6b. Brew 218's reads went to `deck_card` only, so a turn could not
    measure the draft it had just pencilled."""
    did = _new(conn, {"kind": "list", "text": "4 Opt\n20 Island"})
    script = Script("anthropic", [
        call("propose", remove=[{"card": "Opt", "qty": 4, "zone": "main", "why": "x"}]),
        call("measure")], [say("ok")])
    _turn(conn, did, "cut the Opts", script)
    m = _result(script, 1, "measure")
    assert m["size"]["main"] == 20 and m["this_turn"] == brew.THIS_TURN
    res = _result(script, 1, "propose")
    assert res["after"] == [{"card": "Opt", "zone": "main", "before": 4, "after": 0}]
    assert res["size"] == {"main": [24, 20], "target": 60, "side": [0, 0]}
    # Nothing pencilled: the measure is the deck's own, with no note.
    script = Script("anthropic", [call("measure")], [say("ok")])
    _turn(conn, did, "and now?", script)
    assert "this_turn" not in _result(script, 1, "measure")


def test_start_from_then_measure_measures_the_started_deck(conn, engine):
    src = _a_modern_deck(conn)
    did = _new(conn, {"kind": "idea", "text": f"Start from my deck {src['name']}"},
               fmt="modern")
    want = conn.execute("SELECT SUM(quantity) FROM deck_card WHERE deck_id=? AND zone='main'",
                        (src["id"],)).fetchone()[0]
    script = Script("anthropic", [call("start_from", deck_id=src["id"]), call("measure"),
                                  call("manabase"),
                                  call("compare", a="draft", b=f"deck:{src['id']}")],
                    [say("ok")])
    _turn(conn, did, "go", script)
    assert _result(script, 1, "measure")["size"]["main"] == want
    lands = _result(script, 1, "manabase")
    assert lands["this_turn"] == brew.THIS_TURN and "error" not in lands
    cmp = _result(script, 1, "compare")
    assert cmp["cards"] == {"in": [], "out": []}, "the draft IS the started deck"


def test_a_propose_says_how_far_the_deck_has_moved_since_its_start(conn, engine):
    """6c, D31. A list start saves a `start` version; every propose after it
    reads against it."""
    did = _new(conn, {"kind": "list", "text": "4 Opt\n4 Consider\n20 Island"})
    from decksmith import versions
    [v] = versions.listing(conn, did)
    assert v["reason"] == "start" and v["label"] == "start: Pasted list"
    script = Script("anthropic", [call("propose", remove=[
        {"card": "Opt", "qty": 4, "zone": "main", "why": "x"}])], [say("ok")])
    _turn(conn, did, "cut", script)
    since = _result(script, 1, "propose")["since_start"]
    assert since["from"].startswith("start: Pasted list (")
    assert since["changed"] == "4 cards (+0 −4)"
    assert {"metric": "size.main", "from": 28, "to": 24} in since["moved"]
    # An idea start has nothing to drift from until its first checkpoint.
    idea = _new(conn)
    script = Script("anthropic", [call("propose", add=[add("Opt", 2)])], [say("ok")])
    _turn(conn, idea, "go", script)
    assert "since_start" not in _result(script, 1, "propose")


def test_cutting_the_thopters_says_retrofitter_foundry_is_unfed(conn, engine):
    """6c's case that must pass: deck 217's three Retrofitter Foundries are
    fed by four Ornithopters; brew 218's batch 3 cut all four."""
    if not conn.execute("SELECT 1 FROM deck WHERE id=217").fetchone():
        pytest.skip("deck 217 is not in this database copy")
    did = _new(conn, {"kind": "list", "text": "", "deck_id": 217}, bo=1)
    script = Script("anthropic", [call("propose", remove=[
        {"card": "Ornithopter", "qty": 4, "zone": "main", "why": "does nothing"}])],
        [say("ok")])
    _turn(conn, did, "cut the Ornithopters", script)
    lost = _result(script, 1, "propose")["pairings_lost"]
    thopter = next(x for x in lost if x["subject"] == "thopter")
    assert thopter["fed_by_before"] == ["Ornithopter ×4"] and thopter["fed_by_after"] == []
    assert thopter["wanted_by"][0].startswith("Retrofitter Foundry")


def test_a_pairing_is_lost_at_none_or_at_half_down_to_two(conn):
    from decksmith import mechanics as MX
    from decksmith import names as N
    foundry, orni = N.resolve(conn, "Retrofitter Foundry"), N.resolve(conn, "Ornithopter")
    have = {foundry: 3, orni: 4}
    subjects = lambda after: {x["subject"] for x in MX.pairings_lost(conn, have, after)}
    assert "thopter" in subjects({foundry: 3})
    assert "thopter" in subjects({foundry: 3, orni: 2})              # halved, to two
    assert "thopter" not in subjects({foundry: 3, orni: 3})
    assert "thopter" not in subjects({orni: 4}), "nobody wants it once Foundry goes"


def test_measure_reports_pairings_and_the_state_block_prints_them(conn):
    """Real measure, no fakes: the non-theme rows the model never saw."""
    did = _new(conn, {"kind": "list", "text": "3 Retrofitter Foundry\n4 Ornithopter\n"
                                              "4 Opt\n20 Island"})
    from decksmith import measure
    m = measure.measure(conn, did)
    thopter = next(x for x in m["pairings"] if x["subject"] == "thopter")
    assert thopter["wanted_by"] == ["Retrofitter Foundry ×3"]
    assert thopter["fed_by"] == ["Ornithopter ×4"] and thopter["fed"] == 4
    text = brew._measure_text(m)
    assert "thopter: Retrofitter Foundry ×3 <- Ornithopter ×4" in text
    assert "lands: 20" in text and "(lands.n)" in text


def test_the_preamble_carries_round_two_rules():
    p = " ".join(brew.BREW_PREAMBLE.split())
    for rule in ("Every propose result says what moved",                    # 6d
                 "Never from arithmetic in your head",                       # 6d
                 "A win condition's cards are the cards that win the game",  # D34
                 "Never describe a change as made unless you made the write call",  # D30
                 "comes from `card`, never from memory",                     # 8
                 "search with `set`",                                        # 8
                 "Never call it best-of-one",                                # 9
                 "IS field data, and the best you have for best-of-one",     # 9
                 "unless they say \"instead\"",                              # 9
                 "Check counts against THE DRAFT",                           # 9
                 "If their words say they struck something that was kept"):  # 9
        assert rule in p, rule


# --------------------------------------------------------------------- D30

def test_the_claim_detector_reads_the_real_turns_right():
    """Every brew 216 and 218 answer that claimed a change it had not made
    fires; every answer given before a turn's first write does not."""
    import json
    fx = json.loads((db.ROOT / "tests" / "fixtures" / "brew_claims.json").read_text())
    assert len(fx["positives"]) == 3 and len(fx["negatives"]) >= 10
    for x in fx["positives"]:
        assert brew._claims_change(x["text"]), (x["brew"], x["turn"])
    for x in fx["negatives"]:
        assert not brew._claims_change(x["text"]), (x["brew"], x["turn"])
    for words in ("I'd cut the Ornithopters.", "If you want, I would add two Get Lost.",
                  "Say so and I'll pencil it.", "Nothing was pencilled.",
                  "I cut it to 1 earlier.", "a Kappa counter, +1 Mendicant power."):
        assert not brew._claims_change(words), words
    for words in ("I took the Ornithopters.", "Pencilled: two Get Lost.",
                  "- +2 Get Lost\n- −2 Ornithopter", "I've added a land."):
        assert brew._claims_change(words), words


def test_a_claimed_change_is_asked_for_again_and_made(conn, engine):
    did = _new(conn, {"kind": "list", "text": "4 Opt\n20 Island"})

    def after_the_check(messages):
        assert messages[-1] == {"role": "user", "text": brew.ENGINE_CHECK}
        return [call("propose", remove=[{"card": "Opt", "qty": 4, "zone": "main",
                                         "why": "as described"}])]
    script = Script("anthropic", [say("I took the Opts out.")], after_the_check,
                    [say("Pencilled now.")])
    events = _turn(conn, did, "cut the Opts", script)
    assert len(script.seen) == 3
    assert _qty(conn, did, "Opt") == 0 and any("batch" in e for e in events)
    roles = [r[0] for r in conn.execute(
        "SELECT role FROM brew_turn WHERE deck_id=? ORDER BY id", (did,))]
    assert roles.count("engine") == 1 and roles.count("user") == 1
    assert brew._turn_numbers(conn, did) == {conn.execute(
        "SELECT id FROM brew_turn WHERE deck_id=? AND role='user'", (did,)).fetchone()[0]: 1}
    msgs = brew.state(conn, did)["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[1]["unwritten"] is False and brew.ENGINE_CHECK not in msgs[1]["text"]
    # The next turn's model hears the check where it happened.
    hist = brew.turn_setup(conn, did, "next")["history"]
    assert [m["role"] for m in hist] == ["user", "assistant", "user", "assistant"]
    assert hist[2]["text"] == brew.ENGINE_CHECK and "engine" not in hist[2]


def test_still_no_write_after_the_check_is_flagged(conn, engine):
    did = _new(conn)
    script = Script("anthropic", [say("I took the Ornithopters.")],
                    [say("You're right: nothing changed yet.")])
    _turn(conn, did, "go", script)
    assert len(script.seen) == 2
    [_, answer] = brew.state(conn, did)["messages"]
    assert answer["unwritten"] is True
    assert answer["text"] == "I took the Ornithopters.\n\nYou're right: nothing changed yet."


def test_a_discussion_turn_is_not_asked_again(conn, engine):
    did = _new(conn)
    script = Script("anthropic", [say("I'd cut the Ornithopters, if you want.")])
    _turn(conn, did, "thoughts?", script)
    assert len(script.seen) == 1
    assert not conn.execute("SELECT 1 FROM brew_turn WHERE deck_id=? AND role='engine'",
                            (did,)).fetchone()
    assert brew.state(conn, did)["messages"][1]["unwritten"] is False


# ----------------------------------------------------------- 9: the context

def test_the_context_names_the_thesis_cards_drift_and_newer_sets(conn, engine):
    did = _new(conn, {"kind": "list", "text": "2 Opt\n4 Consider\n20 Island"})
    brew.update(conn, did, thesis={"intent": "cantrips", "notes": "Opt was cut entirely"})
    _turn(conn, did, "cut", Script("anthropic", [call("propose", remove=[
        {"card": "Consider", "qty": 4, "zone": "main", "why": "x"}])], [say("ok")]))
    ctx = brew.turn_setup(conn, did, "next")["system"][1]["text"]
    assert "THESIS NAMES (copies in the main deck now): Opt 2" in ctx
    assert "since start: Pasted list (" in ctx and "4 cards (+0 −4) changed" in ctx
    assert "- batch 1 kept: -4 Consider" in ctx
    from decksmith import advisor, reach
    if reach.sets_since(conn, "historic", advisor.CHAT_CUTOFF):
        assert f"SETS NEWER THAN YOUR KNOWLEDGE (after {advisor.CHAT_CUTOFF})" in ctx


# --------------------------------------------- 11 and 12: the page's payload

def test_the_guide_counts_conditions_and_reads_drift_from_the_right_place(conn, engine):
    from decksmith import versions
    did = _new(conn)
    names = ["Opt", "Consider", "Negate", "Counterspell", "Island", "Plains",
             "Shock", "Duress"]
    _turn(conn, did, "go", Script("anthropic", [
        call("propose", add=[add(n, 1, kind="other") for n in names]),
        call("thesis", win_cons=[{"text": f"wins {i}", "cards": names[2 * i:2 * i + 2]}
                                 for i in range(4)])], [say("ok")]))
    g = brew.state(conn, did)["guide"]
    assert g["win_cons"]["conditions"] == 4 and g["win_cons"]["cards"] == 8
    assert g["drift"] is None, "an idea start has no drift before its first checkpoint"
    versions.snapshot(conn, did, "checkpoint", "core settled")
    conn.commit()
    brew.strike(conn, did, brew.state(conn, did)["batches"][-1]["id"], _oid(conn, "Opt"), "main")
    d = brew.state(conn, did)["guide"]["drift"]
    assert d["from"].startswith("checkpoint: core settled (")
    assert d["changed"] == 1 and d["out"] == [{"name": "Opt", "qty": 1, "zone": "main"}]


def test_a_deck_start_reads_drift_from_its_start_version(conn, engine):
    src = _a_modern_deck(conn)
    did = _new(conn, {"kind": "list", "text": "", "deck_id": src["id"]}, fmt="modern")
    d = brew.state(conn, did)["guide"]["drift"]
    assert d["from"].startswith(f"start: {src['name']} (")
    assert (d["changed"], d["in"], d["out"]) == (0, [], [])


def test_answers_carry_the_cards_they_may_link(conn, engine):
    did = _new(conn, {"kind": "card", "text": "", "card": THEORIST})
    _turn(conn, did, "go", Script("anthropic", [
        {"type": "tool_call", "id": "toolu_card_1", "name": "card",
         "input": {"name": "Memory Deluge"}},
        call("propose", add=[add("Opt", 2)])],
        [say("Opt, and Memory Deluge later.")]))
    user, answer = brew.state(conn, did)["messages"]
    assert user["cards"] == [] and user["unwritten"] is False
    linked = {c["name"] for c in answer["cards"]}
    assert {"Memory Deluge", "Opt", THEORIST} <= linked
    assert len(answer["cards"]) == len({c["oracle_id"] for c in answer["cards"]})


# ------------------------------------------------- 14: start version, name

def test_start_from_saves_the_start_and_renames_the_placeholder(conn, engine):
    from decksmith import versions
    src = _a_modern_deck(conn)
    did = _new(conn, {"kind": "idea", "text": "Start from my deck, the one with the lands"},
               fmt="modern")
    assert conn.execute("SELECT name FROM deck WHERE id=?", (did,)).fetchone()[0] == \
        brew._idea_name("Start from my deck, the one with the lands")
    first = conn.execute("""SELECT c.name FROM deck_card dc JOIN card c USING(oracle_id)
                             WHERE dc.deck_id=? AND dc.zone='main' ORDER BY c.name LIMIT 1""",
                         (src["id"],)).fetchone()[0]
    script = Script("anthropic", [
        call("start_from", deck_id=src["id"]),
        call("propose", remove=[{"card": first, "qty": 1, "zone": "main", "why": "x"}])],
        [say("Started.")])
    _turn(conn, did, "go", script)
    # The start is the deck being started from, even before its version is saved.
    since = _result(script, 1, "propose")["since_start"]
    assert since["from"].startswith(f"start: {src['name']}") and since["changed"].startswith("1 card ")
    name = conn.execute("SELECT name FROM deck WHERE id=?", (did,)).fetchone()[0]
    assert name.startswith(f"{src['name']} (brew)")
    [v] = versions.listing(conn, did)
    assert v["reason"] == "start" and v["label"] == f"start: {src['name']}"
    held = conn.execute("""SELECT SUM(quantity) FROM deck_card WHERE deck_id=?
                            AND zone IN ('main','side')""", (src["id"],)).fetchone()[0]
    saved = versions.get(conn, v["id"])["cards"]
    assert sum(c["quantity"] for c in saved) == held, \
        "the start is the deck before this turn's own batch"
    assert brew.state(conn, did)["guide"]["drift"]["changed"] == 1


def test_a_named_brew_keeps_its_name_after_start_from(conn, engine):
    src = _a_modern_deck(conn)
    did = _new(conn, {"kind": "idea", "text": "from my deck"}, fmt="modern",
               name="Mine, faster")
    _turn(conn, did, "go", Script("anthropic", [call("start_from", deck_id=src["id"])],
                                  [say("Started.")]))
    assert conn.execute("SELECT name FROM deck WHERE id=?", (did,)).fetchone()[0] == "Mine, faster"


def _backfill():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "brew_start_backfill", db.ROOT / "scripts" / "brew_start_backfill.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_backfill_saves_a_start_only_while_the_seed_deck_still_holds_it(conn):
    """What `scripts/brew_start_backfill.py` did for brew 218 on 2026-10-13,
    rebuilt on a fixture. The old test ran on the live copy of 218 and has
    skipped on every run since 2026-10-14, when Chris applied 218 to deck 217:
    217 no longer holds 218's start, so the premise is gone for good. Here
    three brews predate start versions (D31), dated as 217 and 218 were: two
    from a deck untouched since (one Bo1, one Bo3), and one from a deck that
    changed after the brew began, which must be skipped and said so, because
    a wrong baseline is worse than none. Rolled back after."""
    mod = _backfill()
    before, began, after = ("2026-10-13T15:53:34.000Z", "2026-10-13T15:55:07.000Z",
                            "2026-10-14T20:09:00.000Z")

    def seed_deck(name, changed_at):
        did = conn.execute("INSERT INTO deck (name, format, created_at) VALUES (?, 'historic', ?)",
                           (name, before)).lastrowid
        _MADE.append(did)
        conn.executemany(
            "INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
            [(did, _oid(conn, "Opt"), "main", 4), (did, _oid(conn, "Island"), "main", 20),
             (did, _oid(conn, "Negate"), "side", 3)])
        # The deck_card triggers stamp `now`; put back the moment the fixture means.
        conn.execute("UPDATE deck SET updated_at=? WHERE id=?", (changed_at, did))
        return did

    text = "Backfill probe: my azorious affinity list, from my deck"
    def old_brew(src, bo):
        did = _new(conn, {"kind": "idea", "text": text})
        conn.execute("UPDATE brew SET seed=?, bo=?, created_at=? WHERE deck_id=?",
                     (json.dumps({"kind": "idea", "text": text, "deck_id": src}), bo, began, did))
        conn.execute("DELETE FROM deck_version WHERE deck_id=?", (did,))
        return did

    kept, moved = seed_deck("Backfill Kept", before), seed_deck("Backfill Moved", after)
    bo1, bo3, stale = old_brew(kept, 1), old_brew(kept, 3), old_brew(moved, 1)
    conn.commit()
    starts = lambda did: conn.execute("SELECT COUNT(*) FROM deck_version WHERE deck_id=?"
                                      " AND reason='start'", (did,)).fetchone()[0]
    mine = lambda lines, did: [ln for ln in lines if ln.startswith(f"brew {did} ")]
    name = lambda did: conn.execute("SELECT name FROM deck WHERE id=?", (did,)).fetchone()[0]
    try:
        dry = mod.backfill(conn, apply=False)
        [line] = mine(dry, bo1)
        assert "would save 'start: Backfill Kept'" in line and "(24 main)" in line
        assert "would rename to 'Backfill Kept (brew)'" in line
        [line] = mine(dry, stale)
        assert "skip" in line and f"deck {moved} changed" in line
        assert not any(starts(d) for d in (bo1, bo3, stale)), "a dry run writes nothing"

        mod.backfill(conn, apply=True, commit=False)
        for did, held in ((bo1, 24), (bo3, 27)):    # Bo1 leaves the sideboard out
            v = brew._baseline(conn, did)
            assert (v["reason"], v["label"], v["at"]) == ("start", "start: Backfill Kept", began)
            assert sum(c["quantity"] for c in v["cards"]) == held
            assert name(did).startswith("Backfill Kept (brew)")
        assert not starts(stale) and brew._is_idea_name(name(stale), text)

        again = mod.backfill(conn)
        assert not mine(again, bo1) and not mine(again, bo3), "a second run finds nothing"
        assert "skip" in mine(again, stale)[0]
    finally:
        conn.rollback()


# ------------------------------- brew-apply: a brew updates the deck it came from
#
# plans/brew-apply.md D38-D43. Every original here is a deck the test made on
# this copy of the data; nothing touches 217, Chris's live original of 218.

APPLY_LIST = ("4 Opt\n4 Consider\n4 Counterspell\n20 Island\n\n"
              "Sideboard\n2 Negate\n1 Duress")


def _original(conn, text=APPLY_LIST) -> int:
    from decksmith import edit as E
    did = E.import_text(conn, f"apply probe {len(_MADE)}", "historic", text)["deck_id"]
    _MADE.append(did)
    return did


def _held(conn, did, zones=("main", "side")) -> dict[tuple[str, str], int]:
    return {(n, z): q for n, z, q in conn.execute(
        f"""SELECT c.name, dc.zone, dc.quantity FROM deck_card dc JOIN card c
              USING(oracle_id) WHERE dc.deck_id=? AND dc.zone IN
              ({','.join('?' * len(zones))})""", (did, *zones))}


def _of(conn, orig, bo=3) -> int:
    return _new(conn, {"kind": "list", "text": "", "deck_id": orig}, bo=bo)


def _edit(conn, did, out=None, into=None, qty=1, zone="main"):
    """A change made on the deck page, not pencilled: kept from the start."""
    from decksmith import edit as E
    if out:
        E.remove_card(conn, did, _oid(conn, out), qty, zone=zone)
    if into:
        E.add_card(conn, did, _oid(conn, into), qty, zone=zone)
    conn.commit()


def test_a_list_seed_from_a_deck_knows_its_original(conn, engine):
    orig = _original(conn)
    did = _of(conn, str(orig))                  # the request may send it as text
    assert brew.original(conn, did) == orig
    assert brew.originals(conn)[did] == orig
    s = brew.state(conn, did)
    assert s["original"]["id"] == orig and s["seed"]["deck"] == s["original"]["name"]
    assert brew.chip(conn, did)["original"]["id"] == orig
    card = _new(conn, {"kind": "card", "text": "", "card": THEORIST})
    pasted = _new(conn, {"kind": "list", "text": "4 Opt\n20 Island"})
    assert brew.original(conn, card) is None and brew.original(conn, pasted) is None
    assert brew.state(conn, card)["original"] is None


def test_apply_makes_the_original_the_brews_list_and_keeps_its_old_one(conn, engine):
    from decksmith import versions
    orig = _original(conn)
    did = _of(conn, orig)
    _edit(conn, did, out="Consider", into="Memory Deluge", qty=2)
    _edit(conn, did, out="Duress", into="Negate", zone="side")
    before = _held(conn, orig)
    p = brew.preview(conn, did)
    assert p["applied"] is False and p["conflict"] is None and p["changed"] == 3
    assert _held(conn, orig) == before, "a preview writes nothing"
    out = brew.apply(conn, did)
    assert out["applied"] is True and out["original"]["id"] == orig
    assert _held(conn, orig) == _held(conn, did)            # main AND side, Bo3
    [v] = versions.listing(conn, orig)
    assert v["reason"] == "replace" and v["label"].startswith("before applying ")
    assert {(c["oracle_id"], c["zone"]): c["quantity"]
            for c in versions.cards(conn, v["id"])} == \
        {(_oid(conn, n), z): q for (n, z), q in before.items()}
    mine = [x for x in versions.listing(conn, did) if x["reason"] == "applied"]
    assert len(mine) == 1 and mine[0]["label"].startswith("applied to apply probe")
    assert orig in engine.audited
    assert brew.state(conn, did)["status"] == "draft", "the brew stays open (D41)"


def test_a_bo1_brew_with_no_wishboard_leaves_the_originals_sideboard_alone(conn, engine):
    """D40, as D53 left it: a Bo1 brew holding no sideboard has nothing to
    offer there, so Apply does not wipe the original's."""
    orig = _original(conn)
    did = _of(conn, orig, bo=1)
    _edit(conn, did, out="Opt", into="Memory Deluge")
    _edit(conn, did, out="Negate", qty=2, zone="side")
    _edit(conn, did, out="Duress", zone="side")
    p = brew.preview(conn, did)
    assert p["side"] is False
    assert all(c["zone"] == "main" for c in p["changes"]["in"] + p["changes"]["out"])
    brew.apply(conn, did)
    assert _held(conn, orig, ("main",)) == _held(conn, did, ("main",))
    assert _held(conn, orig, ("side",)) == {("Negate", "side"): 2, ("Duress", "side"): 1}


def test_a_bo1_brew_carries_its_wishboard_back(conn, engine):
    """D53: the original's three sideboard cards fit a wishboard, so the Bo1
    brew holds them, and what the draft shows is what Apply writes."""
    orig = _original(conn)
    did = _of(conn, orig, bo=1)
    assert _held(conn, did, ("side",)) == {("Negate", "side"): 2, ("Duress", "side"): 1}
    _edit(conn, did, out="Duress", zone="side")
    p = brew.preview(conn, did)
    assert p["side"] is True
    assert {"name": "Duress", "qty": 1, "zone": "side"} in p["changes"]["out"]
    brew.apply(conn, did)
    assert _held(conn, orig, ("side",)) == {("Negate", "side"): 2}


def test_a_bo1_wishboard_holds_seven_and_a_swap_at_seven_is_fine(conn, engine):
    """D53's cap, counted as the turn leaves it: an eighth card is refused,
    a one-for-one swap at seven is not."""
    did = _new(conn, bo=1)
    _turn(conn, did, "go", Script("anthropic", [call("propose", add=[
        add("Tormod's Crypt", 4, zone="side"), add("Grafdigger's Cage", 3, zone="side")])],
        [say("ok")]))
    assert sum(_held(conn, did, ("side",)).values()) == 7
    script = Script("anthropic", [call("propose", add=[add("Pithing Needle", 1, zone="side")])],
                    [call("propose", add=[add("Pithing Needle", 1, zone="side")],
                          remove=[{"card": "Tormod's Crypt", "qty": 1, "zone": "side",
                                   "why": "swap"}])],
                    [say("ok")])
    _turn(conn, did, "more", script)
    first = script.seen[1]["messages"][-1]["result"]
    assert first["refused"][0]["reason"].startswith("a best-of-one wishboard holds 7")
    second = script.seen[2]["messages"][-1]["result"]
    assert not second["refused"] and second["size"]["wishboard"] == [7, 7, 7]
    assert _held(conn, did, ("side",))[("Pithing Needle", "side")] == 1


def test_apply_keeps_what_is_pencilled_and_not_what_was_struck(conn, engine):
    orig = _original(conn)
    did = _of(conn, orig)
    _turn(conn, did, "go", Script("anthropic", [call("propose", add=[
        add("Memory Deluge", 2), add("Fading Hope", 1)])], [say("ok")]))
    [b] = brew.state(conn, did)["batches"]
    brew.strike(conn, did, b["id"], _oid(conn, "Fading Hope"), "main")
    p = brew.preview(conn, did)
    assert p["pencilled"] == 2
    assert p["waiting"] == [{"sign": "+", "name": "Memory Deluge", "qty": 2, "zone": "main"}]
    brew.apply(conn, did)
    assert _held(conn, orig)[("Memory Deluge", "main")] == 2
    assert ("Fading Hope", "main") not in _held(conn, orig)
    assert brew.state(conn, did)["batches"][0]["status"] == "kept"
    assert brew.chip(conn, did)["pencilled"] == 0


def test_a_moved_original_is_a_conflict_until_forced(conn, engine):
    from decksmith import versions
    orig = _original(conn)
    did = _of(conn, orig)
    _edit(conn, did, out="Opt", into="Memory Deluge")
    _edit(conn, orig, out="Island", into="Plains", qty=2)       # "Update from list"
    moved = _held(conn, orig)
    out = brew.apply(conn, did)
    assert out["applied"] is False
    c = out["conflict"]
    assert c["from"].startswith("start: apply probe")
    assert c["in"] == [{"name": "Plains", "qty": 2, "zone": "main"}]
    assert c["out"] == [{"name": "Island", "qty": 2, "zone": "main"}]
    assert _held(conn, orig) == moved and versions.listing(conn, orig) == []
    assert brew.apply(conn, did, force=True)["applied"] is True
    assert _held(conn, orig) == _held(conn, did)


def test_a_second_apply_is_not_a_conflict_and_drift_reads_from_the_last(conn, engine):
    orig = _original(conn)
    did = _of(conn, orig)
    _edit(conn, did, out="Opt", into="Memory Deluge")
    assert brew.state(conn, did)["guide"]["drift"]["kind"] == "start"
    brew.apply(conn, did)
    d = brew.state(conn, did)["guide"]["drift"]
    assert d["kind"] == "applied" and d["changed"] == 0
    assert d["from"].startswith("list applied to apply probe")
    again = brew.preview(conn, did)
    assert again["conflict"] is None and again["changed"] == 0
    _edit(conn, did, out="Consider", into="Fading Hope")
    d = brew.state(conn, did)["guide"]["drift"]
    assert d["changed"] == 1 and d["in"] == [{"name": "Fading Hope", "qty": 1, "zone": "main"}]
    assert brew.apply(conn, did)["applied"] is True
    assert _held(conn, orig)[("Fading Hope", "main")] == 1


def test_two_brews_of_one_deck_do_not_silently_undo_each_other(conn, engine):
    orig = _original(conn)
    first, second = _of(conn, orig), _of(conn, orig)
    _edit(conn, first, out="Opt", into="Memory Deluge")
    _edit(conn, second, out="Consider", into="Fading Hope")
    assert brew.apply(conn, first)["applied"] is True
    out = brew.apply(conn, second)
    assert out["applied"] is False
    assert {"name": "Memory Deluge", "qty": 1, "zone": "main"} in out["conflict"]["in"]


def test_apply_refuses_a_brew_with_no_original_and_a_deleted_one_frees_its_brews(conn, engine):
    from decksmith import edit as E
    card = _new(conn, {"kind": "card", "text": "", "card": THEORIST})
    with pytest.raises(ValueError, match="nothing to apply it to"):
        brew.preview(conn, card)
    orig = _original(conn)
    did = _of(conn, orig)
    E.delete_deck(conn, orig)
    assert brew.original(conn, did) is None and did not in brew.originals(conn)
    with pytest.raises(ValueError):
        brew.apply(conn, did)
    assert brew.state(conn, did)["original"] is None


def test_brews_of_a_deck_and_the_open_ones(conn, engine):
    orig = _original(conn)
    a, b = _of(conn, orig), _of(conn, orig)
    _new(conn, {"kind": "list", "text": "4 Opt\n20 Island"})       # not of orig
    brew.update(conn, a, status="done")
    assert {x["deck_id"] for x in brew.brews_of(conn, orig)} == {a, b}
    assert [x["deck_id"] for x in brew.open_brews(conn, orig)] == [b]
    assert set(brew.brews_of(conn, orig)[0]) == {"deck_id", "name", "status", "updated_at"}
    assert brew.brews_of(conn, a) == []


def test_start_from_names_the_open_brew_and_copies_only_when_told(conn, engine):
    orig = _original(conn)
    open_one = _of(conn, orig)
    name = brew.state(conn, open_one)["deck"]["name"]
    did = _new(conn, {"kind": "idea", "text": "my apply probe deck, but faster"})
    script = Script("anthropic", [call("start_from", deck_id=orig)],
                    [call("start_from", deck_id=orig, separate=True)], [say("ok")])
    _turn(conn, did, "go", script)
    told = script.seen[1]["messages"][-1]["result"]
    assert told["not_started"] is True and told["open_brew"]["name"] == name
    assert name in told["note"] and "separate: true" in told["note"]
    assert script.seen[2]["messages"][-1]["result"]["ok"] is True
    assert brew.original(conn, did) == orig


def test_the_next_turn_hears_about_an_apply_once(conn, engine):
    orig = _original(conn)
    did = _of(conn, orig)
    _edit(conn, did, out="Opt", into="Memory Deluge")
    brew.apply(conn, did)
    ctx = brew.turn_setup(conn, did, "next")["system"][1]["text"]
    assert "The player APPLIED this draft (applied to apply probe" in ctx
    assert "since list applied to apply probe" not in ctx, "no drift, no drift words"
    _turn(conn, did, "next", Script("anthropic", [say("ok")]))
    ctx = brew.turn_setup(conn, did, "and again")["system"][1]["text"]
    assert "APPLIED" not in ctx


def test_the_models_library_leaves_out_a_brew_of_a_deck(conn, engine):
    from decksmith import measure
    orig = _original(conn)
    copy_ = _of(conn, orig)
    own = _new(conn, {"kind": "card", "text": "", "card": THEORIST})
    ids = {d["id"] for d in measure.my_decks(conn)["decks"]}
    assert orig in ids and own in ids and copy_ not in ids


def test_the_apply_payloads_match_the_types_the_page_reads(conn, engine):
    orig = _original(conn)
    did = _of(conn, orig)
    _edit(conn, did, out="Opt", into="Memory Deluge")
    _turn(conn, did, "go", Script("anthropic", [call("propose", add=[add("Fading Hope", 1)])],
                                  [say("ok")]))
    _edit(conn, orig, out="Island", into="Plains")
    p = brew.preview(conn, did)
    assert set(p) == _ts_fields("BrewApply")
    assert set(p["original"]) == _ts_fields("DeckRef")
    assert set(p["conflict"]) == {"from", "in", "out"}
    assert set(p["waiting"][0]) == {"sign", "name", "qty", "zone"}
    assert set(brew.state(conn, did)["guide"]["drift"]) == _ts_fields("BrewDrift")
    assert set(brew.chip(conn, did)) == _ts_fields("BrewChip")
    assert set(brew.brews_of(conn, orig)[0]) == _ts_fields("BrewOf")
    import json
    json.dumps(brew.apply(conn, did, force=True))


# ------------------------------------------- pasted lists (brew-import.md)
#
# D45-D49: a decklist pasted into a message is read once on the server, kept
# in `brew_list`, and the model reads a summary where it sat. Whose it is, the
# model says with a write: start_from(list) saves it to Decks and starts from
# it; add_to_field files it in the member's own field (D47).

IZZET = """Deck
4 Ornithopter
4 Memnite
4 Mox Amber
4 Springleaf Drum
4 Pinnacle Emissary
4 Weapons Manufacturing
3 Ravenous Robots
2 Metallic Rebuke
4 Steam Vents
3 Spirebluff Canal
1 Fiery Islet
4 Darksteel Citadel
4 Island
4 Thoughtcast
4 Frogmite
3 Myr Enforcer
4 Seat of the Synod

Sideboard
2 Grafdigger's Cage
3 Tormod's Crypt"""

ASK = "Help me beef up this deck, it folds to graveyard decks.\n\n" + IZZET


def _list_text(conn, deck_id) -> str:
    rows = conn.execute("""SELECT dc.quantity, c.name, dc.zone FROM deck_card dc
                            JOIN card c USING(oracle_id) WHERE dc.deck_id=?
                            ORDER BY dc.zone, c.name""", (deck_id,)).fetchall()
    main = [f"{q} {n}" for q, n, z in rows if z == "main"]
    side = [f"{q} {n}" for q, n, z in rows if z == "side"]
    return "Deck\n" + "\n".join(main) + ("\n\nSideboard\n" + "\n".join(side) if side else "")


def test_find_lists_keeps_the_words_and_reads_the_list(conn):
    from decksmith import edit
    r = edit.find_lists(conn, ASK + "\n\nAlso I'd add 4 Lightning Bolt?", "historic")
    assert [("list" in p) for p in r["parts"]] == [False, True, False]
    assert r["parts"][0]["text"].startswith("Help me beef up")
    (l,) = r["lists"]
    assert (l["main"], l["side"], l["unresolved"]) == (60, 5, [])
    # One line in a sentence is not a list; a column of nonsense is a near miss.
    assert edit.find_lists(conn, "I'd add 4 Lightning Bolt", "historic")["lists"] == []
    junk = "\n".join(f"{i} Blorbo the {i}th" for i in range(1, 12))
    r = edit.find_lists(conn, junk, "historic")
    assert r["lists"] == [] and r["near"][0]["lines"] == 11


def test_a_pasted_list_is_read_once_and_the_model_reads_a_summary(conn, engine):
    did = _new(conn, {"kind": "idea", "text": ASK})
    # Named from the words, not "Deck 4 Ornithopter 4 Memnite…".
    assert conn.execute("SELECT name FROM deck WHERE id=?", (did,)).fetchone()[0] \
        .startswith("Help me beef up")
    model = Script("anthropic", [say("Whose deck is this?")])
    _turn(conn, did, ASK, model)
    heard = model.seen[0]["messages"][-1]["text"]
    assert "[PASTED LIST A" in heard and "60 main, 5 sideboard" in heard
    assert "4 Ornithopter" not in heard
    s = brew.state(conn, did)
    you = s["messages"][0]
    assert "⟦list A⟧" in you["text"] and "4 Ornithopter" not in you["text"]
    (l,) = you["lists"]
    assert (l["label"], l["main"], l["side"], l["role"]) == ("A", 60, 5, None)
    assert {"name": "Ornithopter", "qty": 4, "zone": "main"} in l["cards"]
    # Every later turn's context names it, and history stays a summary.
    _turn(conn, did, "it's mine", Script("anthropic", [say("ok")]))
    ctx = brew.turn_setup(conn, did, "and?")
    assert "PASTED LISTS" in ctx["system"][1]["text"]
    assert all("4 Ornithopter" not in m["text"] for m in ctx["history"])


def test_starting_from_a_pasted_list_saves_it_first_then_keeps_it(conn, engine):
    did = _new(conn, {"kind": "idea", "text": ASK}, bo=1)
    _turn(conn, did, ASK, Script("anthropic",
                                 [call_args("start_from", {"list": "A", "name": "Izzet Affinity"})],
                                 [say("Saved and started.")]))
    saved = conn.execute("SELECT deck_ref, role FROM brew_list WHERE deck_id=?",
                         (did,)).fetchone()
    assert saved["role"] == "mine" and saved["deck_ref"]
    _MADE.append(saved["deck_ref"])
    # Five sideboard cards fit a Bo1 wishboard (D53): the draft keeps them.
    assert _qty(conn, saved["deck_ref"], "Tormod's Crypt", "side") == 3
    assert _qty(conn, did, "Ornithopter") == 4
    assert _qty(conn, did, "Tormod's Crypt", "side") == 3    # fits a wishboard (D53)
    assert not conn.execute("SELECT 1 FROM brew_batch WHERE deck_id=?", (did,)).fetchone()
    seed = json.loads(conn.execute("SELECT seed FROM brew WHERE deck_id=?",
                                   (did,)).fetchone()[0])
    assert seed["kind"] == "list" and seed["deck_id"] == saved["deck_ref"]
    assert seed["list"] == "A"
    name = conn.execute("SELECT name FROM deck WHERE id=?", (did,)).fetchone()[0]
    assert name.startswith("Izzet Affinity") and name.endswith("(brew)")
    assert brew.original(conn, did) == saved["deck_ref"]
    (l,) = brew.state(conn, did)["messages"][0]["lists"]
    assert l["role"] == "mine" and l["saved"]["deck_id"] == saved["deck_ref"]


def test_a_pasted_list_that_is_one_of_your_decks_is_not_copied(conn, engine):
    src = _a_modern_deck(conn)
    text = "Rebuild this one\n\n" + _list_text(conn, src["id"])
    did = _new(conn, {"kind": "idea", "text": text}, fmt="modern")
    model = Script("anthropic", [call("start_from", list="A")], [say("That's yours.")])
    before = conn.execute("SELECT COUNT(*) FROM deck").fetchone()[0]
    _turn(conn, did, text, model)
    result = next(m for m in model.seen[1]["messages"] if m["role"] == "tool")["result"]
    assert result["not_started"] and result["same_as"]["deck_id"] == src["id"]
    assert result["same_as"]["same"]
    assert conn.execute("SELECT COUNT(*) FROM deck").fetchone()[0] == before
    assert not conn.execute("SELECT 1 FROM deck_card WHERE deck_id=?", (did,)).fetchone()
    # Said plainly that it is separate: then it is saved.
    _turn(conn, did, "keep it separate", Script(
        "anthropic", [call("start_from", list="A", separate=True)], [say("Saved.")]))
    ref = conn.execute("SELECT deck_ref FROM brew_list WHERE deck_id=?", (did,)).fetchone()[0]
    assert ref and ref != src["id"]
    _MADE.append(ref)


def test_a_deck_you_face_goes_in_your_own_field(conn, engine):
    text = "New deck I keep losing to on ladder, how do I beat it?\n\n" + IZZET
    did = _new(conn, {"kind": "idea", "text": text})
    try:
        _turn(conn, did, text, Script("anthropic",
                                      [call_args("add_to_field", {"list": "A", "name": "Izzet Affinity"})],
                                      [say("Filed. Which deck do you want to beat it with?")]))
        row = conn.execute("SELECT * FROM field_deck WHERE brew_id=?", (did,)).fetchone()
        assert (row["format"], row["name"], row["source"], row["complete"]) == \
            ("historic", "Izzet Affinity", "paste", 1)
        l = conn.execute("SELECT role, field_ref FROM brew_list WHERE deck_id=?",
                         (did,)).fetchone()
        assert l["role"] == "theirs" and l["field_ref"] == row["id"]
        ctx = tools.Ctx(conn=conn, deck_id=did, fmt="historic", bo=3)
        mine = tools.call(ctx, "field", {}).get("yours") or []
        assert any(f["id"] == row["id"] and f["cards"] == 60 for f in mine)
        # It cannot then be started from as theirs to rebuild.
        res = brew._check_start_list(conn, {"deck_id": did, "bo": 3, "format": "historic"},
                                     {"start_from": None, "batch": {"add": []}},
                                     {"list": "A"})
        assert "error" in res
        # Compare reads both the pasted list and the field deck.
        cmp = tools.call(ctx, "compare", {"a": "list:A", "b": f"field:{row['id']}"})
        assert "error" not in cmp, cmp
    finally:
        conn.execute("DELETE FROM field_deck WHERE brew_id=?", (did,))
        conn.commit()


def test_a_list_from_a_turn_that_never_landed_is_dropped(conn, engine):
    did = _new(conn)
    brew.turn_setup(conn, did, ASK)            # the stream never ran
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM brew_list WHERE deck_id=?",
                        (did,)).fetchone()[0] == 1
    plan = brew.turn_setup(conn, did, "never mind that")
    assert conn.execute("SELECT COUNT(*) FROM brew_list WHERE deck_id=?",
                        (did,)).fetchone()[0] == 0
    assert plan["said"] == "never mind that"


def test_pasted_list_lookup_names_the_closest_deck(conn, engine):
    did = _new(conn, {"kind": "idea", "text": ASK})
    _turn(conn, did, ASK, Script("anthropic", [say("ok")]))
    ctx = tools.Ctx(conn=conn, deck_id=did, fmt="historic", bo=3)
    r = tools.call(ctx, "pasted_list", {"label": "a"})
    assert r["label"] == "A" and r["main"] == 60 and r["where"] == "not placed yet"
    assert "error" in tools.call(ctx, "pasted_list", {"label": "Z"})


def test_a_deck_named_in_words_goes_in_the_field_and_counts_mentions(conn, engine):
    """D54: "Goblins, elves, weenie white ... are what I see the most" has no
    list, but the field takes it -- a name, the cards that anchor it, and how
    often it was reported. The same name again is the same deck seen again."""
    did = _new(conn)
    try:
        _turn(conn, did, "I keep seeing elves", Script("anthropic",
              [call_args("add_to_field", {"name": "Elves"})], [say("Noted.")]))
        row = conn.execute("""SELECT * FROM field_deck WHERE source='said'
                               AND brew_id=?""", (did,)).fetchone()
        assert (row["name"], row["complete"], row["mentions"]) == ("Elves", 0, 1)
        assert json.loads(row["cards"]) == []
        _turn(conn, did, "elves again, Llanowar Elves every game", Script("anthropic",
              [call_args("add_to_field", {"name": "elves", "cards": ["Llanowar Elves"]})],
              [say("Seen again.")]))
        rows = conn.execute("SELECT * FROM field_deck WHERE source='said' AND brew_id=?",
                            (did,)).fetchall()
        assert len(rows) == 1 and rows[0]["mentions"] == 2
        assert [c["name"] for c in json.loads(rows[0]["cards"])] == ["Llanowar Elves"]
        ctx = tools.Ctx(conn=conn, deck_id=did, fmt="historic", bo=3)
        # `.get`: MTGA-log opponents come grouped by name (D56, `brew.log_groups`)
        # and carry no id. This ran on a copy of a user file with no log rows
        # until Chris's first upload on 2026-11-05 put 7 Historic matches in it,
        # and `f["id"]` raised KeyError on the first group.
        mine = [f for f in tools.call(ctx, "field", {}).get("yours", [])
                if f.get("id") == rows[0]["id"]]
        assert mine and mine[0]["key_cards"] == ["Llanowar Elves"]
        assert mine[0]["mentions"] == 2 and "cards" not in mine[0]
        # A named deck is not a list: compare refuses rather than measure 1 card.
        cmp = tools.call(ctx, "compare", {"a": f"field:{rows[0]['id']}", "b": "draft"})
        assert "deck they named" in cmp["error"]
        # A key card that does not exist is refused, not filed.
        script = Script("anthropic", [call_args("add_to_field",
                                                {"name": "Jund", "cards": ["Not A Real Card"]})],
                        [say("ok")])
        _turn(conn, did, "jund too", script)
        assert "no card called" in script.seen[1]["messages"][-1]["result"]["error"]
    finally:
        conn.execute("DELETE FROM field_deck WHERE brew_id=?", (did,))
        conn.commit()
