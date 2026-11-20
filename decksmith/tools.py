"""What the model can look up, and propose, during a Brew build.

**Why tools at all** (plans/brew.md D10). Ask and the one-shot builder decide
what the model needs BEFORE it reads a word, and put that in the prompt. A Brew
build runs for many turns, and nobody knows on turn one what turn eight will
need: reach for a card named in passing, the field's typical Azorius Control
list, whether 15 blue sources can cast UU on turn 4. So the model asks.

**Read tools** are plain functions over the engine. They never write, which is
what makes a failed turn safe to retry on the next provider in the chain: the
retry re-asks questions, it does not repeat edits. `call()` dispatches them.

**Write tools** (`propose`, `thesis`, `risk`, `checkpoint`, `start_from`) are
only SCHEMAS here. `brew.py` collects them during a turn and applies them at the END of the
turn, after checking, so a turn that fails halfway has written nothing. The
model never writes the deck directly: Chris keeps or strikes what it pencils in
(D11).

**The provider-neutral transcript.** `brew_turn.content` and the `messages`
handed to a provider's tool seam use one shape, and each provider translates:

    {"role": "user", "text": str}
    {"role": "assistant", "text": str,
     "tool_calls": [{"id": str, "name": str, "input": dict}]}
    {"role": "tool", "id": str, "name": str, "result": <JSON-able>}

**The provider seam for tools** (owned by P4, lives in `advisor.py`): an
optional method beside `stream_events`,

    tool_events(system, messages, tools, max_tokens) -> Iterator[dict]

yielding `{"type": "text"|"thinking", "text"}`, `{"type": "tool_call", "id",
"name", "input"}` (once the call's arguments are complete), `{"type":
"truncated"}`, and finally `{"type": "stop", "reason": "end_turn"|"tool_use"|
"max_tokens"}`. `tools` is `anthropic_tools()` or `openai_tools()` as the
provider needs. Reasoning never rides on text, same rule as everywhere else.

Every read tool takes a `Ctx` and keyword arguments matching its schema, and
returns compact JSON-able data. Where a population is involved the result
carries `reliable` (and the population's size), because the engine refuses to
report noise and the model must be able to see when it is being told "too few
decks to say".
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Callable


class ToolError(Exception):
    """A problem the MODEL caused and can fix: an unknown card name, an
    archetype that does not exist in this format. `call()` hands the message
    back as the tool's result so the model can correct itself. Anything else a
    tool raises is a bug and propagates."""


@dataclass
class Ctx:
    """What every tool runs against. `conn` is a member's database with the
    corpus attached (`db.connect(user)`), opened on the thread the tool runs
    on -- the turn's streaming thread, never the request thread (guardrail 10).
    """
    conn: sqlite3.Connection
    deck_id: int          # the Brew draft
    fmt: str              # formats.py key, from deck.format
    bo: int = 3           # 1 or 3 (D8)
    # The turn's own pencil, by reference (brew.py `_attempt`): {add, remove,
    # refused, base?}. `measure`, `manabase` and `compare("draft", ...)` read
    # the draft AS THIS TURN LEAVES IT -- brew 218's `start_from` turn
    # measured an empty draft without it (2026-10-13).
    pending: dict | None = None
    # brew-merge E1. A Commander frame (Commander, Brawl): `reach` answers
    # like-it only, since there is no field to be played in. `identity` is the
    # commander's colour identity as WUBRG letters ("UB", "" for colourless)
    # once there is a commander, else None: `search` keeps to it, because a
    # card outside it is one the engine would refuse in `propose` anyway.
    identity: str | None = None
    commander: bool = False


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    params: dict          # JSON schema for the arguments, type "object"
    writes: bool = False
    fn: Callable[..., Any] | None = None


def _obj(props: dict, required: tuple[str, ...] = ()) -> dict:
    return {"type": "object", "properties": props, "required": list(required),
            "additionalProperties": False}


_STR = {"type": "string"}
_INT = {"type": "integer"}
_STRS = {"type": "array", "items": {"type": "string"}}
_REF = {"type": "string",
        "description": "\"draft\" (this build), \"deck:<id>\", \"version:<id>\", "
                       "\"list:<label>\" (a list pasted into this build) or "
                       "\"field:<id>\" (a deck in the player's own field)"}

# The role vocabulary of the annotations (card_predicate), as of 2026-10-08.
# Written out because the model has no other way to learn it; an unknown role
# comes back as a ToolError listing the real ones.
_ROLES = ("card_advantage, removal_spot, removal_flexible, removal_mass, "
          "counterspell, neutralise, protection, recursion, ramp, fixing, tutor, "
          "token_maker, lifegain, evasion_grant, sac_outlet, stax, anthem, "
          "graveyard_hate, theft")


def _as_list(x) -> list[str] | None:
    """A list argument the model may have sent as one string: `"artifact,
    creature"` becomes `["artifact", "creature"]`, a list keeps its non-empty
    stripped items, None and "" stay None. Brew 218 sent `types="Artifact"`,
    and a string iterated as a list is one `LIKE` per LETTER -- the filter
    matched nearly every card and said nothing about it (2026-10-13)."""
    if x is None:
        return None
    items = x.split(",") if isinstance(x, str) else [str(i) for i in x]
    out = [i.strip() for i in items if str(i).strip()]
    return out or None


# --------------------------------------------------------------- read tools
#
# Thin wires into the engine modules, so this file has no owner during the
# parallel build: reach.py (P3a), measure.py, manabase.py, compare.py (P3b).
# Each docstring is the return-shape contract for the function it calls.

def card(ctx: Ctx, name: str) -> dict:
    """One card, resolved through the same name index as every decklist.
    {name, oracle_id, mana_cost, mana_value, type_line, text (faces filled in),
     roles: [str], mechanics: {read: bool, wants: [..], gives: [..],
     hostile: [..]}, stats: [{face, power?, toughness?, loyalty?, defense?}]
     (one per face with a body; [] for none), legal: str (status in ctx.fmt),
     rarity, price, arena: bool,
     printed: {set, set_name, date} (first printing), newer_than_you: bool,
     and in Historic and Brawl on_arena: {set, set_name, date} | None and
     rebalance: str}
    `mechanics.read` False means the engine has not read this card: the model
    must work from `text` and say so. `newer_than_you` compares the printing
    that made the card playable here with `advisor.CHAT_CUTOFF`."""
    from . import reach as _m
    return _m.card_info(ctx.conn, ctx.fmt, name)


def search(ctx: Ctx, colours: str, roles: list[str] | None = None,
           gives: list[str] | None = None, wants: list[str] | None = None,
           mv_min: int | None = None, mv_max: int | None = None,
           types: list[str] | None = None, text: str | None = None,
           set: str | None = None, since: str | None = None,
           limit: int = 20) -> dict:
    """Capability search: cards legal in ctx.fmt and obtainable there (Arena-
    only cards count in Historic), inside `colours`, matching every filter
    given. Ordered by how much the format plays them, with unplayed cards kept
    (they are the point: D14). `set` is a set code (any printing in it; the
    set's own new cards first), `since` a date (first printed here on or
    after it). {cards: [{name, mana_cost, roles, why, set, printed}], shown,
    total, note}: `note` says so when fewer were shown than matched.
    A list filter sent as one string is read as a comma-separated list."""
    from . import reach as _m
    note = None
    if ctx.identity is not None:
        # Commander: the colours asked for, inside the commander's identity.
        # Asked for none of them ("R" in a UB deck), it searches colourless,
        # which every identity allows, and says why.
        # `frozenset`, not `set`: this function's `set` argument (a set code)
        # shadows the builtin.
        asked = _m._parse_colours(colours)
        outside = asked - frozenset(ctx.identity)
        keep = "".join(c for c in "WUBRG" if c in asked and c in ctx.identity)
        if outside:
            note = (f"kept to the commander's colour identity "
                    f"({ctx.identity or 'colourless'}): "
                    + "".join(c for c in "WUBRG" if c in outside) + " is outside it")
        colours = keep or "C"
    out = _m.search(ctx.conn, ctx.fmt, colours, roles=_as_list(roles),
                    gives=_as_list(gives), wants=_as_list(wants),
                    mv_min=mv_min, mv_max=mv_max, types=_as_list(types), text=text,
                    set_code=set, since=since, limit=limit)
    if note and isinstance(out, dict):
        out["identity_note"] = note
    return out


def reach(ctx: Ctx, card: str) -> dict:
    """The engine's reading of a card's job, and where it can live (D14).
    {card, cost, pips, like_it: [{name, roles}], played_by: [{archetype, share,
     per_deck, castable: p(on time), sources_median}], open: [{colours, why}],
     reliable, population}"""
    from . import reach as _m
    out = _m.reach(ctx.conn, ctx.fmt, card)
    if ctx.commander and isinstance(out, dict):
        # brew-merge E1: a pod has no field. `like_it` is the job reading and
        # stands; who plays it, and where nobody does, describe a tournament
        # field Commander does not have (814 player decks, 617 commanders).
        out["played_by"], out["open"] = [], []
        out["notes"] = [n for n in out.get("notes") or [] if "field" not in n] + [
            "Commander has no field to be played in: this is the job reading "
            "only (cards like it). EDHREC rank is how often decks play a card."]
    return out


def field(ctx: Ctx) -> dict:
    """The format's field: {archetypes: [{name, share, decks}], decks, since,
    until, source, reliable}. Historic's comes from magic.gg and is dated.

    Plus `yours` (plans/brew-import.md D47): the decks the player says they
    face, from their own file -- named lists, newest first, never shares."""
    from . import brew as _b
    from . import reach as _m
    out = _m.field(ctx.conn, ctx.fmt)
    yours = _b.field_lists(ctx.conn, ctx.fmt)
    if yours:
        out["yours"] = yours
        out["yours_note"] = ("Decks the player has met and added, dated: their field, "
                             "which for best-of-one is the only field there is. Named "
                             "lists, not shares. Compare one as \"field:<id>\". Entries "
                             "sharing a name are BUILDS of that deck: the same plan with "
                             "different cards (`build` says which). Treat them as one deck "
                             "that comes in versions, not as one deck seen twice.")
        # U6: two entries that may be one deck under two names. A question to
        # put to the player, never a merge: propose_field_edit, and they press.
        from . import field as _f
        pairs = _f.likely_same(ctx.conn, ctx.fmt)
        if pairs:
            out["likely_same"] = pairs
    return out


def pasted_list(ctx: Ctx, label: str) -> dict:
    """One decklist pasted into this build (D45/D46): {label, name, main, side,
    unresolved, where, cards: [{card, qty, zone}], closest_deck}."""
    from . import brew as _b
    return _b.pasted(ctx.conn, ctx.deck_id, label)


def archetype(ctx: Ctx, name: str) -> dict:
    """One archetype's typical list: {name, decks, cards: [{name, play_rate,
    avg_copies, zone}], reliable}."""
    from . import reach as _m
    return _m.archetype(ctx.conn, ctx.fmt, name)


def measure(ctx: Ctx) -> dict:
    """The current draft, measured. Top-level keys are a CONTRACT, because
    `brew_risk.metric` stores dotted paths into this result (D13):
    {size: {main, side, target}, curve: {buckets, avg}, sources: {W,U,B,R,G},
     castability: [{card, pips, p}], roles: {<role>: {n, band: [lo, hi]|null}},
     themes: [..], wildcards: {mythic, rare, uncommon, common},
     wincons: {cards, copies, p_by_turn: {"4", "6", "8"}} | null,
     pairings: [{subject, wanted_by, fed_by, wants, fed}],
     findings: [{code, severity, claim}], population, reliable,
     bracket, bill}   (Commander only: the detected bracket, the $ bill)
    `wincons` is the thesis's win conditions and the cards filed as one,
    counted once (brew.wincon_numbers); null for a deck that is not a brew.
    Mid-turn it measures the draft with this turn's pencilled cards in, and
    says so in `this_turn` (brew.measure_draft)."""
    from . import brew as _b
    return _b.measure_draft(ctx.conn, ctx.deck_id, ctx.pending)


def manabase(ctx: Ctx, lands: int | None = None) -> dict:
    """The land base the draft's own spells ask for (maths, not judgment):
    {lands, sources: {colour: need}, candidates: [{name, produces, play_rate}],
     note}. `lands` overrides the computed count ("what if 24?"). Mid-turn
    it reads the draft with this turn's pencilled cards in (`this_turn`)."""
    from . import brew as _b
    from . import manabase as _m
    if not _b._has_pending(ctx.pending):
        return _m.manabase(ctx.conn, ctx.deck_id, lands=lands)
    from . import measure as M
    with M.scratch_deck(ctx.conn, ctx.deck_id,
                        _b._draft_cards(ctx.conn, ctx.deck_id, ctx.pending),
                        _b._draft_notes(ctx.pending)) as s:
        out = _m.manabase(s, ctx.deck_id, lands=lands)
    return {**out, "this_turn": _b.THIS_TURN} if isinstance(out, dict) else out


