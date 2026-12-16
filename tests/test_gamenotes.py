"""B4: notes, claims about your games that the engine counts (plans/game-memory.md D30-D36).

Games are written straight into a temporary member's record tables, shaped as
`arenagame.store` writes them, so each test says exactly which games a note
applies in. Card ids are test_arenagame's, which its `players` fixture resolves
to real corpus cards (Swamp, Thoughtseize, Grizzly Bears...). The models are
scripts: nothing here calls a provider.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_arenagame import BEAR, LAND, SEIZE, THEIR_BEAR, THEIR_LAND, players  # noqa: E402,F401

from decksmith import advisor, db, gamenotes as GN  # noqa: E402

DECK = "name:Mono Black Discard"
PAST_12 = """SELECT g.match_id, g.game, g.turns > 12 AS applies,
                    CASE WHEN g.turns > 12 THEN g.won = 0 END AS held
             FROM games g WHERE g.deck = :deck"""


def _game(c, mid, *, won, turns=10, at="2026-11-15T10:00:00Z", record=3,
          deck_name="Mono Black Discard", complete=1, events=(), board=()):
    """One best-of-one game, as the record stores it. Turns alternate, yours
    first; your hand each turn is a Swamp and a Thoughtseize."""
    c.execute("""INSERT INTO arena_match (match_id, played_at, format, bo, won, games, deck_name,
                     deck_cards, opp_cards) VALUES (?,?,?,?,?,?,?,?,?)""",
              (mid, at, "historic", 1, int(won),
               json.dumps([{"n": 1, "won": won, "on_play": True, "turns": turns, "mulligans": 0}]),
               deck_name, json.dumps({"main": {str(LAND): 20, str(SEIZE): 4}}), "{}"))
    c.execute("""INSERT INTO arena_game (match_id, game, record, on_play, won, turns, mulligans,
                     opening, keeps, complete, checks) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
              (mid, 1, record, 1, int(won), turns, 0, json.dumps([LAND, SEIZE]),
               '["accepthand"]', complete, "{}"))
    for t in range(1, turns + 1):
        mine = t % 2 == 1
        c.execute("""INSERT INTO arena_turn (match_id, game, turn, whose, life_you, life_them,
                         lands, hand) VALUES (?,?,?,?,?,?,?,?)""",
                  (mid, 1, t, "you" if mine else "them", 20, 20, t // 2 + 1 if mine else None,
                   json.dumps([LAND, SEIZE]) if mine else None))
    for k, (t, who, kind, grp) in enumerate(events, 1):
        c.execute("INSERT INTO arena_event (match_id, game, seq, turn, who, kind, grp_id) "
                  "VALUES (?,?,?,?,?,?,?)", (mid, 1, k, t, who, kind, grp))
    for k, (t, who, grp, types) in enumerate(board, 1):
        c.execute("INSERT INTO arena_board (match_id, game, turn, n, who, grp_id, types) "
                  "VALUES (?,?,?,?,?,?,?)", (mid, 1, t, k, who, grp, types))
    c.commit()


@pytest.fixture
def member(players):
    """The member's writable file, and `q()`: a fresh notes connection over
    whatever games are in it now (the names table is read when it opens)."""
    w = db.connect("player")
    opened = []

    def q():
        c = GN.open_query(db.connect("player", corpus_readonly=True))
        opened.append(c)
        return c
    yield w, q
    for c in opened:
        c.close()
    w.close()


# ======================================================================= views

def test_a_query_reads_cards_by_name_through_the_views(member):
    w, q = member
    _game(w, "m1", won=False, events=[(1, "you", "cast", SEIZE)],
          board=[(3, "them", THEIR_BEAR, "Creature")])
    c = q()
    assert tuple(c.execute("SELECT card, types, mv FROM events WHERE kind='cast'").fetchone()) == \
        ("Thoughtseize", "Sorcery", 1)
    assert tuple(c.execute("SELECT card FROM board WHERE who='them'").fetchone()) == ("Runeclaw Bear",)
    assert {r[0] for r in c.execute("SELECT card FROM hand WHERE turn=1")} == {"Swamp", "Thoughtseize"}
    assert tuple(c.execute("SELECT deck, has_combat, has_board FROM games").fetchone()) == (DECK, 1, 1)


