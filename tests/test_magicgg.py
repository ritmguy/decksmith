"""magic.gg, the Historic field (plans/brew.md D15).

Every test here runs on saved pages, never the network: an autouse fixture
makes `magicgg._download` raise, and a test that needs a page serves it from
`tests/fixtures/magicgg/` (the two real Arena Championship 12 pages, fetched
2026-10-08) or from a snippet copied out of the real markup.

The ingest tests write into an in-memory `main` with the test corpus attached
READ-ONLY beside it, so name resolution is the real index while no Historic
row ever lands in the corpus copy other test modules read.
"""
import gzip
import re
import sqlite3
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from decksmith import db, magicgg, names

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "magicgg"
AK = "arena-championship-12-historic-decklists-a-k"
LZ = "arena-championship-12-historic-decklists-l-z"


def _fixture(slug: str) -> str:
    return gzip.decompress((FIX / f"{slug}.html.gz").read_bytes()).decode("utf-8")


@pytest.fixture(autouse=True)
def _offline(monkeypatch, tmp_path):
    """No test reaches magic.gg, and none writes into the real raw cache."""
    def refuse(url):
        raise AssertionError(f"network: {url}")
    monkeypatch.setattr(magicgg, "_download", refuse)
    monkeypatch.setattr(magicgg, "CACHE", tmp_path / "magicgg")


def _serve(monkeypatch, pages: dict[str, str]) -> list[str]:
    """Answer `_download` from `pages` (URL -> body); 404 anything else.
    Returns the list of URLs requested, in order."""
    asked: list[str] = []

    def fake(url):
        asked.append(url)
        if url not in pages:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return pages[url]
    monkeypatch.setattr(magicgg, "_download", fake)
    return asked


def _ac12(monkeypatch) -> list[str]:
    return _serve(monkeypatch, {f"{magicgg.INDEX}/{s}": _fixture(s) for s in (AK, LZ)})


def _conn() -> sqlite3.Connection:
    """The metagame tables in memory, the test corpus attached read-only."""
    conn = sqlite3.connect(":memory:")
    for f in ("005_metagame.sql", "006_archetypes.sql", "007_matches.sql"):
        conn.executescript((ROOT / "sql" / f).read_text())
    ddl = re.search(r"CREATE TABLE IF NOT EXISTS ingest_log \(.*?\);",
                    (ROOT / "sql" / "schema.sql").read_text(), re.S).group(0)
    conn.executescript(ddl)
    conn.execute("ATTACH DATABASE ? AS corpus", (f"file:{db.CORPUS_PATH}?mode=ro",))
    return conn


# ------------------------------------------------------------------ parsing

def test_ac12_parses_to_109_decks_each_counted_once():
    """Each list is on the page twice -- rendered, and escaped in the Nuxt
    state. Reading both would make AC12 218 decks."""
    ak, lz = magicgg.parse(_fixture(AK)), magicgg.parse(_fixture(LZ))
    assert (len(ak), len(lz)) == (55, 54)
    decks = ak + lz
    assert {d["format"] for d in decks} == {"historic"}
    assert {d["date"] for d in decks} == {"2026-05-23"}
    assert {d["event"] for d in decks} == {"Arena Championship 12"}
    assert {sum(d["main"].values()) for d in decks} == {60}
    assert {sum(d["side"].values()) for d in decks} == {15}
    assert not any(d["unparsed"] for d in decks)
    first = ak[0]
    assert (first["player"], first["archetype"]) == ("Stefano Abbate",
                                                     "Samwise Gamgee Combo")
    assert first["main"]["A-Cauldron Familiar"] == 4
    assert first["side"]["Patriar's Humiliation"] == 1


def test_every_ac12_name_resolves_through_the_shared_index():
    """474 distinct names, Alchemy `A-` rebalances and MDFC front faces
    among them, all resolving: the 2026-09-04 probe's result, held."""
    idx = names.index(db.connect())
    seen = {n for s in (AK, LZ) for d in magicgg.parse(_fixture(s))
            for z in ("main", "side") for n in d[z]}
    assert len(seen) == 474
    assert {n for n in seen if n.startswith("A-")} >= {"A-Cauldron Familiar",
                                                       "A-The One Ring"}
    assert [n for n in seen if not names.resolve_in(idx, n)] == []


