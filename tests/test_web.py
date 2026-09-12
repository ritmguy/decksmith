"""The HTTP adapter, now a JSON API under a Svelte SPA.

Two properties matter more than any payload: the corpus cannot be written
through a request, and one user's URL cannot reach another user's deck. Both
are claimed in `web/app.py`'s docstring, so both are tested rather than
asserted in prose.
"""
import sqlite3
from pathlib import Path

import pytest

from decksmith import db  # noqa: E402

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

from fastapi.testclient import TestClient  # noqa: E402
from web.app import app  # noqa: E402

client = TestClient(app)


def _a_deck() -> int:
    return db.connect().execute("SELECT id FROM deck ORDER BY id").fetchone()[0]


# ------------------------------------------------------------------- shell

def test_health_reports_the_corpus():
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["cards"] > 30_000


def test_every_page_path_serves_the_spa_shell():
    """The SPA owns routing; the server's job is to hand it the shell (or say
    plainly that the UI build is missing rather than 404 like a broken app)."""
    # `/import` stays a real address after the builder took its page: it now
    # opens /build with the paste dialog up, so a bookmark keeps working.
    for path in ("/", f"/deck/{_a_deck()}", "/build", "/import", "/corpus"):
        r = client.get(path)
        if (Path(__file__).parent.parent / "web" / "dist" / "index.html").exists():
            assert r.status_code == 200 and 'id="app"' in r.text, path
        else:
            assert r.status_code == 503, path


# --------------------------------------------------------------------- api

def test_decks_lists_every_deck_with_triage():
    r = client.get("/api/decks")
    assert r.status_code == 200
    body = r.json()
    names = {n for (n,) in db.connect().execute("SELECT name FROM deck")}
    assert {d["name"] for d in body["decks"]} == names
    for d in body["decks"]:
        assert {"identity", "errors", "warns", "audited", "commander", "art"} <= d.keys()


def test_deck_bundle_carries_every_finding():
    conn = db.connect()
    did = _a_deck()
    r = client.get(f"/api/deck/{did}")
    assert r.status_code == 200
    b = r.json()
    n = conn.execute(
        """SELECT COUNT(*) FROM finding WHERE deck_id=? AND run_id=(
               SELECT run_id FROM finding WHERE deck_id=?
               ORDER BY created_at DESC LIMIT 1)""", (did, did)).fetchone()[0]
    assert len(b["findings"]) == n
    assert sum(g["n"] for g in b["groups"]) == b["stats"]["size"]
    assert len(b["curve"]["buckets"]) == 8


def test_unknown_deck_is_404_not_a_traceback():
    assert client.get("/api/deck/999999").status_code == 404


def test_search_finds_sol_ring():
    r = client.get(f"/api/deck/{_a_deck()}/search?q=sol r")
    assert r.json()["results"][0]["name"] == "Sol Ring"


def test_card_body_has_art_text_and_roles():
    oid = db.connect().execute(
        "SELECT oracle_id FROM card WHERE name='Sol Ring'").fetchone()[0]
    b = client.get(f"/api/card/{oid}").json()
    assert b["c"]["name"] == "Sol Ring"
    assert b["print"] is None or "image_normal" in b["print"]
    assert isinstance(b["roles"], list)


def test_add_then_remove_round_trips_and_reaudits():
    """The loop the app exists for: change a card, get a FRESH bundle back --
    counts moved, and the findings describe the deck as it now is."""
    conn, did = db.connect(), _a_deck()
    oid = conn.execute(
        "SELECT oracle_id FROM card WHERE name='Sol Ring'").fetchone()[0]
    before = client.get(f"/api/deck/{did}").json()["stats"]["size"]
    up = client.post(f"/api/deck/{did}/cards?oracle_id={oid}")
    assert up.status_code == 200
    assert up.json()["stats"]["size"] == before + 1
    down = client.post(f"/api/deck/{did}/cards/remove?oracle_id={oid}&zone=main")
    assert down.json()["stats"]["size"] == before


def test_export_serves_text_a_paste_box_can_read():
    """Plain text, not JSON, and the app's own importer is the reader that
    proves the dialect: a deck that cannot come home cannot be trusted to
    arrive anywhere else either."""
    from decksmith import edit as E
    r = client.get(f"/api/deck/{_a_deck()}/export")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert ".txt" in r.headers["content-disposition"]
    parsed = E.parse_decklist(r.text)
    conn = db.connect()
    want = sorted((c["quantity"], c["name"], c["zone"])
                  for c in E.cards(conn, _a_deck()))
    assert sorted(parsed) == want
    assert want                                  # the fixture deck has cards


