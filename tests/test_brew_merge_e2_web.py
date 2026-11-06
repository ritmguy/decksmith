"""Lane E2's route (plans/brew-merge-build.md 5.3): `POST /api/brew/{id}/turn`
takes `{"fill": true}` with no message -- Build the rest (M2) -- streams
`{"stage": "filling", "slots": N}` first, and records the member's line as
"Build the rest". Against `test_web_brew`'s pod (two empty members, an engine
that refuses by default), with the REAL engine let back in for one turn.
"""
from decksmith import brew, db

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

from test_brew import Script, add, call, say  # noqa: E402
from test_web_brew import _brew, _events, pod  # noqa: E402,F401
from web import app as webapp  # noqa: E402

REAL = {n: getattr(brew, n) for n in ("create", "state", "turn_setup", "turn_events")}
MEREN = "Meren of Clan Nel Toth"


def test_fill_true_with_no_message_is_build_the_rest(pod):
    did, _ = _brew()
    pod.eng.allow(webapp.brew, "turn_setup", lambda conn, d, m, fill=False: {"deck_id": d})
    pod.eng.allow(webapp.brew, "turn_events", lambda plan, provider, connect: iter(
        [{"stage": "filling", "slots": 59}, {"delta": "Filled."}]))
    r = pod.me.post(f"/api/brew/{did}/turn", json={"fill": True})
    assert r.status_code == 200, r.text
    assert _events(r) == [{"stage": "filling", "slots": 59}, {"delta": "Filled."},
                          {"done": True}]
    assert pod.eng.named("turn_setup") == [("turn_setup", (did, ""), {"fill": True})]


def test_a_turn_is_words_or_a_fill_never_both_and_never_neither(pod):
    """Refused before the engine is asked anything (`turn_setup` is
    forbidden by the pod)."""
    did, _ = _brew()
    for body in ({"fill": True, "message": "and make it cheap"}, {"fill": "yes"},
                 {"fill": 1}, {"fill": False}, {}, {"fill": False, "message": "  "}):
        r = pod.me.post(f"/api/brew/{did}/turn", json=body)
        assert r.status_code == 400, body
    # An empty message beside the fill is the page's default, not a second turn.
    pod.eng.allow(webapp.brew, "turn_setup", lambda conn, d, m, fill=False: {})
    pod.eng.allow(webapp.brew, "turn_events", lambda plan, provider, connect: iter([]))
    assert pod.me.post(f"/api/brew/{did}/turn",
                       json={"fill": True, "message": ""}).status_code == 200


def test_a_full_deck_is_a_400_with_the_engines_words(pod):
    did, _ = _brew()

    def full(conn, d, m, fill=False):
        raise ValueError("the deck is full: Build the rest has no empty slot to fill")

    pod.eng.allow(webapp.brew, "turn_setup", full)
    r = pod.me.post(f"/api/brew/{did}/turn", json={"fill": True})
    assert r.status_code == 400 and "the deck is full" in r.json()["detail"]


def test_build_the_rest_end_to_end_on_the_real_engine(pod, monkeypatch):
    """The real create, setup, stream and state behind the real route: the
    stage first, a batch, the transcript line, and the state the page draws
    after it -- every slot filled, priced rows, bands."""
    for n in ("create", "state", "turn_setup", "turn_events"):
        pod.eng.allow(webapp.brew, n, REAL[n])
    r = pod.me.post("/api/brew", json={"seed": {"kind": "commander", "text": MEREN},
                                       "format": "commander"})
    assert r.status_code == 200, r.text
    did = r.json()["deck_id"]
    script = Script("anthropic", [call("propose", add=[
        add("Swamp", 50, package="Lands", kind="mana"),
        add("Forest", 48, package="Lands", kind="mana"),
        add("Llanowar Elves", package="Ramp", kind="mana", why="a turn-one elf")])],
        [say("Filled: lands and an elf.")])
    monkeypatch.setattr(webapp.advisor, "default_provider", lambda effort=None: script)
    r = pod.me.post(f"/api/brew/{did}/turn", json={"fill": True})
    assert r.status_code == 200, r.text
    evs = _events(r)
    assert evs[0] == {"stage": "filling", "slots": 99}
    batch = next(e["batch"] for e in evs if "batch" in e)
    assert sum(e["qty"] for e in batch["add"]) == 99
    assert all(e["price"] is not None for e in batch["add"])     # paper: a $ per row
    assert evs[-1] == {"done": True}
    s = pod.me.get(f"/api/brew/{did}").json()
    assert s["empty"] == 0 and s["side"] == 0 and s["owned"] is None
    said = [m["text"] for m in s["messages"] if m["role"] == "user"]
    assert said == ["Build the rest"]
    assert s["bands"] and s["bands_source"].startswith(
        webapp.A.baselines(db.connect("brewer"), "commander")["label"])
    # Usage is logged under brew, as any turn: one row per model call.
    rows = db.connect("brewer").execute("SELECT route FROM llm_usage").fetchall()
    assert [r[0] for r in rows] == ["brew"] * len(script.seen) == ["brew", "brew"]
