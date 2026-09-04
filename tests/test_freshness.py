"""Source freshness -- when each ingest last ran, and whether that is too long.

Nothing in this project refreshed itself until the `cron` service existed, and
the failure mode was silent: the numbers keep rendering, they are just older
than they look. `printings` carries PRICES, so a stale row there is why an
upgrade costs what it says it costs.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import corpus, db


def _rows(conn):
    return {r["source"]: r for r in corpus.freshness(conn)}


def test_every_known_source_is_reported_even_when_it_never_ran():
    """A source with no log row must appear saying so. "We have no idea when
    this last ran" is the answer that prompted this whole feature, and omitting
    the row would have kept it hidden."""
    rows = _rows(db.connect())
    for src in ("oracle", "printings", "precons", "combos"):
        assert src in rows, f"{src} vanished from the freshness report"
        if rows[src]["last"] is None:
            assert rows[src]["stale"] is True, "never-run must not read as fresh"


def test_the_legacy_scryfall_label_is_folded_onto_its_modern_names():
    """A former `scripts/ingest.py` logged the bulks as source "scryfall" with the bulk
    name in `bulk_type`; the CLI now logs "oracle" and "printings". Without the
    fold, the page reported NEVER for two sources that plainly ran -- alarming,
    and wrong, which is worse than either alone."""
    conn = db.connect()
    legacy = conn.execute(
        "SELECT COUNT(*) FROM ingest_log WHERE source='scryfall'").fetchone()[0]
    if not legacy:
        pytest.skip("no legacy rows in this corpus")
    rows = _rows(conn)
    assert rows["oracle"]["last"] and rows["printings"]["last"]
    assert "scryfall" not in rows, "the legacy label leaked through as its own row"


def test_staleness_is_judged_against_a_per_source_limit():
    """Cadence differs by source and the limits encode why: prices move daily,
    precons only when WotC ships a product."""
    assert corpus.FRESH_DAYS["printings"] < corpus.FRESH_DAYS["precons"]
    rows = _rows(db.connect())
    for r in rows.values():
        if r["age_days"] is not None and r["limit_days"]:
            assert r["stale"] == (r["age_days"] > r["limit_days"])


def test_freshness_makes_no_network_call(monkeypatch):
    """`metagame.staleness()` compares against the upstream commit and costs a
    GitHub request -- fine in a CLI, wrong on a page that renders every visit."""
    import urllib.request

    def boom(*a, **k):
        raise AssertionError("freshness() reached the network")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    assert corpus.freshness(db.connect())