def my_decks(ctx: Ctx) -> dict:
    """The member's library (D23): {decks: [{id, name, format, archetype,
    cards, updated_at, brew: bool}]}."""
    from . import measure as _m
    return _m.my_decks(ctx.conn)


def deck(ctx: Ctx, id: int) -> dict:
    """One of the member's decks: its list and `measure`-shaped numbers."""
    from . import measure as _m
    return _m.deck(ctx.conn, id)


def compare(ctx: Ctx, a: str, b: str) -> dict:
    """D26's diff, through `compare.compare`. "draft" is this build as the
    turn leaves it, pencilled cards included."""
    from . import compare as _m
    return _m.compare(ctx.conn, a, b, draft=ctx.deck_id, pending=ctx.pending)


TOOLS: dict[str, Tool] = {t.name: t for t in (
    Tool("card", "Look up one card by exact name: rules text, cost, power/"
         "toughness/loyalty (`stats`, per face), roles, what "
         "it wants and gives, legality here, rarity, and its history: the set "
         "and date it was first printed (and first on Arena), whether that is "
         "newer than your knowledge, and whether an Arena rebalance of it ever "
         "existed. Use it before arguing for a card you are unsure of, for ANY "
         "card printed after your training, and for anything about a card's "
         "history.",
         _obj({"name": _STR}, ("name",)), fn=card),
    Tool("search", "Find real cards by what they DO. colours is the colours "
         "allowed, e.g. \"UW\". roles: " + _ROLES + ". gives/wants: a mechanic "
         "(graveyard, death, sacrifice, lifegain, landfall, spellcast, tokens, "
         "counters, etb, discard, attack, draw) or a card type/subtype "
         "(artifact, Equipment, Wizard). set: a set code (\"fra\") to find that "
         "set's cards, its new ones first; since: a date (\"2026-07-01\") for "
         "cards first printed on or after it. Unplayed cards are included on "
         "purpose. `shown` of `total` came back: at most 40 per search, so "
         "narrow it to see the rest.",
         _obj({"colours": _STR, "roles": _STRS, "gives": _STRS, "wants": _STRS,
               "mv_min": _INT, "mv_max": _INT, "types": _STRS, "text": _STR,
               "set": _STR, "since": _STR, "limit": _INT}, ("colours",)),
         fn=search),
    Tool("reach", "Where a card can live: cards like it and the decks that play "
         "them, whether each deck's mana can cast it on time, and colour "
         "combinations that could play it but nobody does.",
         _obj({"card": _STR}, ("card",)), fn=reach),
    Tool("field", "This format's field: archetypes and their shares, with dates "
         "and whether there are enough decks to trust.", _obj({}), fn=field),
    Tool("archetype", "One archetype's typical list, with how often each card "
         "is played.", _obj({"name": _STR}, ("name",)), fn=archetype),
    Tool("measure", "Measure the current draft: size, curve, colour sources, "
         "castability, roles against the archetype's range, themes, wildcard "
         "cost, findings.", _obj({}), fn=measure),
    Tool("manabase", "The land base this draft's spells need: land count, "
         "sources per colour, and legal lands ranked by play. Use it; do not "
         "guess a mana base.", _obj({"lands": _INT}), fn=manabase),
    Tool("my_decks", "The person's own decks, all formats.", _obj({}), fn=my_decks),
    Tool("deck", "One of the person's decks: its list and measurements.",
         _obj({"id": _INT}, ("id",)), fn=deck),
    Tool("compare", "Compare two decks or versions: cards in and out, and how "
         "every measurement moved.", _obj({"a": _REF, "b": _REF}, ("a", "b")),
         fn=compare),
    Tool("pasted_list", "A decklist the player pasted into this build, already "
         "read by the engine: its cards, any names it could not read, where it "
         "stands (saved as theirs, in their field, or not placed), and the "
         "player's deck closest to it -- `same` means it IS that deck.",
         _obj({"label": _STR}, ("label",)), fn=pasted_list),

    # ----------------------------------------------------------- write tools
    # Applied by brew.py at the end of the turn. See the module docstring.
    Tool("propose", "Pencil cards into the draft (and out of it). Every card "
         "needs a package, a kind and a one-line why. The person keeps or "
         "strikes them; do not ask permission card by card. Zone `side` is a "
         "60-card deck's sideboard; `commander` is a Commander deck's "
         "command zone.",
         _obj({"add": {"type": "array", "items": _obj({
                   "card": _STR, "qty": _INT,
                   "zone": {"type": "string", "enum": ["main", "side", "commander"]},
                   "package": _STR,
                   "kind": {"type": "string", "enum": [
                       "wincon", "engine", "interaction", "cardflow", "mana",
                       "other"]},
                   "why": _STR}, ("card", "qty", "zone", "package", "kind", "why"))},
               "remove": {"type": "array", "items": _obj({
                   "card": _STR, "qty": _INT,
                   "zone": {"type": "string", "enum": ["main", "side", "commander"]},
                   "why": _STR}, ("card", "qty", "zone", "why"))}}),
         writes=True),
    Tool("thesis", "Update the deck's thesis: what it is trying to do and how "
         "it wins. Only the fields given change; win_cons is replaced whole. "
         "Each win con names the cards it rests on, by exact name, so the "
         "engine can count them and notice when one leaves the deck. "
         "job_model is YOUR reading of the seed card's job; the person's own "
         "reading is theirs to write. seed_card: when the player's opening "
         "names one card to build around, its exact name, once.",
         _obj({"intent": _STR,
               "win_cons": {"type": "array", "items": _obj(
                   {"text": _STR, "cards": _STRS}, ("text", "cards"))},
               "colours": _STR, "field": _STR, "job_model": _STR, "notes": _STR,
               "seed_card": _STR}),
         writes=True),
    Tool("risk", "Record a concern the person overruled, with the measurement "
         "behind it: metric is a dotted path into measure (e.g. \"sources.U\"), "
         "value its number now, worse_if lower|higher. It will be raised again "
         "only if that number gets worse.",
         _obj({"note": _STR, "metric": _STR, "value": {"type": "number"},
               "worse_if": {"type": "string", "enum": ["lower", "higher"]}},
              ("note", "metric", "value", "worse_if")), writes=True),
    Tool("checkpoint", "Mark a natural decision point and save a version of "
         "the deck. Call it when something is settled, not on a schedule.",
         _obj({"label": _STR}, ("label",)), writes=True),
    Tool("start_from", "Start this build from one of the person's own decks: "
         "its cards come into the empty draft, kept rather than pencilled. "
         "Only when their opening says to start from a deck of theirs; find "
         "its id with my_decks, and if more than one deck could be meant, ask "
         "which instead of guessing. If the person already has an open brew "
         "of that deck it does not start, and says so; separate: true starts "
         "anyway, only once they have said they want a separate build. "
         "Give `list` (a pasted list's label) instead of deck_id when they "
         "pasted their own deck to rebuild: it is saved to their decks first "
         "(as `name`, else the list's own name), then started from. If that "
         "list IS one of their decks it does not start, and says which; "
         "separate: true saves it anyway, only once they have said so.",
         _obj({"deck_id": _INT, "list": _STR, "name": _STR,
               "separate": {"type": "boolean"}}),
         writes=True),
    Tool("add_to_field", "File a deck the player faces in their own field, "
         "dated today. With `list`, a list they pasted. Without one, a deck they "
         "NAMED: `name` as they said it, and `cards`, the key cards that define "
         "it. A tribe or a colour-and-style name (Elves, Goblins, white weenie) "
         "stands on its own; a name that drifts (Jund, Grixis reanimator) needs "
         "its key cards -- ask for them rather than guess. Naming one again "
         "counts it as seen again. Only for decks they meet, not their own.",
         _obj({"list": _STR, "name": _STR, "cards": _STRS, "note": _STR}, ("name",)),
         writes=True),
    Tool("propose_field_edit", "Propose tidying the player's own field: rename "
         "one deck, merge two that are one deck under two names, or forget one. "
         "`ids` are the numbers field() lists under `yours`; `name` is the new "
         "name (rename) or the name to keep (merge). It is only a PROPOSAL: the "
         "player sees a button and nothing changes unless they press it.",
         _obj({"action": {"type": "string", "enum": ["rename", "merge", "forget"]},
               "ids": {"type": "array", "items": _INT}, "name": _STR},
              ("action", "ids")),
         writes=True),
)}


