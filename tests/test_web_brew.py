"""Brew's HTTP routes (plans/brew.md, P5), against a faked engine.

The engine behind these routes -- `brew.*` (P4), `versions.*` and `compare.*`
(P3b) -- was written in parallel with them, so every engine function here is
monkeypatched: what is under test is the ADAPTER's half of the contract. The
statuses (503 with no provider, 404 for a deck that is not this member's
brew, 400 for what the page could not have sent), the SSE framing, the usage
row, and guardrail 10's two connections on two threads.

Each test gets an empty pod of two members, so nothing here depends on (or
leaves anything in) the member file the rest of the suite reads.
"""
import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from decksmith import auth, db, edit as E

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

from fastapi.testclient import TestClient  # noqa: E402
from web import app as webapp  # noqa: E402
from web.app import app  # noqa: E402

NOW = "2026-10-08T12:00:00Z"
THEORIST = "The Theorist, Jace Beleren"


def _client_for(name: str) -> TestClient:
    c = TestClient(app)
    c.cookies.set("ws_session", auth.issue(name, auth.epoch(db.connect(name))))
    return c


def _events(r) -> list[dict]:
    return [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]


def _declared(block: str) -> set[str]:
    """Top-level keys types.ts declares for one type, read as text (no node on
    the host); the same reading `tests/test_web.py` uses."""
    src = (Path(__file__).resolve().parent.parent
           / "webapp" / "src" / "lib" / "types.ts").read_text()
    m = re.search(rf"export type {block} = (?:Base & )?\{{(.*?)\n\}}", src, re.S)
    assert m, f"{block} not found in types.ts"
    return set(re.findall(r"^  (\w+)\??:", m.group(1), re.M))


def _deck(user: str = "brewer", fmt: str = "historic") -> int:
    conn = db.connect(user)
    did = E.create_deck(conn, f"deck {time.monotonic_ns()}", fmt)
    conn.commit()
    conn.close()
    return did


def _brew(user: str = "brewer", effort: str = "high") -> tuple[int, int]:
    """A brew as the schema holds one -- written directly, because
    `brew.create` is the engine's and is faked here -- plus one pencilled
    batch. Returns (deck_id, batch_id)."""
    did = _deck(user)
    conn = db.connect(user)
    conn.execute(
        """INSERT INTO brew (deck_id, bo, effort, seed, thesis, status,
                             created_at, updated_at)
           VALUES (?, 3, ?, ?, NULL, 'draft', ?, ?)""",
        (did, effort, json.dumps({"kind": "card", "text": "", "card": THEORIST}),
         NOW, NOW))
    bid = conn.execute(
        """INSERT INTO brew_batch (deck_id, turn_id, at, cards, struck, status)
           VALUES (?, NULL, ?, '[]', '[]', 'pencilled')""", (did, NOW)).lastrowid
    conn.commit()
    conn.close()
    return did, bid


def _state(deck_id: int) -> dict:
    """A BrewState minus `_base()`, as `brew.state` would answer."""
    return {"deck": {"id": deck_id, "name": "Theorist", "format": "historic",
                     "archetype": None},
            "original": None,
            "bo": 3, "effort": "high", "status": "draft",
            "seed": {"kind": "card", "text": "", "card": THEORIST},
            "thesis": {"intent": None, "win_cons": [], "colours": None,
                       "field": None, "job": None, "notes": None},
            "wincons": {"filed": [], "cards": 0, "copies": 0,
                        "p_by_turn": {"4": 0.0, "6": 0.0, "8": 0.0}},
            "packages": [], "batches": [], "risks": [], "messages": [],
            "guide": {"thesis": False,
                      "win_cons": {"conditions": 0, "cards": 0, "copies": 0},
                      "core": {"cards": 0, "packages": 0}, "main": 0, "side": 0,
                      "lands": 0, "size": 60, "sideboard": 15, "drift": None},
            "wildcards": None, "bill": None, "price": None,
            # brew-merge (Stage 0's contract, lane E1 sends them).
            "frame": "constructed", "commander": [], "budget": None, "bracket": None,
            "prefer_owned": False, "empty": 60,
            "strip": [{"key": "count", "label": "cards", "value": "0", "of": "60",
                       "tone": None}],
            # brew-merge Stage 0b's contract (lane E2 sends them).
            "bands": [], "bands_source": None, "side": 0, "owned": None}


class Engine:
    """Every engine function a route calls, faked and recorded. A function
    the test did not expect to be reached raises, so a refusal is proved to
    happen BEFORE the engine is asked anything."""

    def __init__(self, monkeypatch):
        self.calls: list[tuple] = []
        self.mp = monkeypatch

    def allow(self, module, name, fn):
        def spy(*a, **kw):
            self.calls.append((name, a[1:], kw))      # drop the connection
            return fn(*a, **kw)
        self.mp.setattr(module, name, spy)

    def forbid(self, module, *names):
        for name in names:
            def boom(*a, _n=name, **kw):
                raise AssertionError(f"{_n} reached; the route should have refused first")
            self.mp.setattr(module, name, boom)

    def named(self, name):
        return [c for c in self.calls if c[0] == name]


class Metered:
    """A provider that spent tokens, the way `advisor`'s providers record
    them: an attribute, never an event."""

    def __init__(self, effort=None):
        self.effort = effort
        self.usage = [{"provider": "fake", "model": "m", "input_tokens": 90,
                       "output_tokens": 9, "cache_read": 900, "cache_write": 0}]


