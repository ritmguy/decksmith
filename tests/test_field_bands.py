"""Constructed role bands -- read from the tournament field, per archetype.

The Commander bands come from 190 precons and mean nothing in a 60-card format.
The field is the right population, but only conditioned on ARCHETYPE: measured
over 13,277 Modern maindecks, format-wide `ramp` is p20-p80 0-18, because
Eldrazi runs 17-22 and Temur Aggro runs 0-0.

These tests pin the properties that make the band worth printing, and the two
unit questions Commander never had to ask -- copies vs distinct cards, and
maindeck vs the whole 75.
"""

import pytest

from decksmith import archetypes, db, role_budget

FMT = "modern"


@pytest.fixture(scope="module")
def conn():
    return db.connect()


@pytest.fixture(scope="module")
def archetype(conn):
    """The most-played Modern archetype the matcher placed confidently."""
    row = conn.execute("""
        SELECT d.archetype, COUNT(*) n FROM meta_deck d
        JOIN meta_event e ON e.id = d.event_id
        WHERE e.format = ? AND d.archetype_kind = 'archetype'
        GROUP BY d.archetype ORDER BY n DESC LIMIT 1""", (FMT,)).fetchone()
    if not row or row[1] < role_budget.MIN_FIELD_N:
        pytest.skip("no ingested Modern field")
    return row[0]


def test_bands_exist_for_a_played_archetype(conn, archetype):
    t = role_budget.field_targets(conn, FMT, archetype)
    assert t and set(t) == set(role_budget.TARGETS)


def test_no_band_is_zero_width(conn):
    """The failure the padding exists to prevent. The field is netdecked, so
    p10-p90 alone collapses to lo==hi on 37% of role/archetype pairs -- a band
    that flags a single tutor as "above 0-0"."""
    for a in _big_archetypes(conn):
        for role, (lo, hi, _) in role_budget.field_targets(conn, FMT, a).items():
            assert hi > lo, f"{a} {role} band has no width"


def test_band_contains_the_population_it_came_from(conn):
    """A band derived from a population must describe that population. Against
    near-identical tournament lists it has to be LOOSE -- and it is: measured
    over all 301 Modern bands the mean containment is 97.7%, far above the
    precons' 64-88% target, which is the point. Only a loose band makes falling
    outside it mean something.

    The floor is set from the measured worst case (83.3%, Merfolk
    `card_advantage`), not from an aspiration. Bands sitting in the high 80s
    are long-tailed rather than wrong -- Eldrazi `ramp` runs p5=12 against a
    15-25 band -- and dropping them would lose a real comparison to buy
    nothing. A band that fell to 70% would be a different thing: it would mean
    the archetype bucket is holding two different decks."""
    rates = []
    for a in _big_archetypes(conn):
        base = role_budget.field_baselines(conn, FMT, a)
        targets = role_budget.field_targets(conn, FMT, a)
        for role, vals in base["dist"].items():
            lo, hi, _ = targets[role]
            inside = sum(1 for v in vals if lo <= v <= hi) / len(vals)
            rates.append(inside)
            assert inside >= 0.80, (
                f"{a} {role}: band {lo}-{hi} excludes "
                f"{(1 - inside)*100:.0f}% of its own population")
    assert sum(rates) / len(rates) >= 0.95


def _big_archetypes(conn) -> list[str]:
    """Archetypes big enough for a band that `field_baselines` gives one.

    Deck count alone is not the gate: `field_baselines` also drops decks that
    fail `COVERAGE_GATE` on annotated cards, and returns None ("no band") when
    too few are left. That is the refuse-to-report-noise posture, not a bug.
    Simic Loki reached exactly `MIN_FIELD_N` = 30 Modern decks on 2026-11-17
    with one under the gate, and both tests below indexed into its None. The
    floor keeps this from passing vacuously: on that day 51 of 52 had a band.
    """
    sized = [r[0] for r in conn.execute("""
        SELECT d.archetype FROM meta_deck d JOIN meta_event e ON e.id = d.event_id
        WHERE e.format = ? AND d.archetype_kind = 'archetype'
        GROUP BY d.archetype HAVING COUNT(*) >= ?""",
        (FMT, role_budget.MIN_FIELD_N))]
    banded = [a for a in sized if role_budget.field_baselines(conn, FMT, a) is not None]
    assert len(banded) >= 0.9 * len(sized), (
        f"only {len(banded)} of {len(sized)} archetypes have a band")
    return banded