def test_the_record_is_read_only_through_the_views_and_never_written(member):
    """D32 and "a note never writes", enforced by the database: `query_only`
    plus an authorizer that refuses any read not made through a view. The
    member's file also holds decks and brews, and a note has no business there."""
    w, q = member
    _game(w, "m1", won=True)
    c = q()
    refused = {
        "SELECT match_id, game, 1 AS applies, 1 AS held FROM arena_game": "prohibited",
        "SELECT id AS match_id, 1 AS game, 1 AS applies, 1 AS held FROM deck": "prohibited",
        "SELECT name AS match_id, 1 AS game, 1 AS applies, 1 AS held FROM corpus.card": "prohibited",
        "DELETE FROM arena_note": "not authorized",
        "SELECT match_id, game, 1 AS applies, 1 AS held FROM games; DELETE FROM deck": "one statement",
    }
    for query, why in refused.items():
        with pytest.raises(GN.NoteError, match=why):
            GN.run(c, query, DECK)
    with pytest.raises(Exception):
        c.execute("INSERT INTO arena_note (deck, at, claim, query, status) VALUES ('d','a','c','q','s')")


def test_the_contract_is_one_row_per_game_or_per_turn(member):
    """D36: the engine counts rows, so a row must say WHICH game (and turn)."""
    w, q = member
    _game(w, "m1", won=True)
    c = q()
    with pytest.raises(GN.NoteError, match="must return held"):
        GN.run(c, "SELECT match_id, game, 1 AS applies FROM games", DECK)
    with pytest.raises(GN.NoteError, match="same game twice"):
        GN.run(c, """SELECT g.match_id, g.game, 1 AS applies, 1 AS held
                     FROM games g JOIN turns t ON t.match_id = g.match_id""", DECK)
    rows = GN.run(c, """SELECT g.match_id, g.game, t.turn, 1 AS applies, t.whose = 'you' AS held
                        FROM games g JOIN turns t ON t.match_id = g.match_id""", DECK)
    assert len(rows) == 10 and sum(r["held"] for r in rows) == 5
    # held means nothing where the claim doesn't apply
    rows = GN.run(c, "SELECT match_id, game, 0 AS applies, 1 AS held FROM games", DECK)
    assert rows[0]["held"] is None


# ======================================================================= count

def test_the_engine_counts_and_the_thresholds_are_d6s(member):
    """The real claim Chris was shown on 2026-11-18 ("a Discard game past turn 12
    is lost": 9 of 13 apply, 5 held), at a smaller scale: under 3 games the
    note says nothing yet; from 3 it's a hunch; at most half held is retired."""
    w, q = member
    _game(w, "a", won=False, turns=14)
    _game(w, "b", won=False, turns=15)
    _game(w, "c", won=True, turns=8)
    c = GN.count(q(), PAST_12, DECK, None)
    assert (c["unit"], c["games"], c["units"], c["held"]) == ("game", 2, 2, 2)
    assert c["applies_in"] == ["a/1", "b/1"]
    assert GN.standing("checked", c)[0] == "waiting"
    _game(w, "d", won=True, turns=20)
    c = GN.count(q(), PAST_12, DECK, None)
    assert (c["games"], c["held"]) == (3, 2) and GN.standing("checked", c)[0] == "hunch"
    _game(w, "e", won=True, turns=13)
    c = GN.count(q(), PAST_12, DECK, None)
    assert GN.standing("checked", c) == ("retired", "It held in only 2 of 4 games.")


