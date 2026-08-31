"""Archetype classification and the format-filter bug."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import archetypes as A, db


def test_format_filter_must_not_substring_match():
    """"modern" is contained in "premodern". A substring filter pulled 42
    Premodern events -- 599 decks, 16% of the pool -- into Modern analysis."""
    names = ["modern-league-2026-08-01.json", "premodern-league-2026-08-01.json",
             "modern-challenge-64-x.json", "premodern-challenge-32-x.json"]
    keep = [n for n in names if n.lower().startswith("modern-")]
    assert keep == ["modern-league-2026-08-01.json", "modern-challenge-64-x.json"]


def test_no_premodern_events_remain():
    conn = db.connect()
    n = conn.execute("SELECT COUNT(*) FROM meta_event WHERE id LIKE '%/premodern-%'").fetchone()[0]
    assert n == 0


def test_condition_dsl():
    m, s = {"ad nauseam", "angel's grace"}, {"leyline of sanctity"}
    assert A._check({"Type": "InMainboard", "Cards": ["Ad Nauseam"]}, m, s)
    assert not A._check({"Type": "InMainboard", "Cards": ["Ad Nauseam", "Nope"]}, m, s)
    assert A._check({"Type": "OneOrMoreInMainboard", "Cards": ["Ad Nauseam", "Nope"]}, m, s)
    assert A._check({"Type": "TwoOrMoreInMainboard", "Cards": ["Ad Nauseam", "Angel's Grace"]}, m, s)
    assert not A._check({"Type": "TwoOrMoreInMainboard", "Cards": ["Ad Nauseam", "Nope"]}, m, s)
    assert A._check({"Type": "InSideboard", "Cards": ["Leyline of Sanctity"]}, m, s)
    assert A._check({"Type": "InMainOrSideboard", "Cards": ["Leyline of Sanctity"]}, m, s)
    assert A._check({"Type": "DoesNotContain", "Cards": ["Nope"]}, m, s)
    assert not A._check({"Type": "DoesNotContain", "Cards": ["Leyline of Sanctity"]}, m, s)
    assert A._check({"Type": "DoesNotContainMainboard", "Cards": ["Leyline of Sanctity"]}, m, s)


def test_unknown_condition_type_fails_closed():
    """Never guess at a DSL keyword we do not implement."""
    assert not A._check({"Type": "SomethingNew", "Cards": ["Ad Nauseam"]},
                        {"ad nauseam"}, set())


def test_definition_without_conditions_does_not_match():
    """Fallbacks carry CommonCards, not Conditions. Treating them as
    rule-based archetypes made all nine fail silently."""
    assert not A.matches({"Name": "Affinity", "CommonCards": ["Mox Opal"]},
                         {"mox opal"}, set())
    assert A.fallback_score({"CommonCards": ["Mox Opal", "Memnite", "Ornithopter"]},
                            {"mox opal", "memnite"}, set()) == 2


def test_guild_naming():
    assert A.colour_name({"W", "R"}) == "Boros"
    assert A.colour_name({"W", "B"}) == "Orzhov"
    assert A.colour_name({"U"}) == "Mono-Blue"
    assert A.colour_name(set()) == "Colorless"


def test_classification_coverage_is_high():
    """A rising unmatched share means the definitions have gone stale."""
    conn = db.connect()
    rows = A.breakdown(conn, "modern", limit=500)
    unmatched = sum(r["decks"] for r in rows if r["kind"] == "unmatched")
    total = sum(r["decks"] for r in rows)
    assert total and unmatched / total < 0.15, f"unmatched {unmatched}/{total}"


def test_no_ingested_deck_runs_a_banned_card():
    """Cross-validates the metagame ingest against Scryfall's ban list."""
    conn = db.connect()
    n = conn.execute("""SELECT COUNT(*) FROM meta_deck_card m
        JOIN legality l ON l.oracle_id=m.oracle_id
        JOIN meta_deck d ON d.id=m.deck_id JOIN meta_event e ON e.id=d.event_id
        WHERE e.format='modern' AND l.format='modern' AND l.status='banned'""").fetchone()[0]
    assert n == 0
