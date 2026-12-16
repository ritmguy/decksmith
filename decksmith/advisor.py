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
from typing import Callable, Iterator, Protocol

from . import prices

MAX_HISTORY = 20          # a chat drawer, not an archive
# `max_tokens` is a THINKING PLUS OUTPUT budget, and opus-5 is adaptive: one
# measured answer to "what should I add to fix the ramp band" spent 619 of its
# 1,310 output tokens on reasoning, and harder questions spend more. At 2,048
# a question that made the model think came back cut off MID-SENTENCE, with a
# clean `done` and no error -- the answer simply stopped, which reads as an
# advisor that has nothing more to say. The ceiling is not a target: the model
# still stops at `end_turn`, so raising it lengthens nothing and only stops
# starving the answer. Truncation is now also SAID rather than swallowed.
MAX_ANSWER_TOKENS = 6144
# A 100-line decklist is about 1,000 tokens. This is 16k because `max_tokens`
# is a THINKING PLUS OUTPUT budget and on opus-5 the thinking is most of it:
# MEASURED on an ordinary Meren brief, **4,338 of 5,174 output tokens were
# reasoning** -- 84% -- leaving 836 for the 76 cards it wrote. A harder brief
# (one that came out of the builder chat, with a real theme) thought for 117
# seconds, spent the whole 8,192 before writing a single card, and produced a
# message with a `thinking` block and no `text` block at all. The chain then
# read that as "this provider produced nothing", fell through to the next one,
# and told the player `groq produced no content` -- three layers away from the
# truth. The ceiling is not a target: the model still stops at `end_turn`.
# Build's one-shot draft is gone (brew-merge Stage B); this stays as the tool
# loop's per-call default (`tool_events`), which a Build-the-rest fill of ~37
# cards plus its reasoning needs just as much.
MAX_DRAFT_TOKENS = 16384

PREAMBLE = """\
You are Whetstone's deck advisor, talking to a player at their table.
A deck-analysis engine has already measured the deck below; its numbers,
baselines and findings are AUTHORITATIVE. Never contradict a measurement and
never invent one -- if the data cannot answer a question, say so plainly.

Ground rules:
- Answer in plain language for Magic players, not engineers. Be concise;
  a table question deserves a table-length answer.
- When the findings already name the problem, lead with them.
- NAME CARDS. When the deck needs something, say which cards, from the
  material below: the findings carry the engine's own picks (with prices and
  a `*owned*` mark), the upgrade plan is a costed list of swaps, and the
  candidate section is real cards, legal in this format and inside this
  deck's colours. Quote those before reaching for anything else. Cards from
  your own memory are allowed when nothing here fits, but say which are which
  -- the lists below are guaranteed to exist, and your recall is not.
- Never answer a "what should I add" question by pointing at the Add-a-card
  search. That box is for typing a name you have already been given; sending
  someone there instead of naming a card is refusing the question.
- The STATS line NAMES the population every baseline came from, and how many
  decks are in it, and it differs by format -- WotC precons and players' own
  decks for Commander, tournament decks for a constructed format. Cite the
  one it names; never assume precons. The figures are medians of a real
  population, not a target to worship.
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

    **`usage` is an optional ATTRIBUTE, not an event** (2026-09-15,
    `plans/multi-user.md` D15): a list that gains one `usage_row()`-shaped dict
    per finished model call. It cannot be an event: every consumer of
    `events()` treats a type it does not know as answer text, so a usage event
    would print into the Ask answer and be appended to a build's decklist --
    the trap `thinking` had to be kept off `delta` for. No method or signature
    changed, so guardrail 2 is not widened.

    **`tool_events` is the second widening** (2026-10-08, plans/brew.md D10,
    approved by Chris there): `tool_events(system, messages, tools,
    max_tokens)` over the provider-neutral transcript `tools.py` documents.
    Optional like `stream_events`; Brew is its only caller, and a provider
    without it is skipped by the whole-turn retry rather than broken. Both
    real providers implement it, each translating to its own dialect.
    """

    def stream(self, system: list[dict], messages: list[dict],
               max_tokens: int) -> Iterator[str]: ...


def usage_row(provider: str, model: str, input_tokens: int = 0,
              output_tokens: int = 0, cache_read: int = 0,
              cache_write: int = 0) -> dict:
    """What one model call spent. `input_tokens` EXCLUDES cache reads, which is
    Anthropic's own accounting; the OpenAI dialect counts cached tokens inside
    `prompt_tokens`, so that provider subtracts them to keep one meaning."""
    return {"provider": provider, "model": model,
            "input_tokens": int(input_tokens or 0), "output_tokens": int(output_tokens or 0),
            "cache_read": int(cache_read or 0), "cache_write": int(cache_write or 0)}


def answered_by(provider) -> str | None:
    """The model that gave `provider`'s last answer, for whatever keeps one.

    Read AFTER the call: in a fallback chain it is known only then. The last
    usage row names it; a server that reports no usage leaves the provider's
    own model, which a chain doesn't have, so there it is None rather than a
    guess."""
    rows = getattr(provider, "usage", None) or []
    return (rows[-1].get("model") if rows else None) or getattr(provider, "model", None)


def _anthropic_usage(model: str, message) -> dict:
    u = getattr(message, "usage", None)
    return usage_row("anthropic", model,
                     getattr(u, "input_tokens", 0), getattr(u, "output_tokens", 0),
                     getattr(u, "cache_read_input_tokens", 0),
                     getattr(u, "cache_creation_input_tokens", 0))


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

    `DECKSMITH_PROVIDERS=anthropic,openrouter` is a fallback chain, and
    `DECKSMITH_PROVIDERS=groq` a single provider. Unset means Anthropic. The
    singular `DECKSMITH_PROVIDER` is the same setting under an older name: it
    still works and is no longer documented, because with both set the plural
    wins and the other one silently does nothing.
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


def default_provider(effort: str | None = None, model: str | None = None) -> Provider:
    """The configured chain as one provider. Falls back in order.

    `effort` is per BUILD in Brew (plans/brew.md D12): Chris asked for "more
    thoughtful", so a brew turn runs at `high` by default while Ask stays at
    `DECKSMITH_CHAT_EFFORT`. None keeps the chat default, so every existing
    caller is unchanged. Only Anthropic has the knob; the OpenAI dialect's
    `reasoning_effort` exists on some models and is a 400 on others, so it is
    not sent -- the same posture that kept `include_usage` the only extra field.

    `model` is the Anthropic model for this call, when it is not the chat
    model: a note's writer is Sonnet and its checker Opus (game-memory D7,
    D31, D33). Other providers keep their own configured model.
    """
    usable = [name for name in chain() if configured(name)]
    if not usable:
        raise RuntimeError("no LLM provider is configured")
    made = [AnthropicProvider(model=model, effort=effort) if n == "anthropic"
            else OpenAICompatProvider(n) for n in usable]
    return made[0] if len(made) == 1 else FallbackProvider(made)


def tool_schemas(provider) -> list[dict]:
    """The Brew tool registry in the shape THIS provider reads.

    A `FallbackProvider` is never asked: the whole-turn retry hands the loop
    one concrete provider at a time, and each one names its own dialect.
    """
    from . import tools as T
    if getattr(provider, "tool_dialect", "anthropic") == "openai":
        return T.openai_tools()
    return T.anthropic_tools()


# What the chat model knows, as a date: anything printed after it is a card the
# model has never read. claude-opus-5's stated knowledge ends 2026-06-30. Until
# 2026-10-13 nothing said so -- the prompts only said "after your training" --
# and brew 218's model invented Alchemy "reversions" and could not find
# Reality Fracture (fra, 2026-10-02) by its set. `reach.card_info` and
# `reach.sets_since` read this. Override with the model, per deploy.
CHAT_CUTOFF = os.environ.get("DECKSMITH_CHAT_CUTOFF", "2026-06-30")


