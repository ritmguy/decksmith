"""Arena card ids -> cards (plans/brew-import.md D52, D55). The `arena_card` table.

**Why a table of its own.** A Player.log names every card by Arena's `grpId`
and by nothing else. Scryfall carries that id as `arena_id`, but not for the
cards a log most needs: on the 2026-10-15 dump, 747 Historic-legal Arena cards
had none on any printing, 268 of them FRA, the newest set. On Chris's first
real log 17 of 153 ids went unread, and 9 of them were in his OWN deck --
Ancient Den (printed on Arena only in `aa2`), Drix Interlacer (Alchemy
`yeoe`) and two special-art basics. So the ids come from three sources, in
this order of trust (`SOURCES`):

  * **scryfall** -- `arena_id` on a printing in the newest `default_cards`
    dump, which `ingest printings` already downloads daily. Its oracle_id is
    taken as given: no name to misread.
  * **17lands** -- the public card list (`cards.csv`, CC BY 4.0, credited in
    docs/SOURCES.md), refreshed daily. 1.7 MB, 26,907 rows on 2026-10-16; it
    named all 17 ids the log left unread, and its names agreed with Arena's own
    database on 5,696 of 5,696 ids the two share.
  * **arena-db** -- Arena's own card database (`Raw_CardDatabase_*.mtga`,
    260 MB), uploaded by hand when the two daily sources lack an id: on
    2026-10-16 that was mostly OM1, Arena's renamed "Through the Omenpaths"
    printings (193), which 17lands does not carry. Reduced to rows here; the
    file is opened read-only and never copied.

**Names go through `names.py`**, the one resolver every paste uses, so a
retired `A-` rebalance reads as the card it was reverted to and a back face
reads as its card. A name that does not resolve TODAY keeps its row with
`oracle_id` NULL, and `reresolve` (run by every refresh) heals it once the
corpus learns the card -- the `meta_deck_card.card_name` habit: the index
improves over time while the data does not.

**An id once named is never dropped.** A refresh rebuilds the scryfall and
17lands rows from today's files, but every row already held stays a candidate
behind them: Scryfall deleted all 222 `A-` printings between 2026-09-22 and
09-24, and an id that vanishes upstream still appears in an old log.

Read through `lookup`, which answers `{}` on a corpus older than sql/016: the
web app opens the corpus read-only and only `ingest` migrates.
"""
from __future__ import annotations

import csv
import gzip
import json
import re
import sqlite3
import urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path

from . import names
from .scryfall import RAW_DIR

# In order of trust. A resolved row from an earlier source beats one from a
# later source; ANY resolved row beats an unresolved one.
SOURCES = ("scryfall", "17lands", "arena-db")

# 17lands moved its public files off S3 around 2026-11-24: the old bucket
# (`17lands-public.s3.amazonaws.com`) answers 403 to every request, even its
# root, and `arena-ids` failed daily from 11-24 to 12-10. Their own dataset
# index (www.17lands.com/api/public_datasets) now names `data.17landscapes.com`
# for every file, and `cards.csv` kept its path there: probed 2026-12-10, the
# same eight columns and 27,423 rows (26,907 on 10-16).
SEVENTEEN_LANDS_URL = (
    "https://data.17landscapes.com/analysis_data/cards/cards.csv")
# 17lands' file is rewritten daily (Last-Modified 2026-10-16 12:23 GMT) and
# barely changes between days. Scryfall's dumps are kept forever because they
# carry prices; these carry nothing a past copy is needed for, so only the
# newest few stay on disk -- 1.7 MB a day is 0.6 GB a year otherwise.
KEEP_CSV = 3

_MARKUP = re.compile(r"<[^>]+>")


class SourceDown(Exception):
    """A source could not be fetched, and the run went on without it: the
    others were refreshed and its own rows were kept as they were. The CLI
    logs the step as failed (so the Card data page shows it ageing) and lets
    `ingest all` go on. Until 2026-12-10 one 17lands 403 took Scryfall's half
    down with it, and on a fresh install stopped `ingest all` before the
    precons and combos."""


# ------------------------------------------------------------------ reading

