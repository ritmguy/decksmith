# Ask, Explain and the provider seam

Whetstone's conversation features outside Brew: **Ask** (a chat about one
deck, with the engine's read-only lookups and a hand-off to Brew) and
**Explain this** (a one-click Ask about a finding). This file also covers
what every model call shares: the provider seam and its fallback chain, the
SSE contract, the per-member token log (since 2026-09-15) and the guardrails.
**Brew**, where Commander and 60-card decks are built with the person over
many turns, has its own reference, [`docs/brew.md`](brew.md). The Match log's
game review (game memory B3) runs on the same tool loop; its record is
`plans/game-memory.md`.

**The deck builder retired on 2026-11-05** (brew-merge Stage B). Build's
brief, draft and landing are gone, and Brew builds Commander decks too. What
Build was, and where each part went, is under
[The deck builder (retired)](#the-deck-builder-retired-2026-11-05). Its
measurements still size every model call's budget.

One rule governs all of it: **the model proposes and explains; the engine
measures and verifies.** Every request carries the engine's measurements as
authoritative context, and no card lands in a deck until the engine resolves
and checks it.

Last verified against the code: 2026-11-20

## Ask and Explain

`POST /api/deck/{id}/ask` with `{question, history}` streams an answer through
`advisor.ask_events`, on the engine's one tool loop (`decksmith/turn.py`,
brew-merge M4). The deck's context is read on the request thread, on a
read-only connection, before the stream starts. The model gets four system
blocks, in order:

1. **`PREAMBLE`**, plus `ASK_LOOKUPS`: measurements are authoritative; name
   cards, from the lists below first, and say which came from memory; never
   answer "what should I add" by pointing at the Add-a-card search; cite the
   population STATS names. `ASK_LOOKUPS` names the lookups this format is
   offered and the hand-off rule (below).
2. **`deck_context`**, built from the audit: STATS against the named population
   (the WotC precons, or the tournament field), the matched archetype, the
   curve, every finding **with its evidence** (cards, prices, `*owned*`,
   bands), the upgrade plan, the card list with roles, the deck's own MTGA
   results, and its checked game notes (game memory B5). Evidence used to be
   dropped: the model got "swap in 5 lands for $0.00" with the five lands
   deleted.
3. **`corpus_context`**, cards *not* in the deck: what its archetype plays and
   role shortlists in its colours. Without it the model knew no card outside
   the deck, so "what should I add" had no honest answer.
4. **`mentioned_cards`**, cards named in the question, matched exactly against
   the scanner's closed set of playable names (37,471 on 2026-09-15), with
   format legality, price, roles and oracle text. Asked "strike it rich?", the
   advisor once answered legality from memory while the `legality` table sat
   one query away.

Blocks 1–3 carry `cache_control`, so a follow-up re-reads them at cache rates;
block 4 changes every question, so it goes last, uncached. History: 20 turns.

**Lookups (M4, 2026-11-05).** Ask used to see only what was chosen for it
before it read a word, so "is that on Arena?" or "what would 24 lands do?" was
answered from memory. It now has Brew's read tools (`ASK_READS`: `card`,
`search`, `reach`, `field`, `archetype`, `measure`, `manabase`, `my_decks`,
`deck`, `compare`; `field` and `archetype` drop out on a Commander deck, as in
Brew) for up to `ASK_MAX_STEPS = 8` model calls of `MAX_ANSWER_TOKENS` each.
Eight calls without an answer is a question that wants Brew. The lookups run
on a connection the stream opens on its own pinned thread, and that connection
is SQLite `query_only` for the whole turn, so "Ask never writes" is the
database's rule and not only the prompt's.

**The hand-off.** Ask has one tool of its own, `handoff`. When the person wants
a change made, the model calls it with what was agreed (card by card), what the
person said Brew must keep to, and its readings of the deck.
`advisor.check_handoff` checks it **without writing**, with the same reading
Brew gives a batch: every name resolves, every added card is legal in the
format and (in Commander) inside the identity, every cut card is in the deck.
An accepted hand-off streams as `{"handoff"}`, and the drawer offers it as
**Brew these changes**. Pressing it `POST /api/brew`s with `from_ask`, which
continues the deck's open brew or starts one, and the brew opens with a "From
Ask" block (`BrewFromAsk.svelte`). Nobody explains the deck twice.

**Explain this** has no endpoint. With `llm` true, each finding's body has an
`Explain this →` button that parks `Explain the "<code in words>" finding —
<claim> — and what I should do about it.` on `askbus.pending`; the deck page
opens Ask and `AskDeck` consumes it once (copy, clear, send).

