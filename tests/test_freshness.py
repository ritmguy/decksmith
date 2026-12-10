"""Source freshness -- when each ingest last ran, and whether that is too long.

Nothing in this project refreshed itself until the `cron` service existed, and
the failure mode was silent: the numbers keep rendering, they are just older
than they look. `printings` carries PRICES, so a stale row there is why an
upgrade costs what it says it costs.
"""

import re
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from decksmith import corpus, db

# `CRON_TZ=America/New_York`: a variable for supercronic, not a job.
ENV_LINE = re.compile(r"^[A-Z_]+=")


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


# ---------------------------------------------------------------- failed runs

def _log_conn(*rows):
    """An `ingest_log` and nothing else -- `freshness`/`cron_health` read only it."""
    conn = sqlite3.connect(":memory:")
    conn.execute("""CREATE TABLE ingest_log (id INTEGER PRIMARY KEY, source TEXT NOT NULL,
        bulk_type TEXT, updated_at TEXT, row_count INTEGER, started_at TEXT,
        finished_at TEXT, status TEXT)""")
    conn.executemany("INSERT INTO ingest_log (source, bulk_type, row_count, finished_at, status)"
                     " VALUES (?,?,?,?,?)", rows)
    return conn


def _ago(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def test_a_failed_run_does_not_read_as_a_fresh_one():
    """`last` used to be the latest row whatever its status. The 2026-09-13
    combos refresh failed (and emptied the table) and this report would have
    said "combos -- today". A refused precon ingest now logs `failed` too, and
    must not turn into a false all-clear."""
    rows = _rows(_log_conn(
        ("combos", "spellbook", 108573, _ago(24 * 20), "ok"),
        ("combos", "spellbook -- FileNotFoundError: no bulk", None, _ago(1), "failed")))
    c = rows["combos"]
    assert c["status"] == "failed"
    assert c["rows"] == 108573 and c["age_days"] >= 19
    assert c["stale"] is True
    assert "FileNotFoundError" in c["failure"] and c["failed_at"]


def test_a_recovered_source_carries_no_failure():
    rows = _rows(_log_conn(
        ("printings", "default_cards -- URLError", None, _ago(30), "failed"),
        ("printings", "default_cards", 117846, _ago(2), "ok")))
    assert rows["printings"]["status"] == "ok"
    assert rows["printings"]["failure"] is None and rows["printings"]["stale"] is False


# ---------------------------------------------------------------- cron health

def test_cron_health_on_a_log_with_nothing_is_stale():
    assert corpus.cron_health(_log_conn()) == {"last_ok_at": None, "stale": True}


def test_a_scheduled_ok_row_inside_36h_is_healthy():
    h = corpus.cron_health(_log_conn(("metagame:modern", "2026-09", 32, _ago(30), "ok")))
    assert h["stale"] is False and h["last_ok_at"]


def test_older_than_36h_is_stale():
    assert corpus.cron_health(_log_conn(("printings", "default_cards", 1, _ago(37), "ok")))["stale"]


def test_failed_rows_and_manual_only_sources_do_not_count():
    """`magnitude` logs, but only a person ever runs it; a cron whose every job
    fails is not refreshing anything either."""
    h = corpus.cron_health(_log_conn(
        ("magnitude", "magic.db", 29440, _ago(1), "ok"),
        ("printings", "default_cards -- URLError", None, _ago(2), "failed")))
    assert h == {"last_ok_at": None, "stale": True}


def test_a_naive_timestamp_is_read_as_utc():
    fin = (datetime.now(timezone.utc) - timedelta(hours=2)).replace(tzinfo=None).isoformat()
    assert corpus.cron_health(_log_conn(("oracle", "oracle_cards", 1, fin, "ok")))["stale"] is False


def test_the_september_outage_would_have_been_visible():
    """Replays the real gap: the last scheduled `ok` before the cron went down
    was archetypes:standard at 2026-09-04 09:45 UTC, the next printings on
    09-12 -- 7 days 22 hours with nothing on any page. A by-hand `magnitude`
    import landed on 09-11 in the middle of it and must not mask it."""
    conn = _log_conn(
        ("archetypes:standard", "classify", 6000, "2026-09-04T09:45:09.966766+00:00", "ok"),
        ("magnitude", "magic.db", 29440, "2026-09-11T18:53:22.577931+00:00", "ok"))
    at = lambda s: datetime.fromisoformat(s)
    assert corpus.cron_health(conn, now=at("2026-09-05T09:00:00+00:00"))["stale"] is False
    assert corpus.cron_health(conn, now=at("2026-09-05T22:00:00+00:00"))["stale"] is True
    assert corpus.cron_health(conn, now=at("2026-09-11T19:00:00+00:00"))["stale"] is True


def test_every_logging_crontab_job_is_a_scheduled_source():
    """`SCHEDULED` is hand-kept beside the crontab; this is what stops the two
    drifting. Each `python -m decksmith` line must write a source cron_health
    counts, or be a job that writes no `ingest_log` row at all."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    # `arena recount` (game-memory D35) re-runs notes' queries in each member's
    # file: like `audit --stale`, member-side work with no corpus source to log.
    logs_nothing = ("annotations export", "audit --stale", "arena recount")
    for ln in (root / "crontab").read_text().splitlines():
        if not ln.strip() or ln.lstrip().startswith("#") or ENV_LINE.match(ln):
            continue
        cmd = ln.split("python -m decksmith ", 1)[1].split()
        if " ".join(cmd[:2]) in logs_nothing:
            continue
        if cmd[0] == "ingest":
            src = cmd[1]
        elif cmd[:2] == ["meta", "ingest"]:
            src = f"metagame:{cmd[-1]}"
        elif cmd[:2] == ["meta", "classify"]:
            src = f"archetypes:{cmd[-1]}"
        else:
            raise AssertionError(f"crontab job with no known log source: {ln!r}")
        assert src in corpus.SCHEDULED or src.startswith(corpus.SCHEDULED_PREFIXES), src


def test_cron_health_on_the_live_copy_has_the_contract_shape(monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
    h = corpus.cron_health(db.connect())
    assert set(h) == {"last_ok_at", "stale"} and isinstance(h["stale"], bool)
