"""Scryfall bulk-data download and ingest.

Uses the bulk endpoints rather than per-card API calls, per Scryfall's
API guidelines. Dumps are gzipped JSONL (one card object per line), so
ingest streams line-by-line and memory stays flat regardless of dump size.
"""
from __future__ import annotations

import gzip
import json
import os
import sqlite3
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = Path(os.environ.get("DECKSMITH_RAW", ROOT / "data" / "raw"))
BULK_INDEX = "https://api.scryfall.com/bulk-data"

# Scryfall asks for a descriptive User-Agent and an explicit Accept header.
HEADERS = {
    "User-Agent": "decksmith/0.1 (personal deck analysis tool; contact via github)",
    "Accept": "application/json",
}

BATCH = 2000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _request(url: str) -> urllib.request.Request:
    return urllib.request.Request(url, headers=HEADERS)


def bulk_index() -> dict[str, dict]:
    """Return the bulk-data catalogue keyed by type."""
    with urllib.request.urlopen(_request(BULK_INDEX), timeout=60) as resp:
        payload = json.load(resp)
    return {item["type"]: item for item in payload["data"]}


def download(bulk_type: str, force: bool = False) -> tuple[Path, str]:
    """Download a bulk dump to data/raw. Returns (path, scryfall_updated_at)."""
    entry = bulk_index()[bulk_type]
    updated_at = entry["updated_at"]
    stamp = updated_at[:10]
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    dest = RAW_DIR / f"{bulk_type}-{stamp}.jsonl.gz"

    if dest.exists() and not force:
        print(f"  cached: {dest.name} ({dest.stat().st_size / 1e6:.0f} MB)")
        return dest, updated_at

    size_mb = (entry.get("compressed_size") or 0) / 1e6
    print(f"  downloading {bulk_type} ({size_mb:.0f} MB, updated {stamp})...")
    tmp = dest.with_suffix(".part")
    url = entry["jsonl_download_uri"]
    with urllib.request.urlopen(_request(url), timeout=600) as resp:
        with open(tmp, "wb") as fh:
            done = 0
            while chunk := resp.read(1 << 20):
                fh.write(chunk)
                done += len(chunk)
                print(f"\r    {done / 1e6:7.0f} MB", end="", flush=True)
    print()
    tmp.rename(dest)
    return dest, updated_at


def _iter_cards(path: Path):
    """Yield card objects from a gzipped JSONL dump, one line at a time."""
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)


# ------------------------------------------------------------------ oracle

CARD_UPSERT = """
INSERT INTO card (
    oracle_id, name, mana_cost, mana_value, type_line, oracle_text,
    power, toughness, loyalty, defense, colors, color_identity, color_count,
    produced_mana, keywords, layout, is_reserved, is_game_changer,
    edhrec_rank, penny_rank, scryfall_uri, ingested_at
) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
ON CONFLICT(oracle_id) DO UPDATE SET
    name=excluded.name, mana_cost=excluded.mana_cost,
    mana_value=excluded.mana_value, type_line=excluded.type_line,
    oracle_text=excluded.oracle_text, power=excluded.power,
    toughness=excluded.toughness, loyalty=excluded.loyalty,
    defense=excluded.defense, colors=excluded.colors,
    color_identity=excluded.color_identity, color_count=excluded.color_count,
    produced_mana=excluded.produced_mana, keywords=excluded.keywords,
    layout=excluded.layout, is_reserved=excluded.is_reserved,
    is_game_changer=excluded.is_game_changer, edhrec_rank=excluded.edhrec_rank,
    penny_rank=excluded.penny_rank, scryfall_uri=excluded.scryfall_uri,
    ingested_at=excluded.ingested_at, retired_at=NULL
"""
# NB: upsert, not INSERT OR REPLACE -- replace would delete+insert and
# cascade-destroy card_predicate annotations.


def _card_row(c: dict, now: str) -> tuple:
    ci = c.get("color_identity") or []
    return (
        c["oracle_id"], c.get("name"), c.get("mana_cost"), c.get("cmc"),
        c.get("type_line"), c.get("oracle_text"), c.get("power"),
        c.get("toughness"), c.get("loyalty"), c.get("defense"),
        json.dumps(c.get("colors") or []), json.dumps(ci), len(ci),
        json.dumps(c.get("produced_mana") or []),
        json.dumps(c.get("keywords") or []), c.get("layout"),
        int(bool(c.get("reserved"))), int(bool(c.get("game_changer"))),
        c.get("edhrec_rank"), c.get("penny_rank"), c.get("scryfall_uri"), now,
    )


