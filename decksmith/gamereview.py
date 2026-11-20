"""One recorded Arena game, reviewed by the model on a press (plans/game-memory.md B3).

The engine recorded the game (`arenagame`, B1); this hands that record to the
model and asks it to EXPLAIN it. The engine measures; the model explains. So
the model reads exactly what the Match log page shows, turn by turn, and is
told what the record does not hold, because the cost of not saying so was seen
before a line of this was written. Mocking three of Chris's real games
(2026-11-17) found:

- **Counts need explaining, not repeating (D25).** In the 22-turn loss to
  Merfolk, 4 of the 5 "could have cast" lines were Leyline of the Void: the
  second and third copies, with the first on the battlefield since the opening
  hand. Holding them was right. The engine cannot know that; a review can say
  it, so "What the counts mean in this game" is one of the five sections.
- **Card text is part of the record (D22).** The same game's turn 2 read --
  one of two revealed Vodalian Hexcatchers was a copy, made by exiling
  Holographic Double in answer to Inquisition -- needs that card's text, and
  Holographic Double is newer than most training. So every card in the game
  and in your 60 is sent with its oracle text, and `card` is offered for
  anything else.
- **The record has no combat.** The log holds attack and block declarations
  (9 and 6 in the first session) that the record does not read yet, and it
  never says which ability was used or what dealt damage. In both long mock
  games damage could only be read from life totals. So the preamble lists what
  the record lacks, and the review must say what it could not tell instead of
  inventing a board.

The review's shape is fixed (D23): one sentence, then four `## ` sections in a
set order. "What to try" is where B4's notes will be proposed from, which is
why it is labelled an opinion from one game. A review is kept with its game
(D13) and "review again" replaces it; there are no follow-ups yet (D14).

Guardrail 10: `review_events` reads EVERYTHING it needs on the caller's
connection before it returns its iterator; the lookups the model asks for run
on a connection the stream opens through `connect`, and that connection is
`query_only` for the turn, so "a review never writes" is the database's rule.
The review is kept by the ROUTE, after the stream ends cleanly.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Callable, Iterator

from . import arenagame as AG

# Model calls in one review. A review reads a game already in its context, so
# it looks up a card or two at most (the mock's three games each needed one);
# six calls without an answer is a loop circling, and Ask's eight is sized for
# open questions about a whole deck.
REVIEW_MAX_STEPS = 6
# Thinking PLUS the review, per call. Not Ask's 6,144: a review runs at high
# effort (D15) over a whole game's record -- the Merfolk game is 22 turns --
# and `turn.py` measured a hard brief spending all of 8,192 on reasoning
# before writing a word. A truncated review is not kept, so the cap is set
# where a paid press does not end in nothing; it is a ceiling, not a spend.
REVIEW_MAX_TOKENS = 16384

SECTIONS = ("Turning points", "What the counts mean in this game",
            "What to try (an opinion from this one game)", "What the record can't tell")

REVIEW_TRUNCATED = ("The review hit the length limit and stopped early, so it wasn't kept. "
                    "Press Review again.")
REVIEW_CAPPED = ("The review needed more lookups than one review allows and stopped "
                 "before finishing, so it wasn't kept. Press Review again.")
NO_RECORD = "That game has no turn-by-turn record."

_PREAMBLE = """You are reviewing one Magic: the Gathering Arena game for the player who played it. They are a keen player, not a programmer: write plainly, in short sentences, and name cards exactly.

The engine recorded the game; you explain it. Use ONLY the record below and the card text given with it. A lookup's answer outranks your memory of a card.

WHAT THE RECORD HAS: the hand you kept and any mulligans; your hand as each of your main phases began (after your draw); what each player drew, played and cast, turn by turn; land drops; life at the end of each turn; your lands and the mana you spent; their hand when one of your spells revealed it, and the card you took from it; and the engine's two counts, "could have cast" and "held" (defined in the record).

{has_not}

Turn numbers are the record's: both players' turns are counted, so turn 2 may be your first. Always write them as "turn N" or "turns N–M".

Write the review in EXACTLY this shape, as plain text with these markdown heads and "- " bullets, and nothing else:

The game in one sentence, on the first line, with no heading.

