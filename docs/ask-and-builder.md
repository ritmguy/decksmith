# Ask, Explain and the deck builder

Whetstone's LLM features: **Ask** (a chat about one deck), **Explain this** (a
one-click Ask about a finding) and the **deck builder** (a conversation that
settles a brief, then a draft the engine checks before it lands; Commander and
Brawl only since 2026-10-08), over a provider seam with a fallback chain and,
since 2026-09-15, per-member token logs. **Brew**, where a 60-card deck is
built with the person over many turns, uses the same seam, widened for tools.
It has its own reference, [`docs/brew.md`](brew.md). This file covers what
Brew changed about the shared parts: the seam, the SSE contract, the
guardrails and the usage log.

One rule governs all of it: **the model proposes and explains; the engine
measures and verifies.** Every request carries the engine's measurements as
authoritative context, and no drafted card lands until the engine resolves it.

Last verified against the code: 2026-10-08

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

**Commander only, since 2026-10-08 (`plans/brew.md` D22).** The one-shot
builder drafted 60-card lists from play rates and memory. That mechanism could
not see a card with zero decks: The Theorist, Jace Beleren, six days after
release, read `not_legal` and had no roles, no mechanics and no decks. A
60-card deck is now built in Brew, with the person, a few cards at a time.
"I like this guy as a commander, let's build" is still a brief and a build, so
Commander and Brawl stay here. **Import is unchanged** and takes every
format: bringing a deck in is a transaction, not a conversation.

**1. Brief.** `POST /api/build/brief` sends the whole transcript each turn; the
server keeps no state and reads only. `BRIEF_PREAMBLE` says this builder makes
Commander decks (and Brawl), allows at most two questions per conversation,
offers to build on every turn, and names the deck in 2–4 words that are not the
brief. A 60-card request is **recognised, not refused**: the model says in one
line that it belongs in Brew, asks nothing, and ends with the spec at once
(`format` the 60-card key, `commander` the card to build around or `""`,
`theme` what was asked for). Sending someone away with nothing is worse than
sending them somewhere. `brief_context` lists the Commander-type formats with
their populations, plus the 60-card format keys for the handoff. It used to
carry each constructed field's top 8 archetypes and the 25 most-played cards of
a named archetype; that material now belongs to Brew, whose model looks the
field up itself. A ready turn ends with a fenced JSON block (`name, format,
commander, theme, budget, bracket, prefer_owned`).
`_brief_stream` strips the fence from the text, holding back seven characters
so a half-written fence never flashes, and emits a typed `spec`. Malformed JSON
becomes a request to say "build it" again, never a half-parsed brief. The brief
card is editable in place, so a budget change costs no 10–20 s model turn. A
spec whose format is a 60-card one shows **Open in Brew** where **Build it**
was: it `POST /api/brew`s the brief as an `idea` seed, at Bo3 and effort high,
and opens the brew with the seed's words as its first turn. Openers on the
empty page come from `GET /api/build/openers`. The page shows the Commander
starter and one plain fallback sentence. The route's constructed archetypes,
with their share, are what Brew's start form offers as "most played right
now".

**2. Draft.** `POST /api/build` takes the spec (400 with neither commander nor
theme or an unknown format; 503 with no provider). **A 60-card format is a
400 carrying a ready Brew handoff**, checked before any model call:

```json
{"detail": "Build makes Commander decks. A Modern deck is built in Brew, ...",
 "brew": {"format": "modern", "seed": {"kind": "idea", "text": "<theme or commander>"},
          "name": "<spec name or null>"}}
```