def test_the_escaped_copy_is_read_only_when_the_body_has_none():
    body = ('<script>window.__NUXT__={body:"\\u003Cdeck-list deck-title=\\"P\\" '
            'subtitle=\\"Mono Red\\" event-date=\\"June 1, 2026\\" '
            'event-name=\\"X\\" format=\\"Historic\\"\\u003E\\n\\u003Cmain-deck\\u003E'
            '\\n60 Mountain\\n\\u003C\\u002Fmain-deck\\u003E\\n\\u003C\\u002Fdeck-list\\u003E"}'
            '</script>')
    [d] = magicgg.parse(body)
    assert (d["player"], d["archetype"], d["date"]) == ("P", "Mono Red", "2026-06-01")
    assert d["main"] == {"Mountain": 60} and d["side"] == {}


def test_entities_unescape_and_a_repeated_line_is_summed():
    """`meta_deck_card` keys on (deck, name, zone): two lines for one card
    would otherwise be a primary-key failure halfway through an event."""
    body = ('<deck-list format="Historic" event-date="May 23, 2026" '
            'event-name="E" deck-title="A &amp; B" subtitle="Grixis">'
            '<main-deck>\n2 Kolaghan&#39;s Command\n2 Kolaghan\'s Command\n'
            '56 Island\n</main-deck><side-board>\n15 Duress\n</side-board></deck-list>')
    [d] = magicgg.parse(body)
    assert d["player"] == "A & B"
    assert d["main"] == {"Kolaghan's Command": 4, "Island": 56}


@pytest.mark.parametrize("text,iso", [
    ("May 23, 2026", "2026-05-23"), ("Sept. 5, 2026", "2026-09-05"),
    ("Sep 5, 2026", "2026-09-05"), ("2026-02-21", "2026-02-21"),
    ("", None), ("TBD", None)])
def test_event_dates(text, iso):
    assert magicgg._date(text) == iso


# ---------------------------------------------------------------- discovery

# Copied from the real markup: rendered hrefs, and the escaped form the Nuxt
# state carries (`link:"/decklists/..."`).
INDEX_HTML = (
    '<a href="/decklists/traditional-standard-ranked-decklists-october-5-2026">x</a>'
    '<a href="/decklists/arena-championship-13-historic-decklists">x</a>'
    'link:"\\u002Fdecklists\\u002Fpro-tour-marvel-super-heroes-modern-decklists-r-z"')
ARCHIVE_HTML = ('url:"https:\\u002F\\u002Fmagic.gg\\u002Fevents\\u002Farena-championship-11"'
                '<a href="/events/arena-championship-12">AC12</a>'
                '<a href="/events/arena-championship-12">again</a>')
EVENT12 = ('<a href="/decklists/arena-championship-12-historic-decklists-a-k">A</a>'
           'link:"\\u002Fdecklists\\u002Farena-championship-12-historic-decklists-l-z"')
EVENT11 = '<a href="/decklists/arena-championship-11-standard-decklists-a-m">A</a>'


def test_decklist_links_read_hrefs_and_the_nuxt_state():
    assert magicgg.decklist_links(INDEX_HTML) == [
        "traditional-standard-ranked-decklists-october-5-2026",
        "arena-championship-13-historic-decklists",
        "pro-tour-marvel-super-heroes-modern-decklists-r-z"]


def _site(monkeypatch):
    return _serve(monkeypatch, {
        magicgg.INDEX: INDEX_HTML, magicgg.ARCHIVE: ARCHIVE_HTML,
        f"{magicgg.BASE}/events/arena-championship-12": EVENT12,
        f"{magicgg.BASE}/events/arena-championship-11": EVENT11})


def test_discovery_without_a_walk_reads_only_the_index(monkeypatch):
    asked = _site(monkeypatch)
    got = magicgg.discover(date(2025, 10, 8), walk=False)
    assert got["pages"] == [f"{magicgg.INDEX}/arena-championship-13-historic-decklists"]
    assert asked == [magicgg.INDEX]


