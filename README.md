<div align="center">

# 🪨 Whetstone

**Paste a decklist. Get told the truth about it.**

Whetstone audits Commander and Modern decks against measured reality — every card annotated by role, baselines drawn from real precons and a real tournament field, Karsten mana math — and says what it found in plain words, under the commander's own art. It doesn't guess, and it doesn't flatter.

[![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab.svg?logo=python&logoColor=white)](https://python.org)
[![Svelte 5](https://img.shields.io/badge/svelte-5-ff3e00.svg?logo=svelte&logoColor=white)](https://svelte.dev)
[![Docker Compose](https://img.shields.io/badge/docker-compose-2496ED.svg?logo=docker&logoColor=white)](compose.yaml)

<br>

![A deck page — commander banner, stat strip vs precon baselines, mana curve, the sheet in type columns](docs/images/deck-page.png)

<sub>A deck page: the commander's art band up top, every stat ghosted against the 190-precon baseline, the mana curve, and the sheet laid out the way a deck sheet reads. *Findings and upgrades live one tab away.*</sub>

</div>

---

## ✨ What it does

- 🃏 **Any decklist pastes in** — Moxfield sections, Arena `(SET) 123` suffixes, MTGO `SB:`, Archidekt markers, or a plain `1 Sol Ring` per line. Typos are reported **by name**, never swallowed, and a nameless deck names itself after its commander.
- 🖼️ **The commander leads** — portrait tiles on the deck list, an art-band banner on every deck page, names set in engraved lapidary capitals. Your pod says "my Aurelia deck"; the app agrees.
- 🩺 **A three-layer audit** — *what we noticed*, *how it measures up*, *suggested fixes*. Every finding renders as one of exactly four shapes, and the deck re-audits the moment a card changes — the findings badge moves while you edit.
- 📏 **Band meters, not vibes** — each role's count drawn against the p20–p80 of 190 precons, so "too few" reads as *distance*. Castability is Karsten colored-source math over sources that count *copies* and *fetchlands* — a fetch is worth the colours it can actually find in your list.
- ⚖️ **Every format judged by its own population** — Commander against the 190 precons, constructed against the ingested tournament field. A Modern deck's 22 lands is the field median, not "24 short"; brackets, salt and commander findings simply do not fire where they mean nothing.
- 💰 **Upgrades that know your collection** — an exact knapsack over budget *and* deck slots, bracket-ceilinged, where cards you already own cost nothing.
- 🧭 **The field** — a real tournament metagame, months deep in Modern and Standard (`decksmith corpus status` prints what is ingested right now): who you'll sit across from, what sideboards want, and what you could run in your colours.
- 💬 **Ask the deck anything** — a chat tab grounded in *this* deck's own audit. It answers with the engine's numbers ("39 mana sources against a baseline of 46") and says so when the data cannot answer. Every finding carries an **Explain this** button that hands the question straight to it.
- 🏗️ **"Build me a deck"** — name a commander or a theme, add a budget and a bracket, and the model drafts a list the **engine then verifies**: every card resolved against the corpus, colour identity, copy limits, format size and price all checked *before anything is written*. Hallucinated cards fail exactly like typos. One revision, then it lands audited — the findings are the quality report.
- 🔬 **Corpus QA in the open** — the annotation layer scores itself against a 5,843-card hand baseline (micro-F1 **0.908**), with disputed and missed cards browsable per role.
- 📱 **Tailnet-native** — reaching the host is the authentication. Phone-ready at the game shop; the app makes **zero external requests** — fonts and the UI bundle are self-hosted, and card scans come from Scryfall only when a row is opened.

## 🧱 The stack

A **Svelte 5 SPA** (Vite + TypeScript, in `webapp/`) over a **FastAPI JSON API** (`web/app.py`) over a **pure-Python engine** (`decksmith/`) over **SQLite**. Each layer only looks down:

- the engine **never imports a web framework** — the CLI and the API are thin adapters over the same functions;
- every API read opens the corpus **read-only**, enforced by test, so no handler bug can touch shared card data;
- isolation is **structural** — one SQLite file per person, and another person's decks are unreachable because their file is not attached, not because a filter was remembered.

No host Node needed: `./build-npm.sh` runs npm in a container (the smartclaw pattern), and the Docker build compiles the UI in its own stage.

## 🚀 Run it

```sh
cp .env.example .env                    # bind address, and a key if you want the LLM features
./scripts/seed-scan-assets.sh           # ONCE: the card scanner's 9.5MB of
                                        # browser assets, onto the data mount
docker compose up -d --build web        # build UI + API, serve on the tailnet
docker compose logs web --tail 20
docker compose run --rm ingest          # corpus refresh, ONCE, by hand
docker compose up -d cron               # and daily from then on -- see below
```

**`web` alone refreshes nothing.** The data ages out unless the `cron` service
is up: it runs **supercronic** (`entrypoint.sh cron`) on `America/New_York`,
which is what re-pulls Scryfall, re-ingests the metagame and re-resolves card
names. A deploy that brings up `web` and stops there serves a corpus frozen on
the day it was built — and nothing on the page says so. `DOPPLER_TOKEN` is how
that service gets its secrets; `.env.example` documents it with the rest.

`.env.example` documents every variable the code reads, in three parts: what
Compose itself uses, what is passed **into** the containers, and what is host
CLI only. That last part matters — a path set in `.env` does not reach a
container unless `compose.yaml` names it. With no API key set, `advisor.
available()` is false, the API reports `llm: false`, and the UI renders no LLM
affordances at all; nothing breaks, the features simply are not there.

Frontend development without touching the host:

```sh
./build-npm.sh install                  # deps -> webapp/node_modules
./build-npm.sh run build                # vite build -> web/dist
```

The CLI drives everything the web does and more:

```sh
python -m decksmith ingest all              # Scryfall + precons + combos
python -m decksmith import collection.csv   # ManaBox export
python -m decksmith audit                   # all layers, in the terminal
python -m decksmith annotate estimate       # LLM cost before you spend
python -m decksmith sideboard field         # what the metagame is
```

The image holds only code; the corpus lives on a bind mount of `./data`, shared with the host CLI so there is exactly one copy of the truth.

> Whetstone is a real Urza's Saga artifact — named in the Moxfield/Scryfall tradition of naming tools after cards. The display name is Whetstone; the engine, CLI, package and image all remain `decksmith`.

## 🗺️ Shape

```
decksmith/          pure engine. MUST NOT import a web framework.
  db.py             SQLite connection + schema
  scryfall.py       bulk ingest (gzipped JSONL)
  predicates.py     rule-based semantic annotation (v1 baseline)
  edit.py           deck mutation + decklist import (every dialect)
webapp/             Svelte 5 SPA (Vite + TS); builds into web/dist
web/                FastAPI JSON API + the built SPA shell
scripts/            thin CLI adapters over the engine
sql/                schema + migrations (+ user_schema.sql, the per-user side)
data/db/            corpus.sqlite     shared; rebuildable by `ingest` EXCEPT
                                      card_predicate — back that up separately
                    users/<name>.sqlite   decks, collection, findings
data/raw/           bulk dumps + Scryfall catalogs
data/scan/          tesseract.js + WASM cores + eng.traineddata.gz -- the card
                    scanner's browser assets, served at /scan. NOT in the image
                    and NOT rebuilt by `ingest`: 9 files that change never, so
                    they live with the corpus rather than growing every UI
                    build by 9.5MB. Absent -> `scan: false` in every API
                    payload and the UI shows no camera at all.
```

**One corpus, one file per person.** The user's database opens as `main` and the
corpus is ATTACHed, so unqualified table names find that user's decks and the
shared cards without either side knowing about the other. The cost is that
`deck` and `deck_card` exist on both sides: **any query meaning the 190 precons
must say `corpus.deck`**, or it silently reads the user's own decks and returns
nothing. `tests/test_tenancy.py` fails loudly if one is left unqualified.

### Annotations are not disposable

Every table in the corpus can be rebuilt by `decksmith ingest` except the one
that matters. `card_predicate` holds **13,648 rows of hand annotation** — done
conversationally, reproducible by nothing — and **61,894 rows from a $33 batch
run**. Back it up before deleting anything:

```sh
decksmith annotations export            # 85,059 rows -> data/annotations.json.gz, 1.8 MB
decksmith annotations import <file>     # idempotent restore
```

### The findings normaliser

`finding.evidence` is a different JSON shape for every code, and a renderer that
branches per code has to be written once per consumer. Sorting the codes by what
their evidence *is* rather than what it is called, there are only four shapes --
`card_list`, `table`, `bands`, `prose` -- so `decksmith/findings.py` normalises
on read and every renderer needs four cases instead of twenty. The terminal and
the web view draw the same four, and a new finding code declares a kind and
appears in both without either renderer changing.

Normalising on read, not on write, means nothing about the stored format changes
and no migration was needed. `tests/test_findings.py` guards the drift that
invites: every emitted code must declare a kind, and codes that carry evidence
must produce visible rows -- because a renamed key still normalises, just to
nothing.

## Key design decisions

1. **Key on `oracle_id`, not print id.** Reprints share it. Printings are a
   separate table. Makes reprint/price tracking clean.
2. **`format` is first-class on legality and scoring.** Card value is
   format-relative: a 6-drop bomb is fine in Commander, unplayable in Modern.
   Never store a global "power" number.
3. **Bracket refines format for Commander.** Rhystic Study is an auto-include
   at bracket 4, costs 1 of 3 Game Changer slots at bracket 3, and is not
   allowed at bracket 2. Commander is five scoring contexts, not one.
4. **Bracket rules are data, not code** (`bracket_rule`) — WotC iterates them.
5. **Upsert, never `INSERT OR REPLACE`, on `card`.** Replace does delete+insert,
   which cascades and destroys `card_predicate` annotations.
6. **Rule-based predicates before LLM annotation.** Gives a deterministic
   baseline to measure model output against. Rules handle syntax; the LLM pass
   handles paraphrase.
7. **Findings are typed objects.** All three audit layers emit the same shape.
   The engine produces findings; the LLM only narrates them, never invents them.
8. **A baseline belongs to a format.** `audit.baselines(conn, fmt)` measures
   Commander against the 190 precons and constructed against the tournament
   field, and findings gate on two separate questions: does this finding MEAN
   anything in this format (brackets and salt are Commander constructs), and
   is there a population to compare against at all. Taking no format was the
   bug: precon medians told a Modern deck its 22 lands were "24 short of 46",
   at error severity.
9. **The model proposes, the engine verifies.** The extension of #7 to
   generation. A drafted deck is checked against the corpus *in memory* —
   names resolved, colour identity, copy limits, format size, price — and
   nothing is written until it passes. A card the model invented fails
   resolution the same way a typo in a pasted list does, so the feature reuses
   the import parser rather than trusting the output.
10. **The provider is a seam, one method wide.** `Provider.stream(system,
   messages, max_tokens)`. Anthropic is native; nine OpenAI-dialect providers
   share one class behind the same seam, with an ordered fallback chain. The
   annotation pipeline stays deliberately outside it — it leans on the
   Batches API at half price and its evals are calibrated per model.

## Usage

```sh
python -m decksmith ingest all              # Scryfall + precons + combos
python -m decksmith import collection.csv   # ManaBox export
python -m decksmith commander 191 "Aurelia, Exemplar of Justice"
python -m decksmith audit                   # all layers
python -m decksmith annotate estimate       # LLM cost before you spend
python -m decksmith annotate decks          # needs ANTHROPIC_API_KEY
python -m decksmith sideboard field         # what the metagame is
python -m decksmith sideboard profile Eldrazi
python -m decksmith meta ingest 2026 8 standard   # any format, one month
python -m decksmith meta classify standard        # archetype definitions + labels
```

Container:

```sh
docker compose run --rm ingest                       # nightly corpus refresh
docker compose --profile cli run --rm decksmith audit
```

The image holds only code; the corpus lives on a volume, since
the data changes daily and the code does not.

## Testing

`tests/conftest.py` redirects `DECKSMITH_DB_DIR` to a throwaway copy before any test
imports the engine. This is not hygiene theatre: the annotation test deletes
`card_predicate` rows as cleanup, and pointed at the real database it silently
destroyed a live annotation run. `test_annotate_pipeline.py` asserts the
redirect took before it writes anything.

## Status

> **Numbers are not written down here.** `cron` refreshes the data daily and
> nothing refreshes a sentence, so ~15 counts in this file had rotted by
> 2026-09-04 — "284 tests" against 404, Modern "13,277" against 13,534,
> "~460MB" against a corpus past 600MB. Run **`decksmith corpus status`** for
> the live figures.


- [x] Corpus: cards, printings and sets from Scryfall bulk
- [x] Format legality, Game Changers flag, prices
- [x] Commander brackets 1-5 + rules (verified vs WotC announcement)
- [x] Predicates v1: tutors, extra turns, mass land denial
- [x] MTGJSON precons: the Commander deck population, 0 unmatched slots
- [x] Empirical bracket-2 baselines derived from those precons
- [x] ManaBox import: joins on Scryfall ID, 100% exact match
- [x] AtomicCards: edhrecSaltiness + leadershipSkills
- [x] Karsten colored-source math -> MANA_UNCASTABLE / MANA_STRAINED
- [x] Commander coherence (plan support, mentor reach) + shroud anti-synergy
- [x] LLM role annotation pass (`roles.ROLES` is the taxonomy; batch + sync, cost-estimated)
- [x] Role budgets over annotated roles (Commander vs 190 precons; constructed
      vs the tournament field, per archetype)
- [x] Unified `decksmith` CLI, Dockerfile + compose
- [x] Empirical role baselines from 10 fully-annotated precons
- [x] Resumable cross-session annotation batching (`annotate next` / `load`)
- [x] Mana-base repair: priced land plans, fill vs swap mode
- [x] Combo completion: priced, colour-legal, bracket-ceilinged
- [x] Collection-aware budgeting: exact knapsack over budget AND deck slots
- [x] Format table (Commander/Modern/...) replacing hardcoded Commander rules
- [x] Copies optimiser for constructed consistency
- [x] Modern metagame ingest: 372 events, 13,277 decks, sideboards + standings
- [x] Sideboard reads: field weights, per-archetype profiles, within-archetype lift
- [x] Eval v5 on a 301-card union set; DFC/adventure text no longer sent blank
- [x] Role-aware sideboard: field role demand + colour-filtered plan
- [x] Role-budget bands are percentiles of the precon distribution, not median ±40%
- [x] Svelte 5 SPA over a JSON API; every mutation returns the whole re-audited bundle
- [x] Standard metagame ingest: 282 events, 5,726 decks, 84.5% archetype-classified
- [x] Ask-this-deck chat, grounded in the deck's own audit, streamed over SSE
- [x] Explain-a-finding, handing the question from any finding into that chat
- [x] Deck builder: draft → verify in memory → one revision → land audited
- [x] Multi-provider seam: Anthropic native + 9 OpenAI-dialect providers, fallback chain
- [x] Delete a deck from the web, with the schema cascade asserted by test
- [x] Format-aware baselines: constructed measured against 19,003 tournament decks
- [x] Colour sources count copies AND fetchlands (both were Commander-singleton bugs)

## Empirical role baselines beat the heuristics

Measured from 10 fully-annotated Commander precons. Two pieces of received
deckbuilding wisdom turned out to be wrong:

| role | empirical median | common heuristic | |
|---|---|---|---|
| ramp | **12.5** | 8-12 | heuristic understates |
| removal_mass | **5.0** | 2-4 | heuristic understates |
| protection | **1.5** | 2-5 | heuristic overstates |
| card_advantage | 11.0 | 8-12 | ok |
| removal_spot | 9.0 | 6-10 | ok |

`budgets.effective_targets()` uses the empirical band once `MIN_N` complete
decks exist, and falls back to the heuristics before that.

## A constructed role band is meaningless until it is conditioned on archetype

The same method applied to the tournament field gives `ramp` p20-p80 = **0-18**
across 13,277 Modern maindecks -- a third of the deck, and it fits no deck at
all: Eldrazi runs 17-22, Temur Aggro runs 0-0. Commander does not have this
problem because 190 precons are all roughly one shape; a constructed format is
several strategies sharing a card pool, and the population has to say which.
Conditioning on archetype shrinks band width by 75-100%.

Then the opposite failure appears, because the field is **netdecked**: decks of
one archetype are near-copies, so the precon rule (p20-p80) yields a band with
NO WIDTH on 47% of role/archetype pairs -- `tutor 0-0` flags a single tutor.

| rule | mean containment | median width | zero-width bands |
|---|---|---|---|
| p20-p80 (the precon rule) | 87.6% | 1 | 47.2% |
| p10-p90 | 94.2% | 2 | 37.2% |
| **p10-p90 ±1 card** | **97.7%** | **3** | **0%** |

`budgets.field_targets()` ships the third, n>=30. Containing 97.7% of its own
population is far looser than the precons' 64-88%, and deliberately so: against
near-identical lists, a band has to be loose before falling outside it means
anything.

Two units change with the format, and both were Commander-singleton
assumptions. Roles are counted in **copies**, not distinct cards -- `4x Fatal
Push` is four slots of removal and one card, and only the first is a budget --
and **maindeck only**, because a sideboard is a different question with its own
page.

The annotation-coverage worry that held this up was an artefact of counting
lands: coverage over metagame maindecks reads 82% as a share of distinct cards
of all types, and **99.9%** as the share of nonland copies, which is what a
role budget actually reads. The pipeline never annotates a land.

## Prescriptions must agree with each other

Two recommenders that contradict each other destroy trust in both. The mana
planner proposed cutting `Screams from Within` for a land while the combo
planner recommended three separate combos that use it. `cut_candidates()` now
withholds any card participating in a combo the deck has or is one card from.

## Bracket ceilings follow the effect, not the power tag

Spellbook rates each combo's power (`Ruthless`/`Spicy`/`Exhibition`/...), but
WotC's rule bans **two-card infinite combos** at brackets 1-2 regardless of how
weak the loop is. Trusting the tag alone let an `Exhibition`-tagged infinite
pass a bracket-2 ceiling -- defeating the only thing that ceiling is for.
`bracket_floor()` reads `produces` for infinity markers first, then the tag.

Effect on a real deck: at no ceiling Orzhov has 7 affordable combo completions;
at bracket 3, six; at bracket 2, **zero** -- every one is a two-card infinite.

## Budget planning is a knapsack, not a ratio

Ranking upgrades by impact-per-dollar scored a $0.18 card at 33 and a $3.14
card that *wins the game* at 3.2, so a $25 budget bought five marginal cards and
skipped the win condition. Item counts are small, so `upgrade_plan()` solves an
exact 0/1 knapsack instead.

It is **two**-dimensional: dollars and deck slots. A 95-card Commander deck has
room for exactly five cards, and one-dimensional knapsack happily returned
eleven. When the deck is full, every add is paired with a cut.

## Sideboard numbers are reported only where the sample carries them

405 matches over 273 pairings. The largest single archetype-vs-archetype
pairing is **9 matches**, so `sideboard matchups` reports the shortfall instead
of a win rate -- roughly 100 per pairing is the bar, and inventing precision
below it is worse than saying nothing.

What the sample does carry: field weights (3,119 classified decks), per-archetype
sideboard profiles, and within-archetype lift over
the 1,856 decks with recorded W/L.

Lift holds archetype constant so the comparison does not just rediscover that
good archetypes win -- which is why `? Unknown` buckets carry a warning. They
are the decks that matched no definition, grouped by colour identity alone, so
holding one constant holds no strategy constant. `Dune Unknown` is 2.1% of the
field and sorts into the top 15; it is not an archetype.

## A single card is never reliable in constructed

Even a full playset of 4 in 60 is ~60% to appear by turn 6, so
`copies_needed(turn, target=0.90)` returns None rather than clamping to 4.
That is the defining fact of the format: you do not make a CARD reliable, you
make an EFFECT reliable with redundant cards that do the same job -- which is
why role annotation, not copy count, measures a constructed deck's consistency.

## Card-name resolution has two distinct traps

Both cost real data before tests caught them, and both are about names, not cards.

**MTGO publishes the front face.** Scryfall stores `Agadeem's Awakening // Agadeem,
the Undercrypt`; MTGO writes `Agadeem's Awakening`. Matching only the joined form
left **3,718 of 116,078 card rows unresolved in one month** of Modern. Some feeds
also use `Assault/Battery` with no spaces.

**Aliases can shadow real cards.** Adding front-face aliases in the same pass as
exact names let `Island` resolve to a reversible art-series card literally named
`Island // Island` (type line `Card // Card`) instead of the basic land -- decided
by whichever row the table happened to yield first. `_name_index()` now runs two
passes: exact names claim their key first, aliases only fill gaps, and
`Card // Card` printings are excluded from aliasing entirely.

Residual unmatched is 0.06% -- five cards from a set newer than the local corpus.

## Test the prompt before paying for 30,658 cards

```sh
decksmith annotate eval          # what it would cost (119 cards, ~$0.22)
decksmith annotate eval --run    # call the API, land at version 3
decksmith annotate score         # per-role P/R/F1 vs the hand baseline
```

The set is **stratified, not convenient**: the 164 cards from the imported
decks are all Boros and Orzhov, so scoring on those alone would say nothing
about ramp, mill, or counterspells. `build_set()` takes examples of every role,
20 negatives (cards that correctly get NO roles), and the specific cards that
defeated the regex pass -- Justice Strike, Condemn, Stroke of Midnight,
Swords to Plowshares. Those are the cases the prompt has to earn.

**It measures agreement with the hand pass, not correctness.** Where they
disagree either could be wrong, so `disagreements()` prints a review queue
rather than a verdict.

The harness itself is verified against synthetic runs with known answers: a
perfect run must score 1.0, a dropped role must cost recall and not precision,
an invented role the reverse, and negatives must be scored rather than ignored.
A metric that decides a $28.61 spend should not be taken on trust.

**Known gap:** `counterspell` has only 2 baseline examples, so its score will be
noise. Worth hand-annotating a few more before reading that row.

## Annotation runs are versioned, and that is load-bearing

`card_predicate`'s primary key is `(oracle_id, predicate, role, version)`.
Two runs sharing a version collide, so a paid API pass at version 2 would have
silently destroyed the hand baseline it exists to be measured against.

| version | source | role |
|---|---|---|
| 1 | `rule:v1` | deterministic regex/DSL pass |
| 2 | `llm:in-session` | hand pass — the comparison baseline |
| 3+ | `llm:<model>` | API runs |

Consumers call `active_version()` rather than hardcoding a number, or they
would keep reading the baseline forever after a real run landed.

## Never filter a batch you match back by index

`collect_batch` did `[byid[o] for o in index[cid] if o in byid]`. The model
answers by INDEX within its request, so one missing oracle_id shifts every
later index and assigns roles to the wrong cards — silently. Missing entries
are now `None` placeholders that preserve length and order. This was live risk,
not theory: re-ingesting the corpus between submit and collect removes ids.

## Two annotation bugs worth remembering

**Absence of annotation is not annotation of absence.** A card correctly
classified as filling no role wrote zero rows, making it indistinguishable from
a card never seen -- so coverage silently undercounted and the baseline gate
never opened. Every processed card now gets an `_annotated` marker.

**Never match annotations back by list position.** A single card appearing in
two scopes shifted every entry after it and assigned roles to the wrong cards,
with no error. `next_batch()` carries `oracle_id` with each entry so a batch
written in one session loads correctly in another.
- [x] Commander Spellbook: 108,573 combos / 383,152 card links, 0 unmatched
- [x] Combo detection: assembled + one-card-away, colour-identity filtered
- [x] Findings emitted as rows (`finding` table), not print statements
- [x] Commander assignment (`scripts/set_commander.py`, zone='commander')
- [x] Role budgets + Karsten mana math
- [x] LLM annotation pass (measure against the rule baseline)

## Combo reliability depends on anchor zone

A combo anchored on the **commander** is always available from the command zone.
A combo anchored on a card in the **99** must be drawn -- in a singleton format
that is a fundamentally different probability. The prescription layer must weight
these differently rather than listing them side by side, and Spellbook's
`mustBeCommander` flag on card refs is the hook for it.

## Commander abilities can be near-dead in their own deck

Diagnosis has to read the commander's ability against the actual card pool, not
just check colours. Worked example: Aurelia, Exemplar of Justice is a 2/5 with
Mentor, which triggers only on attacking creatures of *lesser* power -- power 0-1.
In its deck, 7 of 31 creatures qualify (23%), so Mentor is dead most turns, while
her second ability (+2/+0, trample/vigilance) is live on every creature. Counting
"creatures with power <= 2" would have scored this as fine; the threshold is
strictly less than the commander's own power.

## Why the LLM annotation pass is not optional

Removal detection by regex fails, and these are all real cards from one deck:

| card | how it removes | matches `destroy target creature`? |
|---|---|---|
| Swords to Plowshares | "Exile target creature" | no |
| Justice Strike | "Target creature deals damage to itself equal to its power" | no |
| Condemn | "Put target attacking creature on the bottom of its library" | no |
| Stroke of Midnight | "Destroy target nonland permanent" | no |
| Fight to the Death | "Destroy all blocking and blocked creatures" | no |

There is no regex family that catches these; they share a *function*, not a
phrasing. Rules handle syntax (tutors, extra turns, "destroy all lands").
Function-level predicates -- removal, ramp, card advantage, protection -- need
the model. The rule baseline exists to measure that pass, not to replace it.

## Combo bracket tags (Commander Spellbook `BracketTagEnum`)

`R` Ruthless · `S` Spicy · `P` Powerful · `O` Oddball · `C` Core ·
`E` Exhibition · `B` Banned

This is Spellbook's rating of each *combo*, and it is the input that makes
bracket detection work: a list can hold zero Game Changers and still be pushed
out of bracket 2 by an assembled Ruthless two-card line.

**Colour identity is mandatory when suggesting combos.** Unfiltered, the
one-card-away query offered Worldgorger Dragon to a WB deck. Filtering to the
deck's identity cut results 35 -> 14 and 20 -> 7, and everything left is legal.

**Brackets 1 and 2 cannot be told apart from a decklist.** They impose identical
hard constraints; WotC separates them by declared intent. A clean list therefore
reports "1-2", never 1 -- reporting 1 would overclaim.

## Two axes, not one

**Bracket** measures power. **Salt** (`card.salt`, from edhrecSaltiness)
measures social cost. They are orthogonal: Sol Ring is enormous power at
near-zero salt; Armageddon is moderate power at salt 2.67. WotC's brackets
capture only the first. For a regular pod the second is often the more
actionable constraint, so builds get a *salt budget* alongside a bracket target.

## Empirical baselines (n=190 WotC precons, = bracket 2 by definition)

| metric | median |
|---|---|
| lands | 38 |
| non-land ramp | 7 |
| effective mana sources | 46 |
| avg mana value (**excluding lands**) | 3.69 |
| non-land tutors | 0 |
| Game Changers | 0 (but 20/190 run 1-2) |
| salt (**excluding lands**) | 20.3 |

Two metric definitions bite here, and both must match on each side of a compare:

- **avg mana value** including lands is 2.70, excluding lands 3.69. Comparing a
  deck's non-land curve against an all-cards baseline overstates the deck's
  curve by ~1.0 and produces false "your curve is too heavy" findings.
- **salt** must exclude lands. Basics carry nonzero `edhrecSaltiness`
  (Island 0.92, Forest 0.70); at ~38 lands that is 12-15 points, so total salt
  with lands mostly measures land count.

This is why metrics live in `audit.deck_stats()` only — ad-hoc per-query SQL is
how the mismatch happened in the first place.