## Turning points
3 to 6 bullets, each starting with **Turn N.** or **Turns N–M.** and saying what happened and why it mattered.

## What the counts mean in this game
Say which "could have cast" and "held" lines were mistakes and which were right in THIS game (a spare copy of a card already on the battlefield, a card with nothing to target, mana kept up for an instant). One bullet if there are none.

## What to try (an opinion from this one game)
0 to 2 bullets: your opinion, from this game only. Never turn one game into a claim about the deck; say that a pattern would need counting across many games. If nothing is worth trying, write: Too little happened to suggest anything.

## What the record can't tell
Bullets: what you could not tell from the record, and why.

A short game gets a short review. Stay under about 350 words."""

# What a record of each format has, for the paragraph above (game-memory B1b,
# D26-D29). Format 1 (B1) kept no combat; Chris's first live review of a loss
# "couldn't tell me what killed my creatures and planeswalker", because the
# model was told, rightly, never to describe combat as fact. Format 2 reads it
# from the log (P2: 35 of 35 checks on 7 games), so on those records combat IS
# fact and the old warning would throw it away.
_HAS_NOT = {
    1: "WHAT THE RECORD DOES NOT HAVE: attacks and blocks, targets, which ability of a card was used, "
       "what dealt any damage, their hidden cards and draws, and every option you had at every moment. "
       "Never claim a play was available beyond what the record shows, and never describe combat as "
       "fact: damage shows only as life totals. Where you cannot tell, say so in the last section.",
    2: "THIS RECORD ALSO HAS COMBAT AND CAUSES: what attacked and what it attacked, what blocked what, "
       "every point of damage with its source and target, what each spell and ability targeted, what "
       "destroyed, exiled or killed each card, which planeswalker abilities were used (by their loyalty "
       "cost: \"+1\", \"-2\"; the card text says which ability that is), and life gained or lost beyond "
       "damage with its source. These are facts: use them.\n\n"
       "WHAT THE RECORD DOES NOT HAVE: their hidden cards and draws, and every option you had at every "
       "moment. A creature that died to zero toughness has no named cause (a -X/-X spell cast that turn "
       "usually is it). Never claim a play was available beyond what the record shows. Where you "
       "cannot tell, say so in the last section.",
}


# Format 3 (D30) adds the board: every permanent, both sides, as each turn's
# main phase began. Said in one sentence on top of format 2's paragraph.
_HAS_BOARD = ("THIS RECORD ALSO HAS THE BOARD: every permanent on each side as each turn's main "
              "phase began, with power and toughness, loyalty, and whether it was tapped. "
              "Use it as fact.\n\n")


def preamble(record_format: int | None) -> str:
    """The preamble for a record of this format: 2 and later have combat, 3
    and later the board."""
    f = record_format or 1
    return _PREAMBLE.format(has_not=(_HAS_BOARD if f >= 3 else "") + _HAS_NOT[2 if f >= 2 else 1])


# The format-1 preamble under its old name, for anything that read it before B1b.
PREAMBLE = preamble(1)

LOOKUPS = """

LOOKING A CARD UP. You can call `card` with a card's exact name for its rules text. Use it for any card whose text is not given below or that you are unsure of, before you rely on what it does. The record already holds the game; do not look up what it says."""

TERMS = """HOW TO READ THE RECORD
- Life is at the end of each turn. Your hand is as your main phase began (after your draw). Lands are yours after your land drop that turn; mana spent is counted from the game's own payments.
- "Could have cast": a sorcery-speed card in your hand that you could still pay for with the lands left untapped as you passed the turn. Mana from anything other than a land is not counted, so a card can be missing from these lines but is never wrongly in them.
- "Held": an instant or flash card you kept in hand with the mana up for it. Usually a choice.
- "Could still cast": the same as "could have cast" for a card whose speed the engine doesn't know.
- Their draws are hidden, so they are counted, not named. "Their hand showed" is a hand one of your spells revealed; "took" is the card you chose from it.
- "Combat:" lines (when the record has combat) run in a combat's order: what attacked and what it attacked, what blocked what, then each hit. "Hit you for N" adds up one attacker's combat damage to a player. A token is named by its creature types ("Elf Warrior token").
- "Used X's +1" is a planeswalker ability, by its loyalty cost. "Died to X" and "was destroyed by X" name what did it."""

