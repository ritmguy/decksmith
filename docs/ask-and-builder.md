# Ask, Explain and the deck builder

Whetstone's LLM features: **Ask** (a chat about one deck), **Explain this** (a
one-click Ask about a finding) and the **deck builder** (a conversation that
settles a brief, then a draft the engine checks before it lands), over a
provider seam with a fallback chain and, since 2026-09-15, per-member token logs.

One rule governs all of it: **the model proposes and explains; the engine
measures and verifies.** Every request carries the engine's measurements as
authoritative context, and no drafted card lands until the engine resolves it.

Last verified against the code: 2026-09-15

## Ask and Explain

`POST /api/deck/{id}/ask` with `{question, history}` streams an answer through
`advisor.ask_events`, on a read-only connection. The model gets four system
blocks, in order:

1. **`PREAMBLE`**: measurements are authoritative; name cards, from the lists
   below first, and say which came from memory; never answer "what should I
   add" by pointing at the Add-a-card search; cite the population STATS names.
2. **`deck_context`**, built from the audit: STATS against the named population
   (190 precons, or the tournament field), the matched archetype, the curve,
   every finding **with its evidence** (cards, prices, `*owned*`, bands), the
   upgrade plan, and the card list with roles. Evidence used to be dropped: the
   model got "swap in 5 lands for $0.00" with the five lands deleted.
3. **`corpus_context`**, cards *not* in the deck: what its archetype plays and
   role shortlists in its colours. Without it the model knew no card outside
   the deck, so "what should I add" had no honest answer.
4. **`mentioned_cards`**, cards named in the question, matched exactly against
   37,471 playable names, with format legality, price, roles and oracle text.
   Asked "strike it rich?", the advisor once answered legality from memory
   while the `legality` table sat one query away.

Blocks 1–3 carry `cache_control`, so a follow-up re-reads them at cache rates;
block 4 changes every question, so it goes last, uncached. History: 20 turns.

**Explain this** has no endpoint. With `llm` true, each finding's body has an
`Explain this →` button that parks `Explain the "<code in words>" finding —
<claim> — and what I should do about it.` on `askbus.pending`; the deck page
switches to Ask and `AskDeck` consumes it once (copy, clear, send).

**The conversation lives in `lib/askbus.svelte.ts`**, so it survives a tab
switch. It is keyed by `scopeOf(deckId, created_at)`, not the id, because ids
were recycled: deck 199 was deleted, the next deck came back as 199, and the
first deck's chat was sent as the second's history.

**Truncation is reported.** `max_tokens` is thinking plus output; at 2,048 an
answer stopped mid-sentence with a clean `done`. `MAX_ANSWER_TOKENS` is now
6,144, and a `max_tokens` stop sends an `error` after the partial answer.

## The deck builder

`pages/Build.svelte` settles a **brief** by conversation, replacing a six-field
form that built "jeskai control - spicy" without asking what it meant;
`components/BuildDeck.svelte` runs the build.

**1. Brief.** `POST /api/build/brief` sends the whole transcript each turn; the
server keeps no state and reads only. `BRIEF_PREAMBLE` allows at most two
questions per conversation, offers to build on every turn, and names the deck
in 2–4 words that are not the brief. `brief_context` lists every format and
whether it has a population (30+ decks), each field's top 8 archetypes, and the
25 most-played cards of the archetype the person named. A ready turn ends with a fenced JSON
block (`name, format, commander, theme, budget, bracket, prefer_owned`).
`_brief_stream` strips the fence from the text, holding back seven characters
so a half-written fence never flashes, and emits a typed `spec`. Malformed JSON
becomes a request to say "build it" again, never a half-parsed brief. The brief
card is editable in place, so a budget change costs no 10–20 s model turn.
Openers on the empty page come from `GET /api/build/openers`: the four
most-played archetypes, with their share.