class AnthropicProvider:
    # Named, so a chain's failure reads "anthropic: overloaded_error" rather
    # than the class name, and so a Brew retry can say which provider it moved
    # to (`{"stage": "retry", "provider": ...}`).
    name = "anthropic"
    tool_dialect = "anthropic"

    def __init__(self, model: str | None = None, effort: str | None = None):
        # `DECKSMITH_MODEL_ANTHROPIC` since 2026-12-16, so every provider's
        # model is spelled one way; `DECKSMITH_CHAT_MODEL` is its older name.
        # `DECKSMITH_MODEL` is NOT read here any more: it is the annotation
        # model, and lowering it for a cheap card run also lowered chat.
        self.model = (model or os.environ.get("DECKSMITH_MODEL_ANTHROPIC")
                      or os.environ.get("DECKSMITH_CHAT_MODEL") or "claude-opus-5")
        # Chat wants latency more than depth; raise per-deploy if it reads thin.
        self.effort = effort or os.environ.get("DECKSMITH_CHAT_EFFORT", "medium")
        self.usage: list[dict] = []

    def _client(self):
        """One place the SDK client is made, so the tool seam's tests can hand
        it a recorded stream over a mock transport instead of the network."""
        import anthropic
        return anthropic.Anthropic()

    def stream(self, system: list[dict], messages: list[dict],
               max_tokens: int = MAX_ANSWER_TOKENS) -> Iterator[str]:
        client = self._client()
        # Thinking is omitted on purpose: on claude-opus-5 that means adaptive.
        with client.messages.stream(
                model=self.model, max_tokens=max_tokens,
                system=system, messages=messages,
                output_config={"effort": self.effort}) as s:
            yield from s.text_stream
            self.usage.append(_anthropic_usage(self.model, s.get_final_message()))

    def stream_events(self, system: list[dict], messages: list[dict],
                      max_tokens: int = MAX_ANSWER_TOKENS) -> Iterator[dict]:
        """The same call, with the thinking kept rather than filtered out.

        `text_stream` yields only `text_delta`; iterating the stream itself
        gives both, and `delta.type` says which. Nothing else about the request
        changes -- in particular the `thinking` parameter is still omitted, so
        opus-5 stays adaptive per guardrail 7.
        """
        client = self._client()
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
            final = s.get_final_message()
            self.usage.append(_anthropic_usage(self.model, final))
            # A cut-off answer that LOOKS finished is the worst of the three
            # outcomes: the stream ends cleanly, the drawer stops, and the
            # reader takes a half-sentence for the whole opinion. The engine
            # refuses to report noise; this is the same rule applied to the
            # part of the page a model writes.
            if getattr(final, "stop_reason", "") == "max_tokens":
                yield {"type": "truncated", "text": ""}

    # ------------------------------------------------------------ tool seam
    # plans/brew.md D10: Brew looks things up as the build goes, so the seam
    # grew a third optional method (Chris approved widening it there). The
    # transcript it reads is the provider-neutral one in `tools.py`.

    def tool_messages(self, messages: list[dict]) -> list[dict]:
        """The neutral transcript as Messages API turns. Pure, so testable.

        **Thinking blocks go back UNCHANGED, signatures included.** On
        claude-opus-5 thinking is adaptive (guardrail 7: the parameter is
        omitted), and a call that stops on `tool_use` must be continued with
        that assistant message's content exactly as it came -- a thinking block
        rebuilt from its text, or dropped, and the API refuses the
        continuation. So the neutral assistant message carries the provider's
        own content as an opaque `raw` this method alone reads, tagged with the
        provider AND the model: a signature is only good for the model that
        wrote it, and a turn retried on another provider starts over rather
        than inheriting someone else's blocks. Without `raw` (an earlier turn,
        stored without it) the message is rebuilt from its text and calls,
        which the API accepts for any turn but the one in progress.

        Consecutive tool results become ONE user message of `tool_result`
        blocks: the API wants every result for a parallel call in the message
        that answers it, and splitting them teaches the model to stop calling
        tools in parallel.
        """
        out: list[dict] = []
        for m in messages:
            role = m.get("role")
            if role == "user":
                out.append({"role": "user", "content": m.get("text") or ""})
            elif role == "assistant":
                raw = m.get("raw") or {}
                if raw.get("provider") == self.name and raw.get("model") == self.model \
                        and raw.get("content"):
                    content = list(raw["content"])
                else:
                    content = ([{"type": "text", "text": m["text"]}]
                               if (m.get("text") or "").strip() else [])
                    content += [{"type": "tool_use", "id": c["id"], "name": c["name"],
                                 "input": c.get("input") or {}}
                                for c in m.get("tool_calls") or []]
                if content:
                    out.append({"role": "assistant", "content": content})
            elif role == "tool":
                result = m.get("result")
                block = {"type": "tool_result", "tool_use_id": m["id"],
                         "content": json.dumps(result, ensure_ascii=False, default=str)}
                if isinstance(result, dict) and "error" in result:
                    block["is_error"] = True
                prev = out[-1] if out else None
                if prev and prev["role"] == "user" and isinstance(prev["content"], list):
                    prev["content"].append(block)
                else:
                    out.append({"role": "user", "content": [block]})
        return out

    def tool_events(self, system: list[dict], messages: list[dict],
                    tools: list[dict], max_tokens: int = MAX_DRAFT_TOKENS
                    ) -> Iterator[dict]:
        """One model call with tools, as the neutral events `tools.py` names.

        A `tool_call` is yielded when its block CLOSES, with the SDK's parsed
        input: arguments stream in as `input_json_delta` fragments, and the
        block-stop event carries the accumulated object, so nothing here
        re-implements the SDK's partial-JSON parser. Inputs are left to the
        server to buffer and validate (no `eager_input_streaming`): a propose
        of twenty cards arrives a few seconds later, but it arrives as valid
        JSON, and a half-parsed batch is the one input this loop cannot act on.

        `cache_control` at the top level caches the whole prefix of each call,
        and in a tool loop that is most of the next call: every lookup in a
        turn re-sends the system, the history and every earlier result.

        The final `stop` carries `raw`, this call's content blocks as plain
        dicts, for `tool_messages` to hand back on the continuation.
        """
        client = self._client()
        with client.messages.stream(
                model=self.model, max_tokens=max_tokens,
                system=system, messages=self.tool_messages(messages),
                tools=tools, cache_control={"type": "ephemeral"},
                output_config={"effort": self.effort}) as s:
            for event in s:
                kind = getattr(event, "type", None)
                if kind == "content_block_delta":
                    delta = event.delta
                    dt = getattr(delta, "type", "")
                    if dt == "text_delta" and delta.text:
                        yield {"type": "text", "text": delta.text}
                    elif dt == "thinking_delta" and delta.thinking:
                        # opus-5 sends a zero-length thinking delta beside a
                        # signature (measured, see docs/ask-and-builder.md);
                        # an empty event is noise on the wire.
                        yield {"type": "thinking", "text": delta.thinking}
                elif kind == "content_block_stop":
                    block = getattr(event, "content_block", None)
                    if getattr(block, "type", None) == "tool_use":
                        yield {"type": "tool_call", "id": block.id, "name": block.name,
                               "input": dict(block.input or {})}
            final = s.get_final_message()
            self.usage.append(_anthropic_usage(self.model, final))
        reason = getattr(final, "stop_reason", None) or "end_turn"
        if reason == "max_tokens":
            yield {"type": "truncated", "text": ""}
        yield {"type": "stop", "reason": reason,
               "raw": {"provider": self.name, "model": self.model,
                       "content": [b.to_dict(mode="json") for b in final.content]}}