# What each event says. ACTS follow "You" / "They"; the others have the CARD
# as their subject and are sentences of their own -- MatchLog.svelte's words,
# so the model reads the game in the sentences the player sees.
_ACT = {"draw": "drew", "land": "played", "cast": "cast", "discard": "discarded",
        "took": "took", "sacrifice": "sacrificed", "mill": "milled", "seek": "sought",
        "put": "put", "return": "returned"}
_PASSIVE = {"died": "died", "destroy": "was destroyed", "exile": "was exiled",
            "countered": "was countered"}
_INTO = {"battlefield": " onto the battlefield", "graveyard": " into the graveyard",
         "exile": " into exile", "library": " into the library"}


def _name(c) -> str:
    return (c or {}).get("name") or "a card"


def _grouped(cards) -> str:
    """One name per card with a count: four Swamps read "Swamp ×4"."""
    order: list[str] = []
    n: dict[str, int] = {}
    for c in cards or []:
        k = _name(c)
        if k not in n:
            order.append(k)
            n[k] = 0
        n[k] += 1
    return ", ".join(k + (f" ×{n[k]}" if n[k] > 1 else "") for k in order)


def _permanent(p: dict) -> str:
    """One permanent as the model reads it: "Orcish Bowmasters 1/1",
    "Liliana of the Veil (loyalty 3)", "(tapped)" when it was."""
    s = _name(p.get("card"))
    if p.get("power") is not None and "Creature" in (p.get("types") or ""):
        s += f" {p['power']}/{p.get('toughness')}"
    if p.get("loyalty") is not None:
        s += f" (loyalty {p['loyalty']})"
    return s + (" (tapped)" if p.get("tapped") else "")


def _board(board: list) -> str:
    """Both sides of one turn's board (record 3, D30), each grouped like a
    hand: "yours: Swamp ×4, Hopeless Nightmare; theirs: Forest". Identical
    permanents (same name, stats and tapped state) share one ×N."""
    parts = []
    for who, label in (("you", "yours"), ("them", "theirs")):
        order, n = [], {}
        for p in board or []:
            if p.get("who") != who:
                continue
            k = _permanent(p)
            if k not in n:
                order.append(k)
                n[k] = 0
            n[k] += 1
        parts.append(f"{label}: " + (", ".join(k + (f" ×{n[k]}" if n[k] > 1 else "") for k in order)
                                    or "nothing"))
    return "; ".join(parts)


def _where(kind: str, zone: str | None, who: str) -> str:
    # Only a put, a return or a seek says where: a draw is always "into your hand".
    if kind not in ("put", "return", "seek"):
        return ""
    pos = "your" if who == "you" else "their"
    if zone == "hand":
        return f" to {pos} hand" if kind == "return" else f" into {pos} hand"
    if kind == "put":
        return _INTO.get(zone or "", "")
    if kind == "return":
        return f" to the {zone}" if zone else ""
    return ""


def _own(who) -> str:
    return "your" if who == "you" else "their"


def _onto(e: dict) -> str:
    """What an attack or a hit landed on: "you", or "your Liliana of the Veil"."""
    if e.get("target"):
        return f"{_own(e.get('target_who'))} {_name(e['target'])}"
    return "them" if e.get("target_who") == "them" else "you"


def _and(names: list[str]) -> str:
    """Names as "A", "A and B", "A, B and C", a repeat as "×2" (as a hand shows
    "Swamp ×3"): two tokens of one kind read "...token and ...token"."""
    n: dict[str, int] = {}
    for x in names:
        n[x] = n.get(x, 0) + 1
    one = [x + (f" ×{k}" if k > 1 else "") for x, k in n.items()]
    return one[0] if len(one) == 1 else ", ".join(one[:-1]) + " and " + one[-1]


def _told(events: list, e: dict) -> bool:
    """A target the same card's damage or removal already names."""
    src, tgt = _name(e.get("card")), _name(e.get("target"))
    return any(x is not e and (
        (_name(x.get("card")) == tgt and x.get("cause") and _name(x["cause"]) == src) or
        (x.get("kind") in ("damage", "combat_damage") and _name(x.get("card")) == src
         and x.get("target") and _name(x["target"]) == tgt)) for x in events)