@pytest.fixture
def pod(monkeypatch, tmp_path):
    """Two empty members, a provider, and an engine that refuses by default."""
    monkeypatch.setattr(db, "USERS_DIR", tmp_path)
    db.create_user("brewer")
    db.create_user("stranger")
    monkeypatch.setattr(webapp.advisor, "available", lambda: True)
    monkeypatch.setattr(webapp.advisor, "default_provider", lambda effort=None: Metered(effort))
    eng = Engine(monkeypatch)
    eng.forbid(webapp.brew, "create", "listing", "state", "update", "strike",
               "reopen", "turn_setup", "turn_events")
    eng.forbid(webapp.versions, "save", "listing")
    eng.forbid(webapp.compare, "compare")
    audits: list[int] = []
    # The re-audit is `audit.persist(conn, id, audit.audit(conn, id))`; the
    # draft-aware audit is P3b's, so the spy only counts that it happened.
    monkeypatch.setattr(webapp.A, "audit", lambda conn, did: [])
    monkeypatch.setattr(webapp.A, "persist", lambda conn, did, f: audits.append(did))
    return SimpleNamespace(me=_client_for("brewer"), other=_client_for("stranger"),
                           eng=eng, audits=audits)


# ------------------------------------------------------- graceful absence

def test_every_brew_route_is_a_503_without_a_provider(pod, monkeypatch):
    """Brew with no model is not half a feature (plans/brew.md, Defaults).
    The gate comes first, so even a deck that is not a brew says 503 rather
    than 404: the page should be explaining the provider, not the id."""
    monkeypatch.setattr(webapp.advisor, "available", lambda: False)
    assert pod.me.get("/api/meta").json()["llm"] is False      # the nav hides it
    did, bid = _brew()
    for method, url, body in (
            ("GET", "/api/brew", None),
            ("POST", "/api/brew", {"seed": {"kind": "idea", "text": "x"},
                                   "format": "historic"}),
            ("POST", "/api/brew/read", {"text": "x"}),
            ("GET", f"/api/brew/{did}", None),
            ("PATCH", f"/api/brew/{did}", {"bo": 1}),
            ("POST", f"/api/brew/{did}/turn", {"message": "go"}),
            ("POST", f"/api/brew/{did}/strike",
             {"batch_id": bid, "oracle_id": "x", "zone": "main"}),
            ("POST", f"/api/brew/{did}/reopen", {"batch_id": bid}),
            ("GET", f"/api/brew/{did}/apply", None),
            ("POST", f"/api/brew/{did}/apply", {}),
            ("GET", "/api/brew/999999", None)):
        r = pod.me.request(method, url, json=body)
        assert r.status_code == 503, f"{method} {url} -> {r.status_code}"
        assert "provider" in r.json()["detail"]


def test_versions_and_compare_do_not_need_a_provider(pod, monkeypatch):
    """D25/D26: versions belong to every deck and are saved on re-import with
    no model involved, and the compare page "shows it without the AI". The
    503 is Brew's alone -- a deviation from brew.py's docstring, which put
    every route under it."""
    monkeypatch.setattr(webapp.advisor, "available", lambda: False)
    did = _deck()
    pod.eng.allow(webapp.versions, "listing", lambda conn, d: [])
    assert pod.me.get(f"/api/deck/{did}/versions").status_code == 200
    monkeypatch.setattr(webapp.compare, "parse_ref", _parse_ref)
    pod.eng.allow(webapp.compare, "compare", lambda conn, a, b: _comparison(a, b))
    assert pod.me.get(f"/api/compare?a=deck:{did}&b=deck:{did}").status_code == 200


# --------------------------------------------------------------- tenancy

def test_a_deck_that_is_not_a_brew_is_a_404(pod):
    """A plain deck in this member's own file is still not a brew. The engine
    is never asked: `pod` forbids every brew function."""
    plain = _deck()
    for method, url, body in (
            ("GET", f"/api/brew/{plain}", None),
            ("PATCH", f"/api/brew/{plain}", {"bo": 1}),
            ("POST", f"/api/brew/{plain}/turn", {"message": "go"}),
            ("POST", f"/api/brew/{plain}/strike",
             {"batch_id": 1, "oracle_id": "x", "zone": "main"}),
            ("POST", f"/api/brew/{plain}/reopen", {"batch_id": 1})):
        r = pod.me.request(method, url, json=body)
        assert r.status_code == 404, f"{method} {url} -> {r.status_code}"


def test_another_members_brew_is_a_404(pod):
    """Tenancy by construction: the session names the file, and the id is
    looked up in it. The stranger's file has no deck at all, so the brewer's
    id names nothing there."""
    did, bid = _brew()
    for method, url, body in (
            ("GET", f"/api/brew/{did}", None),
            ("PATCH", f"/api/brew/{did}", {"status": "done"}),
            ("POST", f"/api/brew/{did}/turn", {"message": "go"}),
            ("POST", f"/api/brew/{did}/strike",
             {"batch_id": bid, "oracle_id": "x", "zone": "main"}),
            ("POST", f"/api/brew/{did}/reopen", {"batch_id": bid}),
            ("GET", f"/api/deck/{did}/versions", None),
            ("POST", f"/api/deck/{did}/versions", {"label": "mine now"})):
        r = pod.other.request(method, url, json=body)
        assert r.status_code == 404, f"{method} {url} -> {r.status_code}"
    assert not pod.audits


def test_the_listing_is_the_members_own(pod):
    # brew-merge (Stage 0's contract): a row also carries its frame, bo, the
    # count with the commander and the size, for "Commander · 63 of 100".
    row = {"deck_id": 1, "name": "Theorist", "format": "historic",
           "status": "draft", "main": 16, "updated_at": NOW,
           "frame": "constructed", "bo": 3, "count": 16, "size": 60}
    pod.eng.allow(webapp.brew, "listing", lambda conn: [dict(row)])
    r = pod.me.get("/api/brew")
    assert r.status_code == 200
    assert r.json() == {"brews": [row]}
    assert set(r.json()["brews"][0]) == _declared("BrewSummary")


# ---------------------------------------------------------------- create

