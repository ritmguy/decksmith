"""The HTTP adapter, now a JSON API under a Svelte SPA.

Two properties matter more than any payload: the corpus cannot be written
through a request, and one user's URL cannot reach another user's deck. Both
are claimed in `web/app.py`'s docstring, so both are tested rather than
asserted in prose.
"""
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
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
    for path in ("/", f"/deck/{_a_deck()}", "/import", "/corpus"):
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
    assert b["name"] == "Aurelia"                 # blank name -> the commander's
    conn = db.connect()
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
