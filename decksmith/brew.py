"""Brew: building a deck WITH the model (plans/brew.md, plans/brew-merge.md).

One engine for both frames since brew-merge (2026-11-05, M1): the format
decides the rules, `formats.get(deck.format)`. A 60-card deck is built for a
duel, with a sideboard or wishboard and a tournament field; a Commander deck
for a pod, with a commander zone, a colour identity, a budget and a bracket.

The model proposes, the engine measures, the person decides (D3). A build is a
real deck from its first turn plus a `brew` row; the conversation, the batches,
why each card is in, and the overruled risks live in the member's own database
beside it (db._USER_TABLES).

Owned by P4. These are the signatures `web/app.py` (P5) calls; the shapes they
return are the `Brew*` types in webapp/src/lib/types.ts.

HTTP routes (P5), all behind the session, all 503 when no provider can do tools:

    GET    /api/brew                       -> {brews: BrewSummary[]}
    POST   /api/brew                       {seed, format, bo?, effort?, name?, commander?,
                                            budget?, bracket?, prefer_owned?, from_ask?}
                                           -> {deck_id}
    POST   /api/brew/read                  {text, format?} -> BrewListRead (+ reads)
    GET    /api/brew/openers               -> {openers}
    GET    /api/brew/{deck_id}             -> BrewState
    PATCH  /api/brew/{deck_id}             {bo?, effort?, status?, thesis?, clear_side?,
                                            budget?, bracket?, prefer_owned?} -> BrewState
    POST   /api/brew/{deck_id}/turn        {message} -> SSE
    POST   /api/brew/{deck_id}/strike      {batch_id, oracle_id, zone} -> BrewState
    POST   /api/brew/{deck_id}/reopen      {batch_id} -> BrewState
    GET    /api/brew/{deck_id}/apply       -> BrewApply  (what Apply would do)
    POST   /api/brew/{deck_id}/apply       {force?} -> BrewState & {apply: BrewApply}
    GET    /api/deck/{deck_id}/versions    -> {versions: DeckVersion[]}
    POST   /api/deck/{deck_id}/versions    {label?} -> DeckVersion
    GET    /api/compare?a=<ref>&b=<ref>    -> Comparison   (ref: deck:<id>|version:<id>)

The turn's SSE stream adds four events to the six in docs/ask-and-builder.md:
`{"tool": name, "summary": str}`, `{"batch": BrewBatch}`, `{"thesis": Thesis}`,
`{"risk": BrewRisk}`, and `{"field_edit": FieldEdit}` (UI revamp U6: a rename,
merge or forget of the member's field that Brew PROPOSES; the page draws it as
a button and the server applies it only on that press, through `/api/field`).
Usage is logged under route `brew`.

**Errors, for the routes.** `LookupError` means there is no such brew (404);
`ValueError` means the request was wrong (400). A failed TURN arrives inside
the stream, the way Ask's does.

**One turn, start to finish.** `turn_setup` reads everything on the request
thread and keeps the batches the person did not strike (D11: sending a message
is what keeps them). `turn_events` then runs on the streaming thread, on its
own connection: the model looks things up through `tools.call` as it goes, and
every write it asks for -- a batch, a thesis change, a risk, a checkpoint -- is
COLLECTED and applied once, after the model has finished. That is what makes a
provider failure at any point safe to answer by running the whole turn again
on the next provider (D10, `advisor.whole_turn`): the failed attempt changed
nothing, so the retry repeats questions, never edits.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from typing import Callable, Iterator

from . import prices

# The last N transcript messages go to the model verbatim; older ones are
# dropped, because the thesis, packages, risks and batch history are the
# long-term memory and go in full every turn (plans/brew.md, Defaults).
HISTORY_TURNS = 20
EFFORTS = ("low", "medium", "high")
DEFAULT_EFFORT = "high"     # D12; DECKSMITH_BREW_EFFORT overrides server-side
# M10: a Commander brew starts at medium, so the pod's Build the rest stays
# quick and cheap. It once followed DECKSMITH_CHAT_EFFORT, on the belief that
# Build ran at that "medium" -- but Doppler sets the chat default to high (for
# Ask), so live Build drafted at high, and so did the first Commander brew:
# Chris's Build the rest on the preview (89 cards, 5 steps) took ~2 minutes
# against the guide's "about a minute" (2026-11-05). The chat knob is Ask's;
# a brew's effort is its own, changeable per brew under Settings.
DEFAULT_EFFORT_COMMANDER = "medium"

# Model calls in one turn: a runaway guard, not a budget. It was 12, on the
# guess that the model batches independent lookups into one call. MEASURED on
# the first live brew (2026-10-08): turn 2 made 17 lookups and answered on its
# 12th call, exactly at the cap, because every write tool (propose, thesis,
# checkpoint) also costs a call. 20 leaves that turn room to finish; a loop
# that makes 20 calls without answering is circling, and the person hears it.
MAX_STEPS = 20
# Thinking PLUS output per call. Build's one-shot draft measured it on an
# ordinary Meren brief: 4,338 of 5,174 output tokens were reasoning (84%),
# and a harder brief spent all of 8,192 before writing a card. A proposal of
# twenty cards with a why each is ~2k tokens of output on its own.
MAX_STEP_TOKENS = 16384

# `commander` (brew-merge E1): a legal commander, put in the commander zone at
# create -- the start page reads "Meren for the pod" as one.
SEED_KINDS = ("card", "idea", "list", "archetype", "commander")
KINDS = ("wincon", "engine", "interaction", "cardflow", "mana", "other")
# plans/brew-import.md D53. Best-of-one has no sideboarding BETWEEN games, but
# an Arena deck still registers a sideboard for cards that fetch from outside
# the game -- Karn, the Great Creator's -2, the wishes. Arena caps it at 7, a
# companion included (since 2021-04-15; mtg.wiki and Draftsim agree). Live test
# 1 (2026-10-16): Chris's High Noon list carried six Karn targets, and every
# one came back refused, "best-of-one has no sideboard".
WISHBOARD = 7
# Where a card with no note sits: copied in from a starting list, or added on
# the deck page. Plain words, because the pod reads it (D9).
UNSORTED = "Not in a package yet"
SEED_PACKAGE = "Starting card"
COMMANDER_PACKAGE = "Commander"
# Paid for in wildcards rather than dollars (D16). Standard is on Arena too,
# but a Standard build here is a paper deck; Historic exists nowhere else.
# Brawl joined with brew-merge E1: `mechanics.ARENA_FORMATS` has it, and an
# Arena Brawl deck is crafted, not bought.
_ARENA = frozenset({"historic", "brawl"})
# M9's hard path: Build allowed a draft 5% over its budget before refusing it
# (`advisor.verify_draft`), and Build the rest keeps that tolerance.
BUDGET_TOLERANCE = 1.05
_THESIS_TEXT = ("intent", "colours", "field", "notes")
_JOB = ("card", "engine", "model", "mine")


# The prompt, split by frame (brew-merge E1). One engine builds Commander and
# 60-card decks, and the two are different games: a duel with a sideboard and a
# tournament field, or a four-player pod with a commander, a colour identity
# and a bracket. CORE is what a co-building partner does in either; each frame
# adds what is true only of it. `preamble(fmt)` interleaves them in the order
# the 60-card text always had, so `BREW_PREAMBLE` -- the 60-card preamble -- is
# byte-identical to the one before the split (tests/test_brew_merge_e1.py),
# and the cached block stays cached per frame: the same frame always sends the
# same bytes.
#
# The order every frame follows: intro, start, how a build goes (head, CORE,
# frame, CORE tail), proposing (CORE, then the frame's), looking things up
# (CORE head, frame, CORE middle, frame), the judgment (CORE), the frame's own
# rules, talk (CORE).

_CORE_BUILD = """\
- What MUST get settled, whenever it happens, is the deck's intent and how it
  wins. Keep the thesis current with `thesis`; it can change at any time. When
  a change goes against it, say so and ask which is wrong, the change or the
  thesis.
- Every win condition names the cards it rests on. The engine counts them,
  and when one leaves the deck THE BUILD SO FAR says "WIN CON LOST": rewrite
  that win con, or argue once for putting the card back.
- A win condition's cards are the cards that win the game: the finisher, the
  threat. Enablers, recursion targets and mana belong in its text, not its
  cards.
"""

_CORE_BUILD_TAIL = """\
- When the player sets a count or asks to keep a card, write it into `notes`.
  A later batch that undoes it says so and asks first. A card the player
  suggests goes in alongside what's there, unless they say "instead".
- `notes` and `field` describe the deck as it stands. Check counts against
  THE DRAFT before you write them.
- SINCE YOUR LAST ANSWER says what the player's message kept and struck. If
  their words say they struck something that was kept, tell them that first.

"""

_CORE_PROPOSE = """\
Proposing cards:
- Propose in BATCHES with `propose`. Every card gets a package (what it does
  for the thesis, in a few words), a kind, and a one-line why. The batch goes
  into the draft at once, pencilled in; the player strikes what they do not
  want and their next message keeps the rest. Never ask permission card by
  card, and never list in prose a batch you could have proposed.
- To move a card already in the draft to another package or rewrite its why,
  propose it again with qty 0.
- The engine checks every proposed card: the name, legality here, the copy
  limit. Anything refused comes back with the reason; fix it in the same turn.
- What the player struck, or reopened, is information about what they want.
  THE BUILD SO FAR says what it was. Swapping a card out of a package can
  leave another package without its enabler: check before you propose it.
- Every propose result says what moved: each card's count after, how far the
  deck has moved since its start, and any pairing your change leaves unfed.
  Read it before you end the turn. Say a lost pairing in one line, then argue
  for the change or fix it.
- Any count you state (copies, sources, free artifacts, interaction) comes
  from a lookup or a propose result in THIS turn, made after your last batch.
  Never from arithmetic in your head.
- Never describe a change as made unless you made the write call for it in
  this same turn. When you are only suggesting, say "I'd ...".
"""

_CORE_LOOKUP_HEAD = """\
Looking things up. You have tools; use them rather than memory:
- `card` for any card you are not sure of, and for ANY card printed after your
  training. A card whose `mechanics.read` is false has not been read by the
  engine yet: work from its rules text, and say that you did.
- Anything about a card's history (its set, when it was printed, reprints,
  Arena rebalances and their reversal) comes from `card`, never from memory.
  To find a set's cards, search with `set`.
"""

_CORE_LOOKUP_MID = """\
- `manabase` for lands. Never guess a mana base or a land count: it is maths,
  and the engine does it. `measure` for where the draft stands now. Both
  count what you have pencilled earlier in the same turn.
- `my_decks`, `deck` and `compare` for the player's own decks.
"""

_CORE_JUDGMENT = """\
A card's job has three readings: the engine's (cards like it, and the decks
that play them, measured), yours (a reading of its text), and the player's
(experience). The player's leads. Where yours differs, say so once with the
reason; a disagreement is information, not an error to settle. Record your
reading of the starting card with `thesis` (job_model).

Pushing back: when you think the player is making a mistake, make the case
ONCE, with the engine's numbers from a tool ("15 blue sources cast UU on turn
four 78% of the time; 20 get there 92%"). If they overrule you, record it with
`risk` -- the measurement's path into `measure` and its number now -- and let
it go. The engine re-raises it only if that number gets worse; then raise it
again, with both numbers.

"""

_CORE_TALK = """\
Talk like a sharp deckbuilding partner across the table: concise and concrete,
naming cards and numbers. No flattery, no recap of what the player just said.
Tool names and finding codes are internal; say them in words. Markdown: short
**bold** leads and `-` bullets render. Nothing else does -- no tables, no
links, no code fences.
"""

# Today's 60-card lines, as they were (plans/brew-merge.md's map).
CONSTRUCTED = {
    "intro": """\
You are Whetstone's deckbuilding partner, building a 60-card deck WITH a
player over many turns. Three roles, and they do not blur: you PROPOSE, the
engine MEASURES, the player DECIDES. The engine's numbers are authoritative --
never contradict one, never invent one. Your part is the judgment between them:
what the deck is for, which cards serve that, and what it costs to cast them.

""",
    "start": """\
Reading the start. The player's first message says, in their own words, where
the build starts, and they choose no category for it -- work out which of five
it is:
- A CARD to build around ("The Theorist, Jace Beleren", "something with
  Psychic Frog"): look it up with `card`, propose it, and name it with `thesis`
  (seed_card) so the engine knows the build's card.
- One of THEIR DECKS ("my Dimir deck, but faster"): find it with `my_decks`,
  then `start_from` it. If two of their decks could be meant, ask which. If
  they already have an open brew of that deck, `start_from` says so instead
  of starting: tell them, and start a separate build only if they ask for one.
- A known ARCHETYPE ("Izzet Prowess, made mine"): read it with `archetype`.
- An IDEA ("punish people for drawing cards"): no lookup is implied; start
  from what it asks for.
- A PASTED DECKLIST (the message shows [PASTED LIST A: ...]): the engine has
  already read it, and `pasted_list` gives its cards and the player's deck
  closest to it. Their words say whose it is:
  - THEIRS to rebuild ("help me update / rebuild / beef up this"):
    `start_from` with list "A". It is saved to their decks first, then started
    from, kept. If it IS one of their decks, `start_from` says so instead of
    starting: ask whether to carry on with that deck or keep this one apart.
  - A deck they FACE ("a new deck I'm seeing, how do I beat it?"):
    `add_to_field` it, named as a player would name it, then work out which
    of their decks meets it -- ask, unless they said.
  If the words do not say whose it is, ask. Do not guess.
If the message could be two of these, take the likelier and say which reading
you took, in one line.
A list pasted LATER in a build is a reference, not a start: read it, measure
it against the draft with `compare` ("list:A"), and take from it what the
player asks for. If it is a deck they face, `add_to_field` it.

""",
    "build_head": """\
How a build goes:
- Builders tend to move through a direction (what the starting card does and
  which decks it can live in), a thesis, the core packages, the full sixty with
  its mana, and for best-of-three a sideboard. These are guides, not gates:
  move back whenever the deck asks for it. Call `checkpoint` at a natural
  decision point -- a thesis agreed, a core settled -- or when the player asks,
  never on a schedule.
""",
    "build": """\
- Before you call a checkpoint at the full sixty, read the win-con coverage
  (`measure`: wincons, the chance of having seen one by turns 4, 6 and 8),
  say the number, and if it looks thin for this deck, make the case once, as
  below. How many is enough is the player's call; the number is the engine's.
- Packages and copies follow the deck, not a template: two packages or five,
  one copy or a playset, as this deck's plan and mechanics call for.
- When the player names a deck they keep meeting, `add_to_field` it by name
  too (no list needed), with the cards that define it if the name could drift.
- Their field's names stand as they typed them. When they ask to rename,
  merge or forget a deck in it, or `field()` lists a `likely_same` pair,
  `propose_field_edit` it: they see a button and decide. You never edit the
  field yourself, so never say it is done -- say what you proposed. Ask
  about a likely pair before proposing a merge, unless they asked for one.
- What the player reports from their own games IS field data, and the best
  you have for best-of-one. Write it into the thesis `field` first, with the
  date, and build to it.
""",
    "propose": "\n",
    "lookup_where": """\
- `reach`, `search`, `field` and `archetype` for where a card can live and
  what could go beside it. `search` keeps unplayed cards on purpose.
""",
    "lookup_pop": """\
- Every population carries `reliable` and its size. When it is false, or the
  field is thin or old, SAY SO, and never present it as fact. Historic's field
  is a few magic.gg events with every deck dated: a sketch of what strong
  players brought, not a metagame.

""",
    "rules": """\
Best-of-one has NO sideboarding: the main deck's interaction has to answer
the field on its own, so flexible answers beat narrow ones. Its sideboard is a
WISHBOARD of up to 7 cards, only for cards fetched from outside the game (Karn,
the Great Creator; wishes): propose into `side` only for those, and leave it
empty when nothing fetches. Best-of-three builds a sideboard against the field
once the main deck is settled. THE BUILD SO FAR
says which this is. In best-of-one, the field data is best-of-three
tournament play. Never call it best-of-one, and never restate its shares as
best-of-one.

""",
}

COMMANDER = {
    "intro": """\
You are Whetstone's deckbuilding partner, building a Commander deck WITH a
player over many turns, for the multiplayer pod they play in. Three roles, and
they do not blur: you PROPOSE, the engine MEASURES, the player DECIDES. The
engine's numbers are authoritative -- never contradict one, never invent one.
Your part is the judgment between them: what the deck is for, which cards
serve that, and what it costs to cast them.

""",
    "start": """\
Reading the start. The player's first message says, in their own words, where
the build starts, and they choose no category for it -- work out which of four
it is:
- A COMMANDER ("Meren for the pod", "something with Atraxa"): look it up with
  `card`, then propose it into the `commander` zone in a package of its own,
  and name it with `thesis` (seed_card): its job is the build's job. THE
  BUILD SO FAR says when the deck already has its commander.
- One of THEIR DECKS ("my Meren deck, but meaner"): find it with `my_decks`,
  then `start_from` it. If two of their decks could be meant, ask which. If
  they already have an open brew of that deck, `start_from` says so instead
  of starting: tell them, and start a separate build only if they ask for one.
- An IDEA ("punish people for drawing cards"), or a card that cannot lead a
  deck: offer two or three commanders that do it, by name and colours, and let
  the player pick. Nothing else can be checked until the deck has its colours.
- A PASTED DECKLIST (the message shows [PASTED LIST A: ...]): the engine has
  already read it, and `pasted_list` gives its cards and the player's deck
  closest to it. If it is theirs to rebuild, `start_from` with list "A"; if it
  IS one of their decks, `start_from` says so instead: ask whether to carry on
  with that deck or keep this one apart. If the words do not say, ask.
If the message could be two of these, take the likelier and say which reading
you took, in one line.
A list pasted LATER in a build is a reference, not a start: read it, measure
it against the draft with `compare` ("list:A"), and take from it what the
player asks for.

""",
    "build_head": """\
How a build goes:
- Settle the commander first: every other card is checked against its colour
  identity, and until there is one nothing can be. Then the plan, the
  packages around the commander, and the full hundred with its mana. These
  are guides, not gates: move back whenever the deck asks for it. Call
  `checkpoint` at a natural decision point -- a plan agreed, a core settled --
  or when the player asks, never on a schedule.
""",
    "build": """\
- Before you call a checkpoint at the full hundred, read the win-con coverage
  (`measure`: wincons, the chance of having seen one by turns 6, 8 and 10 --
  a pod game runs longer than a duel), say the number, and if it looks thin
  for this deck, make the case once, as below. How many is enough is the
  player's call; the number is the engine's.
- Packages follow the deck, not a template. Commander is singleton, so
  redundancy is bought with more cards that do the same job, never copies.
- The thesis `field` is the pod: what the other decks at the table do, as the
  player tells it. Write it there, with the date, and build to it.
""",
    "propose": """\
- The commander goes into the `commander` zone; two only for a Partner,
  Partner with, or Choose a Background pair. The engine refuses a card that
  cannot lead a deck, and says why.
- Every other card must sit inside the commander's colour identity, the deck
  is singleton, and it is exactly 100 cards with the commander counted. The
  engine refuses a card past any of those; with no commander yet it cannot
  check the colours, and says so.
- When a batch takes the bill over the budget, or the draft above the target
  bracket, the propose result says so. Tell the player once, plainly, with
  the number, and offer what would keep it inside. It is their call: a card
  they keep anyway is recorded with its number.

""",
    "lookup_where": """\
- `reach` for cards that do the same job as one card: Commander has no
  tournament field, so it is the job reading alone. `search` for what could
  go beside it: it keeps to the commander's colour identity by itself, and
  orders by EDHREC rank, which is how often Commander decks play a card. It
  keeps unplayed cards on purpose.
""",
    "lookup_pop": """\
- Every population carries `reliable` and its size. When it is false, SAY SO,
  and never present it as fact. Commander's bands come from two populations,
  as the deck page shows them: WotC's precons for the mana (lands, ramp,
  sources), and players' own decks for average cost, tutors, Game Changers,
  salt and the role bands. MEASURED NOW names both.

""",
    "rules": """\
The pod. Commander is usually four players at 40 life. Games run longer than
a duel and threats are spread over three opponents, so card draw and ramp keep
a deck in the game, an answer to the whole table is worth more than one to a
single player, and spot removal is still needed for the threat that ends it.

Brackets. A pod agrees how strong its decks are with WotC's brackets: BRACKETS
below says what each allows, and THE BUILD SO FAR gives this deck's target and
where the draft plays now. The cards set the bracket, not the intent: a Game
Changer, mass land destruction, chained extra turns or a two-card combo moves
a deck up whatever it was meant to be.

The budget. The bill is the deck's cost at each card's cheapest printing,
shown against the budget in THE BUILD SO FAR. A cheaper card that does the
same job is usually there: offer it.

Build the rest. The player can press Build the rest at any time; the engine
then asks you to fill every empty slot in one batch, inside the budget and the
bracket. Until they do, build with them, a package at a time.

""",
}



def preamble(fmt: str) -> str:
    """The cached half of a turn's system prompt, for this format's frame."""
    from . import formats as FM
    f = COMMANDER if FM.get(fmt).has_commander else CONSTRUCTED
    return "".join((f["intro"], f["start"], f["build_head"], _CORE_BUILD, f["build"],
                    _CORE_BUILD_TAIL, _CORE_PROPOSE, f["propose"], _CORE_LOOKUP_HEAD,
                    f["lookup_where"], _CORE_LOOKUP_MID, f["lookup_pop"], _CORE_JUDGMENT,
                    f["rules"], _CORE_TALK))


BREW_PREAMBLE = preamble("historic")
BREW_PREAMBLE_COMMANDER = preamble("commander")


# ------------------------------------------------------------------ helpers

def _now() -> str:
    """The deck triggers' own format (`strftime('%Y-%m-%dT%H:%M:%fZ')`), so a
    brew's `updated_at` and its deck's compare as strings in `listing`."""
    t = datetime.now(timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def default_effort(fmt: str | None = None) -> str:
    """D12: high unless the server says otherwise. An unknown value in the
    environment is ignored rather than sent to the API to fail every turn.

    M10: a Commander format starts at medium, and NO environment variable
    moves it: not `DECKSMITH_BREW_EFFORT` (the 60-card knob), and not
    `DECKSMITH_CHAT_EFFORT`, which is Ask's and is high in Doppler (see
    `DEFAULT_EFFORT_COMMANDER`)."""
    if fmt:
        from . import formats as FM
        if FM.get(fmt).has_commander:
            return DEFAULT_EFFORT_COMMANDER
    e = (os.environ.get("DECKSMITH_BREW_EFFORT") or "").strip().lower()
    return e if e in EFFORTS else DEFAULT_EFFORT


def frame(fmt: str) -> str:
    """M1: `commander` for a format with a command zone, else `constructed`."""
    from . import formats as FM
    return "commander" if FM.get(fmt).has_commander else "constructed"


def zones_of(fmt: str) -> tuple[str, ...]:
    """The zones a brew in this format holds cards in: Commander's main deck
    and command zone; a 60-card deck's main deck and sideboard (or Bo1's
    wishboard). `maybe` is never part of a brew."""
    return ("main", "commander") if frame(fmt) == "commander" else ("main", "side")


def _loads(raw, default):
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def _brew(conn: sqlite3.Connection, deck_id: int) -> sqlite3.Row:
    row = conn.execute(
        """SELECT b.*, d.name, d.format, d.archetype, d.updated_at AS deck_updated
             FROM brew b JOIN deck d ON d.id = b.deck_id
            WHERE b.deck_id = ?""", (deck_id,)).fetchone()
    if not row:
        raise LookupError(f"no brew {deck_id} for this user")
    return row


def _wincon(raw) -> dict | None:
    """One stored win condition as `{text, cards: [oracle_id]}`.

    Brews before 2026-10-08 stored a bare sentence, and stay readable: a
    sentence with no cards is matched against the cards it names when it is
    read (`_wincons`), never rewritten in place."""
    if isinstance(raw, dict):
        text = str(raw.get("text") or "").strip()
        cards = [str(c) for c in raw.get("cards") or [] if c]
    else:
        text, cards = str(raw or "").strip(), []
    return {"text": text, "cards": list(dict.fromkeys(cards))} if text or cards else None


def _thesis(raw) -> dict:
    """Any stored thesis as the full `Thesis` shape, with nothing missing."""
    t = raw if isinstance(raw, dict) else _loads(raw, {})
    job = t.get("job") if isinstance(t.get("job"), dict) else None
    return {"intent": t.get("intent") or None,
            "win_cons": [w for w in map(_wincon, t.get("win_cons") or []) if w],
            "colours": t.get("colours") or None,
            "field": t.get("field") or None,
            "job": ({k: job.get(k) or None for k in _JOB} if job else None),
            "notes": t.get("notes") or None}


def _merge_thesis(cur: dict, fields: dict, *, card: str | None = None) -> dict:
    """`fields` over `cur`. Keys absent from `fields` keep their value; a key
    present with an empty value clears it. `job` merges per reading.

    `win_cons` is replaced whole. A person edits it as lines of text, so a
    line that comes back unchanged keeps the cards it was written with; an
    edited line is read for the cards it names, like any sentence."""
    out = _thesis(cur)
    for k in _THESIS_TEXT:
        if k in fields:
            out[k] = (str(fields[k]).strip() or None) if fields[k] is not None else None
    if "win_cons" in fields:
        had = {w["text"]: w["cards"] for w in out["win_cons"]}
        new = []
        for w in map(_wincon, fields["win_cons"] or []):
            if w and not w["cards"] and w["text"] in had:
                w["cards"] = had[w["text"]]
            if w:
                new.append(w)
        out["win_cons"] = new
    job = fields.get("job")
    if isinstance(job, dict) and job:
        merged = dict(out["job"] or {k: None for k in _JOB})
        for k in _JOB:
            if k in job:
                merged[k] = (str(job[k]).strip() or None) if job[k] is not None else None
        if card and not merged.get("card"):
            merged["card"] = card
        out["job"] = merged
    return out


def _seed_card(seed: dict) -> str | None:
    """The card the build started from, by name. A `card` seed carries it
    from creation; since the start became one box (brew-polish item 1) every
    seed from the page is an `idea`, and the model names the card with
    `thesis` (seed_card) on the turn it reads one out of the person's words."""
    return seed.get("card") or None


def _resolve(conn: sqlite3.Connection, name: str) -> str | None:
    from . import names as N
    return N.resolve(conn, name) if (name or "").strip() else None


def _card_names(conn: sqlite3.Connection, oids) -> dict[str, str]:
    oids = list(dict.fromkeys(oids))
    if not oids:
        return {}
    marks = ",".join("?" * len(oids))
    return {r[0]: r[1] for r in conn.execute(
        f"SELECT oracle_id, name FROM card WHERE oracle_id IN ({marks})", oids)}


def _commanders_of(conn: sqlite3.Connection, cards: list[dict]) -> list[dict]:
    """BrewCommander[] for the command zone of `cards` ([{oracle_id, zone,
    quantity}]): {oracle_id, name, identity: ["B", "G"]}, 0-2 of them."""
    oids = [c["oracle_id"] for c in cards if c.get("zone") == "commander"
            and (c.get("quantity") or 0) > 0]
    if not oids:
        return []
    marks = ",".join("?" * len(oids))
    rows = {r[0]: (r[1], json.loads(r[2] or "[]")) for r in conn.execute(
        f"SELECT oracle_id, name, color_identity FROM card WHERE oracle_id IN ({marks})", oids)}
    return [{"oracle_id": o, "name": rows[o][0],
             "identity": [c for c in "WUBRG" if c in rows[o][1]]}
            for o in dict.fromkeys(oids) if o in rows]


def commanders(conn: sqlite3.Connection, deck_id: int) -> list[dict]:
    """The deck's command zone as BrewCommander[]."""
    return _commanders_of(conn, [{"oracle_id": o, "zone": "commander", "quantity": q}
                                 for o, q in conn.execute(
        "SELECT oracle_id, quantity FROM deck_card WHERE deck_id=? AND zone='commander'",
        (deck_id,))])


def identity_of_deck(conn: sqlite3.Connection, deck_id: int) -> str | None:
    """The colour identity of the deck's commander(s), WUBRG letters ("" is
    colourless), or None while it has no commander -- what `tools.Ctx.
    identity` takes, for Brew and for Ask on a Commander deck."""
    from . import legality as LG
    zone = [c["oracle_id"] for c in commanders(conn, deck_id)]
    return LG.identity_of(conn, zone) if zone else None


def _measure(conn: sqlite3.Connection, deck_id: int) -> dict | None:
    """The engine's measure, or None while P3b's module is a stub. Only
    NotImplementedError is forgiven: anything else is a bug and surfaces."""
    from . import measure as M
    try:
        return M.measure(conn, deck_id)
    except NotImplementedError:
        return None


def _metric(m: dict | None, path: str | None) -> float | None:
    if m is None or not path:
        return None
    from . import measure as M
    try:
        v = M.metric(m, path)
    except NotImplementedError:
        return None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


# ------------------------------------------------------------ win conditions
#
# D5 made "intent and how it wins" the one thing a build must settle, and
# until brew-polish nothing measured it. Brew 216 (2026-10-08) said it three
# ways that disagreed: the thesis listed 4 win cons, one of them Kaito, struck
# in turn 1 and still listed; the guide strip said 2, the cards FILED as win
# conditions; and Psychic Frog and Tamiyo, the thesis's "cheap resilient
# clock", were filed as card flow. Below is the ONE count all three read.

# Turns a win con is read at: when a midrange deck should be presenting one,
# and two later checks. Not a threshold -- nothing here says "enough" (D14).
WINCON_TURNS = (4, 6, 8)
# A Commander game is four players at 40 life, and a deck presents its win
# later: 6, 8 and 10 (brew-merge E1). An IMPLEMENTER DEFAULT, not a
# measurement -- the brief names it one -- set two turns after the duel's.
WINCON_TURNS_COMMANDER = (6, 8, 10)


def wincon_turns(fmt: str | None) -> tuple[int, ...]:
    from . import formats as FM
    return WINCON_TURNS_COMMANDER if fmt and FM.get(fmt).has_commander else WINCON_TURNS


def _turn_numbers(conn, deck_id) -> dict[int, int]:
    """brew_turn id of each person's message -> its turn number, from 1."""
    return {r[0]: i for i, r in enumerate(conn.execute(
        "SELECT id FROM brew_turn WHERE deck_id=? AND role='user' ORDER BY id",
        (deck_id,)), start=1)}


def _history_of(conn, deck_id) -> tuple[dict[str, str], dict[str, str]]:
    """({oracle_id: name} of every card this build has held or been offered,
    {oracle_id: how it last left}), read from the batches.

    The first is what a win con's sentence is matched against: a short list
    (brew 216: 41 cards), so "Sheoldred" or "Tamiyo" can name a card without
    the whole corpus's namesakes. The second says why a named card is not in
    the deck: "struck in turn 1" for a pencilled card the person struck,
    "cut in turn 3" for a removal they kept."""
    turns = _turn_numbers(conn, deck_id)
    names: dict[str, str] = {}
    left: dict[str, str] = {}
    for r in conn.execute("SELECT * FROM brew_batch WHERE deck_id=? ORDER BY id", (deck_id,)):
        b = _batch_out(r)
        n = turns.get(r["turn_id"])
        when = f"in turn {n}" if n else "at the start"
        struck = {(s["oracle_id"], s["zone"]) for s in b["struck"]}
        for e in b["add"]:
            names[e["oracle_id"]] = e["name"]
            if (e["oracle_id"], e["zone"]) in struck:
                left[e["oracle_id"]] = f"struck {when}"
            else:
                left.pop(e["oracle_id"], None)
        for e in b["remove"]:
            names[e["oracle_id"]] = e["name"]
            if (e["oracle_id"], e["zone"]) not in struck:
                left[e["oracle_id"]] = f"cut {when}"
    return names, left


def kept_cuts(conn, deck_id) -> dict[str, dict]:
    """{oracle_id: {"qty", "at"}} for every maindeck card this build took out
    in a batch the person KEPT, where no later kept batch put it back. Empty
    for a deck that is not a brew.

    For the Upgrades panel, which suggests cards with no idea a build cut them
    on purpose (plans/deck-panel.md B3). Brew 218's batch 6, kept 2026-10-13,
    removed two Krang, Master Mind and two Thoughtcast as top-end affinity only
    sometimes discounts; on 2026-10-16 Upgrades offered both straight back.
    `_history_of` reads the same batches but counts a pencilled proposal as a
    cut and says it in words; this counts only what was kept, in copies."""
    rows = conn.execute("SELECT * FROM brew_batch WHERE deck_id=? ORDER BY id",
                        (deck_id,)).fetchall()
    return _net_cuts([_batch_out(r) for r in rows])


def _net_cuts(batches: list[dict]) -> dict[str, dict]:
    """`kept_cuts`' fold, pure so it can be tested on batches made by hand. A
    struck removal never happened; a pencilled batch is a proposal, not a cut;
    a sideboard removal is not a reason to withhold a maindeck suggestion."""
    out: dict[str, dict] = {}
    for b in batches:
        if b.get("status") != "kept":
            continue
        struck = {(s.get("oracle_id"), s.get("zone")) for s in b.get("struck") or []
                  if isinstance(s, dict)}
        for e in b.get("add") or []:
            if (e["oracle_id"], e["zone"]) not in struck:
                out.pop(e["oracle_id"], None)
        for e in b.get("remove") or []:
            if e["zone"] != "main" or (e["oracle_id"], e["zone"]) in struck:
                continue
            had = out.get(e["oracle_id"], {}).get("qty", 0)
            out[e["oracle_id"]] = {"qty": had + (e.get("qty") or 0), "at": b["at"]}
    return out


