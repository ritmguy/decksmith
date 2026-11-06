"""Metagame ingest. The name-resolution cases are the ones that actually broke."""

import pytest
from decksmith import db, metagame


def test_mdfc_front_face_names_resolve():
    """MTGO publishes the front face; Scryfall stores 'Front // Back'.
    Indexing only the joined form left 3,718 cards unresolved in one month."""
    idx = metagame._name_index(db.connect())
    for name in ("Agadeem's Awakening", "Blightstep Pathway", "Beyeen Veil",
                 "Ajani, Nacatl Pariah"):
        assert metagame._resolve(idx, name), name


def test_slash_split_cards_resolve():
    idx = metagame._name_index(db.connect())
    assert metagame._resolve(idx, "Assault/Battery")
    assert metagame._resolve(idx, "Wear/Tear")


def test_plain_names_still_resolve():
    idx = metagame._name_index(db.connect())
    assert metagame._resolve(idx, "Lightning Bolt")
    assert metagame._resolve(idx, "lightning bolt")
    assert metagame._resolve(idx, "  Lightning Bolt  ")


def test_unknown_name_returns_none():
    idx = metagame._name_index(db.connect())
    assert metagame._resolve(idx, "Not A Real Card At All") is None


def test_result_parsing():
    assert metagame._parse_result("5-0") == (5, 0)
    assert metagame._parse_result("3-1") == (3, 1)
    assert metagame._parse_result("1st Place") == (None, None)
    assert metagame._parse_result(None) == (None, None)


def test_playrate_excludes_lands_from_mainboard():
    """Every deck runs lands; without the filter the mainboard list is a
    basic-land census rather than a metagame read."""
    conn = db.connect()
    rows = metagame.playrate(conn, "modern", "main", limit=10)
    names = {r["name"] for r in rows}
    assert not (names & {"Island", "Plains", "Mountain", "Forest", "Swamp"})


def test_shares_are_fractions_and_ordered():
    conn = db.connect()
    rows = metagame.playrate(conn, "modern", "side", limit=10)
    assert rows, "no metagame data ingested"
    assert all(0 < r["share"] <= 1 for r in rows)
    assert [r["share"] for r in rows] == sorted((r["share"] for r in rows), reverse=True)


# ------------------------------------------------------------------- trend

def test_trend_shares_sum_to_one_within_each_month():
    """Each month is its own denominator. Without that a share would be of the
    whole ingest, and a month with 900 decks would dwarf one with 40 for
    reasons that have nothing to do with the format."""
    conn = db.connect()
    t = metagame.trend(conn, "modern", limit=500)
    assert t["months"], "no metagame data ingested"
    for i, m in enumerate(t["months"]):
        total = sum(r["shares"][i] for r in t["rows"])
        assert abs(total - 1.0) < 1e-9, f"{m['month']} sums to {total}"


def test_trend_limit_trims_rows_not_the_denominator():
    """`limit` chooses which archetypes come back. If it also narrowed what
    they were divided by, every share would inflate as the limit dropped."""
    conn = db.connect()
    few = metagame.trend(conn, "modern", limit=3)
    everything = metagame.trend(conn, "modern", limit=500)
    assert len(few["rows"]) == 3
    assert ([r["archetype"] for r in few["rows"]]
            == [r["archetype"] for r in everything["rows"][:3]])
    assert few["rows"][0]["shares"] == everything["rows"][0]["shares"]


def test_trend_rows_align_with_the_month_columns():
    """The page indexes shares by column position, so a short row would slide
    a month's number under the wrong heading."""
    conn = db.connect()
    t = metagame.trend(conn, "modern", limit=6)
    complete = [i for i, m in enumerate(t["months"]) if not m["partial"]]
    for r in t["rows"]:
        assert len(r["shares"]) == len(r["counts"]) == len(t["months"])
        assert r["change"] == r["shares"][complete[-1]] - r["shares"][0]


def test_trend_marks_the_current_month_partial_and_reads_change_before_it():
    """The cron ingests daily, so the current month is always mid-fill:
    measured 2026-09-04, September held 257 Modern decks against ~3,100 for a
    full month, and CHANGE was computed from it -- "-9.3" on four days of
    data. A month is partial when it is the current calendar month; every
    earlier one is complete. `today` is fixed so this does not depend on when
    the suite runs."""
    from datetime import datetime, timezone
    conn = db.connect()
    months = [m["month"] for m in metagame.trend(conn, "modern")["months"]]
    if len(months) < 2:
        pytest.skip("fewer than two months ingested")
    last = datetime.strptime(months[-1], "%Y-%m").replace(day=15, tzinfo=timezone.utc)
    t = metagame.trend(conn, "modern", limit=6, today=last)
    assert [m["partial"] for m in t["months"]] == [False] * (len(months) - 1) + [True]
    for r in t["rows"]:
        assert r["change"] == r["shares"][-2] - r["shares"][0]
    # Run from far in the future, every month is complete and the last one
    # counts again.
    later = datetime(2099, 1, 1, tzinfo=timezone.utc)
    t = metagame.trend(conn, "modern", limit=6, today=later)
    assert not any(m["partial"] for m in t["months"])
    for r in t["rows"]:
        assert r["change"] == r["shares"][-1] - r["shares"][0]