def test_a_walk_adds_the_arena_championship_pages_newest_first(monkeypatch):
    asked = _site(monkeypatch)
    got = magicgg.discover(date(2025, 10, 8), walk=True)
    assert got["pages"] == [f"{magicgg.INDEX}/{s}" for s in (
        "arena-championship-13-historic-decklists", AK, LZ)]
    assert got["events_read"] == [12, 11]
    assert asked[:4] == [magicgg.INDEX, magicgg.ARCHIVE,
                         f"{magicgg.BASE}/events/arena-championship-12",
                         f"{magicgg.BASE}/events/arena-championship-11"]


def test_a_decklist_page_is_fetched_once_and_cached(monkeypatch):
    asked = _ac12(monkeypatch)
    assert len(magicgg.parse(magicgg.page(AK))) == 55
    assert len(magicgg.parse(magicgg.page(f"{magicgg.INDEX}/{AK}"))) == 55
    assert asked == [f"{magicgg.INDEX}/{AK}"]
    assert (magicgg.CACHE / f"{AK}.html").exists()


def test_a_page_with_no_deck_lists_is_not_cached(monkeypatch):
    """An error page cached forever would hide the real page behind it."""
    _serve(monkeypatch, {f"{magicgg.INDEX}/empty": "<html>soon</html>"})
    magicgg.page("empty")
    assert not (magicgg.CACHE / "empty.html").exists()


# ------------------------------------------------------------------- ingest

def test_ingest_writes_the_contract_rows(monkeypatch):
    _ac12(monkeypatch)
    conn = _conn()
    st = magicgg.ingest(conn, since="2025-10-08", pages=[AK, LZ])
    assert (st["events"], st["decks"], st["unmatched"], st["off_size"]) == (1, 109, 0, 0)
    ev = conn.execute("SELECT id, source, format, name, date, deck_count FROM meta_event"
                      ).fetchall()
    assert ev == [("magic.gg/historic/arena-championship-12/2026-05-23", "magic.gg",
                   "historic", "Arena Championship 12", "2026-05-23", 109)]
    decks = conn.execute("""SELECT COUNT(*), COUNT(DISTINCT archetype),
            SUM(result IS NULL AND wins IS NULL AND losses IS NULL),
            SUM(archetype_kind = 'archetype') FROM meta_deck""").fetchone()
    assert decks == (109, 24, 109, 109)
    assert conn.execute("""SELECT archetype FROM meta_deck WHERE player = 'Stefano Abbate'"""
                        ).fetchone() == ("Samwise Gamgee Combo",)
    assert conn.execute("SELECT COUNT(*) FROM meta_deck_card WHERE oracle_id IS NULL"
                        ).fetchone() == (0,)
    assert conn.execute("""SELECT SUM(count) FROM meta_deck_card WHERE zone = 'main'"""
                        ).fetchone() == (109 * 60,)
    log = conn.execute("""SELECT source, bulk_type, updated_at, row_count, status
                          FROM ingest_log""").fetchall()
    assert log == [("metagame:historic", "magic.gg since 2025-10-08", "2026-05-23",
                    109, "ok")]


def test_reingesting_replaces_and_never_shrinks_an_event(monkeypatch):
    """A later run that sees only one of the event's pages still writes the
    whole event: the other page is on record and in the cache."""
    asked = _ac12(monkeypatch)
    conn = _conn()
    magicgg.ingest(conn, since="2025-10-08", pages=[AK, LZ])
    before = conn.execute("SELECT COUNT(*), SUM(count) FROM meta_deck_card").fetchone()
    st = magicgg.ingest(conn, since="2025-10-08", pages=[AK])
    assert st["decks"] == 109
    assert conn.execute("SELECT COUNT(*), SUM(deck_count) FROM meta_event"
                        ).fetchone() == (1, 109)
    assert conn.execute("SELECT COUNT(*) FROM meta_deck").fetchone() == (109,)
    assert conn.execute("SELECT COUNT(*), SUM(count) FROM meta_deck_card"
                        ).fetchone() == before
    assert len(asked) == 2          # the second run read the cache only


