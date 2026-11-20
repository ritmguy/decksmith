# Mechanics

A role says what a card is *for*: ramp, removal, card advantage. It cannot say
that Emry, Lurker of the Loch belongs in an artifact deck, because she is a
Merfolk Wizard and the word "artifact" on her is in a keyword and in the target
of a graveyard ability. It cannot say Consider beats Ponder in a graveyard
deck, where EDHREC ranks them 383 and 142. Mechanics stores what each card
**wants**, **gives** and is **hostile** to, and reads a deck's themes off its
own cards with no declared archetype. The rule: **a theme is a claim, and a
claim needs a population.**

Last verified against the code: 2026-11-20 (draw-matters, format-aware
obtainability and our own reading pass were added for Brew on 2026-10-08,
`plans/brew.md` D17, D18, D29; "as a sorcery" stopped being a want on
2026-10-13). On the deck page since 2026-09-18 ("What this deck is doing",
under the stat strip), for every format with a population.

## The input: `magic.db`'s JSON readings, not its flat index

Same file as [magnitude](magnitude.md), read a second way. `card_reading_current`
(a view over `card_reading`) holds a structured reading of 34,032 cards: abilities, each with a trigger, a
cost, and effects carrying action, owner, object and filters, zones, amount,
conditions and token.

The flat `ability_index` that magnitude reads drops what this needs. It holds
**81 keyword rows against 15,177 keyword abilities in the JSON**, and never
carries a `CHOOSE_TARGETS` effect, which is where a type filter usually lives.
Emry's index rows are a self-mill and a play-from-elsewhere with no artifact on
either. It is also truncated: runs b031–b033, about 2,400 cards with real
effects, were read and never flattened.

**The file is a frozen snapshot.** Its author has moved on from the pipeline
that made it (a regex parser plus Sonnet). So nothing downstream depends on its
schema: `mechanics.read` is the only function that knows the JSON, and
everything else reads `card_mechanic`, which decksmith owns. A new file shape
means rewriting `read`. Cards the file never saw are read by decksmith's own
pass, which writes the same facts under its own `source` (see *Our own
reading pass*).

## A fact

`card_mechanic (oracle_id, side, subject, how, broad, shared, agreed, source)`,
from `sql/011_mechanic.sql`, `012_mechanic_shared.sql` and `013_mechanic_agreed.sql`.

| side | meaning | `how` |
|---|---|---|
| `wants` | better the more of `subject` YOU have | `trigger` `scales` `condition` `cost` `recursion` `tutor` `supports` `keyword` |
| `gives` | supplies `subject` to you | `makes` (a token) · `fills` (a zone) · `produces` (an event) · `keyword` |
| `hostile` | acts against `subject` across the table | `answers` (theirs) · `sweeps` (symmetric, yours too) |
| `_read` | marker: the source read this card | — |

`how` is named from **where the word sits** in the parse (under `.cost`, under
`.amount`, on a graveyard-origin effect), which is why the reader needs to know
very little of the schema.

**Subjects** are open for types and closed for mechanics.
- *Types:* any card type, supertype or subtype. `creature`, `land` and the land
  subtypes are not subjects, because nearly every card names one. Creature
  subtypes come from the corpus (a capitalised word of three letters or more on
  at least three creature cards) and are matched **capitalised**, as oracle
  text prints them; lower-case, "human" and "will" read out of plain sentences.