def ingest_oracle(conn: sqlite3.Connection, path: Path) -> int:
    now = _now()
    cards: list[tuple] = []
    faces: list[tuple] = []
    legal: list[tuple] = []
    total = skipped = 0

    def flush():
        conn.executemany(CARD_UPSERT, cards)
        oids = [(r[0],) for r in cards]
        conn.executemany("DELETE FROM card_face WHERE oracle_id=?", oids)
        conn.executemany("DELETE FROM legality WHERE oracle_id=?", oids)
        conn.executemany(
            "INSERT INTO card_face (oracle_id, face_index, name, mana_cost,"
            " type_line, oracle_text, power, toughness, loyalty, colors)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)", faces)
        conn.executemany(
            "INSERT INTO legality (oracle_id, format, status) VALUES (?,?,?)",
            legal)
        conn.commit()
        cards.clear(); faces.clear(); legal.clear()

    for c in _iter_cards(path):
        oid = c.get("oracle_id")
        if not oid:
            skipped += 1          # reversible/art-series rows carry no oracle_id
            continue
        cards.append(_card_row(c, now))
        for i, f in enumerate(c.get("card_faces") or []):
            faces.append((
                oid, i, f.get("name"), f.get("mana_cost"), f.get("type_line"),
                f.get("oracle_text"), f.get("power"), f.get("toughness"),
                f.get("loyalty"), json.dumps(f.get("colors") or []),
            ))
        for fmt, status in (c.get("legalities") or {}).items():
            legal.append((oid, fmt, status))
        total += 1
        if len(cards) >= BATCH:
            flush()
            print(f"\r    {total:,} cards", end="", flush=True)
    if cards:
        flush()
    print(f"\r    {total:,} cards ({skipped} skipped, no oracle_id)")
    gone = retire(conn, now, total)
    if gone is None:
        print("    retirement skipped: this dump is too small to be the whole corpus")
    elif gone:
        print(f"    {len(gone):,} cards retired (no longer on Scryfall), e.g. "
              + ", ".join(gone[:5]))
    return total


# A dump this much smaller than the corpus is not the whole of Scryfall -- a
# fixture, a truncated download -- and retiring everything it lacks would
# strip the legality from most of the corpus. Scryfall's oracle dump was
# 38,708 cards on 2026-10-08; the 2026-09-22 removal was 216 of them (0.6%).
RETIRE_FLOOR = 0.9


def retire(conn: sqlite3.Connection, run_at: str, seen: int) -> list[str] | None:
    """Retire every card this oracle run did not see; return their names.

    Every card the run saw was stamped `ingested_at = run_at` by the upsert,
    so "not in the dump" is exactly `ingested_at < run_at`. A retired card
    keeps its row (old decklists still name it, and `meta_deck_card` keeps raw
    names on purpose) but loses its legality, so no format offers it, and it
    leaves the name index, so its name resolves to whatever replaced it.

    In the same transaction as the run that refreshed legality, on purpose:
    the run that marked the original Cauldron Familiar Historic-legal is the
    run that retires `A-Cauldron Familiar`, so there is never a moment when
    both are legal. None, and nothing touched, when `seen` is under
    RETIRE_FLOOR of the live corpus.
    """
    live = conn.execute(
        "SELECT COUNT(*) FROM card WHERE retired_at IS NULL").fetchone()[0]
    if live and seen < RETIRE_FLOOR * live:
        return None
    rows = conn.execute(
        """SELECT oracle_id, name FROM card
           WHERE retired_at IS NULL AND ingested_at < ? ORDER BY name""",
        (run_at,)).fetchall()
    if rows:
        ids = [(r[0],) for r in rows]
        conn.executemany("UPDATE card SET retired_at=? WHERE oracle_id=?",
                         [(run_at, r[0]) for r in rows])
        conn.executemany("DELETE FROM legality WHERE oracle_id=?", ids)
        conn.commit()
    return [r[1] for r in rows]


# ---------------------------------------------------------------- printings

