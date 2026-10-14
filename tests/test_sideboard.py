"""Sideboard analysis over tournament results.

The module refuses to report what 405 matches cannot support, so most of these
assert a REFUSAL rather than a number -- that restraint is the feature, and it
is what would quietly break if a threshold moved.
"""
from decksmith import cli, db, sideboard as S


def _top(conn):
    """The most-played archetype, whatever it is this month."""
    return S.field_weights(conn, "modern", 1)[0]["archetype"]


# ------------------------------------------------------------------- weights

def test_field_weights_are_ordered_shares():
    rows = S.field_weights(db.connect(), "modern", 10)
    assert rows, "no classified metagame decks"
    assert all(0 < r["share"] <= 1 for r in rows)
    assert [r["share"] for r in rows] == sorted((r["share"] for r in rows), reverse=True)


def test_field_shares_are_a_partition_of_the_whole_format():
    """The denominator is every deck in the format. That comes out to exactly
    1.0 only because classification leaves nothing NULL -- unclassified decks
    are bucketed as `<Colour> Unknown` rather than dropped. If a future
    classifier starts writing NULL, this sum falls below 1 and the shares stop
    being a field read."""
    conn = db.connect()
    total = sum(r["share"] for r in S.field_weights(conn, "modern", 500))
    assert abs(total - 1.0) < 1e-9


def test_unclassified_buckets_are_visible_as_such():
    """`Dune Unknown` is 2.1% of the field and sorts into the top 15. It is the
    pile that matched no definition, and reading it as an archetype is what
    `kind` exists to prevent."""
    rows = S.field_weights(db.connect(), "modern", 500)
    unknown = [r for r in rows if r["archetype"].endswith("Unknown")]
    assert unknown, "expected at least one unclassified bucket"
    assert all(r["kind"] == "unmatched" for r in unknown)


def test_unknown_format_is_empty_not_an_error():
    assert S.field_weights(db.connect(), "no-such-format") == []


# ------------------------------------------------------------------- resolve

def test_resolve_ignores_case_and_separators():
    """MTGOFormatData writes `GoryoReanimator`; nobody types that."""
    conn = db.connect()
    top = _top(conn)
    for typed in (top.lower(), top.upper(), top.replace(" ", "")):
        assert S.resolve(conn, typed, "modern")[0] == top


def test_resolve_reports_near_misses_for_an_unknown_name():
    conn = db.connect()
    exact, near = S.resolve(conn, _top(conn)[:4], "modern")
    assert exact is None and near, "a prefix should not resolve, but should suggest"


def test_resolve_rejects_the_empty_name():
    """`""` folds to `""`, which is a substring of every key -- so a bare
    `profile ""` would otherwise 'match' the whole field."""
    exact, near = S.resolve(db.connect(), "", "modern")
    assert exact is None and near == []


# ------------------------------------------------------------------- profile

def test_profile_shares_are_fractions_of_that_archetypes_decks():
    conn = db.connect()
    p = S.profile(conn, _top(conn), "modern", 10)
    assert p["decks"] >= S.MIN_DECKS and p["reliable"]
    assert all(0 < c["share"] <= 1 for c in p["cards"])
    assert all(c["decks"] <= p["decks"] for c in p["cards"])


def test_profile_counts_only_the_sideboard():
    """`zone='side'` is the whole point; without it this reports the deck."""
    conn = db.connect()
    top = _top(conn)
    names = {c["name"] for c in S.profile(conn, top, "modern", 40)["cards"]}
    side = {r[0] for r in conn.execute(
        """SELECT DISTINCT m.card_name FROM meta_deck_card m
           JOIN meta_deck d ON d.id=m.deck_id WHERE d.archetype=? AND m.zone='side'""",
        (top,))}
    assert names and names <= side


def test_unknown_archetype_profiles_as_unreliable_not_as_data():
    p = S.profile(db.connect(), "NotAnArchetype", "modern")
    assert p["decks"] == 0 and p["reliable"] is False and p["cards"] == []


# ---------------------------------------------------------------------- lift

def test_lift_refuses_a_thin_archetype():
    p = S.lift(db.connect(), "NotAnArchetype", "modern")
    assert p["reliable"] is False and p["cards"] == [] and "0 decks" in p["note"]


def test_lift_skips_cards_below_the_deck_floor():
    """A lift computed over three decks is noise wearing a number."""
    l = S.lift(db.connect(), _top(db.connect()), "modern")
    assert l["reliable"]
    assert all(c["decks_with"] >= S.MIN_CARD_DECKS for c in l["cards"])