def test_a_finding_needs_25_games(member):
    w, q = member
    for i in range(GN.MIN_FINDING):
        _game(w, f"g{i:02}", won=i % 4 == 0, turns=14)
    c = GN.count(q(), PAST_12, DECK, None)
    assert c["games"] == 25 and GN.standing("checked", c)[0] == "finding"


def test_only_games_after_the_note_hold_it_up_or_retire_it(member):
    """The strongest test there is: games the writer never saw (plan, part 4)."""
    w, q = member
    for i, won in enumerate((False, False, False, True)):
        _game(w, f"old{i}", won=won, turns=14, at=f"2026-11-1{i}T10:00:00Z")
    since = "2026-11-15T00:00:00Z"
    c = GN.count(q(), PAST_12, DECK, since)
    assert c["new"]["games"] == 0 and GN.standing("checked", c)[0] == "hunch"
    for i, won in enumerate((False, False, True)):
        _game(w, f"new{i}", won=won, turns=14, at=f"2026-11-1{6 + i}T10:00:00Z")
    c = GN.count(q(), PAST_12, DECK, since)
    assert (c["new"]["games"], c["new"]["held"]) == (3, 2)
    assert GN.standing("checked", c)[0] == "held up"
    for i in range(3):
        _game(w, f"later{i}", won=True, turns=14, at=f"2026-11-2{i}T10:00:00Z")
    c = GN.count(q(), PAST_12, DECK, since)
    assert GN.standing("checked", c)[0] == "retired"


def test_a_note_that_needs_the_board_counts_only_games_that_kept_it(member):
    """A format-2 game has no board rows; counted, it would read as "doesn't
    apply" and quietly shrink the denominator. It is left out and named."""
    w, q = member
    _game(w, "new", won=False, board=[(3, "them", THEIR_BEAR, "Creature")])
    _game(w, "old", won=False, record=2)
    query = """SELECT g.match_id, g.game, 1 AS applies,
                      EXISTS (SELECT 1 FROM board b WHERE b.match_id = g.match_id
                              AND b.who = 'them' AND b.types LIKE '%Creature%') AS held
               FROM games g WHERE g.deck = :deck"""
    c = GN.count(q(), query, DECK, None)
    assert (c["needs"], c["counted_games"], c["older"], c["games"]) == (3, 1, 1, 1)


def test_an_incomplete_game_and_another_deck_are_not_counted(member):
    w, q = member
    _game(w, "half", won=False, turns=14, complete=0)
    _game(w, "elves", won=False, turns=14, deck_name="Elves")
    _game(w, "mine", won=False, turns=14)
    assert GN.count(q(), PAST_12, DECK, None)["applies_in"] == ["mine/1"]


def test_standing_words(member):
    assert GN.standing("dismissed", None)[0] == "dismissed"
    assert GN.standing("rejected", {"games": 9})[0] == "rejected"
    assert GN.standing("proposed", {"games": 9, "units": 9, "held": 9})[0] == "proposed"
    assert GN.standing("checked", {"error": "no such column: x"})[0] == "broken"


# ================================================================ the models

class Model:
    """A provider whose answers are scripted, one per call."""

    def __init__(self, *answers, name="scripted", model="scripted-model"):
        self.answers, self.name, self.model = list(answers), name, model
        self.usage: list[dict] = []
        self.calls: list[str] = []

    def stream(self, system, messages, max_tokens):
        self.calls.append(messages[-1]["content"])
        self.usage.append(advisor.usage_row(self.name, self.model, 10, 5))
        yield self.answers[min(len(self.calls) - 1, len(self.answers) - 1)]


def _review(w, mid, text="## What to try (an opinion from this one game)\n- Close it out sooner."):
    from decksmith import gamereview as GR
    return GR.keep(w, mid, 1, text, "claude-opus-5")


