"""Constructed metagame ingest.

Pulls tournament results (with sideboards) from a maintained MTGODecklistCache
fork. Upstream `Badaro` stopped updating in June 2025; `brossignol` publishes
daily, and the live data lives under `mtgo.com_limited_data`.

Two API calls per month of data: one to resolve the month's tree SHA, one to
list it. The decklists themselves come from raw.githubusercontent, which does
not consume the 60/hour unauthenticated API budget.
"""
from __future__ import annotations

import json
import sqlite3
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from .cards import land_sql, nonland_sql
from . import db, names
# `_NOT_PLAYABLE` and the name index moved to `names.py` on 2026-09-15, when
# the paste import and ManaBox import were found running their own, weaker
# resolvers (`plans/sweep-fixes.md` S14). Re-exported because magnitude and
# the tests import them from here.
from .names import _NOT_PLAYABLE, _NP_Q  # noqa: F401

LAND = land_sql("c")
NONLAND = nonland_sql("c")

REPO = "brossignol/MTGODecklistCache"
BACKUP_REPO = "Jiliac/MTGODecklistCache"
LIVE_PATH = "Tournaments/mtgo.com_limited_data"
API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
HEADERS = {"User-Agent": "decksmith/0.1 (personal deck analysis tool)",
           "Accept": "application/vnd.github+json"}
DELAY = 0.05


def _name_index(conn: sqlite3.Connection) -> dict[str, str]:
    """Every name a decklist might use, mapped to oracle_id -- `names.index`.

    The history that shaped it, kept because each line is a bug that shipped:
    MTGO publishes the FRONT FACE of a modal double-faced card, and indexing
    only the joined form left 3,718 cards unresolved in one month of Modern.
    A single pass let "Island" resolve to a reversible art card named "Island //
    Island". MTGO has no Universes Beyond licence, so `printed_name` (English
    only -- 2,358 of 2,626 printed names are foreign) turned 4,360 dead
    maindeck slots into real cards. Admitting tokens pointed 2,881 slots across
    761 decks at token oracle_ids. And an exact name held by a playtest card
    put Pick Your Poison's 616 slots on a card legal nowhere. `names.py` holds
    the rules; this name stays because the ingest and its tests call it.
    """
    return names.index(conn)


def reresolve(conn: sqlite3.Connection) -> dict:
    """Repoint every row whose raw name the index now reads differently.

    Names are kept raw on purpose (`meta_deck_card.card_name`), so a row that
    resolved badly stays fixable forever. That matters because the index
    gets BETTER over time and the data does not change: when `printed_name`
    arrived it turned 4,360 dead slots into real cards without re-fetching a
    single tournament.

    Three kinds of broken row heal here. One that never resolved. One that
    resolved to a NON-PLAYABLE entity -- the index used to admit tokens, and a
    row pointing at a token is wrong in exactly the way a NULL is wrong. And,
    since 2026-09-15, one that resolved to the WRONG playable card: an exact
    name two cards share went to whichever the table yielded first, and
    `Pick Your Poison` sat on its Mystery Booster playtest twin -- legal
    nowhere -- in 616 slots across 332 decks (measured read-only before the
    fix; it was the only such name). The first two kinds were all this used to
    look for, so that one would never have healed.

    A row is only ever repointed to a CARD. When the index has no answer for a
    name that is already resolved, the row is left alone rather than NULLed:
    an index that stopped knowing a name is a question for the index, not a
    reason to damage data that was fine yesterday.

    Idempotent, and safe to run after every ingest.
    """
    idx = _name_index(conn)
    pairs = conn.execute(
        f"""SELECT m.card_name, m.oracle_id,
                   c.layout IS NOT NULL AND c.layout IN ({_NP_Q})
            FROM meta_deck_card m LEFT JOIN card c ON c.oracle_id = m.oracle_id
            GROUP BY m.card_name, m.oracle_id""", _NOT_PLAYABLE).fetchall()
    fixed, repointed, still = [], [], []
    for name, oid, not_playable in pairs:
        new = _resolve(idx, name)
        if new is None:
            if oid is None or not_playable:
                still.append(name)
            continue
        if new == oid:
            continue
        (fixed if oid is None or not_playable else repointed).append(
            (new, name, oid))
    if fixed or repointed:
        conn.executemany(
            "UPDATE meta_deck_card SET oracle_id=? WHERE card_name=? AND oracle_id IS ?",
            fixed + repointed)
        conn.commit()
        db.touch_corpus()   # rewrites oracle_id in place; no COUNT(*) moves
    slots = conn.execute(
        "SELECT COALESCE(SUM(count), 0) FROM meta_deck_card WHERE oracle_id IS NULL"
    ).fetchone()[0]
    bad = conn.execute(
        f"""SELECT COALESCE(SUM(m.count), 0) FROM meta_deck_card m
            JOIN card c ON c.oracle_id = m.oracle_id
            WHERE c.layout IN ({_NP_Q})""", _NOT_PLAYABLE).fetchone()[0]
    still = sorted(set(still))
    return {"names_fixed": len({n for _, n, _ in fixed}),
            "names_repointed": len({n for _, n, _ in repointed}),
            "names_left": len(still),
            "slots_left": slots, "slots_not_playable": bad,
            "repointed": sorted({n for _, n, _ in repointed}),
            "left": still}


