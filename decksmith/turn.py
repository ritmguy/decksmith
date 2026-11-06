"""One tool loop for every conversation the engine has with a model.

plans/brew-merge.md, "one engine". Until 2026-11-05 the loop lived inside
`brew._attempt`: Brew was the only conversation that could look things up, so
its loop knew Brew's write tools, Brew's re-ask, Brew's summaries. Ask now runs
on the same lookups (M4), and a second copy of a loop whose every line was
paid for by a live bug -- the "\\n\\n" between steps (brew 216), the cap at 20
calls (brew 216's turn 2 answered on its 12th), the cut-off call whose tool
inputs must not run -- would be a second thing to disagree with the first.

So this file is the loop and nothing else. It knows:

- how to stream one model call through the provider's `tool_events` seam
  (`tools.py`'s docstring has the event shapes) and frame it as SSE dicts:
  `{"delta"}`, `{"thinking"}`, `{"tool", "summary"}`;
- how to answer a READ tool, through `tools.call` against a `tools.Ctx`;
- which tools this conversation was OFFERED, and that a call to any other is
  an answer for the model, not a crash;
- the three ways a turn stops early: a refusal (raised, so the provider chain
  can try the next provider), a call cut off at `max_tokens` (its tool inputs
  are never run), and the step cap.

It knows nothing about decks, batches or frames. Everything a caller owns
comes in as a hook:

- `on_write(name, args)` answers every offered tool that is not a plain read
  -- Brew's `propose`, `thesis`, `risk`...; Ask's `handoff`. It CHECKS and
  collects; the caller writes once the loop has returned, which is what makes
  a failure anywhere in here safe to answer by running the whole turn again
  on the next provider (`advisor.whole_turn`, brew.md D10). It may answer a
  `Reply` to stream events after the result (Ask's `{"handoff": ...}`).
- `on_read(name, args, result)` observes a read's result (Brew keeps the
  engine's reading of the seed card from `reach`).
- `recheck(spoken)` is asked when the model ends its turn without a tool
  call. A string back is sent once more, inside the same turn, as the
  player's side of the conversation and recorded as an `engine` row (Brew's
  D30 ENGINE_CHECK); if the model then ends again and `recheck` still answers,
  the last answer is marked `unwritten`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Generator, Iterable

from . import tools as T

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


@dataclass
class Reply:
    """What a hook may answer instead of a bare result: `result` is what the
    model reads as the tool's answer, and `events` are SSE dicts streamed
    right after it. A typed event, never text on `delta` -- reasoning or a
    proposal riding on `delta` would be concatenated into the answer."""
    result: object
    events: list[dict] = field(default_factory=list)


@dataclass
class Outcome:
    """What `run` RETURNS (the generator's StopIteration value).

    `transcript` is every row this turn added, in the provider-neutral shape
    `tools.py` documents, plus `engine` rows for a recheck -- the caller's own
    rows first if it passed a `transcript` list in. `messages` is what the
    model saw on its last call. `capped`: the step cap ended the turn.
    `truncated`: a call hit `max_tokens`, and its tool calls were not run.
    `unwritten`: `recheck` still objected after its one re-ask; the last
    assistant row carries `"unwritten": True` too."""
    transcript: list[dict]
    messages: list[dict]
    capped: bool = False
    truncated: bool = False
    unwritten: bool = False


def offered(names: Iterable[str | T.Tool]) -> list[T.Tool]:
    """The tools a conversation is offered, in the order given. A name is a
    tool of the registry (`tools.TOOLS`); a `Tool` object is offered with its
    own schema, so a caller can add one the registry does not hold (Ask's
    `handoff`) without the registry offering it everywhere. Order is kept
    because the tool list sits inside the provider's cached prefix: the same
    frame must send the same bytes every turn."""
    out: list[T.Tool] = []
    for n in names:
        t = n if isinstance(n, T.Tool) else T.TOOLS.get(n)
        if t is None:
            raise ValueError(f"no tool called {n!r}")
        if all(t.name != o.name for o in out):
            out.append(t)
    return out


def schemas(provider, tools: list[T.Tool]) -> list[dict]:
    """`tools` in the shape THIS provider reads. A `FallbackProvider` is never
    asked: the whole-turn retry hands the loop one concrete provider at a time,
    and each one names its own dialect (as `advisor.tool_schemas`)."""
    if getattr(provider, "tool_dialect", "anthropic") == "openai":
        return T.openai_tools(tools)
    return T.anthropic_tools(tools)


def run(provider, system: list[dict], messages: list[dict], ctx: T.Ctx,
        tools: Iterable[str | T.Tool],
        on_write: Callable[[str, dict], object] | None = None,
        max_steps: int = MAX_STEPS, *,
        max_tokens: int = MAX_STEP_TOKENS,
        on_read: Callable[[str, dict, object], None] | None = None,
        recheck: Callable[[str], str | None] | None = None,
        summarize: Callable[[str, dict], str] | None = None,
        transcript: list[dict] | None = None,
        ) -> Generator[dict, None, Outcome]:
    """ONE provider's run at a whole turn. Yields SSE dicts; RETURNS an
    `Outcome`. Use it with `yield from`:

        out = yield from turn.run(provider, system, history + [user], ctx,
                                  ["card", "search"], on_write=check)

    `messages` is the conversation the model reads, ending on the person's
    message; it is copied, never changed. `transcript`, when given, is the
    caller's own list (Brew starts it with the person's words as saved) and is
    appended to in place. Every read the loop answers runs on `ctx.conn`, on
    the thread this generator runs on -- the caller pins it (`web/app.py`
    `_pinned`), because SQLite connections do not cross threads.

    Nothing here writes. A provider failure propagates, so `whole_turn` can
    run the turn again on the next provider; a refusal raises for the same
    reason: not an answer, and the next provider in the chain may give one.
    """
    fn = getattr(provider, "tool_events", None)
    if fn is None:
        raise RuntimeError("this provider cannot look things up")
    offer = offered(tools)
    names = {t.name for t in offer}
    sent = schemas(provider, offer)
    msgs = list(messages)
    new = transcript if transcript is not None else []
    out = Outcome(transcript=new, messages=msgs)
    say = summarize or (lambda name, args: summary(name, args, ctx.conn, ctx.fmt))

    def answer(call: dict) -> object:
        name, args = call["name"], call.get("input") or {}
        if call.get("error"):
            return {"error": call["error"]}
        if name not in names:
            # The model was never shown this tool, so a call to it is a guess
            # from memory -- `field` in a Commander turn, which has none.
            return {"error": f"there is no {name!r} tool in this conversation"}
        t = next(o for o in offer if o.name == name)
        if t.writes or t.fn is None:
            if on_write is None:
                return {"error": f"{name} cannot be used here"}
            return on_write(name, args)
        try:
            res = T.call(ctx, name, args)
        except NotImplementedError:
            # A lookup whose engine module is still a stub is something the
            # model can work around; a turn that dies on it is not.
            return {"error": f"{name} is not available yet"}
        if on_read is not None:
            on_read(name, args, res)
        return res

    spoke = False                   # any text yet, in any step of this turn
    reasked = False                 # the recheck has been sent this attempt
    for _ in range(max_steps):
        text, calls, reason, raw = [], [], "end_turn", None
        for ev in fn(system, msgs, sent, max_tokens):
            kind = ev.get("type")
            if kind == "text":
                if not text and spoke:
                    # Text resuming after lookups is a new paragraph. The
                    # stored transcript joins steps with a blank line
                    # (`brew._messages`); the live stream ran them together
                    # -- "...can actually live.**Where it lives" on the first
                    # live turn, 2026-10-08 -- so the page read differently
                    # before and after a reload.
                    yield {"delta": "\n\n"}
                spoke = True
                text.append(ev["text"])
                yield {"delta": ev["text"]}
            elif kind == "thinking":
                # Never on `delta`: the page appends deltas into the answer.
                yield {"thinking": ev["text"]}
            elif kind == "tool_call":
                args = ev.get("input") or {}
                call = {"id": ev["id"], "name": ev["name"], "input": args,
                        "summary": say(ev["name"], args)}
                if ev.get("error"):
                    call["error"] = ev["error"]
                calls.append(call)
                yield {"tool": call["name"], "summary": call["summary"]}
            elif kind == "truncated":
                out.truncated = True
            elif kind == "stop":
                reason, raw = ev.get("reason") or "end_turn", ev.get("raw")
        said = {"role": "assistant", "text": "".join(text), "tool_calls": calls}
        if raw:
            said["raw"] = raw
        msgs.append(said)
        new.append(said)
        if reason == "refusal":
            raise RuntimeError("the model declined to answer")
        if reason == "max_tokens" or out.truncated:
            out.truncated = True
            return out              # a cut-off call's tool inputs are not run
        if reason != "tool_use" or not calls:
            spoken = "\n\n".join(m.get("text") or "" for m in new
                                 if m["role"] == "assistant")
            nudge = recheck(spoken) if recheck is not None else None
            if not nudge:
                return out
            if reasked:
                said["unwritten"] = True
                out.unwritten = True
                return out
            # Once, inside this turn. The model reads it as the player's side
            # of the conversation (neither provider renders a system turn
            # mid-transcript); it is stored as `engine`, which starts no turn
            # and never shows as something the player said.
            reasked = True
            msgs.append({"role": "user", "text": nudge})
            new.append({"role": "engine", "text": nudge})
            continue
        for call in calls:
            res = answer(call)
            events: list[dict] = []
            if isinstance(res, Reply):
                res, events = res.result, list(res.events)
            row = {"role": "tool", "id": call["id"], "name": call["name"], "result": res}
            msgs.append(row)
            new.append(row)
            yield from events
    out.capped = True
    return out


def summary(name: str, args: dict, conn=None, fmt: str = "") -> str:
    """One line a person can read for a lookup: "looking up reach for The
    Theorist, Jace Beleren", never `{"card": "..."}`. Every tool of the
    registry has its own words; anything else is "using <name>"."""
    a = args if isinstance(args, dict) else {}

    def ref(r) -> str:
        r = str(r or "")
        if r == "draft":
            return "this draft"
        kind, _, n = r.partition(":")
        if kind == "deck" and n.isdigit() and conn is not None:
            row = conn.execute("SELECT name FROM deck WHERE id=?", (int(n),)).fetchone()
            return row[0] if row else f"deck {n}"
        if kind == "list":
            return f"pasted list {n.upper()}"
        if kind == "field" and n.isdigit() and conn is not None:
            row = conn.execute("SELECT name FROM field_deck WHERE id=?", (int(n),)).fetchone()
            return f"{row[0]} from your field" if row else f"field deck {n}"
        return f"version {n}" if kind == "version" else r

    if name == "card":
        s = f"looking up {a.get('name') or 'a card'}"
    elif name == "search":
        def listed(v) -> str:
            try:
                return ", ".join(T._as_list(v) or [])
            except TypeError:       # a number where a list goes: no words, no crash
                return ""
        what = "; ".join(x for x in (
            *(listed(a.get(k)) for k in ("roles", "gives", "wants", "types")),
            str(a.get("text") or "")) if x)
        s = f"searching {a.get('colours') or 'any colour'} cards" + (f" for {what}" if what else "")
    elif name == "reach":
        s = f"looking up reach for {a.get('card') or 'a card'}"
    elif name == "field":
        from . import formats as FM
        s = f"reading the {FM.get(fmt).name if fmt else ''} field".replace("  ", " ")
    elif name == "archetype":
        s = f"reading the typical {a.get('name') or ''} list".replace("  ", " ")
    elif name == "measure":
        s = "measuring the draft"
    elif name == "manabase":
        s = "working out the mana base" + (f" at {a['lands']} lands" if a.get("lands") else "")
    elif name == "my_decks":
        s = "looking through your decks"
    elif name == "start_from":
        if a.get("list"):
            s = f"saving pasted list {str(a['list']).upper()} to your decks and starting from it"
        else:
            s = "starting from your deck " + ref(f"deck:{a.get('deck_id')}")
    elif name == "pasted_list":
        s = f"reading pasted list {str(a.get('label') or '').upper()}".strip()
    elif name == "add_to_field":
        if a.get("list"):
            s = (f"adding pasted list {str(a.get('list') or '').upper()} to your field"
                 + (f" as {a['name']}" if a.get("name") else ""))
        else:
            s = f"adding {a.get('name') or 'a deck you named'} to your field"
    elif name == "deck":
        s = "reading your deck " + ref(f"deck:{a.get('id')}")
    elif name == "compare":
        s = f"comparing {ref(a.get('a'))} with {ref(a.get('b'))}"
    elif name == "propose":
        def n(key):                 # a model can send "four"; a summary must not crash
            # A row with no qty is ONE copy, as `brew._check_propose` reads
            # it: a 99-card fill that left qty off its singletons read
            # "pencilling in 37 cards", the basics' counts alone (brew-merge
            # E2, 2026-11-05).
            total = 0
            for e in a.get(key) or []:
                try:
                    if isinstance(e, dict):
                        total += 1 if e.get("qty") is None else int(e["qty"])
                except (TypeError, ValueError):
                    pass
            return total
        n_add, n_rm = n("add"), n("remove")
        parts = ([f"pencilling in {n_add} card{'s' if n_add != 1 else ''}"] if n_add else []) \
            + ([f"taking out {n_rm}"] if n_rm else [])
        s = " and ".join(parts) or "re-filing cards"
    elif name == "thesis":
        s = "updating the thesis"
    elif name == "risk":
        s = f"noting a risk: {a.get('note') or ''}".strip()
    elif name == "checkpoint":
        s = f"checkpoint: {a.get('label') or ''}".strip()
    else:
        s = f"using {name}"
    return s if len(s) <= 140 else s[:139] + "…"