def test_create_refuses_what_the_page_could_not_have_sent(pod):
    """`bo` and `effort` are checked against the two settings the page
    offers; `True` is not Bo1 even though Python thinks `True == 1`.

    brew-merge M1 changed this test (2026-11-05): Commander and Brawl were
    refused here (D1/D22, "built on the Build page") and are Brew's now; the
    rows that pinned the refusal became the new settings' shapes."""
    seed = {"kind": "card", "text": "I just opened it", "card": THEORIST}
    ok = {"seed": seed, "format": "historic"}
    for body, why in (
            ({**ok, "format": "commander", "bracket": 7}, "bracket"),
            ({**ok, "format": "commander", "bracket": True}, "bracket"),
            ({**ok, "budget": "lots"}, "budget"),
            ({**ok, "budget": -5}, "budget"),
            ({**ok, "prefer_owned": "yes"}, "prefer_owned"),
            ({**ok, "commander": 7}, "commander"),
            ({**ok, "from_ask": {"handoff": {}}}, "from_ask"),
            ({**ok, "format": "pinochle"}, "unknown"),
            ({k: v for k, v in ok.items() if k != "format"}, "format"),
            ({**ok, "bo": 2}, "bo"),
            ({**ok, "bo": True}, "bo"),
            ({**ok, "bo": "3"}, "bo"),
            ({**ok, "effort": "max"}, "effort"),
            ({**ok, "seed": None}, "starts from"),
            ({**ok, "seed": "Theorist"}, "starts from"),
            ({**ok, "seed": {"kind": "vibes", "text": "x"}}, "starts from"),
            ({**ok, "name": 7}, "name")):
        r = pod.me.post("/api/brew", json=body)
        assert r.status_code == 400, (body, r.status_code)
        assert why in r.json()["detail"], (body, r.json())


def test_create_hands_the_engine_the_seed_and_only_the_settings_given(pod):
    """An absent `effort` must reach `brew.create` as ABSENT: its default is
    the server-side one DECKSMITH_BREW_EFFORT sets (D12), and a default
    written into the route would quietly override it."""
    pod.eng.allow(webapp.brew, "create", lambda conn, seed, fmt, **kw: 41)
    seed = {"kind": "card", "text": "I just opened it", "card": THEORIST}
    r = pod.me.post("/api/brew", json={"seed": seed, "format": "Historic"})
    assert r.status_code == 200 and r.json() == {"deck_id": 41}
    assert pod.eng.named("create")[-1] == ("create", (seed, "historic"), {"name": None})

    mine = _deck(fmt="modern")
    seed = {"kind": "list", "text": "", "deck_id": mine}
    r = pod.me.post("/api/brew", json={"seed": seed, "format": "modern", "bo": 1,
                                        "effort": "low", "name": "  Esper Theorist "})
    assert r.status_code == 200
    assert pod.eng.named("create")[-1] == (
        "create", (seed, "modern"),
        {"name": "Esper Theorist", "bo": 1, "effort": "low"})


def test_an_engine_refusal_on_create_is_a_400(pod):
    def refuse(conn, seed, fmt, **kw):
        raise ValueError("no card called 'Theorst'")
    pod.eng.allow(webapp.brew, "create", refuse)
    r = pod.me.post("/api/brew", json={"seed": {"kind": "card", "text": "",
                                                "card": "Theorst"},
                                       "format": "historic"})
    assert r.status_code == 400 and "Theorst" in r.json()["detail"]


# ----------------------------------------------------------- state, patch

def test_state_is_base_plus_the_engines_state(pod):
    """BrewState = Base & {...}. Every key types.ts declares arrives, and the
    engine's state passes through untouched."""
    did, _ = _brew()
    pod.eng.allow(webapp.brew, "state", lambda conn, d: _state(d))
    b = pod.me.get(f"/api/brew/{did}").json()
    missing = (_declared("BrewState") | _declared("Base")) - set(b)
    assert not missing, f"types.ts declares fields the API does not send: {missing}"
    assert b["user"] == "brewer" and b["llm"] is True
    assert {k: b[k] for k in _state(did)} == _state(did)


def test_patch_validates_each_setting_and_passes_only_those_given(pod):
    did, _ = _brew()
    pod.eng.allow(webapp.brew, "state", lambda conn, d: _state(d))
    for body in ({"bo": 2}, {"effort": "extreme"}, {"status": "finished"},
                 {"thesis": "control"}, {"thesis": None}):
        assert pod.me.patch(f"/api/brew/{did}", json=body).status_code == 400, body
    pod.eng.allow(webapp.brew, "update", lambda conn, d, **kw: None)
    thesis = {"job": {"mine": "a control finisher that draws"}}
    r = pod.me.patch(f"/api/brew/{did}", json={"bo": 1, "effort": "medium",
                                                "thesis": thesis})
    assert r.status_code == 200 and r.json()["deck"]["id"] == did
    assert pod.eng.named("update") == [
        ("update", (did,), {"bo": 1, "effort": "medium", "thesis": thesis})]
    assert pod.audits == [], "nothing that changes a finding changed"
    # An empty patch answers the state and asks the engine nothing.
    assert pod.me.patch(f"/api/brew/{did}", json={}).status_code == 200
    assert len(pod.eng.named("update")) == 1


def test_marking_a_brew_done_reaudits_it(pod):
    """The draft-aware audit holds size and land findings back only while a
    brew is a draft, so "done" is when they start to count -- and the deck
    page reads PERSISTED findings."""
    did, _ = _brew()
    pod.eng.allow(webapp.brew, "state", lambda conn, d: _state(d))
    pod.eng.allow(webapp.brew, "update", lambda conn, d, **kw: None)
    assert pod.me.patch(f"/api/brew/{did}", json={"status": "done"}).status_code == 200
    assert pod.eng.named("update") == [("update", (did,), {"status": "done"})]
    assert pod.audits == [did]


# --------------------------------------------------------- strike, reopen