def _restated(events: list, e: dict) -> bool:
    """An event that says again what the turn already said.

    11/20's Red Deck Wins game, turn 7: Monstrous Rage and Bulk Up each
    "went to the stack" twice beside their one cast, and each "targeted their
    Slickshot Show-Off" three times, one TargetSpec per trip to the stack. The
    page printed nine sentences where three were news. The RECORD keeps every
    event (an unknown zone-transfer category is `moved`, never dropped); only
    the telling skips:
    - a `moved` into the stack when the same player cast that card this turn
      (with no cast, "went to the stack" is the honest unknown and stays);
    - a `target` already said: same player, same card, same target.
    The Match log page (`MatchLog.svelte` `lines()`) skips the same two."""
    kind = e.get("kind")
    card = _name(e.get("card")) if e.get("card") else None
    if kind == "moved" and e.get("zone") == "stack":
        return any(x.get("kind") == "cast" and x.get("who") == e.get("who")
                   and x.get("card") and _name(x["card"]) == card for x in events)
    if kind == "target" and e.get("target"):
        key = (e.get("who"), card, e.get("target_who"), _name(e["target"]))
        for x in events:
            if x is e:
                return False
            if (x.get("kind") == "target" and x.get("target") and
                    (x.get("who"), _name(x.get("card")) if x.get("card") else None,
                     x.get("target_who"), _name(x["target"])) == key):
                return True
    return False


def _cause(e: dict):
    """A cause worth saying: not a card doing it to itself (a fetch land)."""
    c = e.get("cause")
    return c if c and _name(c) != _name(e.get("card")) else None


# How a removal reads with its cause, as on the page.
_BY = {"died": " to ", "destroy": " by ", "exile": " by ", "countered": " by "}