def test_make_counts_each_note_then_has_it_checked(member):
    """D31 and D33. The writer's broken query goes back to it ONCE with the
    engine's message; the checker sees the claim, the query and the records,
    never the writer's reasoning. A second press calls no model."""
    w, q = member
    for i, won in enumerate((False, False, True)):
        _game(w, f"g{i}", won=won, turns=14)
    _review(w, "g0")
    good = {"claim": "When a game goes past turn 12, you lose.", "cards": [], "query": PAST_12}
    bad = {"claim": "You lose long games.", "cards": [], "query": "SELECT * FROM arena_game"}
    fixed = dict(bad, query=PAST_12.replace("> 12", "> 13"))
    writer = Model(json.dumps({"notes": [good, bad]}), json.dumps({"notes": [fixed]}))
    checker = Model('{"verdict": "accept", "reason": "It counts long games and losses."}',
                    '{"verdict": "reject", "reason": "Game g1 went 14 turns."}')
    out = GN.make(w, q(), "g0", 1, writer, checker)
    assert out["new"] and len(out["made"]) == 2 and not out["errors"]
    assert len(writer.calls) == 2 and "prohibited" in writer.calls[1]
    assert len(checker.calls) == 2 and "THE NOTE" in checker.calls[0] and "ITS RECORD" in checker.calls[0]
    assert "past turn 12" not in checker.calls[1]          # each note checked on its own
    notes = GN.notes(w, DECK)["notes"]
    by = {n["claim"]: n for n in notes}
    assert by[good["claim"]]["status"] == "checked" and by[good["claim"]]["standing"] == "hunch"
    assert by[bad["claim"]]["status"] == "rejected"
    assert by[bad["claim"]]["verdict"] == "Game g1 went 14 turns."
    again = GN.make(w, q(), "g0", 1, Model(), Model())
    assert again == {"made": out["made"], "new": False, "errors": []}


def test_a_note_keeps_the_models_that_answered(member):
    """A note was filed under the Claude name the route asked for, whoever
    answered (found 2026-12-16, moving chat to Fireworks). In a chain the
    answer can also come from the second provider."""
    w, q = member
    _game(w, "g0", won=False, turns=14)
    _review(w, "g0")

    class Down(Model):
        def stream(self, system, messages, max_tokens):
            raise RuntimeError("503")
            yield
    note = json.dumps({"notes": [{"claim": "Long games are lost.", "query": PAST_12}]})
    chain = advisor.FallbackProvider([Down(model="glm"), Model(note, model="opus")])
    assert advisor.answered_by(chain) is None            # nothing has answered yet
    GN.make(w, q(), "g0", 1, chain, Model('{"verdict":"accept","reason":"ok"}', model="kimi"))
    n = GN.notes(w)["notes"][0]
    assert (n["writer"], n["reviewer"]) == ("opus", "kimi")


def test_a_checker_that_fails_leaves_the_note_proposed(member):
    w, q = member
    _game(w, "g0", won=False, turns=14)
    _review(w, "g0")
    writer = Model(json.dumps({"notes": [{"claim": "Long games are lost.", "query": PAST_12}]}))
    out = GN.make(w, q(), "g0", 1, writer, Model("I won't answer in JSON."))
    assert len(out["made"]) == 1 and out["errors"]
    n = GN.notes(w)["notes"][0]
    assert (n["status"], n["standing"]) == ("proposed", "proposed")
    GN.check_note(w, q(), n["id"], Model('{"verdict":"accept","reason":"ok"}'))
    assert GN.notes(w)["notes"][0]["status"] == "checked"


def test_no_review_no_notes(member):
    w, q = member
    _game(w, "g0", won=False)
    with pytest.raises(LookupError, match="no review"):
        GN.make(w, q(), "g0", 1, Model(), Model())