**The conversation lives in `lib/askbus.svelte.ts`**, so it survives a tab
switch. It is keyed by `scopeOf(deckId, created_at)`, not the id, because ids
were recycled: deck 199 was deleted, the next deck came back as 199, and the
first deck's chat was sent as the second's history.

**Truncation is reported.** `max_tokens` is thinking plus output; at 2,048 an
answer stopped mid-sentence with a clean `done`. `MAX_ANSWER_TOKENS` is now
6,144, and a `max_tokens` stop, or the step cap, sends an `error` after the
partial answer.

`advisor.ask` is the plain one-call path (no lookups, no hand-off); since M4
no route uses it, only tests.

## The deck builder (retired 2026-11-05)

Build was `/build`: a conversation that settled a **brief** (`POST
/api/build/brief`, `BRIEF_PREAMBLE`, a typed `{"spec"}` event), then a one-shot
**draft** (`POST /api/build`, `build_deck`, `BUILD_PREAMBLE`), checked in
memory by `verify_draft`, revised once, and **landed** through
`E.import_text` as `source='llm'`. It replaced a six-field form that built
"jeskai control - spicy" without asking what it meant. From 2026-10-08 it made
Commander and Brawl decks only (`plans/brew.md` D22): the one-shot draft could
not see a card with zero decks, and The Theorist, Jace Beleren, six days after
release, read `not_legal` and had no roles, no mechanics and no decks.

brew-merge (`plans/brew-merge.md`) reversed D1 and D22 to keep one engine.
Where each part went:

| Build had | Now |
|---|---|
| the brief chat, `BRIEF_PREAMBLE`, `{"spec"}` | Brew's start box, read as you type with no model call (`POST /api/brew/read`, `brew.read_intent`, M6) |
| `GET /api/build/openers` | `GET /api/brew/openers` |
| the one-shot draft (`build_deck`) | **Build the rest** (M2): `{"fill": true}` on a Brew turn fills every empty slot as one pencilled batch |
| budget with 5% tolerance, target bracket | M9: hard on Build the rest (`brew.BUDGET_TOLERANCE = 1.05`), soft on a turn of words |
| `verify_draft` | its legality, copy-limit and identity checks, lifted into `legality.py` (E1) and run by Brew's `propose` check and Ask's `check_handoff` |
| `pages/Build.svelte`, `components/BuildDeck.svelte` | gone; `/build` and `/import` redirect to `/brew` and `/brew?import` |
| `advisor.resolve_archetype` | kept: an archetype seed in Brew resolves through it |

Decks Build made keep `source='llm'` and their "made with Build" label.

**The measurements that outlived it.** A build was up to two sequential model
calls, each with `MAX_DRAFT_TOKENS = 16384` of thinking plus output. Measured:
a build took 64.6 s with the first output token at 61.2 s; a Meren draft spent
4,338 of 5,174 output tokens reasoning; a harder brief used up the old 8,192
without writing a card. That is why `tool_events` still defaults to
`MAX_DRAFT_TOKENS` and Brew's `MAX_STEP_TOKENS` is 16,384: a Build-the-rest
fill of ~37 cards needs as much.

**Why reasoning streams, on its own event.** For those 61 seconds reasoning was
all that happened, so it streamed as `thinking`. On opus-5 it is empty (a
zero-length `thinking_delta` beside a 1,140-character signature), so a browser
clock fills the wait; groq's gpt-oss-120b returned 317 readable characters. It
never rides on `delta`: the builder parsed deltas as the decklist, and Ask and
Brew append them to the answer.

## The SSE contract

Every streaming route sends `data: <json>\n\n` with `Cache-Control: no-store`;
`lib/stream.ts` is the only reader. The streaming routes are Ask, the Brew
turn and the game review.

| Event | Meaning | Routes |
|---|---|---|
| `{"delta": str}` | answer text | ask, brew, review |
| `{"thinking": str}` | reasoning, never part of the answer | ask, brew, review |
| `{"stage": "retry", "provider": str}` | the whole turn restarts on `provider`; throw away what the failed attempt showed | ask, brew, review |
| `{"stage": "filling", "slots": int}` | a Build the rest turn has begun, with this many empty slots | brew |
| `{"tool": str, "summary": str}` | a lookup or write the model asked for, as one readable line ("looking up reach for The Theorist, Jace Beleren") | ask, brew, review |
| `{"batch": BrewBatch}` | the turn's batch, after the engine checked it, now pencilled in, with anything `refused` and why | brew |
| `{"thesis": Thesis}` | the whole thesis after the turn's change | brew |
| `{"risk": BrewRisk}` | a risk just recorded, or one re-raised because its number got worse | brew |
| `{"field_edit": FieldEdit}` | a rename, merge or forget of the member's own field that Brew proposes; applied only when pressed, through `/api/field` | brew |
| `{"handoff": Handoff}` | what Ask settled, offered as "Brew these changes"; Ask never writes | ask |
| `{"error": str}` | something is wrong with what you are reading | all |
| `{"done": true}` | the stream finished | all |

