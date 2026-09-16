"""The stat strip measures: zones, bands, verdicts and the words around them.

Three engine facts the deck page depends on, pinned here rather than in the
HTTP tests because each is a property of the engine and not of the wire:

  * `deck_stats` measures the zones that count toward deck size. It had no
    zone predicate, so deck 194 was measured on all 75 cards while the field
    it was compared against was measured on maindecks -- 2.09 vs the true
    1.83 on avg cost.
  * Every baseline carries a band per statistic, drawn by that population's
    own rule (D14), and the verdict is computed from it (D8) -- never asked of
    a model.
  * The claims read as sentences. "player decks p20-p80, n=812" and
    "1 further spell(s)" were the literal strings on the page.
"""

import pytest

from decksmith import audit as A, db, edit as E, formats, role_budget  # noqa: E402


@pytest.fixture(scope="module")
def conn():
    return db.connect()


@pytest.fixture
def deck_with_a_sideboard(conn):
    """A Modern list whose maindeck and sideboard disagree on every stat:
    the maindeck is 20 lands and four one-drops, the sideboard four
    three-drops -- so counting the wrong zone moves size, lands and avg cost
    all at once."""
    did = E.import_text(conn, "zones", "modern",
                        "Deck\n4 Lightning Bolt\n20 Mountain\n"
                        "Sideboard\n4 Blood Moon")["deck_id"]
    yield did
    conn.execute("DELETE FROM deck WHERE id=?", (did,))
    conn.commit()


# ------------------------------------------------------------------ zones

def test_deck_stats_measures_the_maindeck_not_the_75(conn, deck_with_a_sideboard):
    did = deck_with_a_sideboard
    s = A.deck_stats(conn, did, fmt="modern")
    assert s["size"] == 24 and s["lands"] == 20
    assert s["avg_mv"] == pytest.approx(1.0)        # four Bolts, no Blood Moon
    side = A.deck_stats(conn, did, fmt="modern", zones=("side",))
    assert side["size"] == 4 and side["lands"] == 0
    assert side["avg_mv"] == pytest.approx(3.0)
    both = A.deck_stats(conn, did, fmt="modern", zones=("main", "side"))
    assert both["size"] == 28 and both["avg_mv"] == pytest.approx(2.0)


def test_deck_stats_default_zones_are_the_ones_that_count_toward_size(conn):
    """Not a hardcoded tuple: the user schema also has a `maybe` zone."""
    for did, fmt in conn.execute("SELECT id, format FROM deck"):
        want = conn.execute(
            f"""SELECT COALESCE(SUM(quantity), 0) FROM deck_card
                WHERE deck_id=? AND zone IN ({",".join("?" * len(formats.SIZE_ZONES))})""",
            (did, *formats.SIZE_ZONES)).fetchone()[0]
        assert A.deck_stats(conn, did, fmt=fmt)["size"] == want, did


# ------------------------------------------------------------------ bands

def test_every_measured_baseline_carries_a_band_per_stat(conn):
    for fmt in ("commander", "modern", "standard"):
        b = A.baselines(conn, fmt)
        if b["n"] < A.MIN_POPULATION:
            pytest.skip(f"no {fmt} population")
        assert set(b["bands"]) == set(A.STAT_KEYS), fmt
        assert set(b["labels"]) == set(A.STAT_KEYS), fmt
        for k, (lo, hi) in b["bands"].items():
            assert lo <= b[k] <= hi, (fmt, k, lo, b[k], hi)   # brackets the median
            assert hi > lo or k == "gc", (fmt, k, lo, hi)


def test_commander_bands_follow_each_stat_to_its_own_population(conn):
    """Mana stays on the precons and curve/salt/tutors on the players, so the
    band beside each median must come from the same rows the median did."""
    b = A.baselines(conn, "commander")
    if not b.get("player_n"):
        pytest.skip("no player sample ingested")
    pre = A._deck_source_baselines(conn, A.PRECON_SOURCE, A._PRECON_LABEL)
    ply = A._deck_source_baselines(conn, A.PLAYER_SOURCE, A._PLAYER_LABEL)
    for k in A.PRECON_STATS:
        assert b["bands"][k] == pre["bands"][k], k
    for k in A.PLAYER_STATS:
        assert b["bands"][k] == ply["bands"][k], k
    # The rule is the population's own: p20-p80, like the Commander role bands.
    assert b["bands"]["lands"] == (37, 39)          # 190 precons, measured
    assert ply["bands"]["salt"][0] == pytest.approx(
        round(role_budget.percentile(
            [r for r in _rows(conn, A.PLAYER_SOURCE, "salt")], role_budget.BAND_LO), 1))


def test_field_bands_pad_counts_by_a_card_and_leave_averages_alone(conn):
    """The pad is in cards. Format-wide Modern `avg_mv` is p10 1.44 / p90 4.07;
    adding 1.0 to that would be adding a card to an average."""
    b = A.baselines(conn, "modern")
    if b["n"] < A.MIN_POPULATION:
        pytest.skip("no Modern field")
    lands = _field_rows(conn, "modern", "lands")
    lo = int(round(role_budget.percentile(lands, role_budget.FIELD_BAND_LO)))
    hi = int(round(role_budget.percentile(lands, role_budget.FIELD_BAND_HI)))
    assert b["bands"]["lands"] == (lo - role_budget.FIELD_BAND_PAD,
                                   hi + role_budget.FIELD_BAND_PAD)
    mv = _field_rows(conn, "modern", "avg_mv")
    assert b["bands"]["avg_mv"] == (
        round(role_budget.percentile(mv, role_budget.FIELD_BAND_LO), 2),
        round(role_budget.percentile(mv, role_budget.FIELD_BAND_HI), 2))
    assert isinstance(b["bands"]["lands"][0], int)
    assert isinstance(b["bands"]["avg_mv"][0], float)


