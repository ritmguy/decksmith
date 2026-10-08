"""magic.gg: the Historic field (plans/brew.md D15). Owned by P1.

**Why this source.** Arena formats have no other one: MTGODecklistCache holds
zero Arena events, Aetherhub's Historic page was ~217 decks behind a Cloudflare
challenge, and `MTGOFormatData` defines no Historic archetype (docs/SOURCES.md
C). magic.gg is WotC's own site, its `robots.txt` disallows nothing, and every
list is a `<deck-list>` element whose `subtitle` is WotC's curated archetype
name, so no classifier is needed and none is run.

**What it holds, probed 2026-10-08.** 122 decklist articles were published in
the 12 months before the probe: 51 weekly *Arena Standard* ranked lists, the
rest paper events and Arena Championships, and exactly **two Historic pages**,
Arena Championship 12's `-a-k` and `-l-z` (2026-05-23, 109 decks). The weekly
Historic ranked lists stopped on 2022-10-17, and Qualifier Weekends publish no
lists at all. So the Historic field is a few dated event snapshots, not a feed,
and it is Bo3 only: there is no Bo1 list anywhere.

**Discovery, and why it looks like this.** There is no sitemap (`/sitemap.xml`
serves the app shell). `/decklists` server-renders the newest 20 articles; its
"Load More" button asks Contentful's CDN directly, with a token from the page
bundle, which this module does not borrow. What remains on magic.gg itself:

  * the `/decklists` index, read on every run. At 2026's publishing rate its 20
    articles reach back ~80 days (2026-07-17 on the probe date) and the busiest
    7 days of the year before held 7, so a weekly run cannot fall off the end;
  * the Arena Championship event pages, each linking its own decklists, found
    through `/events/event-archive`. Walked only for a backfill: the first run,
    an explicit `since`, or after an outage (no good run in `WALK_AFTER_DAYS`).

A page is a Historic candidate when its slug says `historic`, which all 144
Historic-titled articles since 2020 do. **The `<deck-list>` attributes are the
only metadata trusted.** WotC's CMS fields are wrong often enough to matter:
AC12's event page says `eventFormat: "Standard"` and its article text says
"Standard decklists", AC11's start date reads 2025-12-21 for a February 2026
event, and AC9's format reads "Explorer". Every deck's own `format` and
`event-date` were right.

**Etiquette.** A descriptive User-Agent, one request a second, and decklist
pages cached under `scryfall.RAW_DIR / "magicgg"` (the `DECKSMITH_RAW`
convention), so a page is fetched once, ever. The index, archive and event
pages change and are never cached; a walk costs the 3.2MB archive plus about
five event pages.
"""
from __future__ import annotations

import html as _html
import math
import re
import sqlite3
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

from . import db, metagame, names, scryfall

BASE = "https://magic.gg"
INDEX = f"{BASE}/decklists"
ARCHIVE = f"{BASE}/events/event-archive"
HEADERS = {"User-Agent": "decksmith/0.1 (personal deck analysis tool; contact via github)"}
DELAY = 1.0                      # seconds between requests: about one a second
CACHE = scryfall.RAW_DIR / "magicgg"

SOURCE = "magic.gg"
FORMAT = "historic"
# The field is the last twelve months (D15). Older magic.gg events are pruned
# on every run, so every reader that counts "the Historic field" -- most of
# them have no date filter -- sees the window D15 defines, not every event
# ever ingested. The raw pages stay cached, so nothing pruned is lost.
WINDOW_DAYS = 365
# A good run within this many days means the index alone is enough. The cron
# is weekly, so a run older than this is a missed week: walk the events.
WALK_AFTER_DAYS = 10
# Arena Championships are quarterly (AC9 Aug 2025, AC10 Dec, AC11 Feb 2026,
# AC12 May), so a walk reads one event page per ~90 days of window, plus one.
EVENT_SPACING_DAYS = 90

_LAST_REQUEST = 0.0