def test_export_obeys_the_same_tenancy_rule_as_every_other_read(monkeypatch, tmp_path):
    """An export is a read of somebody's deck, so it refuses exactly the way
    the bundle does: an unknown `?user=` is a 400, and a real user who does
    not own that deck gets a 404 -- never someone else's decklist."""
    assert client.get(f"/api/deck/{_a_deck()}/export?user=nobody-here").status_code == 400
    did = _a_deck()
    monkeypatch.setattr(db, "USERS_DIR", tmp_path)
    db.create_user("nobody")
    assert client.get(f"/api/deck/{did}/export?user=nobody").status_code == 404


def test_a_created_deck_reports_what_the_audit_found():
    """The audit runs the moment a deck lands, so the moment it is created is
    the worst possible moment for this app to go quiet about measurement. Both
    creation paths carry the counts; the page renders them in D5's words."""
    r = client.post("/api/import", json={
        "name": "Findings On Arrival", "format": "commander",
        "decklist": "Commander\n1 Meren of Clan Nel Toth\nDeck\n1 Sol Ring\n"
                    "40 Forest\n20 Swamp\n"})
    assert r.status_code == 200
    b = r.json()
    assert b["findings"].keys() == {"errors", "warns", "total"}
    # A 62-card Commander deck cannot be clean, so this proves the counts are
    # real rather than a zeroed shape.
    assert b["findings"]["errors"] >= 1
    conn = db.connect()
    assert b["findings"]["total"] == conn.execute(
        """SELECT COUNT(*) FROM finding WHERE deck_id=? AND run_id=(
               SELECT run_id FROM finding WHERE deck_id=?
                ORDER BY created_at DESC LIMIT 1)""",
        (b["deck_id"], b["deck_id"])).fetchone()[0]
    conn.execute("DELETE FROM deck WHERE id=?", (b["deck_id"],)); conn.commit()


def test_build_openers_come_from_the_real_field():
    """The empty state used to CLAIM the engine knows what the format plays and
    then offer three hardcoded sentences. These are measurements: archetype,
    format and the share of decks that registered it."""
    b = client.get("/api/build/openers").json()
    assert b["openers"], "no field ingested at all?"
    for o in b["openers"]:
        assert o.keys() >= {"text", "format", "archetype", "share", "decks"}
        assert 0 < o["share"] <= 1 and o["decks"] > 0
        assert o["archetype"] in o["text"]
    # most-played first, and capped -- a doorway, not the Sideboard page
    shares = [o["share"] for o in b["openers"]]
    assert shares == sorted(shares, reverse=True) and len(shares) <= 4
    # Commander has no archetypes to offer and must not appear
    assert all(o["format"] != "commander" for o in b["openers"])


def test_upgrade_plan_renders_as_card_lists():
    b = client.get(f"/api/deck/{_a_deck()}/upgrade").json()
    assert "plan" in b and isinstance(b["blocks"], list)
    for blk in b["blocks"]:
        assert "cards" in blk and "title" in blk


def test_import_creates_audits_and_reports_typos():
    r = client.post("/api/import", json={
        "name": "", "format": "commander",
        "decklist": "Commander\n1 Aurelia, Exemplar of Justice\n"
                    "Deck\n1 Sol Ring\n1 Lighming Bolt\n30 Mountain"})
    assert r.status_code == 200
    b = r.json()
    assert b["unresolved"] == ["Lighming Bolt"]   # the typo is named, not eaten
    # Blank name -> the commander's, by the same chain the route uses: short
    # name, then the full name, then a number (this user already has two
    # decks called "Aurelia", which is what the chain exists for).
    conn = db.connect()
    others = {n for (n,) in conn.execute("SELECT name FROM deck WHERE id!=?",
                                         (b["deck_id"],))}
    full = "Aurelia, Exemplar of Justice"
    want = "Aurelia" if "Aurelia" not in others else full
    i = 2
    while want in others:
        want, i = f"{full} ({i})", i + 1
    assert b["name"] == want
    assert conn.execute("SELECT COUNT(*) FROM finding WHERE deck_id=?",
                        (b["deck_id"],)).fetchone()[0] > 0   # audited on arrival
    conn.execute("DELETE FROM deck WHERE id=?", (b["deck_id"],)); conn.commit()