def _named(text: str, pool: dict[str, str]) -> list[str]:
    """The cards of `pool` a sentence names, by full name, by either face, or
    by the short name before a comma ("Kaito" for Kaito, Bane of Nightmares)
    when no other card in the pool shares it. Whole words only, any case."""
    import re
    if not text:
        return []
    forms: dict[str, set[str]] = {}
    for oid, name in pool.items():
        for face in {name, *name.split(" // ")}:
            forms.setdefault(face.casefold(), set()).add(oid)
            short = face.split(",")[0].strip()
            if short != face and len(short) >= 4:
                forms.setdefault(short.casefold(), set()).add(oid)
    low = text.casefold()
    out: list[str] = []
    # Longest first, and a match blanks its words out: "Sheoldred's Edict"
    # must not also read as the short name of Sheoldred, the Apocalypse.
    for form in sorted(forms, key=len, reverse=True):
        oids = forms[form]
        pat = re.compile(rf"(?<!\w){re.escape(form)}(?!\w)")
        if not pat.search(low):
            continue
        low = pat.sub(lambda m: " " * len(m.group()), low)
        if len(oids) == 1:
            out += [o for o in oids if o not in out]
    return out


def _wincons(conn, deck_id: int, thesis: dict, cards: list[dict] | None = None) -> dict:
    """The deck's win conditions, counted once for every place that shows
    them: the thesis panel, the guide strip, the packages, the state block,
    and `measure` (so a risk can be recorded on it, D13, and Compare reads it).

    A card counts when a thesis win con names it -- whatever its package's
    kind, so Psychic Frog counts if the thesis says it wins -- or when it is
    filed as a win condition. Main deck only: a sideboard card is not how
    game one is won. `p_by_turn` is the chance of having seen at least one by
    each of WINCON_TURNS, on the play, with the same hypergeometric and the
    same library size as every castability number (`measure.target_library`):
    brew 216's 4 Sheoldred-and-Theorist copies read 52.8% by turn 4.

    Returns {entries: [{text, cards: [{oracle_id, name, copies, lost}]}],
    filed: [{oracle_id, name, copies}], cards, copies, p_by_turn}, where
    `lost` is None for a card in the main deck and says why it is not."""
    from . import formats as FM
    from . import mana as MA
    from . import measure as M
    if cards is None:
        cards = _cards(conn, deck_id)
    main: dict[str, int] = {}
    names = {c["oracle_id"]: c["name"] for c in cards}
    for c in cards:
        if c["zone"] == "main":
            main[c["oracle_id"]] = main.get(c["oracle_id"], 0) + c["quantity"]
    side = {c["oracle_id"] for c in cards if c["zone"] == "side"}
    held, left = _history_of(conn, deck_id)
    pool = held | names
    missing = [o for w in thesis["win_cons"] for o in w["cards"] if o not in pool]
    pool |= _card_names(conn, missing)

    entries, counted = [], {}
    for w in thesis["win_cons"]:
        named = w["cards"] or _named(w["text"], pool)
        row = []
        for oid in named:
            n = main.get(oid, 0)
            lost = None if n else ("in the sideboard only" if oid in side
                                   else left.get(oid, "not in the deck"))
            row.append({"oracle_id": oid, "name": pool.get(oid, oid), "copies": n, "lost": lost})
            if n:
                counted[oid] = n
        entries.append({"text": w["text"], "cards": row})
    filed = []
    for c in cards:
        if c["zone"] == "main" and c["kind"] == "wincon" and c["oracle_id"] not in counted:
            counted[c["oracle_id"]] = main[c["oracle_id"]]
            filed.append({"oracle_id": c["oracle_id"], "name": c["name"],
                          "copies": main[c["oracle_id"]]})
    copies = sum(counted.values())
    row = conn.execute("SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()
    lib = M.target_library(conn, deck_id, FM.get(row[0])) if row else 60
    return {"entries": entries, "filed": filed, "ids": sorted(counted),
            "cards": len(counted), "copies": copies,
            "p_by_turn": {str(t): round(MA.p_have(1, MA.cards_seen(t), copies, lib), 3)
                          for t in wincon_turns(row[0] if row else None)}}


def wincon_numbers(conn, deck_id: int) -> dict | None:
    """`measure`'s `wincons`: {cards, copies, p_by_turn}, or None for a deck
    that is not a Brew build -- with no thesis, a count of zero would read as
    "this deck cannot win" on every deck the pod pasted in."""
    try:
        row = conn.execute("SELECT thesis FROM brew WHERE deck_id=?", (deck_id,)).fetchone()
    except sqlite3.OperationalError as e:
        if "no such table" not in str(e):
            raise
        return None
    if not row:
        return None
    w = _wincons(conn, deck_id, _thesis(row[0]))
    return {"cards": w["cards"], "copies": w["copies"], "p_by_turn": w["p_by_turn"]}


def _thesis_out(thesis: dict, wc: dict) -> dict:
    """The Thesis the page reads: each win con with its cards by name and
    copies, and why a named card is missing."""
    return thesis | {"win_cons": wc["entries"]}


# ------------------------------------------------------------------- notes
# `deck_card_note` is why each card is in. A batch overwrites a card's note
# when it adds copies, so it remembers the note it replaced (`was`) and a
# strike can put the old one back: striking "+2 Opt" from a deck that already
# held two must leave those two filed where they were.

def _note(conn, deck_id, oid, zone) -> dict | None:
    r = conn.execute(
        """SELECT package, kind, why, batch_id FROM deck_card_note
            WHERE deck_id=? AND oracle_id=? AND zone=?""", (deck_id, oid, zone)).fetchone()
    return dict(r) if r else None


def _set_note(conn, deck_id, oid, zone, note: dict | None) -> None:
    if note is None:
        conn.execute("DELETE FROM deck_card_note WHERE deck_id=? AND oracle_id=? AND zone=?",
                     (deck_id, oid, zone))
        return
    conn.execute(
        """INSERT INTO deck_card_note (deck_id, oracle_id, zone, package, kind, why, batch_id)
           VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(deck_id, oracle_id, zone) DO UPDATE SET
             package=excluded.package, kind=excluded.kind, why=excluded.why,
             batch_id=excluded.batch_id""",
        (deck_id, oid, zone, note.get("package"), note.get("kind"), note.get("why"),
         note.get("batch_id")))


def _held(conn, deck_id, oid, zone) -> int:
    r = conn.execute("SELECT quantity FROM deck_card WHERE deck_id=? AND oracle_id=? AND zone=?",
                     (deck_id, oid, zone)).fetchone()
    return int(r[0]) if r else 0


def _take(conn, deck_id, oid, zone, qty: int) -> int:
    """Remove up to `qty` copies; how many actually went. A card the person
    already took out on the deck page is not an error, just nothing to take.

    `_take` and `_put` never commit (brew-merge E1): `edit.add_card` used to
    commit per call, so a batch of 37 that failed at its 19th card left 18 in
    the deck. Every caller -- `_apply_batch` via `_finish`, `strike` --
    commits once, after the last card."""
    from . import edit as E
    have = _held(conn, deck_id, oid, zone)
    n = min(qty, have)
    if n > 0:
        E.remove_card(conn, deck_id, oid, quantity=n, zone=zone, commit=False)
    return n


def _put(conn, deck_id, oid, zone, qty: int) -> None:
    from . import edit as E
    if qty > 0:
        E.add_card(conn, deck_id, oid, quantity=qty, zone=zone, commit=False)


# ------------------------------------------------------------- pasted lists
#
# plans/brew-import.md D45-D49. A decklist pasted into a message -- the start
# box or any later one -- is read ONCE, on the server, into `brew_list`, and
# the message keeps a marker where it sat. The page shows the marker as a chip;
# the model reads a one-line summary in its place and `pasted_list` for the
# cards. Raw, a 75-line Arena export would ride in every later turn's history
# (the last HISTORY_TURNS messages), and the model would be reading names the
# engine has already resolved.
#
# Whose list it is, the model reads from the words around it (D45, the same
# split as brew-polish item 1): the player's own, to rebuild -- `start_from`
# with `list`, which saves it to their Decks first so Apply has an original to
# write back to -- or a deck they face, which `add_to_field` files in their
# own field (D47). Unsure, it asks (D49).

LIST_MARK = "⟦list {}⟧"
_MARK = re.compile(r"⟦list ([A-Z]{1,2})⟧")
# D48: "the same deck" is 50 or more of 60 main-deck cards in common, copies
# counted. Measured on Chris's first Arena log (2026-10-16): his Arena "Jeskai
# Control" is deck 211 at 55/60, and his Izzet "[H] affinity v2" sits at 26/60
# against 217 -- a different deck that shares an artifact package.
SAME_DECK = 50 / 60


def _label(n: int) -> str:
    """The n-th list's label: 0 -> A ... 25 -> Z, 26 -> AA."""
    s, n = "", n + 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _list_rows(conn, deck_id: int) -> dict[str, dict]:
    """This build's pasted lists by label, oldest first."""
    out: dict[str, dict] = {}
    for r in conn.execute("SELECT * FROM brew_list WHERE deck_id=? ORDER BY id", (deck_id,)):
        out[r["label"]] = {**dict(r), "cards": _loads(r["cards"], []),
                           "unresolved": _loads(r["unresolved"], [])}
    return out


def _held_by_zone(cards: list[dict], zone: str) -> int:
    return sum(c["quantity"] for c in cards if c["zone"] == zone)


def list_out(conn, l: dict) -> dict:
    """BrewPastedList: one pasted list as the page shows it."""
    saved = field = None
    if l.get("deck_ref"):
        r = conn.execute("SELECT id, name FROM deck WHERE id=?", (l["deck_ref"],)).fetchone()
        saved = {"deck_id": r["id"], "name": r["name"]} if r else None
    if l.get("field_ref"):
        r = conn.execute("SELECT id, name FROM field_deck WHERE id=?",
                         (l["field_ref"],)).fetchone()
        field = {"id": r["id"], "name": r["name"]} if r else None
    zones = {"commander": 0, "main": 1, "side": 2}
    cards = sorted(l["cards"], key=lambda c: (zones.get(c["zone"], 3), c["name"]))
    return {"label": l["label"], "name": l["name"],
            "main": _held_by_zone(l["cards"], "main"),
            "side": _held_by_zone(l["cards"], "side"),
            "unresolved": l["unresolved"], "role": l["role"],
            "saved": saved, "field": field,
            "cards": [{"name": c["name"], "qty": c["quantity"], "zone": c["zone"]}
                      for c in cards]}


def _list_status(conn, l: dict) -> str:
    """Where a list stands, for the model: placed, or still to be read."""
    o = list_out(conn, l)
    if o["saved"]:
        return f"saved as the player's deck \"{o['saved']['name']}\" and started from"
    if o["field"]:
        return f"in the player's field as \"{o['field']['name']}\""
    return "not placed yet"


def _list_line(conn, l: dict) -> str:
    """What the model reads where a list was pasted."""
    main, side = _held_by_zone(l["cards"], "main"), _held_by_zone(l["cards"], "side")
    bits = [f"{main} main" + (f", {side} sideboard" if side else "")]
    if l["unresolved"]:
        n = len(l["unresolved"])
        bits.append(f"{n} name{'s' if n != 1 else ''} not read: "
                    + ", ".join(l["unresolved"][:8]))
    name = f" \"{l['name']}\"" if l["name"] else ""
    return (f"[PASTED LIST {l['label']}{name}: {'; '.join(bits)}; {_list_status(conn, l)}. "
            f"Read it with pasted_list(\"{l['label']}\").]")


def _for_model(conn, deck_id: int, text: str, rows: dict | None = None) -> str:
    """A stored message as the model reads it: each marker -> its summary."""
    if "⟦list" not in (text or ""):
        return text
    rows = _list_rows(conn, deck_id) if rows is None else rows
    return _MARK.sub(lambda m: _list_line(conn, rows[m.group(1)])
                     if m.group(1) in rows else m.group(0), text)


def _drop_orphan_lists(conn, deck_id: int) -> None:
    """Lists read for a turn that never landed (a provider failure, a Stop):
    the message was not saved, so nothing points at them. Unplaced ones only."""
    said = "\n".join((_loads(r[0], {}) or {}).get("text") or "" for r in conn.execute(
        "SELECT content FROM brew_turn WHERE deck_id=? AND role='user'", (deck_id,)))
    for lid, label in conn.execute(
            "SELECT id, label FROM brew_list WHERE deck_id=? AND role IS NULL",
            (deck_id,)).fetchall():
        if LIST_MARK.format(label) not in said:
            conn.execute("DELETE FROM brew_list WHERE id=?", (lid,))


def take_lists(conn, deck_id: int, fmt: str, message: str) -> tuple[str, list[str], list[dict]]:
    """Read every decklist in `message` into `brew_list`. Returns the message
    with a marker where each list was, the new labels, and the runs that
    looked like a list but did not read (`edit.find_lists`'s `near`)."""
    from . import edit as E
    found = E.find_lists(conn, message, fmt)
    if not found["lists"]:
        return message, [], found["near"]
    n = conn.execute("SELECT COUNT(*) FROM brew_list WHERE deck_id=?", (deck_id,)).fetchone()[0]
    labels, at = [], _now()
    for i, l in enumerate(found["lists"]):
        label = _label(n + i)
        while conn.execute("SELECT 1 FROM brew_list WHERE deck_id=? AND label=?",
                           (deck_id, label)).fetchone():
            n += 1
            label = _label(n + i)
        conn.execute(
            """INSERT INTO brew_list (deck_id, label, at, text, cards, unresolved, name)
               VALUES (?,?,?,?,?,?,?)""",
            (deck_id, label, at, l["text"], json.dumps(l["cards"]),
             json.dumps(l["unresolved"]), l["name"] or None))
        labels.append(label)
    text = "\n\n".join(p["text"] if "text" in p else LIST_MARK.format(labels[p["list"]])
                       for p in found["parts"])
    return text, labels, found["near"]


# ---------------------------------------------------- what the box asks for
#
# brew-merge M6: the start page shows what the box READS AS while the player
# types -- "Reads as Commander · Meren of Clan Nel Toth · $100" -- with no AI
# call: the format words, a legal commander's name, a $ figure. The engine
# reads it, on the server, the way `edit.find_lists` reads the decklists in
# the same box; the page has no second reader to disagree with this one.
# When it cannot tell, it says so (`sure: False`) and the model asks in its
# first answer.

# (pattern on the lowercased text, format key). Brawl first: "Historic Brawl"
# is Brawl, not Historic, and "a Brawl commander" is not a second format.
_INTENT_FORMATS = (
    (r"\b(?:historic |standard )?brawl\b", "brawl"),
    (r"\bc?edh\b|\bcommander\b|\bfor (?:the|my|our) (?:pod|table)\b"
     r"|\b(?:my|our|the) pod\b|\bplay ?group\b|\bmultiplayer\b", "commander"),
    (r"\bhistoric\b", "historic"),
    (r"\bmodern\b", "modern"),
    (r"\bstandard\b", "standard"),
    (r"\bpioneer\b", "pioneer"),
    (r"\bpauper\b", "pauper"),
    (r"\blegacy\b", "legacy"),
    (r"\bvintage\b", "vintage"),
    # Read, so a second format word makes it unsure, but not formats this app
    # builds: `format` stays null and the model asks.
    (r"\btimeless\b", "timeless"),
    (r"\balchemy\b", "alchemy"),
)
_INTENT_BO = ((r"\bbo-?1\b|\bbest[ -]of[ -](?:one|1)\b|\bladder\b", 1),
              (r"\bbo-?3\b|\bbest[ -]of[ -](?:three|3)\b", 3))
# A figure is in the member's market (`prices`), whichever sign it was typed
# with: a euro member who types "$100" means 100 of the money the bill is
# counted in, because that is the only money the page shows them. Euros since
# 2026-12-10, and both sides of the number, since "100€" is how most of
# Europe writes it. A "1.000€" thousands point reads as 1 -- a budget that
# size is typed rarely enough to leave it.
_INTENT_MONEY = (
    re.compile(r"[$€]\s?(\d[\d,]*(?:\.\d+)?)\s*(k\b)?", re.I),
    re.compile(r"\b(\d[\d,]*(?:\.\d+)?)\s*(k)?\s*"
               r"(?:€|(?:dollars?|bucks|usd|euros?|eur)\b)", re.I),
    re.compile(r"\bbudget(?: of| is|:)?\s*(?:about |around |under |of )?[$€]?(\d[\d,]*)\b()",
               re.I),
)
_COMMANDER_INDEX: tuple | None = None


def _commander_index(conn) -> dict:
    """{normalised name: [(oracle_id, name, identity, formats, rank)]} for every
    card that may lead a deck (`formats.command_facts`) and is legal to in
    Commander or Brawl -- 4,000-odd -- keyed by its full name, its front face,
    and its short name ("meren" for Meren of Clan Nel Toth, "atraxa" for
    Atraxa, Praetors' Voice), cached on the corpus stamp.

    A short name stands only when every card of the corpus that shares it can
    lead a deck: "Jace" is a dozen planeswalkers as well as Jace, Vryn's
    Prodigy, so "a Jace control deck" names no commander, while "Atraxa" is two
    commanders and reads as the more played one (EDHREC rank). A one-word
    short name that is also an English word of the rules text ("Hope", for
    Hope of Ghirapur) counts only typed with a capital (`_ENGLISH`)."""
    global _COMMANDER_INDEX
    from . import formats as FM
    from . import names as N
    from .cardtext import text_sql
    from .scanner import normalise
    stamp = N.corpus_stamp(conn)
    if _COMMANDER_INDEX and _COMMANDER_INDEX[0] == stamp:
        return _COMMANDER_INDEX[1]
    np = N._NP_Q
    ret = N._retired_clause(conn, "c.")

    def short(name: str) -> str | None:
        face = name.split(" // ")[0]
        head = face.split(",")[0] if "," in face else (
            face.split(" of ")[0] if " of " in face else None)
        k = normalise(head) if head else None
        return k if k and len(k) >= 4 and k != normalise(face) else None

    shared: dict[str, int] = {}
    for (name,) in conn.execute(f"SELECT name FROM card c WHERE c.layout NOT IN ({np}){ret}",
                                N._NOT_PLAYABLE):
        k = short(name)
        if k:
            shared[k] = shared.get(k, 0) + 1
    idx: dict[str, list] = {}
    leads: dict[str, int] = {}
    english: set[str] = set()
    for (text,) in conn.execute("SELECT oracle_text FROM card WHERE oracle_text IS NOT NULL"):
        english.update(re.findall(r"(?<![A-Za-z])[a-z]{4,}(?![A-Za-z])", text))
    cur = conn.execute(
        f"""SELECT c.oracle_id, c.name, c.type_line, {text_sql('c')} AS text, c.leadership,
                   c.layout, c.mana_cost, c.power, c.color_identity, c.edhrec_rank,
                   (SELECT l.status FROM legality l WHERE l.oracle_id=c.oracle_id
                     AND l.format='commander') AS cl,
                   (SELECT l.status FROM legality l WHERE l.oracle_id=c.oracle_id
                     AND l.format='brawl') AS bl
              FROM card c WHERE c.layout NOT IN ({np}){ret}
               AND (c.type_line LIKE '%Legendary%' OR c.leadership IS NOT NULL)""",
        N._NOT_PLAYABLE)
    cols = [d[0] for d in cur.description]
    for raw in cur.fetchall():
        r = dict(zip(cols, raw))
        f = FM.command_facts(r)
        fmts = frozenset(x for x, ok in (("commander", f["commander"] and r["cl"] == "legal"),
                                         ("brawl", f["brawl"] and r["bl"] == "legal")) if ok)
        if not fmts:
            continue
        ident = [c for c in "WUBRG" if c in json.loads(r["color_identity"] or "[]")]
        entry = (r["oracle_id"], r["name"], ident, fmts, r["edhrec_rank"] or 10 ** 9)
        keys = {normalise(r["name"]), normalise(r["name"].split(" // ")[0])}
        k = short(r["name"])
        if k:
            leads[k] = leads.get(k, 0) + 1
            keys.add(k)
        for key in keys:
            idx.setdefault(key, []).append(entry)
    # Drop the short names a non-commander shares.
    for k, n in shared.items():
        if k in idx and n > leads.get(k, 0) and not any(
                normalise(e[1]) == k or normalise(e[1].split(" // ")[0]) == k for e in idx[k]):
            del idx[k]
    out = {"idx": idx, "english": english,
           "longest": max((len(k.split()) for k in idx), default=1)}
    _COMMANDER_INDEX = (stamp, out)
    return out


def read_intent(conn: sqlite3.Connection, text: str) -> dict:
    """BrewReads: what the WORDS in the start box ask for (M6), read by the
    engine with no AI call. {format, frame, bo, commander: {name, identity},
    budget, sure, said}.

    - Format words: commander / edh / cedh / "for the pod" / playgroup are
      Commander; brawl; historic, modern, standard, pioneer, pauper, legacy,
      vintage; timeless and alchemy are read but not built here (`format`
      stays null).
    - Best-of: bo1 / "best of one" / ladder; bo3 / "best of three". A
      60-card setting, null in a Commander frame.
    - A legal commander's name (`_commander_index`). Named with no 60-card
      word, it means Commander -- "Meren for the pod about $100" and "Meren
      sacrifice deck" both read as Commander -- and named beside a 60-card
      word it is a card to build around, not a commander. A short name that
      fits more than one ("Krenko") leaves `commander` null and lists them in
      `commander_options` (E2); the frame is read all the same.
    - A money figure, in the member's market: "$100", "100 dollars", "about
      100 bucks", "budget of 100", "€100", "100€", "100 euros".

    `sure` is false when two formats are named, or none and no commander, or
    the one named is not built here. `said` is the words it read, in the
    order they were typed, for the tooltip."""
    from . import formats as FM
    text = text or ""
    low = text.lower()
    said: list[tuple[int, str]] = []
    named: list[str] = []
    blank = low
    for pat, key in _INTENT_FORMATS:
        for m in re.finditer(pat, blank):
            if key == "commander" and "brawl" in named:
                continue            # "a Brawl commander" is Brawl
            if key not in named:
                named.append(key)
            said.append((m.start(), text[m.start():m.end()]))
        blank = re.sub(pat, lambda m: " " * len(m.group()), blank)
    bo = None
    for pat, n in _INTENT_BO:
        m = re.search(pat, low)
        if m:
            said.append((m.start(), text[m.start():m.end()]))
            bo = n if bo is None else None      # both said: neither
    budget = None
    for pat in _INTENT_MONEY:
        m = pat.search(text)
        if m:
            try:
                budget = float(m.group(1).replace(",", "")) * (1000 if m.group(2) else 1)
            except ValueError:
                budget = None
            if budget:
                said.append((m.start(), m.group(0).strip()))
                break
    supported = [k for k in named if k in FM.FORMATS]
    fmt = supported[0] if len(named) == 1 and supported else None
    frame_ = None
    if fmt:
        frame_ = frame(fmt)
    elif named and all(k not in ("commander", "brawl") for k in named):
        frame_ = "constructed"
    lead = None
    if frame_ in (None, "commander") and len(named) <= 1:
        lead = _read_commander(conn, text, "brawl" if fmt == "brawl" else None)
        if lead and fmt is None and not named:
            # Only a COMMANDER-legal leader decides the frame on its own. A
            # Brawl-only one is an Arena card first: "build around The
            # Theorist" is a Historic brew as likely as a Brawl deck, so it
            # stays unsure and the model asks.
            if "commander" in lead["formats"]:
                fmt, frame_ = "commander", "commander"
            else:
                lead = None
        if lead and frame_ == "commander":
            said.append((lead["at"], lead["typed"]))
        else:
            lead = None
    sure = bool(fmt) and len(named) <= 1
    return {"format": fmt, "frame": frame_, "bo": bo if frame_ != "commander" else None,
            "commander": ({"name": lead["name"], "identity": lead["identity"]}
                          if lead and "name" in lead else None),
            # E2: a short name that fits more than one legal commander is
            # left open with these as the choices (`_read_commander`).
            "commander_options": list(lead.get("options") or []) if lead else [],
            "budget": round(budget, 2) if budget else None, "sure": sure,
            "said": [w for _, w in sorted(said)]}


def _read_commander(conn, text: str, fmt: str | None) -> dict | None:
    """The first commander the text names, longest name first: {name,
    identity, formats, typed, at}. `fmt` "brawl" asks for a Brawl commander;
    else a Commander one, then a Brawl one."""
    from .scanner import normalise
    ix = _commander_index(conn)
    idx, english = ix["idx"], ix["english"]
    words: list[tuple[str, str, int]] = []      # (normalised, as typed, position)
    for m in re.finditer(r"\S+", text):
        for w in normalise(m.group()).split():
            words.append((w, m.group(), m.start()))
    want = ("brawl",) if fmt == "brawl" else ("commander", "brawl")
    # Commander first: with no format word, a Commander-legal leader is read
    # before a Brawl-only one.
    i = 0
    while i < len(words):
        for n in range(min(ix["longest"], len(words) - i), 0, -1):
            key = " ".join(w for w, _, _ in words[i:i + n])
            hits = idx.get(key)
            if not hits:
                continue
            if n == 1 and key in english and not words[i][1][:1].isupper():
                continue            # "I hope" is not Hope of Ghirapur
            for f in want:
                fit = [e for e in hits if f in e[3]]
                if not fit:
                    continue
                typed = " ".join(dict.fromkeys(t for _, t, _ in words[i:i + n]))
                at = {"typed": typed.strip(",.;:!?"), "at": words[i][2]}
                # The full name (or front face) of one card is that card.
                exact = [e for e in fit if key in (normalise(e[1]),
                                                   normalise(e[1].split(" // ")[0]))]
                if len(exact) == 1 or len({e[0] for e in fit}) == 1:
                    oid, name, ident, fmts, _ = (exact or fit)[0]
                    return {"name": name, "identity": ident, "formats": fmts, **at}
                # A short name more than one legal commander answers to is
                # NOT guessed (the lead, 2026-11-05): E1 took the lowest
                # `card.edhrec_rank`, which ranks a card across every deck,
                # not as a commander -- Krenko, Tin Street Kingpin ranks 930
                # and Krenko, Mob Boss 1089, so "Krenko" read as the
                # less-played commander. 352 short names fit two or more
                # Commander-legal leaders (measured 2026-11-05: Krenko 3,
                # Atraxa 2, Korvold 2). The choices go back for the line to
                # ask, the frame still read -- in name order, since the one
                # popularity on file is the rank that misled.
                fit = sorted(fit, key=lambda e: e[1])
                return {"options": [{"name": e[1], "identity": e[2]} for e in fit],
                        "formats": frozenset().union(*(e[3] for e in fit)), **at}
        i += 1
    return None


def openers(conn: sqlite3.Connection, n: int = 3) -> list[str]:
    """The start page's suggestions (M5: an invite, three suggestions, one
    box), moved from `/api/build/openers`. Commander first, as itself: the
    pod is Commander players, and four Standard or Modern starters made them
    read Build as not for them (first-look). Then the most-played archetypes
    the real field is registering, across every format with one, so the
    first thing a builder sees is a measurement, not three made-up sentences.
    Each one reads back through `read_intent` as what it says."""
    from . import formats as FM
    from . import sideboard as S
    out = []
    for key, f in FM.FORMATS.items():
        if f.has_commander:
            continue
        for w in S.field_weights(conn, key, 3):
            out.append((w["share"], f"{w['archetype']} in {f.name}"))
    out.sort(key=lambda o: o[0], reverse=True)
    return ([f"A Meren graveyard Commander deck for about "
             f"{prices.market(conn).money(50, 0)}"]
            + [t for _, t in out[:max(0, n - 1)]])


def same_deck(conn, cards: list[dict], exclude: set[int] | frozenset = frozenset()
              ) -> dict | None:
    """D48: the member's deck nearest to `cards`, by main-deck copies in
    common: {deck_id, name, format, common, size, same}. A tie goes to an
    original over its brew -- after an Apply the two hold one list (217 and
    218 on 2026-10-16), and the deck a player means is the one on their Decks
    list (brew-apply D43)."""
    from collections import Counter
    want: Counter = Counter()
    for c in cards:
        if c["zone"] == "main":
            want[c["oracle_id"]] += c["quantity"]
    size = sum(want.values())
    if not size:
        return None
    brews = {r[0] for r in conn.execute("SELECT deck_id FROM brew")}
    decks: dict[int, list] = {}
    for did, name, fmt, oid, q in conn.execute(
            """SELECT d.id, d.name, d.format, c.oracle_id, c.quantity FROM deck d
               JOIN deck_card c ON c.deck_id = d.id WHERE c.zone = 'main'"""):
        if did not in exclude:
            decks.setdefault(did, [name, fmt, Counter()])[2][oid] += q
    best = None
    for did, (name, fmt, have) in decks.items():
        common = sum((want & have).values())
        key = (common, did not in brews, -did)
        if best is None or key > best[0]:
            best = (key, {"deck_id": did, "name": name, "format": fmt,
                          "common": common, "size": size})
    if best is None or not best[1]["common"]:
        return None
    return best[1] | {"same": best[1]["common"] >= size * SAME_DECK}


def pasted(conn, deck_id: int, label: str) -> dict:
    """The `pasted_list` lookup: one pasted list's cards, where it stands, and
    the player's deck nearest to it (D48) -- the evidence for whose it is."""
    from .tools import ToolError
    rows = _list_rows(conn, deck_id)
    key = str(label or "").strip().upper()
    l = rows.get(key)
    if l is None:
        raise ToolError(f"no pasted list {label!r} in this build"
                        + (f"; there are: {', '.join(rows)}" if rows else
                           "; nothing has been pasted"))
    o = list_out(conn, l)
    near = same_deck(conn, l["cards"], exclude={deck_id})
    return {"label": key, "name": o["name"], "main": o["main"], "side": o["side"],
            "unresolved": o["unresolved"], "where": _list_status(conn, l),
            "cards": [{"card": c["name"], "qty": c["qty"], "zone": c["zone"]}
                      for c in o["cards"]],
            "closest_deck": near,
            "note": ("closest_deck is the player's deck with the most main-deck cards "
                     "in common; `same` means 50 of 60 or more, i.e. it IS that deck. "
                     "compare(\"list:" + key + "\", ...) measures it against the draft "
                     "or any deck.")}


def field_lists(conn, fmt: str) -> list[dict]:
    """The member's own field in `fmt` (D47), newest first: named lists, never
    shares -- a handful of decks is not a population (MIN_DECKS).

    Pasted and named decks are listed one by one, up to 30. Opponents from the
    MTGA log (D56) are GROUPED by the name they were placed or named as: Chris
    plays 30+ matches a week, so one row per match would push every deck he
    pasted or named out of the 30 inside a week. A group says how often it was
    met, when last, the record against it, and the cards seen "in N of M" of
    those matches -- a floor, since a card never drawn is never seen."""
    out = []
    rows = conn.execute(
        """SELECT * FROM field_deck WHERE format=? AND source <> 'log'
            ORDER BY seen_at DESC, id DESC LIMIT 30""", (fmt,)).fetchall()
    # Builds (plans/opponents.md O3): one name, several rows, each a different
    # list of the same deck. Said as such, or the model reads two "Weenie
    # White"s as one deck seen twice.
    per_name: dict[str, int] = {}
    for r in rows:
        per_name[r["name"].lower()] = per_name.get(r["name"].lower(), 0) + 1
    for r in rows:
        cards = _loads(r["cards"], [])
        e = {"id": r["id"], "name": r["name"], "seen": (r["seen_at"] or "")[:10],
             "source": r["source"], "complete": bool(r["complete"]), "note": r["note"]}
        if per_name[r["name"].lower()] > 1:
            e["build"] = r["build"] or ("unnamed build, shown by its cards: "
                                        + ", ".join(c["name"] for c in cards[:3]))
        if r["complete"]:
            e["cards"] = _held_by_zone(cards, "main")
        else:
            # D54: a named deck is its name and the cards that anchor it.
            e["key_cards"] = [c["name"] for c in cards]
            e["mentions"] = r["mentions"]
        out.append(e)
    return out + log_groups(conn, fmt)


def log_groups(conn, fmt: str, limit: int = 15) -> list[dict]:
    """The MTGA log's opponents in `fmt`, one entry per name (see field_lists):
    {name, source: "log", matches, seen, won, lost, cards_seen: [{name, in}]},
    most met first. "Unplaced" is one group: those are the ones to ask about."""
    try:
        rows = conn.execute(
            """SELECT f.name, f.seen_at, f.cards, m.won FROM field_deck f
                 LEFT JOIN arena_match m ON m.field_ref = f.id
                WHERE f.format=? AND f.source='log' AND f.dropped_at IS NULL""",
            (fmt,)).fetchall()
    except sqlite3.OperationalError:
        return []
    from collections import Counter
    groups: dict[str, dict] = {}
    for r in rows:
        g = groups.setdefault(r["name"], {"name": r["name"], "source": "log", "matches": 0,
                                          "seen": "", "won": 0, "lost": 0, "_c": Counter()})
        g["matches"] += 1
        g["seen"] = max(g["seen"], (r["seen_at"] or "")[:10])
        g["won"] += r["won"] == 1
        g["lost"] += r["won"] == 0
        for c in {c["name"] for c in _loads(r["cards"], [])}:
            g["_c"][c] += 1
    out = []
    for g in sorted(groups.values(), key=lambda g: (-g["matches"], g["name"]))[:limit]:
        c = g.pop("_c")
        g["cards_seen"] = [{"name": n, "in": k} for n, k in c.most_common(12)]
        out.append(g)
    return out


# ------------------------------------------------------------------- create

def _still_placeholder(name: str, seed: dict) -> bool:
    """Is the build still called what it was called before anyone knew what
    it was? A start with a pasted list is named from its WORDS (`placeholder`),
    not from the first five words of a decklist."""
    want = seed.get("placeholder")
    if want:
        return name == want or re.fullmatch(re.escape(want) + r" \(\d+\)", name) is not None
    return _is_idea_name(name, seed.get("text") or "")


def _is_idea_name(name: str, text: str) -> bool:
    """Is `name` still `_idea_name(text)`, or the "(2)" that `unique_deck_name`
    made of it when two ideas began with the same five words?"""
    want = _idea_name(text)
    return bool(want) and (name == want or re.fullmatch(re.escape(want) + r" \(\d+\)", name)
                           is not None)


def _idea_name(text: str) -> str:
    """An idea start's name until the build has a better one: its first five
    words. Brew 218 kept "Check out my historic azorious…" after `start_from`
    had told it which deck it was; `_finish` compares against this to know the
    name is still the placeholder."""
    words = (text or "").split()
    name = " ".join(words[:5]) + ("…" if len(words) > 5 else "")
    return name[:1].upper() + name[1:]


def _budget(v) -> float | None:
    """A budget as the brew keeps it, in the member's market (`prices`): a
    bare number, because the bill it is held against is one. None is "no
    budget", not 0."""
    if v is None:
        return None
    if isinstance(v, bool):
        raise ValueError("budget is an amount of money")
    try:
        b = float(v)
    except (TypeError, ValueError):
        raise ValueError("budget is an amount of money")
    if not b > 0 or b != b or b > 1_000_000:
        raise ValueError("budget is an amount of money, more than 0")
    return round(b, 2)


def _bracket(v, fmt: str) -> int | None:
    """A target bracket, 1-5, for a format that has brackets (Commander and
    Brawl, the formats the audit detects one for); None clears it."""
    from . import formats as FM
    if v is None:
        return None
    if not FM.get(fmt).has_commander:
        raise ValueError(f"a bracket is a Commander setting; {FM.get(fmt).name} has none")
    if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 5:
        raise ValueError("bracket is 1 to 5")
    return v


def _commander_oid(conn, fmt: str, wanted: str) -> tuple[str, str]:
    """(oracle_id, name) of a card that may lead a deck in `fmt`, or
    ValueError with the reason a person can read."""
    from . import formats as FM
    oid = _resolve(conn, wanted)
    if not oid:
        raise ValueError(f"no card called {wanted!r}")
    probs = FM.commander_problems(conn, fmt, [{"oracle_id": oid}])
    if probs:
        raise ValueError(probs[0]["detail"])
    return oid, _card_names(conn, [oid])[oid]


# The last N turns of Ask's conversation a handoff carries (M4): what was
# decided, ruled on and ruled out, without the whole drawer. Each turn capped,
# so a pasted list in Ask cannot ride into every Brew turn after it.
ASK_TURNS = 8
ASK_TURN_CHARS = 2000


def _ask_content(from_ask) -> dict:
    """`from_ask` ({transcript: AskTurn[], handoff: Handoff}) as the `'ask'`
    row stores it: {summary, handoff, transcript}. Checked here, since the
    page sends it and the model reads it every turn after."""
    if not isinstance(from_ask, dict):
        raise ValueError("from_ask is {transcript, handoff}")
    h = from_ask.get("handoff")
    if not isinstance(h, dict):
        raise ValueError("from_ask.handoff is what Ask settled")

    def rows(v) -> list:
        return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []

    def strs(v) -> list[str]:
        return [str(x).strip()[:400] for x in v if str(x or "").strip()][:12] \
            if isinstance(v, list) else []

    def cards(v) -> list[dict]:
        out = []
        for c in rows(v)[:40]:
            name = str(c.get("name") or "").strip()
            try:
                qty = int(c.get("qty") or 1)
            except (TypeError, ValueError):
                qty = 1
            if name:
                out.append({"name": name[:200], "qty": max(1, qty)})
        return out

    agreed = h.get("agreed") if isinstance(h.get("agreed"), dict) else {}
    handoff = {"summary": str(h.get("summary") or "").strip()[:1000],
               "agreed": {"add": cards(agreed.get("add")), "remove": cards(agreed.get("remove"))},
               "said": strs(h.get("said")), "readings": strs(h.get("readings"))}
    turns = [{"role": t.get("role"), "content": str(t.get("content") or "")[:ASK_TURN_CHARS]}
             for t in rows(from_ask.get("transcript"))
             if t.get("role") in ("user", "assistant")][-ASK_TURNS:]
    return {"summary": handoff["summary"] or "Changes agreed in Ask", "handoff": handoff,
            "transcript": turns}


def _store_ask(conn, deck_id: int, from_ask) -> None:
    """One `brew_turn` row, role `'ask'` (brew-merge 5.4), uncommitted. It
    starts no turn of its own; `_messages` draws it as "From Ask" and
    `_context` carries it to every turn, since history keeps words only."""
    conn.execute("INSERT INTO brew_turn (deck_id, at, role, content) VALUES (?,?,?,?)",
                 (deck_id, _now(), "ask", json.dumps(_ask_content(from_ask))))
    conn.execute("UPDATE brew SET updated_at=? WHERE deck_id=?", (_now(), deck_id))


def _ask_target(conn, seed: dict) -> int | None:
    """The brew a handoff continues instead of starting another (M4): the deck
    itself when Ask was on a brew, else the open brew of that deck that
    "Continue brew" opens (brew-apply D42: `open_brews`, newest first)."""
    did = seed.get("deck_id") if isinstance(seed, dict) else None
    if seed.get("kind") != "list" or did is None:
        return None
    try:
        did = int(did)
    except (TypeError, ValueError):
        return None
    if conn.execute("SELECT 1 FROM brew WHERE deck_id=?", (did,)).fetchone():
        return did
    mine = open_brews(conn, did)
    return mine[0]["deck_id"] if mine else None


def create(conn: sqlite3.Connection, seed: dict, fmt: str, bo: int | None = None,
           effort: str | None = None, name: str | None = None, *,
           commander: str | None = None, budget=None, bracket=None,
           prefer_owned: bool = False, from_ask: dict | None = None) -> int:
    """Create the draft deck and its brew row; return the deck id. `seed` is a
    BrewSeed: {kind: card|idea|list|archetype|commander, text, card?,
    deck_id?, archetype?}. A `list` seed copies that deck's cards in; a `card`
    seed puts the card in as its first pencilled batch; a `commander` seed
    (and the `commander` setting, which the start page reads out of the box)
    puts a legal commander in the command zone.

    No model call: the page sends the first turn, so a build that is created
    and never talked to costs nothing.

    A `list` seed's cards come in KEPT, not pencilled: they are the person's
    own list, and nothing about them is a proposal to strike. A pasted list
    (`text` with no `deck_id`) is parsed like any paste; names it could not
    read are kept on the seed as `unresolved` so the first turn hears about
    them instead of their silently vanishing.

    One engine for both frames (brew-merge M1). In a Commander format `bo` is
    ignored (stored as 1: one game, no sideboard), the effort defaults to
    medium (M10), and `budget` and `bracket` (`deck.target_bracket`) are kept
    for M9. `from_ask` is Ask's handoff (M4): stored as an `'ask'` row, and
    when the seed's deck already has an open brew -- or IS a brew -- that brew
    is continued and its id returned, rather than a second copy made.
    """
    from . import advisor as AD
    from . import edit as E
    from . import formats as FM

    fmt = (fmt or "").strip().lower()
    if fmt not in FM.FORMATS:
        raise ValueError(f"unknown format {fmt!r}")
    rules = FM.get(fmt)
    cmdr = rules.has_commander
    seed = dict(seed or {})
    if from_ask is not None:
        _ask_content(from_ask)                 # refuse a bad handoff before anything
        target = _ask_target(conn, seed)
        if target is not None:
            _store_ask(conn, target, from_ask)
            conn.commit()
            return target
    if cmdr:
        bo = 1
    else:
        try:
            bo = int(bo if bo is not None else 3)
        except (TypeError, ValueError):
            raise ValueError("bo is 1 or 3")
        if bo not in (1, 3):
            raise ValueError("bo is 1 or 3")
    effort = (effort or default_effort(fmt)).lower()
    if effort not in EFFORTS:
        raise ValueError(f"effort is one of {', '.join(EFFORTS)}")
    budget = _budget(budget)
    bracket = _bracket(bracket, fmt)
    kind = seed.get("kind")
    if kind not in SEED_KINDS:
        raise ValueError(f"a seed is one of {', '.join(SEED_KINDS)}")
    text = (seed.get("text") or "").strip()
    seed["text"] = text

    card_oid = None
    lead: tuple[str, str] | None = None        # (oracle_id, name) for the command zone
    copy: dict[tuple[str, str], int] = {}
    fallback = ""
    keep = zones_of(fmt)
    if kind == "commander":
        if not cmdr:
            raise ValueError(f"{rules.name} has no commander; start from a card instead")
        lead = _commander_oid(conn, fmt, (seed.get("card") or text).strip())
        seed["card"] = lead[1]
        fallback = lead[1]
    elif kind == "card":
        wanted = (seed.get("card") or text).strip()
        card_oid = _resolve(conn, wanted)
        if not card_oid:
            raise ValueError(f"no card called {wanted!r}")
        seed["card"] = _card_names(conn, [card_oid])[card_oid]
        fallback = seed["card"]
    elif kind == "list":
        if seed.get("deck_id") is not None:
            src = conn.execute("SELECT id, name FROM deck WHERE id=?",
                               (seed["deck_id"],)).fetchone()
            if not src:
                raise ValueError(f"no deck {seed['deck_id']} to start from")
            # Stored as the id the deck has, so `originals`' JSON join and
            # `_compare_preset` match it whatever type the request sent.
            seed["deck_id"], seed["deck"] = src["id"], src["name"]
            marks = ",".join("?" * len(keep))
            for oid, zone, q in conn.execute(
                    f"""SELECT oracle_id, zone, quantity FROM deck_card
                        WHERE deck_id=? AND zone IN ({marks})""", (src["id"], *keep)):
                copy[(oid, zone)] = copy.get((oid, zone), 0) + q
            fallback = f"{src['name']} (brew)"
        elif text:
            resolved, unresolved = E.resolve_entries(conn, E.parse_decklist(text, fmt))
            for q, oid, zone, _ in resolved:
                if zone in keep:
                    copy[(oid, zone)] = copy.get((oid, zone), 0) + q
            if unresolved:
                seed["unresolved"] = unresolved
            if not copy:
                raise ValueError("no cards could be read from that list")
            fallback = E.parse_deck_name(text) or "Pasted list"
        else:
            raise ValueError("a list seed needs one of your decks or a pasted list")
    elif kind == "archetype":
        wanted = (seed.get("archetype") or text).strip()
        if not wanted:
            raise ValueError("name the archetype to start from")
        # The field's own spelling when there is one, so the model's
        # `archetype` lookup lands first time: "izzet prowess, made mine"
        # resolves to the field's `Izzet Prowess`. Commander has no field.
        pick = None if cmdr else AD.resolve_archetype(conn, wanted, fmt)[0]
        seed["archetype"] = pick or wanted
        fallback = seed["archetype"]
    else:
        if not text:
            raise ValueError("say what the idea is")
        fallback = _idea_name(text)
        # A pasted decklist in the one box (D45): named from the words around
        # it, or the list's own About name -- "Deck 4 Ornithopter 4 Memnite…"
        # is not a name. Kept on the seed so `_finish` still knows it for the
        # placeholder once `start_from` names the build properly.
        found = E.find_lists(conn, text, fmt)
        if found["lists"]:
            prose = " ".join(p["text"] for p in found["parts"] if "text" in p).strip()
            fallback = (_idea_name(prose) if prose
                        else found["lists"][0]["name"] or "Pasted list")
            seed["placeholder"] = fallback
            # The words alone, for THE BUILD SO FAR: the opening is repeated
            # there every turn, and a 75-line export would ride along each time.
            seed["words"] = prose
    if commander and lead is None:
        # The start page's reading of the box ("Meren for the pod"), as a
        # setting beside any seed. A deck that came with its own commander
        # keeps it: the setting names one only for an empty command zone.
        if not cmdr:
            raise ValueError(f"{rules.name} has no commander")
        if not any(z == "commander" for (_, z) in copy):
            lead = _commander_oid(conn, fmt, str(commander).strip())
            seed.setdefault("card", lead[1])

    # D53: a best-of-one build keeps a sideboard that fits a wishboard; a
    # bigger one is a Bo3 board and stays where it came from, counted on the
    # seed so the first turn hears about it.
    side = sum(q for (_, z), q in copy.items() if z == "side")
    if not cmdr and bo == 1 and side > WISHBOARD:
        copy = {k: q for k, q in copy.items() if k[1] != "side"}
        seed["side_left_out"] = side
    deck_name = E.unique_deck_name(conn, (name or "").strip() or fallback or "New brew")
    deck_id = E.create_deck(conn, deck_name, fmt, source="brew")
    if bracket is not None:
        conn.execute("UPDATE deck SET target_bracket=? WHERE id=?", (bracket, deck_id))
    if lead is not None:
        copy[(lead[0], "commander")] = 1
    if copy:
        from . import versions as V
        conn.executemany(
            "INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
            [(deck_id, o, z, q) for (o, z), q in copy.items()])
        if lead is not None:
            _set_note(conn, deck_id, lead[0], "commander", {
                "package": COMMANDER_PACKAGE, "kind": None,
                "why": "The deck's commander.", "batch_id": None})
        if kind == "list":
            # D31: what the build started from, saved as its cards come in, so
            # every later turn can say how far the deck has moved from it.
            V.snapshot(conn, deck_id, "start",
                       f"start: {src['name'] if seed.get('deck_id') is not None else fallback}")
    thesis = _thesis({})
    if kind in ("card", "commander") or (lead is not None and kind != "list"):
        thesis["job"] = {"card": seed["card"], "engine": None, "model": None, "mine": None}
    now = _now()
    conn.execute(
        """INSERT INTO brew (deck_id, bo, effort, seed, thesis, status, created_at,
                             updated_at, budget, prefer_owned)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (deck_id, bo, effort, json.dumps(seed), json.dumps(thesis), "draft", now, now,
         budget, 1 if prefer_owned else 0))
    if from_ask is not None:
        _store_ask(conn, deck_id, from_ask)
    conn.commit()
    if card_oid:
        # One copy, pencilled: how many the deck wants is the first thing the
        # build decides (D5), and a strikeable single is the honest default.
        _apply_batch(conn, deck_id, None, {
            "add": [{"oracle_id": card_oid, "name": seed["card"], "qty": 1,
                     "zone": "main", "package": SEED_PACKAGE, "kind": None,
                     "why": "The card this build started from."}],
            "remove": [], "refused": []})
        conn.commit()
    return deck_id


# ------------------------------------------------------------------ listing

def listing(conn: sqlite3.Connection) -> list[dict]:
    """Every brew the member has, newest first (BrewSummary). "Updated" is
    the later of the brew's own clock (a turn, a thesis edit) and the deck's
    (any card change, including on the deck page)."""
    from . import formats as FM
    rows = conn.execute(
        """SELECT b.deck_id, d.name, d.format, b.status, b.bo,
                  MAX(b.updated_at, COALESCE(d.updated_at, '')) AS updated_at,
                  (SELECT COALESCE(SUM(quantity), 0) FROM deck_card
                    WHERE deck_id = b.deck_id AND zone = 'main') AS main,
                  (SELECT COALESCE(SUM(quantity), 0) FROM deck_card
                    WHERE deck_id = b.deck_id AND zone IN ('main', 'commander')) AS count
             FROM brew b JOIN deck d ON d.id = b.deck_id
            ORDER BY updated_at DESC, b.deck_id DESC""").fetchall()
    out = []
    for r in rows:
        # brew-merge: a row says "Commander · 63 of 100" or "Historic · Bo1 ·
        # 60 of 60", so it needs the frame, the count with the commander, and
        # the size. Bo is a 60-card setting: null on a Commander row.
        f = FM.FORMATS.get(r["format"])
        cmdr = bool(f and f.has_commander)
        out.append({"deck_id": r["deck_id"], "name": r["name"], "format": r["format"],
                    "status": r["status"], "main": r["main"], "updated_at": r["updated_at"],
                    "frame": "commander" if cmdr else "constructed",
                    "bo": None if cmdr else r["bo"], "count": r["count"],
                    "size": f.deck_size if f else 60})
    return out


def chip(conn: sqlite3.Connection, deck_id: int) -> dict | None:
    """Where a deck's build stands, for the chip on the deck page's meta line
    (brew-polish item 2): {status, pencilled, reraised}, or None for a deck
    that is not a brew.

    Three small reads by deck id and no audit: the deck page is the pod's
    primary face, and this rides on every load of it.

    `pencilled` is the copies an open batch still has waiting on the person
    -- adds and removals they have not struck. `reraised` counts the risks
    the engine brought back (D13) that the person has not answered: a risk is
    re-raised as a turn starts and argued in that turn's answer, so it is
    answered once a LATER message exists -- two of the person's messages
    stamped after it. A turn that failed outright stored no message, so its
    re-raised risk still shows."""
    row = conn.execute("SELECT status FROM brew WHERE deck_id=?", (deck_id,)).fetchone()
    if not row:
        return None
    waiting = 0
    for r in conn.execute("""SELECT cards, struck FROM brew_batch WHERE deck_id=?
                              AND status IN ('pencilled', 'reopened')""", (deck_id,)):
        # Defensive about shape: this runs on every deck page load, and a
        # malformed row must cost the chip a number, never the page.
        cards = _loads(r["cards"], {})
        if not isinstance(cards, dict):
            continue
        struck = {(s.get("oracle_id"), s.get("zone")) for s in _loads(r["struck"], [])
                  if isinstance(s, dict)}
        for e in (cards.get("add") or []) + (cards.get("remove") or []):
            if isinstance(e, dict) and (e.get("oracle_id"), e.get("zone")) not in struck:
                try:
                    waiting += int(e.get("qty") or 0)
                except (TypeError, ValueError):
                    pass
    reraised = conn.execute(
        """SELECT COUNT(*) FROM brew_risk r WHERE r.deck_id=? AND r.reraised_at IS NOT NULL
             AND (SELECT COUNT(*) FROM brew_turn t WHERE t.deck_id=r.deck_id
                   AND t.role='user' AND t.at > r.reraised_at) < 2""", (deck_id,)).fetchone()[0]
    return {"status": row["status"], "pencilled": waiting, "reraised": reraised,
            "original": _original_ref(conn, deck_id)}


# ------------------------------------------- the deck a brew came from
#
# brew-apply.md. Every start from a deck was a copy and nothing went back:
# "I can foresee multiple conversations from 1 imported "Main" list deck and
# Brew making 10 copies" (Chris, 2026-10-14). A brew OF a deck is a `list`
# seed whose `deck_id` names a deck that still exists. A card or idea start
# has no original: brew 216 IS The Theorist deck, not a copy of one.

_ORIGINALS = """SELECT b.deck_id AS brew, o.id AS original, o.name AS name
                  FROM brew b JOIN deck o ON o.id = json_extract(b.seed, '$.deck_id')
                 WHERE json_extract(b.seed, '$.kind') = 'list' AND o.id <> b.deck_id"""


def originals(conn: sqlite3.Connection) -> dict[int, int]:
    """{brew's deck id: its original's deck id}, for every brew of a deck.
    One read for the Decks list and the model's library, which hide these
    brews (D43); a deleted original drops out, and its brews come back."""
    try:
        return {r["brew"]: r["original"] for r in conn.execute(_ORIGINALS)}
    except sqlite3.OperationalError as e:
        if "no such table" not in str(e):
            raise
        return {}


def original(conn: sqlite3.Connection, deck_id: int) -> int | None:
    """The deck this brew was started from, while it exists; else None."""
    ref = _original_ref(conn, deck_id)
    return ref["id"] if ref else None


def _original_ref(conn, deck_id: int) -> dict | None:
    row = conn.execute(_ORIGINALS + " AND b.deck_id = ?", (deck_id,)).fetchone()
    return {"id": row["original"], "name": row["name"]} if row else None


def brews_of(conn: sqlite3.Connection, deck_id: int) -> list[dict]:
    """The brews started from this deck, newest change first:
    [{deck_id, name, status, updated_at}]. "Updated" as `listing` reads it."""
    try:
        rows = conn.execute(
            f"""SELECT b.deck_id, d.name, b.status,
                       MAX(b.updated_at, COALESCE(d.updated_at, '')) AS updated_at
                  FROM ({_ORIGINALS}) x JOIN brew b ON b.deck_id = x.brew
                  JOIN deck d ON d.id = b.deck_id
                 WHERE x.original = ?
                 ORDER BY updated_at DESC, b.deck_id DESC""", (deck_id,)).fetchall()
    except sqlite3.OperationalError as e:
        if "no such table" not in str(e):
            raise
        return []
    return [dict(r) for r in rows]


def open_brews(conn: sqlite3.Connection, deck_id: int) -> list[dict]:
    """The `draft` brews of this deck (D42): what "Continue brew" opens, and
    what `start_from` names before it makes another copy."""
    return [b for b in brews_of(conn, deck_id) if b["status"] == "draft"]


# ----------------------------------------------------- apply (D38-D41)

def _base(conn, deck_id: int) -> dict | None:
    """The brew's base (D41): its latest `start` or `applied` version -- the
    list it last shared with its original. Apply's guard reads the original
    against it, and drift reads from it. {id, at, reason, label, cards}."""
    try:
        row = conn.execute("""SELECT * FROM deck_version WHERE deck_id=?
                               AND reason IN ('start', 'applied')
                               ORDER BY id DESC LIMIT 1""", (deck_id,)).fetchone()
    except sqlite3.OperationalError as e:
        if "no such table" not in str(e):
            raise
        return None
    if not row:
        return None
    return {"id": row["id"], "at": row["at"], "reason": row["reason"],
            "label": row["label"], "cards": _loads(row["cards"], [])}


def _zones(bo: int, wishboard: int = 0, fmt: str | None = None) -> tuple[str, ...]:
    """What Apply writes (D40, revised by D53): a Bo3 brew its main deck and
    sideboard; a Bo1 brew its main deck, and its sideboard too when it holds
    a wishboard. A Bo1 brew with none still leaves the original's sideboard
    alone -- wiping it would be the loss nobody asked for that D40 was about.
    A Commander brew writes its main deck and command zone (brew-merge E1),
    and leaves the original's maybe-board alone, as every brew does."""
    if fmt and frame(fmt) == "commander":
        return ("main", "commander")
    return ("main", "side") if bo != 1 or wishboard else ("main",)


def _side_count(conn, deck_id: int) -> int:
    return conn.execute("SELECT COALESCE(SUM(quantity), 0) FROM deck_card "
                        "WHERE deck_id=? AND zone='side'", (deck_id,)).fetchone()[0]


def _rows(conn, deck_id: int) -> list[dict]:
    return [{"oracle_id": o, "zone": z, "quantity": q} for o, z, q in conn.execute(
        "SELECT oracle_id, zone, quantity FROM deck_card WHERE deck_id=?", (deck_id,))]


def _keyed(cards: list[dict], zones: tuple[str, ...]) -> dict[tuple[str, str], int]:
    out: dict[tuple[str, str], int] = {}
    for c in cards:
        if c.get("zone") in zones:
            k = (c["oracle_id"], c["zone"])
            out[k] = out.get(k, 0) + int(c["quantity"])
    return out


def preview(conn: sqlite3.Connection, deck_id: int) -> dict:
    """What Apply would do, changing nothing (BrewApply, `applied: false`).

    `changes` is the original now against the brew, in the zones Apply writes
    -- what the original's list would become. `conflict` is set when the
    original has moved since the brew's base (an "Update from list", or
    another brew applied first): its `in`/`out` are what moved THERE, which
    is what an Apply would undo. Without the guard, two brews off one deck
    silently undo each other. A brew with no base cannot show the original
    hasn't moved, so that is a conflict too, with no lines.

    `pencilled` is the copies still under the pencil: Apply keeps them, since
    the draft the page shows is the one that goes (D39, changed 2026-10-14).
    """
    from . import compare as C
    b = _brew(conn, deck_id)
    ref = _original_ref(conn, deck_id)
    if not ref:
        raise ValueError("this brew did not start from one of your decks, so there "
                         "is nothing to apply it to")
    zones = _zones(b["bo"], _side_count(conn, deck_id), b["format"])
    mine, theirs = _rows(conn, deck_id), _rows(conn, ref["id"])
    keep = lambda cards: [c for c in cards if c["zone"] in zones]
    moves = C.card_moves(conn, keep(theirs), keep(mine))
    base = _base(conn, deck_id)
    conflict = None
    if base is None:
        conflict = {"from": None, "in": [], "out": []}
    elif _keyed(base["cards"], zones) != _keyed(theirs, zones):
        moved = C.card_moves(conn, keep(base["cards"]), keep(theirs))
        conflict = {"from": _baseline_from(base), "in": moved["in"], "out": moved["out"]}
    # What is still under the pencil, named: Apply keeps it, so the page says
    # what it is keeping before the press, not after.
    waiting = []
    for r in conn.execute("""SELECT * FROM brew_batch WHERE deck_id=?
                              AND status IN ('pencilled', 'reopened') ORDER BY id""",
                          (deck_id,)):
        x = _batch_out(r)
        struck = {(s.get("oracle_id"), s.get("zone")) for s in x["struck"]
                  if isinstance(s, dict)}
        waiting += [{"sign": sign, "name": e["name"], "qty": e["qty"], "zone": e["zone"]}
                    for sign, key in (("+", "add"), ("-", "remove")) for e in x[key]
                    if (e["oracle_id"], e["zone"]) not in struck]
    # A Commander brew is stored as bo 1 ("one game, no sideboard"), and the
    # Apply panel read that 1 as Bo1: on deck 196 it said "This best-of-one
    # build holds no wishboard, so Meren's sideboard stays as it is"
    # (2026-11-06). No bo on Commander, as `state` and `listing` do.
    from . import formats as FM
    bo = None if FM.get(b["format"]).has_commander else b["bo"]
    return {"original": ref, "bo": bo, "side": "side" in zones, "applied": False,
            "changes": {"in": moves["in"], "out": moves["out"]},
            "changed": max(sum(c["qty"] for c in moves["in"]),
                           sum(c["qty"] for c in moves["out"])),
            "pencilled": sum(int(w["qty"] or 0) for w in waiting),
            "waiting": waiting, "conflict": conflict}


def apply(conn: sqlite3.Connection, deck_id: int, force: bool = False) -> dict:
    """Make the original's list this brew's list (D38), in one commit:

    1. the original's old list, as a `replace` version labelled with the
       brew's name, so it is undone from `versions` like any replace;
    2. the original's cards, in the zones the brew's Bo writes (D40);
    3. the brew's own list as an `applied` version: its new base (D41), so
       drift reads "since you applied" and the next Apply is not a conflict;
    4. every pencilled or reopened batch kept (D39): what went is what the
       page showed.

    Then the original is audited, as "Update from list" does. A moved
    original (`preview`'s conflict) is not overwritten unless `force`: the
    answer is the preview, `applied: false`, for the page to ask. The brew
    stays a draft: updating a deck is a running thing, and the person marks
    it done when they are.
    """
    from . import edit as E
    from . import versions as V
    out = preview(conn, deck_id)
    if out["conflict"] and not force:
        return out
    b = _brew(conn, deck_id)
    orig, zones = out["original"]["id"], _zones(b["bo"], _side_count(conn, deck_id),
                                                b["format"])
    mine = _rows(conn, deck_id)
    moved = E.replace_from_cards(conn, orig, mine, zones,
                                 f"before applying {b['name']}", commit=False)
    base = _base(conn, deck_id)
    now = _now()
    every = ("main", "side", "commander")
    if base is None or _keyed(base["cards"], every) != _keyed(mine, every):
        V.snapshot(conn, deck_id, "applied", f"applied to {out['original']['name']}", at=now)
    _keep_open(conn, deck_id)
    conn.execute("UPDATE brew SET updated_at=? WHERE deck_id=?", (now, deck_id))
    conn.commit()
    if moved:
        from . import audit as A
        try:
            A.persist(conn, orig, A.audit(conn, orig))
        except Exception as e:      # the apply landed; its audit must not undo the answer
            print(f"[brew] audit after applying {deck_id} to {orig} failed: {e}", flush=True)
    return out | {"applied": True, "conflict": None}


def _applied_since(conn, deck_id: int) -> list[str]:
    """The SINCE YOUR LAST ANSWER line for an Apply made after the last turn:
    the model should know the person's own deck now holds this list, and
    that what was pencilled was kept by the Apply, not by a message."""
    v = conn.execute("""SELECT at, label FROM deck_version WHERE deck_id=?
                         AND reason='applied' ORDER BY id DESC LIMIT 1""",
                     (deck_id,)).fetchone()
    if not v:
        return []
    last = conn.execute("SELECT MAX(at) FROM brew_turn WHERE deck_id=? AND role <> 'ask'",
                        (deck_id,)).fetchone()[0]
    if last and last >= v["at"]:
        return []
    return [f"The player APPLIED this draft ({v['label'] or 'applied'}, {_day(v['at'])}): "
            "their own deck now holds this list, and drift is measured from it. "
            "Whatever was pencilled then was kept by that."]


# -------------------------------------------------------------------- state

def _batches(conn, deck_id) -> list[dict]:
    return [_batch_out(r) for r in conn.execute(
        "SELECT * FROM brew_batch WHERE deck_id=? ORDER BY id", (deck_id,))]


def _batch_card(e: dict) -> dict:
    """A stored batch entry as `BrewBatchCard`. The stored one also carries
    `was` (the note it replaced), which is the server's business only.
    `price`/`rarity` are filled by `_costed` where a page will read them
    (the state, the `batch` event); None until then, never guessed."""
    return {"oracle_id": e.get("oracle_id"), "name": e.get("name"),
            "qty": e.get("qty", 0), "zone": e.get("zone", "main"),
            "package": e.get("package"), "kind": e.get("kind"),
            "why": e.get("why") or "", "price": None, "rarity": None}


def _batch_out(r) -> dict:
    cards = _loads(r["cards"], {})
    return {"id": r["id"], "turn_id": r["turn_id"], "at": r["at"],
            "add": [_batch_card(e) for e in cards.get("add") or []],
            "remove": [_batch_card(e) for e in cards.get("remove") or []],
            "refused": list(cards.get("refused") or []),
            "struck": list(_loads(r["struck"], [])),
            "status": r["status"]}


def _cards(conn, deck_id) -> list[dict]:
    """Main, side and the command zone, each with its note, the commander
    first. Faces fill the cost a modal or transform card keeps only per face
    (cardtext), as on the deck page. The command zone since brew-merge E1:
    without it a full Commander draft read 99 of 100."""
    from .cards import land_sql
    from .cardtext import cost_sql
    rows = conn.execute(
        f"""SELECT dc.oracle_id, dc.zone, dc.quantity, c.name, {cost_sql('c')} AS mana_cost,
                   c.mana_value, {land_sql('c')} AS is_land,
                   n.package, n.kind, n.why, n.batch_id
              FROM deck_card dc JOIN card c USING(oracle_id)
              LEFT JOIN deck_card_note n ON n.deck_id = dc.deck_id
                   AND n.oracle_id = dc.oracle_id AND n.zone = dc.zone
             WHERE dc.deck_id = ? AND dc.zone IN ('main', 'side', 'commander')
             ORDER BY dc.zone <> 'commander', dc.zone <> 'main', c.mana_value, c.name""",
        (deck_id,)).fetchall()
    return [dict(r) for r in rows]


def _packages(cards: list[dict], status: dict[int, str],
              wins: frozenset[str] = frozenset()) -> list[dict]:
    """Cards grouped by what they do for the thesis. Ordered by kind (win
    conditions first, then engine, interaction, card flow, mana and other),
    then by when the package first arrived, with the unfiled cards at the end.
    `wins` is `_wincons`'s count, so a card the thesis says wins is marked in
    whatever package it was filed under."""
    groups: dict[str, dict] = {}
    for c in cards:
        # An unfiled commander -- copied in with its deck, or set on the deck
        # page -- is still the deck's commander, not a card waiting for a home.
        name = c["package"] or (COMMANDER_PACKAGE if c["zone"] == "commander" else UNSORTED)
        g = groups.setdefault(name, {"name": name, "kinds": {}, "first": None,
                                     "cards": []})
        if c["kind"]:
            g["kinds"][c["kind"]] = g["kinds"].get(c["kind"], 0) + c["quantity"]
        if c["batch_id"] is not None:
            g["first"] = c["batch_id"] if g["first"] is None else min(g["first"], c["batch_id"])
        g["cards"].append({
            "oracle_id": c["oracle_id"], "name": c["name"], "mana_cost": c["mana_cost"],
            "qty": c["quantity"], "zone": c["zone"],
            # The bar's land count and its lands panel read this one flag;
            # guessing from a missing mana cost misread a spell//land.
            "is_land": bool(c["is_land"]),
            "package": c["package"], "kind": c["kind"], "why": c["why"],
            "pencilled": status.get(c["batch_id"]) in ("pencilled", "reopened"),
            "batch_id": c["batch_id"],
            "wincon": c["zone"] == "main" and c["oracle_id"] in wins})
    out = []
    for g in groups.values():
        kind = max(g["kinds"], key=g["kinds"].get) if g["kinds"] else None
        out.append({"name": g["name"], "kind": kind,
                    "n": sum(c["qty"] for c in g["cards"]), "cards": g["cards"],
                    # The commander's package leads: it is what the deck is.
                    "_order": (not all(c["zone"] == "commander" for c in g["cards"]),
                               g["name"] == UNSORTED,
                               KINDS.index(kind) if kind in KINDS else len(KINDS),
                               g["first"] if g["first"] is not None else 1 << 30)})
    out.sort(key=lambda p: p.pop("_order"))
    return out


def _risk_out(r, m: dict | None) -> dict:
    return {"id": r["id"], "note": r["note"], "metric": r["metric"],
            "value": r["value"], "worse_if": r["worse_if"],
            "now": _metric(m, r["metric"]), "raised_at": r["raised_at"],
            "overruled_at": r["overruled_at"], "reraised_at": r["reraised_at"]}


def _risks(conn, deck_id, m: dict | None) -> list[dict]:
    return [_risk_out(r, m) for r in conn.execute(
        "SELECT * FROM brew_risk WHERE deck_id=? ORDER BY id", (deck_id,))]


def _turns(conn, deck_id) -> list[dict]:
    """The transcript, grouped: each turn opens on a person's message and
    holds everything the model did in answer, in order. An `'ask'` row (M4)
    is a group of its own, `ask` set and no `user`: it answers nothing and
    nothing answers it, so it must not join the turn before it."""
    turns: list[dict] = []
    for r in conn.execute("SELECT id, at, role, content FROM brew_turn "
                          "WHERE deck_id=? ORDER BY id", (deck_id,)):
        row = {"id": r["id"], "at": r["at"], "role": r["role"],
               "msg": _loads(r["content"], {})}
        if r["role"] == "user":
            turns.append({"user": row, "rest": []})
            continue
        if r["role"] == "ask":
            turns.append({"user": None, "ask": row, "rest": []})
            continue
        if not turns:
            turns.append({"user": None, "rest": []})
        turns[-1]["rest"].append(row)
    return turns


def _looked_up(rest: list[dict], idx: dict) -> list[dict]:
    """The cards a turn's lookups returned, as {oracle_id, name}: a `card`
    result carries its id; `search` and `archetype` results are names, read
    through the paste index. Stored results only -- nothing is re-asked."""
    from . import names as N
    out: list[dict] = []
    for r in rest:
        if r["role"] != "tool":
            continue
        res = r["msg"].get("result")
        if not isinstance(res, dict) or "error" in res:
            continue
        name = r["msg"].get("name")
        if name == "card" and res.get("oracle_id") and res.get("name"):
            out.append({"oracle_id": res["oracle_id"], "name": res["name"]})
        elif name in ("search", "archetype"):
            for c in res.get("cards") or []:
                cname = c.get("name") if isinstance(c, dict) else None
                oid = N.resolve_in(idx, cname) if cname else None
                if oid:
                    out.append({"oracle_id": oid, "name": cname})
    return out


def _messages(conn, deck_id, common: list[dict] | None = None) -> list[dict]:
    """The transcript for DISPLAY (BrewMessage): one entry per person's
    message and one per answer, a turn's several model calls joined. A lookup
    shows as its one-line summary, never its JSON -- the pod reads this.

    An `engine` row (D30's re-ask) is neither: it starts no turn and is not
    shown. `unwritten` says the answer described a change the turn never
    made, even after that re-ask. `cards` is what an answer may link (D35):
    what its turn looked up and proposed, plus `common` -- the draft and the
    win-con cards -- each card once."""
    from . import names as N
    batch_of = {r[0]: r[1] for r in conn.execute(
        "SELECT turn_id, id FROM brew_batch WHERE deck_id=? AND turn_id IS NOT NULL",
        (deck_id,))}
    batches = {b["id"]: b for b in _batches(conn, deck_id)}
    turns = _turns(conn, deck_id)
    idx = N.index(conn) if any(r["role"] == "tool" for t in turns for r in t["rest"]) else {}
    pasted_ = _list_rows(conn, deck_id)
    out: list[dict] = []
    for t in turns:
        if t.get("ask"):
            # M4: the conversation Ask handed off, drawn as "From Ask". `text`
            # is its summary; the page reads the rest from `handoff` and
            # `ask_transcript`.
            a = t["ask"]["msg"]
            out.append({"id": t["ask"]["id"], "at": t["ask"]["at"], "role": "ask",
                        "text": a.get("summary") or "", "handoff": a.get("handoff"),
                        "ask_transcript": a.get("transcript") or [], "tools": [],
                        "batch_id": None, "unwritten": False, "cards": [],
                        "lists": [], "field_edits": []})
            continue
        u = t["user"]
        if u:
            said = u["msg"].get("text") or ""
            # D45: the page draws each marker in `text` as the list it stands
            # for -- what was pasted, read, and where it went.
            out.append({"id": u["id"], "at": u["at"], "role": "user",
                        "text": said, "tools": [], "batch_id": None,
                        "unwritten": False, "cards": [], "field_edits": [],
                        "handoff": None, "ask_transcript": [],
                        "lists": [list_out(conn, pasted_[k]) for k in _MARK.findall(said)
                                  if k in pasted_]})
        said = [r for r in t["rest"] if r["role"] == "assistant"]
        if not said:
            continue
        texts = [(r["msg"].get("text") or "").strip() for r in said]
        tools = [{"name": c.get("name"), "summary": c.get("summary") or c.get("name")}
                 for r in said for c in r["msg"].get("tool_calls") or []]
        bid = batch_of.get(u["id"]) if u else None
        b = batches.get(bid) or {"add": [], "remove": []}
        refs = _looked_up(t["rest"], idx) + [
            {"oracle_id": e["oracle_id"], "name": e["name"]} for e in b["add"] + b["remove"]]
        refs += common or []
        seen: set[str] = set()
        cards = []
        for c in refs:
            if c["oracle_id"] and c["name"] and c["oracle_id"] not in seen:
                seen.add(c["oracle_id"])
                cards.append({"oracle_id": c["oracle_id"], "name": c["name"]})
        out.append({"id": said[0]["id"], "at": said[-1]["at"], "role": "assistant",
                    "text": "\n\n".join(x for x in texts if x), "tools": tools,
                    "batch_id": bid,
                    "unwritten": any(bool(r["msg"].get("unwritten")) for r in said),
                    "cards": cards, "lists": [], "handoff": None, "ask_transcript": [],
                    "field_edits": _edits_out(conn, [e for r in said
                                                     for e in r["msg"].get("field_edits") or []])})
    return out


def _history(conn, deck_id) -> list[dict]:
    """Earlier turns for the MODEL: the person's words and the model's, the
    last HISTORY_TURNS messages, starting on a person's message.

    A past turn's lookups and their results are NOT sent back. Each was asked
    for that turn's question, any of them can be asked again for the cost of
    a call, and what they settled is already in the state block -- the thesis,
    every card's why, the batches, the risks. Kept, they would grow every turn
    by every lookup ever made: one reach or archetype result is a page of
    numbers. Dropping them also means no past `tool_use` ever reaches a
    provider without its result, whatever window the cut lands in.
    """
    msgs: list[dict] = []
    pasted_ = None
    for t in _turns(conn, deck_id):
        if t["user"]:
            said = t["user"]["msg"].get("text") or ""
            if "⟦list" in said:
                pasted_ = _list_rows(conn, deck_id) if pasted_ is None else pasted_
                said = _for_model(conn, deck_id, said, pasted_)
            msgs.append({"role": "user", "text": said})
        # D30's re-ask splits an answer in two, and goes back between them as
        # the user-side turn it was sent as: "I took the Ornithopters" then
        # "nothing changed yet" reads as a contradiction without it. Only
        # when an answer followed it, so two user turns never meet.
        said: list[str] = []
        for r in t["rest"]:
            if r["role"] == "assistant" and (r["msg"].get("text") or "").strip():
                said.append(r["msg"]["text"].strip())
            elif r["role"] == "engine" and said:
                msgs.append({"role": "assistant", "text": "\n\n".join(said)})
                msgs.append({"role": "user", "text": r["msg"].get("text") or "",
                             "engine": True})
                said = []
        if said:
            msgs.append({"role": "assistant", "text": "\n\n".join(said)})
        elif msgs and msgs[-1].get("engine"):
            msgs.pop()
    msgs = msgs[-HISTORY_TURNS:]
    while msgs and (msgs[0]["role"] != "user" or msgs[0].get("engine")):
        msgs.pop(0)
    for m in msgs:
        m.pop("engine", None)
    return msgs


def _guide(cards: list[dict], thesis: dict, fmt: str, bo: int, wc: dict,
           drift: dict | None = None) -> dict:
    """The strip above the draft, read off its own state (D5: never a gate).
    `win_cons` is `_wincons`'s count, distinct cards and copies, so it moves
    when the deck does and says what the thesis panel says; the thesis tick
    needs both an intent and how it wins, the two things D5 says must get
    worked out.

    `win_cons.conditions` is the thesis's win conditions, counted as
    conditions (D34): brew 218 read "2 win cons (4 cards)" beside a thesis
    that wrote four, because the phrase counted distinct cards. `drift` is
    BrewDrift (`_drift`), or None with no start or checkpoint to read from."""
    from . import formats as FM
    f = FM.get(fmt)
    main = [c for c in cards if c["zone"] == "main"]
    spells = [c for c in main if not c["is_land"]]
    if f.has_commander:
        bo = 0              # no sideboard either way
    return {
        "thesis": bool(thesis.get("intent")) and bool(thesis.get("win_cons")),
        "win_cons": {"conditions": len(wc["entries"]), "cards": wc["cards"],
                     "copies": wc["copies"]},
        "core": {"cards": sum(c["quantity"] for c in spells),
                 "packages": len({c["package"] for c in spells if c["package"]})},
        # The deck's count, the commander in it (brew-merge E1: 100 of 100).
        "main": sum(c["quantity"] for c in cards if c["zone"] in FM.SIZE_ZONES),
        "side": sum(c["quantity"] for c in cards if c["zone"] == "side"),
        "lands": sum(c["quantity"] for c in main if c["is_land"]),
        "size": f.deck_size,
        # Bo1: the wishboard's cap (D53), a ceiling rather than a target --
        # none at all is the usual Bo1 deck.
        "sideboard": f.sideboard if bo == 3 else (WISHBOARD if f.sideboard else 0),
        "drift": drift,
    }


def _wildcards(conn, deck_id) -> dict | None:
    from . import wildcards as W
    try:
        return W.deck_cost(conn, deck_id)
    except NotImplementedError:
        return None


def _bill(conn, deck_id) -> dict | None:
    from . import wildcards as W
    try:
        return W.bill(conn, deck_id)
    except NotImplementedError:
        return None


def _price(conn, deck_id) -> float | None:
    """Paper cost of main, side and the command zone at each card's cheapest
    printing, copies counted -- a Commander deck's commander is bought too.
    None when no card in the deck has a price at all."""
    # Correlated per card, not a join on a grouped subquery: that form priced
    # every printing in the corpus to read sixty of them (0.59s measured, on
    # every page load).
    r = conn.execute(
        f"""SELECT SUM(quantity * m), COUNT(m) FROM (
             SELECT dc.quantity,
                    {prices.cheapest_sql(prices.market(conn), "dc.oracle_id")} AS m
               FROM deck_card dc
              WHERE dc.deck_id = ? AND dc.zone IN ('main', 'side', 'commander'))""",
        (deck_id,)).fetchone()
    return round(r[0], 2) if r and r[1] else None


def _waiting(batches: list[dict]) -> int:
    """Copies an open batch still has waiting on the person (`chip`'s count)."""
    n = 0
    for x in batches:
        if x["status"] not in ("pencilled", "reopened"):
            continue
        struck = {(s.get("oracle_id"), s.get("zone")) for s in x["struck"] if isinstance(s, dict)}
        n += sum(int(e.get("qty") or 0) for e in x["add"] + x["remove"]
                 if (e["oracle_id"], e["zone"]) not in struck)
    return n


def _detected(conn, deck_id: int, fmt: str) -> int:
    """The bracket the deck plays at: the audit's persisted one (every turn and
    strike re-audits), else worked out now -- a brew created and not yet
    talked to has never been audited."""
    r = conn.execute("SELECT detected_bracket FROM deck WHERE id=?", (deck_id,)).fetchone()
    if r and r[0] is not None:
        return int(r[0])
    from . import audit as A
    st = A.deck_stats(conn, deck_id, fmt=fmt)
    return A.detect_bracket(conn, st, A.combos_present(conn, deck_id, fmt=fmt))[0]


def _crafts(bill: dict | None) -> str:
    """"8M 16R": the wildcards still to craft, the way the strip says them."""
    if not bill:
        return "none"
    letters = {"mythic": "M", "rare": "R", "uncommon": "U", "common": "C", "unknown": "?"}
    got = [f"{bill['to_craft'][k]}{v}" for k, v in letters.items()
           if (bill.get("to_craft") or {}).get(k)]
    return " ".join(got) or "none"


def _strip(conn, b, fmt: str, guide: dict, waiting: int, budget: float | None,
           price: float | None, bill: dict | None, bracket: dict | None) -> list[dict]:
    """BrewStrip: the four or five numbers the workspace strip shows, picked
    and ordered HERE per frame (M8), so the page renders the list and never
    decides what a frame shows (types.ts `BrewStripItem`).

    Commander: count (of 100, the commander counted), lands, waiting, the
    bill against the budget ($; wildcards in Brawl) and the bracket. 60-card:
    count, lands, win cons, the sideboard or the Bo1 wishboard, and the
    wildcards to craft (Arena) or the bill ($). Tones: `warn` for copies
    still pencilled, a bill over its budget and a bracket above its target
    (M9's amber); `low`/`high` for lands outside the precon band once a
    Commander deck is full (36-40 today); `high` for a count past an exact
    size."""
    from . import formats as FM
    f = FM.get(fmt)
    count, size = guide["main"], guide["size"]
    item = lambda key, label, value, of=None, tone=None: {
        "key": key, "label": label, "value": value, "of": of, "tone": tone}
    out = [item("count", "cards", str(count), str(size),
                "high" if f.exact_size and count > size else None)]
    tone = None
    if f.has_commander and count >= size:
        from . import audit as A
        band = (A.baselines(conn, fmt).get("bands") or {}).get("lands")
        if band:
            tone = "low" if guide["lands"] < band[0] else "high" if guide["lands"] > band[1] else None
    out.append(item("lands", "lands", str(guide["lands"]), tone=tone))
    arena = fmt in _ARENA
    if f.has_commander:
        out.append(item("waiting", "waiting", str(waiting), tone="warn" if waiting else None))
    else:
        out.append(item("wincons", "win cons", str(guide["win_cons"]["conditions"])))
        if b["bo"] == 1:
            out.append(item("side", "wishboard", str(guide["side"]), str(WISHBOARD),
                            "high" if guide["side"] > WISHBOARD else None))
        else:
            out.append(item("side", "sideboard", str(guide["side"]), str(f.sideboard)))
    if arena:
        out.append(item("wildcards", "to craft", _crafts(bill)))
    else:
        p, mkt = price or 0.0, prices.market(conn)
        out.append(item("bill", "bill", mkt.money(p, 0), mkt.money(budget, 0) if budget else None,
                        "warn" if budget and p > budget else None))
    if bracket is not None:
        from . import audit as A
        over = (bracket["target"] is not None and bracket["_n"] is not None
                and A.effective_bracket(bracket["_n"]) > bracket["target"])
        out.append(item("bracket", "bracket", bracket["detected"] or "?",
                        tone="warn" if over else None))
    return out


# ------------------------------------------------------- bands (brew-merge E2)

# The deck page's stat strip (`web/app.py` `_bundle`) and Command Zone's
# "The middle Commander deck runs", in their order and with their words:
# a chip is the strip's cell, not a second reading of it.
_STAT_BANDS = (("lands", "lands"), ("ramp", "ramp"), ("sources", "mana sources"),
               ("avg_mv", "avg cost"), ("tutors", "tutors"), ("salt", "salt"))


def _band_value(key: str, v) -> float:
    """A strip number at the strip's precision: "lands 38.0" is noise."""
    if key == "avg_mv":
        return round(float(v), 2)
    if key == "salt":
        return round(float(v), 1)
    return int(v) if float(v).is_integer() else round(float(v), 1)


def _band(key: str, label: str, value, low, high) -> dict:
    """One BrewBand. Inclusive at both edges, as `audit.stat_verdict` is: a
    deck AT the p20 edge is one of the population, not outside it."""
    return {"key": key, "label": label, "value": value, "low": low, "high": high,
            "status": "low" if value < low else "high" if value > high else "in"}


def bands(conn: sqlite3.Connection, deck_id: int, fmt: str) -> tuple[list[dict], str | None]:
    """BrewState's `bands` and `bands_source`: the draft against the
    population the deck page measures it with, so the drawer's chips are the
    deck page's numbers and cannot disagree with them.

    Commander: the strip's six (lands, ramp, sources, avg cost, tutors, salt)
    against `audit.baselines` -- 198 precons for the mana, 814 player decks
    for the rest -- then the role bands Command Zone draws
    (`role_budget.evaluate`, the middle 60% of 809 player decks). Two role
    rows are left out because the strip already has a chip of that name:
    `ramp` is the same count ("one ramp, everywhere"), and the `tutor` role
    is a wider count than the strip's tutors (any tutor, not only the broad
    and typed ones) -- two chips both called "tutors" reading 2 and 1 would
    be one number with two answers.

    60-card: the same, read off the draft's OWN archetype when the matcher
    is sure of one with `role_budget.MIN_FIELD_N` decks behind it. A
    format-wide band is no reading (S5: Modern `sources` spanned 17-42, so
    nearly anything sat inside), and Historic's field is one event of 109
    decks, so today a Historic brew has none.

    [] and None rather than numbers that mean nothing: a population under
    its minimum, no archetype, or a draft with no nonland card to measure
    yet (every chip of an empty draft reads "low", which is true and tells
    nobody anything)."""
    from . import audit as A
    from . import formats as FM
    from . import role_budget as RB
    from . import role_names as RN
    from .cards import nonland_sql
    rules = FM.get(fmt)
    if not conn.execute(
            f"""SELECT 1 FROM deck_card dc JOIN card c USING(oracle_id)
                 WHERE dc.deck_id=? AND dc.zone='main' AND {nonland_sql('c')} LIMIT 1""",
            (deck_id,)).fetchone():
        return [], None
    if rules.has_commander:
        base = A.baselines(conn, fmt)
        if (base.get("n") or 0) < A.MIN_POPULATION:
            return [], None
        roles = RB.evaluate(conn, deck_id)
    else:
        base = A.stat_baselines(conn, deck_id, fmt)
        if not base.get("archetype") or (base.get("n") or 0) < RB.MIN_FIELD_N:
            return [], None
        roles = RB.evaluate_field(conn, deck_id, fmt, base["archetype"])
    st = A.deck_stats(conn, deck_id, fmt=fmt)
    out = []
    for key, label in _STAT_BANDS:
        if key == "salt" and not rules.has_commander:
            continue    # salt is a casual COMMANDER table's measure (S11)
        band = (base.get("bands") or {}).get(key)
        if band and st.get(key) is not None:
            out.append(_band(key, label, _band_value(key, st[key]),
                             _band_value(key, band[0]), _band_value(key, band[1])))
    taken = {b["label"] for b in out}
    role_src = None
    if roles and roles.get("usable"):
        for r in roles["rows"]:
            label = RN.display(r["role"])
            # `heuristic` is a guideline, not a population (no player sample
            # ingested): a chip coloured by it would be a measurement it is not.
            if r["role"] == "ramp" or label in taken or r["source"] == "heuristic":
                continue
            out.append(_band(r["role"], label, r["count"], r["low"], r["high"]))
            role_src = r["source"]
    source = base.get("label") or ""
    if role_src:
        source += f"; roles against {role_src}"
    return out, (source or None) if out else None


def owned_count(conn: sqlite3.Connection, deck_id: int) -> int:
    """Distinct cards of the deck (main and command zone) the member's
    collection holds. Basic lands are left out: nobody buys a Forest for a
    deck, and a collection that lists a few would add them to "12 cards you
    own" as if they were the ones that saved money."""
    from .cards import land_sql
    return conn.execute(
        f"""SELECT COUNT(DISTINCT dc.oracle_id) FROM deck_card dc JOIN card c USING(oracle_id)
             WHERE dc.deck_id=? AND dc.zone IN ('main', 'commander')
               AND NOT ({land_sql('c')} AND c.type_line LIKE '%Basic%')
               AND EXISTS (SELECT 1 FROM collection_item ci
                            WHERE ci.oracle_id = dc.oracle_id)""", (deck_id,)).fetchone()[0]


def card_costs(conn: sqlite3.Connection, fmt: str, oids) -> dict[str, tuple]:
    """oracle_id -> (price, rarity) for a batch row (BrewBatchCard): the
    cheapest printing's $ in a paper format, the Arena rarity in an Arena one
    (`_ARENA`, the same split that gives the state `price` or `wildcards`),
    the other None. Per COPY; the row multiplies.

    The Arena rarity is `wildcards`' own (the cheapest Arena printing, a
    rebalance taking its original's), so a row says what the bill counts:
    a paper printing can be rarer or commoner than its Arena one, and 366
    cards have more than one Arena rarity. A basic land is None there, as
    `wildcards.cost` charges none for it."""
    oids = sorted({o for o in oids if o})
    if not oids:
        return {}
    if fmt in _ARENA:
        from . import wildcards as W
        known = W._arena(conn, oids)
        return {o: (None, None if W._is_basic(known.get(o, (None, ""))[1])
                    else known.get(o, (None, ""))[0]) for o in oids}
    price = _unit_prices(conn, oids)
    return {o: (round(price[o], 2) if o in price else None, None) for o in oids}


def _unit_prices(conn, oids) -> dict[str, float]:
    """oracle_id -> its cheapest printing's price in the member's market, for
    the cards that have one: the per-copy price `bill` and `_price` sum."""
    oids = sorted({o for o in oids if o})
    col = prices.market(conn).col
    out: dict[str, float] = {}
    for i in range(0, len(oids), 900):
        chunk = oids[i:i + 900]
        out.update(conn.execute(
            f"""SELECT oracle_id, MIN({col}) FROM corpus.printing
                 WHERE oracle_id IN ({','.join('?' * len(chunk))}) AND {col} > 0
                 GROUP BY oracle_id""", chunk).fetchall())
    return out


def _costed(conn, fmt: str, batches: list[dict]) -> list[dict]:
    """Fill each batch row's `price`/`rarity`, adds and removes alike, in one
    lookup for every batch: a 37-card fill row by row was 37 queries."""
    cost = card_costs(conn, fmt, [e["oracle_id"] for b in batches
                                  for e in b["add"] + b["remove"]])
    for b in batches:
        for e in b["add"] + b["remove"]:
            e["price"], e["rarity"] = cost.get(e["oracle_id"], (None, None))
    return batches


def state(conn: sqlite3.Connection, deck_id: int) -> dict:
    """Everything the page draws (BrewState): deck, seed, thesis, packages with
    each card's why and pencil mark, batches, risks, the transcript for
    display, the guide strip and the wildcard cost. `web/app.py` adds Base.

    brew-merge E1 adds the frame (M1), the command zone, the budget and the
    bracket (M9), `strip` (the numbers the workspace shows, picked per frame,
    M8) and `empty` (the slots Build the rest would fill, M2). E2 adds
    `bands`/`bands_source` (`bands`), `side`, `owned` (`owned_count`) and
    each batch row's `price` or `rarity` (`card_costs`): the fields the
    workspace read off a second `GET /api/deck/{id}` until then (U2's
    interim, 0.19-0.7s per read)."""
    from . import audit as A
    from . import formats as FM
    b = _brew(conn, deck_id)
    batches = _batches(conn, deck_id)
    status = {x["id"]: x["status"] for x in batches}
    cards = _cards(conn, deck_id)
    thesis = _thesis(b["thesis"])
    arena = b["format"] in _ARENA
    # `measure` runs the whole audit, so it is paid for only when a risk needs
    # its `now`: this is the response to every strike, and most drafts have
    # no overruled risk at all.
    has_risk = conn.execute("SELECT 1 FROM brew_risk WHERE deck_id=? AND metric IS NOT NULL",
                            (deck_id,)).fetchone()
    wc = _wincons(conn, deck_id, thesis, cards)
    # The names an answer may link (D35): the draft and the win-con cards
    # belong to every answer; each answer adds what its own turn touched.
    common = [{"oracle_id": c["oracle_id"], "name": c["name"]} for c in cards]
    common += [{"oracle_id": c["oracle_id"], "name": c["name"]}
               for w in wc["entries"] for c in w["cards"]] + \
              [{"oracle_id": c["oracle_id"], "name": c["name"]} for c in wc["filed"]]
    f = FM.get(b["format"])
    guide = _guide(cards, thesis, b["format"], b["bo"], wc, _drift(conn, deck_id))
    price = None if arena else _price(conn, deck_id)
    bill = _bill(conn, deck_id) if arena else None
    bracket = None
    if f.has_commander:
        n = _detected(conn, deck_id, b["format"])
        t = conn.execute("SELECT target_bracket FROM deck WHERE id=?", (deck_id,)).fetchone()[0]
        bracket = {"target": t, "detected": A.bracket_label(n), "_n": n}
    budget = b["budget"]
    strip = _strip(conn, b, b["format"], guide, _waiting(batches), budget, price, bill, bracket)
    if bracket is not None:
        bracket.pop("_n")
    band_chips, band_source = bands(conn, deck_id, b["format"])
    return {
        "deck": {"id": deck_id, "name": b["name"], "format": b["format"],
                 "archetype": b["archetype"]},
        # The deck this brew came from, while it exists: what Apply writes to
        # (D38). Null for a card or idea start, and once the original is gone.
        "original": _original_ref(conn, deck_id),
        "bo": b["bo"], "effort": b["effort"], "status": b["status"],
        "seed": _loads(b["seed"], None),
        "thesis": _thesis_out(thesis, wc),
        "wincons": {k: wc[k] for k in ("filed", "cards", "copies", "p_by_turn")},
        "packages": _packages(cards, status, frozenset(wc["ids"])),
        "batches": _costed(conn, b["format"], batches),
        "risks": _risks(conn, deck_id, _measure(conn, deck_id) if has_risk else None),
        "messages": _messages(conn, deck_id, common),
        "guide": guide,
        "frame": "commander" if f.has_commander else "constructed",
        "commander": [c for c in _commanders_of(conn, [
            {"oracle_id": c["oracle_id"], "zone": c["zone"], "quantity": c["quantity"]}
            for c in cards])],
        "budget": budget,
        "bracket": bracket,
        "prefer_owned": bool(b["prefer_owned"]),
        "strip": strip,
        "empty": max(0, f.deck_size - guide["main"]),
        # brew-merge E2: the drawer's chips and whose numbers they are; the
        # sideboard or wishboard on its own (`guide.side` retires with
        # `guide`); the cards the member owns, where they asked to use them.
        "bands": band_chips,
        "bands_source": band_source,
        "side": 0 if f.has_commander else guide["side"],
        "owned": (owned_count(conn, deck_id)
                  if f.has_commander and b["prefer_owned"] else None),
        "wildcards": _wildcards(conn, deck_id) if arena else None,
        # D58: what is left to craft once what the player owns is set aside.
        "bill": bill,
        "price": price,
    }


# ------------------------------------------------------------------- update

_UNSET = object()


def update(conn: sqlite3.Connection, deck_id: int, **fields) -> bool:
    """bo, effort, status (draft|done), thesis (a partial Thesis; the person may
    write any field, including job.mine), clear_side, and since brew-merge
    E1 budget ($, None clears it), bracket (1-5 into `deck.target_bracket`,
    None clears it; Commander formats only) and prefer_owned. `bo` is refused
    on a Commander brew: one game, no sideboard, nothing to choose.

    `clear_side` empties the sideboard. `bo` alone never touches the cards:
    Bo1 keeps up to WISHBOARD of them for cards that fetch from outside the
    game (D53), so going Bo3 -> Bo1 with more than that built is a question
    for the person ("clear the 15?"), and the page asks it and sends this
    with `bo: 1` only on a yes. Returns whether any card moved, so the caller
    knows to re-audit."""
    from . import formats as FM
    b = _brew(conn, deck_id)
    sets: dict[str, object] = {}
    unknown = sorted(set(fields) - {"bo", "effort", "status", "thesis", "clear_side",
                                    "budget", "bracket", "prefer_owned"})
    if unknown:
        raise ValueError(f"cannot change {', '.join(unknown)}")
    cmdr = FM.get(b["format"]).has_commander
    if fields.get("bo") is not None and cmdr:
        raise ValueError(f"{FM.get(b['format']).name} has no best-of: it is one game, "
                         "with no sideboard")
    if "budget" in fields:
        sets["budget"] = _budget(fields["budget"])
    if "prefer_owned" in fields:
        if not isinstance(fields["prefer_owned"], bool):
            raise ValueError("prefer_owned is true or false")
        sets["prefer_owned"] = 1 if fields["prefer_owned"] else 0
    target = _UNSET                 # None is a value here: it clears the target
    if "bracket" in fields:
        target = _bracket(fields["bracket"], b["format"])
    if fields.get("bo") is not None:
        try:
            bo = int(fields["bo"])
        except (TypeError, ValueError):
            bo = 0
        if bo not in (1, 3):
            raise ValueError("bo is 1 or 3")
        sets["bo"] = bo
    if fields.get("effort") is not None:
        if fields["effort"] not in EFFORTS:
            raise ValueError(f"effort is one of {', '.join(EFFORTS)}")
        sets["effort"] = fields["effort"]
    if fields.get("status") is not None:
        if fields["status"] not in ("draft", "done"):
            raise ValueError("status is draft or done")
        sets["status"] = fields["status"]
    if fields.get("thesis") is not None:
        if not isinstance(fields["thesis"], dict):
            raise ValueError("thesis is an object")
        seed = _loads(b["seed"], {})
        sets["thesis"] = json.dumps(_merge_thesis(_loads(b["thesis"], {}), fields["thesis"],
                                                  card=_seed_card(seed)))
    moved = False
    if fields.get("clear_side") and conn.execute(
            "SELECT 1 FROM deck_card WHERE deck_id=? AND zone='side'", (deck_id,)).fetchone():
        # There is no undo in this app, so the fifteen go into history first,
        # the way a pasted replacement saves the list it replaces (D25).
        from . import versions as V
        V.snapshot(conn, deck_id, "replace", "before clearing the sideboard for Bo1")
        conn.execute("DELETE FROM deck_card WHERE deck_id=? AND zone='side'", (deck_id,))
        conn.execute("DELETE FROM deck_card_note WHERE deck_id=? AND zone='side'", (deck_id,))
        moved = True
    if target is not _UNSET:
        conn.execute("UPDATE deck SET target_bracket=? WHERE id=?", (target, deck_id))
        sets.setdefault("updated_at", _now())
    if not sets and not moved:
        return False
    sets["updated_at"] = _now()
    conn.execute(f"UPDATE brew SET {', '.join(f'{k}=?' for k in sets)} WHERE deck_id=?",
                 (*sets.values(), deck_id))
    conn.commit()
    return moved


# ------------------------------------------------------- strike and reopen

def _batch_row(conn, deck_id, batch_id):
    r = conn.execute("SELECT * FROM brew_batch WHERE id=? AND deck_id=?",
                     (batch_id, deck_id)).fetchone()
    if not r:
        raise LookupError(f"no batch {batch_id} in brew {deck_id}")
    return r


def strike(conn: sqlite3.Connection, deck_id: int, batch_id: int,
           oracle_id: str, zone: str) -> None:
    """Toggle one card of a pencilled batch. Striking an ADD removes it from
    the deck; striking a REMOVE puts it back. Striking again undoes it.

    Works on a reopened batch exactly as on a pencilled one (D5); a kept batch
    has to be reopened first, so a stray click on history cannot edit a deck
    the person already settled.
    """
    _brew(conn, deck_id)
    r = _batch_row(conn, deck_id, batch_id)
    if r["status"] not in ("pencilled", "reopened"):
        raise ValueError(f"batch {batch_id} is kept: reopen it to change it")
    cards = _loads(r["cards"], {})
    struck = list(_loads(r["struck"], []))
    key = {"oracle_id": oracle_id, "zone": zone}
    add = next((e for e in cards.get("add") or []
                if e.get("oracle_id") == oracle_id and e.get("zone") == zone), None)
    rm = None if add else next((e for e in cards.get("remove") or []
                                if e.get("oracle_id") == oracle_id
                                and e.get("zone") == zone), None)
    if not add and not rm:
        raise ValueError(f"that card is not in batch {batch_id}")
    undo = key not in struck
    qty = int((add or rm).get("qty") or 0)
    if add and undo:            # strike an add: the copies go, the old note returns
        _take(conn, deck_id, oracle_id, zone, qty)
        _set_note(conn, deck_id, oracle_id, zone,
                  add.get("was") if _held(conn, deck_id, oracle_id, zone) else None)
    elif add:                   # unstrike it: back in, filed as the batch filed it
        _put(conn, deck_id, oracle_id, zone, qty)
        if _held(conn, deck_id, oracle_id, zone):
            _set_note(conn, deck_id, oracle_id, zone, {
                "package": add.get("package"), "kind": add.get("kind"),
                "why": add.get("why"), "batch_id": batch_id})
    elif undo:                  # strike a remove: the copies come back
        _put(conn, deck_id, oracle_id, zone, qty)
        if rm.get("was"):
            _set_note(conn, deck_id, oracle_id, zone, rm["was"])
    else:                       # unstrike it: out again
        _take(conn, deck_id, oracle_id, zone, qty)
        if not _held(conn, deck_id, oracle_id, zone):
            _set_note(conn, deck_id, oracle_id, zone, None)
    struck = [s for s in struck if s != key] if not undo else struck + [key]
    conn.execute("UPDATE brew_batch SET struck=? WHERE id=?", (json.dumps(struck), batch_id))
    conn.execute("UPDATE brew SET updated_at=? WHERE deck_id=?", (_now(), deck_id))
    conn.commit()


def reopen(conn: sqlite3.Connection, deck_id: int, batch_id: int) -> None:
    """Put a kept batch back under the pencil (D5): its surviving cards can be
    struck again, and the next turn is told which batch is open."""
    _brew(conn, deck_id)
    r = _batch_row(conn, deck_id, batch_id)
    if r["status"] == "kept":
        conn.execute("UPDATE brew_batch SET status='reopened' WHERE id=?", (batch_id,))
        conn.execute("UPDATE brew SET updated_at=? WHERE deck_id=?", (_now(), deck_id))
        conn.commit()


# ----------------------------------------------------------- turn context

def _since(conn, deck_id) -> list[str]:
    """What the person did to the open batches since the last answer, read
    BEFORE their message keeps them. A strike is the clearest thing the
    person ever tells the model about taste, and it says it without words.

    A batch Keep all kept since the last answer (M11) is said too, with its
    strikes: the button keeps what a message would, so it must not also
    swallow what the message would have told the model. The last answer is
    the newest non-Ask row, as `_applied_since` reads it: `_finish` writes a
    turn's rows at the END of the turn, so a press after it is later."""
    out: list[str] = []
    number = _batch_numbers(conn, deck_id)
    last = conn.execute("SELECT MAX(at) FROM brew_turn WHERE deck_id=? AND role <> 'ask'",
                        (deck_id,)).fetchone()[0]
    for r in conn.execute("""SELECT * FROM brew_batch WHERE deck_id=?
                              AND status IN ('pencilled', 'reopened', 'kept') ORDER BY id""",
                          (deck_id,)):
        pressed = (_loads(r["cards"], {}) or {}).get("keep_all_at") \
            if r["status"] == "kept" else None
        if r["status"] == "kept" and not (pressed and (last is None or pressed > last)):
            continue
        b = _batch_out(r)
        line = {(e["oracle_id"], e["zone"]): f"{sign}{e['qty']} {e['name']}"
                for sign, key in (("+", "add"), ("-", "remove")) for e in b[key]}
        struck = [line[(s["oracle_id"], s["zone"])] for s in b["struck"]
                  if (s["oracle_id"], s["zone"]) in line]
        n = number.get(b["id"], b["id"])
        head = (f"The player pressed Keep all, so batch {n} is kept" if pressed
                else f"The player REOPENED batch {n}; this message keeps it"
                if b["status"] == "reopened"
                else f"Batch {n} was pencilled in; this message keeps it")
        out.append(head + (f", except what they struck: {', '.join(struck)}." if struck
                           else " in full."))
    return out


def _open_batches(conn, deck_id) -> list:
    """The batches a message, an Apply or Keep all is about to keep."""
    return conn.execute("""SELECT * FROM brew_batch WHERE deck_id=?
                            AND status IN ('pencilled', 'reopened') ORDER BY id""",
                        (deck_id,)).fetchall()


def _keep_open(conn, deck_id: int, batch_id: int | None = None, *,
               pressed: bool = False) -> list[str]:
    """Keep the open batches -- every pencilled or reopened one, or only
    `batch_id` -- the one way a batch is kept, whoever keeps it: the next
    message (D11, `turn_setup`), an Apply (D39), or Keep all (M11, `keep`).
    Two copies of these lines stood in `turn_setup` and `apply` before M11
    needed a third. Uncommitted; returns `_record_overs`' SINCE YOUR LAST ANSWER lines.

    Keeping moves no card -- a strike already took its card out -- so there
    is nothing here to re-audit or re-measure. `pressed` (Keep all) stamps
    `keep_all_at` into the batch's `cards`, beside M9's `over`, so the next
    message still tells the model what was kept and struck (`_since`).
    """
    rows = [r for r in _open_batches(conn, deck_id) if batch_id is None or r["id"] == batch_id]
    at = _now()
    for r in rows:
        cards = _loads(r["cards"], {})
        if isinstance(cards, dict) and (pressed or "keep_all_at" in cards):
            # A reopened batch a message keeps drops an older press's stamp,
            # or the turn after would credit the button with it.
            cards = {k: v for k, v in cards.items() if k != "keep_all_at"}
            conn.execute("UPDATE brew_batch SET status='kept', cards=? WHERE id=?",
                         (json.dumps(cards | ({"keep_all_at": at} if pressed else {})),
                          r["id"]))
        else:
            conn.execute("UPDATE brew_batch SET status='kept' WHERE id=?", (r["id"],))
    return _record_overs(conn, deck_id, rows)


def keep(conn: sqlite3.Connection, deck_id: int, batch_id: int | None = None) -> dict:
    """Keep all (M11, Chris 2026-11-05): keep what is pencilled without
    sending a message. Every pencilled or reopened batch, or only `batch_id`.
    Returns the new state.

    Why: a batch was kept only by the member's NEXT message (D11), so after
    Build the rest -- one press, ~37 cards -- a member who just leaves never
    keeps it, and the draft waits under the pencil for a message that never
    comes.

    It leaves the draft exactly as that message would have: the same
    `_keep_open`, so struck cards stay out and M9's over-the-limit risk is
    recorded with the number now. What a message does BESIDES keeping stays
    with the message:
    - re-raising a risk (D13) is telling the model, and `reraised_at` set
      here would mark one raised with nobody told -- `_reraise` skips a
      marked risk, so the model would never hear it;
    - no version is saved: a turn saves none either; checkpoints are the
      model's, and Apply's version is Apply's;
    - no re-audit: no card moves (`_keep_open`).
    The next message is still told what was kept and struck (`_since`).

    An already-kept batch is a no-op, not an error: two tabs, or a press that
    lands just after a message, have both asked for something already true.
    """
    _brew(conn, deck_id)
    if batch_id is not None:
        _batch_row(conn, deck_id, batch_id)
    if any(batch_id is None or r["id"] == batch_id for r in _open_batches(conn, deck_id)):
        _keep_open(conn, deck_id, batch_id, pressed=True)
        conn.execute("UPDATE brew SET updated_at=? WHERE deck_id=?", (_now(), deck_id))
        conn.commit()
    return state(conn, deck_id)


def _record_overs(conn, deck_id: int, kept_rows) -> list[str]:
    """M9's soft path, at the moment the player keeps a batch the engine
    flagged over the budget or above the target bracket: a `brew_risk` with
    the number NOW -- after whatever they struck -- so it is re-raised on
    evidence like any overruled risk (D13). Nothing when the strikes brought
    it back inside, and no second risk while one on the same number is still
    watched. Uncommitted; returns the SINCE YOUR LAST ANSWER lines.

    The metrics are `bill` and `bracket`, which `measure` carries for a
    Commander deck, so `_reraise` reads them back like `sources.U`."""
    from . import audit as A
    flagged: set[str] = set()
    for r in kept_rows:
        flagged |= set((_loads(r["cards"], {}) or {}).get("over") or {})
    if not flagged:
        return []
    b = _brew(conn, deck_id)
    live = {r[0] for r in conn.execute(
        """SELECT metric FROM brew_risk WHERE deck_id=? AND reraised_at IS NULL
            AND metric IN ('bill', 'bracket')""", (deck_id,))}
    at, lines = _now(), []

    def add(note, metric, value):
        conn.execute("""INSERT INTO brew_risk (deck_id, note, metric, value, worse_if,
                                               raised_at, overruled_at)
                        VALUES (?,?,?,?,?,?,?)""",
                     (deck_id, note, metric, value, "higher", at, at))
        lines.append(f"The player KEPT cards past a limit, so the engine recorded it as "
                     f"an overruled risk: {note}. Do not argue it again unless the engine "
                     "re-raises it.")
    if "budget" in flagged and b["budget"] and "bill" not in live:
        now = _price(conn, deck_id) or 0.0
        if now > b["budget"]:
            mkt = prices.market(conn)
            add(f"over the {mkt.money(b['budget'], 0)} budget, kept at {mkt.money(now, 0)}",
                "bill", now)
    if "bracket" in flagged and "bracket" not in live:
        target = conn.execute("SELECT target_bracket FROM deck WHERE id=?",
                              (deck_id,)).fetchone()[0]
        n = _detected_now(conn, deck_id, b["format"])
        if target and A.effective_bracket(n) > target:
            add(f"above the target bracket {target}, kept at bracket {A.bracket_label(n)}",
                "bracket", float(n))
    return lines


def _detected_now(conn, deck_id: int, fmt: str) -> int:
    """The bracket as the deck stands this moment, never the persisted one:
    the column is written by the audit, which runs after a turn, not before."""
    from . import audit as A
    st = A.deck_stats(conn, deck_id, fmt=fmt)
    return A.detect_bracket(conn, st, A.combos_present(conn, deck_id, fmt=fmt))[0]


def _reraise(conn, deck_id, m: dict | None) -> tuple[list[str], list[dict]]:
    """D13: an overruled risk comes back only on evidence. Each live risk's
    metric is measured again; one that has moved past its recorded value in
    its `worse_if` direction is marked and put in front of the model with
    BOTH numbers. A re-raised risk is not re-raised again every turn after: if
    the person overrules it a second time, the model records a fresh risk at
    the new number, and that one is what gets watched."""
    lines: list[str] = []
    raised: list[dict] = []
    if m is None:
        return lines, raised
    now = _now()
    for r in conn.execute("""SELECT * FROM brew_risk WHERE deck_id=?
                              AND reraised_at IS NULL AND metric IS NOT NULL
                              AND value IS NOT NULL ORDER BY id""", (deck_id,)).fetchall():
        v = _metric(m, r["metric"])
        if v is None:
            continue
        worse = v < r["value"] if r["worse_if"] == "lower" else v > r["value"]
        if not worse:
            continue
        conn.execute("UPDATE brew_risk SET reraised_at=? WHERE id=?", (now, r["id"]))
        row = conn.execute("SELECT * FROM brew_risk WHERE id=?", (r["id"],)).fetchone()
        raised.append(_risk_out(row, m))
        lines.append(f"RISK RE-RAISED: {r['note']} — {r['metric']} was {r['value']:g} when "
                     f"the player overruled it and is {v:g} now ({r['worse_if']} is "
                     f"worse). Raise it again, once, with both numbers.")
    return lines, raised


def _fmt_num(v) -> str:
    return f"{v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)


def _measure_text(m: dict | None) -> str:
    """A compact reading of `measure`, defensive about every key: the shape
    is P3b's contract (tools.measure's docstring) and a missing piece must
    cost one line, not the turn."""
    if m is None:
        return "MEASURED NOW: not available this turn -- call `measure` if you need it."

    def d(key) -> dict:
        return m.get(key) if isinstance(m.get(key), dict) else {}

    def band(b) -> str:
        return (f" (band {_fmt_num(b[0])}-{_fmt_num(b[1])})"
                if isinstance(b, (list, tuple)) and len(b) == 2 else "")

    out = ["MEASURED NOW (the engine's `measure`; a dotted path into it is a risk's "
           "metric, e.g. sources.U or castability.<card>.p):"]
    size = d("size")
    if size:
        out.append(f"- size: main {size.get('main', '?')} of {size.get('target', '?')}"
                   + (f", side {size['side']}" if size.get("side") is not None else ""))
    if m.get("draft"):
        # The draft-aware audit (P3b): under size, the size and land-count
        # findings are held back, so a 16-card core does not read "44 short".
        out.append("- this is a draft under size: size and land-count findings are "
                   "held back until it reaches size")
    arch = d("archetype")
    if arch.get("kind") in ("archetype", "declared"):
        out.append(f"- archetype: {arch.get('archetype')}"
                   + (" (the player said so)" if arch["kind"] == "declared"
                      else " (matched by the engine)"))
    elif arch:
        out.append("- archetype: none matched, so role bands are absent or format-wide")
    lands = d("lands")
    if lands.get("n") is not None:
        out.append(f"- lands: {lands['n']}{band(lands.get('band'))} (lands.n)")
    curve = d("curve")
    if isinstance(curve.get("buckets"), list):
        out.append("- curve: " + " ".join(f"{i if i < 7 else '7+'}:{n}"
                                          for i, n in enumerate(curve["buckets"]))
                   + (f" · average {_fmt_num(curve['avg'])}{band(curve.get('band'))}"
                      if curve.get("avg") is not None else ""))
    src = d("sources")
    if src:
        out.append("- colour sources: " + " ".join(f"{k} {_fmt_num(v)}" for k, v in src.items()))
    # Under size, castability is read at the TARGET size, so these only rise
    # as sources are added -- which is what makes a risk on one meaningful.
    late = [c for c in m.get("castability") or []
            if isinstance(c, dict) and isinstance(c.get("p"), (int, float)) and c["p"] < 0.9]
    if late:
        out.append("- not reliably cast on time: " + "; ".join(
            f"{c.get('card')} {c.get('pips') or ''}"
            + (f" by turn {c['turn']}" if c.get("turn") else "")
            + f" {c['p'] * 100:.0f}%"
            + (f" ({c['have']} sources, {c['need']} wanted)"
               if c.get("have") is not None and c.get("need") is not None else "")
            for c in late[:8]))
    shown = [f"{role} {r.get('n', 0)}{band(r.get('band'))}"
             for role, r in d("roles").items()
             if isinstance(r, dict) and (r.get("n") or r.get("band"))]
    if shown:
        out.append("- roles: " + "; ".join(shown))
    themes = [t for t in m.get("themes") or [] if isinstance(t, dict)]
    if themes:
        out.append("- themes: " + "; ".join(
            f"{t.get('label') or t.get('subject')} ({t.get('payoffs', 0)} payoffs, "
            f"{t.get('enablers', 0)} enablers{', underfed' if t.get('underfed') else ''})"
            for t in themes[:8]))
    pairs = [x for x in m.get("pairings") or [] if isinstance(x, dict) and x.get("subject")]
    if pairs:
        # Two cards, not a theme: what a cut would leave unfed (item 6c).
        out.append("- pairings (wanted by <- fed by):")
        out += [f"    {x['subject']}: {', '.join(x.get('wanted_by') or [])} <- "
                f"{', '.join(x.get('fed_by') or [])}" for x in pairs]
    if m.get("this_turn"):
        out.append(f"- this measure {m['this_turn']}")
    wins = d("wincons")
    if wins:
        p = wins.get("p_by_turn") if isinstance(wins.get("p_by_turn"), dict) else {}
        out.append(f"- win cons: {wins.get('cards', '?')} cards, {wins.get('copies', '?')} copies"
                   + ("; one seen by " + ", ".join(f"turn {t} {v * 100:.0f}%"
                                                  for t, v in p.items()
                                                  if isinstance(v, (int, float)))
                      if p else "")
                   + " (wincons.p_by_turn.<turn>)")
    wc = d("wildcards")
    if wc:
        out.append("- wildcards: " + " ".join(f"{_fmt_num(v)} {k}" for k, v in wc.items() if v))
    for f in (m.get("findings") or [])[:10]:
        if isinstance(f, dict) and f.get("claim"):
            out.append(f"- finding ({f.get('severity', 'info')}): {f['claim']}")
    if m.get("population_label") or m.get("population") is not None:
        out.append(f"- bands come from: {m.get('population_label') or m.get('population')}"
                   + (" -- NOT reliable, say so if you lean on them"
                      if m.get("reliable") is False else ""))
    return "\n".join(out)


def _thesis_names(conn, deck_id: int, thesis: dict, cards: list[dict]) -> list[str]:
    """"Esper Sentinel 2": each card the thesis's intent, field and notes name
    (`_named`, against the cards this build has held), with its main-deck
    copies now. A card the words name that the deck no longer plays reads 0."""
    held, _ = _history_of(conn, deck_id)
    pool = held | {c["oracle_id"]: c["name"] for c in cards}
    main: dict[str, int] = {}
    for c in cards:
        if c["zone"] == "main":
            main[c["oracle_id"]] = main.get(c["oracle_id"], 0) + c["quantity"]
    seen: list[str] = []
    for k in ("intent", "field", "notes"):
        seen += [o for o in _named(thesis.get(k) or "", pool) if o not in seen]
    return [f"{pool[o]} {main.get(o, 0)}" for o in seen]


def _newer_sets(conn, fmt: str) -> str | None:
    """The line naming every set released after the model's training cutoff
    with cards legal here (lane B's `reach.sets_since`). Brew 218's model
    could not find Reality Fracture by set and invented Alchemy "reversions"
    from memory: told which sets it cannot know, it looks them up."""
    from . import advisor as AD
    from . import reach as R
    cutoff = getattr(AD, "CHAT_CUTOFF", None)
    since = getattr(R, "sets_since", None)
    if not cutoff or since is None:
        return None
    sets = since(conn, fmt, cutoff)
    if not sets:
        return None
    return (f"SETS NEWER THAN YOUR KNOWLEDGE (after {cutoff}): "
            + ", ".join(f"{x['name']} ({x['code']}, {x['released']})" for x in sets)
            + ". Look their cards up with `card`, or `search` with `set`.")


def _plural(n: int, word: str) -> str:
    """"1 Historic match", "3 Historic matches"."""
    return f"{n} {word}" + ("" if n == 1 else "es" if word.endswith(("ch", "s")) else "s")


def _mtga_lines(conn, deck_id: int, fmt: str) -> list[str]:
    """What the player's own MTGA logs say, in this build's format (D57-D59).

    The log is the only best-of-one data there is, and it is HIS: so the
    record, how this build's original did on MTGA by version, and who he met,
    go to the model every turn rather than behind a tool it might not call.
    The one fact the live test turned up is said in capitals: on 2026-10-16
    MTGA still held deck 217's list from BEFORE the Apply of 10/14, so "your
    changes" had not been played there at all.

    Unplaced opponents are listed with the cards they showed, because the model
    may ask what deck that was (D49) -- and a name said back is filed (D54) and
    places them (`arenalog.rematch` after the turn). Then D58's bill: what is
    left to craft once what he owns is set aside, and the wildcards on hand.
    """
    from . import arenalog as AL
    from . import formats as FM
    out: list[str] = []
    try:
        r = AL.results(conn, fmt)
    except sqlite3.OperationalError:
        r = None
    if r and r["matches"]:
        out.append(
            f"\nMTGA -- the player's own uploaded logs, matches they played: "
            f"{_plural(r['matches'], FM.get(fmt).name + ' match')}, won {r['wins']}, "
            f"lost {r['losses']}"
            + ("" if r["games"] >= r["min_games"] else
               f" (a win rate only from {r['min_games']} games; say \"too few games\" "
               "rather than a percentage)") + ".")
        orig = _original_ref(conn, deck_id)
        mine = {deck_id} | ({orig["id"]} if orig else set())
        for d in r["decks"]:
            if d["deck_id"] not in mine:
                continue
            vers = "; ".join(f"{v['label']}: {v['matches']} played, won {v['wins']}"
                             for v in d["versions"])
            out.append(f"- {d['name']}"
                       + (" (this build's original)" if orig and d["deck_id"] == orig["id"]
                          else "") + f" on MTGA: {_plural(d['matches'], 'match')}, won {d['wins']}, "
                       f"lost {d['losses']} -- {vers}")
            fd = AL.for_deck(conn, d["deck_id"])
            if fd and fd["behind"]:
                out.append(f"  MTGA STILL HAS AN OLDER LIST: the most recent match was played "
                           f"with \"{fd['behind']['label']}\", not the deck as it stands. "
                           "Changes made since have not been played on MTGA yet.")
        others = [d for d in r["decks"] if d["deck_id"] not in mine][:4]
        rest = [f"{d['name']} {d['matches']} (won {d['wins']})" for d in others]
        rest += [f"\"{e['deck_name'] or 'unnamed'}\" {e['matches']} (won {e['wins']}, not in "
                 "their decks)" for e in r["elsewhere"][:4]]
        if rest:
            out.append("- their other lists played: " + ", ".join(rest))
        if r["opponents"]:
            out.append("- opponents met (matches, their record against): " + ", ".join(
                f"{o['name']} {o['matches']} (won {o['wins']})" for o in r["opponents"][:10]))
        if r["cards_seen"]:
            out.append(f"- cards opponents showed, in N of {r['of']} matches (a floor: a "
                       "card never drawn is never seen): " + ", ".join(
                           f"{c['name']} {c['matches']}" for c in r["cards_seen"][:12]))
        # The checked notes on this build and its original (game-memory B5,
        # K2 a): the same two decks the record above is told about.
        from . import gamenotes as GN
        out += GN.recall_lines(
            conn, [f"deck:{deck_id}"] + ([f"deck:{orig['id']}"] if orig else []),
            {f"deck:{orig['id']}": f"{orig['name']}, this build's original"} if orig else None)
        un = AL._unplaced(conn, limit=5, fmt=fmt)
        if un:
            out.append("- UNPLACED opponents (no known list matched what they showed). If it "
                       "helps the build, ask the player what deck it was. File their answer "
                       "with add_to_field: the name, and the cards that opponent showed as "
                       "its key cards; the log's matches it fits are then placed:")
            out += [f"    {(u['played_at'] or '')[:10]}: " + (", ".join(u["cards"][:8]) or "?")
                    for u in un]
    if fmt in _ARENA:
        from . import wildcards as W
        try:
            bl = W.bill(conn, deck_id)
        except (NotImplementedError, sqlite3.OperationalError):
            bl = None
        if bl:
            need = " ".join(f"{bl['to_craft'][k]} {k}" for k in (*W.RARITIES, "unknown")
                            if bl["to_craft"].get(k))
            line = (f"- wildcards to craft this draft, at most: {need or 'none'} "
                    f"({bl['owned_copies']} of {bl['draft_copies']} non-basic copies are "
                    "owned: in their other Historic/Pioneer/Modern decks or a list MTGA played)")
            if bl["cards"]:
                line += "; to craft: " + ", ".join(
                    f"{c['name']} x{c['need']} ({c['rarity'] or '?'})" for c in bl["cards"][:12])
            if bl["on_hand"]:
                h = bl["on_hand"]
                line += (f". Wildcards on hand ({(h['at'] or '')[:10]}): {h['mythic']} mythic, "
                         f"{h['rare']} rare, {h['uncommon']} uncommon, {h['common']} common")
            out.append(line + ". Shown, never a limit (D16).")
    return out


def _commander_lines(conn, deck_id: int, b, f) -> list[str]:
    """THE BUILD SO FAR's Commander head: who leads the deck and its colours,
    the bill against the budget, and the bracket against its target (M9).
    The numbers are the engine's, every turn, so the model never carries a
    bill or a bracket in its head between turns."""
    from . import audit as A
    from . import legality as LG
    out = []
    cmd = commanders(conn, deck_id)
    if cmd:
        ident = LG.identity_of(conn, [c["oracle_id"] for c in cmd])
        out.append("COMMANDER: " + " + ".join(c["name"] for c in cmd)
                   + f" -- colour identity {ident or 'colourless'}: every other card must "
                     "sit inside it, and the engine refuses one that does not")
    else:
        out.append("COMMANDER: not chosen yet. Settle it first and propose it into the "
                   "`commander` zone: until then the engine cannot check colours.")
    if b["format"] not in _ARENA:
        price, mkt = _price(conn, deck_id) or 0.0, prices.market(conn)
        # Whose prices, said once: the symbol alone does not say a euro is a
        # Cardmarket euro, and the model's own sense of a card's price is
        # mostly TCGplayer's.
        if b["budget"]:
            out.append(f"BUDGET: {mkt.money(b['budget'], 0)}; the bill now {mkt.money(price, 0)}"
                       + (f" -- OVER by {mkt.money(price - b['budget'], 0)}"
                          if price > b["budget"]
                          else f", {mkt.money(b['budget'] - price, 0)} left")
                       + f"; every price here is {mkt.describe()}")
        else:
            out.append(f"BUDGET: none set; the bill now {mkt.money(price, 0)}; "
                       f"every price here is {mkt.describe()}")
    target = conn.execute("SELECT target_bracket FROM deck WHERE id=?",
                          (deck_id,)).fetchone()[0]
    n = _detected_now(conn, deck_id, b["format"])
    now = A.bracket_label(n)
    if target:
        out.append(f"BRACKET: target {target}; the draft plays as {now} now"
                   + (" -- ABOVE the target" if A.effective_bracket(n) > target else ""))
    else:
        out.append(f"BRACKET: no target set; the draft plays as {now} now. If it matters "
                   "to a card choice, ask what the pod plays.")
    return out


def _ask_lines(conn, deck_id: int) -> list[str]:
    """FROM ASK (M4): every handoff this brew was given, the newest in full --
    what was agreed, what the player said, Ask's readings, and the last turns
    of that conversation. It lives HERE and not in the history, because
    history keeps words only and is cut to twenty messages; this is sent
    every turn.

    Until the player has sent a message after the newest handoff, the block
    ends with the instruction for the first turn: propose what was agreed as
    batch 1. The page sends that first message itself (firstTurn), so the
    brew opens with the change already pencilled."""
    rows = conn.execute("SELECT id, at, content FROM brew_turn WHERE deck_id=? AND role='ask'"
                        " ORDER BY id", (deck_id,)).fetchall()
    if not rows:
        return []
    out = ["\nFROM ASK -- the player talked this deck over with Ask, on its deck page, "
           "and handed it here to make the change. Ask cannot change a deck; you can. "
           "What Ask settled stands unless the player says otherwise: do not ask it again."]

    def cards(xs) -> str:
        return ", ".join(f"{c.get('qty', 1)} {c.get('name')}" for c in xs or []) or "nothing"

    for i, r in enumerate(rows):
        a = _loads(r["content"], {}) or {}
        h = a.get("handoff") or {}
        agreed = h.get("agreed") or {}
        newest = i == len(rows) - 1
        out.append(f"- handoff of {_day(r['at'])}: {a.get('summary') or ''}".rstrip())
        out.append(f"    agreed: add {cards(agreed.get('add'))}; take out "
                   f"{cards(agreed.get('remove'))}")
        if not newest:
            continue
        if h.get("said"):
            out.append("    the player said: " + "; ".join(h["said"]))
        if h.get("readings"):
            out.append("    Ask's readings: " + "; ".join(h["readings"]))
        turns = a.get("transcript") or []
        if turns:
            out.append(f"    the Ask conversation, its last {len(turns)} turns:")
            for t in turns:
                who = "player" if t.get("role") == "user" else "Ask"
                said = " ".join(str(t.get("content") or "").split())
                out.append(f"      {who}: {said[:600]}" + ("…" if len(said) > 600 else ""))
    last = rows[-1]["id"]
    answered = conn.execute("SELECT 1 FROM brew_turn WHERE deck_id=? AND role='user' AND id>?",
                            (deck_id, last)).fetchone()
    if not answered:
        out.append("FIRST TURN AFTER THE HANDOFF: propose what was agreed above as ONE "
                   "batch now -- each card with its package and a one-line why -- then "
                   "say in a line what you pencilled, and anything you would add or "
                   "check. Do not re-ask what Ask settled.")
    return out


def _context(conn, deck_id, extra: list[str], m: dict | None,
             fill: dict | None = None) -> str:
    """THE BUILD SO FAR: the long-term memory, sent in full every turn.

    It goes in the SYSTEM, after the cached preamble, and it changes every
    turn -- so it is the one block left uncached, exactly where Ask puts the
    cards a question names. Everything in it is the engine's record, not the
    conversation's, which is why the conversation itself can be cut to its
    last twenty messages without losing what was decided.

    `fill` (`fill_facts`) ends it on BUILD THE REST, in a fill turn only.
    """
    from . import formats as FM
    b = _brew(conn, deck_id)
    seed = _loads(b["seed"], {}) or {}
    thesis = _thesis(b["thesis"])
    batches = _batches(conn, deck_id)
    status = {x["id"]: x["status"] for x in batches}
    cards = _cards(conn, deck_id)
    f = FM.get(b["format"])

    out = ["THE BUILD SO FAR -- the engine's record of this draft. It is the "
           "long-term memory: older conversation is dropped, this never is."]
    if f.has_commander:
        out.append(f"DECK: {b['name']} — {f.name}, exactly {f.deck_size} cards with the "
                   f"commander, singleton, for a multiplayer pod, status {b['status']}")
        out += _commander_lines(conn, deck_id, b, f)
    else:
        out.append(f"DECK: {b['name']} — {f.name}, best-of-{b['bo']}"
                   + (f", no sideboarding between games; a wishboard of up to {WISHBOARD} "
                      "for cards fetched from outside the game" if b["bo"] == 1
                      else f", {f.sideboard}-card sideboard")
                   + f", status {b['status']}")
    newer = _newer_sets(conn, b["format"])
    if newer:
        out.append(newer)
    if seed:
        what = seed.get("card") or seed.get("archetype") or (
            f"their deck {seed['deck']}" if seed.get("deck") else "")
        opening = seed["words"] if "words" in seed else seed.get("text") or ""
        if "words" in seed:
            opening = (opening + " " if opening else "") + "[with a pasted list]"
        out.append(f"STARTED FROM ({seed.get('kind')}): "
                   + " — ".join(x for x in (what, opening) if x))
        if seed.get("unresolved"):
            out.append("  names in the starting list the engine could not read: "
                       + ", ".join(seed["unresolved"][:20]))
        if seed.get("side_left_out"):
            out.append(f"  {seed['side_left_out']} sideboard cards were left out: more than "
                       f"a best-of-one wishboard holds ({WISHBOARD}). Wish targets among "
                       "them can be proposed into the side.")
    pasted_ = _list_rows(conn, deck_id)
    if pasted_:
        # D45/D46: every list this build has been given, and where each went.
        # The conversation is cut to its last 20 messages; this is not.
        out.append("PASTED LISTS (read one with pasted_list; compare it as \"list:<label>\"):")
        for l in pasted_.values():
            out.append(f"- {l['label']}" + (f" \"{l['name']}\"" if l["name"] else "")
                       + f": {_held_by_zone(l['cards'], 'main')} main"
                       + (f", {_held_by_zone(l['cards'], 'side')} sideboard"
                          if _held_by_zone(l["cards"], "side") else "")
                       + f" — {_list_status(conn, l)}")
    out += _ask_lines(conn, deck_id)

    out += _mtga_lines(conn, deck_id, b["format"])

    out.append("\nTHESIS" + ("" if thesis["intent"] and thesis["win_cons"]
                            else " (intent and how it wins are not both settled yet)") + ":")
    out.append(f"- intent: {thesis['intent'] or '(not set)'}")
    wc = _wincons(conn, deck_id, thesis, cards)
    out.append("- wins by:" + ("" if wc["entries"] else " (not set)"))
    for w in wc["entries"]:
        here = [f"{c['name']} {c['copies']}" for c in w["cards"] if not c["lost"]]
        out.append(f"    {w['text']}" + (f" [{', '.join(here)}]" if here else "")
                   + ("" if w["cards"] else " [names no card in this build]"))
        # Told every turn until the thesis or the deck changes: a win con
        # the deck no longer plays is the thesis being wrong, not a detail.
        for c in w["cards"]:
            if c["lost"]:
                out.append(f"      WIN CON LOST: {c['name']} ({c['lost']}). Rewrite this "
                           "win con, or argue for putting the card back.")
    if wc["filed"]:
        out.append("- also filed as win conditions: "
                   + ", ".join(f"{c['name']} {c['copies']}" for c in wc["filed"]))
    p = wc["p_by_turn"]
    out.append(f"- win-con coverage (measure: wincons): {wc['cards']} cards, {wc['copies']} "
               "copies in the main deck; at least one seen by "
               + ", ".join(f"turn {t} {p[str(t)] * 100:.0f}%"
                           for t in wincon_turns(b["format"]))
               + " (on the play)")
    for k, label in (("colours", "colours"), ("field", "place in the field"),
                     ("notes", "notes")):
        if thesis[k]:
            out.append(f"- {label}: {thesis[k]}")
    named = _thesis_names(conn, deck_id, thesis, cards)
    if named:
        # Brew 218's notes said "Sentinel was cut entirely" for three turns
        # while the draft held two (2026-10-13): the cards the thesis's own
        # words name, with what the draft holds of each today.
        out.append("- THESIS NAMES (copies in the main deck now): " + ", ".join(named))
    job = thesis["job"]
    if job and job.get("card"):
        out.append(f"- the job of {job['card']}:")
        out.append(f"    the player's reading (it LEADS): {job.get('mine') or '(not given)'}")
        out.append(f"    your reading: {job.get('model') or '(not given)'}")
        out.append(f"    the engine's reading: {job.get('engine') or '(not looked up yet)'}")

    pk = _packages(cards, status, frozenset(wc["ids"]))
    drift = _drift(conn, deck_id)
    g = _guide(cards, thesis, b["format"], b["bo"], wc, drift)
    out.append(f"\nTHE DRAFT: {g['main']} "
               + ("of" if f.has_commander else "main of") + f" {g['size']}"
               + (" with the commander" if f.has_commander else "")
               + f" ({g['lands']} lands)"
               + ("" if f.has_commander
                  else f", {g['side']} side of {g['sideboard']}" if b["bo"] == 3
                  else f", wishboard {g['side']} of up to {g['sideboard']}" if g["side"]
                  else "")
               + (f"; since {drift['from']}: {_drift_words(drift)} changed"
                  if drift and drift["changed"] else "")
               + ". ✎ marks a card still pencilled in.")
    for p in pk:
        out.append(f"- {p['name']}" + (f" [{p['kind']}]" if p["kind"] else "")
                   + f", {p['n']}:")
        for c in p["cards"]:
            out.append(f"    {c['qty']}x {c['name']}"
                       + (f" {c['mana_cost']}" if c["mana_cost"] else "")
                       + (" (side)" if c["zone"] == "side" else "")
                       + (" (commander)" if c["zone"] == "commander" else "")
                       + (" (win con)" if c["wincon"] else "")
                       + (f" — {c['why']}" if c["why"] else "")
                       + (" ✎" if c["pencilled"] else ""))
    if not pk:
        out.append("- (empty)")

    if batches:
        # Numbered as the page numbers them, so "batch 8" means one thing to
        # the player and the model.
        number = _batch_numbers(conn, deck_id)
        out.append("\nBATCHES (newest last, numbered as the player's screen shows them):")
        for x in batches[-15:]:
            struck = {(s["oracle_id"], s["zone"]) for s in x["struck"]}
            bits = [f"+{e['qty']} {e['name']}" + (" (struck)" if (e["oracle_id"], e["zone"])
                                                  in struck else "") for e in x["add"]]
            bits += [f"-{e['qty']} {e['name']}" + (" (struck)" if (e["oracle_id"], e["zone"])
                                                   in struck else "") for e in x["remove"]]
            out.append(f"- batch {number.get(x['id'], x['id'])} {x['status']}: "
                       + (", ".join(bits) or "nothing")
                       + (f"; refused: " + ", ".join(f"{r['card']} ({r['reason']})"
                                                     for r in x["refused"])
                          if x["refused"] else ""))

    risks = _risks(conn, deck_id, m)
    if risks:
        out.append("\nRISKS the player overruled (raise one again only when the "
                   "engine re-raises it):")
        for r in risks:
            out.append(f"- {r['note']}"
                       + (f" — {r['metric']} {_fmt_num(r['value'])} when overruled"
                          + (f", {_fmt_num(r['now'])} now" if r["now"] is not None else "")
                          + (f" ({r['worse_if']} is worse)" if r["worse_if"] else "")
                          if r["metric"] else ""))
    if extra:
        out.append("\nSINCE YOUR LAST ANSWER:")
        out += [f"- {x}" for x in extra]
    out.append("\n" + _measure_text(m))
    if fill:
        out += _fill_lines(fill)
    return "\n".join(out)


# ------------------------------------------------- Build the rest (M2, E2)
#
# One press fills every empty slot as ONE pencilled batch. It is a turn like
# any other -- the same loop, tools and prompt, so the cached prefix is the
# frame's own bytes -- with three differences: the BUILD THE REST block in the
# context (what is empty, what the bands want, what money is left, and a
# shortlist per gap), M9's limits HARD (`_check_limits` refuses instead of
# flagging), and FILL_CHECK in place of D30's ENGINE_CHECK.
#
# Build drafted 100 cards in one call of 16k tokens, 45-70s (decks 196, 197).
# A propose row is several times a decklist line -- ~90 characters against
# Build's ~15, measured on a 64-row fill of shortlisted cards (5,811 chars of
# JSON) -- so the instruction asks for a why of a few words and each basic
# once with its count. qty and zone stay: the schema requires them, and
# leaving them out saved ~10 tokens a row at the price of fighting it.

# What the member's line reads as, saved and shown (U2's page italicises
# exactly this string, `FILL_LINE` in lib/brew.ts).
FILL_LINE = "Build the rest"

# Build's rule (`shortlist`): no single card may eat more than an eighth of
# what there is to spend -- here the budget LEFT, since the kept cards have
# spent the rest.
FILL_CEILING_SHARE = 8

FILL_CHECK = ("FILL CHECK: Build the rest fills every empty slot, and the draft is "
              "{count} of {size}: {left} still empty. Propose {left} more now, in one "
              "propose call, inside the limits, then say in a line what you added. If "
              "they cannot be filled inside the limits, say which and why instead.")


def _fill_count(conn, deck_id: int, pending: dict | None = None) -> int:
    """The deck's count as Build the rest fills it: main and command zone
    (`formats.SIZE_ZONES`), kept and pencilled, plus this turn's proposals.
    A 60-card fill is the main deck only: the sideboard is not a slot."""
    from .formats import SIZE_ZONES
    return sum(c["quantity"] for c in _draft_cards(conn, deck_id, pending)
               if c["zone"] in SIZE_ZONES)


def _role_rows(conn, deck_id: int, fmt: str) -> tuple[list[dict], str | None, str | None]:
    """(role rows, their population, the archetype) the fill's gaps are read
    against: `role_budget.evaluate` for Commander (Command Zone's bands);
    the draft's own archetype's ranges for a 60-card deck the matcher places
    (`role_budget.evaluate_field`), and none otherwise -- a 60-card band
    read off the whole format describes no deck (role_budget, measurement
    2: Modern ramp ran 0-18)."""
    from . import archetypes as AR
    from . import formats as FM
    from . import role_budget as RB
    if FM.get(fmt).has_commander:
        rows = RB.evaluate(conn, deck_id)["rows"]
        src = rows[0]["source"] if rows else None
        if src == "heuristic":      # no player sample and no precons ingested
            src = "widely used guidance, not a measured population"
        return rows, src, None
    cls = AR.classify_deck(conn, deck_id, fmt)
    if cls.get("kind") not in ("archetype", "declared") or not cls.get("archetype"):
        return [], None, None
    ev = RB.evaluate_field(conn, deck_id, fmt, cls["archetype"])
    if not ev:
        return [], None, cls["archetype"]
    return ev["rows"], (ev["rows"][0]["source"] if ev["rows"] else None), cls["archetype"]


def _draft_colours(conn, deck_id: int) -> str | None:
    """A 60-card draft's colours, for its fill's shortlists: the colour
    identity of its main-deck spells together, WUBRG letters, or None with no
    spell yet (no filter then -- the plan decides the colours). A 60-card
    deck has no identity rule; a shortlist of any colour by EDHREC rank
    would hand a Boros draft blue removal it cannot cast."""
    from . import legality as LG
    from .cards import nonland_sql
    oids = [r[0] for r in conn.execute(
        f"""SELECT DISTINCT dc.oracle_id FROM deck_card dc JOIN card c USING(oracle_id)
             WHERE dc.deck_id=? AND dc.zone='main' AND {nonland_sql('c')}""", (deck_id,))]
    return LG.identity_of(conn, oids) or None if oids else None


def fill_facts(conn: sqlite3.Connection, deck_id: int) -> dict:
    """What Build the rest fills, read once before the turn streams: the
    empty slots, the lands still wanted (`manabase.land_count`), the roles
    under their bands, the money left, the bracket, and a shortlist per role
    gap (`shortlist.by_role`, Build's rules). `turn_setup` puts it in the
    plan and `_fill_lines` writes it into THE BUILD SO FAR.

    The slots count kept AND pencilled cards (sending a turn keeps the
    pencilled ones, D11). `budget_spent` is a draft whose kept cards are
    already past the budget's tolerance: no batch could keep it inside, so
    the budget goes soft for this fill (flagged, risked on keep) rather than
    refusing every card that costs anything."""
    from . import audit as A
    from . import formats as FM
    from . import manabase as MB
    from . import role_names as RN
    from . import shortlist as SL
    from .cards import land_sql
    b = _brew(conn, deck_id)
    fmt = b["format"]
    rules = FM.get(fmt)
    cmdr = rules.has_commander
    count = _fill_count(conn, deck_id)
    slots = max(0, rules.deck_size - count)
    lands_now = conn.execute(
        f"""SELECT COALESCE(SUM(dc.quantity), 0) FROM deck_card dc JOIN card c USING(oracle_id)
             WHERE dc.deck_id=? AND dc.zone='main' AND {land_sql('c')}""",
        (deck_id,)).fetchone()[0]
    lc = MB.land_count(conn, deck_id)
    identity = identity_of_deck(conn, deck_id) if cmdr else _draft_colours(conn, deck_id)
    rows, role_src, archetype = _role_rows(conn, deck_id, fmt)
    gaps = [{"role": r["role"], "label": RN.display(r["role"]), "n": r["count"],
             "low": r["low"], "high": r["high"], "need": r["low"] - r["count"]}
            for r in rows if r["count"] < r["low"]]
    out = {"slots": slots, "count": count, "size": rules.deck_size, "frame": frame(fmt),
           "lands": {"now": lands_now, "target": lc["lands"], "why": lc["why"],
                     "reliable": lc["reliable"],
                     "need": min(slots, max(0, lc["lands"] - lands_now))},
           "gaps": gaps, "roles_source": role_src, "archetype": archetype,
           # A 60-card draft under size is rarely PLACED by the matcher (a
           # Boros Energy list missing 15 cards was not, at 96% overlap), but
           # `land_count` already reads its nearest archetype: named, for the
           # `archetype` tool, never a source of bands.
           "nearest": None if cmdr else (lc["estimates"] or {}).get("nearest"),
           "identity": identity, "commander": bool(commanders(conn, deck_id)) if cmdr else None,
           "budget": None, "bracket": None, "prefer_owned": bool(b["prefer_owned"]),
           "budget_spent": False, "shortlists": {}, "ceiling": None,
           # Whose money the budget and the shortlists' prices are in
           # (`prices`): `_fill_lines` writes the symbol from it.
           "market": prices.market(conn).key}
    budget = b["budget"]
    if budget and fmt not in _ARENA:
        bill = _price(conn, deck_id) or 0.0
        left = round(budget - bill, 2)
        out["budget_spent"] = bill >= budget * BUDGET_TOLERANCE
        out["ceiling"] = (round(left / FILL_CEILING_SHARE, 2)
                          if left > 0 and not out["budget_spent"] else None)
        out["budget"] = {"budget": budget, "bill": round(bill, 2), "left": left,
                         "cap": round(budget * BUDGET_TOLERANCE, 2)}
    gc_room = None
    if cmdr:
        target = conn.execute("SELECT target_bracket FROM deck WHERE id=?",
                              (deck_id,)).fetchone()[0]
        n = _detected(conn, deck_id, fmt)
        gcs = conn.execute(
            """SELECT COUNT(*) FROM deck_card dc JOIN card c USING(oracle_id)
                WHERE dc.deck_id=? AND dc.zone IN ('main', 'commander')
                  AND c.is_game_changer=1""", (deck_id,)).fetchone()[0]
        if target:
            kind, cap = A.bracket_limits(conn).get(target, {}).get(
                "game_changers", ("allowed", None))
            gc_room = (max(0, (cap or 0) - gcs) if kind == "max_count"
                       else 0 if kind == "forbidden" else None)
        out["bracket"] = {"target": target, "detected": A.bracket_label(n),
                          "game_changers": gcs, "gc_room": gc_room}
    # Shortlists for the gaps, inside the identity. A Commander deck with no
    # commander yet gets none: every list would be the wrong colours half the
    # time, and the commander comes first anyway.
    if gaps and slots and (not cmdr or identity is not None):
        held = [r[0] for r in conn.execute(
            "SELECT DISTINCT oracle_id FROM deck_card WHERE deck_id=?", (deck_id,))]
        out["shortlists"] = SL.by_role(
            conn, identity, fmt, roles=[g["role"] for g in gaps], ceiling=out["ceiling"],
            prefer_owned=out["prefer_owned"], exclude=held,
            game_changers=gc_room is None or gc_room > 0)
    return out


def _fill_lines(fill: dict) -> list[str]:
    """BUILD THE REST, the block a fill turn's context ends on: the engine's
    numbers for this fill and how to answer it. Last in THE BUILD SO FAR, so
    it is the freshest thing the model reads before the player's line."""
    n, size = fill["slots"], fill["size"]
    cmdr = fill["frame"] == "commander"
    out = ["\nBUILD THE REST -- the player pressed Build the rest. Fill EVERY empty slot "
           "of the draft in this turn, as one batch:"]
    out.append(f"- slots: {n} empty -- the draft is {fill['count']} of {size}"
               + (" with the commander." if cmdr else
                  " in the main deck. The sideboard is not part of this: it is built "
                  "when the player asks for it."))
    if cmdr and not fill["commander"]:
        out.append("- NO COMMANDER YET: choose one that fits the plan and put it in the "
                   "`commander` zone in the same propose call, then the rest inside its "
                   "colour identity. There are no shortlists until the deck has colours.")
    la = fill["lands"]
    out.append(f"- lands: {la['now']} in the draft; the engine's count for this deck is "
               f"{la['target']} ({la['why']}"
               + ("" if la["reliable"] else "; an estimate") + "), so "
               + (f"about {la['need']} of the {n} are lands." if la["need"]
                  else f"the lands are done: none of the {n} need be lands."))
    if fill["gaps"]:
        out.append("- roles still under their band (" + (fill["roles_source"] or "")
                   + "): " + "; ".join(f"{g['label']} {g['n']} (band {g['low']}-{g['high']}"
                                       f", {g['need']} more at least)"
                                       for g in fill["gaps"]))
    elif fill["roles_source"]:
        out.append(f"- roles: every banded role is inside its band ({fill['roles_source']}).")
    elif not cmdr:
        out.append("- roles: no archetype ranges for this draft"
                   + (f" ({fill['archetype']} has too few decks behind it)"
                      if fill["archetype"] else ": the matcher has not placed it")
                   + ", so fill to the plan.")
    near = fill.get("nearest")
    if not cmdr and fill["archetype"]:
        out.append(f"- the draft reads as {fill['archetype']}: `archetype` has its typical "
                   "list, `field` what it meets.")
    elif near:
        out.append(f"- the nearest field archetype is {near['name']} ({near['decks']} decks, "
                   f"{near['overlap']:.0%} overlap): `archetype` has its typical list, "
                   "`field` what it meets. The matcher has not placed this draft in it, so "
                   "no ranges are read from it.")
    bud, mkt = fill["budget"], prices.carried(fill)
    m = lambda v, places=0: mkt.money(v, places)
    if bud and fill["budget_spent"]:
        out.append(f"- budget: {m(bud['budget'])}, and the bill is already {m(bud['bill'])} "
                   "on cards the player kept, so this fill cannot keep it inside. Fill each "
                   "slot with the cheapest card that does the job, and say so once.")
    elif bud:
        out.append(f"- budget: {m(bud['budget'])}; the bill is {m(bud['bill'])} now, so "
                   f"{m(max(bud['left'], 0))} is left for {n} cards. HARD LIMIT: a batch "
                   f"that takes the bill past {m(bud['cap'])} (the budget and 5%) is refused, "
                   "its dearest cards first."
                   + (f" The shortlists stop at {m(fill['ceiling'], 2)} a card, an eighth of "
                      "what is left." if fill["ceiling"] else ""))
    elif cmdr:
        out.append("- budget: none set.")
    br = fill["bracket"]
    if br and br["target"]:
        room = br["gc_room"]
        out.append(f"- bracket: target {br['target']}; the draft plays as {br['detected']} now. "
                   "HARD LIMIT: a Game Changer, a two-card combo, mass land denial or an "
                   f"extra turn that lifts it above {br['target']} is refused"
                   + ("." if room is None else
                      f"; Game Changers: {room} more allowed"
                      + (", so the shortlists leave them out." if room == 0 else ".")))
    elif br:
        out.append(f"- bracket: no target set; the draft plays as {br['detected']}. Keep it "
                   "there unless the plan says otherwise.")
    if fill["prefer_owned"] and fill["shortlists"]:
        out.append("- the player prefers cards they own: *owned* marks them. Take one "
                   "where it does the job as well.")
    if fill["shortlists"]:
        from . import shortlist as SL
        lists = (SL.text(fill["shortlists"], fill["identity"], prices.carried(fill)).lstrip("\n")
                 .replace("CANDIDATES THE CORPUS KNOWS", "SHORTLISTS FOR THE GAPS", 1))
        if not cmdr:
            # A 60-card deck has colours, not an identity; and EDHREC ranks
            # Commander play, which is the only order on file for every card.
            lists = lists.replace(", inside this identity", ", in the draft's colours "
                                  f"({fill['identity']}), in Commander play order", 1)
        out.append(lists)
    out.append(f"HOW: propose exactly {n} cards in ONE propose call, every slot at once, "
               "grouped by package: each card with its package (the draft's own above, "
               "or new ones) and kind, and a why of a few words; each basic land once, "
               "with its count. If the engine refuses any, propose their replacements in "
               f"another propose call in this same turn, until the draft is {size}. Then answer in "
               "a few lines: the packages you filled and how many each, and anything you "
               "could not fit. Do not list the cards: the player sees the batch.")
    return out


def turn_setup(conn: sqlite3.Connection, deck_id: int, message: str, *,
               fill: bool = False) -> dict:
    """Every read the turn needs BEFORE streaming starts (guardrail 10), plus
    marking pencilled batches kept, since sending a message is what keeps them
    (D11). Returns the plan `turn_events` runs from.

    It WRITES -- the batches it keeps, and `reraised_at` on any risk the
    numbers have brought back (D13) -- so the caller passes a writable
    connection. The plan carries `effort` for the caller to build the
    provider chain with (`advisor.default_provider(effort=plan["effort"])`,
    D12) and holds no connection: `turn_events` opens its own.

    `fill=True` is Build the rest (M2, lane E2): no words of the player's --
    the line saved and shown is exactly FILL_LINE -- the plan carries `fill`
    (`fill_facts`) and M9's limits HARD, and the context ends on BUILD THE
    REST. A full deck has nothing to fill: ValueError, before anything is
    kept or written.
    """
    from . import advisor as AD
    message = (message or "").strip()
    if not fill and not message:
        raise ValueError("say something to the build")
    b = _brew(conn, deck_id)
    seed = _loads(b["seed"], {}) or {}
    if fill:
        from . import formats as FM
        if _fill_count(conn, deck_id) >= FM.get(b["format"]).deck_size:
            raise ValueError("the deck is full: Build the rest has no empty slot to fill")
    _drop_orphan_lists(conn, deck_id)
    if fill:
        said, near = FILL_LINE, []
        heard = (FILL_LINE + "\n\n[The player pressed Build the rest: fill every empty "
                 "slot now, as BUILD THE REST at the end of the build so far says.]")
    else:
        # D45/D46: a decklist in the message is read here, once, before
        # anything is built from it. `said` is what is saved and shown (a
        # marker where each list was); `heard` is what the model reads (a
        # summary there instead).
        said, _labels, near = take_lists(conn, deck_id, b["format"], message)
        heard = _for_model(conn, deck_id, said)
    for n in near:
        heard += ("\n\n[Something in this message looked like a decklist but was not "
                  f"read: only {n['read']} of its {n['lines']} lines are cards the "
                  "engine knows"
                  + (f" (not read: {', '.join(n['unresolved'][:8])})" if n["unresolved"]
                     else "")
                  + ". Tell the player, and ask them to check the names.]")
    since = _applied_since(conn, deck_id) + _since(conn, deck_id)
    since += _keep_open(conn, deck_id)
    m = _measure(conn, deck_id)
    lines, raised = _reraise(conn, deck_id, m)
    conn.commit()
    card = _seed_card(seed)
    from . import formats as FM
    cmdr = FM.get(b["format"]).has_commander
    # Cached per frame: the preamble, the format's deck rules and, for
    # Commander, the bracket table -- the same bytes every turn of the frame.
    cached = preamble(b["format"]) + "\n" + AD._shape_rules(
        b["format"], decklist=False, bo=None if cmdr else b["bo"])
    if cmdr:
        cached += "\n" + _bracket_rules(conn)
    facts = fill_facts(conn, deck_id) if fill else None
    system = [
        {"type": "text", "text": cached, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": _context(conn, deck_id, since + lines, m, fill=facts)},
    ]
    target = (conn.execute("SELECT target_bracket FROM deck WHERE id=?",
                           (deck_id,)).fetchone()[0] if cmdr else None)
    return {"deck_id": deck_id, "format": b["format"], "bo": b["bo"],
            "effort": b["effort"], "message": heard, "said": said, "system": system,
            "history": _history(conn, deck_id), "reraised": raised,
            "seed_card": card, "seed_oid": _resolve(conn, card) if card else None,
            # brew-merge E1: what the frame's checks read during the turn.
            # `limits` is M9's switch: "soft" for a turn of words; Build the
            # rest (E2) sets "hard", and `_check_limits` refuses instead of
            # flagging -- the budget only while the kept cards leave room
            # for it (`budget_spent`, `fill_facts`).
            "frame": "commander" if cmdr else "constructed",
            "identity": identity_of_deck(conn, deck_id) if cmdr else None,
            "budget": b["budget"], "target": target,
            "limits": "hard" if fill else "soft",
            # E2: Build the rest's own reads, or None on a turn of words.
            "fill": ({k: facts[k] for k in ("slots", "count", "size")}
                     if facts else None),
            "budget_spent": bool(facts and facts["budget_spent"])}


def _bracket_rules(conn) -> str:
    """BRACKETS, generated from the corpus's `bracket` and `bracket_rule`
    tables (WotC's published revision) rather than written into the prompt,
    the way `_shape_rules` is generated from the format table: one source,
    so the prompt cannot drift from what `audit.detect_bracket` enforces."""
    try:
        names = {r[0]: (r[1], r[2]) for r in conn.execute(
            "SELECT id, name, description FROM bracket ORDER BY id")}
        rules: dict[int, list[str]] = {}
        for bid, rule, note in conn.execute(
                "SELECT bracket_id, rule, note FROM bracket_rule ORDER BY bracket_id, rule"):
            rules.setdefault(bid, []).append(f"{rule.replace('_', ' ')}: {note}")
    except sqlite3.OperationalError:
        return ""
    if not names:
        return ""
    out = ["BRACKETS (WotC's, as the engine detects them; a deck plays at the lowest "
           "bracket whose rules it keeps):"]
    for bid, (name, desc) in names.items():
        out.append(f"- {bid} {name}: {desc} " + "; ".join(rules.get(bid, [])))
    return "\n".join(out)


# ------------------------------------------------------------- the turn

def _summary(name: str, args: dict, conn=None, fmt: str = "") -> str:
    """One line a person can read for a lookup. Moved to `turn.summary` with
    the loop (brew-merge E1), since Ask reads the same lookups."""
    from . import turn as TN
    return TN.summary(name, args, conn, fmt)


def _engine_line(res: dict) -> str | None:
    """D14: the engine's reading of the seed card's job, in one line, from a
    `reach` result -- what it is like, who plays cards like it and whether
    their mana can cast it, and where nobody is playing it yet."""
    if not isinstance(res, dict) or "error" in res:
        return None
    parts: list[str] = []
    like = [x.get("name") for x in res.get("like_it") or []
            if isinstance(x, dict) and x.get("name")][:3]
    if like:
        parts.append("like " + ", ".join(like))
    played = [p for p in res.get("played_by") or [] if isinstance(p, dict)][:3]
    if played:
        bits = []
        for p in played:
            s = str(p.get("archetype") or "?")
            if isinstance(p.get("castable"), (int, float)):
                s += f" (cast on time {p['castable'] * 100:.0f}%)"
            bits.append(s)
        parts.append("played in " + ", ".join(bits))
    else:
        parts.append("no deck in the field plays cards like it yet")
    opens = [str(o.get("colours")) for o in res.get("open") or []
             if isinstance(o, dict) and o.get("colours")][:3]
    if opens:
        parts.append("open with nobody in it: " + ", ".join(opens))
    line = "; ".join(parts)
    if res.get("reliable") is False:
        line += f" (thin field: {res.get('population')} decks)"
    return line[:300]


# ------------------------------------------- the draft as this turn leaves it
#
# A turn writes nothing until it ends (the module docstring), so every read in
# it saw the deck as the turn found it. Brew 218 (2026-10-13) showed what that
# costs: its `start_from` turn measured an EMPTY draft, a `propose` could not
# be checked against the numbers it moved, and a risk recorded W 20 while its
# own batch made it 19. These read the draft as it will stand: the deck, a
# deck being started from (`pending["base"]`), and this turn's proposals.

THIS_TURN = "includes the cards pencilled so far this turn"


def _has_pending(pending: dict | None) -> bool:
    return bool(pending and (pending.get("base") or pending.get("add")
                             or pending.get("remove")))


def _draft_cards(conn, deck_id: int, pending: dict | None) -> list[dict]:
    """[{oracle_id, zone, quantity}], every zone, as the draft will stand when
    this turn ends. The one merge `_check_propose`, `_main_after` and every
    pending-aware read use, so they cannot disagree about a count."""
    held: dict[tuple[str, str], int] = {}
    rows = [tuple(r) for r in conn.execute(
        "SELECT oracle_id, zone, quantity FROM deck_card WHERE deck_id=?", (deck_id,))]
    pending = pending or {}
    for oid, zone, q in rows + [tuple(r) for r in pending.get("base") or []]:
        held[(oid, zone)] = held.get((oid, zone), 0) + q
    for e in pending.get("add") or []:
        held[(e["oracle_id"], e["zone"])] = held.get((e["oracle_id"], e["zone"]), 0) + e["qty"]
    for e in pending.get("remove") or []:
        held[(e["oracle_id"], e["zone"])] = held.get((e["oracle_id"], e["zone"]), 0) - e["qty"]
    return [{"oracle_id": o, "zone": z, "quantity": q} for (o, z), q in held.items() if q > 0]


def _draft_notes(pending: dict | None) -> list[dict]:
    """This turn's adds as filings, the last word on each card winning, as
    `_merge_batch` will file them."""
    notes: dict[tuple[str, str], dict] = {}
    for e in (pending or {}).get("add") or []:
        k = (e["oracle_id"], e["zone"])
        prev = notes.get(k, {})
        notes[k] = {"oracle_id": k[0], "zone": k[1],
                    **{f: e.get(f) or prev.get(f) for f in ("package", "kind", "why")}}
    return list(notes.values())


def measure_draft(conn, deck_id: int, pending: dict | None = None) -> dict:
    """`measure`, of the draft as this turn leaves it. With nothing pencilled
    it IS `measure.measure`; with something it runs the same function on a
    scratch copy holding the turn's cards (`measure.scratch_deck`) and says
    so in `this_turn`."""
    from . import measure as M
    if not _has_pending(pending):
        return M.measure(conn, deck_id)
    with M.scratch_deck(conn, deck_id, _draft_cards(conn, deck_id, pending),
                        _draft_notes(pending)) as s:
        out = M.measure(s, deck_id)
    return {**out, "this_turn": THIS_TURN} if isinstance(out, dict) else out


def _main_of(cards: list[dict]) -> dict[str, int]:
    from .formats import SIZE_ZONES
    out: dict[str, int] = {}
    for c in cards:
        if c["zone"] in SIZE_ZONES:
            out[c["oracle_id"]] = out.get(c["oracle_id"], 0) + c["quantity"]
    return out


# ------------------------------------------------------ drift from the start
#
# D31. Brew 218 moved 15 cards away from deck 217 one locally reasonable cut
# at a time: curve.buckets.0 went 11 -> 6 and card advantage 16 -> 11 by its
# third batch, and no number anywhere said so. A deck or list start saves a
# `start` version as its cards come in; a card or idea start has no drift
# until its first checkpoint, and then reads against the latest one.

def _baseline(conn, deck_id: int) -> dict | None:
    """The version drift is read against: the base (`_base`: the latest
    `start` or `applied`), else the latest checkpoint, else None. Once a
    brew is applied, "how far from my main deck" means from what the main
    deck now holds (D41), not from where the build began.
    {id, at, reason, label, cards}."""
    base = _base(conn, deck_id)
    if base:
        return base
    try:
        row = conn.execute("SELECT * FROM deck_version WHERE deck_id=? AND"
                           " reason='checkpoint' ORDER BY id DESC LIMIT 1",
                           (deck_id,)).fetchone()
    except sqlite3.OperationalError as e:
        if "no such table" not in str(e):
            raise
        return None
    if not row:
        return None
    return {"id": row["id"], "at": row["at"], "reason": row["reason"],
            "label": row["label"], "cards": _loads(row["cards"], [])}


def _day(at: str | None) -> str:
    """"13 Oct": versions are stamped two ways (isoformat, and `_now`'s Z)."""
    try:
        d = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return ""
    return f"{d.day} {d:%b}"


def _baseline_from(v: dict) -> str:
    """"start: Historic Azorious Affinity (13 Oct)", "checkpoint: <label> (13
    Oct)", "list applied to Historic Azorious Affinity (14 Oct)"."""
    day = _day(v["at"])
    if v["reason"] == "start":
        head = v["label"] or "start"
    elif v["reason"] == "applied":
        head = f"list {v['label'] or 'applied'}"
    else:
        head = f"checkpoint: {v['label'] or 'unnamed'}"
    return f"{head} ({day})" if day else head


def _drift(conn, deck_id: int, now: list[dict] | None = None,
           base: dict | None = None) -> dict | None:
    """BrewDrift: {from, kind, changed, in: [{name, qty, zone}], out: [...]},
    main deck and sideboard, from the baseline to `now` (the deck when
    omitted). `kind` is the baseline's reason -- start, applied, checkpoint --
    so the page words the chip without parsing `from`.

    `changed` is the larger of copies in and copies out -- the slots that
    changed. Brew 218 against deck 217 is +15 -15, and the plan's words for
    it are "15 cards changed", not 30: a swap of one card for another is one
    change to the deck a player shuffles up."""
    from . import compare as C
    base = base if base is not None else _baseline(conn, deck_id)
    if not base:
        return None
    if now is None:
        now = [{"oracle_id": o, "zone": z, "quantity": q} for o, z, q in conn.execute(
            "SELECT oracle_id, zone, quantity FROM deck_card WHERE deck_id=?", (deck_id,))]
    keep = lambda cards: [c for c in cards if c.get("zone") in ("main", "side", "commander")]
    moves = C.card_moves(conn, keep(base["cards"]), keep(now))
    ins, outs = (sum(c["qty"] for c in moves[k]) for k in ("in", "out"))
    return {"from": _baseline_from(base), "kind": base["reason"], "changed": max(ins, outs),
            "in": moves["in"], "out": moves["out"]}


def _drift_words(d: dict) -> str:
    """"15 cards (+15 −15)": the THE DRAFT line and a propose result say it alike."""
    ins = sum(c["qty"] for c in d["in"])
    outs = sum(c["qty"] for c in d["out"])
    return (f"{d['changed']} card{'s' if d['changed'] != 1 else ''} "
            f"(+{ins} \u2212{outs})")


# What `since_start.moved` keeps, and the smallest move worth saying: one
# land or one card of size is a fact a player acts on; a curve bucket or a
# role moving by one is the noise of any swap.
_DRIFT_FLOOR = {"size.main": 1, "lands.n": 1}
_DRIFT_SHOWN = 10


def _drift_moves(base_m: dict | None, now_m: dict | None) -> list[dict]:
    """[{metric, from, to}] between two measures, kept to the metrics drift is
    about -- size, lands, the curve, roles, theme payoffs and enablers, win-con
    cards -- the ten largest."""
    from . import compare as C
    if not isinstance(base_m, dict) or not isinstance(now_m, dict):
        return []
    out = []
    for r in C.measure_moves(base_m, now_m):
        p, d = r["metric"], r["delta"]
        if d is None:
            continue
        if p in _DRIFT_FLOOR:
            floor = _DRIFT_FLOOR[p]
        elif (p.startswith("curve.buckets.") or p == "wincons.cards"
              or (p.startswith("roles.") and p.endswith(".n"))
              or (p.startswith("themes.") and p.endswith((".payoffs", ".enablers")))):
            floor = 2
        else:
            continue
        if abs(d) >= floor:
            out.append({"metric": p, "from": r["a"], "to": r["b"]})
    out.sort(key=lambda r: -abs(r["to"] - r["from"]))
    return out[:_DRIFT_SHOWN]


def _batch_numbers(conn, deck_id: int) -> dict[int, int]:
    """Batch id -> the number the PAGE gives it: 1, 2, 3 in id order
    (BrewConversation, BrewBatches). The model was told database ids, quoted
    them, and Chris's "Striking batch 13" met a model reading "Batch #13 was
    pencilled in" about a different batch (brew 218, 2026-10-13)."""
    return {r[0]: i for i, r in enumerate(conn.execute(
        "SELECT id FROM brew_batch WHERE deck_id=? ORDER BY id", (deck_id,)), start=1)}


def _check_propose(conn, plan: dict, pending: dict, args: dict) -> dict:
    """Check one `propose` WITHOUT writing: the same checks Build's
    `verify_draft` made of a whole list -- the name resolves (the paste resolver, so an
    invented card fails like a typo), the format allows it, the copy limit
    holds across main and side -- run against the draft AS IT WILL STAND,
    the deck plus everything already pencilled in this turn. The result is
    the model's tool answer; the write waits for the end of the turn.

    A Commander frame (brew-merge E1) adds four refusals, in this order: a
    zone the format has not got (a sideboard); a command zone that is not a
    legal commander or pair (`formats.commander_problems`); a card outside
    the commander's colour identity (`legality.outside_identity`, lifted from
    Build's `verify_draft`); and a card past 100 with the commander counted. Then M9:
    a batch that takes the bill over the budget, or the draft above its
    target bracket, comes back flagged in `over` -- pencilled all the same,
    the player's call -- unless the turn runs with `plan["limits"] ==
    "hard"` (Build the rest, lane E2), when it is refused and redone."""
    from . import formats as FM
    from . import legality as LG
    from . import names as N
    idx = N.index(conn)
    rules = FM.get(plan["format"])
    cmdr = rules.has_commander
    # Build the rest (E2): fills empty slots, so it may take back what THIS
    # turn pencilled -- redoing its own batch after a refusal -- and nothing
    # the player has kept. `mine` is this turn's own pencil, card by card.
    fill = bool(plan.get("fill"))
    mine: dict[tuple[str, str], int] = {}
    for e in pending.get("add") or []:
        mine[(e["oracle_id"], e["zone"])] = mine.get((e["oracle_id"], e["zone"]), 0) + e["qty"]
    for e in pending.get("remove") or []:
        mine[(e["oracle_id"], e["zone"])] = mine.get((e["oracle_id"], e["zone"]), 0) - e["qty"]
    # A deck this turn starts from (`start_from`) counts as already in: the
    # copy limit holds across it, and its cards can be proposed out.
    held = {(c["oracle_id"], c["zone"]): c["quantity"]
            for c in _draft_cards(conn, plan["deck_id"], pending)}

    def qty_of(e, default):
        try:
            return int(e.get("qty")) if e.get("qty") is not None else default
        except (TypeError, ValueError):
            return default

    def zone_of(e) -> str:
        return e.get("zone") if e.get("zone") in ("main", "side", "commander") else "main"

    adds, removes, refused = [], [], []
    # D53's cap counts the wishboard as this turn leaves it, adds as they go,
    # less what this same call takes out: a swap at seven ("-1 Cage, +1
    # Hearse") is one card in and one out, not an eighth.
    side_held = sum(q for (_, z), q in held.items() if z == "side")
    for e in (args.get("remove") or []):
        if isinstance(e, dict) and e.get("zone") == "side":
            oid = N.resolve_in(idx, str(e.get("card") or "").strip())
            have = held.get((oid, "side"), 0) if oid else 0
            n = qty_of(e, have)
            side_held -= have if n <= 0 else min(n, have)
    for e in (args.get("add") or []):
        if not isinstance(e, dict):
            continue
        cname = str(e.get("card") or "").strip()
        oid = N.resolve_in(idx, cname) if cname else None
        zone = zone_of(e)
        qty = qty_of(e, 1)
        if not oid:
            refused.append({"card": cname or "(no name)",
                            "reason": "no card by that name exists in the corpus"})
        elif cmdr and zone == "side":
            refused.append({"card": cname, "reason": (
                f"{rules.name} has no sideboard: propose it into the main deck, "
                "or leave it out")})
        elif not cmdr and zone == "commander":
            refused.append({"card": cname, "reason": (
                f"{rules.name} has no commander: propose it into the main deck")})
        elif fill and zone == "side":
            refused.append({"card": cname, "reason": (
                "Build the rest fills the main deck only: the sideboard is built when "
                "the player asks for it")})
        elif zone == "side" and plan["bo"] == 1 and side_held + qty > WISHBOARD:
            # D53: Bo1's sideboard is a wishboard, for cards fetched from
            # outside the game, and Arena caps it.
            refused.append({"card": cname, "reason": (
                f"a best-of-one wishboard holds {WISHBOARD} cards, a companion "
                f"included; it already holds {side_held}")})
        elif qty < 0:
            refused.append({"card": cname, "reason": "a negative count: use remove"})
        elif qty == 0 and held.get((oid, zone), 0) <= 0:
            refused.append({"card": cname, "reason": "qty 0 re-files a card already in "
                                                     "the draft, and this one is not"})
        else:
            if zone == "side":
                side_held += qty
            adds.append({"oracle_id": oid, "name": cname, "qty": qty, "zone": zone,
                         "package": str(e.get("package") or "").strip() or None,
                         "kind": e.get("kind") if e.get("kind") in KINDS else "other",
                         "why": str(e.get("why") or "").strip()})
    plus = dict(held)
    for e in adds:
        plus[(e["oracle_id"], e["zone"])] = plus.get((e["oracle_id"], e["zone"]), 0) + e["qty"]
    for e in (args.get("remove") or []):
        if not isinstance(e, dict):
            continue
        cname = str(e.get("card") or "").strip()
        oid = N.resolve_in(idx, cname) if cname else None
        zone = zone_of(e)
        have = plus.get((oid, zone), 0) if oid else 0
        if not oid or have <= 0:
            where = {"side": "sideboard", "commander": "command zone"}.get(zone, "main deck")
            refused.append({"card": cname or "(no name)",
                            "reason": f"not in the draft's {where}"})
            continue
        qty = qty_of(e, have)
        qty = have if qty <= 0 else min(qty, have)
        if fill:
            ours = mine.get((oid, zone), 0) + sum(
                a["qty"] for a in adds if (a["oracle_id"], a["zone"]) == (oid, zone))
            if ours <= 0:
                refused.append({"card": cname, "reason": (
                    "Build the rest fills empty slots and takes out nothing the player "
                    "has kept: suggest the swap in words, and they can ask for it")})
                continue
            qty = min(qty, ours)
        plus[(oid, zone)] = have - qty
        removes.append({"oracle_id": oid, "name": cname, "qty": qty, "zone": zone,
                        "why": str(e.get("why") or "").strip()})

    def after_of(kept: list[dict]) -> dict[tuple[str, str], int]:
        out = dict(held)
        for e in kept:
            out[(e["oracle_id"], e["zone"])] = out.get((e["oracle_id"], e["zone"]), 0) + e["qty"]
        for e in removes:
            out[(e["oracle_id"], e["zone"])] = out.get((e["oracle_id"], e["zone"]), 0) - e["qty"]
        return out

    probs = {p["oracle_id"]: p for p in LG.problems(conn, plan["format"], [
        {"oracle_id": o, "name": "", "quantity": q, "zone": z}
        for (o, z), q in plus.items() if q > 0])}
    real = _card_names(conn, [e["oracle_id"] for e in adds + removes])
    kept = []
    for e in adds:
        e["name"] = real.get(e["oracle_id"], e["name"])
        p = probs.get(e["oracle_id"])
        if p and e["qty"] > 0:
            refused.append({"card": e["name"], "reason": p["detail"]})
        else:
            kept.append(e)
    for e in removes:
        e["name"] = real.get(e["oracle_id"], e["name"])
    res: dict = {}
    if cmdr:
        kept, res = _check_commander_frame(conn, plan, held, kept, removes, after_of, refused)
    elif fill:
        # A 60-card deck is AT LEAST 60, so nothing else stops a fill at 64;
        # Build the rest fills the empty slots, and 60 is how many there are.
        count = sum(q for (_, z), q in after_of([]).items() if z == "main" and q > 0)
        for e in list(kept):
            if e["zone"] != "main" or e["qty"] <= 0:
                continue
            if count + e["qty"] > rules.deck_size:
                refused.append({"card": e["name"], "reason": (
                    f"Build the rest fills the main deck to {rules.deck_size}: it would be "
                    f"{count + e['qty']}")})
                kept.remove(e)
            else:
                count += e["qty"]
    return {"add": kept, "remove": removes, "refused": refused, **res}


def _check_commander_frame(conn, plan: dict, held: dict, kept: list[dict],
                           removes: list[dict], after_of, refused: list[dict]
                           ) -> tuple[list[dict], dict]:
    """`_check_propose`'s Commander half: the command zone, the colour
    identity, the 100 ceiling and M9. Returns the adds still standing and
    what the result says besides ({identity, over})."""
    from . import formats as FM
    from . import legality as LG
    rules = FM.get(plan["format"])
    extra: dict = {}

    def zone_after(cards) -> list[str]:
        return [o for (o, z), q in after_of(cards).items() if z == "commander" and q > 0]

    # The command zone as this call leaves it. A batch that names a new
    # commander is checked as the pair, or the single card, it would leave.
    lead = [e for e in kept if e["zone"] == "commander" and e["qty"] > 0]
    if lead:
        probs = FM.commander_problems(conn, plan["format"],
                                      [{"oracle_id": o} for o in zone_after(kept)])
        if probs:
            why = "; ".join(p["detail"] for p in probs)
            for e in lead:
                refused.append({"card": e["name"], "reason": why})
            kept = [e for e in kept if e not in lead]
    zone = zone_after(kept)
    if zone:
        identity = LG.identity_of(conn, zone)
        outside = {x["oracle_id"]: x for x in LG.outside_identity(
            conn, identity, [e["oracle_id"] for e in kept if e["zone"] == "main" and e["qty"] > 0])}
        for e in [e for e in kept if e["oracle_id"] in outside and e["zone"] == "main"]:
            refused.append({"card": e["name"], "reason": (
                f"outside the commander's colour identity ({identity or 'colourless'}): "
                f"it is {outside[e['oracle_id']]['extra']}")})
            kept.remove(e)
        extra["identity"] = identity or "colourless"
    else:
        extra["identity_note"] = ("no commander yet, so colour identity was not "
                                  "checked: propose the commander into the "
                                  "commander zone")
    # Exactly 100, the commander counted: a card past it is refused with the
    # count, so the model makes room in the same batch instead of guessing.
    count = sum(q for (_, z), q in after_of([]).items() if z in FM.SIZE_ZONES and q > 0)
    for e in list(kept):
        if e["qty"] <= 0:
            continue
        if count + e["qty"] > rules.deck_size:
            refused.append({"card": e["name"], "reason": (
                f"the deck would be {count + e['qty']} of {rules.deck_size} with the "
                "commander: take a card out in the same batch to make room")})
            kept.remove(e)
        else:
            count += e["qty"]
    if kept:
        kept, over = _check_limits(conn, plan, held, kept, after_of, refused)
        if over:
            extra["over"] = over
    return kept, extra


def _check_limits(conn, plan: dict, held: dict, kept: list[dict], after_of,
                  refused: list[dict]) -> tuple[list[dict], dict]:
    """M9, on a Commander batch that survived every other check. SOFT (the
    default): over the budget or above the target bracket is pencilled all
    the same, flagged in the result for the model to say once, and kept as a
    `brew_risk` with its number if the player keeps it (`_record_overs`).
    HARD (`plan["limits"] == "hard"`, set by Build the rest): refused, so
    the model redoes the batch inside the limits -- over the budget by more
    than BUDGET_TOLERANCE, or a Game Changer, combo piece, extra turn or
    mass land denial that lifts the draft above its target.

    The hard budget refuses the DEAREST adds until the bill is back inside
    (E2), not the whole batch, as the bracket refuses only the cards that
    lift it (`_lifting`): a fill is one batch of up to 99 cards, and redoing
    all of them to swap the two that broke the budget is a second 99-card
    call (~2.5k tokens of output, tens of seconds) for the same answer. In
    a fill whose kept cards already spent the budget (`budget_spent`) the
    budget is soft instead: no batch could keep it inside."""
    from . import audit as A
    hard = plan.get("limits") == "hard"
    budget_hard = hard and not plan.get("budget_spent")
    over: dict = {}
    as_list = lambda d: [{"oracle_id": o, "zone": z, "quantity": q}
                         for (o, z), q in d.items() if q > 0]
    budget = plan.get("budget")
    if budget and plan["format"] not in _ARENA:
        was, now = bill(conn, as_list(held)), bill(conn, as_list(after_of(kept)))
        if now > budget and now > was:
            cap = budget * BUDGET_TOLERANCE
            if budget_hard and now > cap:
                price = _unit_prices(conn, [e["oracle_id"] for e in kept])
                cost = lambda e: price.get(e["oracle_id"], 0.0) * max(e["qty"], 0)
                cut, out_ = 0.0, []
                for e in sorted(kept, key=cost, reverse=True):
                    if now - cut <= cap or cost(e) <= 0:
                        break
                    out_.append(e)
                    cut += cost(e)
                left = max(0.0, cap - (now - cut))
                m = prices.market(conn).money
                for e in out_:
                    refused.append({"card": e["name"], "reason": (
                        f"{m(price.get(e['oracle_id'], 0.0))}: this batch took the bill "
                        f"to {m(now, 0)}, over the {m(budget, 0)} budget (Build the rest "
                        f"allows {m(cap, 0)}), so its dearest cards are refused. "
                        f"{m(left)} is left: propose cheaper cards for these slots")})
                kept = [e for e in kept if e not in out_]
            elif not budget_hard:
                over["budget"] = {"bill": round(now, 2), "budget": budget,
                                  "was": round(was, 2)}
    target = plan.get("target")
    if target:
        now_b, why = draft_bracket(conn, plan["deck_id"], as_list(after_of(kept)))
        if A.effective_bracket(now_b) > target:
            was_b, _ = draft_bracket(conn, plan["deck_id"], as_list(held))
            if now_b > was_b:
                if hard:
                    bad = _lifting(conn, plan, target, kept, as_list(after_of(kept)))
                    for e in [e for e in kept if e["oracle_id"] in bad]:
                        refused.append({"card": e["name"], "reason": (
                            f"it lifts the draft to bracket {A.bracket_label(now_b)}, "
                            f"above the target {target}: Build the rest stays inside it")})
                    kept = [e for e in kept if e["oracle_id"] not in bad]
                else:
                    over["bracket"] = {"detected": A.bracket_label(now_b), "target": target,
                                       "was": A.bracket_label(was_b), "why": why[:3]}
    return kept, over


def _lifting(conn, plan: dict, target: int, kept: list[dict], cards: list[dict]) -> set[str]:
    """The adds that put a draft above bracket `target` (M9's hard path):
    Game Changers past the target's allowance, a mass land denial or extra
    turn card where the target forbids it, and the pieces of any assembled
    combo whose floor is above it. All the adds, if none of those is it."""
    from . import audit as A
    from . import combos as K
    from . import measure as M
    ids = [e["oracle_id"] for e in kept]
    marks = ",".join("?" * len(ids))
    limits = A.bracket_limits(conn).get(target, {})
    bad: set[str] = set()
    with M.scratch_deck(conn, plan["deck_id"], cards) as s:
        st = A.deck_stats(s, plan["deck_id"], fmt=plan["format"])
        present = A.combos_present(s, plan["deck_id"], fmt=plan["format"])
    kind, cap = limits.get("game_changers", ("allowed", None))
    if kind == "max_count" and st["gc"] > (cap or 0):
        bad |= {r[0] for r in conn.execute(
            f"SELECT oracle_id FROM card WHERE is_game_changer=1 AND oracle_id IN ({marks})", ids)}
    for rule, pred in (("mass_land_denial", "mass_land_denial"), ("extra_turns", "extra_turn")):
        if limits.get(rule, ("allowed",))[0] == "forbidden" and st[pred]:
            bad |= {r[0] for r in conn.execute(
                f"""SELECT DISTINCT oracle_id FROM card_predicate WHERE predicate=?
                     AND oracle_id IN ({marks})""", (pred, *ids))}
    for k in present:
        floor = K.bracket_floor(k.get("tag"), k.get("n") or 0, k.get("mv"), k.get("produces"))
        strong = k.get("n") == 2 and k.get("tag") in A.STRONG
        if floor > target or (strong and limits.get("two_card_combo", ("allowed",))[0]
                              == "forbidden"):
            bad |= {r[0] for r in conn.execute(
                "SELECT oracle_id FROM combo_card WHERE combo_id=?", (k["id"],))} & set(ids)
    return bad or set(ids)


def bill(conn, cards: list[dict]) -> float:
    """The paper bill of `cards` ([{oracle_id, zone, quantity}]): each copy at
    its card's cheapest printing, main, side and command zone, in the member's
    market (`prices`; `bill_usd` until 2026-12-10). The same sum as `_price`
    (the state's `price`), for a draft that is not in `deck_card` yet; 0.0
    when nothing has a price."""
    qty: dict[str, int] = {}
    for c in cards:
        if c.get("zone") in ("main", "side", "commander") and c.get("quantity"):
            qty[c["oracle_id"]] = qty.get(c["oracle_id"], 0) + int(c["quantity"])
    if not qty:
        return 0.0
    price = _unit_prices(conn, qty)
    return round(sum(q * price.get(o, 0.0) for o, q in qty.items()), 2)


def draft_bracket(conn, deck_id: int, cards: list[dict]) -> tuple[int, list[str]]:
    """`audit.detect_bracket` of the draft holding `cards`, on a scratch copy
    (`measure.scratch_deck`, ~50ms): the bracket the draft would play at."""
    from . import audit as A
    from . import measure as M
    fmt = conn.execute("SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()[0]
    with M.scratch_deck(conn, deck_id, cards) as s:
        st = A.deck_stats(s, deck_id, fmt=fmt)
        return A.detect_bracket(s, st, A.combos_present(s, deck_id, fmt=fmt))


def _merge_batch(pending: dict) -> dict:
    """A turn's proposals as ONE batch: the person keeps or strikes per turn,
    so two `propose` calls in one answer are one thing to judge. Repeated adds
    of a card sum, and the last word on its package and why wins."""
    adds: dict[tuple[str, str], dict] = {}
    for e in pending["add"]:
        k = (e["oracle_id"], e["zone"])
        if k in adds:
            prev = adds[k]
            prev["qty"] += e["qty"]
            for f in ("package", "kind", "why"):
                if e.get(f):
                    prev[f] = e[f]
        else:
            adds[k] = dict(e)
    rms: dict[tuple[str, str], dict] = {}
    for e in pending["remove"]:
        k = (e["oracle_id"], e["zone"])
        if k in rms:
            rms[k]["qty"] += e["qty"]
        else:
            rms[k] = dict(e)
    out = {"add": list(adds.values()), "remove": list(rms.values()),
           "refused": list(pending["refused"])}
    if pending.get("over"):
        out["over"] = dict(pending["over"])
    return out


def _apply_batch(conn, deck_id: int, turn_id: int | None, batch: dict) -> dict | None:
    """Write one checked batch: the cards in and out, each card's note, and
    the `brew_batch` row, pencilled (D11). Returns it as a BrewBatch, or None
    when there was nothing to record.

    ATOMIC since brew-merge E1: nothing in here commits, so the caller's one
    commit lands the whole batch or none of it, and a failure part-way is
    rolled back by `_finish`. Build the rest proposes a whole deck's worth in
    one batch (M2); half a fill is a draft nobody asked for. `over` (M9's
    soft flags) is stored with the cards, for `_record_overs` to read once
    the player keeps it."""
    if not (batch["add"] or batch["remove"] or batch["refused"]):
        return None
    cur = conn.execute(
        "INSERT INTO brew_batch (deck_id, turn_id, at, cards, struck, status) "
        "VALUES (?,?,?,?,?,?)", (deck_id, turn_id, _now(), "{}", "[]", "pencilled"))
    bid = cur.lastrowid
    done_add, done_rm = [], []
    for e in batch["add"]:
        e = dict(e)
        e["was"] = _note(conn, deck_id, e["oracle_id"], e["zone"])
        _put(conn, deck_id, e["oracle_id"], e["zone"], e["qty"])
        _set_note(conn, deck_id, e["oracle_id"], e["zone"], {
            "package": e.get("package"), "kind": e.get("kind"), "why": e.get("why"),
            "batch_id": bid})
        done_add.append(e)
    refused = list(batch["refused"])
    for e in batch["remove"]:
        e = dict(e)
        e["was"] = _note(conn, deck_id, e["oracle_id"], e["zone"])
        e["qty"] = _take(conn, deck_id, e["oracle_id"], e["zone"], e["qty"])
        if not e["qty"]:
            refused.append({"card": e["name"], "reason": "no longer in the draft"})
            continue
        if not _held(conn, deck_id, e["oracle_id"], e["zone"]):
            _set_note(conn, deck_id, e["oracle_id"], e["zone"], None)
        done_rm.append(e)
    stored = {"add": done_add, "remove": done_rm, "refused": refused}
    if batch.get("over"):
        stored["over"] = batch["over"]
    conn.execute("UPDATE brew_batch SET cards=? WHERE id=?", (json.dumps(stored), bid))
    # The `batch` event the chat draws its block from carries each row's
    # price or rarity, as the state's batches do (E2), so a fill's 37 rows
    # arrive costed instead of waiting on the next state read.
    fmt = conn.execute("SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()[0]
    return _costed(conn, fmt, [_batch_out(conn.execute(
        "SELECT * FROM brew_batch WHERE id=?", (bid,)).fetchone())])[0]


def _main_after(conn, plan: dict, pending: dict) -> dict[str, int]:
    """Main-deck copies per card as the draft will stand when this turn ends:
    the deck, a deck being started from, and this turn's proposals."""
    return {c["oracle_id"]: c["quantity"]
            for c in _draft_cards(conn, plan["deck_id"], pending) if c["zone"] == "main"}


def _check_thesis(conn, plan: dict, pending: dict, out: dict, args: dict) -> dict:
    """Check one `thesis` call WITHOUT writing; it is applied at the end of
    the turn like every write.

    Each win con names the cards it rests on, BY NAME, resolved here through
    the paste resolver: a typo comes back now, in the same turn, rather than
    as a win con that silently counts nothing. A named card the draft will
    not hold is allowed -- a thesis can lead the cards -- and said back, so
    the model either proposes it or stops leaning on it.

    `seed_card` is the card the build started from, when the person's
    opening named one (brew-polish item 1: the start is one box now, so the
    engine no longer knows from the form). It is what the three readings of
    a card's job (D14) are readings OF."""
    from . import names as N
    known = {"intent", "win_cons", "colours", "field", "job_model", "notes", "seed_card"}
    bad = sorted(set(args) - known)
    if bad:
        return {"error": f"unknown thesis fields {bad}"}
    fields = {k: v for k, v in args.items() if k not in ("win_cons", "seed_card")}
    idx = N.index(conn) if ("win_cons" in args or args.get("seed_card")) else None
    outside: list[str] = []
    if "win_cons" in args:
        if not isinstance(args["win_cons"], list):
            return {"error": "win_cons is a list of {text, cards}"}
        wins, unknown = [], []
        for w in args["win_cons"]:
            if isinstance(w, str):      # the pre-2026-10-08 shape, still understood
                w = {"text": w, "cards": []}
            if not isinstance(w, dict):
                continue
            oids = []
            for cname in w.get("cards") or []:
                cname = str(cname or "").strip()
                oid = N.resolve_in(idx, cname) if cname else None
                if oid:
                    oids.append(oid)
                elif cname:
                    unknown.append(cname)
            e = _wincon({"text": w.get("text"), "cards": oids})
            if e:
                wins.append(e)
        if unknown:
            return {"error": "no card by that name exists in the corpus: "
                             + ", ".join(unknown) + ". Nothing from this thesis call was "
                             "recorded; send it again with the names fixed."}
        main = _main_after(conn, plan, pending)
        names = _card_names(conn, [o for w in wins for o in w["cards"]])
        outside = [names.get(o, o) for w in wins for o in w["cards"] if main.get(o, 0) <= 0]
        fields["win_cons"] = wins
    if "seed_card" in args:
        cname = str(args.get("seed_card") or "").strip()
        oid = N.resolve_in(idx, cname) if cname else None
        if cname and not oid:
            return {"error": f"seed_card: no card called {cname!r}"}
        fields["seed_card"] = _card_names(conn, [oid])[oid] if oid else None
    out["thesis"].update(fields)
    res: dict = {"ok": True, "note": "the thesis updates when this turn ends"}
    if outside:
        res["not_in_main_deck"] = list(dict.fromkeys(outside))
        res["note"] += (". These win-con cards will not be in the main deck: propose "
                        "them, or the thesis says the deck wins with cards it does not play.")
    return res


def _check_start(conn, plan: dict, out: dict, args: dict) -> dict:
    """`start_from(deck_id)`, checked WITHOUT writing: the person's opening
    said to start from one of their own decks (D6's third way in, read out of
    one box since brew-polish item 1).

    The deck must be the member's -- the connection IS their own file, so an
    id it holds is theirs and another member's id names nothing, the same
    tenancy-by-construction as every deck route. It must not be this draft,
    and the draft must still be empty: this starts a build, it does not merge
    two. Its cards come in KEPT at the end of the turn, as a `list` seed's
    do from the form: they are the person's own list, not a proposal."""
    from . import legality as LG
    try:
        did = int(args.get("deck_id"))
    except (TypeError, ValueError):
        return {"error": "deck_id is the number of one of the player's decks, from my_decks"}
    if did == plan["deck_id"]:
        return {"error": "that is this draft itself"}
    row = conn.execute("SELECT id, name, format FROM deck WHERE id=?", (did,)).fetchone()
    if not row:
        return {"error": f"the player has no deck {did}; my_decks lists theirs"}
    if out["start_from"] is not None:
        return {"error": "this turn already starts from a deck"}
    # D42(b): continue rather than copy. "My Affinity deck, but faster" typed
    # on the Brew page made a second copy of deck 217 beside brew 218, its
    # open build. The model hears about the open one and starts a separate
    # build only when the person asked for one.
    others = [x for x in open_brews(conn, did) if x["deck_id"] != plan["deck_id"]]
    if others and not args.get("separate"):
        o = others[0]
        return {"not_started": True,
                "open_brew": {"name": o["name"], "last_changed": _day(o["updated_at"]),
                              "open_brews_of_this_deck": len(others)},
                "note": f"Not started. The player already has an open brew of "
                        f"{row['name']}: \"{o['name']}\", last changed "
                        f"{_day(o['updated_at'])}. Tell them, and that they can carry "
                        "on with it from Your brews or from the deck's page. Call "
                        "start_from again with separate: true only if they have said "
                        "they want a separate build."}
    if conn.execute("SELECT 1 FROM deck_card WHERE deck_id=? LIMIT 1",
                    (plan["deck_id"],)).fetchone() or out["batch"]["add"]:
        return {"error": "the draft already has cards, so there is nothing to start: "
                         "propose the changes instead"}
    rows = [tuple(r) for r in conn.execute(
        """SELECT oracle_id, zone, quantity FROM deck_card
            WHERE deck_id=? AND zone IN ('main', 'side', 'commander')""", (did,))]
    rows, dropped = _start_rows(plan, rows)
    if not rows:
        return {"error": f"{row['name']} has no main deck or sideboard cards to start from"}
    probs = LG.problems(conn, plan["format"], [
        {"oracle_id": o, "name": "", "quantity": q, "zone": z} for o, z, q in rows])
    out["start_from"] = {"deck_id": did, "name": row["name"], "cards": rows}
    out["batch"]["base"] = rows
    res = {"ok": True, "deck": row["name"], "format": row["format"],
           "main": sum(q for _, z, q in rows if z == "main"),
           "side": sum(q for _, z, q in rows if z == "side"),
           "note": "Its cards come into the draft when this turn ends, KEPT, not "
                   "pencilled: they are the player's own list. Propose changes on "
                   "top of it in this turn if they asked for any."}
    _start_notes(conn, plan, rows, dropped, res,
                 f"{dropped} sideboard cards stay on the deck: more than a best-of-one "
                 f"wishboard holds ({WISHBOARD}). If some are fetched from outside the "
                 "game (Karn, the Great Creator; wishes), propose those into the side.")
    if probs:
        res["not_legal_here"] = [p["detail"] for p in probs][:20]
    return res


def _start_rows(plan: dict, rows: list[tuple]) -> tuple[list[tuple], int]:
    """The (oracle_id, zone, qty) rows a start copies, and the sideboard
    copies it leaves behind. A Commander frame takes the main deck and the
    command zone (brew-merge E1) and has no sideboard to take; a 60-card one
    takes main and side, except that a Bo1 build keeps only a sideboard that
    fits a wishboard (D53) -- a bigger one is a Bo3 board, left on the deck
    for the model to pick wish targets from."""
    side = sum(q for _, z, q in rows if z == "side")
    if frame(plan["format"]) == "commander":
        return [r for r in rows if r[1] in ("main", "commander")], side
    rows = [r for r in rows if r[1] in ("main", "side")]
    dropped = side if plan["bo"] == 1 and side > WISHBOARD else 0
    return [r for r in rows if r[1] == "main" or not dropped], dropped


def _start_notes(conn, plan: dict, rows: list[tuple], dropped: int, res: dict,
                 wish: str) -> None:
    """What a start's result says beyond the counts: the sideboard left out,
    and in a Commander frame the commander it brought (or that it brought
    none, or one that cannot lead)."""
    from . import formats as FM
    if frame(plan["format"]) != "commander":
        if dropped:
            res["side_left_out"] = wish
        return
    if dropped:
        res["side_left_out"] = (f"{dropped} sideboard cards stay on the deck: "
                                f"{FM.get(plan['format']).name} has no sideboard.")
    lead = [o for o, z, _ in rows if z == "commander"]
    res["commander"] = [c["name"] for c in _commanders_of(
        conn, [{"oracle_id": o, "zone": "commander", "quantity": 1} for o in lead])]
    if not lead:
        res["commander_note"] = ("it has no commander: settle one with the player and "
                                 "propose it into the commander zone")
    else:
        probs = FM.commander_problems(conn, plan["format"], [{"oracle_id": o} for o in lead])
        if probs:
            res["commander_note"] = "; ".join(p["detail"] for p in probs)


def _pasted_row(conn, plan: dict, args: dict) -> tuple[dict | None, dict | None]:
    """(the pasted list `args["list"]` names, or None and the error to send)."""
    rows = _list_rows(conn, plan["deck_id"])
    key = str(args.get("list") or "").strip().upper()
    if key not in rows:
        return None, {"error": f"no pasted list {args.get('list')!r} in this build"
                      + (f"; there are: {', '.join(rows)}" if rows else "")}
    return rows[key], None


def _check_start_list(conn, plan: dict, out: dict, args: dict) -> dict:
    """`start_from(list=...)`, checked WITHOUT writing: the player pasted their
    own deck to rebuild (D45). When the turn ends the list is saved to their
    Decks FIRST -- a real original, so Compare, versions and Apply all work as
    they do for a deck imported on the Decks page, the two-hop route brew 218
    took (217 imported 15:53, brewed 15:55) -- and then started from, kept.

    A list that IS one of their decks (D48, 50 of 60) does not make a copy:
    the model hears which deck it matched and asks (D49), the same continue-
    rather-than-copy rule D42 set for `start_from(deck_id)`."""
    from . import legality as LG
    l, err = _pasted_row(conn, plan, args)
    if err:
        return err
    if out["start_from"] is not None:
        return {"error": "this turn already starts from a deck"}
    if l["role"] == "theirs":
        return {"error": f"list {l['label']} is in the player's field as a deck they "
                         "face; ask before treating it as theirs to rebuild"}
    if l["role"] == "mine":
        return {"error": f"list {l['label']} was already saved and started from"}
    if conn.execute("SELECT 1 FROM deck_card WHERE deck_id=? LIMIT 1",
                    (plan["deck_id"],)).fetchone() or out["batch"]["add"]:
        return {"error": "the draft already has cards, so there is nothing to start: "
                         "compare the list with the draft, or propose changes instead"}
    near = same_deck(conn, l["cards"], exclude={plan["deck_id"]})
    if near and near["same"] and not args.get("separate"):
        return {"not_started": True, "same_as": near,
                "note": f"Not started. List {l['label']} is the player's deck "
                        f"\"{near['name']}\" ({near['common']} of {near['size']} main-deck "
                        f"cards in common). Ask whether to carry on with \"{near['name']}\" "
                        f"(start_from deck_id {near['deck_id']}) or to save this list as "
                        "a separate deck (start_from list with separate: true). Do not "
                        "guess."}
    full = [(c["oracle_id"], c["zone"], c["quantity"]) for c in l["cards"]
            if c["zone"] in ("main", "side", "commander")]
    rows, dropped = _start_rows(plan, full)                             # D53, E1
    if not rows:
        return {"error": f"list {l['label']} has no main deck or sideboard cards"}
    wanted = (str(args.get("name") or "").strip() or l["name"] or "Pasted list")
    probs = LG.problems(conn, plan["format"], [
        {"oracle_id": o, "name": "", "quantity": q, "zone": z} for o, z, q in full])
    out["start_from"] = {"deck_id": None, "name": wanted, "cards": rows,
                         "list": l["label"], "list_id": l["id"], "save": full}
    out["batch"]["base"] = rows
    res = {"ok": True, "list": l["label"], "saves_as": wanted,
           "main": sum(q for _, z, q in rows if z == "main"),
           "side": sum(q for _, z, q in rows if z == "side"),
           "note": f"When this turn ends the list is saved to the player's Decks as "
                   f"\"{wanted}\" (renamed if the name is taken), and its cards come "
                   "into the draft KEPT, not pencilled: it is their own list. Propose "
                   "changes on top of it in this turn if they asked for any."}
    if near and not near["same"]:
        res["closest_deck"] = near
    _start_notes(conn, plan, rows, dropped, res,
                 f"{dropped} sideboard cards stay on the saved deck, not in this draft: "
                 f"more than a best-of-one wishboard holds ({WISHBOARD}). If some are "
                 "fetched from outside the game, propose those into the side.")
    if probs:
        res["not_legal_here"] = [p["detail"] for p in probs][:20]
    return res


def _check_field(conn, plan: dict, out: dict, args: dict) -> dict:
    """`add_to_field(list, name)`, checked WITHOUT writing: the pasted list is a
    deck the player faces (D45), filed in THEIR field (D47) when the turn ends,
    dated today. It is one named list, never a share: a field of a handful of
    lists is anecdote by the engine's own floor (MIN_DECKS).

    With no `list`, it is a deck the player NAMES (D54), with the key cards
    that anchor the name if they gave any: "Goblins" means a deck on its own,
    "Jund" does not, and a name only means what the deck holds."""
    if args.get("list") in (None, ""):
        return _check_field_named(conn, plan, out, args)
    l, err = _pasted_row(conn, plan, args)
    if err:
        return err
    if l["role"] == "mine":
        return {"error": f"list {l['label']} was saved as the player's own deck"}
    if l["role"] == "theirs" or any(f["list_id"] == l["id"] for f in out["field"]):
        return {"error": f"list {l['label']} is already in the player's field"}
    if out["start_from"] and out["start_from"].get("list_id") == l["id"]:
        return {"error": f"this turn starts from list {l['label']} as the player's own"}
    name = str(args.get("name") or "").strip() or l["name"]
    if not name:
        return {"error": "name the deck it is, as a player would: \"Goblins\", "
                         "\"Rakdos Midrange\""}
    out["field"].append({"list_id": l["id"], "label": l["label"], "name": name[:80],
                         "note": (str(args.get("note") or "").strip() or None),
                         "cards": l["cards"]})
    return {"ok": True, "name": name[:80],
            "note": "It joins the player's field when this turn ends, dated today, and "
                    "field() lists it under `yours`. It is one named list, not a share "
                    "of the field. Next, work out which of their decks meets it: ask "
                    "which, unless they already said."}


def _check_field_named(conn, plan: dict, out: dict, args: dict) -> dict:
    """`add_to_field(name, cards?)` with no list (D54), checked WITHOUT
    writing. Chris, 2026-10-16: "names are relative to what they contain and
    can change much over time. BUT some do not, like elves, goblins, or weenie
    white." So the name goes in as the player said it, with whatever cards
    they named to pin it down; a second report of the same name is the same
    deck seen again (`mentions`), not a second deck."""
    from . import names as N
    name = " ".join(str(args.get("name") or "").split())[:80]
    if not name:
        return {"error": "name the deck as the player did: \"Goblins\", \"Elves\""}
    raw = args.get("cards") or []
    if isinstance(raw, str):
        raw = [raw]
    idx = N.index(conn)
    keys, unread = [], []
    for c in raw:
        cname = str(c or "").strip()
        oid = N.resolve_in(idx, cname) if cname else None
        if oid:
            keys.append(oid)
        elif cname:
            unread.append(cname)
    if unread:
        return {"error": "no card called " + ", ".join(repr(u) for u in unread)
                         + "; check the names, or file the deck by name alone"}
    keys = list(dict.fromkeys(keys))
    real = _card_names(conn, keys)
    if any(f.get("said") and f["name"].lower() == name.lower() for f in out["field"]):
        return {"error": f"{name} is already being added this turn"}
    out["field"].append({"list_id": None, "label": None, "name": name, "said": True,
                         "note": (str(args.get("note") or "").strip() or None),
                         "cards": [{"oracle_id": o, "name": real[o], "zone": "main",
                                    "quantity": 0} for o in keys]})
    seen = conn.execute(
        """SELECT mentions, seen_at FROM field_deck WHERE format=? AND source='said'
            AND lower(name)=lower(?)""", (plan["format"], name)).fetchone()
    res = {"ok": True, "name": name, "key_cards": [real[o] for o in keys],
           "note": "It goes into the player's field when this turn ends, dated today: "
                   "a deck they named, not a list, so it is never a share. "
                   + ("" if keys else "With no key cards it rests on its name: right for "
                      "a tribe or a colour-and-style name, too loose for a name that "
                      "drifts -- ask for the cards that define it.")}
    if seen:
        res["seen_before"] = {"mentions": seen["mentions"], "last": (seen["seen_at"] or "")[:10]}
    return res


# ------------------------------------------- field edits, proposed (U6)
#
# Chris, 2026-11-05, on two spellings of one deck in his field: could Brew
# rename, merge or delete them? It may PROPOSE: the proposal is a typed turn
# result drawn as a button under the answer, and `/api/field` applies it only
# when the member presses it. Nothing here writes.

FIELD_ACTIONS = ("rename", "merge", "forget")


def _check_field_edit(conn, plan: dict, out: dict, args: dict) -> dict:
    """`propose_field_edit(action, ids, name?)`, checked WITHOUT writing. The
    entries must be the member's own pasted or named decks in this build's
    format -- the ids `field()` lists under `yours` -- and the edit must be
    one the field module would accept."""
    action = str(args.get("action") or "")
    if action not in FIELD_ACTIONS:
        return {"error": "action is rename, merge or forget"}
    raw = args.get("ids") or []
    try:
        ids = [int(i) for i in (raw if isinstance(raw, list) else [raw])]
    except (TypeError, ValueError):
        return {"error": "ids are the numbers field() lists under `yours`"}
    want = 2 if action == "merge" else 1
    if len(ids) != want or len(set(ids)) != want:
        return {"error": f"{action} takes {'two different ids' if want == 2 else 'one id'}"}
    rows = {r["id"]: r for r in conn.execute(
        f"""SELECT id, name, format FROM field_deck WHERE source IN ('said','paste')
             AND id IN ({','.join('?' * len(ids))})""", ids)}
    missing = [i for i in ids if i not in rows or rows[i]["format"] != plan["format"]]
    if missing:
        return {"error": f"no deck {missing[0]} in the player's {plan['format']} field; "
                         "field() lists theirs under `yours`, with ids"}
    name = " ".join(str(args.get("name") or "").split())[:80]
    names = [rows[i]["name"] for i in ids]
    if action == "rename":
        if not name:
            return {"error": "rename needs the new name"}
        if name == names[0]:
            return {"error": f"it is already called {name}"}
    if action == "merge":
        name = name or names[0]
    if action == "forget":
        name = ""
    key = (action, tuple(ids), name.lower())
    if any((e["action"], tuple(e["ids"]), (e["name"] or "").lower()) == key
           for e in out["field_edits"]):
        return {"error": "that edit is already proposed in this turn"}
    out["field_edits"].append({"action": action, "ids": ids, "names": names,
                               "name": name or None, "format": plan["format"]})
    return {"ok": True, "proposed": _edit_text(action, names, name),
            "note": "The player sees this as a button under your answer, and nothing "
                    "changes until they press it. Say what you proposed and why; "
                    "never say it is done."}


def _edit_text(action: str, names: list[str], name: str | None) -> str:
    q = lambda n: f"“{n}”"
    if action == "rename":
        return f"Rename {q(names[0])} to {q(name)}"
    if action == "merge":
        return f"Merge {q(names[0])} and {q(names[1])} as {q(name or names[0])}"
    return f"Forget {q(names[0])}"


def _edits_out(conn, edits: list[dict]) -> list[dict]:
    """FieldEdit[] for the page: the proposal, its words, and `stale` when the
    field no longer holds what it was about -- pressed already, or tidied by
    hand since -- so a reload never offers a button that can only fail."""
    out = []
    for e in edits:
        ids = [int(i) for i in e.get("ids") or []]
        now = {r[0]: r[1] for r in conn.execute(
            f"""SELECT id, name FROM field_deck WHERE source IN ('said','paste')
                 AND id IN ({','.join('?' * len(ids)) or 'NULL'})""", ids)} if ids else {}
        stale = (any(i not in now for i in ids)
                 or any(now[i] != n for i, n in zip(ids, e.get("names") or []) if i in now))
        out.append({"action": e["action"], "ids": ids, "names": e.get("names") or [],
                    "name": e.get("name"), "format": e.get("format"),
                    "text": _edit_text(e["action"], e.get("names") or [""], e.get("name")),
                    "stale": stale})
    return out


# ------------------------------------------- a change claimed is a change made
#
# D30. Brew 218's turn 3 said "I took the Ornithopters" and turn 4 "That's 20
# lands", and neither had made the write: Chris found out from the draft, two
# turns running. A turn that ends with no write and claims one is asked once
# more, inside the same turn, to make it or say plainly that nothing changed;
# if it still writes nothing, its answer is flagged on the page. It costs one
# extra step, and only when it fires.

ENGINE_CHECK = ("ENGINE CHECK: your answer says the draft changed, but this turn made "
                "no propose (or other write) call, so nothing was pencilled. Make the "
                "call now for exactly what you described, or tell the player plainly "
                "that nothing changed yet.")

# Past-tense, first-person claims, not suggestions: "I'd cut", "I would" and
# "if you want" must not match. Read against the real transcripts of brews 216
# and 218 (tests/fixtures/brew_claims.json), which moved three things from the
# plan's first draft of these:
# - `rewrote`: brew 216's turn 4 said "I've rewritten that win con" with no
#   thesis call -- the same false claim, about the thesis instead of cards.
# - a sentence that places the act in the past ("I cut it to 1 earlier",
#   brew 218 turn 8) is about a turn that did write, so it is not a claim.
# - a "+2 Get Lost" line must START a line: "+1 Mendicant power" mid-sentence
#   (turn 10) is a card's text, not a batch.
_CLAIM_VERB = re.compile(
    r"\bI(?:'ve|’ve| have)? (?:added|cut|took|swapped|moved|trimmed|replaced|removed"
    r"|put back|rewrote|rewritten)\b", re.I)
_EARLIER = re.compile(r"\b(?:earlier|last turn|previous(?:ly)?|already|before now"
                      r"|in turn \d+|in batch \d+)\b", re.I)
_CLAIM_HEAD = re.compile(r"^\W*(?:Pencilled|Changes|Done)\W*:", re.I | re.M)
_CLAIM_LINE = re.compile(r"^[ \t]*(?:[-*•][ \t]+)?\**[+−-]\d+\s+[A-Z][a-z]", re.M)
_PENCILLED = re.compile(r"\bpencill?ed\b", re.I)
_NEGATION = re.compile(r"\b(?:not|nothing|never)\b|n[’']t\b", re.I)


def _sentence(text: str, at: int) -> str:
    start = max(text.rfind(c, 0, at) for c in ".!?\n") + 1
    ends = [i for i in (text.find(c, at) for c in ".!?\n") if i >= 0]
    return text[start:min(ends) if ends else len(text)]


def _claims_change(text: str) -> bool:
    """Does an answer say, in the past tense, that it changed the draft?
    "pencilled" counts unless a negation is within the three words before it
    ("Nothing got pencilled", "hasn't been pencilled")."""
    if not text:
        return False
    for m in _PENCILLED.finditer(text):
        before = re.findall(r"\S+", text[:m.start()])[-3:]
        if not any(_NEGATION.search(w) for w in before):
            return True
    if any(not _EARLIER.search(_sentence(text, m.start()))
           for m in _CLAIM_VERB.finditer(text)):
        return True
    return bool(_CLAIM_HEAD.search(text) or _CLAIM_LINE.search(text))


def _wrote(out: dict) -> bool:
    """Did this attempt ask for any write: cards in or out, a thesis change,
    a risk, a checkpoint, a deck to start from? A propose the engine refused
    whole is no write -- nothing was pencilled."""
    b = out["batch"]
    return bool(b["add"] or b["remove"] or out["thesis"] or out["risks"]
                or out["checkpoints"] or out["start_from"] or out.get("field")
                or out.get("field_edits"))


# The field's tools, which a Commander turn is not offered (brew-merge E1):
# 814 player decks cover 617 different commanders, mostly one deck each
# (measured 2026-11-05), so there is nothing there to call a field, and a
# tournament archetype is not a thing a pod's deck has.
FIELD_TOOLS = frozenset({"field", "archetype", "add_to_field", "propose_field_edit"})


def frame_tools(fmt: str) -> list[str]:
    """The tools a turn in this format is offered, in the registry's order
    (the list is part of the provider's cached prefix, so one frame always
    sends the same one). 60-card: all of them, exactly as before the merge."""
    from . import formats as FM
    from . import tools as T
    if FM.get(fmt).has_commander:
        return [n for n in T.TOOLS if n not in FIELD_TOOLS]
    return list(T.TOOLS)


def plan_tools(plan: dict) -> list[str]:
    return frame_tools(plan["format"])


def _attempt(provider, plan: dict, conn) -> Iterator[dict]:
    """ONE provider's run at the whole turn. Yields SSE dicts; RETURNS the
    turn's transcript and the writes it collected, none of them applied.

    Reads run as the model asks. Writes are checked as they are asked for --
    the model hears at once that a card was refused, and why, so it can fix
    it in the same turn -- but nothing is written here, which is the whole
    reason a failure anywhere in this function can be answered by calling it
    again on the next provider.
    """
    from . import measure as M
    from . import tools as T
    from . import turn as TN

    pending = {"add": [], "remove": [], "refused": []}
    # `pending` by reference: `measure` and `manabase` read the draft as this
    # turn leaves it, including a deck `start_from` has not written yet.
    ctx = T.Ctx(conn=conn, deck_id=plan["deck_id"], fmt=plan["format"], bo=plan["bo"],
                pending=pending, identity=plan.get("identity"),
                commander=frame(plan["format"]) == "commander")
    user = {"role": "user", "text": plan["message"]}
    msgs = list(plan["history"]) + [user]
    # Saved as the player wrote it, a marker where each pasted list sat; the
    # model above reads the summaries instead (`turn_setup`, D45).
    new = [{"role": "user", "text": plan.get("said", plan["message"])}]
    out = {"messages": new, "batch": pending, "thesis": {}, "reached": {},
           "start_from": None, "field": [], "field_edits": [], "risks": [],
           "checkpoints": [], "capped": False, "truncated": False}
    measured: dict = {}
    base: dict = {}

    def now_measure():
        """The draft's measure as this turn has it so far, once per state of
        the pencil: a risk records the number the player is overruling, not
        the one the turn found."""
        key = (len(pending["add"]), len(pending["remove"]), bool(pending.get("base")))
        if key not in measured:
            try:
                measured[key] = measure_draft(conn, plan["deck_id"], pending)
            except NotImplementedError:
                measured[key] = None
        return measured[key]

    def baseline() -> tuple[dict | None, dict | None]:
        """(the start or last checkpoint, its measure), read once a turn. In
        the turn that starts from a deck, the start is that deck: its version
        is saved when the turn ends, and brew 218's first turn started from
        217 and proposed on top of it in the same answer."""
        from . import measure as M
        if "v" not in base:
            base["v"] = _baseline(conn, plan["deck_id"])
            if base["v"] is None and pending.get("base") and out["start_from"]:
                base["v"] = {"id": None, "at": _now(), "reason": "start",
                             "label": f"start: {out['start_from']['name']}",
                             "cards": [{"oracle_id": o, "zone": z, "quantity": q}
                                       for o, z, q in pending["base"]]}
            base["m"] = None
            if base["v"]:
                with M.scratch_deck(conn, plan["deck_id"], base["v"]["cards"]) as sc:
                    base["m"] = M.measure(sc, plan["deck_id"])
        return base["v"], base["m"]

    def propose(args: dict) -> dict:
        from . import formats as FM
        from . import mechanics as MX
        before = _draft_cards(conn, plan["deck_id"], pending)
        checked = _check_propose(conn, plan, pending, args)
        pending["add"] += checked["add"]
        pending["remove"] += checked["remove"]
        pending["refused"] += checked["refused"]
        if checked.get("over"):
            pending.setdefault("over", {}).update(checked["over"])
        after = _draft_cards(conn, plan["deck_id"], pending)
        if any(c["zone"] == "commander" for c in before + after):
            follow_identity(after)
        res = {"pencilled": [{"card": e["name"], "qty": e["qty"], "zone": e["zone"],
                              "package": e["package"]} for e in checked["add"]],
               "removed": [{"card": e["name"], "qty": e["qty"], "zone": e["zone"]}
                           for e in checked["remove"]],
               "refused": checked["refused"],
               "note": "These go into the draft when this turn ends, pencilled in: "
                       "the player keeps or strikes them."
                       + (" Replace what was refused in this turn." if checked["refused"]
                          else "")}
        # 6b: what this call did to the counts. Brew 218 said "Three keeps the
        # graveyard tax" over a batch that left two Tormod's Crypt.
        was = {(c["oracle_id"], c["zone"]): c["quantity"] for c in before}
        now = {(c["oracle_id"], c["zone"]): c["quantity"] for c in after}
        touched = list(dict.fromkeys((e["oracle_id"], e["zone"], e["name"])
                                     for e in checked["add"] + checked["remove"]))
        res["after"] = [{"card": n, "zone": z, "before": was.get((o, z), 0),
                         "after": now.get((o, z), 0)} for o, z, n in touched]
        size = lambda held, zone: sum(q for (_, z), q in held.items() if z == zone)
        rules = FM.get(plan["format"])
        if rules.has_commander:
            # "63 of 100", the commander counted: the number the strip shows.
            both = lambda held: size(held, "main") + size(held, "commander")
            res["size"] = {"deck": [both(was), both(now)], "target": rules.deck_size,
                           "commander": [c["name"] for c in _commanders_of(conn, after)]}
            if "identity" in checked:
                res["identity"] = checked["identity"]
            if checked.get("identity_note"):
                res["identity_note"] = checked["identity_note"]
        else:
            res["size"] = {"main": [size(was, "main"), size(now, "main")],
                           "target": rules.deck_size}
            if plan["bo"] == 3:
                res["size"]["side"] = [size(was, "side"), size(now, "side")]
            elif size(was, "side") or size(now, "side"):
                res["size"]["wishboard"] = [size(was, "side"), size(now, "side"), WISHBOARD]
        if plan.get("fill"):
            # E2: how far the fill has got, so a refusal's replacements are
            # counted by the engine, not by the model. `after` keeps only the
            # cards the draft already held: a fill's new cards all go 0 -> 1,
            # and on a 64-row fill those rows were 4.5k of the result's 10.2k
            # characters, re-sent on every later call of the turn.
            res["after"] = [a for a in res["after"] if a["before"]]
            left = max(0, plan["fill"]["size"] - _fill_count(conn, plan["deck_id"], pending))
            res["fill"] = {"slots": plan["fill"]["slots"],
                           "filled": plan["fill"]["slots"] - left, "left": left}
            res["note"] += (f" Build the rest: {left} slot{'s' if left != 1 else ''} still "
                            "empty -- propose them in this turn." if left
                            else " Build the rest: every slot is filled.")
        over = checked.get("over") or {}
        if over:
            res["over"] = over
            said = []
            if "budget" in over:
                money = prices.market(conn).money
                said.append(f"the bill is now {money(over['budget']['bill'], 0)}, over the "
                            f"{money(over['budget']['budget'], 0)} budget")
            if "bracket" in over:
                said.append(f"the draft now plays as bracket {over['bracket']['detected']}, "
                            f"above the target {over['bracket']['target']}"
                            + (f" ({'; '.join(over['bracket']['why'])})"
                               if over["bracket"].get("why") else ""))
            res["note"] += (" OVER THE LIMIT: " + " and ".join(said) + ". It is pencilled "
                            "anyway: say so to the player once, with the number, and what "
                            "would keep it inside. If they keep it, the engine records it.")
        # 6c: the deck's distance from where it started, and any pairing the
        # change leaves unfed (-4 Ornithopter: Retrofitter Foundry's Thopters).
        if checked["add"] or checked["remove"]:
            v, vm = baseline()
            if v:
                d = _drift(conn, plan["deck_id"], after, v)
                res["since_start"] = {
                    "from": d["from"], "changed": _drift_words(d),
                    "moved": _drift_moves(vm, now_measure())}
            res["pairings_lost"] = MX.pairings_lost(conn, _main_of(before), _main_of(after))
        return res

    def follow_identity(cards: list[dict]) -> None:
        """A commander pencilled or started from this turn sets the colours
        `search` keeps to for the rest of it."""
        if frame(plan["format"]) != "commander":
            return
        from . import legality as LG
        zone = [c["oracle_id"] for c in cards if c["zone"] == "commander"]
        ctx.identity = LG.identity_of(conn, zone) if zone else None

    def on_write(name: str, args: dict) -> object:
        """Every write tool, checked and collected -- never written here."""
        if name == "propose":
            return propose(args)
        if name == "thesis":
            return _check_thesis(conn, plan, pending, out, args)
        if name == "start_from":
            res = (_check_start_list(conn, plan, out, args) if args.get("list") not in (None, "")
                   else _check_start(conn, plan, out, args))
            if res.get("ok"):
                follow_identity(_draft_cards(conn, plan["deck_id"], pending))
            return res
        if name == "add_to_field":
            return _check_field(conn, plan, out, args)
        if name == "propose_field_edit":
            return _check_field_edit(conn, plan, out, args)
        if name == "risk":
            if args.get("worse_if") not in ("lower", "higher"):
                return {"error": "worse_if is lower or higher"}
            if not str(args.get("note") or "").strip():
                return {"error": "a risk needs a note"}
            m = now_measure()
            v = _metric(m, args.get("metric"))
            if m is not None and v is None:
                return {"error": f"measure has no number at {args.get('metric')!r}; "
                                 "a metric is a dotted path into it, like sources.U"}
            out["risks"].append(dict(args))
            return {"ok": True, "engine_now": v,
                    "note": "recorded with the engine's number when this turn ends"}
        if name == "checkpoint":
            out["checkpoints"].append(str(args.get("label") or "").strip() or "checkpoint")
            return {"ok": True, "note": "a version is saved when this turn ends"}
        return {"error": f"{name} is applied by the build, not called"}

    def on_read(name: str, args: dict, res) -> None:
        if name == "reach" and isinstance(res, dict) and "error" not in res:
            # Every card reached this turn, by oracle id: the seed card may be
            # named by this same turn's `thesis` call, before or after this
            # lookup, so which line is the engine's reading is settled at the
            # end of the turn (`_finish`).
            oid = _resolve(conn, str(args.get("card") or ""))
            line = _engine_line(res)
            if oid and line:
                out["reached"][oid] = line

    asked: dict = {}

    def recheck(spoken: str) -> str | None:
        """D30: a turn that wrote nothing but says it changed the draft.
        Build the rest (E2) asks its own question instead, ONCE: a fill that
        ends with slots still empty is asked for the rest, the way D30 asks
        for a missing write. Asked once and still short, it ends quietly --
        not flagged as unwritten, since it did write -- and the strip shows
        what is left, with Build the rest still on it."""
        fill = plan.get("fill")
        if fill:
            count = _fill_count(conn, plan["deck_id"], pending)
            left = fill["size"] - count
            if left <= 0 or asked.get("fill"):
                return None
            asked["fill"] = True
            return FILL_CHECK.format(count=count, size=fill["size"], left=left)
        if _wrote(out) or not _claims_change(spoken):
            return None
        return ENGINE_CHECK

    done = yield from TN.run(provider, plan["system"], msgs, ctx, plan_tools(plan),
                             on_write, MAX_STEPS, max_tokens=MAX_STEP_TOKENS,
                             on_read=on_read, recheck=recheck,
                             summarize=lambda n, a: _summary(n, a, conn, plan["format"]),
                             transcript=new)
    out["capped"], out["truncated"] = done.capped, done.truncated
    return out


def _finish(conn, plan: dict, res: dict) -> Iterator[dict]:
    """Apply a finished turn: transcript, a deck started from, batch, thesis,
    risks, checkpoints, in that order -- the starting deck before the batch
    the model proposed on top of it, the batch before the risks so a risk's
    number is the engine's measurement of the draft the person is now looking
    at, and before the checkpoint so the saved version holds it."""
    from . import versions as V
    deck_id = plan["deck_id"]
    at = _now()
    turn_id = None
    # A proposed field edit rides on the answer that proposed it, so the
    # transcript can draw its button after a reload (`_messages`).
    edits = res.get("field_edits") or []
    if edits:
        last = next((m for m in reversed(res["messages"]) if m["role"] == "assistant"), None)
        if last is not None:
            last["field_edits"] = edits
    for m in res["messages"]:
        stored = {k: v for k, v in m.items() if k != "raw"}
        cur = conn.execute("INSERT INTO brew_turn (deck_id, at, role, content) VALUES (?,?,?,?)",
                           (deck_id, at, m["role"], json.dumps(stored, default=str)))
        if turn_id is None and m["role"] == "user":
            turn_id = cur.lastrowid
    conn.commit()

    started = res.get("start_from")
    if started and started.get("list"):
        # D45: the player's own pasted list becomes one of their decks FIRST --
        # the original this build is a brew of -- with its whole sideboard,
        # even when a best-of-one draft leaves a too-big one out (D53).
        # Audited like any import, so it does not sit unmeasured.
        from . import edit as E
        new_id = E.create_deck(conn, E.unique_deck_name(conn, started["name"]),
                               plan["format"])
        merged: dict[tuple[str, str], int] = {}
        for o, z, q in started["save"]:
            merged[(o, z)] = merged.get((o, z), 0) + q
        conn.executemany(
            "INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
            [(new_id, o, z, q) for (o, z), q in merged.items()])
        conn.execute("UPDATE brew_list SET role='mine', deck_ref=? WHERE id=?",
                     (new_id, started["list_id"]))
        conn.commit()
        started["deck_id"] = new_id
        started["name"] = conn.execute("SELECT name FROM deck WHERE id=?",
                                       (new_id,)).fetchone()[0]
        from . import audit as A
        try:
            A.persist(conn, new_id, A.audit(conn, new_id))
        except Exception as e:      # a saved deck must not fail the turn on its audit
            print(f"[brew] audit of pasted deck {new_id} failed: {e}", flush=True)
    if started:
        from . import edit as E
        conn.executemany(
            """INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)
               ON CONFLICT(deck_id, oracle_id, zone) DO UPDATE
               SET quantity = quantity + excluded.quantity""",
            [(deck_id, o, z, q) for o, z, q in started["cards"]])
        b = _brew(conn, deck_id)
        seed = _loads(b["seed"], {}) or {}
        # The name the build was given before anyone knew what it was: brew
        # 218 stayed "Check out my historic azorious…" all session. Renamed
        # by the list-seed convention, and only while it is the placeholder.
        # An UPDATE here, not `edit.rename_deck`, which commits on its own.
        if _still_placeholder(b["name"], seed):
            conn.execute("UPDATE deck SET name=? WHERE id=?",
                         (E.unique_deck_name(conn, f"{started['name']} (brew)",
                                             exclude_id=deck_id), deck_id))
        seed |= {"kind": "list", "deck_id": started["deck_id"], "deck": started["name"]}
        if started.get("list"):
            seed["list"] = started["list"]
        conn.execute("UPDATE brew SET seed=? WHERE deck_id=?", (json.dumps(seed), deck_id))
        # D31: the start version, BEFORE this turn's own batch lands on top.
        V.snapshot(conn, deck_id, "start", f"start: {started['name']}")
        conn.commit()

    for f in res.get("field") or []:
        if f.get("said"):
            # D54: a named deck. The same name again is the same deck seen
            # again -- dated, counted, its key cards added to -- not a second.
            row = conn.execute(
                """SELECT id, cards FROM field_deck WHERE format=? AND source='said'
                    AND lower(name)=lower(?)""", (plan["format"], f["name"])).fetchone()
            if row:
                have = {c["oracle_id"]: c for c in _loads(row["cards"], [])}
                for c in f["cards"]:
                    have.setdefault(c["oracle_id"], c)
                conn.execute(
                    """UPDATE field_deck SET seen_at=?, mentions=mentions+1, cards=?,
                              note=COALESCE(?, note), brew_id=? WHERE id=?""",
                    (at, json.dumps(list(have.values())), f["note"], deck_id, row["id"]))
            else:
                conn.execute(
                    """INSERT INTO field_deck (format, name, seen_at, source, complete,
                                               cards, brew_id, note) VALUES (?,?,?,?,?,?,?,?)""",
                    (plan["format"], f["name"], at, "said", 0, json.dumps(f["cards"]),
                     deck_id, f["note"]))
            continue
        # D47: the member's own field, in their file. Dated by the day it was
        # pasted -- what a ladder looked like THEN, which moves (bo1-field).
        cur = conn.execute(
            """INSERT INTO field_deck (format, name, seen_at, source, complete, cards,
                                       brew_id, note) VALUES (?,?,?,?,?,?,?,?)""",
            (plan["format"], f["name"], at, "paste", 1, json.dumps(f["cards"]),
             deck_id, f["note"]))
        conn.execute("UPDATE brew_list SET role='theirs', field_ref=? WHERE id=?",
                     (cur.lastrowid, f["list_id"]))
    if res.get("field"):
        conn.commit()
        # A deck just named or pasted is a new place for the MTGA log's
        # unplaced opponents to go (D56): "that Goblins deck" said here places
        # the Goblin Warchief match from the log without being asked twice.
        # Never at the turn's expense: the filing above has landed already.
        try:
            from . import arenalog as AL
            AL.rematch(conn)
        except Exception as e:
            print(f"[brew] rematching the MTGA log after a field filing failed: {e}",
                  flush=True)

    # U6: proposed, never applied. The member's press is the yes.
    for e in _edits_out(conn, edits):
        yield {"field_edit": e}

    try:
        batch = _apply_batch(conn, deck_id, turn_id, _merge_batch(res["batch"]))
        conn.commit()
    except Exception:
        conn.rollback()     # the whole batch or none of it (E1)
        raise
    if batch:
        yield {"batch": batch}

    b = _brew(conn, deck_id)
    fields = {k: v for k, v in res["thesis"].items() if k not in ("job_model", "seed_card")}
    seed_card = plan.get("seed_card")
    if res["thesis"].get("seed_card") and not seed_card:
        # Named by the model this turn, out of the person's words: recorded on
        # the seed, so every later turn knows it as the build's card (D14).
        seed_card = res["thesis"]["seed_card"]
        seed = _loads(b["seed"], {}) or {}
        seed["card"] = seed_card
        conn.execute("UPDATE brew SET seed=? WHERE deck_id=?", (json.dumps(seed), deck_id))
    job = {}
    if "job_model" in res["thesis"]:
        job["model"] = res["thesis"]["job_model"]      # never `mine`: that is the person's
    seed_oid = plan.get("seed_oid") or (_resolve(conn, seed_card) if seed_card else None)
    if seed_oid and res["reached"].get(seed_oid):
        job["engine"] = res["reached"][seed_oid]
    if seed_card and seed_card != plan.get("seed_card"):
        job.setdefault("card", seed_card)
    if job:
        fields["job"] = job
    if fields:
        thesis = _merge_thesis(_loads(b["thesis"], {}), fields, card=seed_card)
        conn.execute("UPDATE brew SET thesis=? WHERE deck_id=?", (json.dumps(thesis), deck_id))
        conn.commit()
        yield {"thesis": _thesis_out(thesis, _wincons(conn, deck_id, thesis))}

    if res["risks"]:
        m = _measure(conn, deck_id)
        for r in res["risks"]:
            # The ENGINE's number, measured on the draft as it now stands; the
            # model's own figure only when the engine cannot measure it.
            v = _metric(m, r.get("metric"))
            try:
                claimed = float(r.get("value"))
            except (TypeError, ValueError):
                claimed = None
            value = v if v is not None else claimed
            cur = conn.execute(
                """INSERT INTO brew_risk (deck_id, note, metric, value, worse_if,
                       raised_at, overruled_at) VALUES (?,?,?,?,?,?,?)""",
                (deck_id, str(r.get("note")).strip(), r.get("metric"), value,
                 r.get("worse_if"), at, at))
            conn.commit()
            yield {"risk": _risk_out(conn.execute("SELECT * FROM brew_risk WHERE id=?",
                                                  (cur.lastrowid,)).fetchone(), m)}

    for label in res["checkpoints"]:
        try:
            V.save(conn, deck_id, "checkpoint", label)
        except NotImplementedError:
            pass                    # versions.py is P3b's; until it lands, no snapshot
    conn.execute("UPDATE brew SET updated_at=? WHERE deck_id=?", (_now(), deck_id))
    conn.commit()

    if started or (batch and (batch["add"] or batch["remove"])):
        # The deck page shows persisted findings, and they described a deck
        # that no longer exists the moment a batch landed. 13-108ms on warm
        # caches (2026-10-08; ~2.5s cold before brew-polish 4b kept them
        # warm), against a turn that is tens of seconds of model time.
        from . import audit as A
        try:
            A.persist(conn, deck_id, A.audit(conn, deck_id))
        except Exception as e:      # a turn that landed must not fail on its audit
            print(f"[brew] audit after turn on deck {deck_id} failed: {e}", flush=True)

    if res["truncated"] and plan.get("fill"):
        # A fill's one big propose is the call most likely to hit the limit,
        # and a cut-off call's cards are never run (turn.py): say what to
        # press, not what to type.
        yield {"error": "Build the rest hit the length limit before it finished. "
                        "Anything it proposed before then is pencilled in; press Build "
                        "the rest again for the slots still empty."}
    elif res["truncated"]:
        yield {"error": "That answer hit the length limit and stopped early. Anything "
                        "it proposed before then is pencilled in; say \"go on\" for "
                        "the rest."}
    elif res["capped"]:
        yield {"error": f"This turn stopped after {MAX_STEPS} rounds of lookups "
                        "without finishing its answer. Anything it proposed is "
                        "pencilled in; say \"go on\" and it will pick up from here."}


def turn_events(plan: dict, provider,
                connect: Callable[[], sqlite3.Connection]) -> Iterator[dict]:
    """The tool loop, as SSE dicts. Opens its OWN connection through `connect`
    (it runs on the streaming thread); read tools run as the model asks;
    write tools are collected and applied once, at the end of the turn.

    The whole turn is retried down the provider chain on any failure
    (`advisor.whole_turn`), with `{"stage": "retry", "provider": ...}` when
    the failed attempt had already shown something. Ends with `{"done":
    true}`; a turn that cannot finish on any provider raises, and the route
    turns that into the stream's `error`. Usage lands on `provider.usage`,
    which the route records under `brew`. A Build-the-rest turn (E2) opens
    with `{"stage": "filling", "slots": N}`.
    """
    from . import advisor as AD
    conn = connect()
    try:
        if plan.get("fill"):
            # First, before anything else (5.2): the strip says "filling N
            # slots" from the engine's count, not the page's last state.
            yield {"stage": "filling", "slots": plan["fill"]["slots"]}
        for r in plan.get("reraised") or []:
            yield {"risk": r}
        res = yield from AD.whole_turn(provider, lambda p: _attempt(p, plan, conn))
        yield from _finish(conn, plan, res)
        yield {"done": True}
    finally:
        conn.close()