def test_trend_on_a_format_with_no_events_is_empty():
    """Nothing ingested means no months to divide by -- empty, not a crash."""
    conn = db.connect()
    assert metagame.trend(conn, "pauper") == {
        "format": "pauper", "months": [], "rows": []}


def test_field_baselines_do_not_bind_one_parameter_per_deck():
    """The query used to pull every deck id into Python and bind them back as
    `IN (?,?,...)` -- 13,277 placeholders, twice. SQLite's parameter ceiling is
    32,766, so this was not a slow path that would get slower: at ~2.5x the
    current Modern field it stops working, and the failure arrives as a hard
    error on a page that used to load.

    Pinning the parameter count rather than the runtime, because the runtime
    never was the problem -- the rewrite measured the same 1.3s, dominated by
    the grouped scan. What changed is that it no longer scales with n.
    """
    from decksmith import audit as A, db as _db

    class Counting:
        """Records the widest parameter list any query binds."""
        def __init__(self, conn):
            self._conn, self.widest = conn, 0

        def execute(self, sql, params=()):
            self.widest = max(self.widest, len(params))
            return self._conn.execute(sql, params)

        def __getattr__(self, name):
            return getattr(self._conn, name)

    A._BASELINE_CACHE.clear()
    spy = Counting(_db.connect())
    base = A.baselines(spy, "modern")
    A._BASELINE_CACHE.clear()
    if not base["n"]:
        pytest.skip("no ingested Modern field")
    assert base["n"] > 1000, "expected the real field, not a stub"
    assert spy.widest <= 8, (
        f"a query bound {spy.widest} parameters; it is scaling with the "
        f"population again")


# ------------------------------------------- MTGO's own names for UB cards

def test_mtgo_printed_names_resolve_to_the_real_card():
    """MTGO has no Universes Beyond licence, so those cards ship there in
    digital-only sets under in-universe names: `om1` ("Through the Omenpaths")
    prints Marvel's Spider-Man cards, and its `Detect Intrusion` IS the card
    Scryfall names `Spider-Sense` -- same oracle_id, different printed name.

    Decklists come from MTGO, so they carry those names. Indexing only oracle
    names left 34 distinct cards and 4,360 maindeck slots unresolvable, one of
    them played in 753 decks.
    """
    conn = db.connect()
    idx = metagame._name_index(conn)
    row = conn.execute(
        """SELECT p.printed_name, c.name FROM printing p JOIN card c USING(oracle_id)
           WHERE p.printed_name IS NOT NULL AND p.lang='en'
             AND p.set_code='om1' AND p.printed_name NOT LIKE '% // %' LIMIT 1""").fetchone()
    if not row:
        pytest.skip("no om1 aliases in this corpus")
    printed, real = row
    oid = metagame._resolve(idx, printed)
    assert oid, f"{printed!r} did not resolve"
    assert conn.execute("SELECT name FROM card WHERE oracle_id=?",
                        (oid,)).fetchone()[0] == real


def test_a_double_faced_printed_name_resolves_by_its_front_face():
    """Scryfall puts `printed_name` on each FACE of a DFC, not at the top
    level, and MTGO writes the front face alone. Three cards stayed unresolved
    after the first fix for exactly this reason."""
    conn = db.connect()
    idx = metagame._name_index(conn)
    row = conn.execute(
        """SELECT printed_name FROM printing WHERE printed_name LIKE '% // %'
           AND lang='en' AND set_code='om1' LIMIT 1""").fetchone()
    if not row:
        pytest.skip("no double-faced om1 aliases in this corpus")
    front = row[0].split(" // ")[0]
    assert metagame._resolve(idx, front), f"front face {front!r} did not resolve"


def test_foreign_printed_names_are_not_indexed():
    """2,358 of the 2,626 printed names in the corpus are Spanish, Japanese,
    French or Italian printings of ordinary cards. Indexing those would map
    foreign names onto English decklists and INVENT matches -- fixing one
    resolution bug by building a worse one. English only, and this is the test
    that says so."""
    conn = db.connect()
    idx = metagame._name_index(conn)
    foreign = conn.execute(
        """SELECT p.printed_name FROM printing p
           WHERE p.printed_name IS NOT NULL AND p.lang != 'en'
             AND LOWER(p.printed_name) NOT IN (SELECT LOWER(name) FROM card)
           LIMIT 25""").fetchall()
    if not foreign:
        pytest.skip("no foreign printed names in this corpus")
    leaked = [f[0] for f in foreign if f[0].lower() in idx]
    assert not leaked, f"foreign names reached the index: {leaked[:5]}"


