"""B3: one recorded game reviewed by the model, on a press (plans/game-memory.md).

The game is test_arenagame's synthetic one (you on the draw, a Thoughtseize
that shows their hand, a sorcery left in hand with a land up, an instant held,
a concession on turn 5), uploaded through the real route into a temporary
member. The model is a SCRIPT, so nothing here calls a provider.
"""
import copy
import json
import sys
import threading
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_arenagame import MID, played_game, players  # noqa: E402,F401
from test_brew import _ts_fields, call_args, say, think  # noqa: E402

from decksmith import advisor, arenagame as AG, db, gamereview as GR, tools as T  # noqa: E402


class Script:
    """A provider whose model is a list of steps, one per model call."""

    tool_dialect = "anthropic"

    def __init__(self, *steps, name="scripted"):
        self.name, self.steps = name, list(steps)
        self.usage: list[dict] = []
        self.seen: list[dict] = []

    def tool_events(self, system, messages, tools_, max_tokens):
        i = len(self.seen)
        self.seen.append({"system": copy.deepcopy(system), "tools": [t["name"] for t in tools_],
                          "max_tokens": max_tokens})
        self.usage.append(advisor.usage_row(self.name, "scripted-model", 10, 5))
        step = self.steps[min(i, len(self.steps) - 1)]
        called = cut = False
        for ev in step:
            called = called or ev["type"] == "tool_call"
            cut = cut or ev["type"] == "truncated"
            yield ev
        yield {"type": "stop", "reason": "max_tokens" if cut
               else "tool_use" if called else "end_turn"}


REVIEW = ("You lost a short game on the draw and conceded on turn 5.\n\n"
          "## Turning points\n- **Turn 4.** Thoughtseize took Llanowar Elves.\n\n"
          "## What the counts mean in this game\n- Duress sat in hand with a land up.\n\n"
          "## What to try (an opinion from this one game)\n- Cast Duress first.\n\n"
          "## What the record can't tell\n- What attacked on turn 5.")


def _upload(client):
    up = client.post("/api/mtga/log", json={"files": [{"name": "Player.log",
                                                        "text": played_game().text()}]}).json()
    assert up["recorded"] == 1


def _sse(r) -> list[dict]:
    return [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]


@pytest.fixture
def reviewer(players, monkeypatch):
    """The player, one recorded game, and a provider the route will use."""
    from web import app as webapp
    _upload(players.me)
    monkeypatch.setattr(webapp.advisor, "available", lambda: True)
    made = {"effort": []}

    def use(p):
        def provider(effort=None):
            made["effort"].append(effort)
            return p
        monkeypatch.setattr(webapp.advisor, "default_provider", provider)
    made["use"] = use
    return players, webapp, made


# ---------------------------------------------------------------- the record

def test_the_record_reads_the_way_the_page_does(players):
    _upload(players.me)
    c = db.connect("player")
    try:
        text = GR.record_text(AG.game(c, MID, 1))
    finally:
        c.close()
    # The engine's counts, by name, with their meaning defined once at the top.
    assert text.index("HOW TO READ THE RECORD") < text.index("TURN BY TURN")
    assert "Could have cast: Duress." in text and "Held: Lightning Bolt." in text
    # Their hand shown, and the card you chose from it.
    assert "Their hand showed:" in text and "Elvish Mystic" in text
    assert "took Llanowar Elves" in text
    # Their draws are hidden, so counted; life at the end of each turn.
    assert "They drew a card" in text
    assert "Life at the end: you 17, them 20." in text
    assert "You were on the draw." in text and "you lost; you conceded." in text
    assert "counting both players' turns (turn 1 was theirs)" in text
    # Your turns carry your lands after the land drop and the mana spent.
    assert "Turn 2 (yours)." in text and "You had 1 land and spent 1 mana." in text


def test_the_context_gives_the_shape_the_60_and_the_card_text(players):
    _upload(players.me)
    c = db.connect("player")
    try:
        ctx = GR.context(c, MID, 1)
        with pytest.raises(LookupError):
            GR.context(c, "NO-SUCH-MATCH", 1)
    finally:
        c.close()
    preamble, game, cards = (b["text"] for b in ctx["system"])
    # D23's five parts, in order: a sentence, then four set heads.
    at = [preamble.index(f"## {s}") for s in GR.SECTIONS]
    assert at == sorted(at) and preamble.index("one sentence") < at[0]
    # The preamble follows the record's format (B1b): a record with combat
    # says combat is fact; an older one keeps "never describe combat as fact".
    rec = AG.game(db.connect("player"), MID, 1)["record"]
    assert preamble == GR.preamble(rec)
    assert ("THIS RECORD ALSO HAS COMBAT" in preamble) == (rec >= 2)
    assert "YOUR DECK AS PLAYED (60 cards)" in game and "24 Swamp" in game
    assert "8 Thoughtseize" in game
    # Oracle text for a card in the game, from the corpus.
    assert "Thoughtseize" in cards and "reveals their hand" in cards
    assert all(b.get("cache_control") for b in ctx["system"])
    assert ctx["fmt"] and ctx["bo"] == 1
    # The page passes these to Prose: exactly the BrewCardRef fields.
    assert ctx["cards"] and all(set(r) == _ts_fields("BrewCardRef") for r in ctx["cards"])
    assert {"Thoughtseize", "Llanowar Elves", "Swamp"} <= {r["name"] for r in ctx["cards"]}