def test_a_held_page_that_cannot_be_read_leaves_the_event_as_held(monkeypatch):
    """Cache gone and `-l-z` moved: replacing from `-a-k` alone is the very
    shrink the union exists to prevent, so the event is kept as it is."""
    _ac12(monkeypatch)
    conn = _conn()
    magicgg.ingest(conn, since="2025-10-08", pages=[AK, LZ])
    for f in magicgg.CACHE.iterdir():
        f.unlink()
    _serve(monkeypatch, {f"{magicgg.INDEX}/{AK}": _fixture(AK)})
    st = magicgg.ingest(conn, since="2025-10-08", pages=[AK])
    assert st["kept"] == ["magic.gg/historic/arena-championship-12/2026-05-23"]
    assert st["pages_failed"] == [f"{LZ} (404)"] and st["decks"] == 0
    assert conn.execute("SELECT COUNT(*) FROM meta_deck").fetchone() == (109,)


def test_decks_before_since_are_skipped_and_held_events_pruned(monkeypatch):
    """The field is the last twelve months (D15), for every reader."""
    _ac12(monkeypatch)
    conn = _conn()
    magicgg.ingest(conn, since="2025-10-08", pages=[AK, LZ])
    st = magicgg.ingest(conn, since="2026-06-01", pages=[AK])
    assert (st["decks"], st["before_since"], st["pruned"]) == (0, 55, 1)
    for t in ("meta_event", "meta_deck", "meta_deck_card"):
        assert conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone() == (0,), t


def _deck(date_attr: str, fmt: str = "Historic") -> str:
    return (f'<deck-list deck-title="P" subtitle="Mono Red" event-date="{date_attr}" '
            f'event-name="Arena Open" format="{fmt}"><main-deck>\n60 Mountain\n'
            '</main-deck><side-board>\n15 Shock\n</side-board></deck-list>')


def test_every_event_is_dated_and_an_undated_deck_is_refused(monkeypatch):
    """`reach` and `field` window Historic by `meta_event.date`: an undated
    event would fall out of the field without a word."""
    _serve(monkeypatch, {f"{magicgg.INDEX}/mixed": _deck("June 6, 2026")
                         + _deck("TBD") + _deck("June 6, 2026", "Standard")})
    conn = _conn()
    st = magicgg.ingest(conn, since="2025-10-08", pages=["mixed"])
    assert (st["events"], st["decks"], st["undated"], st["other_format"]) == (1, 1, 1, 1)
    assert conn.execute("SELECT COUNT(*) FROM meta_event WHERE date IS NULL").fetchone() == (0,)
    assert conn.execute("SELECT date FROM meta_event").fetchone() == ("2026-06-06",)


def test_other_sources_and_formats_are_never_pruned(monkeypatch):
    _serve(monkeypatch, {})
    conn = _conn()
    conn.execute("""INSERT INTO meta_event (id, source, format, date)
                    VALUES ('mtgo/x', 'mtgo.com_limited_data', 'historic', '2020-01-01'),
                           ('mgg/s', 'magic.gg', 'standard', '2020-01-01')""")
    st = magicgg.ingest(conn, since="2026-01-01", pages=[])
    assert st["pruned"] == 0
    assert conn.execute("SELECT COUNT(*) FROM meta_event").fetchone() == (2,)


def test_a_failed_run_writes_nothing_and_logs_why(monkeypatch):
    def down(url):
        raise urllib.error.URLError("no route to host")
    monkeypatch.setattr(magicgg, "_download", down)
    conn = _conn()
    with pytest.raises(urllib.error.URLError):
        magicgg.ingest(conn)
    assert conn.execute("SELECT COUNT(*) FROM meta_event").fetchone() == (0,)
    [(src, why, status)] = conn.execute(
        "SELECT source, bulk_type, status FROM ingest_log").fetchall()
    assert (src, status) == ("metagame:historic", "failed")
    assert "URLError" in why and "no route to host" in why


