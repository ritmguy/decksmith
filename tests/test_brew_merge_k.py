"""Lane K of the brew merge (plans/brew-merge-build.md section 7): Ask on the
engine's tool loop, read-only, and its `handoff` to Brew (M4).

Ask never writes. It gets Brew's READ lookups and one tool of its own,
`handoff`, which checks a change the person agreed to and streams it as a
typed `{"handoff"}` event -- never as text on `delta`, where the drawer would
print it as the answer. The brew is made only when the person presses the
button, by `POST /api/brew` (lane E1's half, tested in test_brew_merge_e1).

The model is a SCRIPT, so every test is offline. The decks are fixtures made
here and deleted after; the corpus is the conftest's copy.
"""
import copy
import json
import threading
import time
from dataclasses import replace

import pytest

from decksmith import advisor, brew, db, edit as E, tools as T

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

from test_brew import _ts_fields, call, call_args, say, think  # noqa: E402

MEREN = "Meren of Clan Nel Toth"          # B G
_MADE: list[int] = []

COMMANDER_READS = ["card", "search", "reach", "measure", "manabase", "my_decks",
                   "deck", "compare"]


class Ask:
    """A provider whose model is a list of steps, one per model call, that
    also records the tools each call was OFFERED (test_brew's Script does
    not). A step that holds `{"type": "truncated"}` stops on `max_tokens`."""

    tool_dialect = "anthropic"

    def __init__(self, *steps, name="scripted"):
        self.name, self.steps = name, list(steps)
        self.usage: list[dict] = []
        self.seen: list[dict] = []

    def tool_events(self, system, messages, tools_, max_tokens):
        i = len(self.seen)
        self.seen.append({"system": copy.deepcopy(system), "messages": copy.deepcopy(messages),
                          "tools": [t["name"] for t in tools_], "schemas": tools_,
                          "max_tokens": max_tokens})
        self.usage.append(advisor.usage_row(self.name, "scripted", 10, 5))
        step = self.steps[min(i, len(self.steps) - 1)]
        called = cut = False
        for ev in step:
            if ev == "DIE":
                raise RuntimeError(f"{self.name} died")
            called = called or ev["type"] == "tool_call"
            cut = cut or ev["type"] == "truncated"
            yield ev
        yield {"type": "stop", "reason": "max_tokens" if cut
               else "tool_use" if called else "end_turn"}


@pytest.fixture
def conn():
    c = db.connect()
    yield c
    for did in _MADE:
        c.execute("DELETE FROM finding WHERE deck_id=?", (did,))
        c.execute("DELETE FROM deck WHERE id=?", (did,))
    c.commit()
    c.close()
    _MADE.clear()


def _oid(conn, name):
    return conn.execute("SELECT oracle_id FROM card WHERE name=? AND layout <> 'token'",
                        (name,)).fetchone()[0]


def _deck(conn, fmt: str, cards: list[tuple[str, str, int]]) -> int:
    did = E.create_deck(conn, f"K fixture {time.monotonic_ns()}", fmt)
    _MADE.append(did)
    conn.executemany("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
                     [(did, _oid(conn, n), z, q) for n, z, q in cards])
    conn.commit()
    return did


def _meren(conn) -> int:
    """100 cards, led by Meren: what the mockup's Ask panel talks about."""
    return _deck(conn, "commander", [(MEREN, "commander", 1), ("Gift of Paradise", "main", 1),
                                     ("Sol Ring", "main", 1), ("Swamp", "main", 49),
                                     ("Forest", "main", 48)])


def _historic(conn) -> int:
    return _deck(conn, "historic", [("Opt", "main", 4), ("Island", "main", 56)])


def _ask(conn, did, provider, question="why is my mana struggling?", history=None):
    return list(advisor.ask_events(conn, did, question, history, provider=provider))


def _hand(**over):
    args = {"summary": "4 turns about the mana",
            "agreed": {"add": [{"name": "arcane signet", "qty": 1},
                               {"name": "Talisman of Resilience", "qty": 1}],
                       "remove": [{"name": "Gift of Paradise", "qty": 1},
                                  {"name": "Swamp", "qty": 1}]},
            "said": ["keep 37 lands"], "readings": ["the six five-drops are the problem"]}
    return call("handoff", **{**args, **over})


