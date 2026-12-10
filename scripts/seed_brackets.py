#!/usr/bin/env python3
"""Seed Commander bracket definitions and their rules (WotC brackets beta).

The ONLY writer of `bracket` and `bracket_rule`: no migration and no ingest
fills them, so a fresh corpus detects every Commander deck against an empty
rule table until this runs.

It writes corpus tables and belongs to no member, so it opens the corpus as
`main`. It used `db.connect()` until 2026-12-10, which needs a member file:
run on a fresh install (where a corpus exists before any account) it refused
with "no users yet", and with two members it refused to guess between them.
Run it after the first `decksmith ingest`, which creates the tables.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db

REV = "brackets-beta-2025"

BRACKETS = [
    (1, "exhibition", "Exhibition", "Ultra-casual, theme-first; winning is secondary."),
    (2, "core",       "Core",       "Precon level. The default social baseline."),
    (3, "upgraded",   "Upgraded",   "Tuned above precon; a few Game Changers."),
    (4, "optimized",  "Optimized",  "High power, no restrictions beyond the ban list."),
    (5, "cedh",       "cEDH",       "Competitive, metagame-driven."),
]

# (bracket, rule, limit_kind, limit_value, note)
RULES = [
    (1, "game_changers",    "max_count", 0,    "0 allowed"),
    (1, "mass_land_denial", "forbidden", None, "Not allowed"),
    (1, "extra_turns",      "forbidden", None, "Not allowed"),
    (1, "two_card_combo",   "forbidden", None, "Not allowed"),
    (1, "tutors",           "discouraged", None, "Tutors should be sparse"),

    (2, "game_changers",    "max_count", 0,    "0 allowed"),
    (2, "mass_land_denial", "forbidden", None, "Not allowed"),
    (2, "extra_turns",      "discouraged", None,
        "Low quantities; not intended to be chained in succession"),
    (2, "two_card_combo",   "forbidden", None, "Not allowed"),
    (2, "tutors",           "discouraged", None, "Tutors should be sparse"),

    (3, "game_changers",    "max_count", 3,    "Up to 3 allowed"),
    (3, "mass_land_denial", "forbidden", None, "Not allowed"),
    (3, "extra_turns",      "discouraged", None,
        "Low quantities; not intended to be chained in succession"),
    (3, "two_card_combo",   "discouraged", None,
        "No two-card infinite combos that can happen cheaply/early"),
    (3, "tutors",           "discouraged", None, "Low quantities"),

    (4, "game_changers",    "allowed", None, "Unlimited"),
    (4, "mass_land_denial", "allowed", None, "Allowed"),
    (4, "extra_turns",      "allowed", None, "Allowed"),
    (4, "two_card_combo",   "allowed", None, "Allowed"),
    (4, "tutors",           "allowed", None, "No restrictions beyond the ban list"),

    (5, "game_changers",    "allowed", None, "Unlimited"),
    (5, "mass_land_denial", "allowed", None, "Allowed"),
    (5, "extra_turns",      "allowed", None, "Allowed"),
    (5, "two_card_combo",   "allowed", None, "Allowed"),
    (5, "tutors",           "allowed", None, "No restrictions beyond the ban list"),
]

conn = db.connect_corpus()
if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                    "AND name='bracket_rule'").fetchone():
    sys.exit(f"no bracket tables in {db.CORPUS_PATH} -- "
             "run `decksmith ingest oracle` first, which creates them")
conn.executemany("INSERT OR REPLACE INTO bracket (id,slug,name,description)"
                 " VALUES (?,?,?,?)", BRACKETS)
conn.executemany("INSERT OR REPLACE INTO bracket_rule"
                 " (bracket_id,rule,limit_kind,limit_value,note,source_rev)"
                 " VALUES (?,?,?,?,?,?)",
                 [(b, r, k, v, n, REV) for b, r, k, v, n in RULES])
conn.commit()
print(f"seeded {len(BRACKETS)} brackets, {len(RULES)} rules @ {REV}")