def test_a_real_card_name_still_beats_every_alias():
    """The trap this index was already built around: "Island" once resolved to
    a reversible art card named "Island // Island". A printed-name alias must
    not reintroduce it from the other direction."""
    conn = db.connect()
    idx = metagame._name_index(conn)
    for name in ("Island", "Forest", "Lightning Bolt", "Anger"):
        oid = metagame._resolve(idx, name)
        if oid is None:
            continue
        assert conn.execute("SELECT name FROM card WHERE oracle_id=?",
                            (oid,)).fetchone()[0] == name


def test_tokens_never_claim_a_real_cards_name():
    """The same trap as the art card, from a third direction: a token prints
    under its creature's name, so `card` holds two rows called "Tarmogoyf" --
    the card, and a Lhurgoyf token from `tm3c`. Pass 1's `setdefault` ran over
    an unordered SELECT, so whichever row the table yielded first won, and the
    token won often enough to point 2,881 maindeck slots across 761 decks at
    token oracle_ids. A token carries the wrong type_line, mana_value, legality
    and price, so every downstream join read a lie -- silently, because the
    name still looked right."""
    conn = db.connect()
    idx = metagame._name_index(conn)
    layout = dict(conn.execute("SELECT oracle_id, layout FROM card"))
    leaked = [n for n, oid in idx.items()
              if layout.get(oid) in metagame._NOT_PLAYABLE]
    assert not leaked, f"non-playable entities reached the index: {leaked[:5]}"


def test_known_token_collisions_resolve_to_the_playable_card():
    """The six names that actually broke, pinned by name. Each exists twice in
    the corpus; each must resolve to the one you can put in a deck."""
    conn = db.connect()
    idx = metagame._name_index(conn)
    for name in ("Tarmogoyf", "Ornithopter", "Pawpatch Recruit",
                 "Starscape Cleric", "Darkstar Augur", "Timeless Dragon"):
        oid = metagame._resolve(idx, name)
        if oid is None:
            continue
        layout = conn.execute("SELECT layout FROM card WHERE oracle_id=?",
                              (oid,)).fetchone()[0]
        assert layout not in metagame._NOT_PLAYABLE, \
            f"{name} resolved to a {layout}"


def test_no_ingested_deck_card_points_at_a_non_playable_entity():
    """Index-level correctness is not enough: rows written by an EARLIER,
    broken index stay broken until something looks for them. `reresolve()`
    heals this class the same way it heals a NULL, so the corpus repairs itself
    rather than waiting for someone to notice a number drifting."""
    conn = db.connect()
    bad = conn.execute(
        f"""SELECT COALESCE(SUM(m.count), 0) FROM meta_deck_card m
            JOIN card c ON c.oracle_id = m.oracle_id
            WHERE c.layout IN ({metagame._NP_Q})""",
        metagame._NOT_PLAYABLE).fetchone()[0]
    assert bad == 0, f"{bad} slots resolve to a token/emblem"


def test_reresolve_repoints_a_row_that_landed_on_the_wrong_playable_card():
    """The third kind of broken row, and the one `reresolve` used to be blind
    to: it looked only for NULL and non-playable ids. `Pick Your Poison` sat
    on its Mystery Booster playtest twin -- a real, playable card that is
    legal nowhere -- in 616 slots across 332 tournament decks, because an
    exact name two cards share went to whichever the table yielded first."""
    conn = db.connect()
    playtest, real = conn.execute(
        """SELECT oracle_id, (SELECT COUNT(*) FROM legality l
                               WHERE l.oracle_id = card.oracle_id AND status='legal')
           FROM card WHERE name='Pick Your Poison' ORDER BY 2""").fetchall()
    if playtest[1] or not real[1]:
        pytest.skip("this corpus has no playtest twin for Pick Your Poison")
    deck_id = conn.execute("SELECT id FROM meta_deck LIMIT 1").fetchone()[0]
    conn.execute("""INSERT OR REPLACE INTO meta_deck_card
                    (deck_id, card_name, oracle_id, zone, count)
                    VALUES (?,?,?,?,?)""",
                 (deck_id, "Pick Your Poison", playtest[0], "reresolve-probe", 1))
    conn.commit()
    try:
        r = metagame.reresolve(conn)
        assert "Pick Your Poison" in r["repointed"]
        assert conn.execute(
            "SELECT oracle_id FROM meta_deck_card WHERE deck_id=? AND zone=?",
            (deck_id, "reresolve-probe")).fetchone()[0] == real[0]
    finally:
        conn.execute("DELETE FROM meta_deck_card WHERE zone='reresolve-probe'")
        conn.commit()