def _turn_lines(t: dict) -> list[str]:
    """A turn's events as sentences, the player whose turn it was first, in
    the order things happened (MatchLog.svelte `lines()`): hidden draws
    counted where they fell, their shown hand and your unused cards on lines
    of their own, and (record format 2) a combat line in a combat's order:
    attacks, blocks, then hits, a player's combat damage added up per
    attacker. Targets are said only when they are a card."""
    by: dict[str, dict] = {}
    seen, stuck, held, unused = [], [], [], []
    attacks, blocks, hits, fallen = [], [], [], []
    events = t.get("events") or []

    def fell(e) -> bool:
        # Killed in combat: said at the end of the combat line, after its hit.
        return e.get("kind") == "died" and bool(e.get("cause")) and any(
            x.get("kind") == "combat_damage" and _name(x.get("card")) == _name(e["cause"])
            and x.get("target") and _name(x["target"]) == _name(e.get("card")) for x in events)

    for e in events:
        kind, card = e.get("kind"), e.get("card")
        if fell(e):
            fallen.append(e)
            continue
        if kind == "seen":
            if card:
                seen.append(card)
            continue
        if kind in ("stuck", "held", "unused"):
            if card:
                {"stuck": stuck, "held": held, "unused": unused}[kind].append(card)
            continue
        if kind in ("attack", "block", "combat_damage"):
            {"attack": attacks, "block": blocks, "combat_damage": hits}[kind].append(e)
            continue
        if _restated(events, e):
            continue
        who = "them" if e.get("who") == "them" else "you"
        line = by.setdefault(who, {"parts": [], "after": []})
        own = "Your" if who == "you" else "Their"
        if kind == "draw" and not card:
            last = line["parts"][-1] if line["parts"] else None
            if isinstance(last, int):
                line["parts"][-1] = last + 1
            else:
                line["parts"].append(1)
            continue
        if kind == "activate":
            n = e.get("amount") or 0
            line["parts"].append(f"used {_name(card)}'s {'+' if n > 0 else '-' if n < 0 else ''}{abs(n)}")
            continue
        if kind == "damage":
            line["after"].append(f"{own} {_name(card)} dealt {e.get('amount')} to {_onto(e)}.")
            continue
        if kind == "target":
            if e.get("target") and not _told(t.get("events") or [], e):
                line["after"].append(f"{own} {_name(card)} targeted {_onto(e)}.")
            continue
        if kind == "life":
            n = e.get("amount") or 0
            if n:
                line["after"].append(f"{'You' if who == 'you' else 'They'} "
                                     f"{'gained' if n > 0 else 'lost'} {abs(n)} life "
                                     f"{'from' if n > 0 else 'to'} {_name(card)}.")
            continue
        if kind in _ACT:
            c = _cause(e) if kind in ("discard", "sacrifice") else None
            line["parts"].append(f"{_ACT[kind]} {_name(card) if card else 'a card'}"
                                 + _where(kind, e.get("zone"), who)
                                 + (f" to {_name(c)}" if c else ""))
            continue
        verb = _PASSIVE.get(kind) or (f"went to the {e['zone']}" if e.get("zone") else "moved")
        c = _cause(e) if kind in _BY else None
        tail = f"{_BY[kind]}{_name(c)}." if c else "."
        line["after"].append(f"{own} {_name(card)} {verb}{tail}" if card
                             else f"One of {own.lower()} cards {verb}{tail}")
    out = []
    order = ("them", "you") if t.get("whose") == "them" else ("you", "them")
    for who in order:
        line = by.get(who)
        if not line:
            continue
        parts = [("drew a card" if p == 1 else f"drew {p} cards") if isinstance(p, int) else p
                 for p in line["parts"]]
        said = (f"{'You' if who == 'you' else 'They'} {', '.join(parts)}." if parts else "")
        out.append(" ".join(x for x in (said, *line["after"]) if x))
    combat: list[str] = []
    groups: dict[tuple, list] = {}
    for a in attacks:
        groups.setdefault((a.get("who"), a.get("target_who"), _name(a.get("target")) if a.get("target") else ""),
                          []).append(a)
    for g in groups.values():
        combat.append(f"{'You' if g[0].get('who') == 'you' else 'They'} attacked {_onto(g[0])} with "
                      f"{_and([_name(a.get('card')) for a in g])}.")
    for b in blocks:
        tgt = f"{_own(b.get('target_who'))} {_name(b['target'])}" if b.get("target") else "an attacker"
        combat.append(f"{_own(b.get('who')).capitalize()} {_name(b.get('card'))} blocked {tgt}.")
    to_player: dict[tuple, list] = {}
    for h in hits:
        if h.get("target"):
            combat.append(f"{_own(h.get('who')).capitalize()} {_name(h.get('card'))} dealt "
                          f"{h.get('amount')} to {_onto(h)}.")
            continue
        k = (h.get("who"), _name(h.get("card")), h.get("target_who"))
        to_player.setdefault(k, [h, 0])[1] += h.get("amount") or 0
    for (who, name, tw), (h, n) in to_player.items():
        many = sum(1 for a in attacks if a.get("who") == who and _name(a.get("card")) == name)
        combat.append(f"{_own(who).capitalize()} {name}{f' ×{many}' if many > 1 else ''} "
                      f"hit {'them' if tw == 'them' else 'you'} for {n}.")
    for e in fallen:
        combat.append(f"{_own(e.get('who')).capitalize()} {_name(e.get('card'))} died.")
    if combat:
        out.append("Combat: " + " ".join(combat))
    if seen:
        out.append(f"Their hand showed: {_grouped(seen)}.")
    if stuck:
        out.append(f"Could have cast: {_grouped(stuck)}.")
    if held:
        out.append(f"Held: {_grouped(held)}.")
    if unused:
        out.append(f"Could still cast: {_grouped(unused)}.")
    return out