def lookup(conn: sqlite3.Connection, grp_ids) -> dict[int, str]:
    """grp_id -> oracle_id for every id that resolves. Unresolved ids are absent.

    Works on any connection that reaches the corpus by an unqualified name:
    a member's (`db.connect`, corpus ATTACHed as `corpus`), `db.connect_shared`,
    and `db.connect_corpus`.
    """
    out: dict[int, str] = {}
    for gid, oid, _, _ in _rows(conn, grp_ids):
        if oid:
            out[gid] = oid
    return out


def names_for(conn: sqlite3.Connection, grp_ids) -> dict[int, str]:
    """grp_id -> the name a source gave it, resolved or not. For saying WHICH
    card could not be read ("#20015 Ancient Den"), rather than a bare number."""
    return {gid: name for gid, _, name, _ in _rows(conn, grp_ids)}


def _rows(conn: sqlite3.Connection, grp_ids) -> list[tuple]:
    ids = sorted({int(g) for g in grp_ids if g is not None})
    out: list[tuple] = []
    try:
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            out += [tuple(r) for r in conn.execute(
                f"""SELECT grp_id, oracle_id, name, source FROM arena_card
                    WHERE grp_id IN ({','.join('?' * len(chunk))})""", chunk)]
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return []          # a corpus from before sql/016: nothing to name
        raise
    return out


def status(conn: sqlite3.Connection) -> dict | None:
    """Rows and unresolved rows per source, for `corpus status`. None before
    sql/016 has run."""
    try:
        rows = conn.execute(
            """SELECT source, COUNT(*), SUM(oracle_id IS NULL) FROM arena_card
               GROUP BY source""").fetchall()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return None
        raise
    by = {s: {"rows": n, "unresolved": u or 0} for s, n, u in rows}
    return {"rows": sum(v["rows"] for v in by.values()),
            "unresolved": sum(v["unresolved"] for v in by.values()),
            "by_source": by}


# ------------------------------------------------------------------ sources

def _live_playable(conn: sqlite3.Connection) -> set[str]:
    """oracle_ids a decklist may name: not a token or other non-card layout,
    not retired. A Scryfall `arena_id` pointing anywhere else is resolved by
    its name instead -- tokens carry arena ids too, under their creature's
    name, and the token trap (CLAUDE.md) is exactly that confusion."""
    live = names._retired_clause(conn)
    return {r[0] for r in conn.execute(
        f"SELECT oracle_id FROM card WHERE layout NOT IN ({names._NP_Q}){live}",
        names._NOT_PLAYABLE)}


def newest_dump(raw_dir: Path | None = None) -> Path | None:
    dumps = sorted((raw_dir or RAW_DIR).glob("default_cards-*.jsonl.gz"))
    return dumps[-1] if dumps else None


def scryfall_rows(path: Path) -> dict[int, tuple[str, str | None, str]]:
    """grp_id -> (name, oracle_id, layout) from a `default_cards` dump.

    Only lines that carry an `arena_id` are parsed (about one in six on the
    2026-10-08 dump: 21,374 of 118,601 printings were on Arena), which is
    what keeps a pass over the whole dump cheap."""
    out: dict[int, tuple[str, str | None, str]] = {}
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if '"arena_id"' not in line:
                continue
            line = line.strip().rstrip(",")
            if not line.startswith("{"):
                continue
            c = json.loads(line)
            if c.get("arena_id") is None:
                continue
            oid = c.get("oracle_id") or (c.get("card_faces") or [{}])[0].get("oracle_id")
            out[int(c["arena_id"])] = (c.get("name") or "", oid, c.get("layout") or "")
    return out


def seventeen_lands_rows(path: Path, set_codes=()) -> tuple[dict[int, str], set[int]]:
    """(grp_id -> name, ids left out) from 17lands' `cards.csv`
    (`id,expansion,name,...`). Left out: tokens and Arena's non-card objects
    (`_not_a_card`), returned so a row once held for one can be dropped.

    `set_codes` are the corpus's set codes, which is how `TOM1` reads as OM1's
    tokens although 17lands does not list OM1 itself."""
    with open(path, encoding="utf-8", newline="") as fh:
        rows = [(r.get("id") or "", r.get("expansion") or "", r.get("name") or "")
                for r in csv.DictReader(fh)]
    known = {e.strip().upper() for _, e, _ in rows} | {c.upper() for c in set_codes}
    out: dict[int, str] = {}
    left_out: set[int] = set()
    for gid, exp, name in rows:
        gid, exp, name = gid.strip(), exp.strip().upper(), name.strip()
        if not gid.isdigit() or not name:
            continue
        if _not_a_card(exp, name, known):
            left_out.add(int(gid))
        else:
            out[int(gid)] = name
    return out, left_out


