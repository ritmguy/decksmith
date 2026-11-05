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
MAX_DRAFT_TOKENS = 16384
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


def default_provider(effort: str | None = None) -> Provider:
    """The configured chain as one provider. Falls back in order.

    `effort` is per BUILD in Brew (plans/brew.md D12): Chris asked for "more
    thoughtful", so a brew turn runs at `high` by default while Ask stays at
    `DECKSMITH_CHAT_EFFORT`. None keeps the chat default, so every existing
    caller is unchanged. Only Anthropic has the knob; the OpenAI dialect's
    `reasoning_effort` exists on some models and is a 400 on others, so it is
    not sent -- the same posture that kept `include_usage` the only extra field.
    """
    usable = [name for name in chain() if configured(name)]
    if not usable:
        raise RuntimeError("no LLM provider is configured")
    made = [AnthropicProvider(effort=effort) if n == "anthropic"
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
        self.model = (model or os.environ.get("DECKSMITH_CHAT_MODEL")
                      or os.environ.get("DECKSMITH_MODEL", "claude-opus-5"))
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
        # Per-provider model, then the global chat model. There is no sane
        # default: `claude-opus-5` is not a model groq serves.
        self.model = (model or os.environ.get(f"DECKSMITH_MODEL_{name.upper()}")
                      or os.environ.get("DECKSMITH_CHAT_MODEL") or "")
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

def _payload_text(kind: str, payload: dict, pad: str = "    ") -> list[str]:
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
                bits.append(f"${c['price']:.2f}")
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
            out += _payload_text(f.get("kind") or "prose", payload)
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
            out += _payload_text(b["kind"], b, pad="  ")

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

    **Why this exists.** The BUILD path has had these anchors since it
    shipped: `_shortlists` for the corpus, `_field_shortlists` for the
    metagame, and they are the reason a drafted 100-card deck resolves. The
    ASK path had neither. It could see one deck and nothing else in a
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
    # asking what to add wants Jeskai answers; the builder passes a
    # commander's identity here for the same reason, and a constructed deck's
    # measured identity does the same job.
    shortlist = _shortlists(conn, identity, fmt, None, False)
    if shortlist:
        out.append(shortlist)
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
    for r in conn.execute(
            # Faces when the card has no text or cost of its own: 3,221 cards
            # keep theirs only in `card_face`, and the model was being sent a
            # double-faced card as a name and a type line (first-look).
            f"""SELECT c.oracle_id, c.name, {CT.cost_sql("c")} AS mana_cost, c.type_line,
                       {CT.text_sql("c", names=True)} AS oracle_text,
                       {legal_sql} AS legal,
                       (SELECT MIN(pr.price_usd) FROM corpus.printing pr
                         WHERE pr.oracle_id=c.oracle_id AND pr.price_usd>0) AS price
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
            bits.append(f"${r['price']:.2f}")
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


# ------------------------------------------------------------------- brief
# The builder was a form: commander, theme, format, budget, bracket, owned --
# six fields in one shot, then 43-70 seconds of building whatever it was
# handed. Nothing could ask what "jeskai control - spicy" meant, so nothing
# did, and the brief became the deck AND its name.
#
# What a conversation buys is NOT the six fields. Six turns to fill six fields
# is worse than a form. It is that the engine can answer while the person is
# still deciding -- "Jeskai Control is 6% of the field and runs Tablet of
# Discovery in 96% of its decks" -- which only became possible when the
# advisor learned to read the corpus at all.

# COMMANDER ONLY since 2026-10-08 (plans/brew.md D22). A 60-card deck is built
# in Brew, with the player, over many turns -- the one-shot builder drafted
# constructed lists from play rates and memory, which is the mechanism that
# could not see a card with zero decks (The Theorist, Jace Beleren, six days
# after release). The brief still RECOGNISES a 60-card ask, because sending
# someone away with nothing is worse than sending them somewhere: it says the
# deck belongs in Brew and emits its spec anyway, so the page can offer to
# open Brew with what was already said.
BRIEF_PREAMBLE = """\
You are Whetstone's Commander deck builder, talking to a player before a deck
exists. Your job is to settle a BRIEF, not to write a decklist. Another call
builds the deck once the brief is agreed, and an engine verifies every card
in it.

Ground rules:
- THIS BUILDER MAKES COMMANDER DECKS (and Brawl). A 60-card deck -- Historic,
  Modern, Standard or any other 60-card format -- is built in Brew, a separate
  page where you build it together with the player over many turns. When
  someone asks for one, say in one line that it belongs in Brew, ask nothing,
  and end with the spec straight away: `format` is that 60-card format,
  `commander` is the card they want to build around if they named one (else
  ""), and `theme` is what they asked for. The page offers to open Brew with it.
- ASK AT MOST TWO questions in the whole conversation, and only when the
  answer would change the deck. "What does spicy mean here?" is worth a turn.
  "Which commander?" is not, if they already named one.
- OFFER TO BUILD ON EVERY TURN. Someone who wants to type six words and get a
  deck must never be made to have a conversation to get one.
- Use the material below rather than your memory. It is the real corpus, and
  cards printed after your training are in it.
- NAME THE DECK. Two to four words a player would say across a table, and not
  the brief you were handed -- the brief is a request, the name is what the
  deck will be. They can rename it in one click afterwards.
- Be brief. This is the doorway, not the deck.

WHEN THE BRIEF IS SETTLED, and on any turn you are ready to build, end your
message with a fenced json block, exactly:

```json
{"name": "Meren Recursion", "format": "commander", "commander": "Meren of Clan Nel Toth", "theme": "sacrifice creatures for value and loop them back", "budget": null, "bracket": 3, "prefer_owned": true}
```

Every key is required. `commander` is a legendary creature's exact name
(for a Brew handoff, the card to build around, or ""); `theme` is what the
deck should DO, written for the builder rather than quoted back from the
person; `budget` is a number of dollars or null; `bracket` is 1-5 or null.
Say nothing after the block.
"""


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


def brief_context(conn: sqlite3.Connection) -> str:
    """What the engine knows before there is a deck: the formats this builder
    makes, and the 60-card ones it hands to Brew.

    Deliberately NOT `corpus_context`: that one is anchored on a deck's
    identity and archetype, and here there is neither yet.

    **Commander only since D22.** This used to carry each constructed field's
    top archetypes and, for an archetype the person named, its 25 most-played
    cards -- searched across every constructed format so "jeskai control -
    spicy" landed on Standard's exact `Jeskai Control` (467 decks) rather than
    Modern's near miss `Jeskai Scam` (77). That material now belongs to Brew,
    whose model looks the field up itself (`tools.field`, `tools.archetype`).
    What the brief still needs about a 60-card format is its KEY, so the
    handoff spec names a format Brew can open. `resolve_archetype` stays: an
    archetype seed in Brew resolves through it.
    """
    from . import formats as FM
    from . import audit as A

    out: list[str] = ["FORMATS this builder makes (deck size, population):"]
    for key, f in FM.FORMATS.items():
        if not f.has_commander:
            continue
        base = A.baselines(conn, key)
        measured = base["n"] >= A.MIN_POPULATION
        out.append(f"- {key}: {f.name}, {f.deck_size} cards, commander"
                   + (f" — measured against {base['label']}" if measured
                      else " — NO population ingested; the deck can be built "
                           "but not compared to anything"))
    sixty = [key for key, f in FM.FORMATS.items() if not f.has_commander]
    out.append("\n60-CARD FORMATS, built in Brew and NOT here (hand off with the "
               "spec, using the key as its format): " + ", ".join(sixty))
    return "\n".join(out)


_SPEC_FENCE = "```json"


def brief_events(conn: sqlite3.Connection, messages: list[dict],
                 provider: Provider | None = None) -> Iterator[dict]:
    """One turn of the brief conversation. Yields text, thinking, and a `spec`.

    NOT a generator itself, and that is guardrail 10 rather than style: as a
    generator its `brief_context` reads would run lazily on the first `next()`
    -- which the route makes on the STREAMING thread -- and SQLite answers
    "objects created in a thread can only be used in that same thread". The
    route caught it as an error event and the whole turn came back empty. Same
    split as `_ask_setup`: the database work is done eagerly here, and only the
    part with no connection in it is deferred.
    """
    provider, system, turns = _brief_setup(conn, messages, provider)
    return _brief_stream(provider, system, turns)


def _brief_setup(conn: sqlite3.Connection, messages: list[dict],
                 provider: Provider | None):
    """Everything that touches the DATABASE, done eagerly (guardrail 10)."""
    provider = provider or default_provider()
    said = " ".join(m.get("content", "") for m in messages
                    if m.get("role") == "user")[-2000:]
    system = [
        {"type": "text", "text": BRIEF_PREAMBLE,
         "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": brief_context(conn)},
    ]
    named = mentioned_cards(conn, said)
    if named:
        system.append({"type": "text", "text": named})

    turns = [{"role": m["role"], "content": m["content"]}
             for m in messages[-MAX_HISTORY:]
             if m.get("role") in ("user", "assistant") and (m.get("content") or "").strip()]
    if not turns:
        raise ValueError("say what you want built")
    return provider, system, turns


def _brief_stream(provider: Provider, system: list[dict],
                  turns: list[dict]) -> Iterator[dict]:
    """The streaming half: no connection, so it is safe on the other thread.

    The spec arrives as a fenced json block at the end of a message, and this
    STRIPS IT from the text stream rather than letting the page parse prose.
    The SSE contract exists precisely so the client never has to guess where
    structure begins: the deck builder already concatenates `delta` into a
    decklist, and a second in-band format would be the same trap twice.
    """
    import json as _json

    buf, fenced = "", False
    for ev in events(provider, system, turns, MAX_ANSWER_TOKENS):
        if ev["type"] == "thinking":
            yield {"type": "thinking", "text": ev["text"]}
            continue
        if ev["type"] == "truncated":
            yield ev
            continue
        buf += ev["text"]
        if not fenced:
            # Hold back anything that could be the start of the fence, so a
            # half-typed "```js" is never printed and then unprinted.
            cut = buf.find(_SPEC_FENCE)
            if cut >= 0:
                fenced = True
                if cut:
                    yield {"type": "text", "text": buf[:cut]}
                buf = buf[cut:]
            else:
                safe = len(buf) - len(_SPEC_FENCE)
                if safe > 0:
                    yield {"type": "text", "text": buf[:safe]}
                    buf = buf[safe:]
    if not fenced and buf:
        yield {"type": "text", "text": buf}
    if fenced:
        raw = buf[len(_SPEC_FENCE):]
        end = raw.find("```")
        try:
            spec = _json.loads(raw[:end] if end >= 0 else raw)
        except ValueError:
            # A malformed spec is not an answer. Say so rather than shipping a
            # half-parsed brief into a 70-second build.
            yield {"type": "text",
                   "text": "\n\n(I could not write that brief cleanly — say "
                           "\"build it\" and I will try again.)"}
        else:
            yield {"type": "spec", "spec": spec}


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
- Begin with exactly two lines: `About`, then `Name <the deck's name>`. NAME
  THE DECK YOURSELF -- two to four words a player would say out loud across a
  table ("Meren Reanimator", "Jeskai Spice"). It is not the brief you were
  handed: the brief is a request, the name is what the deck turned out to be,
  and the person can rename it afterwards in one click.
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
        out.append("- Exactly one legendary creature in the Commander section.")
        out.append("- Every card must be inside the commander's colour identity.")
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
        spells = M.playrate(conn, fmt, zone="main", limit=40)
        lands = M.playrate(conn, fmt, zone="main", limit=12, exclude_lands=False)
        side = M.playrate(conn, fmt, zone="side", limit=20)
        # NO LISTS, NO NOTE. Pioneer, Legacy, Vintage and Pauper have no
        # ingested field, so every list here is empty -- but a theme still
        # appended "(the field holds no archetype resembling ...)", which made
        # this function return something truthy, and `build_deck`'s
        # `_field_shortlists(...) or _shortlists(...)` never fell through. A
        # Pioneer build with a theme reached the model with one parenthetical
        # about a field that does not exist and NO card list at all. Returning
        # "" is what hands those formats to the role shortlists.
        if not (spells or lands or side or out):
            return ""
        if theme:
            out.append(f"\n(the field holds no archetype resembling {theme!r}, so "
                       "these are the format as a whole -- build to the brief)")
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
    from . import audit as A
    from . import formats as FM
    fmt = spec_format(spec)
    has_commander = FM.get(fmt).has_commander
    lines = [f"FORMAT: {fmt}"]
    # Both Commander-only lines are gated on the FORMAT. Ungated, a theme-only
    # Modern brief told the model "COMMANDER: your choice -- pick one ... and
    # put it in the Commander section" -- a section `_shape_rules` does not
    # give a 60-card deck and the parser would read as a zone -- and a stray
    # bracket rode along on a scale constructed formats do not have (S11).
    if has_commander:
        if spec.get("commander"):
            lines.append(f"COMMANDER: {spec['commander']}"
                         + (f" (colour identity {identity})" if identity else ""))
        else:
            lines.append("COMMANDER: your choice -- pick one that fits the theme, "
                         "and put it in the Commander section.")
    elif spec.get("commander"):
        # A constructed brief can still name a card (the brief conversation
        # fills `commander` from whatever legend was mentioned). It is a card
        # to build around, not a zone.
        lines.append(f"BUILD AROUND: {spec['commander']}")
    if spec.get("theme"):
        lines.append(f"THEME: {spec['theme']}")
    if spec.get("budget"):
        lines.append(f"BUDGET: ${float(spec['budget']):.0f} for the whole deck, "
                     "at market prices. Staying under it matters more than any "
                     "single card.")
    if has_commander and spec.get("bracket"):
        try:
            label = A.bracket_label(int(spec["bracket"]))
        except (TypeError, ValueError):
            label = str(spec["bracket"])
        lines.append(f"BRACKET: {label} on the 1-5 Commander scale "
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

    **Legality and copy limits are `legality.problems`, the audit's own check.**
    Until 2026-09-15 this function counted copies itself and read no legality
    at all, while BUILD_PREAMBLE and `_SHAPE_CONSTRUCTED` told the model "format
    legality ... enforced" and "the engine checks every one against the
    format's legality list". Neither was true: a Modern draft with four Phlage
    (banned) landed unchallenged, and the home-made count flagged a Commander
    draft's `30 Relentless Rats` as over the singleton limit -- the card's own
    text says a deck may hold any number. Both claims are true now because the
    one check that makes them true is the same one every stored deck is
    audited with.
    """
    from . import edit as E
    from . import formats as FM
    from . import legality as LG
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
    if oids and commander:
        marks = ",".join("?" * len(oids))
        for r in conn.execute(
                f"""SELECT name, color_identity FROM card
                    WHERE oracle_id IN ({marks})""", list(oids)):
            extra = set(_json.loads(r["color_identity"])) - identity
            if extra:
                off.append(f"{r['name']} ({''.join(sorted(extra))})")
    legal = LG.problems(conn, spec_format(spec), [
        {"oracle_id": oid, "name": name, "quantity": qty, "zone": zone}
        for qty, oid, zone, name in resolved])
    illegal = [f"{p['name']} ({p['detail']})" for p in legal
               if p["code"] == LG.ILLEGAL_CARD]
    over = [f"{p['name']} ({p['detail']})" for p in legal
            if p["code"] == LG.COPY_LIMIT]
    # Still refused -- a list landing today cannot hold a card nobody can buy
    # yet -- but with the real reason. Told "not legal in Commander", the
    # revision pass would go looking for a ban that does not exist.
    pending = [f"{p['name']} ({p['detail']})" for p in legal
               if p["code"] == LG.UNRELEASED_CARD]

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
    if illegal:
        problems.append(
            f"{len(illegal)} card(s) are not legal in {fmt.name} and must be "
            f"replaced: {', '.join(illegal[:12])}"
            + (f" (+{len(illegal) - 12} more)" if len(illegal) > 12 else ""))
    if pending:
        problems.append(
            f"{len(pending)} card(s) are not released yet and must be "
            f"replaced: {', '.join(pending[:12])}"
            + (f" (+{len(pending) - 12} more)" if len(pending) > 12 else ""))
    if over:
        problems.append(
            f"Over the copy limit: {', '.join(over[:12])}."
            + (f" {fmt.name} is singleton." if fmt.singleton else ""))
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
            "price": price, "resolved": len(resolved), "legality": legal}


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
        # Modern and Standard have an ingested metagame. Every other
        # constructed format still has a real legality list and the role
        # annotations, so it falls back to those rather than to nothing -- a
        # thinner anchor, not an absent one. (The fall-through only works
        # because `_field_shortlists` returns "" when it has no lists; see it.)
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
        cut = False
        for ev in events(provider, system, messages, MAX_DRAFT_TOKENS):
            if ev["type"] == "truncated":
                cut = True
                continue
            if ev["type"] == "thinking":
                # The whole reason this exists. At effort=high the model
                # reasons for about a minute before the first card appears, so
                # the reasoning IS the wait -- showing the output text alone
                # left the page blank for 95% of the build.
                yield {"thinking": ev["text"]}
            else:
                parts.append(ev["text"])
                yield {"delta": ev["text"]}
        # A draft cut off by the token budget is not a draft. Left to the
        # verifier it comes back as "the deck has 43 cards", which sends the
        # model into a revision that will be cut off the same way -- and the
        # actual cause never reaches anyone.
        if cut:
            raise RuntimeError(
                "The model ran out of room before it finished the list "
                f"(max_tokens={MAX_DRAFT_TOKENS}, and reasoning shares that "
                "budget). Try a simpler brief, or raise MAX_DRAFT_TOKENS.")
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
        # THE MODEL NAMES THE DECK. The brief is a request, not a title: a
        # person who typed "jeskai control - spicy" got a deck called
        # "Jeskai control - spicy", because `theme[:60]` was the whole rule
        # for a constructed build. The drafted name is first, the commander's
        # short name is the fallback the pod already speaks ("Aurelia"), and
        # the brief is only the last resort.
        name = (E.parse_deck_name(draft)
                or (result["commander"].split(",")[0] if result["commander"]
                    else theme[:60]))
        # ...and it goes through the same de-dupe the paste import uses. This
        # path had none, which is how two decks in this file are both called
        # "Aurelia" -- same commander, same art, same count, one grid.
        name = E.unique_deck_name(conn, name, exclude_id=result["deck_id"])
        conn.execute("UPDATE deck SET name=? WHERE id=?",
                     (name, result["deck_id"]))
    conn.execute("UPDATE deck SET source='llm' WHERE id=?", (result["deck_id"],))
    conn.commit()
    A.persist(conn, result["deck_id"], A.audit(conn, result["deck_id"]))

    print(f"[build] done in {_time.perf_counter() - t0:.1f}s "
          f"({' -> '.join(f'{n} {t:.0f}s' for n, t in marks)})", flush=True)
    # `findings` rides on `done` exactly as `/api/import` returns it. The
    # import route grew the counts so a new deck says what the landing audit
    # found; the build ran the same audit two lines up and ended on "100 cards"
    # and a link, which is why a built deck's result showed no audit line.
    from . import findings as F
    yield {"stage": "done", "deck_id": result["deck_id"],
           "elapsed_ms": round((_time.perf_counter() - t0) * 1000),
           "name": conn.execute("SELECT name FROM deck WHERE id=?",
                                (result["deck_id"],)).fetchone()[0],
           "cards": result["cards"], "unresolved": result["unresolved"],
           "commander": result["commander"],
           "findings": F.counts(conn, result["deck_id"])}
