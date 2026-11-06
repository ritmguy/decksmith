"""Keep all (plans/brew-merge.md M11, Chris 2026-11-05): keeping what is
pencilled without sending a message. A batch used to be kept only by the
member's NEXT message (D11), so after Build the rest a member who just left
never kept it.

What is pinned here is that the button and the message are ONE keep
(`brew._keep_open`): the draft after Keep all is the draft the next message
would have left, struck cards stay out, M9's over-the-limit risk is recorded
the same way, and the next message still tells the model what was struck.
Offline: the model is `test_brew.Script`, measure and audit its fakes.
"""
import pytest

from decksmith import brew, db

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

from test_brew import (Script, _new, _oid, _qty, _turn, add, call,  # noqa: E402,F401
                       conn, engine, say)
from test_brew_merge_e1 import MEREN, _cmdr  # noqa: E402
from test_web_brew import THEORIST, _brew as _web_brew, _deck, _state, pod  # noqa: E402,F401
from web import app as webapp  # noqa: E402

# The engine as it is, before the pod fixture fakes it.
REAL = {n: getattr(brew, n) for n in ("create", "state", "keep")}

# What two brews built the same way still differ in: their ids and clocks.
_IDS = {"id", "batch_id", "batch", "turn_id", "at", "raised_at", "overruled_at"}


def _scrub(x):
    if isinstance(x, dict):
        return {k: (bool(v) if k == "reraised_at" else _scrub(v))
                for k, v in x.items() if k not in _IDS}
    if isinstance(x, list):
        return [_scrub(v) for v in x]
    return x


def _draft(conn, did) -> dict:
    """The draft as the page draws it, minus what is not the draft: the
    deck's name (two brews of one seed are named apart) and the transcript."""
    s = brew.state(conn, did)
    return _scrub({k: s[k] for k in ("packages", "batches", "risks", "guide", "strip",
                                     "empty", "wincons", "bill", "price", "wildcards")})


def _since(plan) -> str:
    ctx = plan["system"][1]["text"]
    return ctx.split("SINCE YOUR LAST ANSWER:", 1)[1] if "SINCE YOUR LAST ANSWER:" in ctx else ""


def _proposed(conn) -> tuple[int, int]:
    """A 60-card brew whose one batch adds two Opt and three Consider and
    takes two Islands out, with the Islands' removal struck: they stay in."""
    did = _new(conn, {"kind": "list", "text": "2 Opt\n10 Island"})
    _turn(conn, did, "go", Script("anthropic", [call("propose",
        add=[add("Opt", 2, package="Cantrips", why="smooths draws"), add("Consider", 3)],
        remove=[{"card": "Island", "qty": 2, "zone": "main", "why": "too many"}])],
        [say("Pencilled.")]))
    bid = conn.execute("SELECT MAX(id) FROM brew_batch WHERE deck_id=?", (did,)).fetchone()[0]
    brew.strike(conn, did, bid, _oid(conn, "Island"), "main")
    return did, bid


# ------------------------------------------------------------- the engine

def test_keep_all_leaves_the_draft_the_next_message_would(conn, engine):
    pressed, sent = _proposed(conn), _proposed(conn)
    out = brew.keep(conn, pressed[0])
    assert out["batches"][-1]["status"] == "kept"
    plan = brew.turn_setup(conn, sent[0], "looks good")
    assert _draft(conn, pressed[0]) == _draft(conn, sent[0])
    # The message after Keep all still tells the model what was struck, in
    # the same words but for who kept it; the batch is not kept twice.
    after = brew.turn_setup(conn, pressed[0], "looks good")
    assert ("Batch 1 was pencilled in; this message keeps it, except what they struck: "
            "-2 Island.") in _since(plan)
    assert ("The player pressed Keep all, so batch 1 is kept, except what they struck: "
            "-2 Island.") in _since(after)
    assert "this message keeps it" not in _since(after)
    assert _draft(conn, pressed[0]) == _draft(conn, sent[0])


def test_the_press_is_told_once_not_every_turn_after(conn, engine):
    did, _ = _proposed(conn)
    brew.keep(conn, did)
    _turn(conn, did, "thanks", Script("anthropic", [say("Glad it works.")]))
    assert "Keep all" not in _since(brew.turn_setup(conn, did, "what next?"))


