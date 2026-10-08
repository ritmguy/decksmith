"""LLM role annotation.

Two paths, same prompt and schema:
  * sync  -- small runs (a deck's worth) for validation and iteration
  * batch -- whole-corpus runs via the Batches API, at 50% of standard price

Results land in `card_predicate` with source='llm:<model>' and their own
version, so they sit alongside the rule baseline rather than overwriting it.
That is what makes the two measurable against each other.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from typing import Iterable

from .db import ROOT
from .roles import SCHEMA, SYSTEM

MODEL = os.environ.get("DECKSMITH_MODEL", "claude-opus-5")

# The annotation scopes, widest useful first.
#
# "everything" wastes ~$7.45 annotating 1,194 lands (manafix scores those from
# produced_mana and oracle text -- it never needs roles) plus ~6,800 cards not
# legal in any format the engine supports. All the playable scopes converge on
# ~30,650 cards, so PLAYABLE is the default.
SCOPES = {
    "playable": """oracle_id IN (SELECT oracle_id FROM legality
          WHERE status='legal' AND format IN
            ('commander','modern','legacy','vintage','pauper','pioneer'))
        AND type_line NOT LIKE '%Land%'""",
    "commander": """oracle_id IN (SELECT oracle_id FROM legality
          WHERE format='commander' AND status='legal')
        AND type_line NOT LIKE '%Land%'""",
    "modern": """oracle_id IN (SELECT oracle_id FROM legality
          WHERE format='modern' AND status='legal')
        AND type_line NOT LIKE '%Land%'""",
    "precons": """oracle_id IN (SELECT dc.oracle_id FROM corpus.deck_card dc
          JOIN corpus.deck d ON d.id=dc.deck_id JOIN card cd USING(oracle_id)
          WHERE d.source='mtgjson_precon' AND cd.type_line NOT LIKE '%Land%')""",
    "decks": "oracle_id IN (SELECT oracle_id FROM deck_card UNION SELECT oracle_id FROM corpus.deck_card)",
    "everything": "1=1",
}
# Annotation runs are versioned so they sit ALONGSIDE each other rather than
# overwriting. `card_predicate`'s primary key is
# (oracle_id, predicate, role, version) -- so two runs sharing a version
# collide, and a paid API pass would silently destroy the baseline it is
# supposed to be measured against.
#
#   1  rule:v1        deterministic regex/DSL pass
#   2  llm:in-session hand pass, the comparison baseline
#   3+ llm:<model>    API runs
VERSION = int(os.environ.get("DECKSMITH_ANNOTATION_VERSION", "3"))
BASELINE_VERSION = 2
RULE_VERSION = 1


_VERSION_CACHE: dict[int, int] = {}


def active_version(conn: sqlite3.Connection) -> int:
    """Broadest annotation version present -- what consumers should read.

    Hardcoding 2 in every consumer would leave them reading the hand baseline
    forever after a real run lands at 3. But MAX(version) is wrong too: an
    `eval --run` also writes at 3+, and a 119-card eval set would then mask a
    complete baseline, which is exactly what happened -- budgets saw ~0%
    coverage and refused to compute against a finished 5,692-card hand pass.
    Rank by how many cards a version actually covers, newest wins a tie.
    """
    # CACHED, because this is called several times per deck by coverage(),
    # role_counts() and evaluate(), and the query is a GROUP BY with a
    # COUNT(DISTINCT) over every row of card_predicate -- 74ms each, ~35 times
    # on one Command Zone render. That was 2.6s of the page, and it read as
    # "Python is slow" rather than as one uncached helper.
    #
    # Keyed on the predicate row count, the same pattern `_BASELINE_CACHE` and
    # `_SUMMARY_CACHE` use: a run that writes annotations changes the count and
    # invalidates this, which is what the annotation tests rely on. The key
    # costs 2ms against the 74ms it guards.
    key = conn.execute("SELECT COUNT(*) FROM card_predicate").fetchone()[0]
    if key in _VERSION_CACHE:
        return _VERSION_CACHE[key]
    row = conn.execute(
        """SELECT version FROM card_predicate WHERE version >= ?
           GROUP BY version ORDER BY COUNT(DISTINCT oracle_id) DESC, version DESC
           LIMIT 1""", (BASELINE_VERSION,)).fetchone()
    _VERSION_CACHE[key] = row[0] if row else BASELINE_VERSION
    return _VERSION_CACHE[key]
CARDS_PER_REQUEST = 20
MAX_TOKENS = 4000
EFFORT = os.environ.get("DECKSMITH_EFFORT", "low")


def client():
    import anthropic
    return anthropic.Anthropic()


def card_block(i: int, row: sqlite3.Row) -> str:
    txt = (row["oracle_text"] or "").replace("\n", " / ")
    return (f"[{i}] {row['name']} | {row['mana_cost'] or '—'} | {row['type_line']}\n"
            f"    {txt or '(no rules text)'}")


def fetch_cards(conn: sqlite3.Connection, where: str,
                params: tuple = ()) -> list[dict]:
    """Cards for annotation, with double-faced text filled in.

    `card.oracle_text` is EMPTY for DFC, split, adventure and Room cards --
    3,212 of them in the corpus. Sending one blind asks the model to classify a
    name and a type line, and it correctly answers `[]`; the v5 eval spent four
    cards that way and scored the model down for all four. The faces are
    already in `card_face`, so render them rather than paying to annotate a
    blank. The 711 cards with no faces AND no text are genuinely textless
    (vanilla creatures, basic lands) and stay empty.

    Returns dicts, not `sqlite3.Row`, because the rendered text is not a column.
    Every consumer indexes by key, so the two are interchangeable here.
    """
    rows = [dict(r) for r in conn.execute(
        f"""SELECT oracle_id, name, mana_cost, type_line, oracle_text
            FROM card WHERE {where} ORDER BY name""", params).fetchall()]
    blank = [r["oracle_id"] for r in rows if not (r["oracle_text"] or "").strip()]
    if not blank:
        return rows
    faces: dict[str, list[str]] = {}
    for oid, nm, tx in conn.execute(
            "SELECT oracle_id, name, oracle_text FROM card_face WHERE oracle_id IN (%s)"
            " ORDER BY oracle_id, face_index" % ",".join("?" * len(blank)), tuple(blank)):
        if (tx or "").strip():
            faces.setdefault(oid, []).append(f"{nm}: {tx.strip()}")
    for r in rows:
        if r["oracle_id"] in faces:
            r["oracle_text"] = "  //  ".join(faces[r["oracle_id"]])
    return rows


def chunks(rows: list, n: int) -> Iterable[list]:
    for i in range(0, len(rows), n):
        yield rows[i:i + n]


def _params(batch: list[sqlite3.Row]) -> dict:
    body = "\n".join(card_block(i, r) for i, r in enumerate(batch))
    return {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "system": SYSTEM,
        # Effort was set to "low" on the reasoning that classification routes do
        # not repay high effort. That reasoning may be wrong HERE: this is not
        # label-matching, it needs careful reading of whose life, whose
        # permanents, and whether an effect actually wins. Configurable so the
        # question can be settled by measurement rather than argument.
        "output_config": {"effort": EFFORT,
                          "format": {"type": "json_schema", "schema": SCHEMA}},
        "messages": [{"role": "user", "content": f"Classify these cards:\n\n{body}"}],
    }


# A card legitimately classified as filling NO role writes no role rows, which
# would be indistinguishable from a card never seen. Every processed card
# therefore gets this marker, so coverage measures what was actually judged.
SEEN = "_annotated"


def _store(conn: sqlite3.Connection, batch: list[sqlite3.Row], parsed: dict) -> int:
    rows = []
    for entry in parsed.get("cards", []):
        idx = entry.get("index")
        if not isinstance(idx, int) or not 0 <= idx < len(batch):
            continue
        row = batch[idx]
        if row is None:            # placeholder for a card no longer in the corpus
            continue
        oid = row["oracle_id"]
        note = (entry.get("note") or "")[:200]
        rows.append((oid, SEEN, "meta", json.dumps({"note": note}), 1.0,
                     f"llm:{MODEL}", VERSION))
        for role in entry.get("roles", []):
            rows.append((oid, role, "is", json.dumps({"note": note}), 1.0,
                         f"llm:{MODEL}", VERSION))
    conn.executemany(
        """INSERT OR REPLACE INTO card_predicate
           (oracle_id, predicate, role, value, confidence, source, version)
           VALUES (?,?,?,?,?,?,?)""", rows)
    conn.commit()
    return sum(1 for r in rows if r[1] != SEEN)


# ------------------------------------------------------------------ sync

def annotate_sync(conn: sqlite3.Connection, rows: list[sqlite3.Row],
                  progress: bool = True) -> dict:
    c = client()
    stats = {"cards": 0, "predicates": 0, "failed": 0}
    for n, batch in enumerate(chunks(rows, CARDS_PER_REQUEST), 1):
        try:
            resp = c.messages.create(**_params(batch))
            text = next(b.text for b in resp.content if b.type == "text")
            stats["predicates"] += _store(conn, batch, json.loads(text))
            stats["cards"] += len(batch)
        except Exception as e:
            stats["failed"] += len(batch)
            print(f"\n  batch {n} failed: {type(e).__name__}: {e}")
        if progress:
            print(f"\r  {stats['cards']}/{len(rows)} cards, "
                  f"{stats['predicates']} predicates", end="", flush=True)
    if progress:
        print()
    return stats


# ------------------------------------------------------------------ batch

def _index_path(batch_id: str):
    from .scryfall import RAW_DIR
    return RAW_DIR / f"batch-{batch_id}.json"


def submit_batch(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> str:
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request

    reqs, index = [], {}
    for n, batch in enumerate(chunks(rows, CARDS_PER_REQUEST)):
        cid = f"cards-{n:05d}"
        index[cid] = [r["oracle_id"] for r in batch]
        reqs.append(Request(custom_id=cid,
                            params=MessageCreateParamsNonStreaming(**_params(batch))))
    b = client().messages.batches.create(requests=reqs)
    # The custom_id -> oracle_id mapping must survive until results are read,
    # and it is written AFTER the batch exists -- a relative path that missed
    # because of the caller's CWD would strand a paid batch with no way to map
    # results back to cards. Anchor it to the project root.
    path = _index_path(b.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as fh:
        json.dump({"model": MODEL, "index": index}, fh)
    return b.id


def collect_batch(conn: sqlite3.Connection, batch_id: str, wait: bool = True) -> dict:
    c = client()
    while wait:
        b = c.messages.batches.retrieve(batch_id)
        if b.processing_status == "ended":
            break
        print(f"\r  {b.processing_status}: {b.request_counts.processing} processing",
              end="", flush=True)
        time.sleep(30)
    print()
    index = json.load(open(_index_path(batch_id)))["index"]
    byid = {r["oracle_id"]: r for r in conn.execute(
        "SELECT oracle_id, name, mana_cost, type_line, oracle_text FROM card")}
    stats = {"predicates": 0, "errored": 0}
    for result in c.messages.batches.results(batch_id):
        if result.result.type != "succeeded":
            stats["errored"] += 1
            continue
        msg = result.result.message
        text = next((b.text for b in msg.content if b.type == "text"), None)
        if not text:
            stats["errored"] += 1
            continue
        # NEVER filter this list. The model answers by INDEX within the request,
        # so dropping a missing card shifts every later index and assigns roles
        # to the wrong cards -- silently. Length and order must match exactly
        # what was sent; missing entries become None and are skipped by _store.
        # This is live risk, not theory: re-ingesting the corpus between submit
        # and collect can remove an oracle_id.
        batch = [byid.get(o) for o in index[result.custom_id]]
        stats["predicates"] += _store(conn, batch, json.loads(text))
    return stats


# ------------------------------------------------------------------ costing

PRICES = {  # USD per 1M tokens, standard (batch is 50%)
    "claude-opus-5":   (5.00, 25.00),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-haiku-4-5": (1.00, 5.00),
}


def estimate(rows: list, model: str = MODEL, batch: bool = True) -> dict:
    reqs = -(-len(rows) // CARDS_PER_REQUEST)
    sys_tok = len(SYSTEM) // 4
    tin = reqs * (sys_tok + CARDS_PER_REQUEST * 120)
    tout = reqs * CARDS_PER_REQUEST * 45
    pin, pout = PRICES.get(model, PRICES["claude-opus-5"])
    mult = 0.5 if batch else 1.0
    return {"requests": reqs, "in_tokens": tin, "out_tokens": tout,
            "usd": round((tin/1e6*pin + tout/1e6*pout) * mult, 2)}


# ------------------------------------------------------- session batching

# ------------------------------------------------------- backup and restore

def export_annotations(conn: sqlite3.Connection, path, versions=None) -> dict:
    """Write `card_predicate` to a JSON file.

    **The corpus is NOT disposable, and the README used to say it was.** Every
    other table in it can be rebuilt by `decksmith ingest`; these rows cannot.
    v2 is 13,648 rows of hand annotation done conversationally, and v15 is a
    $33 batch run. Deleting corpus.sqlite on the strength of "it is rebuildable"
    would destroy both, and nothing in the schema says otherwise.
    """
    import gzip
    where, params = "1=1", []
    if versions:
        where = "version IN (%s)" % ",".join("?" * len(versions))
        params = list(versions)
    rows = [tuple(r) for r in conn.execute(
        f"""SELECT oracle_id, predicate, role, value, confidence, source, version
            FROM card_predicate WHERE {where}""", params)]
    path = str(path)
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "wt") as fh:
        json.dump({"rows": rows, "n": len(rows)}, fh)
    return {"rows": len(rows), "path": path,
            "versions": sorted({r[6] for r in rows})}


def import_annotations(conn: sqlite3.Connection, path) -> dict:
    """Restore from an export. Existing rows with the same key are replaced."""
    import gzip
    path = str(path)
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt") as fh:
        payload = json.load(fh)
    rows = [tuple(r) for r in payload["rows"]]
    conn.executemany(
        """INSERT OR REPLACE INTO card_predicate
           (oracle_id, predicate, role, value, confidence, source, version)
           VALUES (?,?,?,?,?,?,?)""", rows)
    conn.commit()
    return {"rows": len(rows)}


def next_batch(conn: sqlite3.Connection, n: int, scope: str = "precons") -> list[dict]:
    """Next `n` unannotated cards, as a self-describing work unit.

    Each entry carries its oracle_id. The in-session flow once matched
    annotations back by list POSITION, and a single card appearing in two
    scopes silently shifted every entry after it. Identity travels with the
    work now, so a batch can be written in one session and loaded in another.
    """
    where = {
        "precons": """oracle_id IN (SELECT dc.oracle_id FROM corpus.deck_card dc
            JOIN corpus.deck d ON d.id=dc.deck_id JOIN card cd USING(oracle_id)
            WHERE d.source='mtgjson_precon' AND cd.type_line NOT LIKE '%Land%')""",
        "decks": "oracle_id IN (SELECT oracle_id FROM deck_card UNION SELECT oracle_id FROM corpus.deck_card)",
        "corpus": "1=1",
    }[scope]
    rows = conn.execute(f"""
        SELECT oracle_id, name, mana_cost, type_line, oracle_text FROM card
        WHERE {where}
          AND oracle_id NOT IN (SELECT oracle_id FROM card_predicate
                                WHERE version=? AND predicate=?)
        ORDER BY name LIMIT ?""", (VERSION, SEEN, n)).fetchall()
    return [{"oracle_id": r["oracle_id"], "name": r["name"],
             "cost": r["mana_cost"], "type": r["type_line"],
             "text": (r["oracle_text"] or "").replace("\n", " / ")} for r in rows]


def load_annotations(conn: sqlite3.Connection, payload: dict) -> dict:
    """Load {"cards":[{"oracle_id","roles","note"}]} written in any session."""
    now_model = payload.get("model", MODEL)
    rows, unknown = [], 0
    known = {r[0] for r in conn.execute("SELECT oracle_id FROM card")}
    for e in payload.get("cards", []):
        oid = e.get("oracle_id")
        if oid not in known:
            unknown += 1
            continue
        note = json.dumps({"note": (e.get("note") or "")[:200]})
        rows.append((oid, SEEN, "meta", note, 1.0, f"llm:{now_model}", VERSION))
        for role in e.get("roles", []):
            rows.append((oid, role, "is", note, 1.0, f"llm:{now_model}", VERSION))
    conn.executemany(
        """INSERT OR REPLACE INTO card_predicate
           (oracle_id, predicate, role, value, confidence, source, version)
           VALUES (?,?,?,?,?,?,?)""", rows)
    conn.commit()
    return {"cards": sum(1 for r in rows if r[1] == SEEN),
            "predicates": sum(1 for r in rows if r[1] != SEEN), "unknown": unknown}


def progress(conn: sqlite3.Connection, scope: str = "precons") -> dict:
    where = {
        "precons": """oracle_id IN (SELECT dc.oracle_id FROM corpus.deck_card dc
            JOIN corpus.deck d ON d.id=dc.deck_id JOIN card cd USING(oracle_id)
            WHERE d.source='mtgjson_precon' AND cd.type_line NOT LIKE '%Land%')""",
        "decks": "oracle_id IN (SELECT oracle_id FROM deck_card UNION SELECT oracle_id FROM corpus.deck_card)",
        "corpus": "1=1",
    }[scope]
    total = conn.execute(f"SELECT COUNT(*) FROM card WHERE {where}").fetchone()[0]
    done = conn.execute(f"""SELECT COUNT(*) FROM card WHERE {where}
        AND oracle_id IN (SELECT oracle_id FROM card_predicate
                          WHERE version=? AND predicate=?)""",
        (VERSION, SEEN)).fetchone()[0]
    return {"scope": scope, "done": done, "total": total,
            "remaining": total - done, "pct": done / total if total else 0}