def test_reresolve_never_unresolves_a_row_it_has_no_answer_for():
    """`Fire` is claimed by `Fire // Ice` and `Start // Fire`, so the index
    refuses it. A row already pointing at a card must be left alone: an index
    that stopped knowing a name is a question for the index, not a reason to
    damage data that was fine yesterday."""
    conn = db.connect()
    assert metagame._resolve(metagame._name_index(conn), "Fire") is None
    oid = conn.execute("SELECT oracle_id FROM card WHERE name='Fire // Ice'").fetchone()[0]
    deck_id = conn.execute("SELECT id FROM meta_deck LIMIT 1").fetchone()[0]
    conn.execute("""INSERT OR REPLACE INTO meta_deck_card
                    (deck_id, card_name, oracle_id, zone, count) VALUES (?,?,?,?,?)""",
                 (deck_id, "Fire", oid, "reresolve-probe", 1))
    conn.commit()
    try:
        metagame.reresolve(conn)
        assert conn.execute(
            "SELECT oracle_id FROM meta_deck_card WHERE deck_id=? AND zone=?",
            (deck_id, "reresolve-probe")).fetchone()[0] == oid
    finally:
        conn.execute("DELETE FROM meta_deck_card WHERE zone='reresolve-probe'")
        conn.commit()


def test_reresolve_is_idempotent_and_leaves_nothing_it_can_fix():
    conn = db.connect()
    first = metagame.reresolve(conn)
    second = metagame.reresolve(conn)
    assert second["names_fixed"] == 0, "a second pass still found work to do"
    assert second["names_repointed"] == 0
    assert second["slots_left"] == first["slots_left"]


# ------------------------------------------------ caches, and their invalidation

def test_playrate_callers_cannot_write_into_the_cache():
    """`/api/sideboard` sets `win_share` on every row it gets back. Handing out
    the cached dicts would make that a write into shared state -- benign while
    the value is identical every request, and a cross-request leak as soon as
    it is not."""
    conn = db.connect()
    first = metagame.playrate(conn, "modern", zone="main", limit=5)
    if not first:
        pytest.skip("no ingested Modern field")
    first[0]["injected"] = True
    second = metagame.playrate(conn, "modern", zone="main", limit=5)
    assert "injected" not in second[0]


def test_active_version_cache_invalidates_when_annotations_change():
    """The most load-bearing cache in the codebase: every coverage and role
    count reads it. Serving a stale version after an annotation run would make
    budgets read the wrong pass entirely -- the exact failure its docstring
    describes, arriving silently."""
    from decksmith import annotate
    conn = db.connect()
    before = annotate.active_version(conn)
    ver = 99
    conn.execute("""INSERT INTO card_predicate
        (oracle_id, predicate, role, value, confidence, source, version)
        SELECT oracle_id, '_annotated', 'is', NULL, 1.0, 'test', ?
        FROM card LIMIT ?""", (ver, 60000))
    conn.commit()
    try:
        assert annotate.active_version(conn) == ver, (
            "a version with the widest coverage did not displace the cached one")
    finally:
        conn.execute("DELETE FROM card_predicate WHERE version=?", (ver,))
        conn.commit()
    assert annotate.active_version(conn) == before


# ------------------------------------- the Historic zeros (brew-merge Stage B)

def test_a_field_with_no_published_results_is_not_recorded():
    """magic.gg publishes Historic decklists and no results: all 109 AC12
    decks have NULL wins. `recorded` is what lets a caller say nothing rather
    than "0% winning records" on every archetype."""
    conn = db.connect()
    assert metagame.recorded(conn, "modern")
    assert not metagame.recorded(conn, "pauper")          # nothing ingested at all
    hist = conn.execute("""SELECT COUNT(*), SUM(d.wins IS NOT NULL) FROM meta_deck d
        JOIN meta_event e ON e.id = d.event_id WHERE e.format = 'historic'""").fetchone()
    if not hist[0]:
        pytest.skip("no Historic field in the test copy")
    assert metagame.recorded(conn, "historic") == bool(hist[1])


def test_a_trend_of_one_month_has_no_change():
    """A month minus itself is 0.0 by construction, and the Sideboard page
    printed "0.0 pts since May" down every Historic row. With the first month
    the only complete one there is nothing to move from: None, not 0."""
    conn = db.connect()
    t = metagame.trend(conn, "historic")
    if len(t["months"]) != 1:
        pytest.skip("the test copy's Historic field is not one month")
    assert t["rows"] and all(r["change"] is None for r in t["rows"])