def test_strike_checks_the_batch_is_this_brews_and_reaudits(pod):
    did, bid = _brew()
    other_did, other_bid = _brew()
    pod.eng.allow(webapp.brew, "state", lambda conn, d: _state(d))
    ok = {"batch_id": bid, "oracle_id": "abc", "zone": "main"}
    for body, code in (({**ok, "batch_id": None}, 400),
                       ({**ok, "batch_id": str(bid)}, 400),
                       ({**ok, "batch_id": True}, 400),
                       ({**ok, "oracle_id": ""}, 400),
                       # brew-merge 5.3 changed this row (2026-11-05): the
                       # command zone is strikeable now; `maybe` never is.
                       ({**ok, "zone": "maybe"}, 400),
                       ({k: v for k, v in ok.items() if k != "zone"}, 400),
                       ({**ok, "batch_id": other_bid}, 404),     # another brew's
                       ({**ok, "batch_id": 999999}, 404)):
        r = pod.me.post(f"/api/brew/{did}/strike", json=body)
        assert r.status_code == code, (body, r.status_code)
    assert not pod.audits
    pod.eng.allow(webapp.brew, "strike", lambda conn, d, b, o, z: None)
    r = pod.me.post(f"/api/brew/{did}/strike", json={**ok, "zone": "side"})
    assert r.status_code == 200 and r.json()["deck"]["id"] == did
    assert pod.eng.named("strike") == [("strike", (did, bid, "abc", "side"), {})]
    assert pod.audits == [did], "striking an add takes a card out: re-audit"


def test_reopen_puts_a_kept_batch_back_without_reauditing(pod):
    did, bid = _brew()
    _, other_bid = _brew()
    pod.eng.allow(webapp.brew, "state", lambda conn, d: _state(d))
    assert pod.me.post(f"/api/brew/{did}/reopen", json={}).status_code == 400
    assert pod.me.post(f"/api/brew/{did}/reopen",
                       json={"batch_id": other_bid}).status_code == 404
    pod.eng.allow(webapp.brew, "reopen", lambda conn, d, b: None)
    r = pod.me.post(f"/api/brew/{did}/reopen", json={"batch_id": bid})
    assert r.status_code == 200
    assert pod.eng.named("reopen") == [("reopen", (did, bid), {})]
    assert pod.audits == [], "no card moved"


def test_an_engine_refusal_on_strike_or_reopen_is_a_400(pod):
    did, bid = _brew()

    def refuse(*a, **kw):
        raise ValueError("that batch is kept; reopen it first")
    pod.eng.allow(webapp.brew, "strike", refuse)
    pod.eng.allow(webapp.brew, "reopen", refuse)
    r = pod.me.post(f"/api/brew/{did}/strike",
                    json={"batch_id": bid, "oracle_id": "abc", "zone": "main"})
    assert r.status_code == 400 and "reopen" in r.json()["detail"]
    assert pod.me.post(f"/api/brew/{did}/reopen",
                       json={"batch_id": bid}).status_code == 400


# ------------------------------------------------------------------ turn

# What a turn can say, one of each: the four Brew events, a fallback's retry,
# and the two the other routes already send. The batch carries a refusal,
# because "anything refused comes back with the reason" is part of D10.
TURN = [
    {"tool": "reach", "summary": f"looking up reach for {THEORIST}"},
    {"thinking": "UU by turn four wants 20 blue sources"},
    {"stage": "retry", "provider": "groq", "reason": "anthropic: overloaded"},
    {"delta": "Azorius Control already runs 20 blue sources."},
    {"batch": {"id": 7, "turn_id": 3, "at": NOW,
               "add": [{"oracle_id": "o1", "name": THEORIST, "qty": 4,
                        "zone": "main", "package": "Win condition",
                        "kind": "wincon", "why": "the seed"}],
               "remove": [],
               "refused": [{"card": "Theorst", "reason": "no card by that name"}],
               "struck": [], "status": "pencilled"}},
    {"thesis": {"intent": "Esper control around Theorist", "win_cons": [THEORIST],
                "colours": "WUB", "field": "no Esper control deck in the field",
                "job": None, "notes": None}},
    {"risk": {"id": 1, "note": "UU on four", "metric": "sources.U", "value": 15,
              "worse_if": "lower", "now": 15, "raised_at": NOW,
              "overruled_at": NOW, "reraised_at": None}},
]


def test_a_turn_frames_every_engine_event_unchanged_and_ends_with_done(pod):
    did, _ = _brew()
    pod.eng.allow(webapp.brew, "turn_setup", lambda conn, d, m: {"deck_id": d})
    pod.eng.allow(webapp.brew, "turn_events",
                  lambda plan, provider, connect: iter(TURN))
    r = pod.me.post(f"/api/brew/{did}/turn", json={"message": "  go  "})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-store"
    # One contract: `data: <json>\n\n`, nothing else on the wire.
    chunks = r.text.split("\n\n")
    assert chunks[-1] == "" and all(c.startswith("data: ") for c in chunks[:-1])
    assert _events(r) == TURN + [{"done": True}]
    assert pod.eng.named("turn_setup") == [("turn_setup", (did, "go"), {})]


def test_done_is_sent_once_even_when_the_engine_says_it_too(pod):
    did, _ = _brew()
    pod.eng.allow(webapp.brew, "turn_setup", lambda conn, d, m: {})
    pod.eng.allow(webapp.brew, "turn_events", lambda plan, provider, connect: iter(
        [{"delta": "ok"}, {"done": True}]))
    evs = _events(pod.me.post(f"/api/brew/{did}/turn", json={"message": "go"}))
    assert evs == [{"delta": "ok"}, {"done": True}]


def test_a_turn_is_logged_under_brew_and_a_failed_one_still_is(pod, monkeypatch):
    """D16: one row per model call in the member's own file, from the
    streaming thread, `ok` describing the whole request. A turn that failed
    halfway still spent its tokens."""
    did, _ = _brew()
    pod.eng.allow(webapp.brew, "turn_setup", lambda conn, d, m: {})

    def half(plan, provider, connect):
        yield {"tool": "field", "summary": "reading the Historic field"}
        raise RuntimeError("every provider failed: anthropic overloaded")

    for events in (lambda plan, provider, connect: iter(TURN), half):
        pod.eng.allow(webapp.brew, "turn_events", events)
        r = pod.me.post(f"/api/brew/{did}/turn", json={"message": "go"})
        assert r.status_code == 200
    evs = _events(r)
    assert evs[0]["tool"] == "field"
    assert "every provider failed" in evs[-1]["error"]
    assert {"done": True} not in evs
    conn = db.connect("brewer")
    rows = [tuple(x) for x in conn.execute(
        """SELECT route, provider, input_tokens, output_tokens, cache_read, ok
           FROM llm_usage ORDER BY id""")]
    assert rows == [("brew", "fake", 90, 9, 900, 1), ("brew", "fake", 90, 9, 900, 0)]
    assert not db.connect("stranger").execute(
        "SELECT COUNT(*) FROM llm_usage").fetchone()[0]