# Arena's own objects that are not cards: event emblems ("Omniscience
# Emblem"), "Factory of Momir Vig", "Zombies!" -- 48 rows of 17lands' list on
# 2026-10-16, every one of them unresolvable and none a card a deck holds.
_NON_CARD_SETS = {"ARENASUP"}


def _not_a_card(expansion: str, name: str, known_sets: set[str]) -> bool:
    """A token, an Arena event object, or a placeholder (`[Face-Down Card]`).

    **The token trap again** (CLAUDE.md, *Card-name resolution*). 17lands lists
    tokens beside cards, 1,287 of its 26,907 rows on 2026-10-16, under the set
    code with a `T` in front (`TMH2`, `TAKR`), and nothing else marks them --
    the `types` column says "Creature - Goblin" either way. Admitted, 91 of
    them RESOLVED to real cards: Amonkhet's eternalize tokens are named
    "Adorned Pouncer" and "Angel of Sanctions", and an opponent's token would
    have read as the card. So a code is a token set when it is `T` plus a set
    17lands or the corpus knows. Measured safe: the eleven `T` codes that rule
    leaves alone (TDM, THB, THS, TSP, TOR, TMP, TLA, TLE, TMT, TMC, TDC) are
    all real sets."""
    if name.startswith("[") or expansion in _NON_CARD_SETS:
        return True
    return expansion.startswith("T") and expansion[1:] in known_sets


def arena_db_rows(path: Path) -> dict[int, str]:
    """grp_id -> English name from Arena's own card database (SQLite).

    `Cards.TitleId` joins `Localizations_enUS.LocId`; where a title has a
    `Formatted = 0` variant it is the clean one and wins (mtga-mcp's reading).
    Tokens are left out (1,313 of 27,136 rows on 2026-10-16) for the reason
    `_live_playable` gives. Opened `immutable`: nothing is written to it, and
    it is never copied -- the 260 MB file is the member's to delete."""
    con = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro&immutable=1", uri=True)
    try:
        rows = con.execute(
            """SELECT c.GrpId, l.Loc, c.ExpansionCode FROM Cards c
               JOIN Localizations_enUS l ON l.LocId = c.TitleId
               WHERE COALESCE(c.IsToken, 0) = 0 AND l.Loc IS NOT NULL AND l.Loc <> ''
               ORDER BY l.Formatted DESC""").fetchall()
    except sqlite3.DatabaseError as e:
        raise ValueError(f"{Path(path).name} is not Arena's card database ({e})") from e
    finally:
        con.close()
    out: dict[int, str] = {}
    for gid, loc, exp in rows:     # Formatted = 0 rows come last and win
        name = _MARKUP.sub("", loc).strip()
        if name and not _not_a_card((exp or "").upper(), name, set()):
            out[int(gid)] = name
    return out