# ------------------------------------------------------------------ the turn

def test_the_review_is_offered_card_lookups_only_on_a_query_only_connection(players, monkeypatch):
    _upload(players.me)
    where = []

    def spy(ctx, name):
        where.append(ctx.conn.execute("PRAGMA query_only").fetchone()[0])
        with pytest.raises(Exception, match="readonly|read-only|query_only"):
            ctx.conn.execute("DELETE FROM arena_game")
        return {"name": name, "text": "Target player reveals their hand."}

    monkeypatch.setitem(T.TOOLS, "card", replace(T.TOOLS["card"], fn=spy))
    p = Script([call_args("card", {"name": "Thoughtseize"})], [say(REVIEW)])
    c = db.connect("player")
    try:
        evs = list(GR.review_events(c, MID, 1, p))
        assert c.execute("PRAGMA query_only").fetchone()[0] == 0     # given back as it was
    finally:
        c.close()
    assert p.seen[0]["tools"] == ["card"] and where == [1]
    assert "LOOKING A CARD UP" in p.seen[0]["system"][0]["text"]
    assert {"tool": "card", "summary": "looking up Thoughtseize"} in evs
    assert "".join(e.get("delta", "") for e in evs).strip() == REVIEW
    assert not [e for e in evs if "error" in e or e.get("done")]


def test_thinking_never_rides_on_delta_and_a_cut_review_says_so(players):
    _upload(players.me)
    c = db.connect("player")
    try:
        evs = list(GR.review_events(c, MID, 1, Script(
            [think("weighing turn 4"), say("You lost"), {"type": "truncated"}])))
    finally:
        c.close()
    assert {"thinking": "weighing turn 4"} in evs
    assert "weighing" not in "".join(e.get("delta", "") for e in evs)
    assert evs[-1] == {"error": GR.REVIEW_TRUNCATED}


def test_a_provider_without_the_tool_seam_still_reviews(players):
    class Plain:
        def stream(self, system, messages, max_tokens):
            self.system = system
            yield REVIEW
    _upload(players.me)
    p = Plain()
    c = db.connect("player")
    try:
        evs = list(GR.review_events(c, MID, 1, p))
    finally:
        c.close()
    assert "".join(e.get("delta", "") for e in evs) == REVIEW
    assert "LOOKING A CARD UP" not in p.system[0]["text"]   # not told of a tool it lacks


# ------------------------------------------------------------------ the route

def test_the_route_streams_keeps_and_replaces_the_review(reviewer, monkeypatch):
    players, webapp, made = reviewer
    me = players.me
    g = me.get(f"/api/arena/game/{MID}/1").json()
    assert g["review"] is None and g["llm"] is True

    where = []
    monkeypatch.setitem(T.TOOLS, "card", replace(T.TOOLS["card"], fn=lambda ctx, name: (
        where.append((threading.get_ident(), ctx.conn.execute("PRAGMA query_only").fetchone()[0])),
        {"name": name})[1]))
    made["use"](Script([call_args("card", {"name": "Duress"})], [say(REVIEW)]))
    r = me.post(f"/api/arena/game/{MID}/1/review", json={})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    evs = _sse(r)
    assert evs[-1] == {"done": True}
    assert "".join(e.get("delta", "") for e in evs).strip() == REVIEW
    # The lookup ran on the pinned stream thread, read-only.
    assert where and where[0][0] != threading.get_ident() and where[0][1] == 1
    # D15: its own effort, high unless turned down.
    assert made["effort"] == ["high"]

    kept = me.get(f"/api/arena/game/{MID}/1").json()["review"]
    assert kept["text"] == REVIEW and kept["model"] == "scripted-model" and kept["at"]

    # "Review again" replaces it: one row per game.
    made["use"](Script([say("Shorter this time.\n\n## Turning points\n- **Turn 4.** Seize.")]))
    assert _sse(me.post(f"/api/arena/game/{MID}/1/review", json={}))[-1] == {"done": True}
    assert me.get(f"/api/arena/game/{MID}/1").json()["review"]["text"].startswith("Shorter")
    c = db.connect("player")
    try:
        assert c.execute("SELECT COUNT(*) FROM arena_review").fetchone()[0] == 1
        routes = c.execute("SELECT route, COUNT(*) FROM llm_usage GROUP BY route").fetchall()
    finally:
        c.close()
    assert [tuple(x) for x in routes] == [("review", 3)]      # D24: metered, two reviews

    # Another member can't review (or read) this one.
    assert players.other.post(f"/api/arena/game/{MID}/1/review", json={}).status_code == 404


