# Brew

Brew builds a deck **with** the person, over many turns. The model looks
things up as it goes and pencils cards into a real deck, the engine checks and
measures every card, and the person strikes what they don't want.

**Since 2026-11-05 it builds Commander decks too** (`plans/brew-merge.md`,
M1–M13). One engine follows the deck's format: a 60-card deck is built for a
duel, with a sideboard or wishboard and a tournament field; a Commander deck
for a pod, with a command zone, a colour identity, a budget and a bracket.
The one-shot Commander builder retired into it ([`docs/ask-and-builder.md`](ask-and-builder.md)),
and **Build the rest** (M2) is its fast path: one press fills every empty
slot as a single pencilled batch. Most of this file was written for the
60-card build of 2026-10-08; where the Commander frame differs, it says so.

It exists because of one card. On 2026-10-08 Chris opened **The Theorist, Jace
Beleren** from Reality Fracture and asked for a deck around it. The old builder
found cards three ways: role shortlists ordered by EDHREC rank, archetype lists
ordered by play rate, and the model's memory. A card with **zero decks** can
come in only from memory, and the model's memory stops in June 2026. That day
the engine held Theorist's text and price and nothing else: its legality read
`not_legal` six days after release, and it had no roles, no mechanics and no
tournament decks. Chris's own method was three steps: read the abilities
(**job**), read the cost (**cost**), and from the two get **reach**, the set of
decks the card could live in. Reach works for a card nobody has played yet;
the field only says which of those decks exist so far.

The rule stays the same as everywhere else: **the model proposes, the engine
measures, the person decides** (D3). No card lands without being resolved and
checked for legality, and no number the model quotes comes from anywhere but a
lookup.

Last verified against the code: 2026-11-20 (the merge's changes, routes and
tables); the engine sections below were last read whole on 2026-10-13 (round 2)

The full record of decisions and of what each build package changed is
`plans/brew.md`, which is local and untracked like the rest of `plans/`.

## The decisions, in brief

All 29 were agreed with Chris on 2026-10-08. Where the build came out
differently, the right-hand column says how; the code is what is described.
brew-merge reversed D1 and D22 on 2026-11-05.

| | Decision | As built |
|---|---|---|
| D1 | A separate surface from the Commander builder | **Reversed 2026-11-05** (brew-merge): one engine, `/brew`, for Commander and 60-card; Build retired |
| D2 | Historic and Modern are the focus | Historic is the start form's default format |
| D3 | Co-building, not delegation | — |
| D4 | No approval per card | A batch per turn, struck by exception |
| D5 | Phases guide; they do not gate. Nothing committed is locked | Guide strip; any kept batch can be reopened |
| D6 | Four starting points: card, idea, list, archetype | One start box since brew-polish item 1 (2026-10-08): the model reads which start is meant; a pasted list is read by the server (D45); a fifth seed, `commander`, since brew-merge E1 |
| D7 | Every 60-card format | Every format since brew-merge M1; `brew.frame(fmt)` picks the rules |
| D8 | Bo1 or Bo3 per build | A sideboard proposal in Bo1 is refused |
| D9 | Every member can use it; tuned for Chris | — |
| D10 | Tool use on every provider; reads only, writes at end of turn, whole-turn retry | `tool_events` on both providers, `advisor.whole_turn` |
| D11 | Batches are pencilled in; the next message keeps them | `turn_setup` marks them kept; **Keep all** (M11) keeps them without a message |
| D12 | Effort per build, default high | `DECKSMITH_BREW_EFFORT` overrides the 60-card default; a Commander brew starts at medium, which no variable moves (M10) |
| D13 | Pushback re-raised only on evidence | A risk also stores `worse_if` (lower or higher) |
| D14 | A card's job has three readings; the person's leads | `thesis.job = {card, engine, model, mine}` |
| D15 | Historic's field is magic.gg, last 12 months, dated | One event (AC12, 109 decks); `archetype_kind='archetype'`, not `'wotc'` |
| D16 | Wildcard cost shown, no ceiling | `wildcards.deck_cost` |
| D17 | Draw-matters mechanic and our own reading pass | Draw is live. Calibration ran 2026-10-08 ($0.60; agreement ~80% with magic.db, disagreements split both ways); the real pass (531 cards, $1.71) was imported the same day |
| D18 | The reading pass writes `card_mechanic` as `whetstone:<model>` | See `docs/mechanics.md` |
| D19 | Called Brew | — |
| D20 | Two panes; tabs on a phone | Replaced 2026-11-05 (M8): one centred conversation, batches in the chat, a one-line strip, and a drawer that starts closed and remembers being pinned |
| D21 | Conversation saved server-side, per deck | `brew_turn`; older turns dropped, not summarised |
| D22 | Build becomes Commander-only | **Reversed 2026-11-05**: Build retired, Brew builds Commander |
| D23 | Chris's decks are a library the app can use | `my_decks`, `deck` lookups; list seeds |
| D24 | Brew first, Ask gets lookups next build | Done 2026-11-05 (brew-merge M4): Ask has the read tools and a `handoff` to Brew |
| D25 | Deck history as snapshots | `deck_version`, for any deck |
| D26 | Compare: one engine diff, used by the model and a page | `compare.compare`, `/compare` |
| D27 | Pasting one deck at a time is enough | Import gained Historic |
| D28 | `ingest oracle` daily | Crontab 04:15, before `printings` at 04:40 |
| D29 | One-line `annotate.py` fix: write under `RAW_DIR` | Two lines inside `_index_path` |

## The shape of a build

A Brew build is a **real deck from its first turn** (`deck.source = 'brew'`)
plus a `brew` row. Everything the app can say about a deck it can already say
about a brew, and the workspace links to the deck page for the full audit.