def _result(provider, step):
    """The tool result the model read at the start of call `step`."""
    return provider.seen[step]["messages"][-1]["result"]


# ------------------------------------------------------------ what is offered

def test_ask_is_offered_the_reads_and_the_handoff_and_no_write_tool(conn):
    """M4: Ask never writes. A Commander deck gets the eight reads; a 60-card
    deck adds the field's two, in Brew's order; neither gets `propose` or any
    other write tool, and `handoff` is Ask's own, not the registry's."""
    p = Ask([say("ok")])
    _ask(conn, _meren(conn), p)
    assert p.seen[0]["tools"] == COMMANDER_READS + ["handoff"]
    q = Ask([say("ok")])
    _ask(conn, _historic(conn), q)
    assert q.seen[0]["tools"] == ["card", "search", "reach", "field", "archetype",
                                  *COMMANDER_READS[3:], "handoff"]
    for offered in (p.seen[0]["tools"], q.seen[0]["tools"]):
        assert not [n for n in offered if n in T.TOOLS and T.TOOLS[n].writes]
        assert "propose" not in offered and "pasted_list" not in offered
    assert "handoff" not in T.TOOLS and "handoff" not in brew.frame_tools("commander")
    # The schema is the contract's `Handoff`, field for field.
    schema = next(s for s in p.seen[0]["schemas"] if s["name"] == "handoff")["input_schema"]
    assert set(schema["properties"]) == _ts_fields("Handoff")
    assert set(schema["properties"]["agreed"]["properties"]) == {"add", "remove"}
    assert set(schema["properties"]["agreed"]["properties"]["add"]["items"]["properties"]) \
        == _ts_fields("CardQty")


def test_a_write_tool_called_from_memory_is_answered_and_writes_nothing(conn):
    did = _meren(conn)
    before = conn.execute("SELECT oracle_id, zone, quantity FROM deck_card WHERE deck_id=?"
                          " ORDER BY 1, 2", (did,)).fetchall()
    brews = conn.execute("SELECT COUNT(*) FROM brew").fetchone()[0]
    p = Ask([call("propose", add=[{"card": "Arcane Signet", "qty": 1, "zone": "main",
                                   "package": "Ramp", "kind": "mana", "why": "x"}])],
            [say("I can't change the deck.")])
    evs = _ask(conn, did, p)
    assert "no 'propose' tool" in _result(p, 1)["error"]
    assert {"delta": "I can't change the deck."} in evs
    assert not any("handoff" in e for e in evs)
    assert conn.execute("SELECT oracle_id, zone, quantity FROM deck_card WHERE deck_id=?"
                        " ORDER BY 1, 2", (did,)).fetchall() == before
    assert conn.execute("SELECT COUNT(*) FROM brew").fetchone()[0] == brews


def test_the_prompt_says_ask_cannot_change_the_deck_and_hands_off(conn):
    p = Ask([say("ok")])
    did = _meren(conn)
    _ask(conn, did, p, history=[{"role": "user", "content": "hi"},
                                {"role": "assistant", "content": "hello"},
                                {"role": "bogus", "content": "dropped"}])
    sent = p.seen[0]
    first = sent["system"][0]["text"]
    assert first.startswith(advisor.PREAMBLE)
    assert "YOU CANNOT CHANGE THIS DECK" in first and "call `handoff`" in first
    assert "`field`" not in first, "a Commander deck is not told of tools it lacks"
    # The deck's context as before: cached, the deck measured, the corpus around it.
    assert all(b.get("cache_control") for b in sent["system"][:3])
    assert "AUDIT FINDINGS" in sent["system"][1]["text"]
    assert [(m["role"], m["text"]) for m in sent["messages"]] == [
        ("user", "hi"), ("assistant", "hello"), ("user", "why is my mana struggling?")]
    assert sent["max_tokens"] == advisor.MAX_ANSWER_TOKENS


# ------------------------------------------------------------------ handoff

