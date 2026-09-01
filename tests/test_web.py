"""The HTTP adapter.

Two properties matter more than the HTML: the corpus cannot be written through
a request, and one user's URL cannot reach another user's deck. Both are claimed
in `web/app.py`'s docstring, so both are tested rather than asserted in prose.
"""
import sqlite3
import sys
import tempfile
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


# ------------------------------------------------------------------- routes

def test_health_reports_the_corpus():
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["cards"] > 30_000


def test_index_lists_the_users_decks():
    r = client.get("/")
    assert r.status_code == 200
    names = [n for (n,) in db.connect().execute("SELECT name FROM deck")]
    for n in names:
        assert n in r.text


def test_deck_page_renders_every_finding():
    conn = db.connect()
    did = _a_deck()
    r = client.get(f"/deck/{did}")
    assert r.status_code == 200
    n = conn.execute(
        """SELECT COUNT(*) FROM finding WHERE deck_id=? AND run_id=(
               SELECT run_id FROM finding WHERE deck_id=?
               ORDER BY created_at DESC LIMIT 1)""", (did, did)).fetchone()[0]
    assert r.text.count('class="finding"') == n


def test_unknown_deck_is_404_not_a_traceback():
    assert client.get("/deck/999999").status_code == 404


def test_layers_appear_in_diagnostic_order():
    """diagnosis -> measurement -> prescription is what is wrong, how much,
    what to do. Rendering it out of order would break the page's argument."""
    body = client.get(f"/deck/{_a_deck()}").text
    seen = [l for l in ("diagnosis", "measurement", "prescription")
            if f"<h2>{l}</h2>" in body]
    order = [body.index(f"<h2>{l}</h2>") for l in seen]
    assert order == sorted(order), seen


# ---------------------------------------------------------------- the rules

def test_the_corpus_cannot_be_written_through_a_web_connection():
    """`corpus_readonly=True` is the reason a handler bug cannot damage shared
    card data. If this stops raising, that guarantee is gone."""
    conn = db.connect(corpus_readonly=True)
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        conn.execute("UPDATE corpus.card SET name=name WHERE 1=0")


def test_a_users_url_cannot_reach_another_users_deck():
    """Isolation is structural: the other database is simply not attached."""
    tmp = Path(tempfile.mkdtemp(prefix="decksmith-web-other-"))
    old = db.USERS_DIR
    mine = _a_deck()
    try:
        db.USERS_DIR = tmp
        db.create_user("stranger")
        r = client.get(f"/deck/{mine}?user=stranger")
    finally:
        db.USERS_DIR = old
    assert r.status_code == 404, "another user's deck id resolved"


# ------------------------------------------------------------------ shapes

def test_all_four_evidence_shapes_render_somewhere():
    """The whole point of the normaliser is four renderers. If a shape stops
    appearing, a partial has silently broken."""
    body = "".join(client.get(f"/deck/{d}").text
                   for (d,) in db.connect().execute("SELECT id FROM deck"))
    assert 'class="cards"' in body, "card_list did not render"
    assert 'class="bands"' in body, "bands did not render"
    assert "<table>" in body, "table did not render"
    assert 'class="bullets"' in body, "prose bullets did not render"


def test_band_marker_sits_outside_the_range_when_out_of_band():
    """The meter's only job: out-of-band must read as distance, not a number."""
    import re
    body = client.get(f"/deck/{_a_deck()}").text
    hits = re.findall(
        r'data-status="(low|high)">\s*<span class="lbl">[^<]+</span>\s*'
        r'<span class="track">.*?left:([\d.]+)%;\s*width:([\d.]+)%'
        r'.*?needle" style="left:([\d.]+)%', body, re.S)
    assert hits, "no out-of-band rows to check"
    for status, left, width, mark in hits:
        lo, hi, m = float(left), float(left) + float(width), float(mark)
        if status == "low":
            assert m < lo + 0.01, f"low marker {m} not left of band {lo}"
        else:
            assert m > hi - 0.01, f"high marker {m} not right of band {hi}"


def test_reaudit_writes_and_returns_the_findings_block():
    did = _a_deck()
    before = db.connect().execute(
        "SELECT COUNT(DISTINCT run_id) FROM finding WHERE deck_id=?", (did,)).fetchone()[0]
    r = client.post(f"/deck/{did}/audit")
    assert r.status_code == 200
    assert 'id="findings"' in r.text
    after = db.connect().execute(
        "SELECT COUNT(DISTINCT run_id) FROM finding WHERE deck_id=?", (did,)).fetchone()[0]
    assert after == before + 1, "re-audit did not persist a new run"


# ------------------------------------------------------------------ editing