def test_verdict_is_inclusive_at_both_edges_and_absent_without_a_band():
    assert A.stat_verdict(38, 37, 39) == "typical"
    assert A.stat_verdict(37, 37, 39) == "typical"
    assert A.stat_verdict(39, 37, 39) == "typical"
    assert A.stat_verdict(36, 37, 39) == "below"
    assert A.stat_verdict(40, 37, 39) == "above"
    assert A.stat_verdict(40, None, None) is None
    assert A.stat_verdict(None, 1, 2) is None


def test_an_unmeasured_format_carries_empty_bands_not_a_crash(conn):
    b = A.baselines(conn, "pauper")
    assert b["n"] == 0 and b["bands"] == {} and b["labels"] == {}


# ------------------------------------------------------------- comparison

def test_commander_comparison_is_read_not_typed(conn):
    """The Command Zone footnote asserted "tutors banded 0-5 against the
    precon 0-1" while the band under it read 0-4; every number now comes
    from the same two baseline calls the strip makes."""
    c = A.commander_comparison(conn)
    assert set(c) == {"precon", "player", "precon_n", "player_n", "annotated_n"}
    keys = {"lands", "ramp", "sources", "avg_mv", "tutors", "salt"}
    assert set(c["precon"]) == set(c["player"]) == keys
    assert c["precon_n"] == A.baselines(conn, "commander")["n"]
    if c["player_n"]:
        # 814 every player deck; 812 the ones fully annotated. Two numbers.
        assert 0 < c["annotated_n"] <= c["player_n"]
        assert c["player"]["salt"] != c["precon"]["salt"]


# ------------------------------------------------------------- vocabulary

def test_no_claim_carries_statistics_notation(conn):
    """The readers are Magic players. "p20-p80", "n=812" and "spell(s)" were
    all live on the findings tab."""
    for (did,) in conn.execute("SELECT id FROM deck"):
        for f in A.audit(conn, did):
            for notation in ("p20", "p80", "p10", "p90", "n=", "spell(s)", "(s)"):
                assert notation not in f["claim"], (did, f["code"], f["claim"])


def test_role_claim_reads_as_a_band_not_a_target():
    off = [{"role": "removal_spot", "count": 11, "low": 5, "high": 10,
            "status": "high"}]
    assert A._role_claim(off) == "spot removal 11 (above the 5-10 band)"
    assert A._plural(1, "spell") == "1 spell"
    assert A._plural(3, "further spell") == "3 further spells"


def test_field_band_source_is_a_sentence(conn):
    row = conn.execute("""
        SELECT d.archetype, COUNT(*) n FROM meta_deck d
        JOIN meta_event e ON e.id = d.event_id
        WHERE e.format = 'modern' AND d.archetype_kind = 'archetype'
        GROUP BY d.archetype ORDER BY n DESC LIMIT 1""").fetchone()
    if not row or row[1] < role_budget.MIN_FIELD_N:
        pytest.skip("no ingested Modern field")
    t = role_budget.field_targets(conn, "modern", row[0])
    src = next(iter(t.values()))[2]
    assert src.startswith("the middle 80% of ")
    assert row[0] in src and "Modern" in src and "give or take a card" in src
    assert "p10" not in src and "n=" not in src


# ---------------------------------------------------------------- helpers

def _rows(conn, source, key):
    """The per-deck values a `_deck_source_baselines` band was drawn from,
    recomputed independently of the function under test."""
    col = {"salt": "COALESCE(SUM(CASE WHEN c.salt IS NOT NULL AND c.type_line "
                   "NOT LIKE '%Land%' THEN c.salt * dc.quantity END), 0)"}[key]
    return [r[0] for r in conn.execute(f"""
        SELECT {col} FROM corpus.deck_card dc
        JOIN corpus.deck d ON d.id = dc.deck_id
        JOIN card c ON c.oracle_id = dc.oracle_id
        WHERE d.source = ? GROUP BY dc.deck_id""", (source,))]


def _field_rows(conn, fmt, key):
    col = {"lands": "COALESCE(SUM(CASE WHEN c.type_line LIKE '%Land%' "
                    "THEN m.count END), 0)",
           "avg_mv": "COALESCE(AVG(CASE WHEN c.type_line NOT LIKE '%Land%' "
                     "THEN c.mana_value END), 0)"}[key]
    return [r[0] for r in conn.execute(f"""
        SELECT {col}, COALESCE(SUM(m.count), 0) sz FROM meta_deck_card m
        JOIN meta_deck d ON d.id = m.deck_id
        JOIN meta_event e ON e.id = d.event_id
        JOIN card c ON c.oracle_id = m.oracle_id
        WHERE e.format = ? AND m.zone = 'main'
        GROUP BY m.deck_id HAVING sz >= 55""", (fmt,))]


def test_zero_precons_is_not_a_500_on_every_commander_page(monkeypatch):
    """A1. A failed precon refresh deleted all 190 before fetching, and
    `_commander_baselines` then raised `KeyError: 'lands'` merging an empty
    precon baseline into the player one -- every Commander deck page 500'd.
    With no precons the player population stands in, named as such."""
    from decksmith import audit as A, db as _db
    real = A._deck_source_baselines

    def no_precons(conn, source, label):
        if source == A.PRECON_SOURCE:
            return A._empty_baseline() | {"format": "commander"}
        return real(conn, source, label)

    monkeypatch.setattr(A, "_deck_source_baselines", no_precons)
    b = A._commander_baselines(_db.connect_shared())
    assert b["n"] > 0 and "player" in b["label"]
    assert set(b["bands"]) >= {"lands", "ramp", "sources"}