def test_setup_runs_first_and_the_stream_opens_its_own_connection(pod):
    """Guardrail 10. `turn_setup` gets a connection on the request thread and
    its write (D11: sending a message keeps the pencilled batches) is
    committed before the stream starts; `turn_events` gets a FUNCTION, and
    the connection it opens is this member's, on the one thread that runs
    the whole generator, with the shared corpus read-only."""
    did, bid = _brew()
    seen: dict = {"order": []}

    def setup(conn, d, message):
        seen["order"].append("setup")
        seen["setup_thread"] = threading.get_ident()
        # The engine's own write, deliberately NOT committed here.
        conn.execute("UPDATE brew_batch SET status='kept' WHERE deck_id=?", (d,))
        return {"deck_id": d, "message": message}

    def events(plan, provider, connect):
        seen["order"].append("events")
        assert callable(connect) and not isinstance(connect, sqlite3.Connection)
        conn = connect()
        try:
            seen["threads"] = set()
            for i in range(3):
                seen["threads"].add(threading.get_ident())
                yield {"delta": str(i)}
            main = next(r[2] for r in conn.execute("PRAGMA database_list")
                        if r[1] == "main")
            seen["file"] = Path(main).name
            seen["status"] = conn.execute(
                "SELECT status FROM brew_batch WHERE id=?", (bid,)).fetchone()[0]
            seen["plan"] = plan
            try:
                conn.execute("UPDATE corpus.card SET name=name WHERE 0")
                seen["corpus"] = "writable"
            except sqlite3.OperationalError:
                seen["corpus"] = "read-only"
        finally:
            conn.close()                      # on the thread that opened it

    pod.eng.allow(webapp.brew, "turn_setup", setup)
    pod.eng.allow(webapp.brew, "turn_events", events)
    r = pod.me.post(f"/api/brew/{did}/turn", json={"message": "keep these"})
    evs = _events(r)
    assert evs == [{"delta": "0"}, {"delta": "1"}, {"delta": "2"}, {"done": True}], evs
    assert seen["order"] == ["setup", "events"]
    assert seen["plan"] == {"deck_id": did, "message": "keep these"}
    assert seen["file"] == "brewer.sqlite"
    assert seen["status"] == "kept", "the setup's write was not committed"
    assert seen["corpus"] == "read-only"
    assert len(seen["threads"]) == 1
    assert seen["setup_thread"] not in seen["threads"]


def test_concurrent_turns_each_stay_on_one_thread(pod):
    """The reason `_pinned` exists. Starlette steps a sync generator with one
    threadpool call per chunk, on whichever worker is idle; measured
    2026-10-08, four concurrent streams of six steps ran on 2-4 threads
    each. A connection used across those steps raises the moment a step
    lands on another thread -- here, four turns at once, each touching its
    connection on every step, must all finish cleanly."""
    import asyncio
    import httpx2

    dids = [_brew()[0] for _ in range(4)]
    threads: dict[int, set] = {}

    def events(plan, provider, connect):
        conn = connect()
        try:
            for i in range(6):
                threads.setdefault(plan["deck_id"], set()).add(threading.get_ident())
                conn.execute("SELECT 1").fetchone()  # ProgrammingError on a new thread
                time.sleep(0.02)
                yield {"delta": str(i)}
        finally:
            conn.close()

    pod.eng.allow(webapp.brew, "turn_setup", lambda conn, d, m: {"deck_id": d})
    pod.eng.allow(webapp.brew, "turn_events", events)
    cookie = auth.issue("brewer", auth.epoch(db.connect("brewer")))

    async def four_at_once():
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app),
                                      base_url="http://testserver",
                                      headers={"cookie": f"ws_session={cookie}"}) as c:
            return await asyncio.gather(*(
                c.post(f"/api/brew/{d}/turn", json={"message": "go"}) for d in dids))

    for r in asyncio.run(four_at_once()):
        assert r.status_code == 200
        assert _events(r) == [{"delta": str(i)} for i in range(6)] + [{"done": True}], r.text
    assert set(threads) == set(dids)
    assert all(len(t) == 1 for t in threads.values()), threads


def test_the_provider_runs_at_the_brews_effort(pod, monkeypatch):
    """D12: effort is set per build, and read off the brew row, not the
    request. Built before the setup, so a provider that cannot be made
    leaves the pencilled batches pencilled."""
    did, _ = _brew(effort="low")
    got = {}

    def events(plan, provider, connect):
        got["effort"] = provider.effort
        return iter([])

    pod.eng.allow(webapp.brew, "turn_setup", lambda conn, d, m: {})
    pod.eng.allow(webapp.brew, "turn_events", events)
    monkeypatch.setattr(webapp.advisor, "default_provider",
                        lambda effort=None: Metered(effort))
    assert pod.me.post(f"/api/brew/{did}/turn", json={"message": "go"}).status_code == 200
    assert got["effort"] == "low"

    def unmakeable(effort=None):
        raise RuntimeError("no LLM provider is configured")
    monkeypatch.setattr(webapp.advisor, "default_provider", unmakeable)
    pod.eng.forbid(webapp.brew, "turn_setup")
    r = pod.me.post(f"/api/brew/{did}/turn", json={"message": "go"})
    assert r.status_code == 503, "and turn_setup was never reached"