_DECK = re.compile(r"<deck-list\b([^>]*)>(.*?)</deck-list>", re.S | re.I)
_ATTR = re.compile(r"([a-zA-Z][\w-]*)\s*=\s*\"([^\"]*)\"")
_ZONE = {"main": re.compile(r"<main-deck>(.*?)</main-deck>", re.S | re.I),
         "side": re.compile(r"<side-board>(.*?)</side-board>", re.S | re.I)}
_LINE = re.compile(r"^\s*(\d+)\s*x?\s+(.+?)\s*$")
_TAG = re.compile(r"<[^>]+>")
_DECKLIST_LINK = re.compile(r"(?:https?://magic\.gg)?/decklists/([a-z0-9][a-z0-9-]*)")
_AC_LINK = re.compile(r"/events/arena-championship-(\d+)\b")


# ----------------------------------------------------------------- fetching

def _download(url: str) -> str:
    """One polite GET. The only function here that touches the network, so a
    test replaces it and nothing else."""
    global _LAST_REQUEST
    wait = DELAY - (time.monotonic() - _LAST_REQUEST)
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read().decode("utf-8", errors="replace")
    finally:
        _LAST_REQUEST = time.monotonic()


def _url(page: str) -> str:
    """A decklist slug, path or URL -> its full URL."""
    page = page.strip()
    if page.startswith("http"):
        return page.split("#")[0].rstrip("/")
    return f"{INDEX}/{page.rsplit('/', 1)[-1]}"