def test_lift_skips_cards_every_deck_runs():
    """With no deck lacking the card there is no comparison group, and the
    'without' mean would be over an empty list."""
    conn = db.connect()
    l = S.lift(conn, _top(conn), "modern")
    assert all(c["decks_with"] < l["decks"] for c in l["cards"])


def test_lift_is_the_difference_of_the_two_rates_and_sorted():
    conn = db.connect()
    l = S.lift(conn, _top(conn), "modern")
    assert l["cards"], "no card cleared the floor"
    for c in l["cards"]:
        assert abs(c["lift"] - (c["wr_with"] - c["wr_without"])) < 1e-9
    assert [c["lift"] for c in l["cards"]] == sorted(
        (c["lift"] for c in l["cards"]), reverse=True)


# ------------------------------------------------------------------ matchups

def test_matchup_power_refuses_to_report_pairing_win_rates():
    """405 matches over ~273 pairings. If `usable` ever flips true on this
    corpus, the sample grew -- check that before trusting the flip."""
    m = S.matchup_power(db.connect(), "modern")
    assert m["matches"] > 0 and m["pairings"] > 0
    assert m["largest_pairing"] < 100 and m["usable"] is False
    assert "100 needed" in m["note"]


# ----------------------------------------------------------------------- cli

def test_cli_command_is_registered():
    """The module was complete for a session with no way to reach it."""
    assert "sideboard" in cli.COMMANDS


def test_cli_subcommands_exit_zero():
    for argv in (["sideboard"], ["sideboard", "field"], ["sideboard", "matchups"]):
        assert cli.main(argv) == 0, argv


def test_cli_resolves_an_unquoted_multiword_archetype():
    """`sideboard profile goryo reanimator` arrives as two argv entries."""
    top = _top(db.connect())
    assert cli.main(["sideboard", "profile", *top.lower().split()]) == 0


def test_cli_takes_a_trailing_format():
    top = _top(db.connect())
    assert cli.main(["sideboard", "profile", top, "modern"]) == 0


def test_cli_reports_a_bad_archetype_as_failure():
    assert cli.main(["sideboard", "profile", "NotAnArchetype"]) == 1
    assert cli.main(["sideboard", "profile"]) == 1
    assert cli.main(["sideboard", "nonsense"]) == 1


# -------------------------------------------------------------- role demand

def test_role_demand_is_weighted_by_slots_not_by_distinct_cards():
    """Four Leyline of the Void is four slots of graveyard hate. Counting the
    card once would understate every role a playset fills."""
    conn = db.connect()
    d = S.role_demand(conn, "modern")
    assert d["slots"] > d["roles"][0]["slots"] > 0
    distinct = conn.execute("""SELECT COUNT(DISTINCT m.card_name) FROM meta_deck_card m
        JOIN meta_deck d ON d.id=m.deck_id JOIN meta_event e ON e.id=d.event_id
        WHERE e.format='modern' AND m.zone='side'""").fetchone()[0]
    assert d["slots"] > distinct, "slots must count copies, not names"


def test_role_demand_reports_annotation_coverage():
    """Roles come from the baseline, so an unannotated card contributes to no
    role and silently shrinks every number. Coverage must travel with them."""
    d = S.role_demand(db.connect(), "modern")
    assert 0 < d["coverage"] <= 1
    assert d["annotated"] <= d["slots"]
    assert abs(d["coverage"] - d["annotated"] / d["slots"]) < 1e-9


def test_role_demand_shares_are_of_ANNOTATED_slots():
    """Dividing by all slots would fold the coverage gap into every role."""
    d = S.role_demand(db.connect(), "modern")
    top = d["roles"][0]
    assert abs(top["share"] - top["slots"] / d["annotated"]) < 1e-9


def test_role_demand_consumes_the_previously_unread_roles():
    """`counterspell`, `stax` and `graveyard_hate` were annotated and read by
    nothing. This is their first consumer."""
    d = S.role_demand(db.connect(), "modern")
    named = {r["role"] for r in d["roles"]}
    assert {"counterspell", "stax", "graveyard_hate"} <= named


def test_role_demand_is_ordered_and_empty_for_an_unknown_format():
    conn = db.connect()
    v = [r["slots"] for r in S.role_demand(conn, "modern")["roles"]]
    assert v == sorted(v, reverse=True)
    assert S.role_demand(conn, "no-such-format")["roles"] == []


# --------------------------------------------------------------------- plan

def test_plan_only_returns_cards_castable_in_the_given_colors():
    """Colour identity must be a SUBSET of yours. Recommending Abrupt Decay to
    a mono-blue deck is worse than recommending nothing."""
    conn = db.connect()
    p = S.plan(conn, "U", "modern")
    for g in p["groups"]:
        for c in g["cards"]:
            ci = conn.execute("SELECT color_identity FROM card WHERE name=?",
                              (c["name"],)).fetchone()[0]
            assert S._identity(ci) <= {"U"}, (c["name"], ci)


