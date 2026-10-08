"""The normaliser is the contract between the terminal and the web view.

Its whole value is that a renderer needs four cases instead of twenty. That only
holds if every code the engine can emit actually declares a kind and produces a
payload -- otherwise a new finding silently falls through to prose and its
evidence stops being drawn at all, in both consumers at once.
"""
import json
import re
from pathlib import Path

from decksmith import audit, db, findings as F

ROOT = Path(__file__).resolve().parent.parent


def _emitted_codes() -> set[str]:
    """Codes the engine can actually emit, read from the `add(...)` calls.

    Two spellings, because the audit uses both: a bare literal, and a constant
    borrowed from the module that owns it (`legality.ILLEGAL_CARD`). A
    literals-only scan reported this contract satisfied while checking none of
    the three legality codes -- found 2026-09-21, when UNRELEASED_CARD was
    added and the test that exists to catch a missing KINDS entry did not.
    """
    import importlib
    src = (ROOT / "decksmith" / "audit.py").read_text()
    codes = set(re.findall(r'add\(\s*"[a-z]+"\s*,\s*"([A-Z][A-Z0-9_]+)"', src))
    for mod, attr in re.findall(
            r'add\(\s*"[a-z]+"\s*,\s*(\w+)\.([A-Z][A-Z0-9_]+)', src):
        try:
            value = getattr(importlib.import_module(f"decksmith.{mod}"), attr, None)
        except ModuleNotFoundError:
            continue
        if isinstance(value, str):
            codes.add(value)
    return codes


def test_every_emitted_code_declares_a_kind():
    """A code with no declared kind renders as bare prose and its evidence is
    dropped -- in the terminal AND the web view. Declare it instead."""
    missing = _emitted_codes() - set(F.KINDS)
    assert not missing, f"finding codes with no declared kind: {sorted(missing)}"


def test_kinds_only_name_shapes_that_have_a_builder():
    assert set(F.KINDS.values()) <= {F.CARD_LIST, F.TABLE, F.BANDS, F.PROSE}


def test_every_live_finding_normalises_to_a_payload():
    """Run over the findings actually in the database, not a fixture: these are
    the shapes the renderers will meet."""
    conn = db.connect()
    rows = conn.execute("SELECT * FROM finding").fetchall()
    assert rows, "no findings to check -- run `decksmith audit` first"
    for r in rows:
        n = F.normalise(r)
        assert n["kind"] in (F.CARD_LIST, F.TABLE, F.BANDS, F.PROSE)
        p = n["payload"]
        if n["kind"] == F.CARD_LIST:
            assert isinstance(p["cards"], list)
            for it in p["cards"]:
                assert it["name"], f"{r['code']}: card with no name -- {it}"
        elif n["kind"] == F.TABLE:
            assert p["columns"]
            for row in p["rows"]:
                assert len(row) == len(p["columns"]), f"{r['code']}: ragged row"
        elif n["kind"] == F.BANDS:
            for b in p["rows"]:
                assert b["label"] and b["value"] is not None, f"{r['code']}: {b}"


def test_evidence_bearing_codes_actually_produce_content():
    """The drift guard. A renamed evidence key still normalises -- to an EMPTY
    list -- so 'it did not crash' proves nothing. Codes that carry evidence must
    yield rows a reader can see."""
    conn = db.connect()
    HAS_EVIDENCE = {"COMBO_ONE_AWAY", "MANA_PLAN", "MANA_UNCASTABLE",
                    "MANA_STRAINED", "ROLE_BUDGET"}
    seen = set()
    for r in conn.execute("SELECT * FROM finding"):
        if r["code"] not in HAS_EVIDENCE:
            continue
        n = F.normalise(r)
        p = n["payload"]
        rows = p.get("cards") or p.get("rows") or []
        assert rows, (
            f"{r['code']} normalised to nothing -- an evidence key was probably "
            f"renamed. Stored: {sorted(json.loads(r['evidence'] or '{}'))}")
        seen.add(r["code"])
    assert seen, "none of the evidence-bearing codes were present to check"


def test_runs_are_ordered_newest_first():
    conn = db.connect()
    did = conn.execute("SELECT deck_id FROM finding LIMIT 1").fetchone()[0]
    rs = F.runs(conn, did)
    assert rs
    assert [r["created_at"] for r in rs] == sorted(
        (r["created_at"] for r in rs), reverse=True)


def test_for_run_defaults_to_the_latest_and_sorts_by_severity():
    conn = db.connect()
    did = conn.execute("SELECT deck_id FROM finding LIMIT 1").fetchone()[0]
    fs = F.for_run(conn, did)
    assert fs
    order = [F.SEVERITY_ORDER.get(f["severity"], 9) for f in fs]
    assert order == sorted(order), "errors must lead"


def test_diff_compares_codes_not_claims():
    """Claims carry live prices, so comparing them would report a price refresh
    as a change in the deck."""
    conn = db.connect()
    did = conn.execute("SELECT deck_id FROM finding LIMIT 1").fetchone()[0]
    rs = F.runs(conn, did)
    d = F.diff(conn, did, rs[0]["run_id"], rs[0]["run_id"])
    assert d["resolved"] == [] and d["appeared"] == []
    assert d["persisting"], "a run compared with itself must persist everything"