def test_a_rare_archetype_gets_no_band_rather_than_a_noisy_one(conn):
    row = conn.execute("""
        SELECT d.archetype FROM meta_deck d JOIN meta_event e ON e.id = d.event_id
        WHERE e.format = ? AND d.archetype_kind = 'archetype'
        GROUP BY d.archetype HAVING COUNT(*) < ? LIMIT 1""",
        (FMT, role_budget.MIN_FIELD_N)).fetchone()
    if not row:
        pytest.skip("every ingested archetype clears MIN_FIELD_N")
    assert role_budget.field_targets(conn, FMT, row[0]) is None


def test_fallback_buckets_are_not_archetypes(conn):
    """"Azorius Unknown" is a similarity bucket. Reading a band out of one
    rebuilds the format-wide band the measurement rejected."""
    row = conn.execute("""
        SELECT d.archetype, COUNT(*) n FROM meta_deck d
        JOIN meta_event e ON e.id = d.event_id
        WHERE e.format = ? AND d.archetype_kind != 'archetype'
        GROUP BY d.archetype ORDER BY n DESC LIMIT 1""", (FMT,)).fetchone()
    if not row or row[1] < role_budget.MIN_FIELD_N:
        pytest.skip("no fallback bucket large enough to be a tempting mistake")
    assert role_budget.field_targets(conn, FMT, row[0]) is None


def test_roles_are_counted_in_copies_not_distinct_cards(conn):
    """The singleton assumption, which hides everywhere in this codebase. Four
    copies of a removal spell are four slots of removal and one distinct card,
    and only the first of those is a role budget."""
    did = _a_modern_deck(conn)
    distinct = role_budget.role_counts(conn, did)
    copied = role_budget.role_counts(conn, did, copies=True, zone="main")
    assert copied, "no annotated roles on the test deck"
    assert any(copied[r] > distinct.get(r, 0) for r in copied), (
        "copies never exceeded distinct cards -- the deck may be singleton, "
        "or the copies path is silently counting distinct rows")


def test_the_sideboard_stays_out_of_the_maindeck_budget(conn):
    """A constructed sideboard is a different question with its own page.
    Folding it in compares a 75-card shape against a 60-card population."""
    did = _a_modern_deck(conn)
    n_side = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM deck_card "
        "WHERE deck_id=? AND zone='side'", (did,)).fetchone()[0]
    if not n_side:
        pytest.skip("test deck has no sideboard")
    main = role_budget.role_counts(conn, did, copies=True, zone="main")
    side = role_budget.role_counts(conn, did, copies=True, zone="side")
    assert sum(side.values()) > 0, "the sideboard has roles to leave out"
    # A blank zone is THE DECK (S13) -- main and commander, never side or
    # maybe -- so for a constructed list it is exactly the maindeck.
    assert role_budget.role_counts(conn, did, copies=True) == main


def test_coverage_and_counts_use_the_same_unit(conn):
    """The finding prints coverage as the note above the band rows. Reporting
    "12/12 annotated" over a `removal_spot 15` read off 4-ofs is two units in
    one panel and the reader cannot tell."""
    did = _a_modern_deck(conn)
    seen, total = role_budget.coverage(conn, did, zone="main", copies=True)
    size = conn.execute("SELECT COALESCE(SUM(quantity), 0) FROM deck_card "
                        "WHERE deck_id=? AND zone='main'", (did,)).fetchone()[0]
    assert total <= size
    cards, _ = role_budget.coverage(conn, did, zone="main")
    assert total >= cards


def test_a_user_deck_classifies_by_the_same_code_as_the_field(conn):
    """Role bands are read per archetype, so a user deck landing in a different
    bucket than an identical tournament deck would silently compare against the
    wrong population."""
    did = _a_modern_deck(conn)
    got = archetypes.classify_deck(conn, did, FMT)
    assert got["kind"] in ("archetype", "fallback", "unmatched")
    assert got["archetype"]


def test_split_and_double_faced_names_reach_the_matcher():
    """The corpus writes `Wear // Tear`; a definition writes `Wear/Tear`, and a
    decklist names a DFC by its front face alone."""
    a = archetypes._aliases("Wear // Tear")
    assert {"wear // tear", "wear/tear", "wear"} <= a
    assert archetypes._aliases("Lightning Bolt") == {"lightning bolt"}