def test_a_turn_refuses_cheaply_as_http(pod):
    """Everything that can be refused before the model is asked is an HTTP
    status, never text inside a 200."""
    did, _ = _brew()
    for body in ({}, {"message": ""}, {"message": "   "}, {"message": 7}):
        assert pod.me.post(f"/api/brew/{did}/turn", json=body).status_code == 400, body

    def refuse(conn, d, message):
        raise ValueError("that brew is finished; reopen it to keep building")
    pod.eng.allow(webapp.brew, "turn_setup", refuse)
    r = pod.me.post(f"/api/brew/{did}/turn", json={"message": "go"})
    assert r.status_code == 400 and "reopen" in r.json()["detail"]


# -------------------------------------------------------------- versions

def test_versions_list_and_save_by_hand(pod):
    """D25. A manual save is reason `manual`, the label trimmed (or None),
    and the answer is the version AS LISTED. A bare POST, with no body at
    all, is how the page's button calls it."""
    did = _deck(fmt="modern")
    saved: list = []

    def save(conn, d, reason, label=None):
        saved.append({"id": len(saved) + 1, "at": NOW, "reason": reason,
                      "label": label, "cards": 60})
        return len(saved)

    pod.eng.allow(webapp.versions, "save", save)
    pod.eng.allow(webapp.versions, "listing", lambda conn, d: list(reversed(saved)))
    r = pod.me.post(f"/api/deck/{did}/versions",
                    json={"label": "  before the meta shifted "})
    assert r.status_code == 200
    assert r.json() == {"id": 1, "at": NOW, "reason": "manual",
                        "label": "before the meta shifted", "cards": 60}
    assert set(r.json()) == _declared("DeckVersion")
    r = pod.me.post(f"/api/deck/{did}/versions")
    assert r.status_code == 200 and r.json()["id"] == 2 and r.json()["label"] is None
    assert pod.eng.named("save")[-1] == ("save", (did, "manual", None), {})
    assert pod.me.post(f"/api/deck/{did}/versions",
                       json={"label": 7}).status_code == 400
    listed = pod.me.get(f"/api/deck/{did}/versions")
    assert listed.status_code == 200
    assert [v["id"] for v in listed.json()["versions"]] == [2, 1]
    assert pod.me.get("/api/deck/999999/versions").status_code == 404


# --------------------------------------------------------------- compare

def _parse_ref(ref: str) -> tuple[str, int]:
    """`compare.parse_ref` as its docstring states it, so these tests do not
    wait on P3b's body."""
    kind, _, n = ref.partition(":")
    if kind not in ("deck", "version") or not n.isdigit():
        raise ValueError(f"a ref is deck:<id> or version:<id>, not {ref!r}")
    return kind, int(n)


def _comparison(a: str, b: str) -> dict:
    return {"a": {"ref": a, "name": "A", "at": None},
            "b": {"ref": b, "name": "B", "at": NOW},
            "cards": {"in": [{"name": THEORIST, "qty": 4, "zone": "main"}],
                      "out": []},
            "measures": [{"metric": "sources.U", "a": 15, "b": 20, "delta": 5}]}


def test_compare_reads_two_refs_in_the_members_own_file(pod, monkeypatch):
    did = _deck(fmt="modern")
    conn = db.connect("brewer")
    vid = conn.execute(
        """INSERT INTO deck_version (deck_id, at, reason, label, cards)
           VALUES (?, ?, 'manual', NULL, '[]')""", (did, NOW)).lastrowid
    conn.commit()
    monkeypatch.setattr(webapp.compare, "parse_ref", _parse_ref)
    pod.eng.allow(webapp.compare, "compare", lambda conn, a, b: _comparison(a, b))
    r = pod.me.get(f"/api/compare?a=deck:{did}&b=version:{vid}")
    assert r.status_code == 200
    assert r.json() == _comparison(f"deck:{did}", f"version:{vid}")
    assert set(r.json()) == _declared("Comparison")
    assert pod.eng.named("compare") == [
        ("compare", (f"deck:{did}", f"version:{vid}"), {})]

    # A ref that does not parse is a 400 -- `draft` included, which is the
    # Brew tool's own build and nothing a URL can name -- and one that parses
    # but names nothing in THIS file is a 404, like a deck id.
    for a, b, code in (("draft", f"deck:{did}", 400),
                       ("", f"deck:{did}", 400),
                       (f"deck:{did}", "deck:abc", 400),
                       (f"deck:{did}", "card:1", 400),
                       ("deck:999999", f"deck:{did}", 404),
                       (f"deck:{did}", "version:999999", 404)):
        r = pod.me.get(f"/api/compare?a={a}&b={b}")
        assert r.status_code == code, (a, b, r.status_code)
    assert pod.me.get(f"/api/compare?a=deck:{did}").status_code == 400
    r = pod.other.get(f"/api/compare?a=deck:{did}&b=version:{vid}")
    assert r.status_code == 404, "another member's refs name nothing in their file"

    def refuse(conn, a, b):
        raise ValueError("those are the same version")
    pod.eng.allow(webapp.compare, "compare", refuse)
    r = pod.me.get(f"/api/compare?a=version:{vid}&b=version:{vid}")
    assert r.status_code == 400 and "same" in r.json()["detail"]


# ----------------------------------------------------------------- shape

def test_brew_routes_run_on_the_threadpool():
    """S18: an `async def` route runs ON the event loop, so its synchronous
    SQLite blocks every request in the process. Three older streaming routes
    still are; these must not add a fourth."""
    import asyncio
    for fn in (webapp.api_brews, webapp.api_brew_create, webapp.api_brew,
               webapp.api_brew_update, webapp.api_brew_turn,
               webapp.api_brew_strike, webapp.api_brew_reopen,
               webapp.api_versions, webapp.api_save_version, webapp.api_compare):
        assert not asyncio.iscoroutinefunction(fn), fn.__name__


# ------------------------------------------------- brew-polish (2026-10-08)