`brew` is exactly what `POST /api/brew` reads, with `bo` and `effort` left to
Brew's defaults. It's an HTTP refusal, not text inside a 200, and `stream.ts`'s
`ApiError` keeps the body, so `BuildDeck` can hand over rather than make the
person retype. From the page it's reachable only if "Build it" was pressed
before the format table loaded; it's the backstop, and **Open in Brew** is the
path. `build_deck` sends `BUILD_PREAMBLE`, deck rules generated from
`formats.py` and split on `has_commander` (precon bands would build a 60-card
deck with half the lands), and an anchor. A named commander gets role
shortlists in its identity, 15 per role with 8 reserved for owned cards,
capped at an eighth of the budget per card. The constructed branch (the field
plus the matched archetype's lists, or format-wide play rates) is still in
`build_deck`, but no route reaches it.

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
| `{"delta": str}` | answer or decklist text | ask, brief, build, brew |
| `{"thinking": str}` | reasoning, never part of the answer | ask, brief, build, brew |
| `{"stage": str}` (+ `ms`, `problems`) | progress; `stage: "done"` carries `deck_id, name, cards, unresolved, commander` | build |
| `{"stage": "retry", "provider": str}` | the whole turn restarts on `provider`; throw away what the failed attempt showed | brew |
| `{"spec": {...}}` | the settled brief, typed | brief |
| `{"tool": str, "summary": str}` | a lookup or write the model asked for, as one readable line ("looking up reach for The Theorist, Jace Beleren") | brew |
| `{"batch": BrewBatch}` | the turn's batch, after the engine checked it, now pencilled in, with anything `refused` and why | brew |
| `{"thesis": Thesis}` | the whole thesis after the turn's change | brew |
| `{"risk": BrewRisk}` | a risk just recorded, or one re-raised because its number got worse | brew |
| `{"error": str}` | something is wrong with what you are reading | all |
| `{"done": true}` | the stream finished | all |

`spec` is typed for the same reason as `thinking`: structure dug out of prose
is the `delta` trap twice, so the fence never reaches the page (a route test
asserts it). Brew's four are typed for the same reason again. A batch, a thesis
or a risk parsed out of the answer's prose would be that trap a third time, so
the model writes them through tools and the server sends them as their own
events. They arrive at the **end** of a turn (a re-raised risk at the start),
because writes are applied only once the model has finished
([`docs/brew.md`](brew.md)). `tool` lines are progress, sent as each call
arrives: a turn at effort high can run a minute, and the lookups are the only
honest sign of what it is doing. Reasoning still never rides on `delta`.

`readSse` stops at the first `error`, though the server still sends `done`
after a truncation error. In Brew an `error` can follow the end-of-turn writes
(a turn cut off by length, or one that hit its 12-call cap); the page then
reloads the state to pick them up. Cheap refusals stay HTTP (400, 401, 404,
503), and so does Build's D22 handoff (above).

## Providers

**The seam** is `Provider.stream(system, messages, max_tokens) -> Iterator[str]`.
`stream_events` (typed `text | thinking | truncated`) is optional;
`advisor.events()` wraps `stream` for a provider without it.

**`tool_events` is the second widening** (2026-10-08, `plans/brew.md` D10,
approved by Chris there):

```
tool_events(system, messages, tools, max_tokens) -> Iterator[dict]
  {"type": "text" | "thinking", "text": str}
  {"type": "tool_call", "id", "name", "input": dict, "error"?: str}
  {"type": "truncated"}
  {"type": "stop", "reason": "end_turn" | "tool_use" | "max_tokens" | "refusal" | ..., "raw"?: {...}}
```

It's optional like `stream_events`. Brew is its only caller, and a provider
without it is skipped by the whole-turn retry rather than broken. `messages`
is the provider-neutral transcript (`tools.py`: `user` / `assistant` with
`tool_calls` / `tool` with `result`), and `tools` comes from
`advisor.tool_schemas(provider)`, which picks `tools.anthropic_tools()` or
`openai_tools()` by the provider's `tool_dialect`. Why tools at all: a Brew
build runs for many turns, and nobody knows on turn one what turn eight will
need. Ask still decides its context up front, and gets the lookups in the
next build (D24).

- **Anthropic.** A `tool_call` is yielded when its block closes, with the
  SDK's parsed input. Arguments are not eagerly streamed, because a
  half-parsed batch is the one input the loop can't act on. Top-level
  `cache_control` caches each call's whole prefix, which in a tool loop is
  most of the next call. **`stop` carries `raw`**: that call's content blocks
  as plain dicts, tagged with provider and model. On claude-opus-5 a call that
  stopped on `tool_use` must be continued with its assistant content exactly
  as it came, thinking-block signatures included. A block rebuilt from its
  text, or dropped, and the API refuses the continuation. `tool_messages`
  hands `raw` back only to the same provider **and** model, because a
  signature is good only for the model that wrote it. Brew never stores
  `raw`. The first live brew's 22 continuations were all accepted.
- **OpenAI dialect.** Argument fragments arrive keyed by `index`, not id, so
  calls are assembled per index and parsed once the stream ends. A fragment is
  not JSON, and parsing early is how a half-written `{"card": "The Th` would
  reach a tool. **Arguments that still don't parse come back on the
  `tool_call` as `error`**, and the loop answers the model "your arguments
  were not valid JSON" rather than run a tool on a guess. Having calls is the
  tool-use signal, because several servers finish a calling message with
  `stop`. `reasoning` and `reasoning_content` both map to thinking. There is
  no `raw`: nothing in this dialect needs a signature handed back.
- **`refusal`** passes through as a stop reason. Brew treats it as a failure
  of that provider, not an answer, and the next provider in the chain may give
  one.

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
| `DECKSMITH_CHAT_EFFORT` | Anthropic effort for Ask and Explain; default `medium` (`high` in Doppler). A brew never reads it (brew-merge M10, 2026-11-05) |
| `DECKSMITH_BREW_EFFORT` | the default effort for a new 60-card brew; default `high`. A Commander brew starts at `medium`, which no variable moves (M10). After that, effort is per build (`default_provider(effort=…)`). Not yet named in `compose.yaml` |

`default_provider(effort=None)` keeps the chat default, so every caller from
before Brew is unchanged. Only Anthropic reads effort: the OpenAI dialect's
`reasoning_effort` is a 400 on some models, so it isn't sent.

**Fallback** (`FallbackProvider`). A provider that fails **before its first text
token** falls through; one that fails after raises, because restarting would
splice two answers mid-sentence. Thinking does not count as started, since it
shows nothing to splice. A provider that ends cleanly with no text also falls
through, as reasoning models do at a tight `max_tokens` (groq gpt-oss-120b at
24). When all fail, **every** reason is reported in order; keeping only the last
once reported a real Anthropic failure as "groq produced no content".

**Whole-turn retry** (`FallbackProvider.whole`, through `advisor.whole_turn`).
This is the opposite rule, and deliberately a separate method rather than a
flag: a **Brew turn falls through at any point**, mid-sentence included. That
is safe because of how a turn is built. Every lookup is read-only and every
write is applied after the turn finishes, so a turn that dies on its fourth
lookup has changed nothing, and running it again from the top on the next
provider repeats questions, never edits. `attempt(provider)` is a generator
that returns its result. When a failed attempt had already shown anything
(text, reasoning or a lookup line), the stream gets **`{"stage": "retry",
"provider": <next>}`**. The page then throws that partial turn away: text is
the case it can't otherwise detect, and stale lookup lines would read as the
new attempt's. Every provider's failure is kept in order, as above, and usage
from failed attempts is kept too, because they still spent tokens.
`whole_turn` on a single provider runs the attempt once, and a failure
propagates. Ask and the brief keep the before-first-token rule.

**Lost outside Anthropic, by design:** system blocks flatten to one string and
`cache_control` has no equivalent, so the deck context costs full price every
question. That is why Anthropic stays first. **Graceful absence:** with nothing
configured, `available()` is false and every `_base()` payload says `llm: false`:
no Ask tab or Explain button, Build offers only paste and scan, no Brew link in
the nav, routes answer 503 (every Brew route included). Versions and compare
are not LLM features and keep working.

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
`[usage] … not recorded`. **`route`** is `ask` (Explain included), `brief`,
`build` or `brew`, one row per model call, so a revised build logs two and a
Brew turn logs one per step of its tool loop (7, 12 and 6 on the first live
brew's three turns). **`ok`** describes
the whole *request*: 1 if the stream reached `done`, 0 on an exception, so a
provider that failed inside a chain that recovered logs `ok = 1`.
**`input_tokens`** excludes cache reads, Anthropic's accounting; the OpenAI
dialect counts `cached_tokens` inside `prompt_tokens`, so they are subtracted
into `cache_read`. Its usage (`stream_options.include_usage`) arrives on a final
chunk with empty `choices`, and the last one wins. `output_tokens` include
reasoning.

`GET /api/admin/usage` (403 for non-admins) and `/admin` list every member,
zero included, with calls per route, token totals and last use. The API
returns every route it finds; `/admin`'s table has columns only for `ask`,
`brief` and `build`, so brew calls show in a member's total and in no route
column.
`usage.summary()` is the only code that opens another member's file, read-only,
and reads `llm_usage` alone. Admin is set by CLI (`decksmith user admin <name>`);
`decksmith user list` shows no usage. **Tokens, not dollars:** the repo has no
price table, and a dollar column would be wrong the day a price changes. **No
cap:** the log exists so any cap comes from measured numbers.

## Guardrails

Deviating from any of these needs Chris's explicit OK.

1. **The model proposes, the engine verifies**: no unmeasured number, no unresolved card.
2. **The seam stays small**: `stream_events` (2026-09-02) is optional; `usage` changed no signature. **Widened 2026-10-08 with Chris's approval** (`plans/brew.md` D10): the optional `tool_events`, `raw` on its `stop`, and `whole`/`whole_turn` for the whole-turn retry. `stream` and `stream_events` are unchanged.
3. **`annotate.py` stays outside the seam**: 50% Batches, per-model eval calibration.
4. **Graceful absence**: no provider, no LLM control, never a broken button.
5. **The browser never talks to a provider**; keys stay on the server.
6. **`decksmith/` never imports a web framework**; `web/app.py` adapts.
7. **`claude-opus-5`**, not downgraded for cost without Chris; omit `thinking`.
8. **No new dependencies**, python or npm.
9. **One SSE contract**, the events above: the original six, Brew's `tool`, `batch`, `thesis` and `risk`, and the `retry` stage.
10. **SQLite connections never cross threads**: read before the iterator, or connect inside it. **And a sync generator that holds a connection across its yields is pinned to one thread** (`_pinned`, below).
11. **Ask and brief never write; build writes only at landing.** A Brew turn writes in two places: setup, which keeps the pencilled batches, and the end of the turn, after the model has finished.

### Guardrail 10, amended (2026-10-08)

"Connect inside the generator" isn't enough on its own. `StreamingResponse`
drives a sync generator through `iterate_in_threadpool`, one
`anyio.to_thread.run_sync(next, …)` **per chunk**, each on whichever worker is
idle. Measured 2026-10-08: four concurrent streams of six steps each ran on
**2–4 different threads each**. A generator that opens a connection and uses it
across its yields then touches it from a thread that didn't make it, and
`sqlite3` raises mid-stream. Quiet traffic hides this, because the last idle
worker gets reused. One other request at the same moment is enough. With
pinning off, the 4-concurrent test failed 3 runs of 3.

`_pinned(chunks)` in `web/app.py` runs the generator start to finish on **one
dedicated thread**, and the event loop receives its chunks through an anyio
memory stream (no new dependency: Starlette already depends on anyio). Its
`finally` blocks (the connection closing, `_record_usage`) run on that thread
too. A client that goes away closes the receiving end, the next send fails,
and the producer closes the generator on its own thread. The buffer is
unbounded so the model's stream never waits on a slow phone.

**Pinned:** the Brew turn, which runs its lookups between events on its own
connection, and **`api_build`**, which holds its landing connection across
the model's whole stream (the same latent bug, found by P5 and applied at
integration). **Not pinned:** Ask and the brief. They read before the iterator,
and their `_record_usage` opens and closes its connection inside a single
step.

## Limits and known gaps

Read from the code on 2026-09-15, and again on 2026-10-08 for what Brew
changed; none reproduced. Brew's own gaps are in [`docs/brew.md`](brew.md).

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
  `BRACKET:` line and salt in `deck_context`. **Moot since 2026-10-08**: no route
  builds a constructed deck (D22).
- **A truncated primary with no text defeats the fallback**: `truncated` is
  yielded before the chain falls through, so Ask shows the length error and
  drops the fallback's answer, and a build raises "ran out of room". (Brew's
  whole-turn retry doesn't fall through on truncation either: a `max_tokens`
  stop ends the turn with what it collected, and an `error`.)