**2. Draft.** `POST /api/build` takes the spec (400 with neither commander nor
theme or an unknown format; 503 with no provider). `build_deck` sends
`BUILD_PREAMBLE`, deck rules generated from `formats.py` and split on
`has_commander` (precon bands would build a 60-card deck with half the lands),
and an anchor. A named commander gets role shortlists in its identity, 15 per
role with 8 reserved for owned cards, capped at an eighth of the budget per
card. Constructed gets the field plus the matched archetype's lists, or
format-wide play rates.

**3. Verify, in memory.** `verify_draft` reuses the paste parser, so an invented
card fails exactly like a typo. It checks unresolved names, a missing commander,
colour identity, **format legality and copy limits** (`legality.problems`, the
same module `audit` uses for `ILLEGAL_CARD`/`COPY_LIMIT`), deck and sideboard
size, and price against budget with 5% tolerance ($200 landed at $202.72 and
passed). The old hand-rolled copy count never read the `legality` table and
flagged `Relentless Rats x30`; the shared rules exempt basics and the cards
whose text sets their own limit.

**4. One revision**, with the problems as a list; the second draft lands as-is,
and anything still wrong is what the audit reports.

**5. Landing.** `E.import_text`, `source='llm'`, audit persisted. **Nothing is
written before this stage**, so **Stop** (an `AbortController`, also fired on
unmount) leaves nothing behind. The name is the spec's, else (de-duplicated)
the drafted `Name` line, the commander's short name, or the theme.

**Timing.** A build is up to **two sequential model calls**, each with
`MAX_DRAFT_TOKENS = 16384` of thinking plus output. Measured: a build took 64.6 s
with the first output token at 61.2 s; a Meren draft spent 4,338 of 5,174 output
tokens reasoning; a harder brief used up the old 8,192 without writing a card.
A cut-off draft raises "ran out of room" rather than feed a doomed revision.
Stages print `[build] <stage> at Ns (+Ns)` to the web logs and send `ms`.

**Why reasoning streams, on its own event.** For those 61 seconds reasoning is
all that happens, so it streams as `thinking`. On opus-5 it is empty (a
zero-length `thinking_delta` beside a 1,140-character signature), so a browser
clock fills the wait ("Drafting a list… · 47s"); groq's gpt-oss-120b returned
317 readable characters. It never rides on `delta`: the builder parses deltas
as the decklist, and Ask appends them to the answer.

## The SSE contract

Every streaming route sends `data: <json>\n\n` with `Cache-Control: no-store`;
`lib/stream.ts` is the only reader.

| Event | Meaning | Routes |
|---|---|---|
| `{"delta": str}` | answer or decklist text | ask, brief, build |
| `{"thinking": str}` | reasoning, never part of the answer | ask, brief, build |
| `{"stage": str}` (+ `ms`, `problems`) | progress; `stage: "done"` carries `deck_id, name, cards, unresolved, commander` | build |
| `{"spec": {...}}` | the settled brief, typed | brief |
| `{"error": str}` | something is wrong with what you are reading | all |
| `{"done": true}` | the stream finished | all |

`spec` is typed for the same reason as `thinking`: structure dug out of prose
is the `delta` trap twice, so the fence never reaches the page (a route test
asserts it). `readSse` stops at the first `error`, though the server still sends
`done` after a truncation error. Cheap refusals stay HTTP (400, 401, 404, 503).

## Providers

**The seam** is `Provider.stream(system, messages, max_tokens) -> Iterator[str]`.
`stream_events` (typed `text | thinking | truncated`) is optional;
`advisor.events()` wraps `stream` for a provider without it.

**Ten providers.** `AnthropicProvider` omits the `thinking` parameter (opus-5
stays adaptive) and sends `output_config.effort`. `OpenAICompatProvider` serves
the nine `OPENAI_COMPAT` entries (openai, groq, openrouter, deepinfra, together,
fireworks, baseten, huggingface, cerebras), which differ only by key and base
URL. It streams raw SSE over `httpx2`, already installed by the anthropic SDK,
and maps a `reasoning` delta to `thinking`. Configuration is `.env.example`
Part 2; a `.env` variable reaches the container only if `compose.yaml` names it.