def test_a_review_cut_off_or_failed_keeps_nothing(reviewer, monkeypatch):
    players, webapp, made = reviewer
    me = players.me
    made["use"](Script([say("You lost a short"), {"type": "truncated"}]))
    evs = _sse(me.post(f"/api/arena/game/{MID}/1/review", json={}))
    assert {"error": GR.REVIEW_TRUNCATED} in evs
    assert me.get(f"/api/arena/game/{MID}/1").json()["review"] is None

    class Dies(Script):
        def tool_events(self, *a):
            raise RuntimeError("provider down")
            yield
    made["use"](Dies())
    evs = _sse(me.post(f"/api/arena/game/{MID}/1/review", json={}))
    assert "error" in evs[-1] and "provider down" in evs[-1]["error"]
    assert me.get(f"/api/arena/game/{MID}/1").json()["review"] is None


def test_the_route_answers_404_without_a_record_and_503_without_a_provider(reviewer, monkeypatch):
    players, webapp, made = reviewer
    me = players.me
    made["use"](Script([say(REVIEW)]))
    r = me.post("/api/arena/game/NO-SUCH-MATCH/1/review", json={})
    assert r.status_code == 404 and r.json()["detail"] == GR.NO_RECORD
    monkeypatch.setattr(webapp.advisor, "available", lambda: False)
    assert me.post(f"/api/arena/game/{MID}/1/review", json={}).status_code == 503
    assert me.get(f"/api/arena/game/{MID}/1").json()["llm"] is False


def test_the_effort_can_be_turned_down(reviewer, monkeypatch):
    players, webapp, made = reviewer
    monkeypatch.setenv("DECKSMITH_REVIEW_EFFORT", "medium")
    made["use"](Script([say(REVIEW)]))
    players.me.post(f"/api/arena/game/{MID}/1/review", json={})
    assert made["effort"] == ["medium"]


def test_the_preamble_says_what_a_record_of_each_format_has():
    """Format 1 (B1) kept no combat, so its review must not describe combat as
    fact; format 2 (B1b) reads combat from the log, so its review should use it
    (Chris, 2026-11-17: the review "couldn't tell me what killed my creatures")."""
    one, two = GR.preamble(1), GR.preamble(2)
    assert "never describe combat as fact" in one and "THIS RECORD ALSO HAS COMBAT" not in one
    assert "THIS RECORD ALSO HAS COMBAT" in two and "never describe combat as fact" not in two
    assert GR.PREAMBLE == one and GR.preamble(None) == one
    for p in (one, two):
        at = [p.index(f"## {s}") for s in GR.SECTIONS]
        assert at == sorted(at)