class OpenAICompatProvider:
    """Every non-Anthropic provider, because they all speak one dialect.

    The seam stays one method (guardrail 2). Two things are LOST in the
    translation and that is accepted, not worked around: the system blocks
    collapse to a single string, and `cache_control` has no equivalent
    anywhere in this dialect, so it is dropped. A deck context costs full
    price on these providers -- which is one more reason Anthropic stays
    first in the default chain.
    """

    tool_dialect = "openai"

    def __init__(self, name: str, model: str | None = None):
        if name not in OPENAI_COMPAT:
            raise ValueError(f"unknown provider {name!r}")
        self.name = name
        key_env, base = OPENAI_COMPAT[name]
        self.base = (os.environ.get("OPENAI_BASE_URL") if name == "openai" else "") or base
        self.key = os.environ.get(key_env) or "no-key"   # local servers need none
        # Its own model or nothing. There is no sane default: `claude-opus-5`
        # is not a model groq serves. Until 2026-12-16 this fell back to
        # `DECKSMITH_CHAT_MODEL`, which holds Claude's name, so a forgotten
        # model was sent as Claude's and came back as the provider's 404
        # instead of the sentence below.
        self.model = model or os.environ.get(f"DECKSMITH_MODEL_{name.upper()}") or ""
        if not self.model:
            raise ValueError(
                f"{name} needs a model: set DECKSMITH_MODEL_{name.upper()}")
        self.usage: list[dict] = []

    def _usage_of(self, chunk) -> dict | None:
        """The `usage` a chunk carries, if any. Asked for with
        `stream_options.include_usage`; it arrives on a final chunk whose
        `choices` is EMPTY -- which the delta parse below skips as a keepalive,
        so it has to be read before that. Some servers repeat a cumulative
        usage on every chunk, so the caller keeps only the last one."""
        u = chunk.get("usage") if isinstance(chunk, dict) else None
        if not isinstance(u, dict):
            return None
        cached = int((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        return usage_row(self.name, self.model,
                         max(int(u.get("prompt_tokens") or 0) - cached, 0),
                         u.get("completion_tokens"), cached, 0)

    def payload(self, system: list[dict], messages: list[dict],
                max_tokens: int) -> dict:
        """The request body. Pure, so the translation is testable offline."""
        joined = "\n\n".join(b.get("text", "") for b in system if b.get("text"))
        out = [{"role": "system", "content": joined}] if joined else []
        out += [{"role": m["role"], "content": m["content"]} for m in messages]
        # `include_usage` is the one field here beyond the minimum: without it
        # a streamed call reports no token counts at all (D15). UNVERIFIED
        # against a live non-OpenAI server as of 2026-09-15 -- a local server
        # that rejects unknown fields will fail here, loudly, on the first call.
        return {"model": self.model, "max_tokens": max_tokens,
                "messages": out, "stream": True,
                "stream_options": {"include_usage": True}}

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
            last: list[dict] = []
            try:
                for line in r.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    body = line[5:].strip()
                    if body == "[DONE]":
                        return
                    try:
                        chunk = json.loads(body)
                    except json.JSONDecodeError:
                        continue
                    if (u := self._usage_of(chunk)):
                        last[:] = [u]
                    try:
                        delta = chunk["choices"][0]["delta"]
                    except (KeyError, IndexError, TypeError):
                        continue          # keepalives and non-content frames
                    if delta.get("content"):
                        yield delta["content"]
            finally:
                self.usage.extend(last)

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
            last: list[dict] = []
            try:
                for line in r.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    body = line[5:].strip()
                    if body == "[DONE]":
                        return
                    try:
                        chunk = json.loads(body)
                    except json.JSONDecodeError:
                        continue
                    if (u := self._usage_of(chunk)):
                        last[:] = [u]
                    try:
                        delta = chunk["choices"][0]["delta"]
                    except (KeyError, IndexError, TypeError):
                        continue          # keepalives and non-content frames
                    if delta.get("reasoning"):
                        yield {"type": "thinking", "text": delta["reasoning"]}
                    if delta.get("content"):
                        yield {"type": "text", "text": delta["content"]}
            finally:
                self.usage.extend(last)

    # ------------------------------------------------------------ tool seam

    @staticmethod
    def tool_messages(messages: list[dict]) -> list[dict]:
        """The neutral transcript in chat-completions shape. Pure.

        Arguments go back as a JSON STRING, which is what the dialect sends
        and what every server in `OPENAI_COMPAT` expects to receive. An
        assistant turn that only called tools has `content: null`, the
        dialect's own spelling of "said nothing". `raw` is ignored: it belongs
        to whichever provider wrote it, and nothing in this dialect needs a
        signature handed back.
        """
        out: list[dict] = []
        for m in messages:
            role = m.get("role")
            if role == "user":
                out.append({"role": "user", "content": m.get("text") or ""})
            elif role == "assistant":
                calls = [{"id": c["id"], "type": "function",
                          "function": {"name": c["name"],
                                       "arguments": json.dumps(c.get("input") or {},
                                                               ensure_ascii=False)}}
                         for c in m.get("tool_calls") or []]
                text = m.get("text") or ""
                if not calls and not text.strip():
                    continue
                msg = {"role": "assistant", "content": text if text.strip() else None}
                if calls:
                    msg["tool_calls"] = calls
                out.append(msg)
            elif role == "tool":
                out.append({"role": "tool", "tool_call_id": m["id"],
                            "content": json.dumps(m.get("result"), ensure_ascii=False,
                                                  default=str)})
        return out

    def tool_payload(self, system: list[dict], messages: list[dict],
                     tools: list[dict], max_tokens: int) -> dict:
        """`payload` plus `tools`: the system flattens exactly as it does for
        Ask, so the two paths cannot drift on what this dialect loses."""
        body = self.payload(system, [], max_tokens)
        body["messages"] += self.tool_messages(messages)
        body["tools"] = tools
        return body

    def tool_events(self, system: list[dict], messages: list[dict],
                    tools: list[dict], max_tokens: int = MAX_DRAFT_TOKENS
                    ) -> Iterator[dict]:
        """One call with tools, as the neutral events `tools.py` names."""
        import httpx2 as httpx
        with httpx.stream(
                "POST", f"{self.base.rstrip('/')}/chat/completions",
                json=self.tool_payload(system, messages, tools, max_tokens),
                headers={"Authorization": f"Bearer {self.key}",
                         "Content-Type": "application/json"},
                timeout=httpx.Timeout(600.0, connect=10.0)) as r:
            if r.status_code >= 400:
                r.read()
                raise RuntimeError(f"{self.name}: {r.status_code} {r.text[:200]}")
            last: list[dict] = []
            try:
                yield from self._tool_stream(r.iter_lines(), last)
            finally:
                self.usage.extend(last)

    def _tool_stream(self, lines, last: list[dict]) -> Iterator[dict]:
        """Parse one streamed chat completion that may call tools.

        **Arguments arrive in fragments keyed by `index`**, not by id: the
        first fragment of a call carries its `id` and `function.name`, the
        rest carry only `index` and another slice of the `arguments` string.
        So calls are assembled per index and parsed only once the stream has
        finished -- a fragment is not JSON, and parsing early is how a
        half-written `{"card": "The Th` reaches a tool. A server that sends a
        whole call in one chunk, or (some local servers) arguments as an
        object rather than a string, lands in the same slot.

        Arguments that still do not parse come back on the `tool_call` as an
        `error`, so the loop can answer the model "your arguments were not
        valid JSON" rather than run a tool on a guess. The finish reason is
        read but not trusted for tool use: several servers say `stop` on a
        message that made calls, so having calls IS the tool-use signal.

        `reasoning` (groq, OpenRouter) and `reasoning_content` (DeepSeek and
        vLLM's spelling) both map to thinking, never to text.
        """
        calls: dict[int, dict] = {}
        finish = None
        for line in lines:
            if not line.startswith("data:"):
                continue
            body = line[5:].strip()
            if body == "[DONE]":
                break
            try:
                chunk = json.loads(body)
            except json.JSONDecodeError:
                continue
            if (u := self._usage_of(chunk)):
                last[:] = [u]
            try:
                choice = chunk["choices"][0]
            except (KeyError, IndexError, TypeError):
                continue          # keepalives, and the usage-only final chunk
            delta = choice.get("delta") or {}
            thought = delta.get("reasoning") or delta.get("reasoning_content")
            if thought:
                yield {"type": "thinking", "text": thought}
            if delta.get("content"):
                yield {"type": "text", "text": delta["content"]}
            for pos, tc in enumerate(delta.get("tool_calls") or []):
                slot = calls.setdefault(tc.get("index", pos),
                                        {"id": "", "name": "", "args": ""})
                if tc.get("id"):
                    slot["id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name") and not slot["name"]:
                    slot["name"] = fn["name"]
                args = fn.get("arguments")
                if isinstance(args, dict):
                    slot["args"] = json.dumps(args)
                elif args:
                    slot["args"] += args
            if choice.get("finish_reason"):
                finish = choice["finish_reason"]
        for i in sorted(calls):
            slot = calls[i]
            ev = {"type": "tool_call", "id": slot["id"] or f"call_{i}",
                  "name": slot["name"], "input": {}}
            try:
                parsed = json.loads(slot["args"] or "{}")
                if not isinstance(parsed, dict):
                    raise ValueError("arguments are not an object")
                ev["input"] = parsed
            except ValueError as e:
                ev["error"] = (f"the arguments were not valid JSON ({e}): "
                               f"{slot['args'][:200]}")
            yield ev
        if finish == "length":
            yield {"type": "truncated", "text": ""}
        yield {"type": "stop",
               "reason": ("max_tokens" if finish == "length" else
                          "tool_use" if calls else "end_turn")}


class FallbackProvider:
    """Try each provider in turn, but only until the first token.

    Once text has reached the reader, silently restarting on another provider
    would splice two different answers together mid-sentence. So a failure
    after the stream has started propagates; only a failure BEFORE it falls
    through to the next provider. That is the whole subtlety here.
    """

    def __init__(self, providers: list[Provider]):
        self.providers = providers
        # Every call any provider in the chain FINISHED, including one that
        # then counted as a failure -- a reasoning model that spent its whole
        # budget and produced no content still spent it.
        self.usage: list[dict] = []

    def _collect(self, provider: Provider, before: int) -> None:
        self.usage.extend(getattr(provider, "usage", [])[before:])

    def stream_events(self, system: list[dict], messages: list[dict],
                      max_tokens: int = MAX_ANSWER_TOKENS) -> Iterator[dict]:
        """Same fall-through rule, applied to TEXT only.

        `started` deliberately ignores thinking. The rule exists so a failure
        after text has reached the reader cannot splice two different answers
        together mid-sentence -- and thinking is not the answer. A provider
        that reasons for a minute and then 500s has shown the reader nothing to
        splice, so falling through to the next one is still correct.
        """
        # EVERY failure is reported, in order, not just the last one. Keeping
        # only the last meant a chain of [anthropic, groq] answered a real
        # Anthropic failure with "groq produced no content" -- naming the
        # fallback while discarding the primary's reason, which is the one
        # worth reading. That cost a debugging session.
        fails: list[str] = []
        for provider in self.providers:
            started = False
            name = getattr(provider, "name", type(provider).__name__)
            before = len(getattr(provider, "usage", []))
            try:
                for ev in events(provider, system, messages, max_tokens):
                    started = started or ev.get("type") == "text"
                    yield ev
            except Exception as e:
                if started:
                    raise
                fails.append(f"{name}: {e}")
                continue
            finally:
                self._collect(provider, before)
            if started:
                return
            fails.append(f"{name}: produced no content")
        raise RuntimeError("; ".join(fails) or "no provider produced an answer")

    def stream(self, system: list[dict], messages: list[dict],
               max_tokens: int = MAX_ANSWER_TOKENS) -> Iterator[str]:
        # Every failure, in order -- see `stream_events`. Keeping only the last
        # answered a real Anthropic failure with "groq produced no content".
        fails: list[str] = []
        for provider in self.providers:
            started = False
            name = getattr(provider, "name", type(provider).__name__)
            before = len(getattr(provider, "usage", []))
            try:
                for chunk in provider.stream(system, messages, max_tokens):
                    started = True
                    yield chunk
            except Exception as e:
                if started:
                    raise
                fails.append(f"{name}: {e}")
                continue
            finally:
                self._collect(provider, before)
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
            fails.append(f"{name}: produced no content")
        raise RuntimeError("; ".join(fails) or "no provider produced an answer")

    def whole(self, attempt: Callable[[Provider], Iterator[dict]]) -> Iterator[dict]:
        """Run a WHOLE unit of work on each provider in turn (plans/brew.md D10).

        The opposite rule to `stream_events`, and deliberately a separate
        method rather than a flag on it: Ask and the brief still fall through
        only before their first text, because restarting there would splice
        two answers. A Brew turn can fall through at ANY point, because of how
        it is built: every lookup is read-only and every write is applied
        after the turn finishes, so a turn that dies on its fourth lookup has
        changed nothing, and running it again from the top on the next
        provider repeats questions, never edits.

        `attempt(provider)` is a generator of SSE dicts that RETURNS its
        result; that value is returned from here. When a failed attempt had
        already shown anything -- text, reasoning or a lookup line -- the page
        is told `{"stage": "retry", "provider": <next>}` so it can throw that
        partial turn away before the next one arrives; text is the case the
        page cannot otherwise detect, and stale lookup lines would read as the
        new attempt's. Every provider's failure is kept, in order, for the
        same reason as above. Usage from every attempt is collected here,
        failed ones too: they still spent tokens.
        """
        fails: list[str] = []
        for i, provider in enumerate(self.providers):
            name = getattr(provider, "name", type(provider).__name__)
            before = len(getattr(provider, "usage", []))
            shown = False
            gen = attempt(provider)
            try:
                while True:
                    try:
                        ev = next(gen)
                    except StopIteration as done:
                        return done.value
                    shown = True
                    yield ev
            except Exception as e:
                fails.append(f"{name}: {e}")
                if shown and i + 1 < len(self.providers):
                    nxt = self.providers[i + 1]
                    yield {"stage": "retry",
                           "provider": getattr(nxt, "name", type(nxt).__name__)}
            finally:
                gen.close()
                self._collect(provider, before)
        raise RuntimeError("; ".join(fails) or "no provider could run the turn")


def whole_turn(provider: Provider,
               attempt: Callable[[Provider], Iterator[dict]]) -> Iterator[dict]:
    """`FallbackProvider.whole` for any provider: a chain retries the whole
    attempt down its providers; a single provider runs it once and a failure
    propagates. Returns what the successful attempt returned."""
    whole = getattr(provider, "whole", None)
    if whole is not None:
        return (yield from whole(attempt))
    return (yield from attempt(provider))


# ---------------------------------------------------------------- context

def _payload_text(kind: str, payload: dict, pad: str = "    ",
                  mkt: prices.Market = prices.USD) -> list[str]:
    """A finding's payload as lines the model can quote back.

    **The bug this exists to end.** `deck_context` used to pass a finding's
    `claim` and `note` and drop the payload, so the advisor was handed "the
    mana plan: swap in with 5 lands for $0.00" WITH THE FIVE LANDS DELETED --
    the engine had already named them, priced them, marked the three this
    player owns and said which card each one cuts. Asked what to add, the
    model had nothing to answer with and the preamble told it to point at the
    search box. It was not being cagey; it had been handed an empty hand.

    Four kinds, the same four `findings.py` renders, so anything that module
    can emit arrives here already shaped -- and `upgrade_lists()` returns the
    `card_list` kind too, which is why the upgrade plan reuses this.
    """
    out: list[str] = []
    if kind == "card_list":
        for c in payload.get("cards") or []:
            bits = [c["name"]]
            if c.get("price"):
                bits.append(mkt.money(c["price"]))
            if c.get("owned"):
                bits.append("*owned*")
            if c.get("tag"):
                bits.append(f"({c['tag']})")
            line = " ".join(bits)
            if c.get("detail"):
                line += f" — {c['detail']}"
            out.append(pad + line)
    elif kind == "table":
        cols = payload.get("columns") or []
        if cols:
            out.append(pad + " · ".join(cols))
        for r in payload.get("rows") or []:
            out.append(pad + " · ".join(str(x) for x in r))
    elif kind == "bands":
        for r in payload.get("rows") or []:
            band = (f"band {r['low']}-{r['high']}" if r.get("high") is not None
                    else f"at least {r.get('low')}")
            out.append(f"{pad}{r['label']} {r['value']} — {band}"
                       f" ({r.get('status', 'ok')})" + _magnitude_text(r.get("magnitude")))
    elif kind == "prose":
        out += [pad + b for b in (payload.get("bullets") or [])]
    return out


def _magnitude_text(m: dict | None) -> str:
    """A band row's magnitude, in the words the band meter prints.

    The deck page prints "N mana from M · E another way, U unknown" beside a
    band since magnitude shipped; the advisor's copy of the same row dropped
    it, so asked "is my ramp enough" the model had a card count and no idea
    what those cards produce. The remainder is NEVER omitted, zeros included:
    `magnitude.role_magnitude` warns that a caller printing `units` without
    `elsewhere` and `unknown` is printing a floor as a total, and a model is
    the reader least able to spot that.
    """
    if not m:
        return ""
    rest = (f"({m.get('elsewhere') or 0} another way, "
            f"{m.get('unknown') or 0} unknown)")
    units = m.get("units")
    if units is None:
        return f" · nothing measurable {rest}"
    n = str(int(units)) if float(units).is_integer() else f"{units:.1f}"
    return f" · {n} {m.get('unit') or 'units'} from {m.get('cards') or 0} cards {rest}"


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
    from . import formats as FMT
    has_commander = FMT.get(deck["format"]).has_commander
    mkt = prices.market(conn)

    # The bracket in ONE spelling (S9). This printed the raw column, so a clean
    # list read "detected bracket 1" to the model while the deck header and the
    # upgrade warning said "1-2" -- and the model repeated the "1" back to a
    # player looking at "1-2". Commander-only (S11): a deck audited as
    # Commander and since switched keeps its old column until the next audit.
    label = A.bracket_label(deck["detected_bracket"]) if has_commander else None
    out = [f"DECK: {deck['name']} — {deck['format']}, identity {identity or 'colourless'},"
           f" {st['size']} cards"
           + (f", detected bracket {label}" if label else "")]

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
               # Salt is a Commander judgement (the EDHREC salt score, S11):
               # nothing measures it in a 60-card format, and a "salt 0.4 vs
               # 0.3" line invited the model to comment on it anyway.
               + (f"salt {st['salt']:.1f} vs {base['salt']:.1f} · "
                  if has_commander else "")
               + f"combos {st['combos']}")

    # Constructed role bands are read per archetype, so which archetype the
    # engine matched is part of the grounding, not trivia: the bands quoted in
    # the findings below are that archetype's and no other's.
    from . import archetypes as AR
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
        out.append("\nAUDIT FINDINGS (authoritative). Indented lines under a "
                   "finding are the engine's own evidence -- named cards, "
                   "prices, bands -- and may be quoted as measurements:")
        for f in findings:
            payload = f.get("payload") or {}
            note = payload.get("note")
            out.append(f"- [{f['severity']}/{f['layer']}] {f['code']}: {f['claim']}"
                       + (f" ({note})" if note else ""))
            out += _payload_text(f.get("kind") or "prose", payload, mkt=mkt)
    elif F.runs(conn, deck_id):
        out.append("\nAUDIT FINDINGS: none — the deck WAS checked and every "
                   "measurement came back inside its band. This is a clean "
                   "result, not a missing one.")
    else:
        out.append("\nAUDIT FINDINGS: none — the deck has not been checked yet.")

    # The engine's own recommendations, which the Upgrades tab already draws
    # and the advisor could not see. `upgrade.plan()` is not a finding -- it
    # optimises across every recommendation rather than reporting one -- so it
    # never reached the grounding document, and the advisor answered "what
    # should I add" without the costed list of exactly that sitting one tab
    # away. 0.04-0.27s measured on decks 197 and 196.
    from . import upgrade as U
    try:
        blocks = F.upgrade_lists(U.plan(conn, deck_id))
    except Exception:                 # advice must survive a planner that cannot
        blocks = []
    if blocks:
        out.append("\nTHE ENGINE'S UPGRADE PLAN for this deck (what the "
                   "Upgrades tab shows; prices are what an addition costs "
                   "after any swap):")
        for b in blocks:
            out.append(f"{b['title']}"
                       + (f" — {b['note']}" if b.get("note") else "") + ":")
            out += _payload_text(b["kind"], b, pad="  ", mkt=mkt)

    # The deck's results from the member's own MTGA logs (plans/brew-import.md
    # D57, D59): the deck page's "on MTGA" line, said to Ask as well, so "how
    # is this deck doing?" is answered from what was played, by version.
    from . import arenalog as AL
    try:
        mt = AL.for_deck(conn, deck_id)
    except sqlite3.OperationalError:
        mt = None
    if mt:
        n = mt["matches"]
        out.append(f"\nON MTGA (the player's own uploaded logs): {n} match{'es' if n != 1 else ''}, "
                   f"won {mt['wins']}, lost {mt['losses']}"
                   + (f"; game win rate {mt['win_rate'] * 100:.0f}%" if mt["reliable"] else
                      f" -- too few games for a win rate (it needs {mt['min_games']})"))
        for v in mt["versions"]:
            out.append(f"- as {v['label']}: {v['matches']} played, won {v['wins']}")
        if mt["behind"]:
            out.append(f"- MTGA STILL HAS AN OLDER LIST: last played as "
                       f"\"{mt['behind']['label']}\"; changes since have not been played there.")
        met: dict[str, int] = {}
        for r in mt["recent"]:
            if r["opponent"]:
                met[r["opponent"]] = met.get(r["opponent"], 0) + 1
        if met:
            out.append("- opponents in its recent matches: "
                       + ", ".join(f"{k} {v}" for k, v in sorted(met.items(), key=lambda kv: -kv[1])))

    # This deck's checked notes from the member's game reviews, with the
    # engine's count (plans/game-memory.md B5: K1 c, K2 a). Outside the block
    # above on purpose: a note is filed by its game, not by `for_deck`.
    from . import gamenotes as GN
    out += GN.recall_lines(conn, [f"deck:{deck_id}"])

    out.append("\nCARDS:")
    for g in groups(cards):
        out.append(f"{g['label']} ({g['n']}):")
        for c in g["cards"]:
            roles = f" [{', '.join(c['roles'])}]" if c.get("roles") else ""
            qty = f"{c['quantity']}x " if c["quantity"] > 1 else ""
            cost = f" {c['mana_cost']}" if c.get("mana_cost") else ""
            out.append(f"  {qty}{c['name']}{cost}{roles}")
    return "\n".join(out)


def corpus_context(conn: sqlite3.Connection, deck_id: int) -> str:
    """Cards that are NOT in this deck -- what the field plays and what the
    corpus holds, filtered to this deck's format and colours.

    The counterpart to `deck_context`, and deliberately a second function:
    that one is everything true about the deck in front of the player, this
    is everything the advisor may reach for outside it. The guarantees differ
    -- there a measurement, here an existence proof -- and blurring them is
    how "the engine measured 462 decks" turns into a card the model invented.

    **Why this exists.** The one-shot Build path had these anchors from the
    day it shipped -- role shortlists for the corpus, the field's play rates
    for the metagame -- and they were the reason a drafted 100-card deck
    resolved. The ASK path had neither. It could see one deck and nothing else in a
    38,000-card corpus, which is why a question as ordinary as "what fixes
    the ramp gap" came back as a pointer to the search box: the model was not
    holding a single card it could name. 0.3s measured, and it is a cached
    system block, so a follow-up question re-reads it at cache rates.
    """
    from . import audit as A, edit as E, archetypes as AR, formats as FMT
    from . import sideboard as S

    deck = conn.execute("SELECT * FROM deck WHERE id=?", (deck_id,)).fetchone()
    if not deck:
        raise ValueError(f"no deck {deck_id}")
    fmt = deck["format"]
    identity = "".join(sorted(A.deck_identity(conn, deck_id),
                              key=lambda c: "WUBRG".index(c)))
    have = {c["name"] for c in E.cards(conn, deck_id)}
    out: list[str] = []

    # What this deck's own archetype actually plays. Only for FIELD formats
    # with a match: a Commander deck has no archetype and format-wide play
    # rates for a constructed deck describe every deck and none of them --
    # the same reason the role bands refuse to be read format-wide.
    if FMT.get(fmt).population == FMT.FIELD:
        cls = AR.classify_deck(conn, deck_id, fmt)
        if cls["kind"] in ("archetype", "declared"):
            arch = cls["archetype"]
            for zone, label, limit in (("main", "MAIN", 40), ("side", "SIDE", 15)):
                prof = S.profile(conn, arch, fmt, limit=limit, zone=zone)
                if not prof["cards"]:
                    continue
                if zone == "main":
                    out.append(
                        f"\nWHAT {arch.upper()} ACTUALLY PLAYS across "
                        f"{prof['decks']} ingested tournament decks (share of "
                        f"those decks, average copies; `*have*` marks what "
                        f"this deck already runs, so the rest is what it is "
                        f"missing):")
                out.append(f"{label}: " + "; ".join(
                    f"{c['name']} {c['share'] * 100:.0f}% x{c['avg_copies']:g}"
                    + (" *have*" if c["name"] in have else "")
                    for c in prof["cards"]))
                if zone == "main" and not prof["reliable"]:
                    out.append(f"(only {prof['decks']} decks of this archetype "
                               "are held — a sketch, not a consensus)")

    # The role shortlists, filtered to the deck's OWN colours. A Jeskai deck
    # asking what to add wants Jeskai answers; Build the rest passes a
    # commander's identity for the same reason, and a constructed deck's
    # measured identity does the same job. `shortlist.shortlists` is Build's
    # block moved byte for byte (brew-merge E2), so Ask reads what it always
    # read now that Build's copy is gone (Stage B, 2026-11-05).
    from . import shortlist as SL
    block = SL.shortlists(conn, identity, fmt, None, False)
    if block:
        out.append(block)
    return "\n".join(out).strip()


# A one-word name must be long enough not to be ordinary English. The corpus
# holds cards called "Fire", "Sear", "Negate", "Abrade", "Get Out" and
# "Plains", and a question is a sentence -- matching those on sight would put
# a card's rules text under half the questions ever asked. Eight characters
# keeps Slagstorm, Omniscience and Fountainport and drops the rest; multi-word
# windows are matched at any length, because "get out" appearing verbatim in a
# question about a deck that runs Get Out is usually about the card.
_SOLO_NAME_CHARS = 8
_NAME_WINDOW = 6          # "The Legend of Roku // Avatar Roku" is the long tail
_MAX_MENTIONS = 6         # a bounded block; a question naming 20 cards is a list


def _legality_across(pairs: str | None, keys: list[str]) -> str:
    """`commander:legal,modern:banned,...` -> one clause grouped by status.

    Grouped rather than listed per format so eight formats cost one line:
    "legal in commander, brawl, legacy, vintage; banned in modern; not legal in
    standard, pioneer, pauper". Statuses keep the format table's order.
    """
    status: dict[str, str] = {}
    for pair in (pairs or "").split(","):
        if ":" in pair:
            f, s = pair.split(":", 1)
            status[f] = s
    if not status:
        return "legality not listed"
    groups: dict[str, list[str]] = {}
    for k in keys:
        if k in status:
            groups.setdefault(status[k], []).append(k)
    words = {"legal": "LEGAL in", "restricted": "restricted in",
             "banned": "BANNED in", "not_legal": "NOT LEGAL in"}
    return "; ".join(f"{words.get(s, s + ' in')} {', '.join(fs)}"
                     for s in ("legal", "restricted", "banned", "not_legal")
                     if (fs := groups.get(s)))


def mentioned_cards(conn: sqlite3.Connection, question: str, *,
                    fmt: str = "", deck_id: int | None = None) -> str:
    """Cards NAMED IN THE QUESTION, looked up in the corpus.

    **The gap this closes.** Asked "strike it rich?", the advisor answered
    "it's not Standard-legal (Kaldheim is long rotated)" -- correct, and taken
    entirely from the model's own weights while the engine's `legality` table
    sat one query away. That is the house rule inverted: the model explained
    and the engine did not measure. A rotating format is exactly where a
    recalled legality is worth nothing, and it is the reason a real
    conversation contains the sentence "I've already been wrong once here".

    Resolution is exact, not fuzzy: `scanner.vocabulary()` is the same closed
    set of 37,471 playable names a scan is matched into (tokens excluded, so
    "Treasure" and "Clue" cannot resolve), and this walks the question's word
    windows against it longest-first. A miss costs nothing; a false positive
    costs a few tokens of context the model is free to ignore, which is why
    the threshold above leans generous rather than clever.
    """
    from . import cardtext as CT
    from . import legality as LG
    from .annotate import SEEN, active_version
    from .scanner import normalise, vocabulary

    if deck_id is not None and not fmt:
        row = conn.execute("SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()
        fmt = row["format"] if row else ""
    exact: dict[str, tuple[str, str]] = {}
    for key, name, oid in vocabulary(conn).keys:
        exact.setdefault(key, (name, oid))

    words = normalise(question).split()
    found: dict[str, str] = {}                       # oracle_id -> name
    i = 0
    while i < len(words) and len(found) < _MAX_MENTIONS:
        for n in range(min(_NAME_WINDOW, len(words) - i), 0, -1):
            if n == 1 and len(words[i]) < _SOLO_NAME_CHARS:
                continue
            hit = exact.get(" ".join(words[i:i + n]))
            if hit:
                found[hit[1]] = hit[0]
                i += n - 1
                break
        i += 1
    if not found:
        return ""

    oids = list(found)
    marks = ",".join("?" * len(oids))
    ver = active_version(conn)
    roles: dict[str, list[str]] = {}
    for oid, pred in conn.execute(
            f"""SELECT oracle_id, predicate FROM card_predicate
                WHERE version=? AND oracle_id IN ({marks})""", [ver, *oids]):
        if pred != SEEN:
            roles.setdefault(oid, []).append(pred)
    have = set() if deck_id is None else {r[0] for r in conn.execute(
        f"""SELECT oracle_id FROM deck_card
            WHERE deck_id=? AND oracle_id IN ({marks})""", [deck_id, *oids])}

    # A previewed card reads `not_legal` in every format until its set is out,
    # and this block's own header tells the model these lines OVERRIDE what it
    # remembers -- so the old rendering taught it that a real card, printed in
    # eleven days, was not legal. 468 cards read that way on 2026-09-21.
    future = LG.unreleased(conn, oids)

    # WITH NO FORMAT, EVERY FORMAT. The brief conversation has no deck and so
    # no format, and this used to run the single-format query with `fmt=""`:
    # no legality row matches the empty string, so every card named in a brief
    # came back "NOT LEGAL in " -- Sol Ring, Lightning Bolt, basic lands --
    # under a header telling the model these override its memory. A brief is
    # where the format gets CHOSEN, and "is Strike It Rich still in Standard"
    # is a brief-time question, so dropping legality would hand that answer
    # back to the weights. Instead a lookup with no format reads the format
    # table's own list for each format the app builds.
    from . import formats as FM
    keys = list(FM.FORMATS)
    if fmt:
        out = ["CARDS NAMED IN THE QUESTION, looked up in the corpus. Legality is "
               "the format's own list and the price is the cheapest printing, so "
               "these are MEASUREMENTS: they override anything you remember about "
               "these cards, and a rotating format is exactly where your memory is "
               "worth least."]
        legal_sql = ("(SELECT l.status FROM legality l WHERE l.oracle_id=c.oracle_id"
                     " AND l.format=?)")
        args = [fmt, *oids]
    else:
        out = ["CARDS NAMED IN THE CONVERSATION, looked up in the corpus. No format "
               "is settled yet, so legality is listed for every format this app "
               "builds, each from that format's own list; the price is the "
               "cheapest printing. These are MEASUREMENTS: they override anything "
               "you remember about these cards, and a rotating format is exactly "
               "where your memory is worth least."]
        legal_sql = (f"(SELECT group_concat(l.format || ':' || l.status) FROM legality l"
                     f" WHERE l.oracle_id=c.oracle_id"
                     f" AND l.format IN ({','.join('?' * len(keys))}))")
        args = [*keys, *oids]
    mkt = prices.market(conn)
    for r in conn.execute(
            # Faces when the card has no text or cost of its own: 3,221 cards
            # keep theirs only in `card_face`, and the model was being sent a
            # double-faced card as a name and a type line (first-look).
            f"""SELECT c.oracle_id, c.name, {CT.cost_sql("c")} AS mana_cost, c.type_line,
                       {CT.text_sql("c", names=True)} AS oracle_text,
                       {legal_sql} AS legal,
                       {prices.cheapest_sql(mkt, "c.oracle_id")} AS price
                FROM card c WHERE c.oracle_id IN ({marks})""", args):
        bits = [r["name"]]
        if r["mana_cost"]:
            bits.append(r["mana_cost"])
        bits.append(r["type_line"] or "")
        if r["oracle_id"] in future:
            # Said once, not per format: "not legal in standard, pioneer,
            # modern" about an unreleased card is eight wrong answers, and
            # WHEN it lands is the only thing a legality lookup can honestly
            # report about it.
            bits.append(f"not released until {future[r['oracle_id']]}"
                        + (f", so NOT YET LEGAL in {fmt}" if fmt else ""))
        elif fmt:
            # A missing row is a gap in the corpus, not a ruling -- the same
            # posture `legality.problems` takes -- so it is never "NOT LEGAL".
            legal = r["legal"]
            bits.append(f"legality in {fmt} not listed" if not legal else
                        f"{'LEGAL' if legal == 'legal' else 'NOT LEGAL'} in {fmt}"
                        + (f" ({legal})" if legal not in ("legal", "not_legal") else ""))
        else:
            bits.append(_legality_across(r["legal"], keys))
        if r["price"]:
            bits.append(mkt.money(r["price"]))
        if deck_id is not None:
            bits.append("already in this deck" if r["oracle_id"] in have
                        else "not in this deck")
        if roles.get(r["oracle_id"]):
            bits.append("roles: " + ", ".join(sorted(roles[r["oracle_id"]])))
        out.append("- " + " — ".join(b for b in bits if b))
        if r["oracle_text"]:
            out.append("    " + " / ".join(r["oracle_text"].splitlines()))
    return "\n".join(out)


# -------------------------------------------------------------------- ask

def ask(conn: sqlite3.Connection, deck_id: int, question: str,
        history: list[dict] | None = None,
        provider: Provider | None = None) -> Iterator[str]:
    """Stream an answer about one deck, as text: ONE call over the context,
    no lookups and no handoff.

    The plain one, for anything that only wants the answer. The deck page's
    Ask is `ask_events`, which runs on the engine's tool loop (brew-merge M4).
    """
    provider, system, messages = _ask_setup(conn, deck_id, question, history,
                                            provider)
    return provider.stream(system, messages, MAX_ANSWER_TOKENS)


def ask_events(conn: sqlite3.Connection, deck_id: int, question: str,
               history: list[dict] | None = None,
               provider: Provider | None = None, *,
               connect: Callable[[], sqlite3.Connection] | None = None
               ) -> Iterator[dict]:
    """The deck page's Ask: the answer as the SSE contract's own dicts, on the
    engine's tool loop (`turn.run`, brew-merge M4).

    Ask used to see what was chosen for it BEFORE it read a word -- the deck,
    the corpus around it, the cards the question named -- so anything the
    context had not anticipated ("is that on Arena?", "what would 24 lands
    do?") was answered from the model's memory. It now has Brew's READ
    lookups (`ASK_READS`), and one tool of its own, `handoff`: Ask never
    writes (M4, brew-apply D44), so when the person wants a change made it
    checks what was agreed and hands it to Brew.

    Yields `{"delta"}`, `{"thinking"}`, `{"tool", "summary"}`, `{"handoff"}`
    and, from a provider chain, `{"stage": "retry", "provider"}`. An answer
    cut off at the length limit, or by the step cap, ends with an `{"error"}`
    after its text, so the drawer keeps what arrived and says why it stops.
    Never `done`: that is the route's. Reasoning never rides on `delta`.

    Every read of the deck's CONTEXT happens here, eagerly, on `conn`
    (guardrail 10). The lookups run as the model asks, on the connection the
    stream opens through `connect` on ITS thread -- the route pins that
    thread (`web/app.py` `_pinned`) -- and that connection is `query_only`
    for the whole turn, so "Ask never writes" is the database's rule and not
    only the prompt's: every Ask lookup ran on one with no change made, decks
    196 and 217, 2026-11-05. With no `connect` (a caller on one thread) the
    lookups borrow `conn`, read-only for the turn and given back as it was.
    """
    provider, system, messages = _ask_setup(conn, deck_id, question, history,
                                            provider)
    plan = _ask_plan(conn, deck_id, system, messages)
    return _ask_stream(provider, plan, connect or (lambda: conn),
                       own=connect is not None)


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

    # Static preamble, then the deck, then the corpus around it -- all three
    # cached, so a follow-up question re-reads the lot at cache rates. The
    # third block is what makes an answer nameable: without it the model
    # holds one deck and no card outside it, and "what should I add" has no
    # honest answer but a shrug.
    system = [
        {"type": "text", "text": PREAMBLE,
         "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": deck_context(conn, deck_id),
         "cache_control": {"type": "ephemeral"}},
    ]
    corpus = corpus_context(conn, deck_id)
    if corpus:
        system.append({"type": "text", "text": corpus,
                       "cache_control": {"type": "ephemeral"}})
    # LAST and UNCACHED, because it is the only block that changes with the
    # question: a cache breakpoint here would evict the three above it every
    # turn. Cards the question names, looked up rather than recalled.
    named = mentioned_cards(conn, question, deck_id=deck_id)
    if named:
        system.append({"type": "text", "text": named})
    messages = []
    for m in (history or [])[-MAX_HISTORY:]:
        if m.get("role") in ("user", "assistant") and (m.get("content") or "").strip():
            messages.append({"role": m["role"], "content": m["content"]})
    messages.append({"role": "user", "content": question})
    return provider, system, messages


# ------------------------------------------------------- ask on the engine
# brew-merge M4 (lane K). One tool loop for every conversation (`turn.py`):
# Ask is its second caller, after Brew.

# Model calls in one answer -- an implementer default (brew-merge-build.md
# section 7). Brew's 20 is sized for a turn that BUILDS: brew 216's turn 2
# made 17 lookups and answered on its 12th call. Ask answers a question about
# a deck already measured in its context, so a lookup or two is the common
# case, and eight calls without an answer is a question that wants Brew.
ASK_MAX_STEPS = 8

# Brew's read tools, NAMED rather than "every read the registry holds":
# `pasted_list` reads a list pasted into a brew and means nothing on a deck
# page, and a read added for Brew later reaches Ask by a decision, not by
# accident. `field` and `archetype` drop out of a Commander frame by Brew's
# own rule (`brew.frame_tools`): 814 player decks cover 617 commanders, so
# there is no field to read.
ASK_READS = ("card", "search", "reach", "field", "archetype", "measure",
             "manabase", "my_decks", "deck", "compare")

ASK_TRUNCATED = ("That answer hit the length limit and stopped early — ask for "
                 "the rest, or ask something narrower.")
ASK_CAPPED = ("That question needed more lookups than one answer allows, so it "
              "stopped before finishing — ask something narrower.")

ASK_LOOKUPS = """
LOOKING THINGS UP. You can call the engine's lookups: {tools}. In their
descriptions "the draft" means the deck in front of you: `measure` and
`manabase` read THIS deck, and `compare` takes "draft" for it. Look a card up
before you argue for one you are unsure of, and for any card printed after
your training: a lookup's answer is a measurement and outranks your memory.
Most questions are answered by the material below, so do not look up what it
already says.

YOU CANNOT CHANGE THIS DECK; Brew can. When the person wants a change made --
a swap, "do it", "make that change", "put those in" -- call `handoff` with
what the two of you agreed, card by card, what they said that Brew must keep
to, and your readings of the deck that led there. Then say ONE line: Brew
will make the change, starting from what you settled here. Do not list the
cards again (they show on the button), and do not ask whether to hand over.
If `handoff` refuses a card, fix it, or tell the person why it cannot go in.
A question ABOUT a change is not a request for one: answer it.
"""

# What a handoff may carry: as much as the brew's `'ask'` row keeps
# (`brew._ask_content`), so nothing Ask accepts is cut on the way in.
HANDOFF_MAX_CARDS = 40
HANDOFF_MAX_LINES = 12
HANDOFF_LINE_CHARS = 400


def ask_tools(fmt: str) -> list[str]:
    """The lookups Ask is offered on a deck of this format, in the order
    Brew offers them (the list sits in the provider's cached prefix)."""
    from . import brew as B
    from . import tools as T
    return [n for n in B.frame_tools(fmt)
            if n in ASK_READS and not T.TOOLS[n].writes]


_HANDOFF_TOOL = None


def handoff_tool():
    """Ask's one tool of its own, offered beside the reads and never to Brew:
    `turn.run` takes a `Tool` the registry does not hold. It has no `fn`, so
    the loop answers it through Ask's `on_write`, which CHECKS and writes
    nothing (`check_handoff`). Its arguments are the contract's `Handoff`."""
    global _HANDOFF_TOOL
    if _HANDOFF_TOOL is None:
        from . import tools as T
        cards = {"type": "array",
                 "items": T._obj({"name": T._STR, "qty": T._INT}, ("name", "qty"))}
        _HANDOFF_TOOL = T.Tool(
            "handoff",
            "Hand a change the person wants made to Brew, which makes it: you "
            "cannot change this deck. Call it when they ask for a change -- a "
            "swap, \"do it\", \"make that change\" -- with what the two of you "
            "agreed, card by card, by exact name: agreed.add comes in, "
            "agreed.remove goes out, each with qty. said: what the person said "
            "that Brew must keep to, in their words (\"keep 37 lands\"). "
            "readings: your readings of the deck that led here (\"the six "
            "five-drops are the problem\"). summary: one line, what the change "
            "is for. The engine checks every card is real and legal in this "
            "deck, and refuses the handoff if one is not; accepted, the person "
            "sees it on a button that opens Brew with it.",
            T._obj({"summary": T._STR,
                    "agreed": T._obj({"add": cards, "remove": cards}, ("add", "remove")),
                    "said": T._STRS, "readings": T._STRS},
                   ("summary", "agreed", "said", "readings")))
    return _HANDOFF_TOOL


def check_handoff(conn: sqlite3.Connection, deck_id: int, fmt: str, args) -> dict:
    """Check a `handoff` WITHOUT writing: {"handoff": Handoff, "note"?} when it
    stands, else {"error", "refused": [{card, reason}]} for the model to fix.

    The same reading `brew._check_propose` gives a batch, so a change Ask
    accepts is one Brew's first turn can pencil in: every name resolves (the
    paste resolver: an invented card fails like a typo); every added card is
    legal in the deck's format as the change leaves it -- banned, not on the
    format's list, not released yet, or a copy past the limit (a second Sol
    Ring in a singleton deck); in a Commander deck, inside the commander's
    colour identity (`legality.outside_identity`); and every card taken out
    is in the deck. One bad card refuses the WHOLE handoff: a button that
    quietly dropped a card the person agreed to would hand Brew a different
    change from the one they said yes to.

    Nothing about size is refused: Brew owns the 100 ceiling. A change that
    leaves a Commander deck off 100 says so in `note`, for the model to
    mention."""
    from . import brew as B
    from . import formats as FM
    from . import legality as LG
    from . import names as N

    rules = FM.get(fmt)
    a = args if isinstance(args, dict) else {}
    agreed = a.get("agreed") if isinstance(a.get("agreed"), dict) else {}
    idx = N.index(conn)
    refused: list[dict] = []

    def side(key: str) -> dict[str, dict]:
        out: dict[str, dict] = {}
        rows = agreed.get(key)
        for e in (rows if isinstance(rows, list) else [])[:HANDOFF_MAX_CARDS]:
            if not isinstance(e, dict):
                continue
            name = str(e.get("name") or "").strip()
            try:
                qty = int(e["qty"]) if e.get("qty") is not None else 1
            except (TypeError, ValueError):
                qty = 0
            oid = N.resolve_in(idx, name) if name else None
            if not oid:
                refused.append({"card": name or "(no name)",
                                "reason": "no card by that name exists in the corpus"})
            elif qty < 1:
                refused.append({"card": name, "reason": "a count is 1 or more"})
            elif oid in out:
                out[oid]["qty"] += qty
            else:
                out[oid] = {"name": name, "qty": qty}
        return out

    add, rm = side("add"), side("remove")
    rows = LG.deck_entries(conn, deck_id)
    held: dict[str, int] = {}
    for r in rows:
        held[r["oracle_id"]] = held.get(r["oracle_id"], 0) + int(r["quantity"] or 0)
    oids = list(dict.fromkeys([*add, *rm]))
    real = {r[0]: r[1] for r in conn.execute(
        f"SELECT oracle_id, name FROM card WHERE oracle_id IN ({','.join('?' * len(oids))})",
        oids)} if oids else {}
    for oid, e in rm.items():
        have = held.get(oid, 0)
        if have <= 0:
            refused.append({"card": real.get(oid, e["name"]), "reason": "not in this deck"})
        elif e["qty"] > have:
            refused.append({"card": real.get(oid, e["name"]),
                            "reason": f"the deck holds {have}, not {e['qty']}"})

    # The deck as the change leaves it, so a copy limit counts what stays.
    left = {oid: min(e["qty"], held.get(oid, 0)) for oid, e in rm.items()}
    after = []
    for r in rows:
        take = min(left.get(r["oracle_id"], 0), int(r["quantity"] or 0))
        if take:
            left[r["oracle_id"]] -= take
        if int(r["quantity"] or 0) - take > 0:
            after.append({**r, "quantity": int(r["quantity"]) - take})
    after += [{"oracle_id": oid, "name": real.get(oid, e["name"]), "quantity": e["qty"],
               "zone": "main"} for oid, e in add.items()]
    probs = {p["oracle_id"]: p for p in LG.problems(conn, fmt, after)}
    for oid in add:
        if oid in probs:
            refused.append({"card": real.get(oid, add[oid]["name"]),
                            "reason": probs[oid]["detail"]})
    if rules.has_commander and add:
        identity = B.identity_of_deck(conn, deck_id)
        if identity is not None:
            for x in LG.outside_identity(conn, identity, list(add)):
                refused.append({"card": x["name"], "reason": (
                    f"outside the commander's colour identity ({identity or 'colourless'}): "
                    f"it is {x['extra']}")})

    summary = str(a.get("summary") or "").strip()[:1000]
    if refused:
        return {"error": "Nothing was handed to Brew. Fix these cards, or tell the "
                         "person why they cannot go in.", "refused": refused}
    if not add and not rm and not summary:
        return {"error": "A handoff carries what was agreed: the cards in and out, "
                         "or at least a line saying what Brew should do."}

    def lines(v) -> list[str]:
        # A list the model sent as its JSON TEXT is that list. On Chris's
        # preview (2026-11-06, deck 196) Ask sent `readings` as the string
        # '["Black is the strained colour: ...", "The deck runs ..."]', and the
        # handoff card printed it raw, brackets and quotes, cut off at 400
        # characters. A plain string is still one line: `tools._as_list`'s
        # comma split would cut a reading's sentence apart.
        if isinstance(v, str) and v.lstrip().startswith("["):
            try:
                parsed = json.loads(v)
            except ValueError:
                parsed = None
            if isinstance(parsed, list):
                v = parsed
        v = [v] if isinstance(v, str) else (v if isinstance(v, list) else [])
        return [str(x).strip()[:HANDOFF_LINE_CHARS] for x in v
                if str(x or "").strip()][:HANDOFF_MAX_LINES]

    handoff = {"summary": summary or "Changes agreed in Ask",
               "agreed": {"add": [{"name": real.get(o, e["name"]), "qty": e["qty"]}
                                  for o, e in add.items()],
                          "remove": [{"name": real.get(o, e["name"]), "qty": e["qty"]}
                                     for o, e in rm.items()]},
               "said": lines(a.get("said")), "readings": lines(a.get("readings"))}
    out: dict = {"handoff": handoff}
    if rules.has_commander and rules.exact_size:
        now = sum(int(r["quantity"] or 0) for r in rows if r["zone"] in FM.SIZE_ZONES)
        then = now - sum(min(e["qty"], held.get(o, 0)) for o, e in rm.items()) \
            + sum(e["qty"] for e in add.values())
        if then != rules.deck_size:
            out["note"] = (f"this leaves the deck at {then} of {rules.deck_size} cards: "
                           f"Brew will need {abs(then - rules.deck_size)} "
                           + ("more cut" if then > rules.deck_size else "more card")
                           + ("s" if abs(then - rules.deck_size) != 1 else ""))
    return out


def _ask_plan(conn: sqlite3.Connection, deck_id: int, system: list[dict],
              messages: list[dict]) -> dict:
    """Everything the stream needs that comes from the database, read now,
    on the request's thread. The tool path's preamble is the plain one plus
    the lookups and the handoff rule, per frame (the tool names differ), and
    still cached: it is the same bytes every question on a deck of that
    format. History arrives as {role, content}; the loop reads {role, text}."""
    from . import brew as B
    from . import formats as FM
    fmt = conn.execute("SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()[0]
    rules = FM.get(fmt)
    names = ask_tools(fmt)
    lookups = ASK_LOOKUPS.format(tools=", ".join(f"`{n}`" for n in names))
    return {"deck_id": deck_id, "format": fmt, "tools": names,
            "identity": B.identity_of_deck(conn, deck_id) if rules.has_commander else None,
            "commander": rules.has_commander,
            "system": [{**system[0], "text": system[0]["text"] + lookups}, *system[1:]],
            "messages": [{"role": m["role"], "text": m["content"]} for m in messages],
            "plain": (system, messages)}


def _ask_stream(provider: Provider, plan: dict,
                connect: Callable[[], sqlite3.Connection], own: bool) -> Iterator[dict]:
    """The turn, retried whole down a provider chain (`whole_turn`): every
    lookup is a read and a handoff is only a check, so an attempt that died
    on its third lookup has changed nothing, and the page is told `{"stage":
    "retry"}` to throw away what it showed."""
    conn = connect()
    was = conn.execute("PRAGMA query_only").fetchone()[0]
    conn.execute("PRAGMA query_only = ON")
    try:
        yield from whole_turn(provider, lambda p: _ask_attempt(p, plan, conn))
    finally:
        if own:
            conn.close()
        else:
            conn.execute(f"PRAGMA query_only = {1 if was else 0}")


def _ask_summary(conn: sqlite3.Connection, fmt: str) -> Callable[[str, dict], str]:
    """A lookup's line, in Ask's words: Brew's say "the draft", and on a deck
    page the thing being measured is the deck."""
    from . import turn as TN

    def say(name: str, args: dict) -> str:
        if name == "handoff":
            return "handing the change to Brew"
        if name == "measure":
            return "measuring this deck"
        return TN.summary(name, args, conn, fmt).replace("this draft", "this deck")
    return say


def _ask_attempt(provider: Provider, plan: dict, conn: sqlite3.Connection) -> Iterator[dict]:
    """ONE provider's run at the answer. Yields SSE dicts; returns the loop's
    `Outcome` (None from a provider with no tool seam)."""
    from . import tools as T
    from . import turn as TN
    if getattr(provider, "tool_events", None) is None:
        return (yield from _ask_plain(provider, plan))
    ctx = T.Ctx(conn=conn, deck_id=plan["deck_id"], fmt=plan["format"],
                identity=plan["identity"], commander=plan["commander"])
    handed: list[dict] = []

    def on_write(name: str, args: dict):
        # Only `handoff` reaches here: it is the one offered tool with no
        # `fn`, and Ask is offered no write tool at all.
        if name != "handoff":
            return {"error": f"{name} cannot be used here: Ask never changes a deck"}
        checked = check_handoff(conn, plan["deck_id"], plan["format"], args)
        if "error" in checked:
            return checked
        handed.append(checked["handoff"])
        result = {"ok": True, "note": "The person now sees this change on a button "
                  "that opens Brew with it. Say in one line that Brew will make it; "
                  "do not list the cards again."}
        if checked.get("note"):
            result["size"] = checked["note"]
        return TN.Reply(result, events=[{"handoff": checked["handoff"]}])

    out = yield from TN.run(provider, plan["system"], plan["messages"], ctx,
                            [*plan["tools"], handoff_tool()], on_write,
                            max_steps=ASK_MAX_STEPS, max_tokens=MAX_ANSWER_TOKENS,
                            summarize=_ask_summary(conn, plan["format"]))
    spoke = any((m.get("text") or "").strip() for m in out.transcript
                if m.get("role") == "assistant")
    if out.truncated:
        yield {"error": ASK_TRUNCATED}
    elif out.capped:
        yield {"error": ASK_CAPPED}
    elif not spoke and not handed:
        # A clean stop with nothing said: let a chain try its next provider
        # (FallbackProvider's "produced no content" rule, for a whole turn).
        raise RuntimeError("the AI produced no answer")
    return out


def _ask_plain(provider: Provider, plan: dict) -> Iterator[dict]:
    """A provider with no tool seam -- a test double, a future provider --
    answers as Ask did before the merge: one call over the same context, no
    lookups and no handoff. Both real providers have the seam."""
    system, messages = plan["plain"]
    cut = False
    for ev in events(provider, system, messages, MAX_ANSWER_TOKENS):
        kind = ev.get("type")
        if kind == "truncated":
            cut = True
        elif kind == "thinking":
            if ev.get("text"):
                yield {"thinking": ev["text"]}
        elif ev.get("text"):
            yield {"delta": ev["text"]}
    if cut:
        yield {"error": ASK_TRUNCATED}
    return None


# ---------------------------------------------------- archetype in a sentence
# Kept from Build's brief when Build retired (brew-merge Stage B, 2026-11-05):
# an archetype seed in Brew resolves through it (`brew.create`).

# Words long enough to pass the length floor and common enough to appear in a
# sentence about a deck. None of them is an archetype.
_NOT_ARCHETYPE_WORDS = frozenset("""
deck decks cards card build built make made want wants need needs like with
that this these those from into some something anything about really pretty
good best cheap budget format legal play plays playing about around
""".split())


def resolve_archetype(conn: sqlite3.Connection, text: str, fmt: str):
    """`(archetype, exact)` for an archetype named ANYWHERE in `text`.

    `sideboard.resolve` matches a whole string, which is right when the string
    is a field named "theme" and wrong the moment a person writes a sentence:
    "jeskai control - spicy" resolves to nothing while "jeskai control"
    resolves exactly. The build path has been quietly falling back to
    format-wide play rates for briefs like that -- the very briefs with an
    archetype in them.

    Windows longest-first, so "Mono-Green Landfall" beats "Landfall". An exact
    hit wins immediately; otherwise the best near miss is kept, because
    `resolve` returns those in most-played order and a near miss is still a
    real archetype ("energy" finds six).
    """
    from . import sideboard as S
    words = [w for w in (text or "").replace("-", " ").split() if w]
    best = None
    for n in range(min(4, len(words)), 0, -1):
        for i in range(len(words) - n + 1):
            window = " ".join(words[i:i + n])
            exact, near = S.resolve(conn, window, fmt)
            if exact:
                return exact, True
            # `resolve`'s near match is a SUBSTRING test, which is why a window
            # has to earn one. "a meren graveyard deck" matched Eldrazi on the
            # single letter "a" -- and Eldrazi, at 1,524 decks, then beat a
            # real exact match in another format. Four characters keeps "tron"
            # (GenericTron) and "energy" (six archetypes); the stop list keeps
            # the words people build sentences out of.
            if near and best is None and len(S._key(window)) >= 4 \
                    and window.lower() not in _NOT_ARCHETYPE_WORDS:
                best = near[0]
    return best, False


# The structural rules are FACTS ABOUT A FORMAT, so they are generated from
# formats.py rather than written twice. What cannot come from that table is the
# shape guidance -- what a functioning deck of this kind looks like -- and that
# is the one thing that must never be crossed between formats: the precon role
# bands describe 190 Commander decks and would build a nonsense 60-card deck,
# which runs half the lands and no ramp at all.
#
# No count in the prompt text itself (2026-11-20): this said "190 real
# preconstructed decks" while the corpus held 198, and every refresh would
# have moved it again. It is Brew's CACHED half (`brew` prepends it to the
# preamble), so a live number here would also break the cache on each
# refresh; the counts ride on the measured blocks instead -- MEASURED NOW
# in Brew, the STATS line in Ask -- which name the population they read.
#
# Split by `has_commander`, not by name, because the constructed formats differ
# from each other in their CARD POOL, not their shape -- Standard is Modern
# with a newer legality window, and the engine enforces exactly that difference
# from the legality table. One entry covers every 60-card format.
_SHAPE_COMMANDER = (
    "- Aim for the shape a functioning Commander deck has: roughly 36-38\n"
    "  lands, 10 or more pieces of ramp, real removal, and enough card draw\n"
    "  to refuel. The engine measures exactly these against real Commander\n"
    "  decks -- WotC's precons for the lands and ramp, players' own decks for\n"
    "  the rest -- so a deck that skips them comes back flagged.")
_SHAPE_CONSTRUCTED = (
    "- Aim for the shape the format actually rewards: about 18-20 lands for a\n"
    "  low-curve aggro deck, 22-26 for midrange or control, and redundancy over\n"
    "  singletons -- consistency here is bought with copies, not with variety.\n"
    "  Ramp is rare outside dedicated ramp decks.\n"
    "- Only cards legal in THIS format may appear. The engine checks every one\n"
    "  against the format's legality list, so a card from a rotated or\n"
    "  unsupported set fails the same way an invented card does.")


def _shape_rules(fmt_name: str, decklist: bool = True, bo: int | None = None) -> str:
    """Deck rules for one format, generated from the format table.

    `decklist=False` is Brew's reading (plans/brew.md): the same facts about
    the format without the lines telling a one-shot builder how to WRITE a
    list -- Brew's model never writes one, it proposes batches, and "start
    with a line reading `Deck`" would be an instruction it cannot follow.
    `bo` is D8: a Bo1 build has no sideboarding between games, so the
    sideboard line says that instead of asking for fifteen cards against the
    field -- and, since plans/brew-import.md D53, that the deck may still carry
    a small wishboard for cards fetched from outside the game.
    """
    from . import formats as FM
    f = FM.get(fmt_name)
    out = [f"DECK RULES for {f.name}" + (f", best-of-{bo}" if bo else "") + ":"]
    if f.has_commander:
        if decklist:
            out.append("- Start with a line reading `Commander`, then one line for "
                       "the commander, then a line reading `Deck`.")
        # One commander OR a legal pair: `formats.commander_problems` allows
        # Partner, Partner with, a Background and a Doctor's companion (E1), and
        # "exactly one legendary creature" told the model a Thrasios + Tymna
        # deck was illegal while the engine kept it (Stage B, 2026-11-05).
        lead = ("a legendary creature or planeswalker" if fmt_name.lower() == "brawl"
                else "a legendary creature")
        out.append(f"- The command zone holds one commander ({lead}, or a card "
                   "that says it can be your commander), or a legal pair: two with "
                   "Partner, a Partner with pair, a Choose a Background creature with "
                   "a Background, or a Doctor's companion with a Time Lord Doctor.")
        out.append("- Every card must be inside the commander's colour identity "
                   "(both commanders' together, for a pair).")
    elif decklist:
        out.append("- Start with a line reading `Deck`.")
    if f.sideboard and bo == 1:
        from .brew import WISHBOARD
        out.append("- NO sideboarding: best-of-one is one game, so the main deck's "
                   "interaction has to handle the field on its own.")
        out.append(f"- A WISHBOARD of up to {WISHBOARD} sideboard cards (a companion "
                   "included) is allowed, ONLY for cards fetched from outside the game "
                   "(Karn, the Great Creator; wishes). Leave it empty when nothing in the "
                   "deck fetches. Conjure needs none: it creates the card.")
    elif f.sideboard and decklist:
        out.append(f"- Then a line reading `Sideboard` and exactly "
                   f"{f.sideboard} cards under it, chosen against the field.")
    elif f.sideboard:
        out.append(f"- A sideboard of exactly {f.sideboard} cards, chosen "
                   f"against the field once the main deck is settled.")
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