| Variable | Effect |
|---|---|
| `DECKSMITH_PROVIDERS` | ordered chain, e.g. `anthropic,groq`; wins over `DECKSMITH_PROVIDER` |
| `DECKSMITH_PROVIDER` | one provider; neither set means `anthropic` |
| `ANTHROPIC_API_KEY` / `ANTHROPIC_AUTH_TOKEN` | configures Anthropic |
| `<NAME>_API_KEY` | configures that provider; unconfigured chain entries are skipped |
| `OPENAI_BASE_URL` | points `openai` at Ollama/vLLM/LM Studio; configured without a key |
| `DECKSMITH_CHAT_MODEL` | Anthropic model, then `DECKSMITH_MODEL`, then `claude-opus-5` |
| `DECKSMITH_MODEL_<NAME>` | non-Anthropic model; falls back to `DECKSMITH_CHAT_MODEL`, else raises |
| `DECKSMITH_CHAT_EFFORT` | Anthropic effort for ask, brief and build; default `medium` |

**Fallback** (`FallbackProvider`). A provider that fails **before its first text
token** falls through; one that fails after raises, because restarting would
splice two answers mid-sentence. Thinking does not count as started, since it
shows nothing to splice. A provider that ends cleanly with no text also falls
through, as reasoning models do at a tight `max_tokens` (groq gpt-oss-120b at
24). When all fail, **every** reason is reported in order; keeping only the last
once reported a real Anthropic failure as "groq produced no content".

**Lost outside Anthropic, by design:** system blocks flatten to one string and
`cache_control` has no equivalent, so the deck context costs full price every
question. That is why Anthropic stays first. **Graceful absence:** with nothing
configured, `available()` is false and every `_base()` payload says `llm: false`:
no Ask tab or Explain button, Build offers only paste and scan, routes answer 503.

## Usage logging (2026-09-15)

When a call finishes, the provider appends one `usage_row` (`provider, model,
input_tokens, output_tokens, cache_read, cache_write`) to its `usage` list.
**An attribute, never an event:** every consumer of `events()` treats an
unknown type as text, so a usage event would print into the Ask answer and land
in a build's decklist. `FallbackProvider` keeps rows from every provider it
tried, failed or silent ones too, because they still spent tokens.