def test_decks_carry_their_provenance():
    """The tile marks decks the model drafted. Without `source` in the SELECT
    the field is simply absent and the mark silently never renders."""
    r = client.get("/api/decks").json()
    for d in r["decks"]:
        assert "source" in d
    assert {d["source"] for d in r["decks"]} <= {"web", "llm", "manabox", None}


def test_command_zone_names_its_population_and_places_every_deck():
    b = client.get("/api/command-zone").json()
    assert b["baseline"]["label"], "a band with no named population is a number"
    assert b["bands"] and all(
        {"label", "low", "high", "source"} <= r.keys() for r in b["bands"])
    conn = db.connect()
    commander = {n for n, f in conn.execute("SELECT name, format FROM deck")
                 if f in ("commander", "brawl")}
    assert {d["name"] for d in b["decks"]} == commander, (
        "a constructed deck was measured against the precon bands")
    for d in b["decks"]:
        # Already in the band meter's shape, so the page translates no keys.
        assert all({"label", "value", "low", "high", "status"} <= r.keys()
                   for r in d["rows"])


def test_command_zone_survives_a_user_with_no_commander_decks(monkeypatch, tmp_path):
    """The yardstick IS the page; an empty pod still gets it, not a 500."""
    monkeypatch.setattr(db, "USERS_DIR", tmp_path)
    db.create_user("nobody")
    r = client.get("/api/command-zone?user=nobody")
    assert r.status_code == 200
    assert r.json()["decks"] == [] and r.json()["bands"]


def test_sideboard_and_corpus_serialize():
    sb = client.get("/api/sideboard").json()
    assert {"field", "demand", "plan", "matchups",
            "trend", "staples", "formats"} <= sb.keys()
    # Win rate is derived here because `winning` is a COUNT; a rate that came
    # back above 1.0 would mean the count was being read as one.
    assert all(0 <= f["win_rate"] <= 1 for f in sb["field"])
    assert "commander" not in sb["formats"], (
        "Commander has no sideboard and no field; it must not be offered here")
    # `plan()` selects with a `roles` set and used to ship it. The wire shape
    # is exactly two keys.
    for g in sb["plan"]["groups"]:
        for c in g["cards"]:
            assert c.keys() == {"name", "slots"}
    co = client.get("/api/corpus").json()
    assert co["cards"] > 30_000 and co["roles"]
    role = co["roles"][0]["role"]
    cr = client.get(f"/api/corpus/{role}").json()
    assert cr["total"] >= len(cr["cards"])


# ------------------------------------------------- the properties that matter

def test_the_corpus_cannot_be_written_through_a_request(monkeypatch):
    """Every GET opens the corpus read-only; prove it by trying to write."""
    from web import app as webapp
    seen = {}
    real = db.connect

    def spy(user=None, corpus_readonly=False):
        conn = real(user, corpus_readonly=corpus_readonly)
        seen["readonly"] = corpus_readonly
        if corpus_readonly:
            with pytest.raises(sqlite3.OperationalError):
                conn.execute("UPDATE card SET name='x' WHERE 1=0 OR name='x'")
                conn.execute("INSERT INTO corpus.annotation_version (version)"
                             " VALUES (999999)")
        return conn

    monkeypatch.setattr(webapp.db, "connect", spy)
    assert client.get("/api/decks").status_code == 200
    assert seen["readonly"] is True


def test_one_users_url_cannot_reach_anothers_deck():
    """Tenancy is structural: an unknown user is refused, not defaulted."""
    assert client.get("/api/decks?user=nobody-here").status_code == 400
    assert client.get(f"/api/deck/{_a_deck()}?user=nobody-here").status_code == 400