def _resolve(idx: dict[str, str], name: str) -> str | None:
    """One raw decklist name -> oracle_id. `names.resolve_in`, kept by name
    because the ingest loop and the tests call it."""
    return names.resolve_in(idx, name)


def _get(url: str, raw: bool = False):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read() if raw else json.load(r)


def head_sha(repo: str = REPO) -> tuple[str, str]:
    """(sha, iso date) of the repo's latest commit -- the staleness signal."""
    c = _get(f"{API}/repos/{repo}/commits?per_page=1")[0]
    return c["sha"], c["commit"]["author"]["date"]


def month_files(year: int, month: int, repo: str = REPO) -> list[str]:
    """Every decklist path for one month, in two API calls."""
    months = _get(f"{API}/repos/{repo}/contents/{LIVE_PATH}/{year}")
    sha = next((m["sha"] for m in months if m["name"] == f"{month:02d}"), None)
    if not sha:
        return []
    tree = _get(f"{API}/repos/{repo}/git/trees/{sha}?recursive=1")
    if tree.get("truncated"):
        # Would silently lose events; better to fail loudly than under-report.
        raise RuntimeError(f"tree for {year}-{month:02d} was truncated")
    return [f"{LIVE_PATH}/{year}/{month:02d}/{e['path']}"
            for e in tree["tree"] if e["type"] == "blob"]


def _parse_result(result: str | None) -> tuple[int | None, int | None]:
    """MTGO publishes '5-0' for leagues and '1st Place' for challenges."""
    if not result:
        return None, None
    parts = result.strip().split("-")
    if len(parts) == 2 and all(p.strip().isdigit() for p in parts):
        return int(parts[0]), int(parts[1])
    return None, None