def test_a_handoff_streams_its_typed_event_and_never_its_json(conn):
    p = Ask([say("That changes the deck, so it's Brew's job."), _hand()],
            [say("Brew will make the change, starting from what we settled here.")])
    evs = _ask(conn, _meren(conn), p)
    hands = [e["handoff"] for e in evs if "handoff" in e]
    assert hands == [{"summary": "4 turns about the mana",
                      "agreed": {"add": [{"name": "Arcane Signet", "qty": 1},
                                         {"name": "Talisman of Resilience", "qty": 1}],
                                 "remove": [{"name": "Gift of Paradise", "qty": 1},
                                            {"name": "Swamp", "qty": 1}]},
                      "said": ["keep 37 lands"],
                      "readings": ["the six five-drops are the problem"]}]
    assert set(hands[0]) == _ts_fields("Handoff")
    i = next(k for k, e in enumerate(evs) if "handoff" in e)
    assert evs[i - 1] == {"tool": "handoff", "summary": "handing the change to Brew"}
    text = "".join(e.get("delta", "") for e in evs)
    assert "Brew will make the change" in text
    for leak in ('"agreed"', '"summary"', "{", "Talisman of Resilience"):
        assert leak not in text, f"the handoff leaked into the answer: {leak}"
    assert _result(p, 1)["ok"] is True
    assert not any(e.get("done") for e in evs), "done is the route's"


def test_an_unknown_or_illegal_card_is_refused_back_to_the_model(conn):
    """One bad card refuses the whole handoff, so the button never offers a
    change other than the one agreed; the model hears why, and a fixed call
    in the same answer streams."""
    p = Ask([_hand(agreed={"add": [{"name": "Arcane Signett", "qty": 1},
                                   {"name": "Mana Crypt", "qty": 1},
                                   {"name": "Counterspell", "qty": 1},
                                   {"name": "Sol Ring", "qty": 1}],
                           "remove": [{"name": "Lightning Greaves", "qty": 1},
                                      {"name": "Swamp", "qty": 60}]})],
            [_hand()], [say("Brew will make it.")])
    evs = _ask(conn, _meren(conn), p)
    first = _result(p, 1)
    assert "Nothing was handed to Brew" in first["error"]
    why = {r["card"]: r["reason"] for r in first["refused"]}
    assert "no card by that name" in why["Arcane Signett"]
    assert "banned" in why["Mana Crypt"].lower()
    assert why["Counterspell"].startswith("outside the commander's colour identity (BG)")
    assert "Commander allows 1" in why["Sol Ring"]
    assert why["Lightning Greaves"] == "not in this deck"
    assert why["Swamp"] == "the deck holds 49, not 60"
    assert _result(p, 2)["ok"] is True
    assert len([e for e in evs if "handoff" in e]) == 1


def test_a_60_card_handoff_is_checked_against_its_own_format(conn):
    did = _historic(conn)
    p = Ask([_hand(agreed={"add": [{"name": "Sol Ring", "qty": 1}, {"name": "Opt", "qty": 1}],
                           "remove": []})], [say("No.")])
    _ask(conn, did, p)
    why = {r["card"]: r["reason"] for r in _result(p, 1)["refused"]}
    assert why == {"Sol Ring": "not legal in Historic",
                   "Opt": "5 copies — Historic allows 4"}
    # A swap that keeps the count is fine: the copy limit reads the deck as
    # the change LEAVES it.
    q = Ask([_hand(agreed={"add": [{"name": "Consider", "qty": 2}],
                           "remove": [{"name": "Opt", "qty": 2}]})], [say("ok")])
    evs = _ask(conn, did, q)
    assert [e["handoff"]["agreed"] for e in evs if "handoff" in e] == [
        {"add": [{"name": "Consider", "qty": 2}], "remove": [{"name": "Opt", "qty": 2}]}]


def test_a_list_sent_as_json_text_is_read_as_the_list(conn):
    """The live model sent `readings` as one JSON string (2026-11-06), and the
    card printed it raw. A plain string stays one line, commas and all."""
    readings = ["Black is the strained colour: 29 sources, 40 wanted", "Foul Orchard is weak"]
    p = Ask([_hand(readings=json.dumps(readings), said="keep 37 lands, and the curve")],
            [say("ok")])
    [h] = [e["handoff"] for e in _ask(conn, _meren(conn), p) if "handoff" in e]
    assert h["readings"] == readings
    assert h["said"] == ["keep 37 lands, and the curve"]


def test_a_commander_handoff_that_moves_the_count_says_so(conn):
    p = Ask([_hand(agreed={"add": [{"name": "Arcane Signet", "qty": 1}], "remove": []})],
            [say("ok")])
    _ask(conn, _meren(conn), p)
    assert _result(p, 1)["size"] == ("this leaves the deck at 101 of 100 cards: "
                                     "Brew will need 1 more cut")