def call(ctx: Ctx, name: str, args: dict) -> Any:
    """Run one READ tool. A ToolError, a write tool or an unknown name comes
    back as {"error": ...} for the model to read; it is not an exception,
    because the model asked for something it can ask for differently."""
    t = TOOLS.get(name)
    if t is None:
        return {"error": f"no tool called {name!r}"}
    if t.writes or t.fn is None:
        return {"error": f"{name} is applied by the build, not called"}
    args = args or {}
    # Checked against the schema rather than by catching TypeError, which
    # would also swallow a real bug inside the tool and blame the model.
    known = set(t.params["properties"])
    extra = sorted(set(args) - known)
    missing = sorted(set(t.params["required"]) - set(args))
    if extra or missing:
        return {"error": f"bad arguments for {name}: "
                + "; ".join(([f"unknown {extra}"] if extra else [])
                            + ([f"missing {missing}"] if missing else []))}
    try:
        return t.fn(ctx, **args)
    except ToolError as e:
        return {"error": str(e)}


def anthropic_tools(only: list[Tool] | None = None) -> list[dict]:
    """The registry in the Anthropic Messages API's `tools` shape. `only` is
    the tools one conversation is offered (`turn.offered`): a Commander turn
    is not offered the field tools, and Ask is offered no write tool."""
    return [{"name": t.name, "description": t.description,
             "input_schema": t.params}
            for t in (TOOLS.values() if only is None else only)]


def openai_tools(only: list[Tool] | None = None) -> list[dict]:
    """The registry in the OpenAI chat-completions `tools` shape, which all
    nine OPENAI_COMPAT providers speak. `only` as `anthropic_tools`."""
    return [{"type": "function", "function": {
        "name": t.name, "description": t.description, "parameters": t.params}}
        for t in (TOOLS.values() if only is None else only)]