def test_recount_follows_new_games_and_keeps_a_broken_count_visible(member):
    w, q = member
    for i in range(3):
        _game(w, f"g{i}", won=False, turns=14)
    nid = GN.propose(w, deck=DECK, match_id="g0", game=1, claim="Long games are lost.",
                     query=PAST_12, cards=[], writer="w", counted=GN.count(q(), PAST_12, DECK, None))
    GN.judge(w, nid, True, "ok", "c")
    _game(w, "g3", won=False, turns=14)
    assert GN.recount(w, q()) == {"notes": 1, "failed": 0, "refiled": 0}
    assert GN.notes(w)["notes"][0]["count"]["games"] == 4
    w.execute("UPDATE arena_note SET query = 'SELECT nope FROM games' WHERE id = ?", (nid,))
    w.commit()
    assert GN.recount(w, q())["failed"] == 1
    assert GN.notes(w)["notes"][0]["standing"] == "broken"
    GN.dismiss(w, nid)
    assert GN.recount(w, q())["notes"] == 0


# ============================================================== recall (B5)

def _counted(games, units, held, *, unit="game", new=(0, 0, 0)):
    return {"unit": unit, "needs": 1, "deck_games": games, "counted_games": games, "older": 0,
            "games": games, "units": units, "held": held, "held_games": held,
            "new": {"games": new[0], "units": new[1], "held": new[2], "held_games": new[2]},
            "applies_in": [], "held_in": []}


def _note(w, deck, claim, count, *, status="checked", at="2026-11-18T10:00:00Z"):
    w.execute("""INSERT INTO arena_note (deck, at, claim, query, status, count)
                 VALUES (?,?,?,?,?,?)""", (deck, at, claim, PAST_12, status,
                                           json.dumps(count) if count else None))
    w.commit()


def test_a_note_follows_its_game_when_the_deck_is_brought_in(players, member):
    """Chris's one checked note, 2026-11-19: filed under the MTGA name
    "Mono Black Discard", because that deck wasn't in Decks. Ask works on a
    deck page, so bringing the deck in is the only way the note reaches Ask,
    and before B5 bringing it in re-linked the games and stranded the note at
    0 games. Now the import links the games at once and the note follows."""
    w, q = member
    for i in range(3):
        _game(w, f"g{i}", won=False, turns=14)
    nid = GN.propose(w, deck=DECK, match_id="g0", game=1, claim="Long games are lost.",
                     query=PAST_12, cards=[], writer="w", counted=GN.count(q(), PAST_12, DECK, None))
    GN.judge(w, nid, True, "ok", "c")
    before = GN.notes(w)["notes"][0]
    assert before["standing"] == "hunch" and not before["recalled"]
    assert "once Mono Black Discard is in your decks" in before["recall"]
    assert GN.recall(w, [DECK]) == {"use": [], "against": []}

    got = players.me.post("/api/import", json={"name": "Mono Black Discard", "format": "historic",
                                               "decklist": "20 Swamp\n4 Thoughtseize"}).json()
    after = GN.notes(w)["notes"][0]
    assert after["deck"] == f"deck:{got['deck_id']}"
    assert after["count"]["games"] == 3 and after["standing"] == "hunch"
    assert after["recalled"] and after["recall"] == "Brew and Ask use this note."
    assert [n["id"] for n in GN.recall(w, [after["deck"]])["use"]] == [nid]
    assert GN.recount(w, q())["refiled"] == 0          # filed once; a recount leaves it