def record_text(g: dict) -> str:
    """The game `arenagame.game` returns, as the plain text the model reads:
    the terms once, a header, the hand kept, then every turn."""
    deck = (g.get("deck") or {}).get("name") or g.get("deck_name") or "your deck"
    opp = g.get("opponent") or "a deck not named yet"
    seat = {True: "on the play", False: "on the draw"}.get(g.get("on_play"), "on the play or draw (not recorded)")
    bo = g.get("bo") or 1
    result = {True: "you won", False: "you lost"}.get(g.get("won"), "the result isn't recorded")
    quit_ = {"you": "you conceded", "them": "they conceded"}.get(g.get("conceded") or "")
    how = quit_ or ("it ended in play" if g.get("ended") == "game" else "")
    turns = g.get("turns")
    rows = g.get("turn_rows") or []
    first = rows[0]["whose"] if rows else None

    out = [TERMS, "", "THE GAME",
           f"Your deck: {deck}. You faced: {opp}.",
           f"You were {seat}. " + ("Best-of-one." if bo == 1 else f"Game {g.get('n')} of a best-of-three.")]
    if turns:
        out.append(f"{turns} turns, counting both players' turns"
                   + (f" (turn 1 was {'yours' if first == 'you' else 'theirs'})." if first in ("you", "them") else "."))
    out.append(f"Result: {result}" + (f"; {how}" if how else "") + "."
               + (f" Life when it ended: you {g['life_you']}, them {g['life_them']}."
                  if g.get("life_you") is not None else ""))
    mull = sum(1 for k in (g.get("keeps") or []) if k == "mulligan") or g.get("mulligans") or 0
    out.append(f"Mulligans: {mull or 'none'}." + (f" You kept: {_grouped(g['opening'])}."
                                                  if g.get("opening") else ""))
    if g.get("gaps"):
        out.append("The engine couldn't follow every turn of this game, so some events "
                   "may be missing below.")
    out += ["", "TURN BY TURN"]
    for t in rows:
        mine = t.get("whose") == "you"
        head = f"Turn {t['turn']} ({'yours' if mine else 'theirs' if t.get('whose') == 'them' else 'whose is unknown'})."
        if t.get("life_you") is not None:
            head += f" Life at the end: you {t['life_you']}, them {t['life_them']}."
        if mine and t.get("lands") is not None:
            lands = t["lands"] + sum(1 for e in t.get("events") or []
                                     if e.get("who") == "you" and e.get("kind") == "land")
            head += f" You had {lands} {'land' if lands == 1 else 'lands'} and spent {t.get('spent_you') or 0} mana."
        elif not mine and t.get("spent_you"):
            head += f" You spent {t['spent_you']} mana during their turn."
        out.append(head)
        if t.get("hand") is not None:
            # Read as your first main phase began: after the draw, before the land.
            out.append(f"  Your hand as your main phase began: {_grouped(t['hand']) or 'empty'}.")
        if t.get("board") is not None:
            out.append(f"  On the battlefield as the main phase began: {_board(t['board'])}.")
        out += ["  " + s for s in _turn_lines(t)]
    if g.get("life_you") is not None:
        out.append(f"The game ended with you on {g['life_you']} and them on {g['life_them']}"
                   + (f", when {quit_}." if quit_ else "."))
    return "\n".join(out)


# ------------------------------------------------------------------- context

def _played(conn: sqlite3.Connection, deck_cards: str | None) -> tuple[list[str], list[dict]]:
    """Your 60 as played (`arena_match.deck_cards`), named, and its cards."""
    deck = json.loads(deck_cards or "{}")
    ids = [int(k) for z in ("main", "side") for k in (deck.get(z) or {})]
    named = AG._cards(conn, ids)
    lines, cards = [], []
    for zone, label in (("main", "YOUR DECK AS PLAYED"), ("side", "YOUR SIDEBOARD")):
        got: dict[str, int] = {}
        for k, q in (deck.get(zone) or {}).items():
            c = named.get(int(k)) or {"name": f"#{k}", "oracle_id": None}
            got[c["name"]] = got.get(c["name"], 0) + int(q)
            if c.get("oracle_id"):
                cards.append({"oracle_id": c["oracle_id"], "name": c["name"]})
        if got:
            total = sum(got.values())
            lines.append(f"{label} ({total} cards): "
                         + ", ".join(f"{q} {n}" for n, q in sorted(got.items())) + ".")
    return lines, cards


