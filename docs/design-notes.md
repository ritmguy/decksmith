# Design notes: why it is built this way

These notes record measured findings and the decisions they forced. They moved
here from the README on 2026-12-10; the text is unchanged. The numbers in them
are **evidence, dated where they could be mistaken for current state**. Do not
refresh them to today's counts, because the decision was made on these.

For how the pieces fit together, see [architecture.md](architecture.md). For
what a player sees, see [the guide](guide/).

**Contents**

- [Commander baselines: the precons for mana, the players for the rest](#commander-baselines-the-precons-for-mana-the-players-for-the-rest)
- [A constructed role band is meaningless until it is conditioned on archetype](#a-constructed-role-band-is-meaningless-until-it-is-conditioned-on-archetype)
- [Commander-singleton assumptions hide everywhere](#commander-singleton-assumptions-hide-everywhere)
- [Legality and copy limits are checked, on every deck](#legality-and-copy-limits-are-checked-on-every-deck)
- [Why the LLM annotation pass is not optional](#why-the-llm-annotation-pass-is-not-optional)
- [Test the prompt before paying for the corpus](#test-the-prompt-before-paying-for-the-corpus)
- [Annotation runs are versioned, and that is load-bearing](#annotation-runs-are-versioned-and-that-is-load-bearing)
- [Annotation bookkeeping fails silently](#annotation-bookkeeping-fails-silently)
- [Brackets are read from combos, and two pairs cannot be read at all](#brackets-are-read-from-combos-and-two-pairs-cannot-be-read-at-all)
- [Detection follows the effect too, not just the power tag](#detection-follows-the-effect-too-not-just-the-power-tag)
- [Bracket ceilings follow the effect, not the power tag](#bracket-ceilings-follow-the-effect-not-the-power-tag)
- [Combo reliability depends on anchor zone](#combo-reliability-depends-on-anchor-zone)
- [Prescriptions must agree with each other](#prescriptions-must-agree-with-each-other)
- [Budget planning is a knapsack, not a ratio](#budget-planning-is-a-knapsack-not-a-ratio)
- [Two axes, not one](#two-axes-not-one)
- [Commander abilities can be near-dead in their own deck](#commander-abilities-can-be-near-dead-in-their-own-deck)
- [Sideboard numbers are reported only where the sample carries them](#sideboard-numbers-are-reported-only-where-the-sample-carries-them)
- [A single card is never reliable in constructed](#a-single-card-is-never-reliable-in-constructed)
- [Card-name resolution has traps, and they cost real data](#card-name-resolution-has-traps-and-they-cost-real-data)
- [A cache keyed on a row count cannot see a row change](#a-cache-keyed-on-a-row-count-cannot-see-a-row-change)

## Commander baselines: the precons for mana, the players for the rest

The first role measurement (2026-08-31) used the 10 precons annotated at the time:

| role | empirical median | common heuristic | |
|---|---|---|---|
| ramp | **12.5** | 8-12 | heuristic understates |
| removal_mass | **5.0** | 2-4 | heuristic understates |
| protection | **1.5** | 2-5 | heuristic overstates |
| card_advantage | 11.0 | 8-12 | ok |
| removal_spot | 9.0 | 6-10 | ok |

Two of those verdicts did not survive the population. Across all 190 precons
`protection`'s median is 3, inside the heuristic, and the precon
`card_advantage` band (13–20) sits entirely above the 8–12 the pilot called
fine. Ten decks is a pilot.

The precons then proved the wrong population for roles. They are a designed
product line, built to a price and light on tutors on purpose: the audit flagged
a second tutor as "above band" because WotC avoids tutors, not because three is
a fault. Measured 2026-09-02 against 812 fully-annotated Archidekt decks, with a
2,000-resample bootstrap on each edge, every band differs at at least one edge:

| role | precons p20–p80 | players |
|---|---|---|
| ramp | 10–16 | 10–21 |
| card_advantage | 13–20 | 11–21 |
| removal_spot | 6–10 | 5–10 |
| removal_mass | 3–6 | 1–5 |
| protection | 1–6 | 1–8 |
| recursion | 3–8 | 2–7 |
| tutor | 0–1 | 0–4 |

An n=56 pilot of that sample had `card_advantage` narrowing at the top (11–18);
at 812 it widens. Shipping the pilot would have shipped three wrong bands.

`role_budget.effective_targets()` reads the player decks, falls back to the
precons on a corpus with none, and to the heuristics below `MIN_N` (8)
fully-annotated decks. Bands are p20–p80 of the real distribution; the old rule,
median ±40%, gave `protection` a 2–4 band that rejected 56% of the precons it
came from. Anything printed from these bands names whose decks they are.

**The stat strip splits the same way.** Precons are a good proxy for how people
build **mana** and a poor one for everything else: against the player decks,
lands, ramp and sources sit within ~1.5 cards, while curve, salt and tutors
describe WotC's product rules. So `lands`/`ramp`/`sources` read the precons and
`avg_mv`/`tutors`/`gc`/`salt` read the players (`audit.PRECON_STATS` /
`PLAYER_STATS`). Measured 2026-08-31 over the 190 precons (bracket 2 by WotC's
definition):

| metric | median |
|---|---|
| lands | 38 |
| non-land ramp | 7 by the old text rule; **13** as the annotated role (2026-09-15) |
| mana sources (lands + ramp) | 46 by the old text rule; **51** as the annotated role |
| avg mana value (**excluding lands**) | 3.69 |
| non-land tutors | 0 |
| Game Changers | 0 (but 20/190 run 1-2) |
| salt (**excluding lands**) | 20.3 |

Metric definitions bite, and each must match on both sides of a compare:

- **avg mana value** including lands is 2.70, excluding lands 3.69. Comparing a
  deck's non-land curve against an all-cards baseline overstates the deck's
  curve by ~1.0 and produces false "your curve is too heavy" findings.
- **salt** must exclude lands. Basics carry nonzero `edhrecSaltiness`
  (Island 0.92, Forest 0.70); at ~38 lands that is 12-15 points, so total salt
  with lands mostly measures land count.
- **zones**: a deck is measured on the zones that count toward its size
  (`formats.SIZE_ZONES`). With no zone predicate, deck 194 read 75 cards, avg MV
  2.09 and salt 35.2 against a maindeck-only field; the maindeck says 60 / 1.83 / 25.0.
- **what a land is**: `LIKE '%Land%'` matched the whole type line of a
  double-faced card. `cards.land_sql()` reads the front face, so the 32
  `transform` cards with a land back stop counting — Journey to Eternity is an
  Aura, and deck 196 read 38 lands against a real 37. The 50 `modal_dfc` cards
  still count as lands, on purpose: the precon land band is identical under
  either reading, flipping would change 96 player-deck verdicts for no gain in
  truth, and if this is ever reopened the answer is fractional weighting, not
  the other boolean (closed 2026-09-11). The curve uses `casts_as_spell()`,
  which is *not* the negation: an MDFC is a land slot AND a spell you pay for.

**Ramp is one count, and it is the annotated role** (2026-09-15). It was two:
the strip (and `sources`, and every precon/player/field band behind them) read
`audit.RAMP_SQL` -- any nonland card whose text says "add {" or that carries
`tutor_land` -- while the role band under Findings read the `ramp` role the
annotation pass assigns. On deck 191 they printed opposite verdicts on one
screen (text 5, role 7). The text rule misses Arcane Signet, Fellwar Stone and
Commander's Sphere ("Add one mana of any color" has no brace) and counts Path
to Exile and Assassin's Trophy, which fetch a basic FOR THE OPPONENT. The role
wins, via `audit.ramp_sql()`, with a per-card fallback to the text rule for a
card with NO annotation at the active version, so a newly released set does not
read as zero ramp until the next paid run. Every band recomputed with it: the
precon ramp band moved 5-10 -> 10-16 and sources 43-48 -> 48-54.

This is why the definitions live in one place — `cards.land_sql`/`nonland_sql`
and `audit.ramp_sql` — and every path that computes a stat interpolates them:
`audit.deck_stats()` for one deck, `_deck_source_baselines()` /
`_field_baselines()` as grouped scans over whole populations. Ad-hoc per-query
SQL is how the mismatch happened, and `type_line LIKE '%Land%'` at ~20 sites is
how it happened again.

## A constructed role band is meaningless until it is conditioned on archetype

The same method applied to the tournament field gives `ramp` p20-p80 = **0-18**
across 13,277 Modern maindecks (2026-09-02) -- a third of the deck, and it fits
no deck at all: Eldrazi runs 17-22, Temur Aggro runs 0-0. Commander does not have
this problem because the precons are all roughly one shape; a constructed format
is several strategies sharing a card pool, and the population has to say which.
Conditioning on archetype shrinks band width by 75-100%.

Then the opposite failure appears, because the field is **netdecked**: decks of
one archetype are near-copies, so the precon rule (p20-p80) yields a band with
NO WIDTH on 47% of role/archetype pairs -- `tutor 0-0` flags a single tutor.

| rule | mean containment | median width | zero-width bands |
|---|---|---|---|
| p20-p80 (the precon rule) | 87.6% | 1 | 47.2% |
| p10-p90 | 94.2% | 2 | 37.2% |
| **p10-p90 ±1 card** | **97.7%** | **3** | **0%** |

`role_budget.field_targets()` ships the third, n≥30, over decks the matcher
placed confidently: a colour fallback like `Azorius Unknown` is a similarity
bucket, and pooling it would rebuild the format-wide band this section rejects.
Containing 97.7% of its own population is far looser than the precons' 64-88%,
and deliberately so: against near-identical lists, a band has to be loose before
falling outside it means anything. The format's stat strip uses the same rule and the same
conditioning: **a constructed deck's stat bands come from its own archetype**
once that archetype has `MIN_FIELD_N` (30) confidently classified decks, and
fall back to format-wide otherwise, with the strip's population word saying
which ("archetype 23" against "field 22"). Count stats are padded, averages are
not — padding an average by a card would be adding a card to an average.

The format-wide band was not merely loose, it was wrong in one direction:
**4,862 of 14,572 Modern decks and 2,324 of 6,225 Standard decks read
"mana sources low" against it** (2026-09-15). Conditioned on archetype, 186 and
50 do. A band that calls a third of the field short is measuring the band.

Two units change with the format, and both were Commander-singleton
assumptions. Roles are counted in **copies**, not distinct cards -- `4x Fatal
Push` is four slots of removal and one card, and only the first is a budget --
and **maindeck only**, because a sideboard is a different question with its own
page.

The annotation-coverage worry that held this up was an artefact of counting
lands: coverage over metagame maindecks reads 82% as a share of distinct cards
of all types, and **99.9%** as the share of nonland copies, which is what a
role budget actually reads. The pipeline never annotates a land.

## Commander-singleton assumptions hide everywhere

Code that works on "the 99" assumes quantity 1, no sideboard, a commander and
Commander legality, and each assumption was invisible until a Modern deck existed:

- colour sources counted one per row, so `11x Plains` was one white source, and
  fetchlands counted as nothing;
- the library counted the sideboard, so every draw probability was taken against 75;
- three modules answered "how many empty slots" three ways, and `combos.plan`
  gave a full 60-card deck 25 free;
- combo queries hardcoded `format='commander'`, so a third of the combos offered
  to a Modern deck were illegal in Modern;
- `formats.get` fell back to Commander for an unknown format, so a typo audited
  a 60-card deck against the precons.

`formats.get` raises now, and `formats.slots()` is the one answer to deck room
(2026-09-04: 79 format literals across 16 modules, 23 of them silent default
arguments). When you touch shared engine code, ask what it does to a 60-card deck.

**`maybe` is not part of a deck, and three modules counted it** until
2026-09-15. `formats.SIZE_ZONES` is `("main", "commander")`, but
`role_budget.coverage/role_counts/role_magnitude`, `combos.deck_identity`,
`audit.combos_present`, `coherence.plan_alignment` and the `COLOR_IDENTITY`
query all read every row of `deck_card`. Reproduced on a scratch deck: three
off-colour cards parked in `maybe` produced a false `COLOR_IDENTITY` error,
widened the identity pips BG -> BGUW, offered 12 off-identity combo picks and
jumped the detected bracket from 1 to 3. It stayed hidden because nothing put
cards in `maybe` -- until the Archidekt `[Maybeboard]` fix started doing exactly
that.

## Legality and copy limits are checked, on every deck

They were checked nowhere (until 2026-09-15), while three separate places said
otherwise: the builder's `BUILD_PREAMBLE`, the constructed shape block, and the
SPA's help text. The only related code was a copy count inside
`advisor.verify_draft` that never read the `legality` table and flagged
`Relentless Rats x30` as over the limit.

`decksmith/legality.py` is the one implementation, used by `audit` (as
`ILLEGAL_CARD` / `COPY_LIMIT`, both `error`, both `card_list`), by Brew's
`propose` check and by Ask's hand-off check (and by Build's `verify_draft` until
Build retired, 2026-11-05), so a pasted list and a proposed card are refused for
the same reasons. A previewed card is neither: `UNRELEASED_CARD` is a `warn`
with the release date. `banned`/`not_legal` are illegal; `restricted` is legal at one copy.
Copies sum across `SIZE_ZONES` **plus `side`** where the format has one -- a
playset spans main and sideboard. Both exemptions are read off the CARD, not a
name list: basic lands (`Basic` AND `Land` on the front of the type line -- the
corpus has `Omnipresent Impostor`, a `Basic Creature`, and a bare "Basic" match
would let a deck run thirty), and the 13 cards whose oracle text sets their own
limit ("any number of", Seven Dwarves' seven, Nazgûl's nine, Once More with
Feeling's one).

A format with **no** legality rows for any of the deck's cards emits nothing:
an empty table is a gap in the corpus, and flagging sixty cards illegal is a
confident wrong answer. Measured 2026-09-15: no deck in the live user file
holds a non-legal card, while the tournament field holds plenty -- 3,041
Standard and 744 Modern decks run something banned since they were played
(Stormchaser's Talent in 1,207, Phlage in 470). A list copied off the field
today is illegal today, which is the case this check exists for.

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
the model. Rules stay for what they are precise on, and feed bracket detection
directly; `annotate validate` checks the model against them on tutors. The model
itself is scored against the hand pass (below).

## Test the prompt before paying for the corpus

```sh
decksmith annotate eval                        # the pinned 301-card set, and what a run would cost
DECKSMITH_ANNOTATION_VERSION=<next free> decksmith annotate eval --run
decksmith annotate score [all|old|new]         # per-role P/R/F1 vs the hand baseline
```

Every run needs a version nobody has used. The default, 3, was taken by the
first eval, and `eval --run` does not check.

The set is **stratified, not convenient**: the 164 cards from the first imported
decks were all Boros and Orzhov, so scoring on those alone would say nothing
about ramp, mill, or counterspells. `evaluate.build_set()` takes examples of every
role, negatives (cards that correctly get NO roles), and the specific cards that
defeated the regex pass -- Justice Strike, Condemn, Stroke of Midnight,
Swords to Plowshares. Those are the cases the prompt has to earn. It pins its
draw to disk on first build, because the set is sampled from the baseline and
growing the baseline would otherwise change the population a score is taken
over; `score old` is the only number comparable to the first series.

**It measures agreement with the hand pass, not correctness.** Where they
disagree either could be wrong, so `evaluate.disagreements()` prints a review
queue rather than a verdict.

The corpus run of record scores micro-F1 **0.908** and exact match 79.9% against
the 5,843 hand-judged cards it overlaps (the first corpus run, v15: 0.904 /
79.2%). The pin has a resolution: 40 of 301 cards changed role set between two
runs of a near-identical prompt, so a difference under ~40 cards is unreadable
on it. Paired counts, not headline F1, decide whether a wording helped.

The harness itself is verified against synthetic runs with known answers: a
perfect run must score 1.0, a dropped role must cost recall and not precision,
an invented role the reverse, and negatives must be scored rather than ignored.
A metric that decides a paid run should not be taken on trust.

**Where the categories are soft.** `counterspell` once had 2 baseline examples;
the finished hand pass has 100. What remains is softness in the taxonomy, not
the sample: two independent annotators, decksmith and magic.db (2026-09-11),
agree 85% on `counterspell` and 16% on `stax`.
[`ANNOTATION_RULINGS.md`](ANNOTATION_RULINGS.md) records how the edges
were ruled.

## Annotation runs are versioned, and that is load-bearing

`card_predicate`'s primary key is `(oracle_id, predicate, role, version)`, and
writes are INSERT OR REPLACE that never delete. A second run at a used version
does not replace the first; it **unions** onto it, and a card keeps roles the new
run did not give it. A paid pass at version 2 would have silently corrupted the
hand baseline it is measured against.

| version | source | role |
|---|---|---|
| 1 | `rule:v1` | deterministic regex/DSL pass: tutors, extra turns, mass land denial, stax taxes |
| 2 | `llm:in-session` + `manual` | hand pass, the comparison baseline |
| 3+ | `llm:<model>` | API runs: evals on the pinned set, full corpus runs, targeted re-annotations |

Runs write at `DECKSMITH_ANNOTATION_VERSION`; `corpus --submit` refuses a version
that already holds cards.

Consumers call `annotate.active_version()`, and it is not `MAX(version)` either.
Evals also write at 3+, so the newest version is usually a 301-card eval that
would mask a complete run — that happened once, and budgets saw ~0% coverage
against a finished hand pass. It picks the version covering the most cards,
newest winning a tie, so a targeted re-annotation at a new version is measured
but never read. `decksmith corpus status` prints the active version.

## Annotation bookkeeping fails silently

**Absence of annotation is not annotation of absence.** A card correctly
classified as filling no role wrote zero rows, making it indistinguishable from
a card never seen -- so coverage silently undercounted and the baseline gate
never opened. Every processed card now gets an `_annotated` marker.

**Never match annotations back by list position.** A single card appearing in
two scopes shifted every entry after it and assigned roles to the wrong cards,
with no error. `annotate.next_batch()` carries `oracle_id` with each entry so a
batch written in one session loads correctly in another.

**Never filter a batch you match back by index.** `annotate.collect_batch` did
`[byid[o] for o in index[cid] if o in byid]`. The model answers by INDEX within
its request, so one missing oracle_id shifts every later index and assigns roles
to the wrong cards — silently. Missing entries are now `None` placeholders that
preserve length and order. This was live risk, not theory: re-ingesting the
corpus between submit and collect removes ids.

## Brackets are read from combos, and two pairs cannot be read at all

Commander Spellbook rates each combo (`BracketTagEnum`):
`R` Ruthless · `S` Spicy · `P` Powerful · `O` Oddball · `C` Core ·
`E` Exhibition · `B` Banned

That rating is the input that makes bracket detection work: a list can hold zero
Game Changers and still be pushed out of bracket 2 by an assembled Ruthless
two-card line.

**Colour identity is mandatory when suggesting combos.** Unfiltered, the
one-card-away query offered Worldgorger Dragon to a WB deck. Filtering to the
deck's identity cut results 35 -> 14 and 20 -> 7, and everything left is legal.
**So is format legality** — see *Legality and copy limits are checked*, below.

**Brackets 1 and 2 cannot be told apart from a decklist** -- not because their
rules are identical (that claim stood here until 2026-09-15 and the rule table
never agreed with it: `extra_turns` is `forbidden` at 1 and `discouraged` at 2,
and a `discouraged` rule does not raise detection). It is that everything else
separating them is declared intent. A clean list therefore reports "1-2", never
1 -- reporting 1 would overclaim. **One label, server-side**
(`audit.bracket_label`): detected 1 renders "1-2", anything else renders its
number, and comparisons use `effective = max(detected, 2)` so a pick at bracket
2 is not a "raise" over a deck reading 1-2. The deck header, the upgrade
warning, the ceiling select and the advisor all read that one label; four
spellings of the same number was the bug.

**Brackets 4 and 5 cannot be told apart either**, for the same reason: their
rules are identical and the detector never returns 5. Checked 2026-09-02 against
80 Archidekt decks that declare a bracket, it scores 69% exact and 92% within
one, reading slightly low. All 9 declared-5 decks detect as 4, though they
separate trivially on measured stats (median 16 Game Changers, 9 tutors, 5
combos). That signal is deliberately not wired in, because it would move the
ceiling the combo and upgrade planners read.

## Detection follows the effect too, not just the power tag

The ceiling read a combo's EFFECT while detection counted its TAG, so one deck
got two answers from one engine: deck 193 (Aggravated Assault + Neheb, tagged
`Spicy`, mana value 0 -- a cheap two-card infinite) **detected as bracket 3
while the upgrade page held that exact combo back as bracket 4.** Since
2026-09-15 detected = `max(rule table, highest bracket_floor among the combos
the deck has fully assembled)`, which is the same `combos.bracket_floor` the
ceiling uses. 193 now reads 4.

Only a floor **above 2** lifts detection: `bracket_floor` never returns less
than 2, so a harmless three-card line would otherwise push every clean list off
"1-2".

`combos.is_infinite` was audited against all 1,093 distinct
`combo_produces.feature` strings at the same time. The outcome markers
("win the game", "loses the game") matched 11 of them and classed **282 of
3,547 two-card combos as infinite**, which they are not: a one-shot kill is not
a loop. `INFINITE_MARKERS` is now `("infinite", "any number of times")`, so
Thassa's Oracle + Demonic Consultation floors at 3 rather than 4.

## Bracket ceilings follow the effect, not the power tag

Spellbook rates each combo's power (`Ruthless`/`Spicy`/`Exhibition`/...), but
WotC's rule bans **two-card infinite combos** at brackets 1-2 regardless of how
weak the loop is. Trusting the tag alone let an `Exhibition`-tagged infinite
pass a bracket-2 ceiling -- defeating the only thing that ceiling is for.
`combos.bracket_floor()` reads `produces` for infinity markers first, then the tag.

Effect on a real deck (2026-09-02): at no ceiling Orzhov had 7 affordable combo
completions; at bracket 3, six; at bracket 2, **zero** -- every one a two-card
infinite.

## Combo reliability depends on anchor zone

A combo anchored on the **commander** is always available from the command zone.
A combo anchored on a card in the **99** must be drawn -- in a singleton format
that is a fundamentally different probability. So they are not listed side by
side: `combos.one_away()` sorts commander-anchored lines first, then owned, then
popular, and `upgrade.plan()` scores them one impact point higher. The anchor is
read from the deck itself (a piece sitting in the `commander` zone), not from
Spellbook's `mustBeCommander`, which is ingested and unused. On a 60-card deck
the other anchor is labelled `maindeck`, not "the 99".

## Prescriptions must agree with each other

Two recommenders that contradict each other destroy trust in both. The mana
planner proposed cutting `Screams from Within` for a land while the combo
planner recommended three separate combos that use it.
`manafix.cut_candidates()` now withholds any card participating in a combo the
deck has or is one card from.

## Budget planning is a knapsack, not a ratio

Ranking upgrades by impact-per-dollar scored a $0.18 card at 33 and a $3.14
card that *wins the game* at 3.2, so a $25 budget bought five marginal cards and
skipped the win condition. Item counts are small, so `upgrade.plan()` solves an
exact 0/1 knapsack instead.

It is **two**-dimensional: dollars and deck slots. A 95-card Commander deck has
room for exactly five cards, and one-dimensional knapsack happily returned
eleven. When the deck is full, each add is paired with a cut from
`manafix.cut_candidates()`; when there are fewer cuts worth making than adds,
the shortfall is reported as `unpaired`, never dropped. The first version
asserted every add found a partner — true only while source counting
undercounted basics and fetchlands, so every deck had badly-castable spells to
spare. Once that was fixed, deck 192 had two spells under 75% castable against
five recommendations.

## Two axes, not one

**Bracket** measures power. **Salt** (`card.salt`, EDHREC's `edhrecSaltiness`,
0–4) measures social cost, and brackets do not see it: Stasis, the saltiest card
in the corpus, is no Game Changer, no combo piece and not mass land denial, so it
breaks no bracket rule at all. The audit therefore reads salt on its own axis —
`SALT_HIGH` fires when a Commander deck's nonland salt runs a quarter above the
player-deck median, and never in constructed, because salt describes a casual
Commander table. Builds take a bracket and a price; there is no salt ceiling yet.

## Commander abilities can be near-dead in their own deck

Diagnosis has to read the commander's ability against the actual card pool, not
just check colours. Worked example: Aurelia, Exemplar of Justice is a 2/5 with
Mentor, which triggers only on attacking creatures of *lesser* power -- power 0-1.
In its deck, 7 of 31 creatures qualify (23%), so Mentor is dead most turns, while
her second ability (+2/+0, trample/vigilance) is live on every creature. Counting
"creatures with power <= 2" would have scored this as fine; the threshold is
strictly less than the commander's own power. `coherence.mentor_reach()` measures
at printed power and again at the commander's self-pumped power; `MENTOR_REACH`
fires under 40% at printed power and prints both.

## Sideboard numbers are reported only where the sample carries them

One month of Modern (2026-08): 405 matches over 273 pairings. The largest single
archetype-vs-archetype pairing was **9 matches**, so `sideboard matchups` reports
the shortfall instead of a win rate -- roughly 100 per pairing is the bar, and
inventing precision below it is worse than saying nothing. More months have not
closed the gap; `decksmith sideboard matchups` prints where it stands.

What the sample does carry: field weights (3,119 classified decks that month),
per-archetype sideboard profiles, and within-archetype lift over the 1,856 decks
with recorded W/L. Profiles and lift below `MIN_DECKS = 25` report
`reliable: False`, and a card in fewer than `MIN_CARD_DECKS = 8` decks gets no
lift at all.

Lift holds archetype constant so the comparison does not just rediscover that
good archetypes win -- which is why `? Unknown` buckets carry a warning. They
are the decks that matched no definition, grouped by colour identity alone, so
holding one constant holds no strategy constant. `Dune Unknown` was 2.1% of the
field and sorted into the top 15; it is not an archetype.

## A single card is never reliable in constructed

Even a full playset of 4 in 60 is ~60% to appear by turn 6, so
`copies.copies_needed(turn, target=0.90)` returns None rather than clamping to 4
— which is why its default target is 0.60 (`copies.PRACTICAL_TARGET`), not the
0.90 the mana base uses. That is the defining fact of the format: you do not make
a CARD reliable, you make an EFFECT reliable with redundant cards that do the
same job -- which is why role annotation, not copy count, measures a constructed
deck's consistency. Nothing in production calls it yet; it is kept (2026-09-04)
because the maths is right and its tests encode the format rule.

## Card-name resolution has traps, and they cost real data

**MTGO publishes the front face.** Scryfall stores `Agadeem's Awakening // Agadeem,
the Undercrypt`; MTGO writes `Agadeem's Awakening`. Matching only the joined form
left **3,718 of 116,078 card rows unresolved in one month** of Modern. Some feeds
also use `Assault/Battery` with no spaces.

**Aliases can shadow real cards.** Adding front-face aliases in the same pass as
exact names let `Island` resolve to a reversible art-series card literally named
`Island // Island` (type line `Card // Card`) instead of the basic land -- decided
by whichever row the table happened to yield first. Exact names now claim their
key first; aliases only fill gaps; `Card // Card` rows never alias. **An alias
key claimed by more than one card is dropped entirely** (2026-09-15): `Fire` is
the front face of both `Fire // Ice` and `Start // Fire`, and nine keys are
ambiguous like that. A paste of `1 Fire` now comes back as an unresolved line,
which is the honest answer -- the old index handed it to whichever card sorted
first.

**MTGO renames what it cannot license.** Universes Beyond cards ship on MTGO in
digital-only sets under in-universe names: `om1`'s `Detect Intrusion` is
Scryfall's `Spider-Sense`. A third pass indexes English `printed_name`, which
recovered 34 cards and 4,360 maindeck slots. English only, because 2,358 of the
corpus's 2,626 printed names are foreign printings, and indexing them would
invent matches.

**Two playable cards can share an exact name.** 15 do, and four of those are a
real card shadowed by a Mystery Booster playtest card that is `not_legal`
everywhere: `Pick Your Poison`, `Red Herring`, `Fast // Furious`,
`Unquenchable Fury`. This was invisible until legality became a finding (S2),
at which point **332 tournament decks holding the playtest `Pick Your Poison`
would have read ILLEGAL_CARD**. The tie-break is the card with the most `legal`
rows in the `legality` table, lowest `oracle_id` to break a tie, so it is
deterministic; `metagame.reresolve()` repointed 333 rows / 616 slots on
2026-09-15, and now heals rows sitting on the WRONG playable card as well as
NULL ones.

**Non-playable rows carry real names, and they resolve.** A token prints under
its creature's name; admitting tokens pointed 2,881 maindeck slots across 761
decks at the wrong type line, mana value, legality and price. `_NOT_PLAYABLE`
excludes them, and it is a list that keeps being wrong: `front_card` joined
2026-09-06 (Jumpstart dividers; 65 slots, every one `Pym Particles`), and
`art_series`, `planar`, `scheme` and `vanguard` joined 2026-09-12, after the deck
editor offered `Sol Ring // Sol Ring` with an Add button — which `magnitude` had
already fixed locally. These rows never appear as unresolved lines. When a new
product layout lands, check the list and every module that resolves a name.

Names are stored raw in `meta_deck_card.card_name` because the index improves and
the data does not. `metagame.reresolve()` runs after every ingest, and the third
pass turned 4,360 dead slots into cards without re-fetching a tournament.

**There is one resolver, `decksmith/names.py`** (2026-09-15). Paste import,
ManaBox, the scanner and the metagame index each had their own, and each was a
different subset of the passes above -- the paste path was the weakest, so a
name a tournament deck resolved fine failed when a player pasted it. Measured
over 36,468 corpus strings, the shared resolver resolves **919 names the old
paste path could not** (back faces, `A/B`, MTGO printed names, `Nazgul` for
`Nazgûl`), resolves 12 to a different card (the shared exact names above), and
refuses 4 it used to guess at. Its cache is keyed on `db.corpus_epoch`.

## A cache keyed on a row count cannot see a row change

Every corpus-derived cache was keyed on a `COUNT(*)`. `metagame.reresolve()`
rewrites `oracle_id` in place and `archetypes.classify_all()` fills `archetype`,
and neither moves a count, so baselines went stale until the process restarted.
`db.corpus_epoch()` keys them on `PRAGMA data_version` plus a `stat` of the
corpus file and its WAL, and was ~1,600x cheaper than the counts it replaced
(9ms per 1,000 calls against 1,443ms per 100 counts, 2026-09-11).

Three details are load-bearing. It is per-schema, so it must read
`corpus.data_version` when the corpus is attached. It does not move for commits
on the same connection, which `db.touch_corpus()` covers. And **`data_version`
alone could not see the nightly ingest at all**: it moves only for commits
another connection makes *while this one is open*, and `web/app.py` opens a
connection per request, so every request read the same starting value forever.
Reproduced 2026-09-15 -- three commits from another process, and a connection
opened after each read `1` every time, while one held open across them went
1 -> 2. Every corpus cache in the running web process was therefore pinned to
whatever the corpus held at container start, and a deploy is what "fixed" it
each night. The `stat` is what moves, because a commit writes the WAL.