def test_combat_and_causes_read_as_the_page_says_them():
    """The record text the model reads is the page's sentences (MatchLog.svelte
    `lines()`): a combat line in a combat's order, causes on removals, a
    planeswalker ability by its loyalty cost, life beyond damage."""
    E = lambda **k: {"who": "them", "card": None, "zone": None, "target": None, "target_who": None,
                     "amount": None, "cause": None, **k}
    c = lambda n: {"name": n, "oracle_id": None}
    t = {"whose": "them", "events": [
        E(kind="attack", card=c("Elvish Warmaster"), target_who="you"),
        E(kind="attack", card=c("Elf Warrior token"), target_who="you"),
        E(who="you", kind="block", card=c("Orc Army token"), target=c("Elf Warrior token"),
          target_who="them"),
        E(kind="combat_damage", card=c("Elf Warrior token"), target=c("Orc Army token"),
          target_who="you", amount=2),
        E(kind="combat_damage", card=c("Elvish Warmaster"), target_who="you", amount=2),
        E(kind="combat_damage", card=c("Elvish Warmaster"), target_who="you", amount=1),
        E(who="you", kind="died", card=c("Orc Army token"), cause=c("Elf Warrior token")),
        E(who="you", kind="activate", card=c("Liliana of the Veil"), amount=1),
        E(kind="target", card=c("Ugin, Eye of the Storms"), target=c("Liliana of the Veil"),
          target_who="you"),
        E(kind="target", card=c("Thoughtseize"), target_who="them"),
        E(kind="life", card=c("Hopeless Nightmare"), amount=-2),
        E(kind="sacrifice", card=c("Prismatic Vista"), cause=c("Prismatic Vista")),
    ]}
    text = "\n".join(GR._turn_lines(t))
    assert ("Combat: They attacked you with Elvish Warmaster and Elf Warrior token. "
            "Your Orc Army token blocked their Elf Warrior token. "
            "Their Elf Warrior token dealt 2 to your Orc Army token. "
            "Their Elvish Warmaster hit you for 3.") in text
    # Killed in combat: said after the hit, at the end of the combat line.
    assert text.endswith("Their Elvish Warmaster hit you for 3. Your Orc Army token died.") or \
        "hit you for 3. Your Orc Army token died." in text
    assert "died to Elf Warrior token" not in text
    assert "You used Liliana of the Veil's +1." in text
    assert "Their Ugin, Eye of the Storms targeted your Liliana of the Veil." in text
    assert "They lost 2 life to Hopeless Nightmare." in text
    # A player target is said by what the spell did; a card's own sacrifice has no cause.
    assert "targeted them" not in text and "Prismatic Vista to" not in text


def test_two_of_a_token_and_a_target_already_said():
    """Two Elf Warrior tokens attacking read "×2", not "...token and ...token",
    and their hits add up under one line; a target the removal already names
    is not said twice (both from the 11/15 Elves game's screenshots)."""
    E = lambda **k: {"who": "them", "card": None, "zone": None, "target": None, "target_who": None,
                     "amount": None, "cause": None, **k}
    c = lambda n: {"name": n, "oracle_id": None}
    tok = c("Elf Warrior token")
    t = {"whose": "them", "events": [
        E(kind="attack", card=tok, target_who="you"), E(kind="attack", card=tok, target_who="you"),
        E(kind="combat_damage", card=tok, target_who="you", amount=2),
        E(kind="combat_damage", card=tok, target_who="you", amount=2),
        E(who="you", kind="target", card=c("Fatal Push"), target=c("Elvish Warmaster"), target_who="them"),
        E(kind="destroy", card=c("Elvish Warmaster"), cause=c("Fatal Push")),
    ]}
    text = "\n".join(GR._turn_lines(t))
    assert "They attacked you with Elf Warrior token ×2." in text
    assert "Their Elf Warrior token ×2 hit you for 4." in text
    assert "targeted" not in text
    assert "Their Elvish Warmaster was destroyed by Fatal Push." in text


def test_a_trip_to_the_stack_and_a_repeated_target_are_said_once():
    """11/20's Red Deck Wins game, turn 7, as recorded: Monstrous Rage and
    Bulk Up each `moved` to the stack twice beside their one cast, and each
    targeted Slickshot Show-Off three times (one TargetSpec per trip). The page
    printed nine sentences where three were news. A trip to the stack with no
    cast stays: the record never drops what it can't name."""
    E = lambda **k: {"who": "them", "card": None, "zone": None, "target": None, "target_who": None,
                     "amount": None, "cause": None, **k}
    c = lambda n: {"name": n, "oracle_id": None}
    show, rage, bulk = c("Slickshot Show-Off"), c("Monstrous Rage"), c("Bulk Up")
    aim = lambda s: E(kind="target", card=s, target=show, target_who="them")
    t = {"whose": "them", "events": [
        E(kind="cast", card=show, zone="stack"),
        E(kind="cast", card=rage, zone="stack"), aim(rage),
        E(kind="moved", card=rage, zone="stack"), aim(rage),
        E(kind="moved", card=rage, zone="stack"), aim(rage),
        E(kind="cast", card=bulk, zone="stack"), aim(bulk),
        E(kind="moved", card=bulk, zone="stack"), aim(bulk),
        E(kind="moved", card=c("Fable of the Mirror-Breaker"), zone="stack"),
    ]}
    text = "\n".join(GR._turn_lines(t))
    assert text.count("Their Monstrous Rage targeted their Slickshot Show-Off.") == 1
    assert text.count("Their Bulk Up targeted their Slickshot Show-Off.") == 1
    assert "Monstrous Rage went to the stack" not in text
    assert "Bulk Up went to the stack" not in text
    # No cast of it this turn: the unknown move is still said.
    assert "Their Fable of the Mirror-Breaker went to the stack." in text