Retired with Build on 2026-11-05: `{"spec"}` (the settled brief) and Build's
progress `{"stage": str}` with `ms`, `problems`, and a `done` stage carrying
the landed deck.

Every structured event is typed for the same reason as `thinking`: structure
dug out of prose is the `delta` trap twice. `spec` was the first; a batch, a
thesis, a risk or a hand-off parsed out of the answer's prose would be the
same trap again, so the model writes them through tools and the server sends
them as their own events. Brew's arrive at the **end** of a turn (a re-raised
risk at the start), because writes are applied only once the model has
finished ([`docs/brew.md`](brew.md)). `tool` lines are progress, sent as each
call arrives: a turn at effort high can run a minute, and the lookups are the
only honest sign of what it is doing. Reasoning still never rides on `delta`.

`readSse` stops at the first `error`, though the server still sends `done`
after a truncation error. In Brew an `error` can follow the end-of-turn writes
(a turn cut off by length, or one that hit its 20-call cap); the page then
reloads the state to pick them up. Cheap refusals stay HTTP (400, 401, 404,
503).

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

It's optional like `stream_events`. Its one caller is `turn.run`, the tool
loop that Brew, Ask (since M4) and the game review (game memory B3) share; a
provider without it is skipped by the whole-turn retry rather than broken, and
Ask falls back to one plain call. `messages` is the provider-neutral
transcript (`tools.py`: `user` / `assistant` with `tool_calls` / `tool` with
`result`), and `tools` comes from `advisor.tool_schemas(provider)`, which
picks `tools.anthropic_tools()` or `openai_tools()` by the provider's
`tool_dialect`. Why tools at all: a Brew build runs for many turns, and nobody
knows on turn one what turn eight will need. Ask got the same lookups on
2026-11-05: its context is still decided up front, and the lookups cover what
that context did not anticipate.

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
- **`refusal`** passes through as a stop reason. The loop treats it as a
  failure of that provider, not an answer, and the next provider in the chain
  may give one.

**Ten providers.** `AnthropicProvider` omits the `thinking` parameter (opus-5
stays adaptive) and sends `output_config.effort`. `OpenAICompatProvider` serves
the nine `OPENAI_COMPAT` entries (openai, groq, openrouter, deepinfra, together,
fireworks, baseten, huggingface, cerebras), which differ only by key and base
URL. It streams raw SSE over `httpx2`, already installed by the anthropic SDK,
and maps a `reasoning` delta to `thinking`. Configuration is `.env.example`
Part 2; a `.env` variable reaches the container only if `compose.yaml` names it
(a Doppler secret reaches it either way, [`docs/doppler.md`](doppler.md)).

| Variable | Effect |
|---|---|
| `DECKSMITH_PROVIDERS` | one provider, or an ordered chain, e.g. `anthropic,groq`; unset means `anthropic`. The singular `DECKSMITH_PROVIDER` is its older name and loses to it |
| `ANTHROPIC_API_KEY` / `ANTHROPIC_AUTH_TOKEN` | configures Anthropic |
| `<NAME>_API_KEY` | configures that provider; unconfigured chain entries are skipped |
| `OPENAI_BASE_URL` | points `openai` at Ollama/vLLM/LM Studio; configured without a key |
| `DECKSMITH_MODEL_ANTHROPIC` | Anthropic model, default `claude-opus-5`. `DECKSMITH_CHAT_MODEL` is its older name. `DECKSMITH_MODEL` is the annotation model and chat doesn't read it (2026-12-16) |
| `DECKSMITH_MODEL_<NAME>` | any other provider's model; raises when unset |
| `DECKSMITH_CHAT_EFFORT` | Anthropic effort for Ask and Explain; default `medium` (`high` in Doppler). A brew never reads it (brew-merge M10, 2026-11-05) |
| `DECKSMITH_BREW_EFFORT` | the default effort for a new 60-card brew; default `high`. A Commander brew starts at `medium`, which no variable moves (M10). After that, effort is per build (`default_provider(effort=…)`) |
| `DECKSMITH_REVIEW_EFFORT` | the game review's effort; default `high` (`web/app.py`) |
| `DECKSMITH_NOTE_WRITER_MODEL`, `DECKSMITH_NOTE_CHECKER_MODEL` | the game notes' writer and checker; default `claude-sonnet-5` and `claude-opus-5` (`gamenotes.py`) |
| `DECKSMITH_CHAT_CUTOFF` | the model's knowledge cutoff, for "newer than you" on a card; default `2026-06-30` |

