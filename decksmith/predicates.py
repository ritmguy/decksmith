"""Rule-based predicate extraction (v1).

Deliberately built BEFORE the LLM annotation pass so there is a cheap,
deterministic baseline to measure the model's annotations against.
Precision over recall: a regex that fires on ambiguity is worse than a miss,
because a false 'mass_land_denial' misclassifies a whole deck's bracket.

Scope v1 = exactly what Commander bracket detection needs.
"""
from __future__ import annotations

import json
import re
import sqlite3
import urllib.request
from . import db
from .scryfall import RAW_DIR, _request

VERSION = 1
SOURCE = "rule:v1"


def full_text(oracle_text: str | None, faces: list[str]) -> str:
    """Oracle text plus every face -- MDFC/split text lives on faces."""
    return "\n".join(t for t in ([oracle_text] + faces) if t).lower()


# Tutors are classified by PARSING the search clause rather than stacking
# regexes -- "an artifact or enchantment card" and "a Goblin card" both break
# naive single-type patterns. Creature types come from Scryfall's catalog.
SEARCH_RE = re.compile(
    r"search(?:es)? (?:your|their|that player's) library for ([^.;]{0,90})")

SUPERTYPES = ("artifact", "creature", "enchantment", "instant", "sorcery",
              "planeswalker", "battle", "equipment", "aura", "legendary",
              "vehicle", "saga")
LAND_WORDS = ("land", "forest", "island", "mountain", "plains", "swamp",
              "gate", "desert", "cave", "sphere")
# Under DECKSMITH_RAW like every other raw file, not beside the source. This
# was `<repo>/data/raw/catalog`, which in the image is `/app/data/raw/catalog`
# -- absent; the catalog is on the data mount at `/data/raw/catalog`. Nothing
# ran this pass in a container until it joined the daily `ingest oracle`
# (2026-11-20), and run there it would have read no creature types and
# dropped every tribal tutor: 81 `tutor_typed` rows, measured on the live
# corpus ("search for a Goblin card" is typed only through this list).
_CATALOG = RAW_DIR / "catalog"
_TYPES_URL = "https://api.scryfall.com/catalog/creature-types"


def _creature_types() -> set[str]:
    try:
        data = json.loads((_CATALOG / "creature-types.json").read_text())
        return {t.lower() for t in data["data"]}
    except (OSError, KeyError, ValueError):
        return set()


CREATURE_TYPES = _creature_types()


def refresh_creature_types() -> str:
    """Fetch Scryfall's creature types; returns one line saying what happened.

    The file was fetched by hand once (2026-08-31) and no command made it, so a
    fresh clone had none: `annotate_corpus` refused on every install, and with
    no rule rows no extra turn, mass land denial or tutor ever counted toward a
    bracket. It read as a tidy deck, not as an error (found 2026-12-16, by the
    first scripted install). The hand copy had aged as well, 350 types against
    Scryfall's 377.

    A failed fetch keeps the list on disk, and so does one that came back more
    than a tenth shorter: a truncated answer would drop tribal tutors, which is
    what the refusal in `annotate_corpus` exists to prevent. With no list at
    all that refusal still stands."""
    global CREATURE_TYPES
    path = _CATALOG / "creature-types.json"
    have = len(CREATURE_TYPES)
    try:
        with urllib.request.urlopen(_request(_TYPES_URL), timeout=60) as r:
            raw = r.read()
        got = len(json.loads(raw)["data"])
        if not got or got < 0.9 * have:
            return f"creature types: Scryfall sent {got}, kept the {have} on disk"
        _CATALOG.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        part.write_bytes(raw)
        part.replace(path)
    except (OSError, KeyError, TypeError, ValueError) as e:
        return f"creature types: not refreshed ({e}), kept the {have} on disk"
    CREATURE_TYPES = _creature_types()
    return f"creature types: {len(CREATURE_TYPES)}"


def classify_search(phrase: str) -> str | None:
    """Classify a 'search your library for X' clause into a tutor kind.

    Lowercases defensively: extract() passes pre-lowered text, but callers and
    tests may not, and the creature-type list is lowercase.
    """
    p = phrase.strip().lower()
    has_land = any(re.search(rf"\b{w}s?\b", p) for w in LAND_WORDS)
    has_super = any(re.search(rf"\b{t}\b", p) for t in SUPERTYPES)
    has_tribe = any(re.search(rf"\b{t}s?\b", p) for t in CREATURE_TYPES)

    # Land-only search is ramp/fixing, not a bracket-relevant tutor.
    if has_land and not has_super and not has_tribe:
        return "tutor_land"
    if re.match(r"^(a|an|any|up to \w+|two|three|\d+)\s+cards?\b", p):
        return "tutor_broad"          # no type constraint at all
    if has_tribe or has_super:
        return "tutor_typed"
    return None