def _slug(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


def page(url: str) -> str:
    """A decklist page, from the cache when it is there.

    Cached only when it holds a `<deck-list>`: an error page or an empty shell
    kept forever would hide the real page behind it for good.
    """
    url = _url(url)
    path = CACHE / f"{_slug(url)}.html"
    if path.exists():
        return path.read_text(encoding="utf-8")
    body = _download(url)
    if "<deck-list" in body or "\\u003Cdeck-list" in body:
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        tmp.write_text(body, encoding="utf-8")
        tmp.replace(path)
    return body


# ------------------------------------------------------------------ parsing

def _unescape_js(s: str) -> str:
    """The Nuxt state writes `<` and `/` as `\\u003C` and `\\u002F`."""
    return (s.replace("\\u003C", "<").replace("\\u003E", ">")
             .replace("\\u002F", "/").replace('\\"', '"').replace("\\n", "\n"))


def _date(text: str | None) -> str | None:
    """'May 23, 2026' -> '2026-05-23'. None when it is not a date: an undated
    deck is refused by the ingest rather than placed in a guessed month."""
    t = re.sub(r"\s+", " ", (text or "").replace(".", "").strip())
    t = re.sub(r"^Sept\b", "Sep", t)
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(t, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def _cards(block: str) -> tuple[dict[str, int], list[str]]:
    """'4 Card\\n1 Other' -> ({name: count}, unparsed lines). Repeated names
    are summed: `meta_deck_card` keys on (deck, name, zone)."""
    out: dict[str, int] = {}
    bad: list[str] = []
    for raw in _TAG.sub("\n", block).splitlines():
        line = _html.unescape(raw).strip()
        if not line:
            continue
        m = _LINE.match(line)
        if not m:
            bad.append(line)
            continue
        name = " ".join(m.group(2).split())
        out[name] = out.get(name, 0) + int(m.group(1))
    return out, bad


def parse(html: str) -> list[dict]:
    """Every `<deck-list>` on a page, as
    {player, archetype, event, date, format, main: {name: n}, side: {name: n},
     unparsed: [line]}.

    **Each list appears twice on a page**: rendered in the body, and again,
    escaped, inside the Nuxt state (AC12 a-k: 55 and 55). Only the rendered
    copies are read, so a page is never counted double. The escaped copy is
    read only when the body has none, which is what a client-rendered page
    would look like.

    `format` is lowercased to match `formats.py` keys; `date` is ISO or None.
    """
    found = _DECK.findall(html)
    if not found and "\\u003Cdeck-list" in html:
        found = _DECK.findall(_unescape_js(html))
    decks = []
    for attrs, body in found:
        a = {k.lower(): _html.unescape(v).strip() for k, v in _ATTR.findall(attrs)}
        zones, bad = {}, []
        for zone, rx in _ZONE.items():
            m = rx.search(body)
            zones[zone], b = _cards(m.group(1)) if m else ({}, [])
            bad += b
        decks.append({
            "player": a.get("deck-title") or None,
            "archetype": a.get("subtitle") or None,
            "event": a.get("event-name") or None,
            "date": _date(a.get("event-date")),
            "format": (a.get("format") or "").lower() or None,
            "main": zones["main"], "side": zones["side"], "unparsed": bad,
        })
    return decks


def decklist_links(html: str) -> list[str]:
    """Every `/decklists/<slug>` a page links to, in page order. Links sit in
    rendered hrefs and, escaped, in the Nuxt state; both are read."""
    seen: dict[str, None] = {}
    for slug in _DECKLIST_LINK.findall(_unescape_js(html)):
        seen.setdefault(slug, None)
    return list(seen)


def _historic(slug: str) -> bool:
    return FORMAT in slug.split("-")


# ---------------------------------------------------------------- discovery

def _ok_recently(conn: sqlite3.Connection, now: datetime) -> bool:
    """A good `metagame:historic` run within WALK_AFTER_DAYS: the index is
    then known to reach back past it."""
    row = conn.execute(
        """SELECT MAX(finished_at) FROM ingest_log
           WHERE source = ? AND status = 'ok'""", (f"metagame:{FORMAT}",)).fetchone()
    if not row or not row[0]:
        return False
    try:
        at = datetime.fromisoformat(row[0])
    except ValueError:
        return False
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return now - at <= timedelta(days=WALK_AFTER_DAYS)


def discover(since: date, walk: bool = False) -> dict:
    """Candidate Historic decklist pages: {pages: [url], events_read, index}.

    The index always; the Arena Championship event pages too when `walk`.
    Candidates only -- whether a deck is Historic, and when it was played, is
    decided by its own `<deck-list>` attributes in `ingest`.
    """
    pages: dict[str, None] = {}
    index = decklist_links(_download(INDEX))
    for slug in index:
        if _historic(slug):
            pages.setdefault(_url(slug), None)
    events_read = []
    if walk:
        numbers = sorted({int(n) for n in _AC_LINK.findall(_unescape_js(
            _download(ARCHIVE)))}, reverse=True)
        days = (date.today() - since).days
        for n in numbers[:max(5, math.ceil(days / EVENT_SPACING_DAYS) + 1)]:
            try:
                ev = _download(f"{BASE}/events/arena-championship-{n}")
            except urllib.error.HTTPError:
                continue
            events_read.append(n)
            for slug in decklist_links(ev):
                if _historic(slug):
                    pages.setdefault(_url(slug), None)
    return {"pages": list(pages), "events_read": events_read,
            "index": len(index)}


# ------------------------------------------------------------------- ingest

def _since(since) -> date:
    if since is None:
        return date.today() - timedelta(days=WINDOW_DAYS)
    if isinstance(since, datetime):
        return since.date()
    if isinstance(since, date):
        return since
    return date.fromisoformat(str(since))


def _event_id(fmt: str, name: str, day: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return f"{SOURCE}/{fmt}/{key}/{day}"


def _drop(conn: sqlite3.Connection, event_ids: list[str]) -> None:
    """Delete events and everything under them. Explicit rather than trusting
    ON DELETE CASCADE, which only fires with `foreign_keys` on."""
    for eid in event_ids:
        conn.execute("""DELETE FROM meta_deck_card WHERE deck_id IN
                        (SELECT id FROM meta_deck WHERE event_id = ?)""", (eid,))
        for t in ("meta_deck", "meta_match", "meta_standing", "meta_event"):
            col = "id" if t == "meta_event" else "event_id"
            conn.execute(f"DELETE FROM {t} WHERE {col} = ?", (eid,))


def ingest(conn: sqlite3.Connection, since=None, pages: list[str] | None = None,
           walk: bool | None = None) -> dict:
    """Write magic.gg's Historic events from `since` (default: twelve months
    back) into `meta_event` / `meta_deck` / `meta_deck_card`. Idempotent.

    * `meta_event`: `source='magic.gg'`, `format='historic'`, the event's name
      and ISO date, `deck_count`. One event per (name, date), however many
      pages WotC split it across.
    * `meta_deck`: `archetype` = the `subtitle`, `archetype_kind='archetype'`,
      `player` = the `deck-title`, `anchor_uri` = the page it came from.
      `result`, `wins` and `losses` stay NULL: magic.gg publishes none.
      `'archetype'` and not a kind of its own because every per-archetype
      reader (`role_budget`, `archetypes.candidates`, the audit's field rows)
      selects exactly that kind, and a WotC name is the most confident label
      there is. Where it came from is `meta_event.source`.
    * Every event is DATED: a deck whose `event-date` does not parse is
      refused (`undated` in the stats), because the field is windowed by
      `meta_event.date` and an undated event would silently fall out of it.
    * `meta_deck_card`: names stored RAW, `oracle_id` through the shared
      resolver (`names.index`), so a name that fails today heals on a later
      `meta reresolve`.

    **Re-ingesting an event replaces it**, from every page it has ever been
    read from: the pages this run found, plus every page already on record
    for it (cached, so no request). Without the union, a run that saw only
    `-a-k` would replace a 109-deck event with 55 decks.

    `pages` skips discovery and reads exactly those (slugs or URLs). `walk`
    forces the event walk on or off; by default it runs when `since` is given
    or when no good run is on record in the last `WALK_AFTER_DAYS`.
    Events older than `since` are pruned (see `WINDOW_DAYS`).
    """
    started = scryfall._now()
    cutoff = _since(since)
    label = f"{SOURCE} since {cutoff.isoformat()}"
    try:
        out = _ingest(conn, cutoff, pages, walk, explicit=since is not None)
    except Exception as e:
        conn.rollback()
        scryfall.log(conn, f"metagame:{FORMAT}",
                     f"{label} -- {type(e).__name__}: {e}"[:500], None, None,
                     started, "failed")
        raise
    # `updated_at` carries the newest event held, the upstream's own date, the
    # same way `metagame.ingest_month` records the cache's commit date.
    scryfall.log(conn, f"metagame:{FORMAT}", label, out["newest"],
                 out["decks"], started)
    return out


def _ingest(conn, cutoff: date, pages, walk, explicit: bool) -> dict:
    now = datetime.now(timezone.utc)
    stats = {"since": cutoff.isoformat(), "events": 0, "decks": 0, "cards": 0,
             "unmatched": 0, "pages": 0, "pages_failed": [], "other_format": 0,
             "undated": 0, "before_since": 0, "off_size": 0, "unparsed": 0,
             "pruned": 0, "events_read": [], "walked": False, "kept": []}
    if pages is None:
        if walk is None:
            walk = explicit or not _ok_recently(conn, now)
        found = discover(cutoff, walk=walk)
        urls = found["pages"]
        stats["events_read"], stats["walked"] = found["events_read"], walk
    else:
        urls = [_url(p) for p in pages]

    by_event: dict[str, dict] = {}
    read: set[str] = set()
    failed: set[str] = set()

    def take(url: str) -> None:
        if url in read:
            return
        read.add(url)
        try:
            html = page(url)
        except urllib.error.HTTPError as e:
            stats["pages_failed"].append(f"{_slug(url)} ({e.code})")
            failed.add(url)
            return
        stats["pages"] += 1
        for d in parse(html):
            if d["format"] != FORMAT:
                stats["other_format"] += 1
                continue
            if not d["date"] or not d["event"]:
                stats["undated"] += 1
                continue
            if d["date"] < cutoff.isoformat():
                stats["before_since"] += 1
                continue
            eid = _event_id(FORMAT, d["event"], d["date"])
            ev = by_event.setdefault(eid, {"name": d["event"], "date": d["date"],
                                           "decks": []})
            ev["decks"].append(d | {"page": url})

    for url in urls:
        take(url)
    # The union: every page an event was read from before, so a replace never
    # shrinks it. Cached pages, so this costs no request. A page on record
    # that cannot be read now (cache gone, page moved) leaves the event as it
    # is held: a replace from part of its pages is the shrink this prevents.
    for eid in list(by_event):
        held = [r[0] for r in conn.execute(
            "SELECT DISTINCT anchor_uri FROM meta_deck WHERE event_id = ?"
            " AND anchor_uri IS NOT NULL", (eid,)).fetchall()]
        for url in held:
            take(url)
        if failed & set(held):
            del by_event[eid]
            stats["kept"].append(eid)

    idx = names.index(conn)
    ingested_at = now.isoformat()
    unmatched: set[str] = set()
    _drop(conn, list(by_event))
    for eid, ev in sorted(by_event.items(), key=lambda kv: kv[1]["date"]):
        conn.execute(
            """INSERT INTO meta_event (id, source, format, name, date, deck_count,
                                       source_sha, ingested_at)
               VALUES (?,?,?,?,?,?,NULL,?)""",
            (eid, SOURCE, FORMAT, ev["name"], ev["date"], len(ev["decks"]),
             ingested_at))
        for d in ev["decks"]:
            cur = conn.execute(
                """INSERT INTO meta_deck (event_id, player, result, wins, losses,
                                          anchor_uri, archetype, archetype_kind)
                   VALUES (?,?,NULL,NULL,NULL,?,?,'archetype')""",
                (eid, d["player"], d["page"], d["archetype"]))
            rows = []
            for zone in ("main", "side"):
                for name, n in d[zone].items():
                    oid = names.resolve_in(idx, name)
                    if not oid:
                        unmatched.add(name)
                        stats["unmatched"] += 1
                    rows.append((cur.lastrowid, name, oid, zone, n))
            conn.executemany(
                """INSERT INTO meta_deck_card (deck_id, card_name, oracle_id,
                                               zone, count) VALUES (?,?,?,?,?)""",
                rows)
            main, side = sum(d["main"].values()), sum(d["side"].values())
            # 60 and at most 15 is a legal Historic deck. Every AC12 deck was
            # exactly 60/15; a page that breaks that is worth seeing in stats.
            stats["off_size"] += int(main < 60 or side > 15)
            stats["unparsed"] += len(d["unparsed"])
            stats["decks"] += 1
            stats["cards"] += len(rows)
        stats["events"] += 1

    old = [r[0] for r in conn.execute(
        "SELECT id FROM meta_event WHERE source = ? AND format = ? AND date < ?",
        (SOURCE, FORMAT, cutoff.isoformat()))]
    _drop(conn, old)
    stats["pruned"] = len(old)
    conn.commit()
    db.touch_corpus()
    # Heal before reporting, as `metagame.ingest_month` does: a raw name that
    # failed against an older index may resolve against today's.
    healed = metagame.reresolve(conn)
    stats["reresolved"] = healed["names_fixed"]
    stats["unmatched_names"] = sorted(unmatched)[:15]
    stats["newest"] = conn.execute(
        "SELECT MAX(date) FROM meta_event WHERE source = ? AND format = ?",
        (SOURCE, FORMAT)).fetchone()[0]
    stats["held"] = conn.execute(
        """SELECT COUNT(*) FROM meta_deck d JOIN meta_event e ON e.id = d.event_id
           WHERE e.source = ? AND e.format = ?""", (SOURCE, FORMAT)).fetchone()[0]
    return stats