The last four are not named in `compose.yaml` (checked 2026-11-20), so they
reach the container only through Doppler.

`default_provider(effort=None, model=None)` keeps the chat default, so every
caller from before Brew is unchanged; the notes pass `model`. Only Anthropic
reads effort: the OpenAI dialect's `reasoning_effort` is a 400 on some models,
so it isn't sent.

**Fallback** (`FallbackProvider`). A provider that fails **before its first text
token** falls through; one that fails after raises, because restarting would
splice two answers mid-sentence. Thinking does not count as started, since it
shows nothing to splice. A provider that ends cleanly with no text also falls
through, as reasoning models do at a tight `max_tokens` (groq gpt-oss-120b at
24). When all fail, **every** reason is reported in order; keeping only the last
once reported a real Anthropic failure as "groq produced no content".

**Whole-turn retry** (`FallbackProvider.whole`, through `advisor.whole_turn`).
This is the opposite rule, and deliberately a separate method rather than a
flag: a **tool-loop turn falls through at any point**, mid-sentence included.
That is safe because of how a turn is built. Every lookup is read-only and
every write is applied after the turn finishes (Ask's hand-off is only a
check), so a turn that dies on its fourth lookup has changed nothing, and
running it again from the top on the next provider repeats questions, never
edits. `attempt(provider)` is a generator that returns its result. When a
failed attempt had already shown anything (text, reasoning or a lookup line),
the stream gets **`{"stage": "retry", "provider": <next>}`**. The page then
throws that partial turn away: text is the case it can't otherwise detect, and
stale lookup lines would read as the new attempt's. Every provider's failure
is kept in order, as above, and usage from failed attempts is kept too,
because they still spent tokens. `whole_turn` on a single provider runs the
attempt once, and a failure propagates. Brew, Ask and the game review all run
this way; only the plain `stream` path keeps the before-first-token rule.

**Lost outside Anthropic, by design:** system blocks flatten to one string and
`cache_control` has no equivalent, so the deck context costs full price every
question. That is why Anthropic stays first. **Graceful absence:** with nothing
configured, `available()` is false and every `_base()` payload says `llm: false`:
no Ask tab or Explain button; no Review or note buttons on the Match log; the
Brew link stays in the nav (Build retired into it), and its page says brewing
needs the AI while Import still works; the model's routes answer 503.
Versions, compare and the MTGA log are not LLM features and keep working.

## Usage logging (2026-09-15)

When a call finishes, the provider appends one `usage_row` (`provider, model,
input_tokens, output_tokens, cache_read, cache_write`) to its `usage` list.
**An attribute, never an event:** every consumer of `events()` treats an
unknown type as text, so a usage event would print into the Ask answer and land
in the text of a Brew turn. `FallbackProvider` keeps rows from every provider
it tried, failed or silent ones too, because they still spent tokens.