def download_17lands(force: bool = False, raw_dir: Path | None = None) -> tuple[Path, str | None]:
    """Fetch `cards.csv` into data/raw, dated by its Last-Modified day like
    Scryfall's dumps. Returns (path, last_modified ISO)."""
    raw = raw_dir or RAW_DIR
    raw.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(SEVENTEEN_LANDS_URL, method="HEAD",
                                 headers={"User-Agent": "decksmith/0.1 (personal deck analysis tool)"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        lm = resp.headers.get("Last-Modified")
    when = parsedate_to_datetime(lm) if lm else None
    stamp = when.date().isoformat() if when else "undated"
    dest = raw / f"17lands-cards-{stamp}.csv"
    if dest.exists() and not force:
        print(f"  cached: {dest.name}")
    else:
        print(f"  downloading 17lands cards.csv (updated {stamp})...")
        tmp = dest.with_suffix(".part")
        get = urllib.request.Request(SEVENTEEN_LANDS_URL,
                                     headers={"User-Agent": "decksmith/0.1 (personal deck analysis tool)"})
        with urllib.request.urlopen(get, timeout=300) as resp, open(tmp, "wb") as fh:
            while chunk := resp.read(1 << 20):
                fh.write(chunk)
        tmp.rename(dest)
    for old in sorted(raw.glob("17lands-cards-*.csv"))[:-KEEP_CSV]:
        old.unlink()
    return dest, when.isoformat() if when else None


def newest_csv(raw_dir: Path | None = None) -> Path | None:
    got = sorted((raw_dir or RAW_DIR).glob("17lands-cards-*.csv"))
    return got[-1] if got else None


# ------------------------------------------------------------------ writing

def _resolver(conn: sqlite3.Connection):
    """(name -> oracle_id | None, the live playable set) for one run.

    An `A-` rebalance the corpus never held falls back to its original. The
    resolver already does that for the 216 it did hold (retired, sql/015);
    17lands lists 336 `A-` names and 53 of them were never in this corpus
    (2026-10-16). Arena reverted every rebalance on 2026-09-22, so an old
    log's `A-Luminarch Aspirant` is Luminarch Aspirant now, the same reading.
    """
    idx = names.index(conn)
    live = _live_playable(conn)

    def resolve(name: str) -> str | None:
        got = names.resolve_in(idx, name)
        orig = None if got else names.rebalance_original(name)
        return names.resolve_in(idx, orig) if orig else got
    return resolve, live


def _set_codes(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT DISTINCT set_code FROM printing")
            if r[0]}


def _held(conn: sqlite3.Connection) -> dict[int, tuple[str, str | None, str]]:
    return {r[0]: (r[1], r[2], r[3]) for r in conn.execute(
        "SELECT grp_id, name, oracle_id, source FROM arena_card")}


def _write(conn: sqlite3.Connection, rows: dict[int, tuple[str, str | None, str]]) -> None:
    """Replace the table with `rows` (grp_id -> (name, oracle_id, source)) in
    one transaction: a reader never sees it half-built."""
    with conn:
        conn.execute("DELETE FROM arena_card")
        conn.executemany(
            "INSERT INTO arena_card (grp_id, oracle_id, name, source) VALUES (?,?,?,?)",
            [(g, oid, name, src) for g, (name, oid, src) in sorted(rows.items())])


def _choose(cands: list[tuple[int, str, str | None, str]]) -> tuple[str, str | None, str]:
    """The row an id keeps, from (rank, name, oracle_id, source) candidates:
    the most trusted RESOLVED one, else the most trusted of all."""
    resolved = [c for c in cands if c[2]]
    _, name, oid, src = min(resolved or cands, key=lambda c: c[0])
    return name, oid, src


def refresh(conn: sqlite3.Connection, *, csv_path: Path | None = None,
            fetch: bool = True, dump_path: Path | None = None) -> dict:
    """Rebuild `arena_card` from Scryfall's newest dump and 17lands' list.

    `csv_path` / `dump_path` name the inputs directly (tests; a hand run).
    Otherwise the dump is the newest on disk -- `ingest printings` fetched it
    -- and the list is downloaded when `fetch`, else the newest on disk. A
    source with no input this run keeps the rows it already had: a refresh
    that cannot read an input leaves the table as it was, never emptier.

    Rows already held (arena-db uploads, and ids an upstream has since
    dropped) stay as candidates behind today's files, then everything
    unresolved is re-resolved. Idempotent.
    """
    dump = dump_path or newest_dump()
    down: dict[str, str] = {}
    if csv_path is None and fetch:
        try:
            csv_path = download_17lands()[0]
        except OSError as e:          # URLError, HTTPError and timeouts all are
            # No list this run: 17lands' rows stay as they are (`held`, at
            # their own rank), and Scryfall's are refreshed regardless.
            down["17lands"] = f"{type(e).__name__}: {e}"
    elif csv_path is None:
        csv_path = newest_csv()
    resolve, live = _resolver(conn)
    held = _held(conn)

    cands: dict[int, list[tuple[int, str, str | None, str]]] = {}
    read = {"scryfall": None, "17lands": None}
    if dump is not None:
        sf = scryfall_rows(Path(dump))
        read["scryfall"] = len(sf)
        for gid, (name, oid, layout) in sf.items():
            if layout in names._NOT_PLAYABLE:
                continue          # a token's id is not a card a deck holds
            oid = oid if oid in live else resolve(name)
            cands.setdefault(gid, []).append((0, name, oid, "scryfall"))
    left_out: set[int] = set()
    if csv_path is not None:
        sl, left_out = seventeen_lands_rows(Path(csv_path), _set_codes(conn))
        read["17lands"] = len(sl)
        for gid, name in sl.items():
            cands.setdefault(gid, []).append((1, name, resolve(name), "17lands"))
    for gid, (name, oid, src) in held.items():
        if gid in left_out and src != "scryfall":
            continue           # a token or event object, misread once: gone
        # Behind today's files. A source re-read this run supersedes its own
        # old rows; one not read (no dump, no list) keeps them at its rank.
        fresh = read.get(src) is not None
        rank = 3 if fresh else SOURCES.index(src)
        cands.setdefault(gid, []).append((rank, name, oid, src))

    rows = {gid: _choose(c) for gid, c in cands.items()}
    rows = {gid: _heal(r, resolve, live) for gid, r in rows.items()}
    _write(conn, rows)
    healed = sum(1 for g, (_, oid, _) in rows.items()
                 if oid and g in held and not held[g][1])
    out = status(conn) | {"read": read, "healed": healed, "down": down,
                          "csv": Path(csv_path).name if csv_path else None,
                          "dump": Path(dump).name if dump else None}
    return out


def _heal(row: tuple[str, str | None, str], resolve, live) -> tuple[str, str | None, str]:
    """A row's oracle_id as the corpus reads it NOW. A scryfall id that still
    points at a live playable card stands; anything else is its name, resolved
    again -- NULL becomes a card once the corpus learns it, and a card that
    retired repoints to what replaced it (`A-X` -> `X`)."""
    name, oid, src = row
    if src == "scryfall" and oid in live:
        return row
    return name, resolve(name) or (oid if oid in live else None), src


def reresolve(conn: sqlite3.Connection) -> dict:
    """Heal every row against the current corpus. Safe after any `ingest
    oracle`; `refresh` already ends with it."""
    resolve, live = _resolver(conn)
    held = _held(conn)
    rows = {g: _heal((n, o, s), resolve, live) for g, (n, o, s) in held.items()}
    healed = sum(1 for g, r in rows.items() if r[1] and not held[g][1])
    repointed = sum(1 for g, r in rows.items() if held[g][1] and r[1] != held[g][1])
    if healed or repointed:
        _write(conn, rows)
    return {"healed": healed, "repointed": repointed,
            "unresolved": sum(1 for r in rows.values() if not r[1])}


def ingest_db(conn: sqlite3.Connection, path: Path) -> dict:
    """Arena's own card database, reduced to rows for the ids the daily
    sources cannot name. Fills a gap or improves an unresolved row; never
    overrides a resolved scryfall or 17lands row. The file is not kept.

    On 2026-10-16 Arena's database held 25,823 non-token ids, and 6,022 had
    no Scryfall `arena_id`; 17lands then covered all but OM1's 193 and FDC's 5.
    """
    got = arena_db_rows(Path(path))
    resolve, live = _resolver(conn)
    held = _held(conn)
    rows = dict(held)
    added = improved = named = 0
    for gid, name in got.items():
        oid = resolve(name)
        have = held.get(gid)
        if have is None:
            rows[gid] = (name, oid, "arena-db")
            added += 1
        elif have[2] == "arena-db" or (not have[1] and oid):
            if (name, oid) != have[:2]:
                improved += have[2] != "arena-db"
                rows[gid] = (name, oid, "arena-db")
        else:
            named += 1
    _write(conn, rows)
    unread = sum(1 for g in got if not rows[g][1])
    return {"read": len(got), "added": added, "improved": improved,
            "already_named": named, "unresolved": unread,
            "rows": len(rows)}