def test_what_ask_hands_off_is_what_brew_create_accepts(conn):
    """The two halves of M4 meet at `from_ask`: the event's Handoff, sent back
    by the page with the transcript, starts a brew holding the `'ask'` row
    (lane E1's side)."""
    did = _meren(conn)
    p = Ask([_hand()], [say("Brew will make it.")])
    hand = next(e["handoff"] for e in _ask(conn, did, p) if "handoff" in e)
    made = brew.create(conn, {"kind": "list", "text": "", "deck_id": did}, "commander",
                       from_ask={"transcript": [{"role": "user", "content": "swap them"},
                                                {"role": "assistant", "content": "Brew will."}],
                                 "handoff": hand})
    _MADE.append(made)
    [m] = brew.state(conn, made)["messages"]
    assert m["role"] == "ask" and m["handoff"] == hand


# ------------------------------------------------------------ the answer

def test_ask_with_lookups_still_answers(conn):
    did = _meren(conn)
    p = Ask([call_args("card", {"name": "Sol Ring"}), call("measure"),
             call("compare", a="draft", b=f"deck:{did}")],
            [say("Sol Ring is in already; the curve is the problem.")])
    evs = _ask(conn, did, p)
    tools_ = [(e["tool"], e["summary"]) for e in evs if "tool" in e]
    assert tools_[:2] == [("card", "looking up Sol Ring"), ("measure", "measuring this deck")]
    assert tools_[2][1].startswith("comparing this deck with")
    results = {m["name"]: m["result"] for m in p.seen[1]["messages"] if m["role"] == "tool"}
    assert results["card"]["name"] == "Sol Ring"
    assert results["measure"]["deck"]["id"] == did and "error" not in results["measure"]
    assert "error" not in results["compare"]
    assert evs[-1] == {"delta": "Sol Ring is in already; the curve is the problem."}


def test_max_steps_is_honoured(conn):
    p = Ask([call("my_decks")])
    evs = _ask(conn, _meren(conn), p)
    assert len(p.seen) == advisor.ASK_MAX_STEPS == 8
    assert evs[-1] == {"error": advisor.ASK_CAPPED}


def test_truncation_and_thinking_keep_their_slots(conn):
    """The two traps of the old route, kept: a cut-off answer is SAID, after
    its text, and reasoning never rides on `delta`."""
    p = Ask([think("weighing ramp"), say("add ramp"), {"type": "truncated"}])
    evs = _ask(conn, _meren(conn), p)
    assert evs == [{"thinking": "weighing ramp"}, {"delta": "add ramp"},
                   {"error": advisor.ASK_TRUNCATED}]


def test_a_turn_with_nothing_said_falls_through_the_chain(conn):
    """A whole answer is retried down a provider chain, like a Brew turn:
    every lookup is a read and a handoff only a check, so nothing was done
    twice. The page hears `stage: retry` and drops what the first showed."""
    dead = Ask([say("Half an"), "DIE"], name="first")
    ok = Ask([_hand()], [say("Brew will make it.")], name="second")
    evs = _ask(conn, _meren(conn), advisor.FallbackProvider([dead, ok]))
    assert {"stage": "retry", "provider": "second"} in evs
    assert len([e for e in evs if "handoff" in e]) == 1
    silent = Ask([think("hm")], name="silent")
    with pytest.raises(RuntimeError, match="no answer"):
        _ask(conn, _meren(conn), silent)


def test_a_provider_without_the_tool_seam_still_answers(conn):
    class Plain:
        def stream(self, system, messages, max_tokens):
            self.system = system
            yield "a plain answer"

    p = Plain()
    assert _ask(conn, _meren(conn), p) == [{"delta": "a plain answer"}]
    assert "YOU CANNOT CHANGE THIS DECK" not in p.system[0]["text"], (
        "a provider offered no tools is not told to call one")