- ~~A non-Anthropic key with no model name is a 500, not a 503~~ **a 503 since
  2026-10-08**: `_provider()` maps `ValueError` as well as `RuntimeError`.
  `llm` still reads true, so the controls show and answer 503. With
  `DECKSMITH_CHAT_MODEL` set there is no error; that name goes to the provider.
- Unknown chain names are skipped silently; a brief's name is not de-duplicated;
  one effort for Ask, brief and build (Brew's is per build).
- **The OpenAI tool dialect is untested live.** Its fragment assembly and
  `error` on bad arguments are tested on hand-built streams only.
- **Unverified:** a live non-Anthropic call with `include_usage` (a server
  rejecting unknown fields fails every call); an aborted call likely logs no row.

## Code and tests

| Where | What |
|---|---|
| `decksmith/advisor.py`, `decksmith/usage.py` | seam (`tool_events`, `whole_turn`), providers, chain, contexts, brief, verify, build; `record`, `summary` |
| `decksmith/tools.py`, `decksmith/brew.py` | the tool registry and neutral transcript; the Brew turn ([`docs/brew.md`](brew.md)) |
| `web/app.py` | ask, brief, build, openers, brew and admin-usage routes; `_record_usage`, `_pinned`, `_opener` |
| `webapp/src/lib/stream.ts`, `lib/askbus.svelte.ts` | SSE reader (all ten events; `ApiError` keeps the body); deck-scoped conversation |
| `components/AskDeck.svelte`, `Finding.svelte`, `BuildDeck.svelte` | Ask tab; Explain button; build runner and the D22 handoff |
| `pages/Build.svelte`, `pages/Admin.svelte` | brief chat, spec card and **Open in Brew**; usage table |
| `tests/test_advisor.py`, `tests/test_usage_metering.py` | grounding, fallback, build loop, reasoning off `delta`; usage parsing |
| `tests/test_advisor_tools.py` | both tool dialects over recorded streams, `raw` round trip, argument fragments, `whole_turn` and `retry` |
| `tests/test_web.py`, `tests/test_auth.py`, `tests/test_web_brew.py` | SSE routes, typed `spec`, Build's D22 400, per-member rows, admin 403, `summary()`; Brew routes and pinning under four concurrent turns |

Design record: `plans/llm-interaction.md`, `chat-builder.md`, `multi-user.md` D15–D16, `brew.md` (local, untracked).