def test_a_struck_card_stays_out_and_the_rest_is_kept(conn, engine):
    did, bid = _proposed(conn)
    brew.strike(conn, did, bid, _oid(conn, "Consider"), "main")
    assert _qty(conn, did, "Consider") == 0
    s = brew.keep(conn, did)
    assert (_qty(conn, did, "Opt"), _qty(conn, did, "Consider"),
            _qty(conn, did, "Island")) == (4, 0, 10)
    [b] = s["batches"]
    assert b["status"] == "kept" and len(b["struck"]) == 2
    assert not any(c["pencilled"] for p in s["packages"] for c in p["cards"])
    # Kept is kept: a stray strike is refused until the batch is reopened.
    with pytest.raises(ValueError, match="reopen"):
        brew.strike(conn, did, bid, _oid(conn, "Opt"), "main")
    brew.reopen(conn, did, bid)
    assert brew.state(conn, did)["batches"][-1]["status"] == "reopened"


def test_an_already_kept_batch_is_a_no_op(conn, engine):
    did, bid = _proposed(conn)
    first = brew.keep(conn, did)
    at = conn.execute("SELECT updated_at FROM brew WHERE deck_id=?", (did,)).fetchone()[0]
    raw = conn.execute("SELECT cards FROM brew_batch WHERE id=?", (bid,)).fetchone()[0]
    assert _scrub(brew.keep(conn, did)) == _scrub(first)
    assert _scrub(brew.keep(conn, did, bid)) == _scrub(first)
    assert conn.execute("SELECT updated_at FROM brew WHERE deck_id=?",
                        (did,)).fetchone()[0] == at
    assert conn.execute("SELECT cards FROM brew_batch WHERE id=?", (bid,)).fetchone()[0] == raw
    with pytest.raises(LookupError):
        brew.keep(conn, did, 987654321)


def test_a_batch_id_keeps_only_that_batch(conn, engine):
    did, old = _proposed(conn)
    brew.keep(conn, did)
    brew.reopen(conn, did, old)
    _turn(conn, did, "more", Script("anthropic", [call("propose", add=[add("Opt", 1)])],
                                    [say("One more.")]))
    new = conn.execute("SELECT MAX(id) FROM brew_batch WHERE deck_id=?", (did,)).fetchone()[0]
    # The message kept the reopened batch; reopen it again beside the new one.
    brew.reopen(conn, did, old)
    status = {b["id"]: b["status"] for b in brew.keep(conn, did, new)["batches"]}
    assert status == {old: "reopened", new: "kept"}
    status = {b["id"]: b["status"] for b in brew.keep(conn, did)["batches"]}
    assert status == {old: "kept", new: "kept"}


def test_keep_leaves_re_raising_a_risk_to_the_next_message(conn, engine):
    """D13: a re-raise is a line to the model. Marked here, `_reraise` would
    skip it next turn and the model would never be told."""
    did, _ = _proposed(conn)
    engine.sources_u = 15
    _turn(conn, did, "15 blue sources is fine", Script("anthropic", [
        call("risk", note="UU on turn four is shaky", metric="sources.U", value=15,
             worse_if="lower")], [say("Noted.")]))
    engine.sources_u = 13                                 # worse
    [risk] = brew.keep(conn, did)["risks"]
    assert risk["reraised_at"] is None
    [again] = brew.turn_setup(conn, did, "ok")["reraised"]
    assert again["id"] == risk["id"]


def test_keep_all_on_a_commander_brew_records_the_over_budget_risk_once(conn, engine):
    """M9's soft path is part of keeping: Grave Pact takes a $20 budget over,
    and keeping it records a risk with the bill now -- the same risk the next
    message would have recorded, and not a second one when it does come."""
    def over_budget():
        did = _cmdr(conn, budget=20)
        _turn(conn, did, "go", Script("anthropic", [call("propose", add=[add("Grave Pact")])],
                                      [say("ok")]))
        return did
    pressed, sent = over_budget(), over_budget()
    [risk] = brew.keep(conn, pressed)["risks"]
    assert risk["metric"] == "bill" and risk["value"] > 20
    assert "over the $20 budget" in risk["note"]
    plan = brew.turn_setup(conn, sent, "keep it")
    assert "KEPT cards past a limit" in plan["system"][1]["text"]
    assert _draft(conn, pressed) == _draft(conn, sent)
    after = brew.turn_setup(conn, pressed, "keep it")
    assert len(brew.state(conn, pressed)["risks"]) == 1
    assert "pressed Keep all, so batch 1 is kept in full" in _since(after)
    assert _qty(conn, pressed, "Grave Pact") == 1 and _qty(conn, pressed, MEREN, "commander")