def test_the_deck_bundle_carries_the_brew_chip_and_drops_it_without_ai(pod, monkeypatch):
    """Item 2: the deck page's chip back into a build. The real `brew.chip`
    (three reads by deck id); null for a deck that is not a brew, and null
    with no provider -- the chip would link to a workspace answering 503."""
    did, _ = _brew()
    chip = pod.me.get(f"/api/deck/{did}").json()["brew"]
    assert chip == {"status": "draft", "pencilled": 0, "reraised": 0, "original": None}
    plain = _deck()
    assert pod.me.get(f"/api/deck/{plain}").json()["brew"] is None
    monkeypatch.setattr(webapp.advisor, "available", lambda: False)
    assert pod.me.get(f"/api/deck/{did}").json()["brew"] is None


def _brew_from(seed_deck: int, created: str, user: str = "brewer") -> int:
    """A brew whose seed is one of the member's decks, as `brew.create`
    writes a list seed: `kind: list` with `deck_id`."""
    did = _deck(user)
    conn = db.connect(user)
    conn.execute(
        """INSERT INTO brew (deck_id, bo, effort, seed, thesis, status,
                             created_at, updated_at)
           VALUES (?, 1, 'high', ?, NULL, 'draft', ?, ?)""",
        (did, json.dumps({"kind": "list", "text": "", "deck_id": seed_deck,
                          "deck": "Affinity"}), created, created))
    conn.commit()
    conn.close()
    return did


def test_the_deck_bundle_presets_compare_to_the_obvious_pair(pod, monkeypatch):
    """Round 2 item 13 (D36): the deck page's Compare button opens straight to
    the comparison a person means. Live test 2 never found Compare at all."""
    seed = _deck()
    old = _brew_from(seed, "2026-10-01T12:00:00Z")
    new = _brew_from(seed, "2026-10-13T15:55:07Z")
    conn = db.connect("brewer")
    # Written directly: the `start` reason is the engine's (D31), and this is
    # the adapter's half -- which version it picks, not how one is made.
    vid = conn.execute(
        """INSERT INTO deck_version (deck_id, at, reason, label, cards)
           VALUES (?, ?, 'start', 'start: Affinity', '[]')""", (new, NOW)).lastrowid
    conn.execute(
        """INSERT INTO deck_version (deck_id, at, reason, label, cards)
           VALUES (?, ?, 'checkpoint', 'v2', '[]')""", (new, NOW))
    conn.commit()
    conn.close()

    # A brew with a start version: its start against itself, not its checkpoint.
    assert pod.me.get(f"/api/deck/{new}").json()["compare"] == {
        "a": f"version:{vid}", "b": f"deck:{new}"}
    # The deck a brew started from: itself against its NEWEST brew.
    assert pod.me.get(f"/api/deck/{seed}").json()["compare"] == {
        "a": f"deck:{seed}", "b": f"deck:{new}"}
    # Anything else: b is this deck and the picker asks for a. A brew with no
    # start version (a card or idea start) is "anything else".
    plain = _deck()
    assert pod.me.get(f"/api/deck/{plain}").json()["compare"] == {
        "a": None, "b": f"deck:{plain}"}
    assert pod.me.get(f"/api/deck/{old}").json()["compare"] == {
        "a": None, "b": f"deck:{old}"}
    # Compare has no AI on it, so the preset stays when the AI is off.
    monkeypatch.setattr(webapp.advisor, "available", lambda: False)
    assert pod.me.get(f"/api/deck/{seed}").json()["compare"]["b"] == f"deck:{new}"
    # Another member's brews are in another file and seed nothing here.
    theirs = _deck("stranger")
    assert pod.other.get(f"/api/deck/{theirs}").json()["compare"] == {
        "a": None, "b": f"deck:{theirs}"}


def test_patch_clears_the_sideboard_only_when_asked_and_reaudits(pod):
    """4d: `bo` alone never touches the cards; `clear_side` is the person's
    yes to "clear the 15?", and a card that moved is a re-audit."""
    did, _ = _brew()
    pod.eng.allow(webapp.brew, "state", lambda conn, d: _state(d))
    assert pod.me.patch(f"/api/brew/{did}", json={"clear_side": "yes"}).status_code == 400
    pod.eng.allow(webapp.brew, "update", lambda conn, d, **kw: bool(kw.get("clear_side")))
    assert pod.me.patch(f"/api/brew/{did}", json={"bo": 1}).status_code == 200
    assert pod.audits == []
    assert pod.me.patch(f"/api/brew/{did}", json={"bo": 1, "clear_side": True}).status_code == 200
    assert pod.eng.named("update")[-1] == ("update", (did,), {"bo": 1, "clear_side": True})
    assert pod.audits == [did]


def test_a_60_card_deck_shows_the_colours_it_casts(pod):
    """Item 3, on both payloads that draw pips: Tamiyo's identity is G U, and
    her front face -- the one cast -- is blue."""
    conn = db.connect("brewer")
    did = E.create_deck(conn, "Dimir", "historic")
    for name in ("Tamiyo, Inquisitive Student // Tamiyo, Seasoned Scholar",
                 "Sheoldred, the Apocalypse"):
        oid = conn.execute("SELECT oracle_id FROM card WHERE name=? AND layout <> 'art_series'",
                           (name,)).fetchone()[0]
        conn.execute("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,4)",
                     (did, oid, "main"))
    conn.commit()
    conn.close()
    assert pod.me.get(f"/api/deck/{did}").json()["identity"] == ["U", "B"]
    [tile] = [d for d in pod.me.get("/api/decks").json()["decks"] if d["id"] == did]
    assert tile["identity"] == ["U", "B"]


# ------------------------------------------- brew-apply (plans/brew-apply.md)

def _applied(deck_id: int, applied: bool = True, conflict=None) -> dict:
    return {"original": {"id": 1, "name": "Affinity"}, "bo": 1, "side": False,
            "applied": applied,
            "changes": {"in": [], "out": []}, "changed": 0, "pencilled": 0,
            "waiting": [], "conflict": conflict}