def test_a_modern_deck_is_not_audited_by_commander_rules():
    """The category errors, asserted as absences.

    A 60-card deck used to come back with MANA_SOURCES_LOW at error severity
    (22 lands vs a 46 precon median), COMMANDER_AMBIGUOUS, SALT_HIGH and
    precon ROLE_BUDGET bands. None of those mean anything in Modern.

    ROLE_BUDGET itself is no longer among them: a constructed deck that matches
    a field archetype gets a band read from that archetype's tournament decks.
    What must never appear is the PRECON band, so the assertion is on the
    population the finding names, not on the finding's absence -- otherwise
    this test starts failing on the day the probe deck happens to match an
    archetype, and it would be failing for the wrong reason.
    """
    from decksmith import audit as A, db as _db, edit as E
    conn = _db.connect()
    text = "\n".join(["Deck"] + [f"4 {n}" for n in (
        "Lightning Bolt", "Monastery Swiftspear", "Lava Spike")]
        + ["24 Mountain", "24 Plains"])
    did = E.import_text(conn, "Format gate probe", "modern", text)["deck_id"]
    try:
        found = A.audit(conn, did)
        codes = {f["code"] for f in found}
        for banned in ("MANA_SOURCES_LOW", "COMMANDER_AMBIGUOUS", "SALT_HIGH",
                       "BRACKET_DETECTED", "COLOR_IDENTITY"):
            assert banned not in codes, f"{banned} emitted for a Modern deck"
        for f in found:
            if f["code"] == "ROLE_BUDGET":
                assert "precon" not in f["claim"], (
                    "a Modern deck was banded against the 190 Commander precons")
                assert f["evidence"].get("archetype")
        # Either a field band or a stated reason there is none -- never silence.
        assert codes & {"ROLE_BUDGET", "ROLE_BUDGET_UNAVAILABLE"}
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
        conn.commit()


def test_a_clean_audit_is_a_run_the_page_can_see():
    """The bug this pins: runs were derived from DISTINCT run_id over the
    finding table, so an audit that found NOTHING wrote no rows and left no
    trace. `runs()` never saw it, `for_run(None)` answered with the last run
    that happened to find something, and a deck that had just been fixed went
    on showing its old findings under its old timestamp.
    """
    from decksmith import audit as A, db as _db, findings as _F
    conn = _db.connect()
    conn.execute("INSERT INTO deck (name, format) VALUES ('clean probe', 'modern')")
    did = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    try:
        stale = A.persist(conn, did, [A.Finding(
            layer="measurement", code="STALE", claim="from an older run",
            severity="warn", subject=None, evidence={})])
        clean = A.persist(conn, did, [])
        assert clean != stale
        ids = [r["run_id"] for r in _F.runs(conn, did)]
        assert ids[0] == clean, "the clean run is not the newest run the page sees"
        assert _F.for_run(conn, did, None) == []
        assert _F.runs(conn, did)[0]["n"] == 0
        # ... and the older run is still readable, so the diff still works.
        assert [f["code"] for f in _F.for_run(conn, did, stale)] == ["STALE"]
        assert _F.diff(conn, did, stale, clean)["resolved"] == ["STALE"]
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
        conn.commit()


def test_upgrade_lists_put_the_bracket_floor_in_the_sentence():
    """Each pick carried `bracket` and `upgrade_lists` dropped it, so a
    bracket-1 deck was offered three bracket-4 combos with no warning in the
    text (C8). Swaps carry it too -- `_with_swaps` used to drop both `why`
    and `bracket` on the way through."""
    pick = {"add": "Wall of Blood", "kind": "combo", "cost": 0.5, "owned": False,
            "why": "completes Jarad → each opponent loses", "bracket": 4}
    land = {"add": "Command Tower", "kind": "land", "cost": 0.2, "owned": True,
            "why": "covers WR"}
    out = F.upgrade_lists({"picks": [pick, land], "swaps": [], "over_budget": []})
    cards = out[0]["cards"]
    assert cards[0]["detail"] == ("completes Jarad → each opponent loses"
                                  " · takes this deck to bracket 4")
    assert cards[1]["detail"] == "covers WR"          # no floor on a land
    swap = pick | {"cut": "Fog", "cut_reason": "castable 40% of the time"}
    out = F.upgrade_lists({"picks": [pick], "swaps": [swap], "over_budget": []})
    assert out[0]["cards"][0]["detail"].endswith("takes this deck to bracket 4")
    assert out[0]["cards"][0]["detail"].startswith("cut Fog")


def test_a_block_with_no_paired_cut_is_not_called_swaps():
    """Deck 196 on the deployed build drew five rows, every one of them "cut:
    your call", under a heading that promised swaps. A full deck whose spells
    all cast cleanly yields no cut candidates, so this is the normal case for
    a tuned list, not an edge one."""
    pick = {"add": "Wall of Blood", "cost": 2.06, "owned": False, "kind": "combo"}
    only_unpaired = F.upgrade_lists({"swaps": [], "unpaired_picks": [pick],
                                     "over_budget": []})
    assert only_unpaired[0]["title"] == "what to add"
    swap = {"add": "X", "cut": "Y", "cut_reason": "castable 40%", "cost": 1.0,
            "owned": False, "kind": "ramp"}
    mixed = F.upgrade_lists({"swaps": [swap], "unpaired_picks": [pick],
                             "over_budget": []})
    assert mixed[0]["title"] == "swaps"
    assert len(mixed[0]["cards"]) == 2