def _opponent(conn: sqlite3.Connection, field_ref: int | None) -> list[str]:
    """What you know of the deck you faced, when you have named it: its cards
    seen across your games (`field_deck.cards`, quantity 0 = seen, uncounted)."""
    from .arenalog import UNPLACED
    if not field_ref:
        return []
    r = conn.execute("SELECT name, cards FROM field_deck WHERE id=?", (field_ref,)).fetchone()
    if not r or r[0] in (None, UNPLACED):
        return []
    seen = []
    for c in json.loads(r[1] or "[]"):
        if (c.get("zone") or "main") != "main" or not c.get("name"):
            continue
        q = int(c.get("quantity") or 0)
        seen.append(f"{q} {c['name']}" if q > 0 else c["name"])
    if not seen:
        return []
    return [f"THEIR DECK, as you named it: {r[0]}. Its cards you have seen across your "
            f"games (a count where one is known): {', '.join(sorted(set(seen)))}."]


def _game_cards(g: dict) -> list[dict]:
    out = list(g.get("opening") or [])
    for t in g.get("turn_rows") or []:
        out += t.get("hand") or []
        out += [e["card"] for e in t.get("events") or [] if e.get("card")]
    return out


def _card_text(conn: sqlite3.Connection, oids: list[str]) -> str:
    """Oracle text for every card in the game and the 60: cost, type, stats,
    rules, faces included (3,221 cards keep theirs only in `card_face`)."""
    from . import cardtext as CT
    if not oids:
        return ""
    out = ["CARD TEXT for every card in this game and in your deck, from the card "
           "database. It overrides anything you remember."]
    for i in range(0, len(oids), 500):
        part = oids[i:i + 500]
        for name, cost, type_line, text, p, t, loy in conn.execute(
                f"""SELECT c.name, {CT.cost_sql("c")}, c.type_line,
                           {CT.text_sql("c", names=True)}, c.power, c.toughness, c.loyalty
                    FROM card c WHERE c.oracle_id IN ({','.join('?' * len(part))})
                    ORDER BY c.name""", part):
            bits = [name, cost or "", type_line or ""]
            if p is not None and t is not None:
                bits.append(f"{p}/{t}")
            if loy:
                bits.append(f"loyalty {loy}")
            out.append("- " + " — ".join(b for b in bits if b))
            if text:
                out.append("    " + " / ".join(text.splitlines()))
    return "\n".join(out)


def context(conn: sqlite3.Connection, match_id: str, n: int) -> dict:
    """Everything a review needs, read NOW (guardrail 10). Raises LookupError
    for a game with no record.

    {system, messages, fmt, bo, cards}: `system` is Anthropic-style text
    blocks, the static preamble first and cached, then the game and the card
    text, each cached: "review again" re-reads them at cache rates. `cards`
    are BrewCardRefs ({oracle_id, name}) for every card in the game and the
    60, so the page can turn names in the review into links."""
    g = AG.game(conn, match_id, n)
    if g is None:
        raise LookupError(NO_RECORD)
    m = conn.execute("SELECT deck_cards, field_ref FROM arena_match WHERE match_id=?",
                     (match_id,)).fetchone()
    deck_lines, deck_cards = _played(conn, m[0] if m else None)
    game = [record_text(g), ""] + deck_lines + _opponent(conn, m[1] if m else None)
    refs: dict[str, str] = {}
    for c in _game_cards(g) + deck_cards:
        if c and c.get("oracle_id"):
            refs.setdefault(c["oracle_id"], c["name"])
    # Cached per record format: every format-2 review shares one preamble.
    system = [{"type": "text", "text": preamble(g.get("record")), "cache_control": {"type": "ephemeral"}},
              {"type": "text", "text": "\n".join(game).strip(),
               "cache_control": {"type": "ephemeral"}}]
    text = _card_text(conn, sorted(refs))
    if text:
        system.append({"type": "text", "text": text, "cache_control": {"type": "ephemeral"}})
    return {"system": system,
            "messages": [{"role": "user", "content": "Review this game."}],
            "fmt": g.get("format") or "historic", "bo": g.get("bo") or 1,
            "cards": [{"oracle_id": o, "name": nm}
                      for o, nm in sorted(refs.items(), key=lambda x: x[1])]}


# ------------------------------------------------------------------- the turn

