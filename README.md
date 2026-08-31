# decksmith

Deck analysis and construction for Magic: The Gathering. Commander first,
Modern as the destination.

## Shape

A **library + CLI**, not a web service — for now.

```
decksmith/          pure engine. MUST NOT import a web framework.
  db.py             SQLite connection + schema
  scryfall.py       bulk ingest (gzipped JSONL)
  predicates.py     rule-based semantic annotation (v1 baseline)
scripts/            thin CLI adapters over the engine
sql/                schema + migrations
data/db/            decksmith.sqlite  (the whole database is one file)
data/raw/           bulk dumps + Scryfall catalogs
```

The engine stays web-free on purpose: CLI today and an HTTP API later are both
*thin adapters over the same functions*. That is what makes the eventual server
a small job instead of a rewrite.

### Why no server yet
Every hard problem left — the predicate ontology, bracket detection, role
budgets, mana math, synergy scoring — is fully testable from a CLI. Standing up
FastAPI + nginx + compose now would freeze API shapes before we know what a
finding looks like, and buy nothing.

### When the server earns its place
- **Your pod uses it / you want it on your phone at the LGS** → containerize.
- FastAPI + SQLite in one container; Caddy rather than nginx (automatic TLS,
  far less config for this job).
- **compose** once ingest becomes a scheduled worker separate from the API —
  that is the natural second service, since ingest is a nightly batch job.
- **Postgres** only when concurrent writers appear. The schema was kept
  portable so that migration stays mechanical.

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

## Usage

```sh
python -m decksmith ingest all              # Scryfall + precons + combos
python -m decksmith import collection.csv   # ManaBox export
python -m decksmith commander 191 "Aurelia, Exemplar of Justice"
python -m decksmith audit                   # all layers
python -m decksmith annotate estimate       # LLM cost before you spend
python -m decksmith annotate decks          # needs ANTHROPIC_API_KEY
```

Container:

```sh
docker compose run --rm ingest                       # nightly corpus refresh
docker compose --profile cli run --rm decksmith audit
```

The image holds only code (150MB); the ~460MB corpus lives on a volume, since
the data changes daily and the code does not.

## Testing

`tests/conftest.py` redirects `DECKSMITH_DB` to a throwaway copy before any test
imports the engine. This is not hygiene theatre: the annotation test deletes
`card_predicate` rows as cleanup, and pointed at the real database it silently
destroyed a live annotation run. `test_annotate_pipeline.py` asserts the
redirect took before it writes anything.

## Status

- [x] Corpus: 38,627 cards / 117,527 printings / 1,049 sets
- [x] Format legality, Game Changers flag, prices
- [x] Commander brackets 1-5 + rules (verified vs WotC announcement)
- [x] Predicates v1: tutors, extra turns, mass land denial
- [x] MTGJSON precons: 190 Commander decks, 19,000 slots, 0 unmatched
- [x] Empirical bracket-2 baselines derived from those precons
- [x] ManaBox import: joins on Scryfall ID, 100% exact match
- [x] AtomicCards: edhrecSaltiness + leadershipSkills (4,629 legal commanders)
- [x] Karsten colored-source math -> MANA_UNCASTABLE / MANA_STRAINED
- [x] Commander coherence (plan support, mentor reach) + shroud anti-synergy
- [x] LLM role annotation pass (18 roles, batch + sync, cost-estimated)
- [x] Role budgets over annotated roles
- [x] Unified `decksmith` CLI, 21 tests, Dockerfile + compose
- [x] Empirical role baselines from 10 fully-annotated precons
- [x] Resumable cross-session annotation batching (`annotate next` / `load`)
- [x] Mana-base repair: priced land plans, fill vs swap mode
- [x] Combo completion: priced, colour-legal, bracket-ceilinged
- [x] Collection-aware budgeting: exact knapsack over budget AND deck slots
- [x] Format table (Commander/Modern/...) replacing hardcoded Commander rules
- [x] Copies optimiser for constructed consistency
- [x] Modern metagame ingest: 129 events, 3,718 decks, sideboards + standings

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
- [ ] Role budgets + Karsten mana math
- [ ] LLM annotation pass (measure against the rule baseline)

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