def ingest_month(conn: sqlite3.Connection, year: int, month: int,
                 fmt: str, repo: str = REPO) -> dict:
    sha, sha_date = head_sha(repo)
    now = datetime.now(timezone.utc).isoformat()
    # Match the format at the START of the filename, never as a substring:
    # "modern" is contained in "premodern", which silently pulled 42 Premodern
    # events (599 decks, 16% of the pool) into a Modern metagame analysis.
    paths = [p for p in month_files(year, month, repo)
             if p.rsplit("/", 1)[-1].lower().startswith(fmt.lower() + "-")]

    known = _name_index(conn)
    have = {r[0] for r in conn.execute("SELECT id FROM meta_event")}
    stats = {"events": 0, "decks": 0, "cards": 0, "unmatched": 0,
             "skipped": 0, "sha": sha, "sha_date": sha_date}
    unmatched_names: set[str] = set()

    for i, path in enumerate(paths, 1):
        if path in have:
            stats["skipped"] += 1
            continue
        try:
            data = json.loads(_get(f"{RAW}/{repo}/master/{path}", raw=True))
        except (urllib.error.HTTPError, json.JSONDecodeError):
            continue
        t = data.get("Tournament") or {}
        decks = data.get("Decks") or []
        conn.execute(
            """INSERT OR REPLACE INTO meta_event
               (id, source, format, name, date, deck_count, source_sha, ingested_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (path, LIVE_PATH.split("/")[-1], fmt,
             t.get("Name") if isinstance(t, dict) else str(t),
             (decks[0].get("Date") if decks else None), len(decks), sha, now))

        for d in decks:
            w, l = _parse_result(d.get("Result"))
            cur = conn.execute(
                """INSERT INTO meta_deck (event_id, player, result, wins, losses, anchor_uri)
                   VALUES (?,?,?,?,?,?)""",
                (path, d.get("Player"), d.get("Result"), w, l, d.get("AnchorUri")))
            did = cur.lastrowid
            rows = []
            for zone in ("Mainboard", "Sideboard"):
                for c in d.get(zone) or []:
                    name = c.get("CardName") or ""
                    oid = _resolve(known, name)
                    if not oid:
                        unmatched_names.add(name)
                        stats["unmatched"] += 1
                    rows.append((did, name, oid, zone[:4].lower(),
                                 int(c.get("Count") or 1)))
            conn.executemany(
                """INSERT OR REPLACE INTO meta_deck_card
                   (deck_id, card_name, oracle_id, zone, count) VALUES (?,?,?,?,?)""",
                rows)
            stats["decks"] += 1
            stats["cards"] += len(rows)
        # Rounds and Standings: dropped on the first pass, which is what kept
        # sideboard analysis at "popular" instead of "beats archetype X".
        mrows = []
        for rnd in data.get("Rounds") or []:
            for m in rnd.get("Matches") or []:
                g = (m.get("Result") or "").split("-")
                p1 = int(g[0]) if len(g) > 0 and g[0].strip().isdigit() else None
                p2 = int(g[1]) if len(g) > 1 and g[1].strip().isdigit() else None
                dr = int(g[2]) if len(g) > 2 and g[2].strip().isdigit() else 0
                win = None
                if p1 is not None and p2 is not None and p1 != p2:
                    win = m.get("Player1") if p1 > p2 else m.get("Player2")
                mrows.append((path, rnd.get("RoundName"), m.get("Player1"),
                              m.get("Player2"), p1, p2, dr, win))
        if mrows:
            conn.executemany(
                """INSERT INTO meta_match (event_id, round, player1, player2,
                   p1_games, p2_games, draws, winner) VALUES (?,?,?,?,?,?,?,?)""",
                mrows)
            stats["matches"] = stats.get("matches", 0) + len(mrows)

        srows = [(path, st.get("Player"), st.get("Rank"), st.get("Points"),
                  st.get("Wins"), st.get("Losses"), st.get("Draws"),
                  st.get("OMWP"), st.get("GWP"))
                 for st in (data.get("Standings") or []) if st.get("Player")]
        if srows:
            conn.executemany(
                """INSERT OR REPLACE INTO meta_standing (event_id, player, rank,
                   points, wins, losses, draws, omwp, gwp)
                   VALUES (?,?,?,?,?,?,?,?,?)""", srows)
            stats["standings"] = stats.get("standings", 0) + len(srows)

        stats["events"] += 1
        if i % 20 == 0:
            conn.commit()
            print(f"\r    {stats['events']} events, {stats['decks']} decks",
                  end="", flush=True)
        time.sleep(DELAY)
    conn.commit()
    # Heal before reporting. A name that failed against a stale index may
    # resolve against the current one, and the alternative is a number nobody
    # revisits until someone asks what "unmatched 380" was actually made of.
    healed = reresolve(conn)
    from .scryfall import log as _log, _now
    # `updated_at` carries the UPSTREAM commit date, not ours -- that is the
    # number `staleness()` compares against, so recording it makes "are we
    # behind?" answerable from ingest_log alone.
    _log(conn, f"metagame:{fmt}", f"{year}-{month:02d}", sha_date,
         stats["decks"], now)
    stats["unmatched_names"] = sorted(unmatched_names)[:15]
    stats["reresolved"] = healed["names_fixed"]
    stats["unresolved_slots"] = healed["slots_left"]
    print(f"\r    {stats['events']} events, {stats['decks']} decks, "
          f"{stats['cards']:,} card rows ({stats['skipped']} already had)")
    if healed["names_fixed"]:
        print(f"    re-resolved {healed['names_fixed']} previously-unmatched names")
    return stats


def staleness(conn: sqlite3.Connection) -> dict:
    """How old is the newest event we hold, and is the source still moving?"""
    row = conn.execute(
        "SELECT MAX(date), COUNT(*), MAX(ingested_at) FROM meta_event").fetchone()
    try:
        sha, sha_date = head_sha()
    except Exception:
        sha, sha_date = None, None
    return {"newest_event": row[0], "events": row[1], "last_ingest": row[2],
            "upstream_sha": sha, "upstream_date": sha_date}


# ---------------------------------------------------------------- analysis

def _deck_pool(conn: sqlite3.Connection, fmt: str, winners_only: bool):
    """Deck ids for a format, optionally only those with a winning record.

    MTGO publishes every 5-0 league deck and the top finishers of challenges,
    so the raw pool is already selection-biased upward. `winners_only` narrows
    further to decks that demonstrably beat the field rather than merely
    appeared in it.
    """
    sql = """SELECT d.id FROM meta_deck d JOIN meta_event e ON e.id=d.event_id
             WHERE e.format=?"""
    if winners_only:
        sql += " AND d.wins IS NOT NULL AND d.wins > COALESCE(d.losses,0)"
    return [r[0] for r in conn.execute(sql, (fmt,))]


# Playrate is a corpus-wide constant -- `/api/sideboard` says so itself ("the
# constructed field, not your deck; identical for every user") -- and it is a
# GROUP BY over ~500k meta_deck_card rows, so it costs ~630ms every time it is
# recomputed. The Sideboard page asked for it THREE times per request.
# Keyed on the row count, the same fingerprint the other caches here use: an
# ingest changes it and invalidates this rather than serving a stale field.
_PLAYRATE_CACHE: dict = {}


def playrate(conn: sqlite3.Connection, fmt: str, zone: str = "side",
             limit: int = 20, winners_only: bool = False,
             exclude_lands: bool = True) -> list[dict]:
    """Cards by share of decks running them, with average copies.

    Share matters more than raw count: "in 46% of decks" is a metagame fact,
    "appeared 1,700 times" is an artefact of how many events were ingested.
    """
    ck = (fmt, zone, limit, winners_only, exclude_lands, db.corpus_epoch(conn))
    if ck in _PLAYRATE_CACHE:
        # Fresh row dicts, not the cached ones. `/api/sideboard` writes
        # `win_share` onto every returned row, which would otherwise be a write
        # into the cache -- harmless while the value is the same each time, and
        # a silent cross-request leak the moment it is not. A caller should not
        # have to know it is holding shared state.
        return [dict(r) for r in _PLAYRATE_CACHE[ck]]
    # JOIN to the format rather than pulling every deck id into Python and
    # binding it back as `IN (?,?,...)` -- 13,277 placeholders for Modern,
    # against SQLite's ceiling of 32,766. Same fix `_field_baselines` needed,
    # and here it is also 3x faster, because the planner can use the event
    # index instead of matching a 13k-element list per row.
    win = (" AND d.wins IS NOT NULL AND d.wins > COALESCE(d.losses, 0)"
           if winners_only else "")
    n = conn.execute(f"""SELECT COUNT(*) FROM meta_deck d
        JOIN meta_event e ON e.id = d.event_id
        WHERE e.format = ?{win}""", (fmt,)).fetchone()[0]
    if not n:
        return []          # not cached: an empty field means "not ingested yet"
    # Every deck runs lands, so without this the mainboard list is just a
    # basic-land census and tells you nothing about the metagame.
    land_filter = ("" if not exclude_lands else
                   f" AND {NONLAND}")
    rows = conn.execute(f"""
        SELECT m.card_name,
               COUNT(DISTINCT m.deck_id) decks,
               SUM(m.count) * 1.0 / COUNT(DISTINCT m.deck_id) avg_copies,
               MAX(m.oracle_id)
        FROM meta_deck_card m
        JOIN meta_deck d ON d.id = m.deck_id
        JOIN meta_event e ON e.id = d.event_id
        LEFT JOIN card c ON c.oracle_id = m.oracle_id
        WHERE e.format = ? AND m.zone = ?{win}{land_filter}
        GROUP BY m.card_name ORDER BY decks DESC LIMIT ?""",
        (fmt, zone, limit)).fetchall()
    # `oracle_id` so the Sideboard page can open the card (field-lists D7);
    # None for a name that never resolved, which the page leaves as text.
    out = [{"name": r[0], "decks": r[1], "share": r[1] / n,
            "avg_copies": round(r[2], 2), "pool": n, "oracle_id": r[3]}
           for r in rows]
    _PLAYRATE_CACHE[ck] = out
    # Copy on the MISS path too. The first caller would otherwise be handed the
    # very list that was just cached, so the protection would apply to every
    # request except the one that populated it -- which is both the hardest
    # case to notice and the one a test written after the fact would miss.
    return [dict(r) for r in out]


def trend(conn: sqlite3.Connection, fmt: str,
          limit: int = 8, today: datetime | None = None) -> dict:
    """Archetype share per month, for the archetypes biggest overall.

    Every other reading in this module is a SNAPSHOT: who is out there now.
    This is the only one that says which way the format is MOVING, which is
    what months of ingested events are actually for -- Modern's Eldrazi
    7.6% -> 13.2% while Boros Energy went 12.3% -> 4.9%, May to August, is a
    fact no single-month view can state. (Until the 2026-11-05 classifier fix
    this example said Mardu Energy 9.7% -> 3.7%: most of those decks were Boros
    with a sideboard Surgical Extraction, see `archetypes.card_colours`.)

    The per-month deck count travels WITH the shares rather than being
    summarised away: a share computed on 40 decks must not read as
    authoritatively as one computed on 900, and only a caller holding the
    denominator can show that.

    Shares are of the CLASSIFIED decks in that month, so within one month they
    sum to 1.0 across every archetype -- `limit` trims which rows come back,
    never the denominator they were computed against.

    The CURRENT calendar month is marked `partial` and left out of `change`.
    The cron ingests daily, so the current month is always mid-fill and every
    earlier month is complete; measured 2026-09-04, September held 257 Modern
    decks against ~3,100 for a full month, and CHANGE was being computed from
    it -- a "-9.3" on four days of data, printed with the weight of a trend.
    `change` is the last complete month minus the first, and None when there
    is no complete month to read it from -- or when the only complete month IS
    the first: a month minus itself is 0.0 by construction, and the Sideboard
    page printed "0.0 pts since May" down every Historic row (one magic.gg
    event, AC12, so one month; brew-merge Stage B, 2026-11-05). `today` is
    injectable for tests.
    """
    # A NULL event date would group every undated event under one nameless
    # column; there is no month to place them in, so they are left out.
    where = ("WHERE e.format = ? AND d.archetype IS NOT NULL "
             "AND e.date IS NOT NULL")
    months = conn.execute(f"""
        SELECT substr(e.date,1,7) mo, COUNT(*) n
        FROM meta_deck d JOIN meta_event e ON e.id = d.event_id
        {where} GROUP BY mo ORDER BY mo""", (fmt,)).fetchall()
    if not months:
        return {"format": fmt, "months": [], "rows": []}

    order = [m for m, _ in months]
    at = {m: i for i, m in enumerate(order)}
    rows = conn.execute(f"""
        WITH per_month AS (
          SELECT substr(e.date,1,7) AS mo, d.archetype AS arch, COUNT(*) n
          FROM meta_deck d JOIN meta_event e ON e.id = d.event_id
          {where}
          GROUP BY mo, arch),
        totals AS (SELECT mo, SUM(n) tot FROM per_month GROUP BY mo)
        SELECT p.arch, p.mo, p.n, 1.0 * p.n / t.tot AS share
        FROM per_month p JOIN totals t USING(mo)
        WHERE p.arch IN (SELECT arch FROM per_month GROUP BY arch
                         ORDER BY SUM(n) DESC LIMIT ?)
        ORDER BY p.arch, p.mo""", (fmt, limit)).fetchall()

    series: dict[str, dict] = {}
    for arch, mo, n, share in rows:
        s = series.setdefault(arch, {
            "archetype": arch, "decks": 0,
            "counts": [0] * len(order), "shares": [0.0] * len(order)})
        s["decks"] += n
        s["counts"][at[mo]] = n
        s["shares"][at[mo]] = share
    out = sorted(series.values(), key=lambda s: -s["decks"])
    now = (today or datetime.now(timezone.utc)).strftime("%Y-%m")
    complete = [i for i, m in enumerate(order) if m != now]
    last = complete[-1] if complete else None
    for s in out:
        s["change"] = (s["shares"][last] - s["shares"][0]
                       if last else None)       # None, and 0: nothing to move from
    return {"format": fmt,
            "months": [{"month": m, "decks": n, "partial": m == now}
                       for m, n in months],
            "rows": out}


def recorded(conn: sqlite3.Connection, fmt: str) -> bool:
    """Does any deck in this format carry a result (wins not NULL)?

    magic.gg's Historic lists carry no records at all: all 109 AC12 decks have
    NULL wins. Every count of "winning" decks there is 0 by absence, and "0%
    winning records" reads as a field that lost every match -- so a caller
    asks this first and says nothing, rather than a confident zero. Modern
    and Standard have results for 7,393 of 18,287 and 1,345 of 8,106 decks.
    """
    return conn.execute("""
        SELECT 1 FROM meta_deck d JOIN meta_event e ON e.id = d.event_id
        WHERE e.format = ? AND d.wins IS NOT NULL LIMIT 1""", (fmt,)).fetchone() is not None


def summary(conn: sqlite3.Connection, fmt: str) -> dict:
    row = conn.execute("""
        SELECT COUNT(DISTINCT e.id), COUNT(d.id), MIN(e.date), MAX(e.date)
        FROM meta_event e LEFT JOIN meta_deck d ON d.event_id=e.id
        WHERE e.format=?""", (fmt,)).fetchone()
    # None, not 0, where no result was ever published (`recorded`).
    winners = len(_deck_pool(conn, fmt, True)) if recorded(conn, fmt) else None
    return {"format": fmt, "events": row[0], "decks": row[1],
            "from": row[2], "to": row[3], "winning_decks": winners}


# ------------------------------------------------------------ provenance

def verify(conn: sqlite3.Connection, fmt: str, sample: int = 5) -> dict:
    """Spot-check ingested events against WotC's own published pages.

    There is exactly ONE live mirror (the Jiliac and Badaro forks no longer
    carry current files), so mirror-vs-mirror agreement is not available as a
    check. What IS available is better: every deck carries an `AnchorUri` back
    to mtgo.com, which is the PRIMARY source. The cache is a convenience layer
    over WotC's own publication, not an independent authority -- so the useful
    question is whether the mirror faithfully reflects the primary, and that is
    checkable per event.
    """
    rows = conn.execute("""
        SELECT e.id, e.name, e.deck_count, MIN(d.anchor_uri), COUNT(d.id)
        FROM meta_event e JOIN meta_deck d ON d.event_id=e.id
        WHERE e.format=? AND d.anchor_uri IS NOT NULL
        GROUP BY e.id ORDER BY RANDOM() LIMIT ?""", (fmt, sample)).fetchall()
    out = []
    for eid, name, declared, uri, held in rows:
        page = (uri or "").split("#")[0]
        status, size = None, 0
        try:
            req = urllib.request.Request(page, headers={"User-Agent": HEADERS["User-Agent"]})
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read()
                status, size = r.status, len(body)
        except urllib.error.HTTPError as e:
            status = e.code
        except Exception:
            status = None
        out.append({"event": eid.split("/")[-1], "decks_held": held,
                    "decks_declared": declared, "primary_status": status,
                    "primary_bytes": size, "primary_url": page})
        time.sleep(0.3)
    ok = sum(1 for r in out if r["primary_status"] == 200)
    return {"checked": len(out), "primary_reachable": ok, "events": out}