def test_the_walk_runs_on_a_first_run_and_not_after_a_recent_good_one(monkeypatch):
    """Weekly cron: the index reaches back ~80 days, so a run after a good
    one reads one page. A first run, or one after an outage, walks."""
    asked = _site(monkeypatch)
    conn = _conn()
    st = magicgg.ingest(conn)
    assert st["walked"] is True and magicgg.ARCHIVE in asked
    asked.clear()
    st = magicgg.ingest(conn)
    # The index, and the one page it lists that 404s: an uncached failure is
    # asked for again, and reported. No archive, no event pages.
    assert st["walked"] is False
    assert asked == [magicgg.INDEX,
                     f"{magicgg.INDEX}/arena-championship-13-historic-decklists"]
    assert st["pages_failed"] == ["arena-championship-13-historic-decklists (404)"]
    stale = (datetime.now(timezone.utc)
             - timedelta(days=magicgg.WALK_AFTER_DAYS + 1)).isoformat()
    conn.execute("UPDATE ingest_log SET finished_at = ?", (stale,))
    asked.clear()
    assert magicgg.ingest(conn)["walked"] is True


def test_an_explicit_since_walks(monkeypatch):
    asked = _site(monkeypatch)
    conn = _conn()
    conn.execute("""INSERT INTO ingest_log (source, status, finished_at)
                    VALUES ('metagame:historic', 'ok', ?)""",
                 (datetime.now(timezone.utc).isoformat(),))
    assert magicgg.ingest(conn, since="2025-01-01")["walked"] is True
    assert magicgg.ARCHIVE in asked


# ----------------------------------------------------- cli, cron, the hint

def test_meta_ingest_historic_goes_to_magicgg(monkeypatch):
    """The cron line and the hint name `meta ingest historic`: MTGO's cache
    has no Arena events, so the month form would fetch nothing."""
    from decksmith import cli
    calls = []
    monkeypatch.setattr(magicgg, "ingest", lambda conn, since=None, **k:
                        calls.append(since) or {
                            "events": 0, "decks": 0, "unmatched": 0, "pruned": 0,
                            "held": 0, "newest": None, "since": "x", "walked": False,
                            "pages": 0, "pages_failed": [], "unmatched_names": [],
                            "kept": []})
    monkeypatch.setattr(db, "connect_corpus", lambda: sqlite3.connect(":memory:"))
    assert cli._meta(["ingest", "historic"]) == 0
    assert cli._meta(["ingest", "historic", "2025-10-01"]) == 0
    assert calls == [None, "2025-10-01"]
    assert cli._meta(["ingest", "2026", "05", "historic"]) == 1


def test_meta_classify_historic_is_refused(monkeypatch):
    """`classify_all` would overwrite every WotC label with an MTGOFormatData
    guess -- and MTGOFormatData has no Historic definitions."""
    from decksmith import archetypes, cli
    monkeypatch.setattr(archetypes, "fetch", lambda *a: pytest.fail("fetched"))
    assert cli._meta(["classify", "historic"]) == 1


def test_the_hint_for_historic_names_the_magicgg_ingest():
    from decksmith import formats
    hint = formats.ingest_hint(formats.FORMATS["historic"], "historic")
    assert "meta ingest historic" in hint and "classify" not in hint
    assert "<year>" not in hint
    modern = formats.ingest_hint(formats.FORMATS["modern"], "modern")
    assert "meta classify modern" in modern


def _cron() -> list[list[str]]:
    return [ln.split() for ln in (ROOT / "crontab").read_text().splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]


def test_cron_checks_magicgg_weekly_and_reads_oracle_daily():
    """D15 weekly; D28 daily, because legality only comes from oracle and a
    mid-week release read `not_legal` for up to seven days."""
    jobs = {" ".join(j[5:]): j[:5] for j in _cron()}
    hist = jobs["python -m decksmith meta ingest historic"]
    assert hist[2:4] == ["*", "*"] and hist[4] != "*"
    oracle = jobs["python -m decksmith ingest oracle"]
    assert oracle[2:] == ["*", "*", "*"]
    printings = jobs["python -m decksmith ingest printings"]
    assert printings[2:] == ["*", "*", "*"]
    # Oracle first: `ingest_printings` skips every printing whose card does
    # not exist yet, so the other order gives a new card no printing until
    # the next night -- no rarity, no price, no Arena flag.
    assert (int(oracle[1]), int(oracle[0])) < (int(printings[1]), int(printings[0]))
