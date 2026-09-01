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

import os
import sqlite3
from typing import Iterator, Protocol

MAX_HISTORY = 20          # a chat drawer, not an archive
MAX_ANSWER_TOKENS = 2048

PREAMBLE = """\
You are Whetstone's deck advisor, talking to a Commander pod at their table.
A deck-analysis engine has already measured the deck below; its numbers,
baselines and findings are AUTHORITATIVE. Never contradict a measurement and
never invent one -- if the data cannot answer a question, say so plainly.

Ground rules:
- Answer in plain language for Magic players, not engineers. Be concise;
  a table question deserves a table-length answer.
- When the findings already name the problem, lead with them.
- Card suggestions are welcome and should be real cards, but tell the person
  to check the Add-a-card search, which knows what actually exists.
- "precon N" figures are medians of 190 real preconstructed decks -- the
  engine's baseline for a functioning casual deck, not a target to worship.
"""


class Provider(Protocol):
    """The seam multi-provider support will widen. One method on purpose."""

    def stream(self, system: list[dict], messages: list[dict],
               max_tokens: int) -> Iterator[str]: ...


def available() -> bool:
    """Whether interactive advice can run at all. The UI hides every LLM
    affordance when this is false -- never a broken button."""
    return bool(os.environ.get("ANTHROPIC_API_KEY")
                or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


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
    st = A.deck_stats(conn, deck_id)
    base = A.baselines(conn)
    cards = E.cards(conn, deck_id)
    identity = "".join(sorted(A.deck_identity(conn, deck_id),
                              key=lambda c: "WUBRG".index(c)))

    out = [f"DECK: {deck['name']} — {deck['format']}, identity {identity or 'colourless'},"
           f" {st['size']} cards"
           + (f", detected bracket {deck['detected_bracket']}"
              if deck["detected_bracket"] else "")]

    out.append("\nSTATS (deck vs precon baseline): "
               f"lands {st['lands']} vs {base['lands']:.1f} · "
               f"ramp {st['ramp']} vs {base['ramp']:.1f} · "
               f"mana sources {st['sources']} vs {base['sources']:.1f} · "
               f"avg cost {st['avg_mv']:.2f} vs {base['avg_mv']:.2f} · "
               f"tutors {st['tutors']} vs {base['tutors']:.1f} · "
               f"salt {st['salt']:.1f} vs {base['salt']:.1f} · "
               f"combos {st['combos']}")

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
    """Stream an answer about one deck.

    All database work happens HERE, eagerly, before the iterator is returned:
    the web layer hands the stream to a response running on another thread,
    and SQLite connections do not cross threads.
    """
    question = (question or "").strip()
    if not question:
        raise ValueError("ask something")
    provider = provider or AnthropicProvider()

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
    return provider.stream(system, messages, MAX_ANSWER_TOKENS)
