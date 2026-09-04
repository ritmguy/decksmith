"""Interactive LLM advice over the engine's measurements.

**The model proposes, the engine verifies.** This module extends the README's
design decision #7 -- the LLM narrates findings, it never invents them -- to
conversation: every request carries the engine's own audit as authoritative
context, and the system prompt forbids contradicting it.

**The provider seam is deliberate.** Multi-provider support (smartclaw-style
fallback chains, OpenAI-compatible endpoints) is a declared future
requirement, so callers talk to the `Provider` protocol and
`AnthropicProvider` is implementation #1. The annotation pipeline
(`annotate.py`) is NOT behind this seam and stays Anthropic-native on
purpose: it leans on the Batches API and per-model eval calibration.
"""
from __future__ import annotations

import json
import os
import sqlite3
from typing import Iterator, Protocol

MAX_HISTORY = 20          # a chat drawer, not an archive
MAX_ANSWER_TOKENS = 2048
MAX_DRAFT_TOKENS = 8192   # a 100-line decklist, with room for a stray preface
SHORTLIST_PER_ROLE = 15
OWNED_SLOTS = 8           # of the 15; the rest are reserved for cards you lack

PREAMBLE = """\
You are Whetstone's deck advisor, talking to a player at their table.
A deck-analysis engine has already measured the deck below; its numbers,
baselines and findings are AUTHORITATIVE. Never contradict a measurement and
never invent one -- if the data cannot answer a question, say so plainly.

Ground rules:
- Answer in plain language for Magic players, not engineers. Be concise;
  a table question deserves a table-length answer.
- When the findings already name the problem, lead with them.
- Card suggestions are welcome and should be real cards, but tell the person
  to check the Add-a-card search, which knows what actually exists.
- The STATS line NAMES the population every baseline came from, and it differs
  by format -- 190 WotC precons for Commander, thousands of tournament decks
  for a constructed format. Cite the one it names; never assume precons. The
  figures are medians of a real population, not a target to worship.
- Finding codes like MANA_PLAN are internal identifiers. Say them in words
  ("the mana plan finding"); never print the underscored form.

Markdown: short **bold** leads, `-` bullets and the occasional heading render
properly. Nothing else does -- no tables, no links, no code fences.
"""


class Provider(Protocol):
    """The seam. `stream` is the contract every caller may rely on.

    WIDENED 2026-09-02 with Chris's explicit OK (guardrail 2 required it).
    MEASURED first: a Commander build took 64.6s, and the FIRST output token
    arrived at 61.2s -- the model thinks for a minute at `effort=high`, then
    writes 100 cards in under two seconds. Streaming the output text therefore
    fixed almost none of the perceived wait, because during the wait there is
    no output text. The reasoning is the only thing happening, so it is the
    only thing worth showing.

    `stream_events` is OPTIONAL. Anything that only implements `stream` -- the
    test doubles, and any future provider whose API has no notion of thinking
    -- keeps working through `events()` below, which wraps it. `stream` stays
    exactly what it was so no existing caller changed.
    """

    def stream(self, system: list[dict], messages: list[dict],
               max_tokens: int) -> Iterator[str]: ...


def events(provider: Provider, system: list[dict], messages: list[dict],
           max_tokens: int) -> Iterator[dict]:
    """Typed chunks: `{"type": "text"|"thinking", "text": str}`.

    The one place that knows a provider might not implement `stream_events`,
    so no caller has to check.
    """
    fn = getattr(provider, "stream_events", None)
    if fn is not None:
        yield from fn(system, messages, max_tokens)
        return
    for chunk in provider.stream(system, messages, max_tokens):
        yield {"type": "text", "text": chunk}


# Every one of these speaks the OpenAI chat-completions dialect, so they share
# a single implementation and differ only by key and base URL. The set and the
# env-var style are smartclaw's, deliberately: one habit across both projects.
# `openai` alone honours a base-URL override, which is how you point it at
# Ollama, vLLM, LM Studio or any other local server.
OPENAI_COMPAT: dict[str, tuple[str, str]] = {
    "openai":      ("OPENAI_API_KEY", "https://api.openai.com/v1"),
    "groq":        ("GROQ_API_KEY", "https://api.groq.com/openai/v1"),
    "openrouter":  ("OPENROUTER_API_KEY", "https://openrouter.ai/api/v1"),
    "deepinfra":   ("DEEPINFRA_API_KEY", "https://api.deepinfra.com/v1/openai"),
    "together":    ("TOGETHER_API_KEY", "https://api.together.xyz/v1"),
    "fireworks":   ("FIREWORKS_API_KEY", "https://api.fireworks.ai/inference/v1"),
    "baseten":     ("BASETEN_API_KEY", "https://inference.baseten.co/v1"),
    "huggingface": ("HUGGINGFACE_API_KEY", "https://router.huggingface.co/v1"),
    "cerebras":    ("CEREBRAS_API_KEY", "https://api.cerebras.ai/v1"),
}


def chain() -> list[str]:
    """The provider order to try, from the environment.

    `DECKSMITH_PROVIDERS=anthropic,openrouter` is a fallback chain;
    `DECKSMITH_PROVIDER=groq` names a single one. Neither set means Anthropic,
    which is what every existing deployment already is.
    """
    raw = (os.environ.get("DECKSMITH_PROVIDERS")
           or os.environ.get("DECKSMITH_PROVIDER") or "anthropic")
    seen, out = set(), []
    for name in (p.strip().lower() for p in raw.split(",")):
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