Each SSE route calls `_record_usage(user, route, provider, ok)` in its
generator's `finally`, on a connection opened there, and writes to the
**member's own file**: `llm_usage (id, at, route, provider, model, input_tokens,
output_tokens, cache_read, cache_write, ok)`. It never raises; a failure prints
`[usage] … not recorded`. **`route`** is `ask` (Explain included), `brief` or
`build`, one row per model call, so a revised build logs two. **`ok`** describes
the whole *request*: 1 if the stream reached `done`, 0 on an exception, so a
provider that failed inside a chain that recovered logs `ok = 1`.
**`input_tokens`** excludes cache reads, Anthropic's accounting; the OpenAI
dialect counts `cached_tokens` inside `prompt_tokens`, so they are subtracted
into `cache_read`. Its usage (`stream_options.include_usage`) arrives on a final
chunk with empty `choices`, and the last one wins. `output_tokens` include
reasoning.

`GET /api/admin/usage` (403 for non-admins) and `/admin` list every member,
zero included, with calls per route, token totals and last use.
`usage.summary()` is the only code that opens another member's file, read-only,
and reads `llm_usage` alone. Admin is set by CLI (`decksmith user admin <name>`);
`decksmith user list` shows no usage. **Tokens, not dollars:** the repo has no
price table, and a dollar column would be wrong the day a price changes. **No
cap:** the log exists so any cap comes from measured numbers.

## Guardrails

Deviating from any of these needs Chris's explicit OK.

1. **The model proposes, the engine verifies**: no unmeasured number, no unresolved card.
2. **The seam stays small**: `stream_events` (2026-09-02) is optional; `usage` changed no signature.
3. **`annotate.py` stays outside the seam**: 50% Batches, per-model eval calibration.
4. **Graceful absence**: no provider, no LLM control, never a broken button.
5. **The browser never talks to a provider**; keys stay on the server.
6. **`decksmith/` never imports a web framework**; `web/app.py` adapts.
7. **`claude-opus-5`**, not downgraded for cost without Chris; omit `thinking`.
8. **No new dependencies**, python or npm.
9. **One SSE contract**, the six events above.
10. **SQLite connections never cross threads**: read before the iterator, or connect inside it.
11. **Ask and brief never write; build writes only at landing.**

## Limits and known gaps

Read from the code on 2026-09-15; none reproduced.

- ~~Draft verification skips format legality~~ **fixed 2026-09-15.**
  `BUILD_PREAMBLE`'s claim is now true: `verify_draft` refuses banned,
  not-legal and over-limit cards through `decksmith/legality.py`.
- ~~A built deck's result has no severity line~~ **fixed 2026-09-15.** The
  `done` event carries `findings: {errors, warns, total}` like import's, from
  `findings.counts`, emitted in `advisor.build_deck`.
- ~~A card named in a brief reads "NOT LEGAL"~~ **fixed 2026-09-15.** With no
  format settled, `mentioned_cards` lists each card's status across every format
  the app builds, grouped (`LEGAL in …; BANNED in …`), because the brief is
  exactly where "is this still Standard-legal?" gets asked — dropping the clause
  would hand that answer back to the model's memory. A card with no row reads
  "legality not listed", not "NOT LEGAL".
- ~~A themed build in Pioneer, Legacy, Vintage or Pauper gets no card list~~
  **fixed 2026-09-15.** `_field_shortlists` returns "" when it has no play-rate
  lists, so the role-shortlist fallback runs: those briefs now carry ~3k
  characters of real candidates where they carried none. The `COMMANDER:` line
  is gated on `has_commander` (constructed gets `BUILD AROUND:`), and so are the
  `BRACKET:` line and salt in `deck_context`.
- **A truncated primary with no text defeats the fallback**: `truncated` is
  yielded before the chain falls through, so Ask shows the length error and
  drops the fallback's answer, and a build raises "ran out of room".
- **A non-Anthropic key with no model name is a 500, not a 503**: `_provider()`
  maps only `RuntimeError`, and `llm` still reads true. With
  `DECKSMITH_CHAT_MODEL` set there is no error; that name goes to the provider.
- Unknown chain names are skipped silently; a brief's name is not de-duplicated; one effort for all.
- **Unverified:** a live non-Anthropic call with `include_usage` (a server
  rejecting unknown fields fails every call); an aborted call likely logs no row.

## Code and tests

| Where | What |
|---|---|
| `decksmith/advisor.py`, `decksmith/usage.py` | seam, providers, chain, contexts, brief, verify, build; `record`, `summary` |
| `web/app.py` | ask, brief, build, openers and admin-usage routes; `_record_usage` |
| `webapp/src/lib/stream.ts`, `lib/askbus.svelte.ts` | SSE reader; deck-scoped conversation |
| `components/AskDeck.svelte`, `Finding.svelte`, `BuildDeck.svelte` | Ask tab; Explain button; build runner |
| `pages/Build.svelte`, `pages/Admin.svelte` | brief chat and spec card; usage table |
| `tests/test_advisor.py`, `tests/test_usage_metering.py` | grounding, fallback, build loop, reasoning off `delta`; usage parsing |
| `tests/test_web.py`, `tests/test_auth.py` | SSE routes, typed `spec`, per-member rows, admin 403, `summary()` |

Design record: `plans/llm-interaction.md`, `chat-builder.md`, `multi-user.md` D15–D16 (local, untracked).
