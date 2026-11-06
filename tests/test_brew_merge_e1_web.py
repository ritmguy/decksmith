"""Lane E1's routes (plans/brew-merge-build.md 5.3): create takes Commander and
the new settings, `/api/brew/read` answers `reads`, `/api/brew/openers`
exists, patch takes budget/bracket/prefer_owned, strike takes the command
zone. Against `test_web_brew`'s pod -- two empty members and an engine that
refuses by default -- with the REAL engine let back in where a test says so.
"""
import json

from decksmith import brew, db

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

from test_web_brew import NOW, THEORIST, _brew, _declared, _state, pod  # noqa: E402,F401
from web import app as webapp  # noqa: E402

# The engine as it is, before the pod fixture fakes it.
REAL = {n: getattr(brew, n) for n in ("create", "state", "update", "listing")}
MEREN = "Meren of Clan Nel Toth"


def test_commander_is_created_with_its_settings_and_no_bo(pod):
    pod.eng.allow(webapp.brew, "create", lambda conn, seed, fmt, **kw: 7)
    seed = {"kind": "idea", "text": "Meren for the pod, sacrifice loops"}
    ask = {"transcript": [{"role": "user", "content": "why is my mana bad"}],
           "handoff": {"summary": "s", "agreed": {"add": [], "remove": []},
                       "said": [], "readings": []}}
    r = pod.me.post("/api/brew", json={
        "seed": seed, "format": "commander", "bo": 3, "commander": "  Meren  ",
        "budget": 100, "bracket": 2, "prefer_owned": True, "from_ask": ask})
    assert r.status_code == 200 and r.json() == {"deck_id": 7}
    assert pod.eng.named("create")[-1] == ("create", (seed, "commander"), {
        "name": None, "commander": "Meren", "budget": 100, "bracket": 2,
        "prefer_owned": True, "from_ask": ask})


def test_a_commander_brew_end_to_end_matches_the_contract(pod):
    """The real engine behind the real route: create, then the state the
    workspace draws, every declared field present, the strip by frame."""
    for n in ("create", "state"):
        pod.eng.allow(webapp.brew, n, REAL[n])
    r = pod.me.post("/api/brew", json={"seed": {"kind": "commander", "text": MEREN},
                                       "format": "commander", "budget": 50})
    assert r.status_code == 200, r.text
    s = pod.me.get(f"/api/brew/{r.json()['deck_id']}").json()
    missing = (_declared("BrewState") | _declared("Base")) - set(s)
    assert not missing, missing
    assert s["frame"] == "commander" and s["effort"] == "medium"
    assert [c["name"] for c in s["commander"]] == [MEREN]
    assert [i["key"] for i in s["strip"]] == ["count", "lands", "waiting", "bill", "bracket"]
    pod.eng.allow(webapp.brew, "listing", REAL["listing"])
    [row] = pod.me.get("/api/brew").json()["brews"]
    assert (row["frame"], row["bo"], row["count"], row["size"]) == ("commander", None, 1, 100)
    bad = pod.me.post("/api/brew", json={"seed": {"kind": "commander", "text": "Lightning Bolt"},
                                         "format": "commander"})
    assert bad.status_code == 400 and "cannot be your commander" in bad.json()["detail"]


def test_the_box_reads_its_words_too(pod):
    r = pod.me.post("/api/brew/read", json={"text": "Meren for the pod about $100"})
    assert r.status_code == 200
    reads = r.json()["reads"]
    assert set(reads) == _declared("BrewReads")
    assert (reads["format"], reads["commander"]["name"], reads["budget"], reads["sure"]) == (
        "commander", MEREN, 100, True)
    assert pod.me.post("/api/brew/read", json={"text": "build around The Theorist"}
                       ).json()["reads"]["sure"] is False


def test_the_openers_moved_and_are_not_a_deck_id(pod):
    r = pod.me.get("/api/brew/openers")
    assert r.status_code == 200, r.text
    out = r.json()["openers"]
    assert len(out) == 3 and all(isinstance(o, str) for o in out)
    assert "Commander" in out[0]
    # Build's routes retired in Stage B (2026-11-05): the openers, the brief
    # and the one-shot build are gone, not answering a stale shape. A POST
    # meets the shell's GET-only catch-all, so "gone" is a 405 there.
    assert pod.me.get("/api/build/openers").status_code == 404
    assert pod.me.post("/api/build", json={"commander": "x"}).status_code in (404, 405)
    assert pod.me.post("/api/build/brief", json={"messages": []}).status_code in (404, 405)


def test_patch_passes_the_new_settings_and_checks_their_shape(pod):
    did, _ = _brew()
    pod.eng.allow(webapp.brew, "state", lambda conn, d: _state(d))
    for body in ({"budget": "lots"}, {"budget": 0}, {"bracket": 6}, {"bracket": True},
                 {"prefer_owned": 1}):
        assert pod.me.patch(f"/api/brew/{did}", json=body).status_code == 400, body
    pod.eng.allow(webapp.brew, "update", lambda conn, d, **kw: None)
    assert pod.me.patch(f"/api/brew/{did}", json={
        "budget": 80, "bracket": None, "prefer_owned": False}).status_code == 200
    assert pod.eng.named("update")[-1] == (
        "update", (did,), {"budget": 80, "bracket": None, "prefer_owned": False})


def test_bo_is_refused_on_a_commander_patch(pod):
    conn = db.connect("brewer")
    from decksmith import edit as E
    did = E.create_deck(conn, "Meren", "commander")
    conn.execute("""INSERT INTO brew (deck_id, bo, effort, seed, thesis, status, created_at,
                                      updated_at) VALUES (?, 1, 'medium', ?, NULL, 'draft', ?, ?)""",
                 (did, json.dumps({"kind": "idea", "text": "x"}), NOW, NOW))
    conn.commit()
    conn.close()
    pod.eng.allow(webapp.brew, "update", REAL["update"])
    r = pod.me.patch(f"/api/brew/{did}", json={"bo": 3})
    assert r.status_code == 400 and "no best-of" in r.json()["detail"]


def test_strike_takes_the_command_zone(pod):
    did, bid = _brew()
    pod.eng.allow(webapp.brew, "state", lambda conn, d: _state(d))
    pod.eng.allow(webapp.brew, "strike", lambda conn, d, b, o, z: None)
    r = pod.me.post(f"/api/brew/{did}/strike",
                    json={"batch_id": bid, "oracle_id": "abc", "zone": "commander"})
    assert r.status_code == 200
    assert pod.eng.named("strike") == [("strike", (did, bid, "abc", "commander"), {})]