def test_a_truncated_answer_is_said_not_swallowed(monkeypatch):
    """`max_tokens` is a thinking PLUS output budget on an adaptive model, so
    an answer can stop mid-sentence with the stream ending cleanly -- measured:
    619 of 1,310 output tokens went to reasoning on one ordinary question. The
    route turns that into the contract's `error`, so the drawer keeps the
    partial answer and says under it that there is more, rather than letting
    half an opinion read as the whole one.
    """
    import json as _json
    from web import app as webapp

    class Cut:
        def stream_events(self, system, messages, max_tokens):
            yield {"type": "text", "text": "add ramp"}
            yield {"type": "truncated", "text": ""}

        def stream(self, system, messages, max_tokens):
            yield "add ramp"

    monkeypatch.setattr(webapp.advisor, "available", lambda: True)
    monkeypatch.setattr(webapp.advisor, "default_provider", lambda: Cut())
    r = client.post(f"/api/deck/{_a_deck()}/ask", json={"question": "what now?"})
    events = [_json.loads(l[6:]) for l in r.text.splitlines()
              if l.startswith("data: ")]
    assert {"delta": "add ramp"} in events, "the partial answer must still arrive"
    assert any("length limit" in (e.get("error") or "") for e in events)
    # `truncated` must never ride on `delta`: the drawer concatenates those
    # into the answer, so an empty delta is the shape of that bug.
    assert all(e.get("delta") != "" for e in events)


def test_brief_streams_prose_and_a_typed_spec(monkeypatch):
    """The builder's brief conversation. `spec` is a fifth event on the ONE SSE
    contract, not a fenced block the page digs out of prose -- the deck builder
    already concatenates `delta` into a decklist, and a second in-band format
    would be that trap twice. The fence must not reach the client at all.
    """
    import json as _json
    from web import app as webapp

    class Brief:
        def stream(self, system, messages, max_tokens):
            yield 'Jeskai Control is 8% of the field. Calling it "Jeskai Spice".\n'
            yield '```json\n{"name": "Jeskai Spice", "format": "standard", '
            yield '"commander": "", "theme": "off-meta control", "budget": null, '
            yield '"bracket": null, "prefer_owned": true}\n```'

    monkeypatch.setattr(webapp.advisor, "available", lambda: True)
    monkeypatch.setattr(webapp.advisor, "default_provider", lambda: Brief())
    r = client.post("/api/build/brief",
                    json={"messages": [{"role": "user", "content": "jeskai control, spicy"}]})
    assert r.status_code == 200
    events = [_json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]
    text = "".join(e.get("delta", "") for e in events)
    assert "Jeskai Spice" in text
    assert "```" not in text and "json" not in text, (
        "the fence leaked into the prose the page renders")
    spec = next(e["spec"] for e in events if "spec" in e)
    assert spec["name"] == "Jeskai Spice" and spec["format"] == "standard"
    assert spec.keys() >= {"name", "format", "commander", "theme",
                           "budget", "bracket", "prefer_owned"}
    # ...and the spec is exactly what /api/build already reads.
    assert events[-1] == {"done": True}


def test_a_brief_with_no_message_is_a_400_not_a_stream():
    assert client.post("/api/build/brief", json={"messages": []}).status_code in (400, 503)