def test_apply_reads_first_then_writes_and_answers_with_the_state(pod):
    """D38: the page reads what Apply would do (GET, no write), then presses
    (POST), and the answer is the whole new BrewState plus what happened."""
    did, _ = _brew()
    pod.eng.allow(webapp.brew, "preview", lambda conn, d: _applied(d, applied=False))
    r = pod.me.get(f"/api/brew/{did}/apply")
    assert r.status_code == 200 and r.json()["applied"] is False
    assert set(r.json()) == _declared("BrewApply")
    pod.eng.allow(webapp.brew, "apply", lambda conn, d, force=False: _applied(d))
    pod.eng.allow(webapp.brew, "state", lambda conn, d: _state(d))
    b = pod.me.post(f"/api/brew/{did}/apply", json={}).json()
    assert b["apply"]["applied"] is True and b["user"] == "brewer"
    assert {k: b[k] for k in _state(did)} == _state(did)
    assert pod.eng.named("apply")[-1] == ("apply", (did,), {"force": False})
    pod.me.post(f"/api/brew/{did}/apply", json={"force": True})
    assert pod.eng.named("apply")[-1] == ("apply", (did,), {"force": True})
    pod.me.post(f"/api/brew/{did}/apply")                     # a bare POST: no force
    assert pod.eng.named("apply")[-1] == ("apply", (did,), {"force": False})


def test_apply_refuses_what_the_page_could_not_have_sent(pod):
    did, _ = _brew()
    pod.eng.forbid(webapp.brew, "apply", "preview")
    assert pod.me.post(f"/api/brew/{did}/apply", json={"force": "yes"}).status_code == 400
    assert pod.me.post(f"/api/brew/{_deck()}/apply", json={}).status_code == 404
    assert pod.other.post(f"/api/brew/{did}/apply", json={}).status_code == 404
    assert pod.other.get(f"/api/brew/{did}/apply").status_code == 404


def test_a_brew_with_no_original_is_a_400_to_apply(pod):
    did, _ = _brew()
    def none(conn, d, force=False):
        raise ValueError("this brew did not start from one of your decks")
    pod.eng.allow(webapp.brew, "preview", lambda conn, d: none(conn, d))
    pod.eng.allow(webapp.brew, "apply", none)
    for method in ("GET", "POST"):
        r = pod.me.request(method, f"/api/brew/{did}/apply", json={} if method == "POST" else None)
        assert r.status_code == 400 and "did not start from" in r.json()["detail"]


def test_brews_of_a_deck_leave_the_list_and_come_back_when_it_is_deleted(pod, monkeypatch):
    """D43: a brew of a deck is off the Decks list (the page filters on
    `brew_of`), found on its original's page instead -- with the AI off too,
    since it is still a deck -- and a deleted original sets its brews free."""
    seed = _deck()
    copy_ = _brew_from(seed, "2026-10-13T15:55:07Z")
    own, _ = _brew()                                   # a card start: no original
    decks = {d["id"]: d for d in pod.me.get("/api/decks").json()["decks"]}
    assert decks[copy_]["brew_of"] == seed
    assert decks[own]["brew_of"] is None and decks[seed]["brew_of"] is None
    monkeypatch.setattr(webapp.advisor, "available", lambda: False)
    page = pod.me.get(f"/api/deck/{seed}").json()
    assert [b["deck_id"] for b in page["brews"]] == [copy_]
    assert set(page["brews"][0]) == _declared("BrewOf")
    assert pod.me.get(f"/api/deck/{copy_}").json()["brews"] == []
    assert pod.me.delete(f"/api/deck/{seed}").status_code == 200
    decks = {d["id"]: d for d in pod.me.get("/api/decks").json()["decks"]}
    assert decks[copy_]["brew_of"] is None
    assert set(_declared("DeckSummary")) <= set(decks[copy_])


def test_the_chip_and_the_compare_preset_know_an_applied_brew(pod):
    """The chip names the original Apply writes to (D38); once applied, the
    brew's Compare preset reads from what it applied, its new base (D41)."""
    seed = _deck()
    did = _brew_from(seed, "2026-10-13T15:55:07Z")
    conn = db.connect("brewer")
    for at, reason in (("2026-10-13T15:55:07Z", "start"), ("2026-10-14T12:00:00Z", "applied")):
        conn.execute("""INSERT INTO deck_version (deck_id, at, reason, label, cards)
                        VALUES (?, ?, ?, 'x', '[]')""", (did, at, reason))
    vid = conn.execute("SELECT MAX(id) FROM deck_version").fetchone()[0]
    conn.commit()
    conn.close()
    page = pod.me.get(f"/api/deck/{did}").json()
    assert page["brew"]["original"]["id"] == seed
    assert set(page["brew"]) == _declared("BrewChip")
    assert page["compare"] == {"a": f"version:{vid}", "b": f"deck:{did}"}


def test_the_box_can_ask_what_its_text_reads_as(pod):
    """plans/brew-import.md D45: the start box and the message box ask the
    server what a pasted list reads as before a paid turn starts. Writes
    nothing, so it is safe to call on every pause in typing."""
    lst = "\n".join(f"4 {n}" for n in (
        "Ornithopter", "Memnite", "Mox Amber", "Springleaf Drum", "Frogmite",
        "Thoughtcast", "Darksteel Citadel", "Island", "Steam Vents", "Myr Enforcer",
        "Pinnacle Emissary", "Weapons Manufacturing", "Seat of the Synod", "Island",
        "Spirebluff Canal"))
    before = pod.me.get("/api/decks").json()
    r = pod.me.post("/api/brew/read", json={"text": "beef this up\n\n" + lst,
                                            "format": "historic"})
    assert r.status_code == 200, r.text
    (l,) = r.json()["lists"]
    assert l["main"] == 60 and l["side"] == 0 and l["unresolved"] == []
    # brew-merge M6 widened the answer (2026-11-05): `reads`, what the words
    # ask for. Words that name nothing read as "not sure yet".
    words = pod.me.post("/api/brew/read", json={"text": "just words"}).json()
    assert {k: words[k] for k in ("lists", "near")} == {"lists": [], "near": []}
    assert words["reads"]["sure"] is False and words["reads"]["format"] is None
    assert pod.me.post("/api/brew/read", json={"text": 3}).status_code == 400
    assert pod.me.get("/api/decks").json() == before