# Each rule: predicate -> (role, [patterns], [exclusion patterns])
RULES: dict[str, tuple[str, list[str], list[str]]] = {
    # --- extra turns ------------------------------------------------------
    # The count matters: `an` alone missed the two cards that give MORE than
    # one turn -- Time Stretch ("takes two extra turns") and Teferi, Master of
    # Time ("-10: Take two extra turns"). `extra_turns` is a bracket rule,
    # forbidden at 1 and discouraged at 2-3, and audit.py reads THIS pass with
    # no version filter, so the worst offender in the category was the one
    # bracket detection could not see. Anchoring on `take` is what keeps
    # Medomai the Ageless ("can't attack during extra turns") and the denial
    # effects ("would begin an extra turn") out: 3 corpus cards say "extra
    # turns" and only 2 of them grant any.
    "extra_turn": ("produces", [
        r"takes? (an|two|three|four|five|\d+) extra turns?",
    ], []),

    # --- mass land denial -------------------------------------------------
    # Precision matters most here; spot land destruction must NOT match.
    "mass_land_denial": ("is", [
        r"destroy all lands",
        r"destroy all nonbasic lands",
        r"each player sacrifices? (a|an|two|three|\d+|all) land",
        r"sacrifices? all lands",
        r"lands don't untap",
        r"lands your opponents control don't untap",
        r"players can't play lands",
        r"can't untap more than (one|two|three|\d+) land",
    ], []),

    # --- soft lock adjacent (informational, not a bracket rule) ----------
    "stax_tax": ("is", [
        r"cost \{?\d?\}? more to cast",
        r"don't untap during (their|your) untap step",
    ], []),
}

COMPILED = {
    k: (role, [re.compile(p) for p in pats], [re.compile(x) for x in excl])
    for k, (role, pats, excl) in RULES.items()
}


def extract(text: str) -> list[tuple[str, str]]:
    """Return [(predicate, role)] matched in the given full card text."""
    out = []
    for pred, (role, pats, excl) in COMPILED.items():
        if any(p.search(text) for p in pats):
            out.append((pred, role))
    kinds = {k for m in SEARCH_RE.finditer(text)
             if (k := classify_search(m.group(1)))}
    out.extend((k, "is") for k in sorted(kinds))
    return out


class Refused(RuntimeError):
    """The pass would run degraded, so it did not run. Nothing changed."""


def annotate_corpus(conn: sqlite3.Connection) -> dict[str, int]:
    """Run v1 rules over every card, replacing prior v1 annotations.

    Daily, from `ingest oracle` (2026-11-20). Before that nothing called it:
    the 34 rows the rules give cards first printed since 2026-09-12 were
    missing, H.M.S. Bounty's extra turns among them, which bracket detection
    reads from here (`audit.deck_stats`).

    Refuses without the creature-type catalog rather than writing a smaller
    answer: the DELETE below would take every tribal tutor with it (81 rows
    on 2026-11-20), and a missing tutor reads as a cleaner deck.
    """
    if not CREATURE_TYPES:
        raise Refused(f"no creature types at {_CATALOG / 'creature-types.json'}: "
                      "every tribal tutor would be dropped, so nothing was changed")
    faces: dict[str, list[str]] = {}
    for oid, txt in conn.execute(
            "SELECT oracle_id, oracle_text FROM card_face WHERE oracle_text IS NOT NULL"):
        faces.setdefault(oid, []).append(txt)

    conn.execute("DELETE FROM card_predicate WHERE version=? AND source=?",
                 (VERSION, SOURCE))

    rows, counts = [], {}
    for oid, otext in conn.execute("SELECT oracle_id, oracle_text FROM card"):
        text = full_text(otext, faces.get(oid, []))
        if not text:
            continue
        for pred, role in extract(text):
            rows.append((oid, pred, role, None, 1.0, SOURCE, VERSION))
            counts[pred] = counts.get(pred, 0) + 1

    conn.executemany(
        "INSERT OR REPLACE INTO card_predicate"
        " (oracle_id, predicate, role, value, confidence, source, version)"
        " VALUES (?,?,?,?,?,?,?)", rows)
    conn.commit()
    # DELETE-then-INSERT: a rule change that swaps one card for another leaves
    # the row count identical while every baseline built on it moves.
    db.touch_corpus()
    return counts