def test_ask_streams_sse_and_hides_without_a_key(monkeypatch):
    """The ask route is SSE over the provider seam; without a key it is a
    clean 503 and the UI never shows the tab (llm=false in every bundle)."""
    from web import app as webapp

    monkeypatch.setattr(webapp.advisor, "available", lambda: False)
    assert client.get("/api/meta").json()["llm"] is False
    assert client.post(f"/api/deck/{_a_deck()}/ask",
                       json={"question": "hi"}).status_code == 503

    monkeypatch.setattr(webapp.advisor, "available", lambda: True)
    # The route consumes `ask_events` now: typed chunks, so reasoning can be
    # shown without becoming part of the answer.
    monkeypatch.setattr(webapp.advisor, "ask_events",
                        lambda conn, did, q, h: iter([
                            {"type": "thinking", "text": "weighing ramp"},
                            {"type": "text", "text": "an "},
                            {"type": "text", "text": "answer"}]))
    r = client.post(f"/api/deck/{_a_deck()}/ask", json={"question": "hi"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    lines = [l for l in r.text.split("\n\n") if l.startswith("data: ")]
    assert '{"thinking": "weighing ramp"}' in lines[0]
    assert '{"delta": "an "}' in lines[1]
    assert '"done": true' in lines[-1]
    # The drawer appends deltas into the reply it renders, so reasoning
    # arriving as a delta would print as the answer.
    assert "weighing ramp" not in "".join(l for l in lines if '"delta"' in l)


def test_deleting_a_deck_takes_its_cards_and_findings_with_it():
    """The cascade is declared in the schema, so this asserts it is actually
    ON -- a deck deleted with foreign keys off would orphan every row."""
    from decksmith import db, edit as E
    conn = db.connect()
    did = E.import_text(conn, "Delete me", "commander",
                        "Commander\n1 Sol Ring\nDeck\n1 Lightning Bolt")["deck_id"]
    conn.execute("""INSERT INTO finding (deck_id, layer, code, claim, severity, run_id,
                    created_at) VALUES (?,'diagnosis','TEST','x','info','r','now')""", (did,))
    conn.commit()

    assert client.delete(f"/api/deck/{did}").json()["name"] == "Delete me"
    assert client.get(f"/api/deck/{did}").status_code == 404
    assert client.delete(f"/api/deck/{did}").status_code == 404      # gone stays gone
    for table in ("deck_card", "finding"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE deck_id=?",
                            (did,)).fetchone()[0] == 0, table


def test_build_streams_stages_and_validates_the_brief(monkeypatch):
    """POST /api/build is the same SSE contract carrying `stage` events, and
    everything that can be refused cheaply is refused as HTTP, not as text
    inside a 200."""
    from web import app as webapp

    monkeypatch.setattr(webapp.advisor, "available", lambda: False)
    assert client.post("/api/build", json={"commander": "x"}).status_code == 503

    monkeypatch.setattr(webapp.advisor, "available", lambda: True)
    # neither a commander nor a theme, and an unknown format: both 400
    assert client.post("/api/build", json={}).status_code == 400
    assert client.post("/api/build",
                       json={"commander": "x", "format": "pinochle"}).status_code == 400
    assert client.post("/api/build?user=nobody-here",
                       json={"commander": "x"}).status_code == 400

    monkeypatch.setattr(webapp.advisor, "build_deck", lambda conn, spec: iter([
        {"stage": "drafting"}, {"stage": "landing"},
        {"stage": "done", "deck_id": 1, "name": "Test", "cards": 100,
         "unresolved": [], "commander": "Someone"}]))
    r = client.post("/api/build", json={"commander": "Someone", "budget": 150})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    lines = [l for l in r.text.split("\n\n") if l.startswith("data: ")]
    assert '"stage": "drafting"' in lines[0]
    assert '"deck_id": 1' in lines[-2]
    assert '"done": true' in lines[-1]


# ----------------------------------------------------- session 5b contracts

def _deck_in(fmt: str) -> int:
    row = db.connect().execute(
        "SELECT id FROM deck WHERE format=? ORDER BY id LIMIT 1", (fmt,)).fetchone()
    if not row:
        pytest.skip(f"no {fmt} deck in the user database")
    return row[0]


def test_strip_is_a_list_of_verdict_objects():
    """C1: one object per cell, verdict computed server-side from the raw
    value against the band -- never by a model (D8)."""
    from decksmith import audit as A
    keys = {"key", "label", "value", "base", "who", "low", "high", "verdict"}
    for fmt in ("commander", "modern"):
        b = client.get(f"/api/deck/{_deck_in(fmt)}").json()
        assert [c["key"] for c in b["strip"]] == [
            "lands", "ramp", "sources", "avg_mv", "tutors", "salt", "combos"]
        for c in b["strip"]:
            assert set(c) == keys, c
            assert isinstance(c["value"], str)
            assert c["verdict"] in ("below", "typical", "above", None)
        combos = b["strip"][-1]
        assert combos["base"] is None and combos["verdict"] is None
        if not b["baseline"]["n"]:
            assert all(c["verdict"] is None for c in b["strip"])
            continue
        for c in b["strip"][:-1]:
            assert c["base"] is not None and c["who"] in ("precon", "player", "field")
            assert c["low"] is not None and c["high"] is not None
            # The word is checkable against the band it came with.
            assert c["verdict"] == A.stat_verdict(
                b["stats"][c["key"]], c["low"], c["high"])
        # A caption for the strip, and a population per stat (C2) -- Modern
        # shipped `labels: {}` and the page fell back to the mixed label.
        assert b["baseline"]["label"]
        assert {c["key"] for c in b["strip"][:-1]} <= set(b["baseline"]["labels"])


def test_a_clean_archetype_pass_is_a_field_not_a_finding():
    """C6/D13: deck 194 is clean against 418 Boros Energy decks and used to
    emit nothing, so "Nothing to flag" read the same as "not supported"."""
    from decksmith import role_budget as BU
    did = _deck_in("modern")
    b = client.get(f"/api/deck/{did}").json()
    assert "pass" in b["archetype"]
    p = b["archetype"]["pass"]
    if p is not None:
        assert set(p) == {"archetype", "n", "roles"}
        assert p["n"] >= BU.MIN_FIELD_N
        assert set(p["roles"]) == set(BU.TARGETS)
        assert "ROLE_BUDGET" not in {f["code"] for f in b["findings"]}
    name = db.connect().execute("SELECT name FROM deck WHERE id=?", (did,)).fetchone()[0]
    if name == "Boros Energy":
        assert p and p["archetype"] == "Boros Energy" and p["n"]
    # Commander has no archetype and therefore no pass.
    assert client.get(f"/api/deck/{_deck_in('commander')}").json()["archetype"] is None


def test_sideboard_line_describes_and_does_not_judge():
    """C4/D11: once the maindeck is measured alone, the 15 sideboard cards
    stay visible -- with no baseline and no verdict, because there is no
    sideboard population to draw one from."""
    b = client.get(f"/api/deck/{_deck_in('modern')}").json()
    sb = b["sideboard"]
    n_side = db.connect().execute(
        "SELECT COALESCE(SUM(quantity),0) FROM deck_card WHERE deck_id=? AND zone='side'",
        (b["deck"]["id"],)).fetchone()[0]
    if not n_side:
        assert sb is None
    else:
        assert set(sb) == {"size", "lands", "avg_mv", "salt", "curve"}
        assert sb["size"] == n_side
        assert len(sb["curve"]["buckets"]) == 8
        assert sum(sb["curve"]["buckets"]) == n_side - sb["lands"]
        # and the maindeck numbers no longer include them
        assert b["stats"]["size"] + n_side == sum(g["n"] for g in b["groups"])
    assert client.get(f"/api/deck/{_deck_in('commander')}").json()["sideboard"] is None


def test_formats_endpoint_says_which_formats_are_measured():
    """C5: the server owns which formats have a population; Import and
    BuildDeck read it rather than each hardcoding a different subset."""
    from decksmith import audit as A, formats as FM
    r = client.get("/api/formats")
    assert r.status_code == 200
    rows = r.json()
    assert [f["key"] for f in rows] == list(FM.FORMATS)
    for f in rows:
        assert set(f) == {"key", "name", "deck_size", "has_commander",
                          "sideboard", "measured", "population", "n"}
        assert f["measured"] == (f["n"] >= A.MIN_POPULATION)
        assert (f["population"] is not None) == f["measured"]
        assert f["sideboard"] == (FM.FORMATS[f["key"]].sideboard > 0)
    by = {f["key"]: f for f in rows}
    assert by["commander"]["measured"] and by["brawl"]["measured"]   # D15
    assert by["brawl"]["population"] == by["commander"]["population"]
    assert not by["pauper"]["measured"] and by["pauper"]["population"] is None


def test_command_zone_carries_the_footnote_numbers():
    """D6: the footnote is written from these, never typed in."""
    b = client.get("/api/command-zone").json()
    c = b["comparison"]
    assert set(c) == {"precon", "player", "precon_n", "player_n", "annotated_n"}
    assert c["precon_n"] == b["baseline"]["n"]
    assert set(c["precon"]) == {"lands", "ramp", "sources", "avg_mv", "tutors", "salt"}


def test_upgrade_picks_say_which_bracket_they_take_the_deck_to():
    """C8/D2: the floor was in the payload and never in the sentence."""
    b = client.get(f"/api/deck/{_deck_in('commander')}/upgrade").json()
    combos = [c for blk in b["blocks"] for c in blk["cards"] if c["tag"] == "combo"]
    if not combos:
        pytest.skip("no combo picks for this deck")
    for c in combos:
        assert "takes this deck to bracket " in (c["detail"] or ""), c


def test_duplicate_auto_names_fall_back_to_the_full_commander_name(monkeypatch, tmp_path):
    """4.7b: two tiles called "Aurelia" with the same art were
    indistinguishable. The full name is more use than "Aurelia (2)"."""
    monkeypatch.setattr(db, "USERS_DIR", tmp_path)
    db.create_user("pod")
    body = {"name": "", "format": "commander",
            "decklist": "Commander\n1 Aurelia, Exemplar of Justice\nDeck\n1 Sol Ring"}
    names = [client.post("/api/import?user=pod", json=body).json()["name"]
             for _ in range(3)]
    assert names == ["Aurelia", "Aurelia, Exemplar of Justice",
                     "Aurelia, Exemplar of Justice (2)"]


# ------------------------------------------------------------------ scanner

def test_meta_carries_the_scan_gate():
    """Decision B's server half. The UI hides every scan affordance when this
    is false -- the `advisor.available()` -> `llm: false` posture, because a
    camera button whose OCR never loads reads as broken, not unavailable."""
    b = client.get("/api/meta").json()
    assert isinstance(b["scan"], bool)


def test_scan_resolve_accepts_a_mangled_real_read():
    """A real read off a real card. Nothing but a string crosses the wire."""
    b = client.post("/api/scan/resolve",
                    json={"text": "j Archfiend of Ifnir S"}).json()
    assert b["accepted"] is True
    assert b["hits"][0]["name"] == "Archfiend of Ifnir"
    assert b["hits"][0]["score"] <= b["threshold"]
    # Named fields, not a positional tuple: the client reads hits[0].name.
    assert set(b["hits"][0]) == {"score", "oracle_id", "name"}


def test_scan_resolve_refuses_garbage_and_still_offers_picks():
    """`accepted: false` is the whole safety property -- 'Dicicoiiinger' once
    confidently became *Vicious Hunger*. The hits still come back so a
    rejected read can be one tap from right instead of a dead end."""
    b = client.post("/api/scan/resolve", json={"text": "Dicicoiiinger"}).json()
    assert b["accepted"] is False
    assert 0 < len(b["hits"]) <= 3          # top 5 is identical to top 3


def test_scan_resolve_on_nothing_is_not_an_error():
    """The phone posts whatever OCR produced, including the empty string."""
    b = client.post("/api/scan/resolve", json={"text": ""}).json()
    assert b == {"hits": [], "accepted": False, "threshold": 0.30}


def test_scan_lands_a_new_deck_through_the_import_path(monkeypatch, tmp_path):
    """D2: a scan into a new deck IS an import, so a misread fails exactly
    like a typo and the existing unresolved reporting covers it."""
    monkeypatch.setattr(db, "USERS_DIR", tmp_path)
    db.create_user("scan")
    b = client.post("/api/scan/land?user=scan", json={
        "names": ["Aurelia, Exemplar of Justice", "Sol Ring", "Mountain",
                  "Nnot A Card"],
        "commander": "Aurelia, Exemplar of Justice"}).json()
    assert b["name"] == "Aurelia"                  # named after the commander
    assert b["unresolved"] == ["Nnot A Card"]
    assert b["commander"] == "Aurelia, Exemplar of Justice"
    conn = db.connect("scan")
    zones = dict(conn.execute(
        """SELECT c.name, dc.zone FROM deck_card dc JOIN card c USING(oracle_id)
           WHERE dc.deck_id=?""", (b["deck_id"],)))
    assert zones["Aurelia, Exemplar of Justice"] == "commander"
    assert zones["Sol Ring"] == "main"


def test_scan_lands_into_an_open_deck_and_reaudits():
    """The other entry point. Same scanner, and the deck bundle comes back so
    the page it was opened from does not have to refetch."""
    conn = db.connect()
    deck_id = conn.execute(
        """SELECT d.id FROM deck d WHERE d.format='commander'
           AND NOT EXISTS (SELECT 1 FROM deck_card WHERE deck_id=d.id
                           AND oracle_id=(SELECT oracle_id FROM card
                                          WHERE name='Sol Ring'))
           ORDER BY d.id LIMIT 1""").fetchone()
    if not deck_id:
        pytest.skip("every commander deck already runs Sol Ring")
    deck_id = deck_id[0]
    before = conn.execute("SELECT COALESCE(SUM(quantity),0) FROM deck_card "
                          "WHERE deck_id=?", (deck_id,)).fetchone()[0]
    b = client.post("/api/scan/land", json={
        "names": ["Sol Ring", "Nnot A Card"], "deck_id": deck_id}).json()
    assert b["cards"] == 1 and b["unresolved"] == ["Nnot A Card"]
    assert b["deck"]["deck"]["id"] == deck_id      # the re-audited bundle
    after = conn.execute("SELECT COALESCE(SUM(quantity),0) FROM deck_card "
                         "WHERE deck_id=?", (deck_id,)).fetchone()[0]
    assert after == before + 1
    conn.execute("""DELETE FROM deck_card WHERE deck_id=? AND oracle_id=
                    (SELECT oracle_id FROM card WHERE name='Sol Ring')""",
                 (deck_id,))
    conn.commit()


def test_scan_lands_nothing_is_a_400_not_an_empty_deck():
    r = client.post("/api/scan/land", json={"names": []})
    assert r.status_code == 400


def test_one_users_url_cannot_land_a_scan_in_anothers_deck():
    r = client.post("/api/scan/land?user=nobody-at-all",
                    json={"names": ["Sol Ring"], "deck_id": _a_deck()})
    assert r.status_code in (400, 404)


def test_deck_bundle_matches_the_typescript_contract():
    """`webapp/src/lib/types.ts` is the frontend's picture of this payload, and
    it was DERIVED from the payload -- so `svelte-check` can prove the page
    reads the type correctly and can say nothing at all about whether the type
    still matches the server. A field renamed in `app.py` would type-check
    perfectly and render blank, which is the exact failure this plan exists to
    stop. This is the other half of the seam.

    Reads the type as text rather than importing a TS toolchain: there is no
    node on the host, and the file's shape is stable enough that a regex over
    one block is cheaper and more honest than a parser.
    """
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent
           / "webapp" / "src" / "lib" / "types.ts").read_text()

    def keys_of(block: str) -> set[str]:
        m = re.search(rf"export type {block} = (?:Base & )?\{{(.*?)\n\}}", src, re.S)
        assert m, f"{block} not found in types.ts"
        return set(re.findall(r"^  (\w+)\??:", m.group(1), re.M))

    declared = keys_of("DeckBundle") | keys_of("Base")
    for fmt in ("commander", "modern"):
        got = set(client.get(f"/api/deck/{_deck_in(fmt)}").json())
        missing = declared - got
        assert not missing, f"{fmt}: types.ts declares fields the API does not send: {missing}"
        # The reverse is NOT asserted: the server may send more than the page
        # has bothered to type, and typing a field nobody reads is busywork.


def _declared(block: str) -> set[str]:
    """Top-level keys `types.ts` declares for one type. Read as TEXT: there is
    no node on the host, and a regex over one block is cheaper and more honest
    than standing up a TS toolchain to parse a file this stable."""
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent
           / "webapp" / "src" / "lib" / "types.ts").read_text()
    m = re.search(rf"export type {block} = (?:Base & )?\{{(.*?)\n\}}", src, re.S)
    assert m, f"{block} not found in types.ts"
    return set(re.findall(r"^  (\w+)\??:", m.group(1), re.M))