def test_plan_admits_colorless_cards_to_every_deck():
    """A colourless card is castable in any deck. The assertion is about
    ADMISSIBILITY, not about surviving the top-N cut -- in mono-white the
    white cards outrank Disruptor Flute and truncate it.

    `per_role` is therefore set high enough that it CANNOT truncate, rather
    than merely wide. It was 50, which held until the metagame grew from one
    month to four and two more white cards outranked `Phyrexian Revoker` and
    `God-Pharaoh's Statue` past the cut -- a green test that was measuring
    the sample size, not the property.
    """
    conn = db.connect()
    no_cut = 100_000
    wide = {c["name"] for g in S.plan(conn, "W", "modern", per_role=no_cut)["groups"]
            for c in g["cards"]}
    assert wide, "no cards for mono-white"
    colorless = {c["name"] for g in S.plan(conn, "", "modern", per_role=no_cut)["groups"]
                 for c in g["cards"]}
    assert colorless, "no colourless sideboard cards found at all"
    assert colorless <= wide, sorted(colorless - wide)[:5]


def test_plan_groups_follow_field_demand_order():
    p = S.plan(db.connect(), "UBRG", "modern")
    shares = [g["share"] for g in p["groups"]]
    assert shares == sorted(shares, reverse=True)


def test_plan_orders_cards_within_a_role_by_field_play():
    for g in S.plan(db.connect(), "WUBRG", "modern")["groups"]:
        v = [c["slots"] for c in g["cards"]]
        assert v == sorted(v, reverse=True)


def test_plan_carries_coverage_so_a_thin_baseline_is_visible():
    assert 0 < S.plan(db.connect(), "U", "modern")["coverage"] <= 1


def test_cli_demand_and_plan():
    assert cli.main(["sideboard", "demand"]) == 0
    assert cli.main(["sideboard", "plan", "UB"]) == 0
    assert cli.main(["sideboard", "plan", "ub", "modern"]) == 0
    assert cli.main(["sideboard", "plan"]) == 1


# ------------------------------------------------------- name resolution

def test_split_card_names_resolve_across_both_spellings():
    """MTGO writes `Wear/Tear`, the corpus stores `Wear // Tear`. That single
    mismatch was 762 Modern sideboard slots — larger than any real annotation
    gap, and it read as one."""
    got = S._resolved(db.connect(), ["Wear/Tear", "Wear // Tear"])
    assert got["Wear/Tear"] and got["Wear/Tear"] == got["Wear // Tear"], \
        "split card did not resolve"


def test_ambiguous_names_resolve_to_the_legal_printing():
    """222 names map to more than one oracle_id. `Pick Your Poison` has a row
    with 18 legality rows and one with none; picking whichever SQLite yielded
    first sent 114 sideboard slots to the version outside the annotation scope,
    which then looked like missing annotation."""
    conn = db.connect()
    oid = S._resolved(conn, ["Pick Your Poison"])["Pick Your Poison"][0]
    legal = conn.execute(
        "SELECT COUNT(*) FROM legality WHERE oracle_id=? AND status='legal'",
        (oid,)).fetchone()[0]
    assert legal > 0, "resolved to the printing with no legalities"


def test_every_sideboard_name_resolves_through_the_one_resolver():
    """The private index this module kept missed 1,773 Modern and 3,896
    Standard sideboard slots that `names.index` resolves (2026-10-13), and it
    admitted tokens and retired cards. A retired Alchemy rebalance now reads
    as its live original."""
    conn = db.connect()
    got = S._resolved(conn, ["A-Haywire Mite", "Haywire Mite"])
    if "A-Haywire Mite" in got:
        assert got["A-Haywire Mite"][0] == got["Haywire Mite"][0]
        assert got["A-Haywire Mite"][1] == "Haywire Mite"
    layouts = {conn.execute("SELECT layout FROM card WHERE oracle_id=?", (v[0],)).fetchone()[0]
               for v in S._resolved(conn, ["Sol Ring", "Tarmogoyf", "Pym Particles"]).values()}
    assert not layouts & {"token", "double_faced_token", "emblem", "front_card"}


def test_demand_coverage_reflects_the_active_run():
    """Pinned to the hand baseline this sat at 93.5% no matter how many cards a
    corpus run annotated. It follows `active_version()` now."""
    d = S.role_demand(db.connect(), "modern")
    assert d["coverage"] > 0.96, f"coverage regressed to {d['coverage']:.1%}"