def test_recall_takes_counted_notes_and_keeps_retired_ones_apart(member):
    """K1 (c): held up, finding and hunch, strongest first; retired ones in a
    block of their own that says they did not hold. Nothing unchecked,
    uncounted, broken or dismissed, and no other deck's notes (K2 a)."""
    w, _ = member
    _note(w, "deck:7", "A hunch, older.", _counted(4, 4, 3), at="2026-11-01T10:00:00Z")
    _note(w, "deck:7", "A hunch, newer.", _counted(3, 9, 7, unit="turn"))
    _note(w, "deck:7", "A finding.", _counted(25, 25, 20))
    _note(w, "deck:7", "It held up.", _counted(5, 5, 4, new=(3, 3, 3)))
    _note(w, "deck:7", "It did not hold.", _counted(6, 6, 1))
    _note(w, "deck:7", "Too few games.", _counted(2, 2, 2))
    _note(w, "deck:7", "Not checked yet.", _counted(9, 9, 9), status="proposed")
    _note(w, "deck:7", "Failed the check.", _counted(9, 9, 9), status="rejected")
    _note(w, "deck:7", "Set aside.", _counted(9, 9, 9), status="dismissed")
    _note(w, "deck:7", "Count broke.", {"error": "no such column: x"})
    _note(w, "deck:8", "Another deck's.", _counted(9, 9, 9))
    r = GN.recall(w, ["deck:7"])
    assert [n["claim"] for n in r["use"]] == ["It held up.", "A finding.", "A hunch, newer.",
                                              "A hunch, older."]
    assert [n["claim"] for n in r["against"]] == ["It did not hold."]

    text = "\n".join(GN.recall_lines(w, ["deck:7", "deck:8"], {"deck:8": "Affinity, this build's original"}))
    assert '- hunch: "A hunch, newer." -- held on 7 of 9 turns, in 3 games.' in text
    assert '- finding: "A finding." -- held in 20 of 25 games.' in text
    assert "held in 4 of 5 games. It held in 3 of 3 games played after it was written." in text
    assert '(from Affinity, this build\'s original): "Another deck\'s."' in text
    did_not = text.split("NOTES THAT DID NOT HOLD")[1]
    assert '- retired: "It did not hold." -- held in 1 of 6 games.' in did_not
    assert "never give it as advice" in did_not and "A finding." not in did_not
    for out in ("Too few games.", "Not checked yet.", "Failed the check.", "Set aside.",
                "Count broke."):
        assert out not in text
    assert GN.recall_lines(w, ["deck:99"]) == [] and GN.recall_lines(w, []) == []


def test_every_note_says_whether_brew_and_ask_use_it():
    """K3 (a): the Match log's sentence, from the same rule the prompt uses."""
    on = "deck:7"
    assert GN.recalled("hunch", on) == (True, "Brew and Ask use this note.")
    assert GN.recalled("held up", on)[0] and GN.recalled("finding", on)[0]
    assert GN.recalled("retired", on) == (True, "Brew and Ask see it as a note that didn't hold.")
    for word, says in (("waiting", "applies in 3 games"), ("proposed", "passes the check"),
                       ("rejected", "didn't pass the check"), ("broken", "count isn't working"),
                       ("dismissed", "dismissed")):
        used, why = GN.recalled(word, on)
        assert not used and says in why
    used, why = GN.recalled("finding", "name:Izzet Wizards")
    assert not used and "once Izzet Wizards is in your decks" in why


# ==================================================================== the web

def test_the_notes_payload_matches_the_typescript_contract(players, member):
    from test_mtga import declared
    w, q = member
    for i in range(3):
        _game(w, f"g{i}", won=False, turns=14)
    nid = GN.propose(w, deck=DECK, match_id="g0", game=1, claim="Long games are lost.",
                     query=PAST_12, cards=[], writer="w", counted=GN.count(q(), PAST_12, DECK, None))
    body = players.me.get("/api/arena/notes").json()
    assert set(body) == declared("ArenaNotes")
    note = body["notes"][0]
    assert set(note) == declared("ArenaNote")
    assert set(note["count"]) == declared("ArenaNoteCount") - {"error"}
    assert players.other.get("/api/arena/notes").json()["notes"] == []      # a member's own
    assert players.me.post(f"/api/arena/note/{nid}/dismiss").json()["notes"][0]["standing"] == "dismissed"
    assert players.other.post(f"/api/arena/note/{nid}/dismiss").status_code == 404