def _a_modern_deck(conn) -> int:
    row = conn.execute(
        "SELECT id FROM deck WHERE format=? ORDER BY id LIMIT 1", (FMT,)).fetchone()
    if not row:
        pytest.skip("no Modern deck in the user database")
    return row[0]


def test_a_mismatched_baseline_cannot_reach_a_deck(conn):
    """`audit(conn, deck, base)` takes a precomputed baseline, and every caller
    that hoisted one out of a loop got the default -- commander. A Modern deck
    measured against 190 hundred-card singleton decks reported its 22 lands as
    "24 short of 46", at error severity, on a completely normal mana base.

    The population a baseline was measured on now travels with it, so passing
    the wrong one is discarded rather than believed.
    """
    from decksmith import audit as A
    did = _a_modern_deck(conn)
    commander_base = A.baselines(conn, "commander")
    assert commander_base["format"] == "commander"
    codes = {f["code"] for f in A.audit(conn, did, commander_base)}
    assert "MANA_SOURCES_LOW" not in codes


def test_every_baseline_names_its_population(conn):
    from decksmith import audit as A
    for fmt in ("commander", "modern", "standard"):
        assert A.baselines(conn, fmt)["format"] == fmt


# ------------------------------- the Commander population moved to players

def test_commander_role_bands_come_from_the_player_sample(conn):
    """Precons are a designed product line -- built to a price, deliberately
    light on salt and tutors -- so their role bands describe WotC's product
    rules rather than Commander. MEASURED over 812 player decks: every role
    differs from the precon band at at least one edge, with the precon edge
    outside a 2,000-resample bootstrap interval."""
    emp = role_budget.empirical_baselines(conn, role_budget.ROLE_SOURCE)
    if not emp or emp["n"] < role_budget.MIN_N:
        pytest.skip("no player sample ingested")
    for role, (lo, hi, src) in role_budget.effective_targets(conn).items():
        assert "player decks" in src, (role, src)


def test_the_tutor_band_no_longer_reads_as_a_fault(conn):
    """The one the audit already doubted in a comment: it flagged a second
    tutor as "above band" because PRECONS AVOID TUTORS, not because running
    three is wrong. Precon p20-p80 was 0-1; players run 0-4."""
    emp = role_budget.empirical_baselines(conn, role_budget.ROLE_SOURCE)
    if not emp or emp["n"] < role_budget.MIN_N:
        pytest.skip("no player sample ingested")
    lo, hi, _ = role_budget.effective_targets(conn)["tutor"]
    assert hi >= 3, f"tutor band {lo}-{hi} still describes precons"


def test_mana_baselines_stay_on_the_precons(conn):
    """Deliberate, and the opposite of the role bands. Player decks sit within
    ~1.5 lands / 0 ramp / 2.5 sources of the precon medians, so a player
    population buys nothing for MANA_SOURCES_LOW -- the finding that fires most
    -- while importing two selection effects that more fetching cannot fix."""
    from decksmith import audit as A
    b = A.baselines(conn, "commander")
    labels = b.get("labels") or {}
    # `labels` is populated for every baseline now; the player sample is what
    # decides whether the split exists.
    if not b.get("player_n"):
        pytest.skip("no player sample ingested")
    for stat in A.PRECON_STATS:
        assert "precon" in labels[stat], (stat, labels[stat])
    for stat in A.PLAYER_STATS:
        assert "player" in labels[stat], (stat, labels[stat])


def test_no_finding_names_the_mixed_label_as_if_it_were_one_population(conn):
    """`b["label"]` describes the MIX, so printing it beside a single number
    tells the reader a Commander deck's 39 mana sources were compared against
    "190 precons + 814 player decks", which is not what happened."""
    from decksmith import audit as A
    b = A.baselines(conn, "commander")
    if not (b.get("labels")):
        pytest.skip("no player sample ingested")
    assert A._population(b, "sources") == b["labels"]["sources"]
    assert A._population(b, "salt") == b["labels"]["salt"]
    assert A._population(b, "sources") != A._population(b, "salt")
    did = conn.execute("SELECT id FROM deck WHERE format='commander' "
                       "ORDER BY id LIMIT 1").fetchone()
    if not did:
        pytest.skip("no commander deck")
    for f in A.audit(conn, did[0]):
        if f["code"] in ("MANA_SOURCES_LOW", "SALT_HIGH", "CURVE_VS_MANA"):
            assert "(mana) +" not in f["claim"], (
                f"{f['code']} printed the mixed label: {f['claim'][:90]}")