def configured(name: str) -> bool:
    """Whether one provider has what it needs to run."""
    if name == "anthropic":
        return bool(os.environ.get("ANTHROPIC_API_KEY")
                    or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
    if name not in OPENAI_COMPAT:
        return False
    key, _ = OPENAI_COMPAT[name]
    # A local server needs no key, so a base-URL override counts as configured.
    return bool(os.environ.get(key)
                or (name == "openai" and os.environ.get("OPENAI_BASE_URL")))


def available() -> bool:
    """Whether interactive advice can run at all. The UI hides every LLM
    affordance when this is false -- never a broken button."""
    return any(configured(name) for name in chain())


def default_provider() -> Provider:
    """The configured chain as one provider. Falls back in order."""
    usable = [name for name in chain() if configured(name)]
    if not usable:
        raise RuntimeError("no LLM provider is configured")
    made = [AnthropicProvider() if n == "anthropic" else OpenAICompatProvider(n)
            for n in usable]
    return made[0] if len(made) == 1 else FallbackProvider(made)


class AnthropicProvider:
    def __init__(self, model: str | None = None, effort: str | None = None):
        self.model = (model or os.environ.get("DECKSMITH_CHAT_MODEL")
                      or os.environ.get("DECKSMITH_MODEL", "claude-opus-5"))
        # Chat wants latency more than depth; raise per-deploy if it reads thin.
        self.effort = effort or os.environ.get("DECKSMITH_CHAT_EFFORT", "medium")

    def stream(self, system: list[dict], messages: list[dict],
               max_tokens: int = MAX_ANSWER_TOKENS) -> Iterator[str]:
        import anthropic
        client = anthropic.Anthropic()
        # Thinking is omitted on purpose: on claude-opus-5 that means adaptive.
        with client.messages.stream(
                model=self.model, max_tokens=max_tokens,
                system=system, messages=messages,
                output_config={"effort": self.effort}) as s:
            yield from s.text_stream

    def stream_events(self, system: list[dict], messages: list[dict],
                      max_tokens: int = MAX_ANSWER_TOKENS) -> Iterator[dict]:
        """The same call, with the thinking kept rather than filtered out.

        `text_stream` yields only `text_delta`; iterating the stream itself
        gives both, and `delta.type` says which. Nothing else about the request
        changes -- in particular the `thinking` parameter is still omitted, so
        opus-5 stays adaptive per guardrail 7.
        """
        import anthropic
        client = anthropic.Anthropic()
        with client.messages.stream(
                model=self.model, max_tokens=max_tokens,
                system=system, messages=messages,
                output_config={"effort": self.effort}) as s:
            for event in s:
                if getattr(event, "type", None) != "content_block_delta":
                    continue
                delta = event.delta
                kind = getattr(delta, "type", "")
                if kind == "text_delta":
                    yield {"type": "text", "text": delta.text}
                elif kind == "thinking_delta":
                    yield {"type": "thinking", "text": delta.thinking}


class OpenAICompatProvider:
    """Every non-Anthropic provider, because they all speak one dialect.

    The seam stays one method (guardrail 2). Two things are LOST in the
    translation and that is accepted, not worked around: the system blocks
    collapse to a single string, and `cache_control` has no equivalent
    anywhere in this dialect, so it is dropped. A deck context costs full
    price on these providers -- which is one more reason Anthropic stays
    first in the default chain.
    """

    def __init__(self, name: str, model: str | None = None):
        if name not in OPENAI_COMPAT:
            raise ValueError(f"unknown provider {name!r}")
        self.name = name
        key_env, base = OPENAI_COMPAT[name]
        self.base = (os.environ.get("OPENAI_BASE_URL") if name == "openai" else "") or base
        self.key = os.environ.get(key_env) or "no-key"   # local servers need none
        # Per-provider model, then the global chat model. There is no sane
        # default: `claude-opus-5` is not a model groq serves.
        self.model = (model or os.environ.get(f"DECKSMITH_MODEL_{name.upper()}")
                      or os.environ.get("DECKSMITH_CHAT_MODEL") or "")
        if not self.model:
            raise ValueError(
                f"{name} needs a model: set DECKSMITH_MODEL_{name.upper()}")

    def payload(self, system: list[dict], messages: list[dict],
                max_tokens: int) -> dict:
        """The request body. Pure, so the translation is testable offline."""
        joined = "\n\n".join(b.get("text", "") for b in system if b.get("text"))
        out = [{"role": "system", "content": joined}] if joined else []
        out += [{"role": m["role"], "content": m["content"]} for m in messages]
        return {"model": self.model, "max_tokens": max_tokens,
                "messages": out, "stream": True}

    def stream(self, system: list[dict], messages: list[dict],
               max_tokens: int = MAX_ANSWER_TOKENS) -> Iterator[str]:
        import httpx2 as httpx
        with httpx.stream(
                "POST", f"{self.base.rstrip('/')}/chat/completions",
                json=self.payload(system, messages, max_tokens),
                headers={"Authorization": f"Bearer {self.key}",
                         "Content-Type": "application/json"},
                timeout=httpx.Timeout(600.0, connect=10.0)) as r:
            if r.status_code >= 400:
                r.read()
                raise RuntimeError(f"{self.name}: {r.status_code} {r.text[:200]}")
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                body = line[5:].strip()
                if body == "[DONE]":
                    return
                try:
                    delta = json.loads(body)["choices"][0]["delta"]
                except (json.JSONDecodeError, KeyError, IndexError):
                    continue          # keepalives and non-content frames
                if delta.get("content"):
                    yield delta["content"]

    def stream_events(self, system: list[dict], messages: list[dict],
                      max_tokens: int = MAX_ANSWER_TOKENS) -> Iterator[dict]:
        """Same request; `reasoning` kept instead of dropped.

        Not hypothetical for this dialect: groq's `openai/gpt-oss-120b` emits
        `reasoning` and `channel` alongside `content`, MEASURED 2026-09-02 --
        and at a tight `max_tokens` the reasoning consumes the whole budget and
        no content arrives at all. This is the same stream that behaviour comes
        from. Providers that send no `reasoning` simply yield text events.
        """
        import httpx2 as httpx
        with httpx.stream(
                "POST", f"{self.base.rstrip('/')}/chat/completions",
                json=self.payload(system, messages, max_tokens),
                headers={"Authorization": f"Bearer {self.key}",
                         "Content-Type": "application/json"},
                timeout=httpx.Timeout(600.0, connect=10.0)) as r:
            if r.status_code >= 400:
                r.read()
                raise RuntimeError(f"{self.name}: {r.status_code} {r.text[:200]}")
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                body = line[5:].strip()
                if body == "[DONE]":
                    return
                try:
                    delta = json.loads(body)["choices"][0]["delta"]
                except (json.JSONDecodeError, KeyError, IndexError):
                    continue          # keepalives and non-content frames
                if delta.get("reasoning"):
                    yield {"type": "thinking", "text": delta["reasoning"]}
                if delta.get("content"):
                    yield {"type": "text", "text": delta["content"]}


class FallbackProvider:
    """Try each provider in turn, but only until the first token.

    Once text has reached the reader, silently restarting on another provider
    would splice two different answers together mid-sentence. So a failure
    after the stream has started propagates; only a failure BEFORE it falls
    through to the next provider. That is the whole subtlety here.
    """

    def __init__(self, providers: list[Provider]):
        self.providers = providers

    def stream_events(self, system: list[dict], messages: list[dict],
                      max_tokens: int = MAX_ANSWER_TOKENS) -> Iterator[dict]:
        """Same fall-through rule, applied to TEXT only.

        `started` deliberately ignores thinking. The rule exists so a failure
        after text has reached the reader cannot splice two different answers
        together mid-sentence -- and thinking is not the answer. A provider
        that reasons for a minute and then 500s has shown the reader nothing to
        splice, so falling through to the next one is still correct.
        """
        last: Exception | None = None
        for provider in self.providers:
            started = False
            try:
                for ev in events(provider, system, messages, max_tokens):
                    started = started or ev.get("type") == "text"
                    yield ev
            except Exception as e:
                if started:
                    raise
                last = e
                continue
            if started:
                return
            last = RuntimeError(
                f"{getattr(provider, 'name', type(provider).__name__)} "
                f"produced no content")
        raise last or RuntimeError("no provider produced an answer")

    def stream(self, system: list[dict], messages: list[dict],
               max_tokens: int = MAX_ANSWER_TOKENS) -> Iterator[str]:
        last: Exception | None = None
        for provider in self.providers:
            started = False
            try:
                for chunk in provider.stream(system, messages, max_tokens):
                    started = True
                    yield chunk
            except Exception as e:
                if started:
                    raise
                last = e
                continue
            if started:
                return
            # A provider that ends cleanly having yielded NOTHING used to
            # count as success, and the reader got silence with no error and
            # no fallback. It is reachable, not theoretical: a reasoning model
            # spends `max_tokens` on reasoning before any `content` delta, so
            # a cap that is merely tight produces a well-formed empty stream.
            # Verified live on groq's openai/gpt-oss-120b -- at max_tokens=24
            # the deltas carry `reasoning` and zero content; at 120 the answer
            # arrives. Falling through is strictly better: a genuinely empty
            # answer is worth nothing, so trying the next provider cannot lose.
            last = RuntimeError(
                f"{getattr(provider, 'name', type(provider).__name__)} "
                f"produced no content")
        raise last or RuntimeError("no provider produced an answer")


# ---------------------------------------------------------------- context

def deck_context(conn: sqlite3.Connection, deck_id: int) -> str:
    """The deck as compact text: what the engine measured, then the sheet.

    This is the grounding document. Everything the advisor may assert about
    THIS deck should be derivable from it.
    """
    from . import audit as A, edit as E, findings as F
    from .sheet import curve, groups

    deck = conn.execute("SELECT * FROM deck WHERE id=?", (deck_id,)).fetchone()
    if not deck:
        raise ValueError(f"no deck {deck_id}")
    st = A.deck_stats(conn, deck_id, fmt=deck["format"])
    base = A.baselines(conn, deck["format"])
    cards = E.cards(conn, deck_id)
    identity = "".join(sorted(A.deck_identity(conn, deck_id),
                              key=lambda c: "WUBRG".index(c)))

    out = [f"DECK: {deck['name']} — {deck['format']}, identity {identity or 'colourless'},"
           f" {st['size']} cards"
           + (f", detected bracket {deck['detected_bracket']}"
              if deck["detected_bracket"] else "")]

    # NAME the population. This said "precon baseline" for every format, so a
    # Modern deck's grounding document asserted its numbers came from 190
    # Commander precons while they came from 13,275 tournament decks -- and
    # the model repeated it, telling the reader the engine "has no
    # archetype-specific number to check this against" on the very day it
    # grew one. The deck page fixed this exact literal months ago; the copy
    # inside the LLM context survived. Everything the advisor may assert has
    # to be derivable from here, which cuts both ways.
    out.append(f"\nSTATS (deck vs {base['label'] or 'no reference population'}): "
               f"lands {st['lands']} vs {base['lands']:.1f} · "
               f"ramp {st['ramp']} vs {base['ramp']:.1f} · "
               f"mana sources {st['sources']} vs {base['sources']:.1f} · "
               f"avg cost {st['avg_mv']:.2f} vs {base['avg_mv']:.2f} · "
               f"tutors {st['tutors']} vs {base['tutors']:.1f} · "
               f"salt {st['salt']:.1f} vs {base['salt']:.1f} · "
               f"combos {st['combos']}")

    # Constructed role bands are read per archetype, so which archetype the
    # engine matched is part of the grounding, not trivia: the bands quoted in
    # the findings below are that archetype's and no other's.
    from . import archetypes as AR, formats as FMT
    if FMT.get(deck["format"]).population == FMT.FIELD:
        cls = AR.classify_deck(conn, deck_id, deck["format"])
        if cls["kind"] in ("archetype", "declared"):
            how = "you told the engine so" if cls["kind"] == "declared" else "matched automatically"
            out.append(f"ARCHETYPE: {cls['archetype']} ({how}) — role bands below "
                       f"come from that archetype's decks in the ingested field.")
        else:
            out.append("ARCHETYPE: none matched, so no role bands are available. "
                       "Format-wide bands are not offered: they span a third of "
                       "a deck and describe none of them.")

    cv = curve(cards)["buckets"]
    out.append("MANA CURVE (nonland): "
               + " ".join(f"{i if i < 7 else '7+'}:{n}" for i, n in enumerate(cv)))

    findings = F.for_run(conn, deck_id)
    if findings:
        out.append("\nAUDIT FINDINGS (authoritative):")
        for f in findings:
            note = (f.get("payload") or {}).get("note")
            out.append(f"- [{f['severity']}/{f['layer']}] {f['code']}: {f['claim']}"
                       + (f" ({note})" if note else ""))
    elif F.runs(conn, deck_id):
        out.append("\nAUDIT FINDINGS: none — the deck WAS checked and every "
                   "measurement came back inside its band. This is a clean "
                   "result, not a missing one.")
    else:
        out.append("\nAUDIT FINDINGS: none — the deck has not been checked yet.")

    out.append("\nCARDS:")
    for g in groups(cards):
        out.append(f"{g['label']} ({g['n']}):")
        for c in g["cards"]:
            roles = f" [{', '.join(c['roles'])}]" if c.get("roles") else ""
            qty = f"{c['quantity']}x " if c["quantity"] > 1 else ""
            cost = f" {c['mana_cost']}" if c.get("mana_cost") else ""
            out.append(f"  {qty}{c['name']}{cost}{roles}")
    return "\n".join(out)


# -------------------------------------------------------------------- ask

def ask(conn: sqlite3.Connection, deck_id: int, question: str,
        history: list[dict] | None = None,
        provider: Provider | None = None) -> Iterator[str]:
    """Stream an answer about one deck, as text.

    Unchanged: `ask_events` is the richer view, and this stays the plain one
    for anything that only wants the answer.
    """
    provider, system, messages = _ask_setup(conn, deck_id, question, history,
                                            provider)
    return provider.stream(system, messages, MAX_ANSWER_TOKENS)


def ask_events(conn: sqlite3.Connection, deck_id: int, question: str,
               history: list[dict] | None = None,
               provider: Provider | None = None) -> Iterator[dict]:
    """The same answer, with the reasoning kept.

    The drawer has the build's problem in miniature: opus-5 is adaptive, so a
    question that makes it think shows a bare cursor until the first word
    lands. `Prose.svelte` already renders that cursor alone for exactly this
    reason -- now there is something to put beside it.
    """
    provider, system, messages = _ask_setup(conn, deck_id, question, history,
                                            provider)
    return events(provider, system, messages, MAX_ANSWER_TOKENS)


def _ask_setup(conn: sqlite3.Connection, deck_id: int, question: str,
               history: list[dict] | None, provider: Provider | None):
    """Everything that touches the DATABASE, done eagerly (guardrail 10).

    Both entry points return an iterator that the web layer consumes on another
    thread, and a SQLite connection must not cross one. Splitting this out is
    what keeps that true for the second entry point as well as the first.
    """
    question = (question or "").strip()
    if not question:
        raise ValueError("ask something")
    provider = provider or default_provider()

    # Static preamble first, deck context second, both cached: follow-up
    # questions in a conversation re-read the deck at cache rates.
    system = [
        {"type": "text", "text": PREAMBLE,
         "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": deck_context(conn, deck_id),
         "cache_control": {"type": "ephemeral"}},
    ]
    messages = []
    for m in (history or [])[-MAX_HISTORY:]:
        if m.get("role") in ("user", "assistant") and (m.get("content") or "").strip():
            messages.append({"role": m["role"], "content": m["content"]})
    messages.append({"role": "user", "content": question})
    return provider, system, messages


# ------------------------------------------------------------------- build

BUILD_PREAMBLE = """\
You build Magic decks for a casual pod. A deck-analysis engine checks your
work the moment you hand it over: every card name is resolved against a
38,000-card corpus, format legality, colour identity, copy limits and deck
size are enforced, the price is summed against the budget, and the finished
deck is audited. A card you invent will be caught by name. Getting it right
the first time is cheaper for everyone than the revision.

OUTPUT RULES -- absolute, and anything else fails the parser:
- Output ONLY a decklist. No prose, no explanation, no commentary, no
  markdown, no code fences.
- Section headers go on their own line; card lines are `<count> <card name>`.
- Card names must be spelled exactly as printed, with no set codes, no
  collector numbers, no category tags, no annotations of any kind.
"""

# The structural rules are FACTS ABOUT A FORMAT, so they are generated from
# formats.py rather than written twice. What cannot come from that table is the
# shape guidance -- what a functioning deck of this kind looks like -- and that
# is the one thing that must never be crossed between formats: the precon role
# bands describe 190 Commander decks and would build a nonsense 60-card deck,
# which runs half the lands and no ramp at all.
#
# Split by `has_commander`, not by name, because the constructed formats differ
# from each other in their CARD POOL, not their shape -- Standard is Modern
# with a newer legality window, and the engine enforces exactly that difference
# from the legality table. One entry covers every 60-card format.
_SHAPE_COMMANDER = (
    "- Aim for the shape a functioning Commander deck has: roughly 36-38\n"
    "  lands, 10 or more pieces of ramp, real removal, and enough card draw\n"
    "  to refuel. The engine measures exactly these against 190 real\n"
    "  preconstructed decks, so a deck that skips them comes back flagged.")
_SHAPE_CONSTRUCTED = (
    "- Aim for the shape the format actually rewards: about 18-20 lands for a\n"
    "  low-curve aggro deck, 22-26 for midrange or control, and redundancy over\n"
    "  singletons -- consistency here is bought with copies, not with variety.\n"
    "  Ramp is rare outside dedicated ramp decks.\n"
    "- Only cards legal in THIS format may appear. The engine checks every one\n"
    "  against the format's legality list, so a card from a rotated or\n"
    "  unsupported set fails the same way an invented card does.")


def _shape_rules(fmt_name: str) -> str:
    """Deck rules for one format, generated from the format table."""
    from . import formats as FM
    f = FM.get(fmt_name)
    out = [f"DECK RULES for {f.name}:"]
    if f.has_commander:
        out.append("- Start with a line reading `Commander`, then one line for "
                   "the commander, then a line reading `Deck`.")
        out.append("- Exactly one legendary creature in the Commander section.")
        out.append("- Every card must be inside the commander's colour identity.")
    else:
        out.append("- Start with a line reading `Deck`.")
    if f.sideboard:
        out.append(f"- Then a line reading `Sideboard` and exactly "
                   f"{f.sideboard} cards under it, chosen against the field.")
    if f.exact_size:
        out.append(f"- EXACTLY {f.deck_size} cards"
                   + (" counting the commander." if f.has_commander else ".")
                   + (" Count them." if f.exact_size else ""))
    else:
        out.append(f"- At least {f.deck_size} cards in the main deck; "
                   f"{f.deck_size} is almost always the right answer.")
    out.append("- Singleton: one copy of any card except basic lands."
               if f.singleton else
               f"- Up to {f.max_copies} copies of any card except basic lands.")
    out.append(_SHAPE_COMMANDER if f.has_commander else _SHAPE_CONSTRUCTED)
    return "\n".join(x for x in out if x)


def _shortlists(conn: sqlite3.Connection, identity: str, fmt: str,
                budget: float | None, prefer_owned: bool) -> str:
    """Real cards the corpus knows, per role, legal in this format.

    Retrieval rung 1 (see the plan): typed, calibrated SQL over the
    annotations beats similarity for anything the roles cover, and it is the
    part of the prompt the model's own weights cannot supply -- it has no way
    to know which cards are in this collection, what they cost today, or what
    was printed after its cutoff.

    `identity` filters to a commander's colours when there is one. Passing ""
    drops that clause and leaves the format's legality list doing the work,
    which is what a constructed build with no metagame to anchor on gets.
    The ROLES are format-independent on purpose -- they describe what a card
    does, not what a Commander deck needs; only the precon BANDS are
    Commander-shaped, and those are not used here.
    """
    from .annotate import active_version
    from .role_budget import TARGETS

    roles = list(TARGETS)
    # A budget is a CEILING, not a sort key. Ordering by price ascending was
    # the first thing tried and it is measurably wrong: on a $150 WB deck it
    # answered "True Love's Kiss $0.11, Alien Symbiosis $0.16" for card
    # advantage where ranking by play rate answers "Sram, Archivist of Oghma,
    # Kor Spiritdancer". Cheapest-first shortlists the worst cards a
    # collection holds. So the budget CUTS the tail -- no single card may eat
    # more than an eighth of the deck -- and playability does the ordering.
    ceiling = float(budget) / 8 if budget else None
    ident_clause = ("AND NOT EXISTS (SELECT 1 FROM json_each(c.color_identity) je "
                    "WHERE instr(?, je.value) = 0)" if identity else "")
    price_clause = ("AND COALESCE((SELECT MIN(pr.price_usd) FROM corpus.printing pr "
                    "WHERE pr.oracle_id = c.oracle_id AND pr.price_usd > 0), 0) <= ?"
                    if ceiling else "")
    rows = conn.execute(f"""
        WITH cand AS (
          SELECT cp.predicate AS role, c.name, c.mana_cost, c.edhrec_rank,
                 (SELECT MIN(pr.price_usd) FROM corpus.printing pr
                   WHERE pr.oracle_id = c.oracle_id AND pr.price_usd > 0) AS price,
                 EXISTS(SELECT 1 FROM collection_item ci
                         WHERE ci.oracle_id = c.oracle_id) AS owned
          FROM card_predicate cp
          JOIN card c ON c.oracle_id = cp.oracle_id
          WHERE cp.version = ? AND cp.predicate IN ({','.join('?' * len(roles))})
            {ident_clause}
            {price_clause}
            AND EXISTS (SELECT 1 FROM legality l WHERE l.oracle_id = c.oracle_id
                         AND l.format = ? AND l.status = 'legal')
        ), ranked AS (
          -- Partition by owned as well as role: the two pools are ranked
          -- SEPARATELY so slots can be reserved for each below.
          SELECT *, ROW_NUMBER() OVER (PARTITION BY role, owned
                       ORDER BY COALESCE(edhrec_rank, 999999)) rn FROM cand
        )
        SELECT role, name, mana_cost, price, owned, edhrec_rank
          FROM ranked WHERE rn <= ? ORDER BY role, owned DESC, rn""",
        [active_version(conn), *roles, *([identity] if identity else []),
         *([ceiling] if ceiling else []), fmt, SHORTLIST_PER_ROLE]).fetchall()

    # Reserve slots rather than sorting owned to the top. MEASURED on the real
    # Aurelia build: with `owned DESC` first and a 15-card cap, `protection`
    # came back 15 owned and ZERO new -- the collection holds 16 protection
    # cards in RW, so a deep role showed the model nothing it did not already
    # have, and the deck landed protection 9 against a 1-6 band. Owned still
    # gets the larger share; it no longer gets all of it. Short pools backfill
    # from the other side, so a role with 2 owned cards still shows 15.
    pools: dict[str, dict[int, list]] = {}
    for r in rows:
        pools.setdefault(r["role"], {0: [], 1: []})[r["owned"]].append(r)

    by_role: dict[str, list[str]] = {}
    for role, pool in pools.items():
        have, new = pool[1], pool[0]
        if prefer_owned:
            picks = have[:OWNED_SLOTS]                       # the reserved share
            kept = len(picks)
            picks = picks + new[:SHORTLIST_PER_ROLE - kept]  # then the best new
            if len(picks) < SHORTLIST_PER_ROLE:              # too few new: more owned
                picks += have[kept:][:SHORTLIST_PER_ROLE - len(picks)]
        else:
            picks = sorted(have + new,
                           key=lambda r: r["edhrec_rank"] or 999999)[:SHORTLIST_PER_ROLE]
        by_role[role] = [
            f"{r['name']}{' *owned*' if r['owned'] else ''}"
            + (f" ${r['price']:.2f}" if r["price"] else "") for r in picks]
    if not by_role:
        return ""
    out = ["\nCANDIDATES THE CORPUS KNOWS -- real cards, legal in this format"
           + (", inside this identity" if identity else "")
           + ". You may use others, but these are guaranteed to exist and to "
             "resolve:"]
    for role, names in by_role.items():
        out.append(f"{role}: " + "; ".join(names))
    return "\n".join(out)


def _field_shortlists(conn: sqlite3.Connection, spec: dict, fmt: str) -> str:
    """What a constructed format is actually playing, from the metagame tables.

    The Commander anchor is colour identity plus the role annotations; neither
    exists here -- a Modern deck has no commander to filter by, and the precon
    role bands describe a different game. The engine already holds 3,119
    tournament decks, so the anchor is what the field runs, which is also the
    one thing the model's own weights cannot know: the format as of the last
    ingest, not as of its training cutoff.
    """
    from . import metagame as M, sideboard as S

    out: list[str] = []
    field = S.field_weights(conn, fmt, 10)
    if field:
        out.append("THE FIELD you are building against (share of tournament decks): "
                   + ", ".join(f"{f['archetype']} {f['share'] * 100:.0f}%"
                               for f in field))

    theme = (spec.get("theme") or "").strip()
    exact, near = S.resolve(conn, theme, fmt) if theme else (None, [])
    # A near miss is still a real archetype. "energy" matches no archetype
    # exactly but finds six (Mardu Energy, Boros Energy, ...), and throwing
    # those away for format-wide play rates was strictly worse. `resolve`
    # keeps them in most-played order, so the first is the format's answer to
    # what the person asked for. (A theme with NO match at all is usually
    # honest data rather than a lookup failure -- "Burn" finds nothing because
    # MTGOFormatData labels no Burn deck in the events held, not because the
    # matching is weak.)
    picked_near = not exact and bool(near)
    if picked_near:
        exact = near[0]
    if exact:
        main = S.profile(conn, exact, fmt, limit=40, zone="main")
        side = S.profile(conn, exact, fmt, limit=15, zone="side")
        if picked_near:
            out.append(f"\n(no archetype is named {theme!r}; the closest the field "
                       f"holds is {exact}"
                       + (f", then {', '.join(near[1:5])}" if len(near) > 1 else "")
                       + " -- build toward the brief, not toward this list)")
        out.append(f"\nWHAT {exact.upper()} ACTUALLY PLAYS across {main['decks']} "
                   f"tournament decks (card, share of those decks, average copies):")
        out.append("MAIN: " + "; ".join(
            f"{c['name']} {c['share'] * 100:.0f}% x{c['avg_copies']:g}"
            for c in main["cards"]))
        if side["cards"]:
            out.append("SIDE: " + "; ".join(
                f"{c['name']} {c['share'] * 100:.0f}% x{c['avg_copies']:g}"
                for c in side["cards"]))
        if not main["reliable"]:
            out.append(f"(only {main['decks']} decks of this archetype are held, "
                       "so treat the list as a sketch rather than a consensus)")
    else:
        if theme:
            out.append(f"\n(the field holds no archetype resembling {theme!r}, so "
                       "these are the format as a whole -- build to the brief)")
        spells = M.playrate(conn, fmt, zone="main", limit=40)
        lands = M.playrate(conn, fmt, zone="main", limit=12, exclude_lands=False)
        side = M.playrate(conn, fmt, zone="side", limit=20)
        if spells:
            out.append(f"\nMOST-PLAYED SPELLS in the format ({spells[0]['pool']} "
                       "decks; share of decks, average copies):")
            out.append("; ".join(f"{c['name']} {c['share'] * 100:.0f}% "
                                 f"x{c['avg_copies']:g}" for c in spells))
        if lands:
            out.append("\nMOST-PLAYED MAINDECK CARDS INCLUDING LANDS -- the "
                       "format's real mana base:")
            out.append("; ".join(f"{c['name']} {c['share'] * 100:.0f}% "
                                 f"x{c['avg_copies']:g}" for c in lands))
        if side:
            out.append("\nMOST-PLAYED SIDEBOARD CARDS:")
            out.append("; ".join(f"{c['name']} {c['share'] * 100:.0f}%"
                                 for c in side))
    return "\n".join(out)


def spec_format(spec: dict) -> str:
    """The format a build spec asks for, defaulted in ONE place.

    Three functions here wrote `spec.get("format") or "commander"` separately,
    and `verify_draft` wrote nothing at all -- it leaned on the tolerant
    `formats.get` to supply the default invisibly, which is how it survived
    until that lookup was made strict. A default is fine; four independent
    copies of one is how they drift.
    """
    return (spec.get("format") or "commander").lower()


def _spec_text(spec: dict, identity: str, owned_marked: bool) -> str:
    """The brief, in the words the model has to satisfy."""
    fmt = spec_format(spec)
    lines = [f"FORMAT: {fmt}"]
    if spec.get("commander"):
        lines.append(f"COMMANDER: {spec['commander']}"
                     + (f" (colour identity {identity})" if identity else ""))
    else:
        lines.append("COMMANDER: your choice -- pick one that fits the theme, "
                     "and put it in the Commander section.")
    if spec.get("theme"):
        lines.append(f"THEME: {spec['theme']}")
    if spec.get("budget"):
        lines.append(f"BUDGET: ${float(spec['budget']):.0f} for the whole deck, "
                     "at market prices. Staying under it matters more than any "
                     "single card.")
    if spec.get("bracket"):
        lines.append(f"BRACKET: {spec['bracket']} on the 1-5 Commander scale "
                     "(1-2 casual/precon, 3 upgraded, 4 optimised, 5 cEDH).")
    if spec.get("prefer_owned"):
        # Only the Commander shortlists carry ownership marks; the metagame
        # lists a constructed build gets do not, so promising them there
        # pointed the model at something that was not in the prompt.
        lines.append("PREFER CARDS ALREADY OWNED -- they are marked *owned* in "
                     "the candidate lists. Reach outside the collection only "
                     "where the deck genuinely needs it."
                     if owned_marked else
                     "PREFER CARDS ALREADY OWNED where you can, but the "
                     "candidate lists below do not mark ownership -- do not "
                     "guess at what is owned.")
    return "\n".join(lines)


def _fenced(text: str) -> str:
    """Defensive: strip ``` fences the output rules already forbid."""
    t = (text or "").strip()
    if "```" in t:
        t = "\n".join(l for l in t.splitlines() if not l.strip().startswith("```"))
    return t.strip()


def _identity_of(conn: sqlite3.Connection, name: str) -> str:
    """A named card's colour identity as a WUBRG string, '' if unknown."""
    import json as _json
    row = conn.execute("SELECT color_identity FROM card WHERE lower(name)=?",
                       ((name or "").strip().lower(),)).fetchone()
    if not row:
        return ""
    return "".join(sorted(_json.loads(row[0]), key=lambda c: "WUBRG".index(c)))


def verify_draft(conn: sqlite3.Connection, spec: dict, text: str) -> dict:
    """Check a draft WITHOUT writing anything. The heart of Phase 3.

    Everything here reuses machinery the engine already had -- the paste
    parser, name resolution, the format table, the printing prices -- because
    a second implementation is a second thing to disagree with the first.
    """
    from . import edit as E
    from . import formats as FM
    import json as _json

    fmt = FM.get(spec_format(spec))
    entries = E.parse_decklist(_fenced(text))
    resolved, unresolved = E.resolve_entries(conn, entries)

    commander = next((n for _, _, z, n in resolved if z == "commander"), None)
    identity = set(_identity_of(conn, commander)) if commander else set()

    size = sum(q for q, _, z, _ in resolved if z in FM.SIZE_ZONES)
    side_size = sum(q for q, _, z, _ in resolved if z == "side")
    oids = {oid for _, oid, _, _ in resolved}

    off: list[str] = []
    over: list[str] = []
    if oids:
        marks = ",".join("?" * len(oids))
        info = {r["oracle_id"]: r for r in conn.execute(
            f"""SELECT oracle_id, name, color_identity, type_line
                FROM card WHERE oracle_id IN ({marks})""", list(oids))}
        if commander:
            for r in info.values():
                extra = set(_json.loads(r["color_identity"])) - identity
                if extra:
                    off.append(f"{r['name']} ({''.join(sorted(extra))})")
        # Copy limits. Basic lands are exempt in every format, which is why
        # the rule is read off the type line rather than a name list.
        counts: dict[str, int] = {}
        for qty, oid, zone, _ in resolved:
            if zone in FM.SIZE_ZONES:
                counts[oid] = counts.get(oid, 0) + qty
        for oid, n in counts.items():
            r = info.get(oid)
            if not r or n <= fmt.max_copies:
                continue
            if "basic" in (r["type_line"] or "").lower():
                continue
            over.append(f"{r['name']} x{n}")

    price = 0.0
    if oids:
        marks = ",".join("?" * len(oids))
        price = conn.execute(
            f"""SELECT COALESCE(SUM(m), 0) FROM (
                  SELECT MIN(price_usd) m FROM corpus.printing
                   WHERE oracle_id IN ({marks}) AND price_usd > 0
                   GROUP BY oracle_id)""", list(oids)).fetchone()[0]

    problems: list[str] = []
    if not resolved:
        problems.append("No cards could be read from that list at all.")
    if unresolved:
        shown = ", ".join(unresolved[:12])
        problems.append(
            f"{len(unresolved)} card name(s) do not exist in the corpus and "
            f"must be replaced: {shown}"
            + (f" (+{len(unresolved) - 12} more)" if len(unresolved) > 12 else ""))
    if fmt.has_commander and not commander:
        problems.append("No commander: the list needs a `Commander` section "
                        "with exactly one legendary creature under it.")
    if off:
        problems.append(
            f"{len(off)} card(s) are outside the commander's colour identity "
            f"({''.join(sorted(identity, key=lambda c: 'WUBRG'.index(c))) or 'colourless'}) "
            f"and must be replaced: {', '.join(off[:12])}")
    if over:
        problems.append(
            f"Over the {fmt.max_copies}-copy limit: {', '.join(over[:12])}."
            + (" Commander is singleton." if fmt.singleton else ""))
    size_problem = FM.size_error(fmt, size)
    if size_problem:
        problems.append(size_problem + " -- add or cut to hit it exactly."
                        if fmt.exact_size else size_problem)
    if fmt.sideboard and side_size != fmt.sideboard:
        problems.append(
            f"The sideboard has {side_size} cards; {fmt.name} plays exactly "
            f"{fmt.sideboard}. Put them under a `Sideboard` header.")
    budget = spec.get("budget")
    if budget and price > float(budget) * 1.05:
        problems.append(f"The list costs about ${price:.0f}, over the "
                        f"${float(budget):.0f} budget. Swap the most expensive "
                        "cards for cheaper ones that do the same job.")
    return {"problems": problems, "unresolved": unresolved,
            "commander": commander, "size": size, "side": side_size,
            "price": price, "resolved": len(resolved)}


def build_deck(conn: sqlite3.Connection, spec: dict,
               provider: Provider | None = None) -> Iterator[dict]:
    """Draft a deck, verify it in memory, revise once, land it ONCE.

    **The model proposes, the engine verifies.** The draft is checked against
    the corpus before a row is written, so a hallucinated card is caught
    exactly the way a typo in a pasted list is. Nothing touches the database
    until the landing stage: no deck is created, mutated or deleted during
    revision, so a failed build leaves no wreckage behind.

    A generator on purpose. The route consumes it on the streaming thread and
    opens `conn` there too -- unlike `ask()`, the writes here happen AFTER the
    model answers, so they cannot be hoisted ahead of the iterator. What
    matters is the same thing guardrail 10 protects: the connection never
    crosses a thread.
    """
    from . import audit as A
    from . import edit as E
    from . import formats as FM

    commander = (spec.get("commander") or "").strip()
    theme = (spec.get("theme") or "").strip()
    if not commander and not theme:
        raise ValueError("name a commander or a theme to build around")
    fmt = spec_format(spec)
    if fmt not in FM.FORMATS:
        raise ValueError(f"unknown format {fmt!r}")
    provider = provider or default_provider()

    identity = _identity_of(conn, commander) if commander else ""
    system = [{"type": "text", "text": BUILD_PREAMBLE + "\n" + _shape_rules(fmt),
               "cache_control": {"type": "ephemeral"}}]
    brief = _spec_text(spec, identity, owned_marked=FM.get(fmt).has_commander)
    # Two different anchors, because the formats give the engine two different
    # kinds of knowledge. Commander: the role annotations, filtered by the
    # commander's identity. Constructed: the metagame. A theme-only Commander
    # build has no identity to filter by until the model picks a commander, so
    # it goes without and the verification below is what keeps it honest.
    if FM.get(fmt).has_commander:
        if identity:
            brief += "\n" + _shortlists(conn, identity, fmt, spec.get("budget"),
                                        bool(spec.get("prefer_owned")))
    else:
        # Only Modern has an ingested metagame today. Every other constructed
        # format still has a real legality list and the role annotations, so
        # it falls back to those rather than to nothing -- a thinner anchor,
        # not an absent one.
        brief += "\n" + (_field_shortlists(conn, spec, fmt)
                         or _shortlists(conn, "", fmt, spec.get("budget"),
                                        bool(spec.get("prefer_owned"))))
    messages = [{"role": "user", "content": brief}]

    # TIMED, and printed. A build makes up to two sequential model calls, each
    # producing an 8k-token decklist, so "why did that take four minutes" is a
    # real question -- and it was unanswerable, because nothing recorded how
    # long any stage took. `docker compose logs web` now answers it.
    import time as _time
    t0 = _time.perf_counter()
    marks: list[tuple[str, float]] = []

    def _mark(stage: str) -> dict:
        at = _time.perf_counter() - t0
        prev = marks[-1][1] if marks else 0.0
        marks.append((stage, at))
        print(f"[build] {stage} at {at:6.1f}s (+{at - prev:5.1f}s)", flush=True)
        # `ms` rides along so the page can show the wait rather than only
        # naming it -- a stage label with no elapsed time reads as a hang.
        return {"stage": stage, "ms": round(at * 1000)}

    def _streamed():
        """Yield the model's chunks onward AND return the whole draft.

        The draft used to be `"".join(provider.stream(...))`, which buffers the
        entire call before the next stage is yielded -- so the page sat on
        "Drafting a list…" for minutes with nothing moving. The model genuinely
        needs that time; the UI was the part that was lying about it.
        """
        parts: list[str] = []
        for ev in events(provider, system, messages, MAX_DRAFT_TOKENS):
            if ev["type"] == "thinking":
                # The whole reason this exists. At effort=high the model
                # reasons for about a minute before the first card appears, so
                # the reasoning IS the wait -- showing the output text alone
                # left the page blank for 95% of the build.
                yield {"thinking": ev["text"]}
            else:
                parts.append(ev["text"])
                yield {"delta": ev["text"]}
        yield {"draft": "".join(parts)}

    yield _mark("drafting")
    draft = ""
    for ev in _streamed():
        if "draft" in ev:
            draft = ev["draft"]
        else:
            yield ev

    yield _mark("verifying")
    check = verify_draft(conn, spec, draft)
    if check["problems"]:
        yield _mark("revising") | {"problems": check["problems"]}
        messages += [
            {"role": "assistant", "content": draft},
            {"role": "user", "content":
                "The engine checked that list and found these problems:\n"
                + "\n".join(f"- {p}" for p in check["problems"])
                + "\n\nOutput the COMPLETE corrected decklist, same format, "
                  "nothing else."},
        ]
        # The revision streams too: it is a second full-length call, and going
        # quiet again on "revising" is the same dead air the first one had.
        for ev in _streamed():
            if "draft" in ev:
                draft = ev["draft"]
            else:
                yield ev
        check = verify_draft(conn, spec, draft)   # second draft lands as-is

    yield _mark("landing")
    name = (spec.get("name") or "").strip()
    result = E.import_text(conn, name or "New deck", fmt, _fenced(draft))
    if not name:
        # "Aurelia, Exemplar of Justice" names the deck "Aurelia" -- how the
        # pod already talks about it. Same rule the paste import uses. A
        # constructed deck has no commander to name it, so the theme does the
        # job; without that fallback every Modern build landed as "New deck".
        name = (result["commander"].split(",")[0] if result["commander"]
                else theme[:60])
        if name:
            conn.execute("UPDATE deck SET name=? WHERE id=?",
                         (name, result["deck_id"]))
    conn.execute("UPDATE deck SET source='llm' WHERE id=?", (result["deck_id"],))
    conn.commit()
    A.persist(conn, result["deck_id"], A.audit(conn, result["deck_id"]))

    print(f"[build] done in {_time.perf_counter() - t0:.1f}s "
          f"({' -> '.join(f'{n} {t:.0f}s' for n, t in marks)})", flush=True)
    yield {"stage": "done", "deck_id": result["deck_id"],
           "elapsed_ms": round((_time.perf_counter() - t0) * 1000),
           "name": conn.execute("SELECT name FROM deck WHERE id=?",
                                (result["deck_id"],)).fetchone()[0],
           "cards": result["cards"], "unresolved": result["unresolved"],
           "commander": result["commander"]}