def review_events(conn: sqlite3.Connection, match_id: str, n: int, provider, *,
                  connect: Callable[[], sqlite3.Connection] | None = None) -> Iterator[dict]:
    """The review as the SSE contract's own dicts, on the engine's tool loop:
    `{"delta"}`, `{"thinking"}`, `{"tool", "summary"}`, `{"stage": "retry",
    "provider"}` from a chain, and an `{"error"}` after the text when it was
    cut off. Never `done`: that is the route's, which also keeps the review.

    The context is read HERE, on `conn`, before the iterator is returned; a
    game with no record raises LookupError now, not mid-stream. Lookups run on
    `connect()`'s connection (the route opens it on the pinned stream thread),
    `query_only` for the whole turn. With no `connect`, they borrow `conn`,
    read-only for the turn and given back as it was."""
    plan = context(conn, match_id, n)
    return _stream(provider, plan, connect or (lambda: conn), own=connect is not None)


def _stream(provider, plan: dict, connect, own: bool) -> Iterator[dict]:
    from .advisor import whole_turn
    conn = connect()
    was = conn.execute("PRAGMA query_only").fetchone()[0]
    conn.execute("PRAGMA query_only = ON")
    try:
        yield from whole_turn(provider, lambda p: _attempt(p, plan, conn))
    finally:
        if own:
            conn.close()
        else:
            conn.execute(f"PRAGMA query_only = {1 if was else 0}")


def _attempt(provider, plan: dict, conn: sqlite3.Connection) -> Iterator[dict]:
    """ONE provider's run at the review."""
    from . import tools as T
    from . import turn as TN
    if getattr(provider, "tool_events", None) is None:
        return (yield from _plain(provider, plan))
    system = [{**plan["system"][0], "text": plan["system"][0]["text"] + LOOKUPS},
              *plan["system"][1:]]
    ctx = T.Ctx(conn=conn, deck_id=0, fmt=plan["fmt"], bo=plan["bo"])
    out = yield from TN.run(
        provider, system, [{"role": m["role"], "text": m["content"]} for m in plan["messages"]],
        ctx, ["card"], max_steps=REVIEW_MAX_STEPS, max_tokens=REVIEW_MAX_TOKENS,
        summarize=lambda name, args: TN.summary(name, args, conn, plan["fmt"]))
    spoke = any((m.get("text") or "").strip() for m in out.transcript
                if m.get("role") == "assistant")
    if out.truncated:
        yield {"error": REVIEW_TRUNCATED}
    elif out.capped:
        yield {"error": REVIEW_CAPPED}
    elif not spoke:
        # Nothing said: let a chain try its next provider.
        raise RuntimeError("the AI produced no review")
    return out


def _plain(provider, plan: dict) -> Iterator[dict]:
    """A provider with no tool seam (a test double, a future provider): one
    call over the same context, no lookups, and not told of any."""
    from .advisor import events
    cut = said = False
    for ev in events(provider, plan["system"], plan["messages"], REVIEW_MAX_TOKENS):
        kind = ev.get("type")
        if kind == "truncated":
            cut = True
        elif kind == "thinking":
            if ev.get("text"):
                yield {"thinking": ev["text"]}
        elif ev.get("text"):
            said = said or bool(ev["text"].strip())
            yield {"delta": ev["text"]}
    if cut:
        yield {"error": REVIEW_TRUNCATED}
    elif not said:
        raise RuntimeError("the AI produced no review")
    return None


# ------------------------------------------------------------------ kept (D13)

def keep(conn: sqlite3.Connection, match_id: str, n: int, text: str,
         model: str | None = None) -> dict:
    """Keep a finished review with its game, replacing any earlier one."""
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("""INSERT INTO arena_review (match_id, game, at, model, text) VALUES (?,?,?,?,?)
                    ON CONFLICT(match_id, game) DO UPDATE
                    SET at=excluded.at, model=excluded.model, text=excluded.text""",
                 (match_id, n, at, model, text))
    conn.commit()
    return {"text": text, "at": at, "model": model}


def kept(conn: sqlite3.Connection, match_id: str, n: int) -> dict | None:
    """ArenaReview: the review kept with this game, or None."""
    r = conn.execute("SELECT text, at, model FROM arena_review WHERE match_id=? AND game=?",
                     (match_id, n)).fetchone()
    return None if r is None else {"text": r[0], "at": r[1], "model": r[2]}