def test_list_payloads_match_the_typescript_contract():
    """`/api/decks` and `/api/corpus`, typed 2026-09-12 when the last of the
    `: any` went. Same seam as the deck bundle: svelte-check proves the page
    reads the type, and only this proves the type still matches the server."""
    for block, url, has_base in (("DecksPayload", "/api/decks", True),
                                 ("CorpusPayload", "/api/corpus", False)):
        declared = _declared(block) | (_declared("Base") if has_base else set())
        got = set(client.get(url).json())
        assert not declared - got, f"{url}: types.ts declares {declared - got}"
        if not has_base:
            # /api/corpus carries no `_base()`. Asserting it did would encode
            # the envelope inconsistency as though it were intended.
            assert "llm" not in got, "corpus grew an envelope; update types.ts"


def test_sideboard_payload_matches_the_typescript_contract():
    """Same seam, the other payload the plan named. `/api/sideboard` carries no
    `_base()`, so `Base` is deliberately NOT unioned in here -- asserting it
    would encode the envelope inconsistency as if it were intended."""
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent
           / "webapp" / "src" / "lib" / "types.ts").read_text()
    m = re.search(r"export type SideboardPayload = \{(.*?)\n\}", src, re.S)
    assert m, "SideboardPayload not found in types.ts"
    declared = set(re.findall(r"^  (\w+)\??:", m.group(1), re.M))
    got = set(client.get("/api/sideboard?format=modern").json())
    assert not declared - got, f"types.ts declares fields the API does not send: {declared - got}"