def test_add_and_remove_round_trip_over_http():
    conn, did = db.connect(), _a_deck()
    oid = conn.execute("SELECT oracle_id FROM card WHERE name='Sol Ring'").fetchone()[0]
    size = lambda: db.connect().execute(
        "SELECT COALESCE(SUM(quantity),0) FROM deck_card WHERE deck_id=?",
        (did,)).fetchone()[0]
    before = size()
    r = client.post(f"/deck/{did}/cards?oracle_id={oid}")
    assert r.status_code == 200
    assert size() == before + 1
    r = client.post(f"/deck/{did}/cards/remove?oracle_id={oid}")
    assert r.status_code == 200
    assert size() == before


def test_a_mutation_announces_deckchanged():
    """The findings and upgrade blocks refetch on this event. Without the
    header the page shows a stale audit beside a changed deck, which is worse
    than not updating at all."""
    conn, did = db.connect(), _a_deck()
    oid = conn.execute("SELECT oracle_id FROM card WHERE name='Sol Ring'").fetchone()[0]
    r = client.post(f"/deck/{did}/cards?oracle_id={oid}")
    assert r.headers.get("HX-Trigger") == "deckChanged"
    client.post(f"/deck/{did}/cards/remove?oracle_id={oid}")


def test_editing_another_users_deck_is_refused_over_http():
    tmp = Path(tempfile.mkdtemp(prefix="decksmith-web-edit-"))
    old, mine = db.USERS_DIR, _a_deck()
    conn = db.connect()
    oid = conn.execute("SELECT oracle_id FROM card WHERE name='Sol Ring'").fetchone()[0]
    try:
        db.USERS_DIR = tmp
        db.create_user("interloper")
        r = client.post(f"/deck/{mine}/cards?oracle_id={oid}&user=interloper")
    finally:
        db.USERS_DIR = old
    assert r.status_code == 404


def test_search_endpoint_renders_add_buttons():
    body = client.get(f"/deck/{_a_deck()}/search?q=sol+ring").text
    assert "Sol Ring" in body
    assert "hx-post" in body


# ------------------------------------------------------------------- corpus

def test_corpus_page_lists_every_role_worst_first():
    r = client.get("/corpus")
    assert r.status_code == 200
    from decksmith.roles import ROLES
    for role in ROLES:
        assert f"/corpus/{role}" in r.text, role


def test_corpus_role_page_shows_the_definition_and_the_cards():
    from decksmith.roles import ROLES
    r = client.get("/corpus/sac_outlet")
    assert r.status_code == 200
    assert ROLES["sac_outlet"][:40] in r.text, "definition not shown"
    assert 'class="oracle"' in r.text, "no card text rendered"


def test_corpus_unknown_role_is_404():
    assert client.get("/corpus/not_a_role").status_code == 404


def test_corpus_views_change_the_result_set():
    a = client.get("/corpus/sac_outlet?view=all").text
    b = client.get("/corpus/sac_outlet?view=fp").text
    assert a != b


def test_deck_list_ships_no_card_images():
    """89 scans is ~7 MB. A closed <details> does NOT defer them -- measured --
    so the body is fetched on first open instead. If scans reappear in this
    markup, that deferral is gone."""
    body = client.get(f"/deck/{_a_deck()}/cards").text
    assert 'class="scan"' not in body, "card images leaked into the deck list"
    assert "/card/" in body, "no on-demand card fetch wired up"


def test_card_route_returns_art_and_text():
    conn = db.connect()
    oid = conn.execute(
        "SELECT oracle_id FROM card WHERE name='Enlightened Tutor'").fetchone()[0]
    r = client.get(f"/card/{oid}")
    assert r.status_code == 200
    assert "cards.scryfall.io" in r.text
    assert "Search your library" in r.text


def test_unknown_card_is_404():
    assert client.get("/card/not-an-oracle-id").status_code == 404


def test_import_page_renders():
    assert "Paste a decklist" in client.get("/import").text


def test_import_post_creates_audits_and_reports_typos():
    r = client.post("/import", content=(
        "format=commander&name=&decklist="
        "Commander%0A1%20Aurelia%2C%20Exemplar%20of%20Justice%0A"
        "Deck%0A1%20Sol%20Ring%0A1%20Lighming%20Bolt%0A30%20Mountain"),
        headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 200
    assert "Lighming Bolt" in r.text            # the typo is named, not eaten
    conn = db.connect()
    did, name = conn.execute(
        "SELECT id, name FROM deck ORDER BY id DESC LIMIT 1").fetchone()
    assert name == "Aurelia"                    # blank name -> the commander's
    n = conn.execute("SELECT COALESCE(SUM(quantity),0) FROM deck_card"
                     " WHERE deck_id=?", (did,)).fetchone()[0]
    assert n == 32
    assert conn.execute("SELECT COUNT(*) FROM finding WHERE deck_id=?",
                        (did,)).fetchone()[0] > 0   # audited on arrival
    conn.execute("DELETE FROM deck WHERE id=?", (did,)); conn.commit()