**Guide phases, not gates (D5).** Seed, direction, core, the full 60, and a
sideboard for Bo3. The preamble names them as "guides, not gates" and tells the
model to call `checkpoint` at a natural decision point, never on a schedule.
Nothing on the page enforces a phase. The counts come from the deck's own
state (`brew._guide`): the thesis tick (an intent and a win condition, the two
things D5 says must get settled), win cons by `brew._wincons` (the one count,
below), cards in packages, main against size, lands, side. Since brew-merge
M8 the workspace shows them as a one-line **strip** of four or five numbers
picked per frame on the server (`brew._strip`, `BrewState.strip`): 60-card
reads count, lands, win cons, the sideboard (or Bo1's wishboard) and the
wildcards to craft or the bill; Commander reads count of 100, lands, waiting,
the bill against the budget and the bracket. `BrewState.guide` is still sent,
but no page reads it since M8.

**The thesis** is `{intent, win_cons, colours, field, job, notes}`, editable by
the person at any time (`PATCH /api/brew/{id}`, partial: an absent key keeps
its value, an empty one clears it) and by the model through the `thesis` tool.
The preamble tells the model to say so when a change goes against it, and to
ask which is wrong.

**Win conditions name their cards** (brew-polish item 5, 2026-10-08). Brew 216
stated its win cons three ways that disagreed: the thesis listed 4, one of them
Kaito, struck in turn 1; the strip said 2, the cards filed `wincon`; and the
thesis's "cheap resilient clock" was filed as card flow. Now a win con is
`{text, cards: [oracle_id]}`, written by the model with card NAMES that the
`thesis` tool resolves (an unknown name is sent back, unrecorded). A sentence
with no cards (every pre-2026-10-08 brew, or a line the person edits) is read
for the cards it names, matched against the cards this build has held: full
name, either face, or the short name before a comma when it is unique there,
longest first so "Sheoldred's Edict" is not Sheoldred. A person's edit that
keeps a line keeps that line's cards. `_wincons` is the ONE count every
surface reads -- strip, thesis panel, packages (`BrewCard.wincon`), the state
block and `measure`: a card counts if a win con names it (whatever its
package's kind) or if it is filed `wincon`, main deck only. A named card no
longer in the main deck carries `lost` ("struck in turn 1", "cut in turn 3",
"not in the deck") and the state block says `WIN CON LOST` every turn until
the thesis or the deck changes. `p_by_turn` is the chance of having seen one
by turns 4, 6 and 8, on the play, with `mana.p_have` at the target library
size: 4 copies in 60 is 52.8% by turn 4. No threshold says "enough" (D14); the
preamble has the model read the number before a checkpoint at sixty and push
back once with it.

**Packages.** Every card the model proposes carries a package (a free label), a
kind (`wincon | engine | interaction | cardflow | mana | other`) and a one-line
why, stored in `deck_card_note`. Packages are ordered by their dominant kind
in `KINDS` order (win condition, engine, interaction, card flow, mana,
other), then by the batch they first arrived in.
Cards with no note (copied in from a list, or added on the deck page) sit in
**"Not in a package yet"** at the end. A card seed's card is filed under
**"Starting card"**. The why is what makes reopening safe: "swapping X out
removes the only enabler for package Y" can only be seen when X sits beside
the package it holds up.

**Pencilled batches (D11).** All the `propose` calls in one turn become **one
batch**, because the person keeps or strikes per turn, and two proposals in one
answer are one thing to judge. Repeated adds of a card sum, and the last
package and why win. The batch lands in the deck at the end of the turn, marked
`pencilled` (✎ on the page). Strike is a toggle per card:

- striking an add takes the copies out, and restores the note the batch
  overwrote (`was`), so striking "+2 Opt" from a deck that already held two
  leaves those two filed where they were;
- striking a remove puts the copies back.

The person's next message keeps the rest: `turn_setup` marks every
`pencilled` and `reopened` batch `kept` before the model is called, and first
tells it what was struck (`_since`). **Keep all** (M11, `POST .../keep`) does
the same without a message, because a pod member who presses Build the rest
and leaves would otherwise never keep it. A strike is the clearest thing the
person says about taste, and it says it without words. A kept batch refuses a strike
(400, "reopen it to change it"), so a stray click on history can't edit a
settled deck. **Reopen** puts it back under the pencil. No card moves, so
there's no re-audit, and the next turn is told which batch is open. A strike
re-audits the deck, about 2.5 s for 60 cards, because the deck page reads
persisted findings.

**Risks, re-raised on evidence (D13).** When the person overrules the model,
it records `risk(note, metric, value, worse_if)`. `metric` is a dotted path
into `measure` (`sources.U`, `castability.The Theorist, Jace Beleren.p`).
The stored value is the **engine's** number, measured on the draft after the
turn's batch landed. The model's own figure is used only when the engine has
no number at that path; a path the engine can't read is refused when the
model asks for it. At the start of each later turn `_reraise` measures every
live risk again. One that has moved past its value in its `worse_if`
direction gets `reraised_at`, is streamed as a `risk` event, and goes to the
model with both numbers and the instruction to raise it once. A risk is
re-raised only once. If the person overrules it again, the model records a
fresh risk at the new number, and that one is watched.

**The three readings of the job (D14).** `thesis.job` is `{card, engine,
model, mine}`:

- `engine` is filled automatically when the model calls `reach` on the seed
  card (`_engine_line`): what it is like, who plays cards like it and whether
  their mana casts it, and which colour combinations are open;
- `model` is the model's reading of the text, written through `thesis`
  (`job_model`);
- `mine` is the person's, and only a PATCH writes it.

The context labels the person's reading "it LEADS". A disagreement is shown
side by side, never settled. The seed card is a `card` seed's card, or since
brew-polish item 1 the card the model names with `thesis` (`seed_card`) when
the person's opening named one: it is written to `seed.card` and
`thesis.job.card`, and every `reach` of the turn is kept by oracle id, so a
reach made BEFORE the card was named still becomes `job.engine`.

## Starting a brew

`brew.create` makes the deck and its row and **makes no model call**, so a
build created and never talked to costs nothing. The page then sends the
seed's words as the first turn.

**One box** (brew-polish item 1, 2026-10-08). Chris found the four start tabs
"clonky": the start "should be a chat box, an obvious determination by the
LLM from a prompt". The page now always sends `{kind: "idea", text}`, and the
preamble's "Reading the start" tells the model which of D6's four ways the
words mean and which tool each needs: a card is looked up, proposed and named
(`seed_card`); one of the person's decks is found with `my_decks` and copied
in with `start_from` (asking when two decks fit); an archetype is read with
`archetype`. The other seed kinds below remain the engine's contract. A
reload never resends it: the words are parked in a module-level `firstTurn`
map, not in the address, and a reload only pre-fills the box.

**Read as you type (M6, 2026-11-05).** Before Start, `POST /api/brew/read`
reads the box with no model call (`brew.read_intent`, and the decklist reader
of `plans/brew-import.md` D45): format words ("Historic", "EDH", "for the
pod"), a commander's name, a $ figure, and any pasted list ("Reads as a
decklist · 60 main"). When the format is not sure, the line offers quick
buttons and Start waits for a tap, because a brew cannot change format once it
starts. The start page's three suggestions come from `GET /api/brew/openers`
(Build's openers, moved).

| Seed | What `create` does |
|---|---|
| `card` | Resolves the name (400 if unknown) and pencils in **one copy**: how many the deck wants is the first thing to decide, and a strikeable single is the honest default |
| `idea` | Words only; the deck is named after the first five |
| `list` | `deck_id`: copies that deck's main and side in **kept**, since the person's own list is not a proposal. Pasted `text`: parsed like any paste, with unreadable names kept on the seed as `unresolved` so the first turn hears about them |
| `archetype` | Resolved through `advisor.resolve_archetype`, so "izzet prowess, made mine" lands on the field's `Izzet Prowess` and the model's first `archetype` lookup hits |
| `commander` | brew-merge E1: a legal commander, put in the command zone at create; the start page reads "Meren for the pod" as one |

Refused before anything is written: an unknown format, `bo` other than 1 or 3,
and `effort` other than `low | medium | high`. **A Commander format was refused
until 2026-11-05 (D1)**; now `bo` is dropped there (stored as 1: one game, no
sideboard), effort starts at medium (M10), and `budget`, `bracket`
(`deck.target_bracket`) and `prefer_owned` are kept for M9. **`from_ask`** is
Ask's hand-off (M4): stored as an `'ask'` row of the transcript, and when the
deck already has an open brew, or is one, that brew is continued and its id
returned rather than a second copy made.

## One turn

**On the request thread** (`turn_setup`, writable connection, committed and
closed before the stream starts):

1. Read the brew, and note what was struck since the last answer.
2. Mark the open batches kept.
3. `measure` the draft (a fresh in-memory audit), then re-raise any risk the
   numbers have brought back.
4. Build two system blocks: the frame's preamble (`brew.preamble(fmt)`, a
   frame-neutral core plus a 60-card or a Commander section, so
   `BREW_PREAMBLE` is the 60-card one) plus the format's deck rules
   (`advisor._shape_rules(fmt, decklist=False, bo=bo)`) and, for Commander,
   the bracket table, **cached** per frame; then **THE BUILD SO FAR**,
   uncached because it changes every turn. That is the position Ask gives the
   cards a question names. A Build the rest turn (`{"fill": true}`, no words)
   adds the fill's facts and ends the context on BUILD THE REST, with M9's
   budget and bracket limits hard.

**On the streaming thread** (`turn_events`, its own connection through
`_opener`, corpus attached read-only, the whole generator pinned to one thread
by `_pinned`):

1. Stream any re-raised risks as `risk` events.
2. `advisor.whole_turn(provider, attempt)` runs `_attempt` on one provider at
   a time.
3. `_attempt` runs `turn.run`, the one tool loop Brew shares with Ask and the
   game review (`decksmith/turn.py`, 2026-11-05), for up to `MAX_STEPS = 20`
   model calls of `MAX_STEP_TOKENS = 16384` (thinking plus output; see
   `MAX_DRAFT_TOKENS`). A Build the rest turn first streams `{"stage":
   "filling", "slots": N}`. Text streams as
   `delta`, reasoning as `thinking`, each tool call as `tool` with a one-line
   summary ("looking up reach for The Theorist, Jace Beleren", never the JSON).
   Read tools run when asked. Write tools are **checked when asked and
   collected**, and the model hears at once what was refused and why, so it can
   fix it in the same turn.
4. `_finish` applies everything in a fixed order: transcript, a deck started
   from (`start_from`), batch, thesis, risks, checkpoints, then a re-audit. The batch goes before the risks so a
   risk's number describes the draft the person is now looking at, and before
   the checkpoint so the saved version holds it.

**Why writes wait for the end of the turn.** Every lookup is read-only and
nothing is written until the model has finished. So a provider that fails at
any point (on its fourth lookup, or mid-sentence) has changed nothing, and
`whole_turn` can run the whole turn again on the next provider. The retry
repeats questions, never edits. That is simpler than the plain stream's rule
of falling through only before the first text token (Ask kept that rule until
it joined the loop on 2026-11-05), and it's why Stop on the page is safe.

**A turn that says it changed the draft has changed it (D30, round 2).**
Brew 218's turns 3 and 4 said "I took the Ornithopters" and "Field of Ruin is
the easy cut ... That's 20 lands" and made no `propose` call. When an attempt
ends with no write at all (no cards in or out, no thesis, risk, checkpoint or
`start_from`) and `_claims_change` finds a past-tense, first-person claim in
its text, the loop appends `ENGINE_CHECK` and continues, once: make the call
for exactly what you described, or say plainly that nothing changed. The model
reads it as a user message (neither provider renders a system turn
mid-transcript); it is stored as role `engine`, which starts no turn, is never
displayed and is never counted. If the attempt still writes nothing, the last
assistant row is stored with `unwritten: true`, and the page shows "Nothing
was pencilled" under the answer. `_claims_change` was read against every
real turn of brews 216 and 218 (`tests/fixtures/brew_claims.json`): "I'd
cut", "I would" and an act placed in an earlier turn do not fire. It costs one
extra step, and only when it fires.

**How a turn ends badly.** A `refusal` stop reason raises inside the attempt,
so the next provider gets a try. A `max_tokens` stop ends the loop without
running that call's tool inputs, since a cut-off call's arguments can't be
trusted. A turn that reaches `MAX_STEPS` without answering is reported as
circling. In both of the last two cases the collected writes are still
applied, and an `error` follows them: "Anything it proposed is pencilled in;
say 'go on'." A turn that fails on every provider raises. The route turns that
into the stream's `error`, and **nothing is written**, transcript included.

### The tools

`decksmith/tools.py` is the registry: plain functions with JSON schemas,
because `decksmith/` never imports a web framework. Each returns compact JSON
and carries `reliable` and the population size wherever a population is
involved. A `ToolError` (an unknown card, an archetype not in this format)
goes back to the model as `{"error"}` so it can correct itself; anything else
a tool raises is a bug and propagates.

| Tool | Kind | Returns / does |
|---|---|---|
| `card(name)` | read | Text with faces filled in, cost, roles (`roles_read`), mechanic facts (`mechanics.read: false` means the engine hasn't read it), legality here, lowest rarity (the Arena printing's in Historic), price, `arena`; its history: `printed` (first printing), `on_arena` (first Arena printing, Historic and Brawl), `newer_than_you` (after `CHAT_CUTOFF`) and a `rebalance` sentence |
| `search(colours, roles?, gives?, wants?, mv_min?, mv_max?, types?, text?, set?, since?, limit?)` | read | Legal and obtainable cards matching every filter, by field play, with 40% of the slots kept for unplayed cards. `set` (a set code) and `since` (first printed on or after) find a new set's cards, all of them unplayed, so they fill the limit. A bare string is accepted where a list is expected |
| `reach(card)` | read | `like_it`, `played_by` (with `home`), `open`; see below |
| `field()` | read | Top 30 archetypes, shares, `last_seen`, dates, source, `window_days` for Historic |
| `archetype(name)` | read | The typical list: cards in at least 10% of the lists and at least 8 decks (main capped at 45, side at 25), colours, median sources |
| `measure()` | read | The draft measured now; see below. In a turn that has pencilled anything, it measures the draft WITH those cards (`this_turn`) |
| `manabase(lands?)` | read | Land count, sources per colour, ranked candidates, a one-paragraph `note`; pending-aware like `measure`. `estimates.nearest` names the closest field archetype by shared cards, shown beside the estimate and never used for it |
| `my_decks()` / `deck(id)` | read | The member's library (D23) / one deck, `measure`-shaped plus its list |
| `compare(a, b)` | read | D26's diff; a ref is `"draft"`, `deck:<id>` or `version:<id>` |
| `propose(add, remove)` | write | Checked against the draft as it will stand (name through the paste resolver, legality, copy limits across main and side, Bo1 sideboard), then pencilled in at end of turn. `qty 0` re-files a card already in the draft. The result says what the call did: `after` (each card's count before and after), `size`, `since_start` (drift from the baseline, with the measures that moved) and `pairings_lost` |
| `thesis(fields)` | write | `intent, win_cons: [{text, cards}], colours, field, job_model, notes, seed_card`; never `job.mine`. Card names are resolved when asked; one the draft won't hold is said back (`not_in_main_deck`) |
| `risk(note, metric, value, worse_if)` | write | Recorded with the engine's number |
| `checkpoint(label)` | write | Saves a `checkpoint` version at end of turn |
| `start_from(deck_id)` | write | Copies one of the member's decks into the EMPTY draft, kept, at end of turn (main only for Bo1); the seed becomes `list` with the deck's name. Proposals in the same turn see its cards |
| `pasted_list(label)` | read | A list pasted into this build (D45): its cards, unread names, where it stands, and the member's closest deck |
| `add_to_field(name, list?, cards?, note?)` | write | Files a deck the player faces in their own field (D47, D54): a pasted list, or a named deck with its key cards |
| `propose_field_edit(action, ids, name?)` | write | Proposes a rename, merge or forget of the member's own field; streamed as `field_edit` and applied only when the player presses it |

A Commander turn is offered every tool but the four that assume a tournament
field (`brew.FIELD_TOOLS`: `field`, `archetype`, `add_to_field`,
`propose_field_edit`): 814 player decks cover 617 commanders, mostly one deck
each (measured 2026-11-05), so there is no field to read.

**Every proposal is checked before it lands (round 2).** Brew 218 took deck
217's engine apart one locally reasonable cut at a time: by its third batch
the zero-drops had gone 11 → 6 and card advantage 16 → 11, and the batch that
cut all four Ornithopters left Retrofitter Foundry with nothing to sacrifice.
No number said so, because nothing in a turn could measure the turn's own
proposal. Now:

- **Reads see the turn's pencilled cards.** `tools.Ctx.pending` is the
  attempt's live pending dict. When it holds anything, `measure`, `manabase`
  and `compare("draft", ...)` run on `measure.scratch_deck(conn, deck_id,
  brew._draft_cards(...))`: the deck plus this turn's adds and filings minus
  its removals, in an in-memory member DB, about 50 ms. The risk recorder
  measures the same way, so a risk records the number the player is
  overruling.
- **The propose result carries its consequences.** `since_start` is drift from
  the baseline (D31: the `start` version, else the latest checkpoint) with the
  measures that moved most (size, lands, curve buckets, roles, theme payoffs
  and enablers, win-con cards; small moves dropped, ten kept).
  `pairings_lost` (`mechanics.pairings_lost`) names a subject a card still
  wants whose supply from OTHER cards went to none, or halved to two or
  fewer; broad wants count here, because losing one is rare and worth
  saying. −4 Ornithopter from deck 217 reports Foundry's `thopter`.
- **`measure.pairings`**: the non-theme wants and supplies the model never
  saw, one line each under the themes (`thopter: Retrofitter Foundry ×2 ←
  Ornithopter ×4`).

### The provider-neutral transcript

`brew_turn.content` and the `messages` handed to `tool_events` share one shape,
and each provider translates it:

```
{"role": "user", "text": str}
{"role": "assistant", "text": str, "tool_calls": [{"id", "name", "input"}]}
{"role": "tool", "id": str, "name": str, "result": <JSON-able>}
```

Within a turn an assistant message may also carry `raw`: Anthropic's own
content blocks, thinking signatures included, tagged with provider and model.
A tool-use continuation on claude-opus-5 must send them back unchanged. `raw`
is **never stored**: `_finish` strips it before writing `brew_turn`.

### Context over many turns

The **state block** (THE BUILD SO FAR) is the long-term memory, sent in full on
every turn. It holds:

- the deck, format, Bo and status;
- the seed, with any unresolved names;
- the thesis and the three readings, the person's marked as leading;
- every package with each card's cost, why and ✎;
- the last 15 batches, with what was struck and refused;
- the risks, then and now;
- what changed since the last answer;
- a compact `measure` reading: size, draft hold, archetype, lands, curve,
  sources, the spells under 90% castable, roles against bands, themes and
  pairings, wildcards, up to 10 findings, and where the bands come from
  (flagged when unreliable);
- since round 2: THE DRAFT line's drift since the start ("15 cards changed
  (+15 −15)"), a `THESIS NAMES` line with today's copies of every card the
  thesis mentions, and the sets released after the model's knowledge
  (`CHAT_CUTOFF`, default 2026-06-30) with a card legal here.

Batches are numbered as the page numbers them, 1, 2, 3 in the order the build
made them (`_batch_numbers`), never by database id: on 2026-10-13 the model
and the page called the same batch 13 and 8.

The **conversation** goes in as words only: the last `HISTORY_TURNS = 20`
**messages** (about ten exchanges, the cut moved forward to start on a
person's message). Earlier turns' lookups and their results are dropped. Each
lookup was asked for that turn's question, any of them can be asked again for
the cost of a call, and what they settled is already in the state block. Kept,
they would grow every turn: one `reach` or `archetype` result is a page of
numbers. Dropping them also means no past `tool_use` ever reaches a provider
without its result. Older turns are dropped, not summarised, because a summary
would cost a model call and the structured state already carries what
mattered.

## The engine behind the lookups

### Reach and search (`reach.py`)

**Cards like it** share at least two of the seed's roles (all of them, when it
has fewer), sit within one mana value, share a colour, and aren't lands. One
shared role was a list of the format's blue decks; two is where the job shows.
A deck is in a colour when it runs **a playset's worth of pips** in it (4+
copies of spells needing that colour), not by colour identity, which puts a deck
in a colour for one shock land. Measured on Modern: Esper Belcher reads
mono-blue, and Esper Blink reads Esper because its red is only in the lands.
(Until 2026-11-05 the archetype classifier read the sideboard too, and called
it Yore Blink for a sideboard High Noon.)

An archetype is a **home** when four things hold:

- it is a named archetype, not a colour fallback;
- it has `MIN_DECKS` (25) or more decks;
- at least half its decks run cards like it;
- its median mana casts the card on time at `mana.TARGET` (0.9).

The job test and the mana test are separate filters: Esper Belcher passes on
mana and fails on job. A two- or three-colour combination holding the card's
colours is **open** when no home holds it and at least `MIN_CARD_DECKS` (8)
field decks in those colours or more already reach the sources the card
needs. More colours is harder, so a WUBG deck at 20 blue sources is evidence a
WUB one can get there. Only a home closes a spot; a fallback bucket never
does, and is named in the `why` as the nearest thing to an occupant.

Theorist in Modern, 15,409 decks (P3a, 2026-10-08):

- **Homes:** Azorius Control (median 20 blue sources, 91.6% on time), Temur
  Cutter and Footfalls.
- **Short on blue:** Esper Blink (13 sources, 70%) and Domain Zoo (15, 78%).
  96% of Esper Blink's 591 decks run Teferi, Time Raveler (re-measured
  2026-11-05, when it stopped being called Yore Blink), and that still
  isn't enough.
- **Not a home:** Grixis Frog. Only 2 of its 421 decks run a card like it,
  and its median 15 blue sources reproduce the discussion's 78%.
- **Open:** Esper (WUB) and Dimir (UB).

Cold, a reach costs 2.2 s (3.0 s with the name index cold too); warm, 0.05 s.
`web/app.py` warms the role, field and land caches at startup.

**The 1v1 reading of `removal_mass`: confirmed by Chris 2026-10-08.** The roles
were annotated for a four-player Commander table, where removing one permanent
*per opponent* is a sweep. Theorist's −2 is one of those. At a two-player
table it's a single bounce. In every 60-card format, `reach` and `search` read
a `removal_mass` card as `removal_spot` when its text matches a per-opponent
pattern and contains no sweep wording. That's **125 of the 1,205**
`removal_mass` cards legal in a 60-card format. They aren't obscure: Sheoldred's
Edict runs in 750 Modern decks and Pick Your Poison in 276. For Theorist it
moves "cards like it" from 106 Modern-legal cards (14 played) to 207 (25
played): Jace, the Mind Sculptor, Brazen Borrower and Fire // Ice come in, and
mass bounces nobody plays go out. The annotations are untouched, every result
that re-reads a card says so (`roles_note`), and the switch is one line
(`_two_player`). Chris kept it on 2026-10-08: in a 1v1 game, "one per
opponent" means one.

**Search** orders by how many field decks run a card (EDHREC rank where the
format has no field), but keeps `SEARCH_UNPLAYED_SHARE` (40%) of the slots for
cards the field has never run. Those are the cards a metagame-only builder can
never reach, and D14 says they're the point. `gives`/`wants` filters match
only cards the engine has read. The result says so, because a newer card can
still do the thing.

### Measure (`measure.py`)

`measure` returns the numbers the deck page already shows, read through the
same functions: `audit.deck_stats`, `stat_baselines`, `mana.castability`,
`role_budget`, `mechanics.themes`, `audit.audit`. A second implementation is
how the model and the page would come to disagree about one deck. Its top-level
keys are a contract, because `brew_risk.metric` stores dotted paths into it:
`deck, size, lands, curve, sources, castability, roles, themes, wildcards,
findings, population, population_label, reliable, archetype, draft`. Every role
the deck holds is listed, banded or not, so `counterspell`, which has no band
anywhere, still has a number a risk can be recorded against.

- **Findings are fresh, never persisted.** A read tool must not write, and a
  draft changes every turn. Warm, the audit costs 0.06–0.4 s.
- **Castability is computed at the target size** (60) while the draft is
  short of it (`target_library`). A 16-card core is not a 16-card library.
  At 60 the number only rises as sources are added, which is what D13's
  re-raise needs. Theorist's figures reproduce exactly: 13 blue sources give
  69.6%, 20 give 91.6%, and 20 is what the 0.9 bar needs.
- **`metric(result, path)`** addresses list items by name, not position
  (`castability.Counterspell.p`, `themes.tokens.payoffs`), because positions
  move when a list re-sorts. It matches without case, and a name holding dots
  is matched on the longest run of segments.
- **A version is measured in a throwaway in-memory member database**
  (`measure_cards`), with the corpus attached read-only. Not a SAVEPOINT: any
  `commit()` among the dozen engine modules under `_measure` would make the
  temporary deck permanent. Deck 194's list measured this way is identical to
  `measure(194)`.

### Conditional mana (`mana.py`, round 2)

Mox Amber counted as a source of all five colours, because Scryfall's
`produced_mana` says it can make any of them. 42 producers are like it: the
sentence that adds the mana says "among" or "could produce" (Mox Amber,
Fellwar Stone, Exotic Orchard, Reflecting Pool, Plaza of Heroes, Star
Compass). `mana.count_sources` now counts one only for the colours this deck
can make it produce: for "legendary" text, the cast colours of the deck's
legendary creatures and planeswalkers; otherwise the deck's own cast colours.
It needs another permanent first, so `castability` leaves it out of a turn-1
pip. Every caller (the deck page, `measure`, `manabase`, the audit,
`manafix`, reach's field pass) goes through the one counter, so the page and
the model still agree. On brew 218, B/R/G sources went 3 → 0; W and U still
count the Moxen, through Emry, Mendicant Core and Tamiyo.

### Mana base (`manabase.py`)

**Sources:** the maximum over the spells, not an average, of
`mana.sources_needed` for each spell's pips at its mana value, against the
library the deck is being built to. The mana has to cast the hardest card: one
UU four-drop needs 20 blue sources however many one-pip spells sit beside it.
The figure isn't capped, unlike `manafix`.

**Land count:** the archetype's median when one is known with 30+ decks;
otherwise the median of field decks whose average cost is within ±0.25 of this
one's. It is not a fitted line, because the line isn't there: R² is 0.06 over
Modern's 15,409 decks and 0.23 over Standard's 6,615. Modern's free spells sit
at the top of its curve. A format with too few such decks borrows the other
fields and says so. The count is held to 18–26.

**Candidates:** legal lands that make a needed colour and no unneeded one.
Any-colour lands and fetches are kept. They are ranked by play in the first
population with 30+ decks: exact colours here, these colours and more,
then the same two across every field, then whole fields. On 3,927 Modern decks
that cast white and blue, Flooded Strand is in 84% and Hallowed Fountain in
72%, where format-wide they trail every Boros land.

### The draft-aware audit (`audit.DRAFT_HELD`)

While `brew.status = 'draft'` and the main deck is under the format's size,
six findings are held back. They are exactly the ones computed from the deck's
size or its lands, because on a draft both are unfinished by definition:

| Code | Why it is held |
|---|---|
| `DECK_SIZE` | the size itself ("16 cards; Historic requires at least 60 (−44)") |
| `MANA_SOURCES_LOW` | lands plus ramp against the field band |
| `CURVE_VS_MANA` | the same sources, against the curve |
| `MANA_UNCASTABLE`, `MANA_STRAINED` | odds over a library that is not the deck yet |
| `MANA_PLAN` | "fill the empty slots with 44 lands"; `manabase` answers this |

In their place is one `BREW_DRAFT` info finding listing what is waiting, so an
empty mana section doesn't read as "the mana is fine". Everything else is
reported as usual, role bands included: a draft below its removal band is
being told what's still to do. The hold lifts when the main deck reaches size
or the build is marked finished, and marking it finished re-audits.

### Versions and compare (`versions.py`, `compare.py`)

A version is `[{oracle_id, zone, quantity}]`. It's saved in three cases
(D25), and not on every single-card edit, which would bury the versions that
matter:

- `replace`: before `edit.replace_from_text` overwrites the list. It goes
  inside the same commit, so a failed replace leaves no version describing a
  change that never happened. Not when the paste changes nothing or the deck
  was empty.
- `checkpoint`: when the model calls `checkpoint`.
- `manual`: "Save this version" on the deck page.
- `start` (D31, round 2): the list a deck or list start brought in, saved as
  its cards come in (`start_from` in `_finish`, or `create` for a list seed),
  labelled `start: <deck name>`. It is what drift reads from, and what the deck
  page's Compare button opens against. Brews from before it got one from
  `scripts/brew_start_backfill.py` (dry run by default), which also gives a
  brew still carrying its truncated opening as a name the seed deck's
  "(brew)" name.

History holds the past and the deck is always the present: a replace saves the
list it is about to overwrite.

`compare(a, b)` measures each side, a version through `measure_cards`, and
returns `cards: {in, out}` in copies per zone, plus `measures`: every numeric
leaf of both results, `size` through `wildcards`, as `{metric, a, b, delta}`.
The direction is a to b. Each `metric` is a path `measure.metric` reads, so a
risk recorded against `sources.U` reads the same number on the compare page.
The model's tool and the page call the same function. Only the tool accepts
`"draft"`.

### Wildcards (`wildcards.py`)

On Arena a deck costs wildcards by rarity, not dollars. The cost is shown for
**Historic only**; every other format shows the paper price. The rarity is the
cheapest **regular Arena printing** (`printing.games`, migration 014): 366
cards have more than one Arena rarity, and promo printings alone would have
cheapened 4. A card costs one wildcard per copy, at most four, with main and
sideboard counted together. Basics, Snow-Covered ones included, cost nothing.
An `A-` rebalance costs what its original costs: Scryfall dropped every
rebalance from its bulk dumps between 2026-09-22 and 09-24, and through the
original, 216 of the 216 Historic-legal ones get a rarity. `unknown` counts
copies with no Arena printing on record, never guessed. The median AC12 deck
costs 12 mythic, 38 rare, 15 uncommon and 5 common wildcards.

**What is left to craft** (`wildcards.bill`, D58) sits beside that whole-draft
cost as `BrewState.bill`. Arena keeps the collection to itself (Wizards took it
out of the log in 2021), so "owned" is inferred: a card counts as owned up to
the most copies any ONE of the member's other Historic, Pioneer or Modern decks
holds (not a brew, not this deck), or any list MTGA played (Arena will not
start a match with a card you do not own). A deck an Apply wrote to counts each
card at the smaller of its current copies and its oldest "before applying"
version: without that, brew 218 read as fully owned through deck 217, which
holds 218's own changes. With it, 218 owes at most 1 mythic, 10 rare and 3
uncommon of a whole-draft 7 / 30 / 15 / 8 (2026-10-16). Every card stays in the
draft and is listed by name; wildcards on hand come from the latest MTGA log.
`measure.wildcards` keeps the whole-draft cost, because risk metrics store its
keys (D13).

### The MTGA log (`arenalog.py`, `arenacards.py`)

A member adds MTGA's `Player.log` (and `Player-prev.log`, and any dated log) on
the **Match log** page (`/match-log`, since game memory B2, 2026-11-16; it
began on the Brew page, D59, and sat on Sideboard's Historic tab from
brew-merge M7, where "Your field" keeps its table). The page reads each file's
text and posts it as JSON;
`arenalog.parse` reads it in memory and it is dropped (D50). What is kept, in
the member's own file: one `arena_match` per match (keyed on MTGA's match id,
so the same file twice adds nothing), one `arena_upload` per upload (counts,
wildcards on hand, a 12-hex hash of the account id), and one `field_deck` row
(`source='log'`) per opponent who showed a card. No account id, player name,
session id or raw line is kept or answered back.

Card ids stay raw (Arena's `grpId`) and are named at read time through the
corpus's `arena_card` (D55: Scryfall's `arena_id`, then 17lands' `cards.csv`,
then Arena's own card database by hand), so an id the corpus cannot name today
is named after a refresh. A played list is matched to the member's deck by D48
against the deck AND every saved version, which is how deck 217's "before
applying" list was recognised; an opponent is placed against the field's lists,
the member's pasted lists and the decks they named, or left "Unplaced" until
the member (or Brew, asking) names it once. Results show a win rate only from
25 games (`MIN_GAMES`).

Brew's context carries an MTGA block every turn (`brew._mtga_lines`): the
record, the original's results by version, "MTGA STILL HAS AN OLDER LIST" when
the last match was played with a saved version, opponents met, unplaced
opponents to ask about, and the bill. The `field` tool groups log opponents by
name (`brew.log_groups`), so 30 matches a week do not crowd pasted and named
decks out of its 30. Ask's `deck_context` carries the deck's own results.

Since game memory (B1–B5, 2026-11-16..19) an upload also keeps each game's
turn-by-turn record (`arena_game`, `arena_turn`, `arena_event`,
`arena_board`), which the Match log shows and the AI reviews
(`arena_review`); a review's "What to try" becomes notes (`arena_note`) that
the engine counts, never taken on the model's word, and a checked note is
recalled into Brew and Ask for its deck. The record is `plans/game-memory.md`;
the player's account is the guide's *Match log* chapter.

### The Historic field (`magicgg.py`)

Arena has no other source (see `docs/SOURCES.md`). magic.gg had 122 decklist
articles in the 12 months before the 2026-10-08 probe, and exactly two are
Historic: Arena Championship 12's two halves, 2026-05-23, **109 decks**, every
name resolved. Weekly Historic ranked lists ended 2022-10-17, and Qualifier
Weekends publish none. The largest archetype is Azorius High Noon with **15
decks**, so **no Historic archetype is reliable** against `MIN_DECKS = 25`.
Every lookup says so, and the preamble tells the model the field is "a sketch
of what strong players brought, not a metagame". It's also Bo3 only: no Bo1
list exists anywhere.

The archetype is WotC's own `subtitle`, stored as `archetype_kind =
'archetype'`. The plan said `'wotc'`, but every per-archetype reader selects
`'archetype'`, and with `'wotc'` no Historic deck would ever get archetype
bands. `meta classify historic` is refused, because it would wipe WotC's
labels. Events older than 12 months are pruned on each run. The command is
`decksmith meta ingest historic`, on Sundays at 05:50.

## Routes

All Brew routes are plain `def` (an `async def` route runs on the event loop,
and every one reads SQLite) and answer **503** without a provider
(`_brew_gate`). Versions and compare do **not**: versions are saved on
re-import with no model involved, and the compare page works without the AI
(D26).

| Route | Does |
|---|---|
| `GET /api/brew` | `{brews: BrewSummary[]}`, newest first |
| `GET /api/brew/openers` | `{openers}`: the start page's three suggestions, a Commander starter first (M5; was Build's) |
| `POST /api/brew/read` | `{text, format?}` → `BrewListRead` plus `reads`: what the box would read as, before Start. Writes nothing, no model call (M6, D45) |
| `POST /api/brew` | `{seed, format, bo?, effort?, name?, commander?, budget?, bracket?, prefer_owned?, from_ask?}` → `{deck_id}`. Absent `bo`/`effort` are left to `brew.create`, so the route can't override the frame's default. A valid `bo` on a Commander format is dropped, not refused. With `from_ask` and a deck that already has an open brew, that brew's id |
| `GET /api/brew/{id}` | `BrewState` (`_base()` plus `brew.state`) |
| `PATCH /api/brew/{id}` | `{bo?, effort?, status?, thesis?, clear_side?, budget?, bracket?, prefer_owned?}` → `BrewState`; a status change re-audits, and so does `clear_side` when it cleared anything (it saves a `replace` version first). `thesis.win_cons` arrives as lines of text |
| `POST /api/brew/{id}/turn` | `{message}`, or `{fill: true}` for Build the rest (never both) → SSE; usage logged under route `brew` |
| `POST /api/brew/{id}/strike` | `{batch_id, oracle_id, zone}` → `BrewState`; re-audits |
| `POST /api/brew/{id}/reopen` | `{batch_id}` → `BrewState`; no re-audit |
| `POST /api/brew/{id}/keep` | `{batch_id?}` → `BrewState`: Keep all (M11), every open batch or one, without a message; no re-audit |
| `GET /api/brew/{id}/apply` | `BrewApply`: what Apply would do to the deck the brew came from, changing nothing (`plans/brew-apply.md`); 400 with no original |
| `POST /api/brew/{id}/apply` | `{force?}` → `BrewState` plus `apply`; a conflict without `force` writes nothing and answers `applied: false` |
| `GET /api/deck/{id}/versions` | `{versions: DeckVersion[]}`, newest first |
| `POST /api/deck/{id}/versions` | `{label?}` (body optional) → the `DeckVersion` as listed |
| `GET /api/compare?a=&b=` | `Comparison`; a ref is `deck:<id>` or `version:<id>`. One that doesn't parse is 400, one this member doesn't hold is 404 |

The MTGA log's routes are **not** behind the provider gate: reading a log costs
no model call, and the deck page's "on MTGA" line must work with the AI off.
Shapes are the MTGA section of `webapp/src/lib/types.ts`.

| Route | Does |
|---|---|
| `POST /api/mtga/log` | `{files: [{name, text}]}` → `MtgaUpload`: added, already, unfinished, the record, each match's deck and opponent, D51's `bring_in` (a full list in Historic or Standard that is not a deck here, as decklist text `/api/import` reads), unplaced opponents, wildcards on hand, plain-language `warnings`. 400 for no files or a non-text one; 413 past 40 files or 60 MB of text |
| `GET /api/mtga` | `MtgaStatus`: the last upload, the match count and record, unplaced opponents, wildcards on hand |
| `POST /api/mtga/opponent/{field_id}` | `{name, build?, label?}` → `MtgaNamed`; the name is also filed as a deck the member named (D54), and every unplaced opponent it fits is placed. 404 for a row that is not this member's log row |
| `POST /api/mtga/opponent/{field_id}/drop` | "Don't know" for an opponent (U6) |
| `GET /api/mtga/opponents?format=` | the Match log's Opponents (`plans/opponents.md`, 2026-11-19) |
| `GET /api/deck/{id}` | the bundle's `mtga` (`DeckMtga`): the deck's results by version, `behind`, the last 20 matches; null when no match is this deck |

The member's own field has its own routes (`/api/field`,
`/api/field/{fmt}/record`, and `rename`, `merge`, `forget`, `build-of`,
`own-deck` and `label` on `/api/field/{field_id}`), and the game record's are
`/api/arena/*` (stats, games, one game, its review, notes); both are typed in
the same `types.ts`.

A batch id is checked to belong to **this** brew (404 otherwise), and another
member's brew is a 404 like any deck. `state` runs `measure` only when a risk
needs its `now`, because it is the answer to every strike and most drafts have
no risk.

The turn route builds the provider **before** `turn_setup`, at the brew's own
effort, so a 503 leaves the pencilled batches pencilled.

## Tables

In the member's own database (`sql/user_schema.sql`, `db._USER_TABLES`,
kept byte-identical by a test):

| Table | Holds |
|---|---|
| `brew` | `deck_id` PK, `bo`, `effort`, `seed` JSON, `thesis` JSON, `status` draft or done, timestamps, and since brew-merge `budget` and `prefer_owned` (the target bracket is `deck.target_bracket`). No `format` column: `deck.format` is the truth |
| `brew_turn` | One row per transcript message (user, assistant, tool; `engine` for D30's re-ask; `ask` for Ask's hand-off), `content` JSON, `raw` stripped |
| `brew_list` | A decklist pasted into a build (D45): `label`, `text`, `cards`, `unresolved`, and where it went (`deck_ref`, `field_ref`) |
| `brew_batch` | `cards` `{add, remove, refused}` (each add and remove also keeps `was`, the note it replaced), `struck` `[{oracle_id, zone}]`, `status` pencilled, kept or reopened |
| `deck_card_note` | PK `(deck_id, oracle_id, zone)`: `package`, `kind`, `why`, `batch_id`. Removed with the card |
| `brew_risk` | `note`, `metric`, `value`, `worse_if`, `raised_at`, `overruled_at`, `reraised_at` |
| `deck_version` | `reason` replace, checkpoint, manual, start or applied (`versions.REASONS`), `label` (120 characters), `cards` JSON. For any deck |
| `field_deck` | The member's own field (D47): `source` paste, said or log; a log row is one opponent's cards seen (`complete` 0, `quantity` 0, basics left out); `mentions`, `dropped_at`, and since Opponents (2026-11-19) `build` and `build_of` |
| `arena_match` | One per MTGA match: `match_id` PK, `played_at`, `event`, `format`, `bo`, `won`, `games` JSON, `deck_cards` JSON (raw Arena ids, main and side), `deck_id`/`version_id` (D48), `opp_cards` JSON (raw ids), `field_ref`, `upload_id` |
| `arena_upload` | One per upload: `files` JSON (name, size, marker, counts), `matches_new`/`matches_dup`, `account` (12-hex hash), `inventory` JSON |
| `arena_game`, `arena_turn`, `arena_event`, `arena_board`, `arena_review`, `arena_note` | Game memory's record, reviews and notes (above; `plans/game-memory.md`) |

In the corpus: `printing.games` (`sql/014_printing_games.sql`), magic.gg's
events under `meta_event.source = 'magic.gg'`, with wins and losses NULL, and
`arena_card` (`sql/016_arena_card.sql`, D55), Arena id to card, refreshed daily
by `decksmith ingest arena-ids`.

## Configuration

| Variable | Effect |
|---|---|
| `DECKSMITH_BREW_EFFORT` | The default effort for a new 60-card brew: `low`, `medium` or `high`, default `high`. An unknown value is ignored rather than sent to fail every turn. A Commander brew starts at `medium` whatever it or `DECKSMITH_CHAT_EFFORT` says (M10, amended 2026-11-05: following the chat knob, which Doppler sets high for Ask, made the first Build the rest take ~2 minutes) |

Effort is per build after that, and changed on the page. Only Anthropic reads
it (`output_config.effort`). The OpenAI dialect's `reasoning_effort` is a 400
on some models, so it isn't sent. Everything else is the provider
configuration in `docs/ask-and-builder.md`.

## Measured on the first live brew

The deployed app's first brew (2026-10-08, deck 216, Historic Bo3, effort
high) is read here from the member file, read-only:

- 3 turns, 25 model calls, all logged `ok`;
- 40 lookups: `card` 17, `search` 6, `archetype` 5, `manabase` 2, `field`,
  `reach` and `measure` one each;
- 4 batches, one card struck, a 60-card main deck, and one checkpoint version
  ("Main 60 complete: Dimir Theorist");
- 24,127 output tokens, and 388,806 tokens read from cache against 50
  uncached input tokens.

Turns 1 to 3 took 7, 12 and 6 calls. 22 of the 25 calls were continuations
after a `tool_use`, each sending the previous call's own content blocks back
through `raw`, so the round trip P4 could only test offline is accepted by
the real API. **Turn 2 used all 12 of
`MAX_STEPS` and answered on the twelfth.** The model spent five of those steps
calling write tools one per call (`propose`, `manabase`, `propose`, `thesis`,
`checkpoint`), so the cap was tighter than its comment assumed; it was raised
to 20 the same day.

## Limits and known gaps

Read from the code on 2026-10-08. None of these has been reproduced live
except where it says so. Closed by brew-polish the same day: the job reading
for non-card starts, Bo1 keeping the sideboard (it now asks), mana symbols in
prose, Compare's raw paths, cache churn on an empty WAL, 60-card pips showing
colour identity, and the ~29 s startup block.

Fixed at integration on 2026-10-08, kept here so the record is whole: the 1v1
`removal_mass` reading was confirmed by Chris; `MAX_STEPS` went 12 → 20;
`DECKSMITH_BREW_EFFORT` is in `compose.yaml` and `.env.example`; Admin has a
`brew` column; Compare labels a deck side "as it is now" (`at` is None);
a nonland card counts as a colour source only if the face you cast makes mana
(`mana._casts_as_source`; Tamiyo had read as a 5-colour source in 1,878 field
decks); and cards Scryfall removed are RETIRED (`card.retired_at`, sql/015) --
Arena reverted all 216 `A-` rebalances on 2026-09-22, and a retired `A-X` now
resolves to `X`.

Still open (most are queued in `plans/brew-polish.md`):

- **`classify_deck` has no Historic definitions**, so a member's Historic deck
  is never matched to an archetype automatically. A declared archetype
  (`deck.archetype`) still works.
- **`metagame.staleness()` only knows MTGO**: it reports the newest event and
  the upstream commit of MTGODecklistCache, nothing about magic.gg.
- **A failed or stopped turn saves nothing of itself.** Its message is gone
  after a reload. The batches it found pencilled stay **kept**, because
  `turn_setup` marked them before the model ran -- consistent with D11
  (sending a message keeps them).
- ~~A pasted-list seed has no UI~~ **closed 2026-10-16** (`plans/brew-import.md`
  D45): a list pasted into the start box or any message is read by the server
  before the turn (`brew.take_lists`), shown as LIST A, and read by the model
  through `pasted_list`.
- **Cards printed after the last reading pass have no mechanic facts** until
  `scripts/mechanics_read.py run --submit`, `collect` and `import` run again;
  `card` says so (`mechanics.read: false`). The 2026-10-08 pass covered 531
  cards (all of FRA and FRC, plus 247 older cards magic.db never read) for
  $1.71.
- **Usage for an aborted call is likely not logged**, as for Ask: a provider
  appends its usage row only when the stream finishes.

## Code and tests

Per-file test counts were dropped on 2026-11-20: they rot with every build
(`test_brew.py` alone went 26 → 82), and the files are the record.

| Where | What |
|---|---|
| `decksmith/brew.py` | create, state, update, strike, reopen, keep, apply, the turn (setup, attempt, finish), Build the rest (`fill_facts`), context assembly, `preamble(fmt)` per frame, `frame_tools` |
| `decksmith/turn.py` | the one tool loop, shared with Ask and the game review |
| `decksmith/tools.py` | the registry, `call`, both providers' schema renderings, the transcript contract |
| `decksmith/advisor.py` | `tool_events` on both providers, `FallbackProvider.whole`, `whole_turn`, `default_provider(effort=)`, `tool_schemas`, `_shape_rules`, `resolve_archetype` |
| `decksmith/reach.py`, `measure.py`, `manabase.py` | reach, search, card, field, archetype; measure, metric, measure_cards, my_decks, deck; the mana base |
| `decksmith/compare.py`, `versions.py`, `wildcards.py`, `magicgg.py` | D26, D25, D16, D15 |
| `decksmith/audit.py`, `findings.py`, `edit.py` | `DRAFT_HELD`, `draft_under_size`, `BREW_DRAFT`; the replace snapshot |
| `web/app.py` | the routes above, `_brew_gate`, `_pinned`, `_opener`, background startup warming (`_Busy`), the deck bundle's `brew` chip |
| `webapp/src/pages/Brew.svelte`, `Compare.svelte`, `components/brew/*`, `components/DeckVersions.svelte`, `lib/brew.ts` | the start page (`BrewHome`), the one-column workspace with its strip and drawer (M8), batches with keep, strike and reopen, the job readings, risks, settings; compare; versions |
| `tests/test_brew.py`, `test_advisor_tools.py`, `test_brew_contracts.py`, `test_brew_keep.py` | the loop, retry, context, batch apply, strike and keep; both tool dialects over recorded streams; the contracts |
| `tests/test_brew_merge_e1.py`, `_e1_web`, `_e2`, `_e2_web`, `_f`, `_k` | the merge's lanes: the Commander frame, Build the rest, your field, Ask's hand-off |
| `tests/test_reach.py`, `test_measure.py`, `test_manabase.py`, `test_draft_audit.py` | reach on Theorist, the 1v1 reading; measure and metric; the mana base; the six held codes |
| `tests/test_compare.py`, `test_versions.py`, `test_wildcards.py`, `test_magicgg.py` | diffs and paths; snapshots; wildcards; the magic.gg parser and ingest |
| `tests/test_web_brew.py`, `test_web.py` | routes, 503s, tenancy, pinning under 4 concurrent turns |
| `tests/test_brew_integration.py` | seams found at integration: the Historic field, `winning_decks: None`, colour sources from the face you cast |
| `decksmith/arenalog.py`, `arenacards.py`, `field.py` | the MTGA log: parse, ingest, D48 matching, placement, results, the routes' shapes; Arena ids; the member's field |
| `tests/test_arenalog.py`, `test_arenacards.py`, `test_mtga.py`, `test_field.py` | parse on synthetic and real logs, privacy, ingest; the id table; routes, the deck line, D58's bill, the field grouping, the model's MTGA block |

Design record: `plans/brew.md`, and for the merge `plans/brew-merge.md` and
`brew-merge-build.md` (local, untracked). Related:
`docs/ask-and-builder.md` (the seam, the SSE contract, the guardrails),
`docs/mechanics.md` (draw and the reading pass), `docs/SOURCES.md` (magic.gg).