- *Mechanics:* twelve. `graveyard`, `death`, `sacrifice`, `lifegain`,
  `landfall`, `spellcast`, since 2026-09-18 the five Chris chose: `tokens`,
  `counters` (+1/+1), `etb` (blink), `discard`, `attack`, and since 2026-10-08
  `draw`, for Brew (D17). Each was checked against the 1,004 corpus Commander
  decks and put the expected commanders on top with no labels: Atraxa,
  Praetors' Voice takes four of the top seven for counters, Brago tops blink,
  Anje Falkenrath discard, Najeela and Edward Kenway attack, Neyali and Adrix
  and Nev tokens; for draw, Morska, Undersea Sleuth, Gavi, Nest Warden (twice),
  The Watcher in the Water, The Astonishing Ant-Man, Ms. Bumbleflower (the
  "second card each turn" precon, five decks), Queza and Niv-Mizzet, Parun.
  **Energy** is **not mapped**: every mapping needs a hand-checked anchor card
  first (`tests/test_mechanics.py::test_anchor`, one `wants` and one `gives`
  each).

  How the five are read: `tokens` from the word "token" where a type word
  would sit (Intangible Virtue's filter is that one word), from "+X/+X where X
  is the number of creatures you control", from Convoke, and `gives` from a
  token with a power (a body, not a Treasure). `counters` from the phrase
  "+1/+1 counter" and from the counter's kind on the effect (`keyword:
  "+1/+1"`), so Meren's experience counter is not one; Proliferate gives and
  wants. `etb`: a blink effect WANTS it (your permanent to exile and straight
  back, the Living Death shape from the battlefield; or "triggers an additional
  time"), and a non-land permanent with its own enter trigger GIVES it.
  `discard` from the trigger, from "you cycle or discard" in the clause (the
  source files Archfiend of Ifnir under `other`) and Madness; an opponent's
  discard is Megrim and is skipped. `attack` from attack and combat-damage
  triggers, the card's own included (Aurelia's is `object_controller=self`).

  How `draw` is read. It has `tokens`' breadth problem, worse: 1,309
  triggered abilities, 743 spells and 702 activated abilities in the file
  draw you a card, and read as supply, Ponder and every enter-the-battlefield
  cantrip would make every deck a draw deck. So `gives` is only **extra or
  repeated** draws: two or more cards at once (Divination, Mulldrifter, a
  wheel, "draw X"), or a draw on an ability that fires again and again
  (`_repeats`: an activated ability that does not sacrifice or discard the
  card itself, or a trigger other than the card's own enters/dies/leaves, a
  Saga chapter or "when you cast this spell" -- Rhystic Study, Phyrexian
  Arena, Sensei's Divining Top). A single draw that happens once supplies
  nothing; Ponder, Opt and Mind Stone stay empty. This is the cut that lets
  The Theorist, Jace Beleren count: he draws at the beginning of each
  *opponent's* draw step, a second card on their turn for every "whenever you
  draw your second card each turn" payoff. `wants` is YOUR draws: the `draw`
  trigger (97 "whenever you draw" abilities), read **before** the `theirs`
  gate, because The Watcher in the Water's "whenever you draw a card during an
  opponent's turn" names an opponent; "whenever a player draws" counts when it
  pays you (Krang, The Council of Four) and not when it punishes the drawer
  (Spiteful Visions). Also `scales` and `condition` on "cards you've drawn
  this turn" (Kydele, Gwaihir), and a doubler (Alhammarret's Archive's "draw
  two cards instead") both gives and wants, Proliferate's shape. An
  OPPONENT's draws (Sheoldred's second ability, Orcish Bowmasters, Nekusar's
  payoff) are skipped as Megrim is for discard: punishing their draws is a
  different deck.

  Over the corpus decks draw payoffs sit at median / 90th percentile /
  maximum 0 / 1 / 10, so the theme bar is `MIN_WANTS` (3) and 28 of 1,004
  decks pass. Supply is 8 / 11 (75th) / 33, so `heavy` needs 11. None of
  Chris's seven decks has a draw payoff; deck 196 has 13 extra-draw cards and
  reads `heavy`, which is what lets `fit` score a Psychosis Crawler there.

**`broad`** marks a reference that lists two or more *generic* types ("artifact
or creature" on Deadly Dispute). Broad wants never count toward a theme and are
a weak fit. "Artifact creature" is a compound, not a list. "Instant or sorcery"
is one idea. "Aura, Equipment, or Vehicle" (Sram) is a list of subtypes and is
narrow.

**`shared`** marks a want that offers alternatives: "Aura, Equipment, or
Vehicle", "instant or sorcery", `historic`. It counts toward a subject only in a
deck that runs at least `MIN_WANTS` of that subject. Without it deck 193, an
Equipment deck with 14 Equipment and one Aura, read as "built around Auras" on
five payoffs of which four say "Aura or Equipment". The source lists subtypes
as a JSON array (`"subtype": ["Aura","Equipment"]`); `_strings` joins such an
array into one reference, or each item reads as exclusive.

**`is` is not stored.** What a card is comes from `card.types`/`subtypes` at
read time.

Live, 2026-09-18: 33,999 cards read, 28,701 facts on 16,327 cards, 257
subjects. Draw adds 2,511 rows on the next import (measured in memory
2026-10-08, nothing written): 2,377 cards give it, 132 want it. For artifacts: **796 non-artifact cards want them, 327 more only in a
list, 562 are only hostile.** `decksmith corpus status` prints the live count.

## The import

`decksmith ingest mechanics` (also part of `ingest all`), or
`decksmith mechanics import`, which since 2026-10-13 logs to `ingest_log`
exactly as the ingest does: a re-import moves every theme a finding reads, and
findings are stale when checked before the last ingest. About 11 seconds. Names
resolve once through `magnitude.name_index`, so tokens and ambiguous names are
dropped, not guessed. Idempotent, and it replaces **only its own rows**
(`source LIKE 'magic.db:%'`). A missing file returns `{"missing": 1}` and
leaves the table alone.

**One card, one reader.** The primary key is `(oracle_id, side, subject,
how)`, with no `source`, so two readings of one card would replace each other
where they collide and sit side by side where they do not: half of each, on
one card. The import therefore skips a card our own pass has read
(`kept_ours` in its result), and our pass never writes a card magic.db read.
Neither deletes the other's rows. To hand a card back to the file, delete its
`whetstone:` rows and import again.

**Draw went live on 2026-10-08,** when the import ran after deploy: 2,377
cards give draw and 134 want it. The table always holds what the last import
wrote, so a change to `read` needs an import before anyone sees it.

**"As a sorcery" is not a want** (2026-10-13, `plans/mechanics-timing.md`).
`read()` had turned a timing restriction ("activate only as a sorcery") into
`wants sorcery`; a condition after "only if" is still read. 483 false wants
went (Drix Interlacer's among them), `magic.db:` rows 80,162 → 79,678 on the
re-import, and Commander's spellcast theme bar went 9 → 8.

## Reading a deck

`mechanics.deck_profile(conn, deck_id, src="")` returns one row per subject with
`wants`, `supply` (cards that are it, make it or fill it), their percentile in
the population, the cards, and three judgements made in one place so the CLI,
`fit` and any page agree:

| flag | bar |
|---|---|
| `theme` | cards that want it ≥ `MIN_WANTS` (3) **and** ≥ the population's 90th percentile |
| `heavy` | supply ≥ `MIN_SUPPLY` (8) **and** ≥ the 75th percentile |
| `underfed` | a theme with fewer enablers than the 25th percentile of **decks that share the theme**, when at least `MIN_THEME_DECKS` (20) do |

`underfed` is never judged against the whole population: the median Commander
deck has one way to kill its own creatures, so against it deck 192's 8 death
payoffs on 2 sacrifice outlets read as comfortably fed.

Instants, sorceries and spell-cast triggers fold into one subject when a deck
is read (`_CANON`). Kept apart they were the three commonest themes in the
corpus (131, 129 and 119 decks), and largely the same decks. The table keeps
the literal facts. With this, a corpus deck shows a median of 1 theme, 3 at the
90th percentile, and 247 of 1,004 show none.

The bar is per subject because the subjects differ. Cards that want it, at the
median / 90th percentile / maximum of the corpus decks: graveyard 4 / 12 / 49,
artifact 0 / 6 / 34, death 0 / 3 / 14, lifegain 0 / 0 / 11. Four graveyard
cards is every deck; four lifegain payoffs is a lifegain deck.

The gate compares **counts, not ranks**. Deck 196 runs 12 graveyard cards
against a 90th percentile of 12; as a rank (share of decks strictly below) that
is 89%.

A sacrifice outlet counts toward graveyard supply (`_ALSO_SUPPLIES`): without
it deck 196 read "12 want the graveyard, 2 fill it" while running 14 ways to
put a creature there.

**The population follows the format** (`_source`). Commander and Brawl read the
Commander decks, precons plus the 814 Archidekt (1,004 when the bars here were
measured on 2026-09-18; 1,012 since the 2026-11-01 precon refresh), counting
distinct cards. A constructed format reads **its own tournament field, the
whole of it, by copies** (maindeck, resolved names): Modern 14,854 decks and
Standard 6,365 when measured; 19,167 and 8,636 on 2026-11-20, and Historic 109.
The whole field and not the deck's archetype, which is the opposite of what the
stat strip does and is deliberate: a theme is what makes a deck unusual, and
against 418 Boros Energy decks a Boros Energy deck is unusual in nothing.
`underfed` is where like is compared with like.

By copies the floors move: a theme needs 8 copies of payoffs and `heavy` 12 of
supply (`_floors`), because three copies is one short of a single playset.

**`reliable: False`** when there is no population: a format with no ingested
field (under `MIN_POPULATION`, 10 decks), or a corpus without the table. Then
rows are counts and nothing is claimed.

An empty list says what was looked for (`themes()["reads"]`). Deck 194 is Boros
Energy and shows no theme because energy is not mapped, not because it has no
plan, and "no theme" with no list beside it would read as a verdict.

`mechanics.fit(conn, deck_id, oracle_ids)` scores candidates against the
profile. A small integer with stated reasons, in `upgrade.py`'s posture:

| list | meaning | points |
|---|---|---|
| `feeds` | gives (or is) what a theme wants | 2 |
| `fed_by` | wants what the deck is heavy in | 2, or 1 if broad |
| `shares` | wants what a theme wants | 1 |
| `against` | sweeps what the deck is built on | −2 |

One award per subject, not per fact. On deck 196: Consider 2, Stitcher's
Supplier 2, Blood Artist 2 (fed by 14 death sources), Ponder 0, Rest in Peace −2.

CLI: `decksmith mechanics <deck_id>` and
`decksmith mechanics fit <deck_id> "<card>"...`.

## On the deck page

`mechanics.themes(conn, deck_id)` shapes the profile for a page: themes only
(a `heavy` subject with no payoffs is `fit`'s business, not a reader's), each
with `label` ("the graveyard", "Auras", "Angels"), `payoff_words` and `counted`
(what the two numbers count: "payoffs" and "enablers" by default; for blink
"blink effects" and "cards with enter effects", because the engine files a
blink spell under `wants` and a player calls it the enabler; `counted` is null
for attacking, where "0 extra combats" read as a fault), both counts, `more_than`, `underfed`
with `typical_enablers`, the card names, and `unread`. Labels are made in the
engine so the page, the CLI and the advisor say the same words.

It rides in the deck bundle (`web/app.py` `_deck_bundle`, key `themes`), so an
edit returns fresh themes with everything else. `Themes.svelte` draws it above
the tabs: one `<details>` row per theme, lists capped at 14 names, and by
copies a name carries them ("Ocelot Pride ×4") so the list adds up to the count. It draws
nothing when `reliable` is false. About 25ms per deck; the populations (cold:
Commander 1.2s, Standard 1.4s, Modern 3.9s in the container) are warmed at
startup with the baselines, on a background thread since 2026-10-08 (the
warm-up had reached 28.8s; `web/app.py` `_warm_baselines`). Guide: "What this deck is doing" in
`docs/guide/03-reading-a-deck.md`, linked by id and guarded by
`tests/test_help_links.py`.

**Warnings came last, behind a second opinion** (Chris's decision 6,
2026-09-18). A theme row says "1 card here sweeps it" and, opened, "Austere
Command can sweep your own artifacts along with everyone else's" — *can*,
because the card is modal. Only where `agreed = 1`; see the next section.

## The second annotator: Forge

A warning rests on one card's parse, and symmetric effects are where
magic.db's parse is weakest: the first live run told deck 196 that Living
Death, its finisher, "sweeps your graveyard". `forge_card` holds Forge's card
scripts, which a rules engine executes, so who an effect touches is formal:

| script | meaning |
|---|---|
| `DestroyAll \| ValidCards$ Artifact` | everyone's (Austere Command) |
| `Destroy \| ValidTgts$ Artifact.YouDontCtrl` | theirs only (Vandalblast) |
| `ChangeZoneAll \| Origin$ Graveyard \| Destination$ Exile` | every graveyard (Rest in Peace) |
| the same with `ValidTgts$ Player` | target player's, you choose (Bojuka Bog) |
| ...plus `Origin$ Exile \| Destination$ Battlefield` | a round trip, not a sweep (Living Death, Scrap Mastery) |

`mechanics.forge_sweeps` reads exactly that and nothing else. `import_from`
sets `agreed` on every `hostile`/`sweeps` row: 1 where Forge also says
everyone's, 0 where Forge has a script and says otherwise, NULL where it has
none. **An unagreed sweep is not read as one**, anywhere: not by the profile,
the page, or `fit`'s `against`.

Live, 2026-09-18: 331 sweeps, **147 agreed, 162 ours alone, 22 unchecked**.
Ours-alone is Plaguecrafter's edict, Stony Silence, Collector Ouphe — not
sweeps. Agreed is Austere Command, Farewell, Bane of Progress, Nevinyrral's
Disk, Rest in Peace. A warning fires on **28 of 1,004 corpus decks**, every one
recognisable, and on none of Chris's seven.

`decksmith mechanics crosscheck` prints the queue per subject with the most
played card on each side of a disagreement. A review queue, not a verdict, in
`magnitude.disagreements`' posture. The same round-trip rule was applied to OUR
reading too, which is what took Scrap Mastery off the artifact sweepers.

Forge is GPL-3. Its scripts are read from a file decksmith never
redistributes, and nothing of them is stored but a 0/1.

## Suggesting cards

`mechanics.suggest(conn, deck_id, max_price=None)` names cards; `fit` only
scores one somebody named. Chris chose "from every card" on 2026-09-18, with
the note *"with the corpus knowing the cards that are more likely to be in play
and/or available to obtain. Budget is less a factor."* So:

- **Fit decides whether**, per theme: `enablers` give what the theme wants (a
  sacrifice outlet's `death` fact also feeds the graveyard), `payoffs` want it.
  Broad and shared wants never qualify a card. Cards that merely ARE the type
  are not offered: every artifact fits an artifact deck, and the 8 most played
  are Sol Ring and seven mana rocks.
- **Play decides the order.** Commander: EDHREC rank. A constructed format: how
  many tournament decks of **the deck's own archetype** run the card, then the
  format. Ordered by the format alone, Boros Energy (deck 194) was offered
  Urza's Saga and Ulamog; by archetype it gets Fable of the Mirror-Breaker (84
  Boros Energy decks), Phelia, Aurelia the Law Above. Where the archetype runs
  three or more candidates, only those are offered.
- **Obtainable** means legal in the format, inside the colour identity, not in
  the deck, and obtainable *there* (`mechanics.obtainable(fmt)`). In a paper
  format that is a USD price on some printing (so no Alchemy or Arena-only
  cards), exactly as before. In an Arena format (`ARENA_FORMATS`: Historic,
  and Brawl, which Scryfall lists as Arena Brawl) it is legality alone: 922
  Historic-legal cards have no USD price, 216 of them `A-` rebalances, and on
  Arena every one of them is craftable. A budget is a ceiling, never the
  sort.
- A list under `MIN_SUGGEST` (5) candidates is dropped ("legendary cards,
  enablers: Living Laser"). An `underfed` theme lists its enablers first.
- The field's play counts are gathered in `population`'s own pass (`_running`);
  asked for separately they cost 3s on the first Upgrades tab of the day. Warm,
  a deck takes 190-390ms.

`findings.fit_lists` shapes it as `card_list` blocks with a stated reason per
card ("a sacrifice outlet", "brings cards back from your graveyard", "in 84
Boros Energy decks"), and `/api/deck/<id>/upgrade` returns them as `fits`,
drawn UNDER the picks: a colour the deck cannot cast its spells without
outranks a ninth death trigger. Guide: "Cards that fit what the deck is doing"
in `docs/guide/05-upgrades.md`.

Deck 196 is offered Phyrexian Altar, Entomb, Buried Alive, Blood Artist,
Pitiless Plunderer, Zulaport Cutthroat. A channel land is not an enabler
(Boseiju discards itself and topped the first list).

## Our own reading pass

`magic.db` stops at 2026-09-11, so nothing after it has a fact. On
2026-10-08 that was **549 playable cards with no reading at all**: 284
printed after the snapshot (Reality Fracture 266, its Commander decks 18, The
Theorist among them) and 265 older ones the file never covered (The Hobbit
180 and its Commander decks 21, ~45 Alchemy and `A-` cards, meld halves).
`decksmith/mechanics_read.py` reads them (D18).

- **The model reads oracle text and answers in this table's vocabulary**:
  side, subject, how, broad, shared. Faces are filled in by
  `annotate.fetch_cards`, so a double-faced card is not sent blind. Model
  `claude-opus-5` (`annotate.MODEL`), Batches at 50%, strict JSON through
  `output_config`. Effort `medium` (`DECKSMITH_MECHANICS_EFFORT`), one notch
  above annotate's roles, because reading *whose* permanents an effect
  touches is the hard part here; calibration is where to settle it.
- **Validated, not trusted.** An unknown subject, a `how` that is not its
  side's, or an index outside the request is **dropped and counted**, never
  stored. `side` is a schema enum (the model must never write `_read`);
  `subject` and `how` are free strings on purpose, so a gap in the vocabulary
  ("energy") shows up as a count instead of being forced onto the nearest
  legal word. Every one of the 262 live subjects is inside the vocabulary
  the validator accepts (a test keeps it so).
- **Rows** carry `source = 'whetstone:<model>'` and a `_read` marker per card,
  so the deck page's `unread` and Brew's `read: false` treat them exactly as
  magic.db's. A `sweeps` fact from this pass has `agreed` NULL (Forge's
  scripts stop at the same snapshot) and so is never read as a sweep:
  conservative on purpose, as for every unconfirmed sweep.
- **Calibration** reads a seeded sample of cards magic.db DID read (200
  random, topped up to 12 per mechanic: 223 cards) and reports agreement per
  side and per subject: `recall` (the share of magic.db's facts we also
  found), `precision` (the share of ours magic.db also has), and whether the
  `how` matches among the pairs that agree, with a review queue of
  disagreements per mechanic. magic.db is the reading every mapping was
  checked against, not ground truth. **There is no pass mark in code: Chris
  decides.** Calibration facts are never imported; they live in
  `mechanics-calibration-<batch>.json`.
- **D29's lesson.** The request-to-card mapping goes under `scryfall.RAW_DIR`
  (`DECKSMITH_RAW`, `/data/raw` in the container), and is written **before**
  the batch is created: an unwritable directory fails with nothing spent.
  annotate's `_index_path` now uses the same directory.
- `collect` writes a results file and nothing else; `import` writes it into
  the table, per card idempotent. A second `run --submit` is refused while a
  run is submitted and not imported, since its cards are not marked read
  until then and would be paid for twice.

```sh
.venv/bin/python scripts/mechanics_read.py estimate            # nothing sent
.venv/bin/python scripts/mechanics_read.py calibrate --submit
.venv/bin/python scripts/mechanics_read.py collect <batch_id>  # prints the report
.venv/bin/python scripts/mechanics_read.py run --submit
.venv/bin/python scripts/mechanics_read.py collect <batch_id>
.venv/bin/python scripts/mechanics_read.py import              # every collected run
```

Estimated 2026-10-08, read-only against the live corpus: **calibration 223
cards, 12 requests, ~$0.79; the real pass 549 cards, 28 requests, ~$1.94**.
The output side is an assumption (250 tokens a card, thinking included,
about four times what the FRA role batch implies for roles at effort low);
`collect` prints the real usage, so the calibration batch measures it before
the real pass is sent. Nothing had been submitted when this was written; the
first live run is below.

### First live run (2026-10-08)

- **Calibration:** 223 cards, **$0.60** (163 output tokens per card against
  the 250 assumed). Identical (side, subject) sets on 67% of cards. By side:
  wants recall .81 / precision .80, gives .92/.80, hostile .82/1.00. Weakest:
  spellcast (R .58), sorcery (.53), instant (.73), graveyard (.70).
  **Reading the disagreements, they split both ways.** "Ours only" is often
  right where magic.db missed it: prowess (Riptide Gearhulk), delirium
  (Moldgraf Scavenger), threshold (Far Wanderings), lifelink givers. "magic.db
  only" includes magic.db's own false positives: "when you cast THIS spell"
  self-triggers (Genesis Storm, Temporal Extortion). Our pass also has real
  misses: Baron Helmut Zemo (casting black spells), Red XIII (returns Auras
  and Equipment). Chris judged it good enough to run.
- **Real pass:** 531 cards (284 printed after 2026-09-11, FRA 266 and FRC 18;
  247 older cards magic.db never read), 1,209 facts kept, 16 dropped as
  out-of-vocabulary subjects (token-only creature types like saproling), 0
  failed, **$1.71**. Imported as 1,740 `whetstone:claude-opus-5` rows. All
  285 FRA cards are read.
- The card retirement (sql/015) ran first, so none of the 216 reverted `A-`
  rebalances was paid for.

## Limits and known gaps

- **Symmetric effects read as hostile.** Living Death and Scrap Mastery did,
  until an exile that ends on the battlefield was recognised as a way-station.
  Expect more of this family — which is why a `sweeps` fact is believed only
  where Forge agrees.
- **Static symmetric hate is never confirmed.** Stony Silence does hurt your own
  artifacts, and Forge scripts it as a static ability, not a `DestroyAll`, so
  it stays unagreed and unwarned. Conservative on purpose.
- **A graveyard want does not know which cards it needs.** Emry wants
  *artifacts* in the graveyard and still reads as fed by Meren's.
- **The source cuts lists at the first comma.** Sram's own clause reads
  "Whenever you cast an Aura". `_trigger_clause` repairs it from the ability
  text; other truncated lists may remain.
- **`trigger.object` is often empty.** Beast Whisperer and Guttersnipe both read
  `cast_spell, object=None`, so `spellcast` is told from a creature-cast trigger
  by the sentence.
- **12% of the source's triggers are `other`** (scry, becomes tapped, counters
  placed). Engines on those events are invisible.
- **The input stops at 2026-09-11.** Later cards are unread, never "no facts",
  until our own reading pass is run and imported. It has run once (2026-10-08)
  and nothing schedules it: on 2026-11-20, **563 legal cards had no reading**,
  294 of them from the set released 2026-11-13 (`trk`) and 172 from its
  Commander decks (`trc`).
- **Draw: what is not read.** An opponent's draws (Nekusar's payoff,
  Sheoldred's second ability, Orcish Bowmasters): a different deck, not
  mapped. Draw hate (Narset, Spirit of the Labyrinth) is not a `hostile` fact.
  A Clue is a draw deferred and is not counted (Tireless Tracker reads as
  `clue` supply, not `draw`). Ian Malcolm's "a player draws" rewards the
  drawer through an `EXILE` effect and is missed.
- Forge is the second annotator for `sweeps` ONLY. A rough reading of its
  scripts agrees with ours on about 70% of artifact-carers; extending the
  cross-check to `wants` and `gives` is not built.

## Code and tests

| file | what |
|---|---|
| `decksmith/mechanics.py` | vocabulary, `read` (the adapter), `import_from`, `population`, `deck_profile`, `fit`, `suggest`, `obtainable` |
| `decksmith/mechanics_read.py` | our own reading pass: prompt, validation, Batches submit/collect, import, calibration |
| `scripts/mechanics_read.py` | its command line: `estimate`, `calibrate`, `run`, `collect`, `import` |
| `sql/011_mechanic.sql` | the table |
| `decksmith/cli.py` | `ingest mechanics`, `_mechanics`, the `corpus status` row |
| `tests/test_mechanics.py` | synthetic readings; the real-file anchors skip without `magic.db` |
| `tests/test_mechanics_read.py` | the reading pass on fake API responses: validation, D29, one card one reader, calibration |
| `web/app.py`, `webapp/src/components/Themes.svelte`, `webapp/src/lib/types.ts` | the bundle key, the section, its type |

Build record: `plans/mechanic-fit.md`; findings that led here:
`plans/magic-db-second-pass.md` (both local, untracked).