def test_the_button_and_a_message_keep_through_the_same_function(conn, engine, monkeypatch):
    """One keep for its three callers (Apply is the third): a copy would let
    them drift, and the draft after the button would stop being the draft
    after a message."""
    seen = []
    real = brew._keep_open
    monkeypatch.setattr(brew, "_keep_open",
                        lambda c, d, b=None, **kw: seen.append((d, b, kw)) or real(c, d, b, **kw))
    did, bid = _proposed(conn)
    brew.keep(conn, did, bid)
    brew.reopen(conn, did, bid)
    brew.turn_setup(conn, did, "fine")
    assert seen[-2:] == [(did, bid, {"pressed": True}), (did, None, {})]


# ------------------------------------------------------------- the route

def test_the_route_keeps_and_answers_the_state(pod):
    """The real engine behind the real route: a card seed pencils the card
    in; Keep all keeps it, and the answer is the BrewState the page swaps in."""
    for n in ("create", "state", "keep"):
        pod.eng.allow(webapp.brew, n, REAL[n])
    r = pod.me.post("/api/brew", json={"seed": {"kind": "card", "text": "", "card": THEORIST},
                                       "format": "historic"})
    assert r.status_code == 200, r.text
    did = r.json()["deck_id"]
    [b] = pod.me.get(f"/api/brew/{did}").json()["batches"]
    assert b["status"] == "pencilled"
    r = pod.me.post(f"/api/brew/{did}/keep", json={})
    assert r.status_code == 200, r.text
    s = r.json()
    assert [x["status"] for x in s["batches"]] == ["kept"] and "llm" in s
    assert pod.me.get(f"/api/brew/{did}").json()["batches"][0]["status"] == "kept"
    r = pod.me.post(f"/api/brew/{did}/keep", json={"batch_id": b["id"]})
    assert r.status_code == 200 and r.json()["batches"][0]["status"] == "kept"
    assert not pod.audits, "no card moved: nothing to re-audit"


def test_the_route_checks_the_batch_and_passes_it_on(pod):
    did, bid = _web_brew()
    _, other_bid = _web_brew()
    pod.eng.allow(webapp.brew, "keep", lambda conn, d, b=None: _state(d))
    for body, code in (({"batch_id": "1"}, 400), ({"batch_id": True}, 400),
                       ({"batch_id": other_bid}, 404), ({"batch_id": 999999}, 404)):
        r = pod.me.post(f"/api/brew/{did}/keep", json=body)
        assert r.status_code == code, (body, r.status_code)
    assert pod.eng.named("keep") == []
    assert pod.me.post(f"/api/brew/{did}/keep").status_code == 200
    assert pod.me.post(f"/api/brew/{did}/keep", json={"batch_id": bid}).status_code == 200
    assert pod.eng.named("keep") == [("keep", (did, None), {}), ("keep", (did, bid), {})]


def test_another_members_brew_is_refused(pod, monkeypatch):
    """Tenancy by construction, as strike and reopen: the stranger's file has
    no such deck, so the id names nothing there, and the engine is never asked."""
    did, bid = _web_brew()
    pod.eng.forbid(webapp.brew, "keep")
    for body in ({}, {"batch_id": bid}):
        r = pod.other.post(f"/api/brew/{did}/keep", json=body)
        assert r.status_code == 404, r.status_code
    assert pod.me.post(f"/api/brew/{_deck()}/keep", json={}).status_code == 404
    monkeypatch.setattr(webapp.advisor, "available", lambda: False)
    r = pod.me.post(f"/api/brew/{did}/keep", json={})
    assert r.status_code == 503 and "provider" in r.json()["detail"]
