"""The scanner's name resolution, measured against 150 real OCR reads.

`fixtures/scanner_bench.json` is the whole point of this file. It holds the raw
string tesseract actually produced for 30 cards from each of five frame eras,
photographed through the shipping preprocessing, with the truth beside it. A
hand-written case would assert what the author already believed; this fixture
is what caught the one wrong accept the resolver ever made -- a mangled
*Whirlpool Warrior* matching the card *Warrior* at 0.139, under threshold and
so silently wrong.

**Zero wrong answers is the contract**, not a high acceptance rate. Old frames
accept about 40% and that is a known, measured limit of contrast and typography
(re-running at 745x1040 instead of 488x680 moved 1993 by one card and made 1997
worse); every one of those failures refuses rather than guessing.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db, scanner

BENCH = json.loads((Path(__file__).parent / "fixtures" / "scanner_bench.json")
                   .read_text())


@pytest.fixture(scope="module")
def conn():
    return db.connect()


@pytest.fixture(scope="module")
def bench(conn):
    """Every fixture row resolved once; the assertions read this."""
    out = []
    for r in BENCH:
        hits = scanner.resolve_name(conn, r["raw"])
        top = hits[0] if hits else None
        out.append({**r, "hits": hits, "top": top,
                    "accepted": bool(top) and top[0] <= scanner.SCAN_MAX_SCORE})
    return out


def test_bench_has_five_eras():
    """30 cards per frame. A shrunken fixture would pass every count below."""
    assert len(BENCH) == 150
    frames = {}
    for r in BENCH:
        frames[r["frame"]] = frames.get(r["frame"], 0) + 1
    assert frames == {"1993": 30, "1997": 30, "2003": 30, "2015": 30,
                      "future": 30}


def test_no_wrong_answers(bench):
    """The contract. Not one accepted read names the wrong card."""
    wrong = [(r["raw"], r["top"][2], r["name"])
             for r in bench if r["accepted"] and r["top"][2] != r["name"]]
    assert wrong == []


def test_acceptance_holds(bench):
    """111 of 150, all correct. Asserted exactly: a change to the scoring that
    accepts MORE is as much a regression to look at as one that accepts fewer,
    because the reason 39 are refused is that they are unreadable."""
    accepted = [r for r in bench if r["accepted"]]
    assert len(accepted) == 111
    assert sum(r["top"][2] == r["name"] for r in accepted) == 111


def test_modern_frames_are_solved(bench):
    """2015 and later is the case a constructed deck is made of, and it is
    done: 27/30 and 30/30. Old frames are not held to this."""
    per = {}
    for r in bench:
        per.setdefault(r["frame"], []).append(r["accepted"])
    assert sum(per["2015"]) >= 27
    assert sum(per["future"]) == 30


def test_the_wrong_accept_stays_fixed(conn):
    """'AN Ripool Warrior, BR Ye' is *Whirlpool Warrior* read badly.

    It once resolved to the card *Warrior* at 0.294 -- a short real name hiding
    inside a long mangled read, under threshold. Two independent things now
    stop it: PARTIAL_PENALTY charged against the FULL query rather than a
    trimmed variant, and the token exclusion, since *Warrior* is a token."""
    hits = scanner.resolve_name(conn, "AN Ripool Warrior, BR Ye")
    assert hits
    assert hits[0][0] > scanner.SCAN_MAX_SCORE
    assert hits[0][2] != "Warrior"


def test_edge_junk_is_stripped(conn):
    """The dominant real-world error mode: the title band clips frame
    artefacts at its edges. Each of these is a real read from a real card."""
    for raw, truth in (("h i Scalding Tarn", "Scalding Tarn"),
                       ("q Scalding Tarn", "Scalding Tarn"),
                       ("Fracture Y", "Fracture"),
                       ("j Archfiend of Ifnir S", "Archfiend of Ifnir"),
                       ("l Archfiend of fnir IF", "Archfiend of Ifnir"),
                       ("I Psychic Frog C", "Psychic Frog")):
        hits = scanner.resolve_name(conn, raw)
        assert hits and hits[0][2] == truth, (raw, hits[:1])
        assert hits[0][0] <= scanner.SCAN_MAX_SCORE, (raw, hits[0][0])


def test_short_names_still_resolve_exactly(conn):
    """Stripping edge tokens must not cost a card whose name IS two short
    words -- the untrimmed query is scored too, so these stay at 0.0."""
    for name in ("Ad Nauseam", "Go for the Throat", "Sol Ring"):
        hits = scanner.resolve_name(conn, name)
        assert hits[0][2] == name and hits[0][0] == 0.0


def test_garbage_is_refused(conn):
    """Every one of these is a real read off a real card that had no readable
    title. Accepting any of them is the failure mode the threshold exists for
    -- 'Dicicoiiinger' once confidently became *Vicious Hunger*."""
    for junk in ("BEE F", "RR RRR RRR RRR", "Dicicoiiinger", "VANTIN J",
                 "CET RE STN NER RE", "at XA WF UV Ale LE"):
        hits = scanner.resolve_name(conn, junk)
        assert not hits or hits[0][0] > scanner.SCAN_MAX_SCORE, (junk, hits[:1])


def test_split_cards_resolve_from_the_front_face(conn):
    """A split card's title bar shows one name, never 'A // B'. 37,471 names
    become 40,602 keys precisely so a scan of the front half lands."""
    hits = scanner.resolve_name(conn, "Fire")
    assert any(n.startswith("Fire // ") for _s, _o, n in hits)
    hits = scanner.resolve_name(conn, "Wear")
    assert any(n.startswith("Wear // ") for _s, _o, n in hits)


def test_tokens_are_excluded(conn):
    """A token carries its creature's name and the WRONG oracle_id -- wrong
    type line, mana value, legality and price. 1,078 such rows.

    Two halves. Names that exist ONLY as a token must not come back at all: a
    scan is looking at a card, and "Clue" is not one. And where a token shares
    a real card's name -- the corpus holds two rows called "Tarmogoyf" -- the
    id returned must be the playable one. ("Treasure" is deliberately absent
    from the first list: there IS a non-token card by that name.)"""
    for tok in ("Clue", "Food", "Goblin", "Soldier", "Zombie"):
        hits = scanner.resolve_name(conn, tok)
        assert all(n != tok for _s, _o, n in hits), (tok, hits)
    hits = scanner.resolve_name(conn, "Tarmogoyf")
    assert hits[0][2] == "Tarmogoyf"
    assert conn.execute("SELECT layout FROM card WHERE oracle_id=?",
                        (hits[0][1],)).fetchone()[0] == "normal"


def test_oracle_ids_are_real_playable_cards(conn):
    """Every id a scan returns has to be addable to a deck."""
    hits = scanner.resolve_name(conn, "Lightning Bolt")
    assert hits[0][2] == "Lightning Bolt"
    row = conn.execute("SELECT name, layout FROM card WHERE oracle_id=?",
                       (hits[0][1],)).fetchone()
    assert row["name"] == "Lightning Bolt"
    assert row["layout"] not in ("token", "double_faced_token", "emblem")


def test_empty_and_tiny_input_returns_nothing(conn):
    """Below three characters there is nothing to match on, and the resolver
    must say so rather than return the nearest two-letter card."""
    for junk in ("", "   ", "a", "xy", "!!"):
        assert scanner.resolve_name(conn, junk) == []


def test_threshold_and_penalty_are_the_swept_values(conn):
    """Both were swept on this fixture. Changing either without re-running the
    sweep is the thing this assertion is here to stop."""
    assert scanner.SCAN_MAX_SCORE == 0.30
    assert scanner.PARTIAL_PENALTY == 0.50
    assert scanner.SCAN_PICK_MAX == 3