def test_the_lookups_run_on_a_query_only_connection(conn, monkeypatch):
    """Ask never writes, as the database's rule: every lookup's connection is
    `query_only` for the turn, and a borrowed one is given back as it was."""
    seen = []

    def spy(ctx):
        seen.append(ctx.conn.execute("PRAGMA query_only").fetchone()[0])
        with pytest.raises(Exception, match="readonly|read-only|query_only"):
            ctx.conn.execute("UPDATE deck SET name='x' WHERE id=?", (ctx.deck_id,))
        return {"decks": []}

    monkeypatch.setitem(T.TOOLS, "my_decks", replace(T.TOOLS["my_decks"], fn=spy))
    _ask(conn, _meren(conn), Ask([call("my_decks")], [say("ok")]))
    assert seen == [1]
    assert conn.execute("PRAGMA query_only").fetchone()[0] == 0


# ------------------------------------------------------------------ the route

@pytest.fixture
def asker(monkeypatch, tmp_path):
    """One empty member with a 100-card Meren deck, and the route's provider."""
    from fastapi.testclient import TestClient
    from decksmith import auth
    from web import app as webapp
    monkeypatch.setattr(db, "USERS_DIR", tmp_path)
    db.create_user("asker")
    c = db.connect("asker")
    did = E.create_deck(c, "Meren of Clan Nel Toth", "commander")
    c.executemany("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
                  [(did, _oid(c, n), z, q) for n, z, q in
                   [(MEREN, "commander", 1), ("Gift of Paradise", "main", 1),
                    ("Swamp", "main", 50), ("Forest", "main", 48)]])
    c.commit()
    c.close()
    client = TestClient(webapp.app)
    client.cookies.set("ws_session", auth.issue("asker", auth.epoch(db.connect("asker"))))
    monkeypatch.setattr(webapp.advisor, "available", lambda: True)
    return client, did, webapp


def _sse(r) -> list[dict]:
    return [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]


def test_the_route_streams_the_handoff_read_only_and_pinned(asker, monkeypatch):
    client, did, webapp = asker
    p = Ask([call("my_decks")], [say("Swap them, then."), _hand()], [say("Brew will make it.")])
    monkeypatch.setattr(webapp.advisor, "default_provider", lambda effort=None: p)
    opened = []
    real_conn = webapp._conn
    monkeypatch.setattr(webapp, "_conn", lambda user, readonly=True: (
        opened.append(readonly), real_conn(user, readonly))[1])
    where = []

    def spy(ctx):
        where.append((threading.get_ident(),
                      ctx.conn.execute("PRAGMA query_only").fetchone()[0]))
        return {"decks": []}

    monkeypatch.setitem(T.TOOLS, "my_decks", replace(T.TOOLS["my_decks"], fn=spy))
    count = lambda c, t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]  # noqa: E731
    c = db.connect("asker")
    before = {t: count(c, t) for t in ("deck", "deck_card", "brew", "brew_turn")}
    stamp = c.execute("SELECT updated_at FROM deck WHERE id=?", (did,)).fetchone()[0]
    c.close()

    r = client.post(f"/api/deck/{did}/ask", json={"question": "swap Gift for Signet?",
                                                  "history": []})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    evs = _sse(r)
    assert evs[-1] == {"done": True}
    assert {"tool": "my_decks", "summary": "looking through your decks"} in evs
    [hand] = [e["handoff"] for e in evs if "handoff" in e]
    assert hand["agreed"]["remove"][0]["name"] == "Gift of Paradise"
    assert "{" not in "".join(e.get("delta", "") for e in evs)
    # Read-only: the request's connection is `_conn`'s, never `_writable`;
    # the lookups ran on the pinned stream thread, on a query_only connection;
    # and an Ask that handed off made no brew and touched no card.
    assert opened == [True]
    assert where and where[0][0] != threading.get_ident() and where[0][1] == 1
    c = db.connect("asker")
    try:
        assert {t: count(c, t) for t in before} == before
        assert c.execute("SELECT updated_at FROM deck WHERE id=?", (did,)).fetchone()[0] == stamp
        rows = c.execute("SELECT route, COUNT(*) FROM llm_usage GROUP BY route").fetchall()
    finally:
        c.close()
    assert [tuple(x) for x in rows] == [("ask", 3)]


def test_the_route_is_absent_without_a_provider(asker, monkeypatch):
    """Graceful absence: no provider, no Ask, so no handoff button can exist."""
    client, did, webapp = asker
    monkeypatch.setattr(webapp.advisor, "available", lambda: False)
    assert client.get(f"/api/deck/{did}").json()["llm"] is False
    assert client.post(f"/api/deck/{did}/ask", json={"question": "hi"}).status_code == 503