Each model route calls `_record_usage(user, route, provider, ok)` (an SSE
route in its generator's `finally`), on a connection opened there, and writes
to the **member's own file**: `llm_usage (id, at, route, provider, model,
input_tokens, output_tokens, cache_read, cache_write, ok)`. It never raises; a
failure prints `[usage] … not recorded`. **`route`** is one row per model
call: `ask` (Explain included), `brew`, `review`, `note-write` and
`note-check` today; `brief` and `build` until 2026-11-05. So a Brew or Ask
turn logs one per step of its tool loop (7, 12 and 6 on the first live brew's
three turns). **`ok`** describes the whole *request*: 1 if the stream reached
`done`, 0 on an exception, so a provider that failed inside a chain that
recovered logs `ok = 1`. **`input_tokens`** excludes cache reads, Anthropic's
accounting; the OpenAI dialect counts `cached_tokens` inside `prompt_tokens`,
so they are subtracted into `cache_read`. Its usage
(`stream_options.include_usage`) arrives on a final chunk with empty
`choices`, and the last one wins. `output_tokens` include reasoning.

`GET /api/admin/usage` (403 for non-admins) and `/admin` list every member,
zero included, with calls per route, token totals and last use. The API
returns every route it finds; `/admin`'s table has columns for `ask`, `brief`,
`build` and `brew` (`Admin.svelte` `ROUTES`), so `review` and the note calls
show in a member's total and in no route column, and the `brief` and `build`
columns hold only calls from before 2026-11-05.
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
9. **One SSE contract**, the events above: `delta`, `thinking`, `stage`, `error` and `done`; the tool loop's `tool` and `retry` stage; Brew's `batch`, `thesis`, `risk`, `field_edit` and `filling` stage; Ask's `handoff`. (`spec` retired with Build, 2026-11-05.)
10. **SQLite connections never cross threads**: read before the iterator, or connect inside it. **And a sync generator that holds a connection across its yields is pinned to one thread** (`_pinned`, below).
11. **Ask never writes**: its lookups run on a `query_only` connection, and a hand-off is a check; the brew is made when the person presses the button. A Brew turn writes in two places: setup, which keeps the pencilled batches, and the end of the turn, after the model has finished. The game review keeps its text only after a clean stream.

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

**Pinned:** every streaming route that holds a connection across the model's
stream: the Brew turn, which runs its lookups between events on its own
connection; **Ask** since M4, whose lookups do the same; and the game review.
Until 2026-11-05 `api_build` was pinned for its landing connection, and Ask and
the brief were not (they read before the iterator).

## Limits and known gaps

Read from the code on 2026-09-15, 2026-10-08 and 2026-11-20; none reproduced.
Brew's own gaps are in [`docs/brew.md`](brew.md).

- **A truncated primary with no text defeats the fallback**: `truncated` is
  yielded before the chain falls through, so an answer on the plain path shows
  the length error and drops the fallback's answer. (The whole-turn retry
  doesn't fall through on truncation either: a `max_tokens` stop ends the turn
  with what it collected, and an `error`.)
- ~~A non-Anthropic key with no model name is a 500, not a 503~~ **a 503 since
  2026-10-08**: `_provider()` maps `ValueError` as well as `RuntimeError`.
  `llm` still reads true, so the controls show and answer 503, naming the
  variable to set. Until 2026-12-16 a set `DECKSMITH_CHAT_MODEL` hid this and
  sent Claude's model name to the provider.
- Unknown chain names are skipped silently; Ask's effort is the chat default
  (Brew's is per build, the review's its own).
- **The OpenAI tool dialect is untested live.** Its fragment assembly and
  `error` on bad arguments are tested on hand-built streams only.
- **Unverified:** a live non-Anthropic call with `include_usage` (a server
  rejecting unknown fields fails every call); an aborted call likely logs no row.
- Closed when Build retired (2026-11-05), all fixed 2026-09-15 before that:
  draft verification skipping format legality, a built deck's result having no
  severity line, a card named in a brief reading "NOT LEGAL", and themed builds
  in Pioneer, Legacy, Vintage or Pauper getting no card list.
  `mentioned_cards` keeps the brief's no-format reading (each card's status
  across every format, `_legality_across`), though only a test reaches it now.

## Code and tests

| Where | What |
|---|---|
| `decksmith/advisor.py`, `decksmith/usage.py` | seam (`tool_events`, `whole_turn`), providers, chain, contexts, Ask (`ask_events`, `ASK_READS`, `handoff_tool`, `check_handoff`), `_shape_rules`, `resolve_archetype`; `record`, `summary` |
| `decksmith/turn.py` | the one tool loop: Brew, Ask and the game review |
| `decksmith/tools.py`, `decksmith/brew.py` | the tool registry and neutral transcript; the Brew turn ([`docs/brew.md`](brew.md)) |
| `web/app.py` | ask, brew, review and admin-usage routes; `_record_usage`, `_pinned`, `_opener` |
| `webapp/src/lib/stream.ts`, `lib/askbus.svelte.ts` | SSE reader (`ApiError` keeps the body); deck-scoped conversation and its hand-off |
| `components/AskDeck.svelte`, `Finding.svelte`, `brew/BrewFromAsk.svelte` | Ask and Brew these changes; Explain button; the hand-off at a brew's start |
| `pages/Admin.svelte` | usage table |
| `tests/test_advisor.py`, `tests/test_usage_metering.py` | grounding, fallback, reasoning off `delta`; usage parsing |
| `tests/test_advisor_tools.py` | both tool dialects over recorded streams, `raw` round trip, argument fragments, `whole_turn` and `retry` |
| `tests/test_brew_merge_k.py` | Ask on the tool loop, read-only, and its `handoff` |
| `tests/test_web.py`, `tests/test_auth.py`, `tests/test_web_brew.py` | SSE routes, per-member rows, admin 403, `summary()`; Brew routes and pinning under four concurrent turns |

Design record: `plans/llm-interaction.md`, `chat-builder.md`, `multi-user.md`
D15–D16, `brew.md`, `brew-merge.md` (local, untracked).