def _printed_name(c: dict) -> str | None:
    """The name this printing carries, when it differs from the oracle name.

    A double-faced card has NO top-level `printed_name`; Scryfall puts one on
    each face. Joined here with " // " exactly as Scryfall joins face names, so
    the alias has the same shape as the real name and the index's existing
    front/back splitting applies to it unchanged.
    """
    top = c.get("printed_name")
    if top:
        return top if top != c.get("name") else None
    faces = c.get("card_faces") or []
    printed = [f.get("printed_name") or f.get("name") or "" for f in faces]
    if not any(f.get("printed_name") for f in faces):
        return None
    joined = " // ".join(printed)
    return joined if joined != c.get("name") else None


PRINT_UPSERT = """
INSERT INTO printing (
    scryfall_id, oracle_id, set_code, set_name, collector_number, rarity,
    released_at, lang, is_promo, is_reprint, is_variation, finishes,
    image_normal, price_usd, price_usd_foil, price_eur, price_tix, printed_name,
    games
) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
ON CONFLICT(scryfall_id) DO UPDATE SET
    oracle_id=excluded.oracle_id, set_code=excluded.set_code,
    set_name=excluded.set_name, collector_number=excluded.collector_number,
    rarity=excluded.rarity, released_at=excluded.released_at,
    lang=excluded.lang, is_promo=excluded.is_promo,
    is_reprint=excluded.is_reprint, is_variation=excluded.is_variation,
    finishes=excluded.finishes, image_normal=excluded.image_normal,
    price_usd=excluded.price_usd, price_usd_foil=excluded.price_usd_foil,
    price_eur=excluded.price_eur, price_tix=excluded.price_tix,
    printed_name=excluded.printed_name, games=excluded.games
"""
# `games` needs migration 014 (`cli._ingest` applies migrations before any
# ingest). It is Scryfall's array as JSON, e.g. ["arena","mtgo","paper"]: which
# printing exists on Arena is how `wildcards` finds the rarity Arena charges.


def _num(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def ingest_printings(conn: sqlite3.Connection, path: Path) -> int:
    known = {r[0] for r in conn.execute("SELECT oracle_id FROM card")}
    rows: list[tuple] = []
    total = orphan = 0

    for c in _iter_cards(path):
        oid = c.get("oracle_id")
        if oid not in known:
            # tokens, art series, and faces-only rows have no oracle entry
            orphan += 1
            continue
        img = (c.get("image_uris") or {}).get("normal")
        if not img and c.get("card_faces"):
            img = (c["card_faces"][0].get("image_uris") or {}).get("normal")
        p = c.get("prices") or {}
        rows.append((
            c["id"], oid, c.get("set"), c.get("set_name"),
            c.get("collector_number"), c.get("rarity"), c.get("released_at"),
            c.get("lang"), int(bool(c.get("promo"))), int(bool(c.get("reprint"))),
            int(bool(c.get("variation"))), json.dumps(c.get("finishes") or []),
            img, _num(p.get("usd")), _num(p.get("usd_foil")),
            _num(p.get("eur")), _num(p.get("tix")),
            # Only when it DIFFERS from the oracle name. Storing it always
            # would double the alias index with rows that resolve to
            # themselves, and hide how rare (and how load-bearing) this is.
            _printed_name(c),
            # NULL when Scryfall sent no array, so "not on record" never reads
            # as "on no platform". In the 2026-10-08 dump 21,374 of 118,601
            # printings were on Arena, 3,465 of them on Arena alone.
            json.dumps(c["games"]) if c.get("games") is not None else None,
        ))
        total += 1
        if len(rows) >= BATCH:
            conn.executemany(PRINT_UPSERT, rows)
            conn.commit()
            rows.clear()
            print(f"\r    {total:,} printings", end="", flush=True)
    if rows:
        conn.executemany(PRINT_UPSERT, rows)
        conn.commit()
    print(f"\r    {total:,} printings ({orphan} non-card rows skipped)")
    return total


def log(conn, source, bulk_type, updated_at, count, started, status="ok"):
    conn.execute(
        "INSERT INTO ingest_log (source, bulk_type, updated_at, row_count,"
        " started_at, finished_at, status) VALUES (?,?,?,?,?,?,?)",
        (source, bulk_type, updated_at, count, started, _now(), status))
    conn.commit()
