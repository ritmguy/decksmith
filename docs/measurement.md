# How Whetstone measures a deck

Whetstone (engine `decksmith`) never grades a deck against a rule of thumb. It places the
deck inside a real population **from its own format** and reports where it sits: WotC
precons and player decks for Commander, ingested tournament decks for constructed. The
engine measures; the advisor model only explains what was measured. Where there is no
population, or it is too small to carry a number, the engine says so (`n: 0`,
`reliable: False`, `usable: False`), because a confident wrong number is worse.

Last verified against the code: 2026-11-20

## Formats

`decksmith/formats.py` holds format rules as data, so a new format is a row, not a branch.

| key | deck | copies | sideboard | commander | `population` |
|---|---|---|---|---|---|
| `commander`, `brawl` | exactly 100 | 1 | — | yes | `PRECON` |
| `modern`, `standard`, `historic`, `pioneer`, `legacy`, `vintage`, `pauper` | at least 60 | 4 | 15 | no | `FIELD` |

`population` lives in the row because three call sites had re-derived it from
`has_commander`, right only by coincidence. `PRECON` means the Commander populations below,
which Brawl shares on purpose (D15). `FIELD` means that format's ingested tournament decks;
for Historic (a row since 2026-10-08) that is magic.gg's WotC-labelled event lists, not MTGO's.

**Measured.** `GET /api/formats` lists every format with
`measured = audit.baselines(conn, key)["n"] >= MIN_POPULATION` (30), its label and `n`.
Import and Brew read it instead of hardcoding lists, after a Standard player
picked "Modern" and was confidently measured against the Modern field. A constructed format
is measured once its field is ingested (`decksmith corpus status`; Modern and Standard as of
2026-11-20; Historic's 109 decks clear `MIN_POPULATION`, but no archetype of them clears
`MIN_FIELD_N`). An unmeasured deck keeps legality and size checks, plus one `NO_BASELINE` finding.

**Lookup fails closed.** `formats.get()` raises `ValueError` on an unknown name; its old
Commander fallback could only ever audit a 60-card deck against 190 precons, and the
boundaries validate (`edit.create_deck`; `POST /api/brew` → 400, as `/api/build` did until
Build retired 2026-11-05). `formats.SIZE_ZONES = ("main",
"commander")` is the deck, and `formats.slots()` alone counts empty slots: on 2026-09-04 the
combo planner counted every zone against a hardcoded 100 and found 25 in a full 60+15 deck.

## Populations

| statistic | Commander and Brawl | constructed |
|---|---|---|
| lands, ramp, mana sources | the WotC precons (`corpus.deck`, source `mtgjson_precon`; 198 since 2026-11-01) | the deck's **archetype** at n ≥ 30, else format-wide |
| avg cost, tutors, game changers | 814 Archidekt player decks (source `archidekt`) | the same |
| salt | 814 Archidekt player decks | — : no salt cell outside Commander |
| role bands | the 812 fully annotated player decks; then precons, then heuristics | the field, **per archetype** |
| sideboard | — | none: described, never judged |

**Why Commander is mixed** (`audit.PRECON_STATS`, `PLAYER_STATS`). Re-measured 2026-09-15
under the annotated ramp role, player decks sit within 2 lands, 2 ramp and 0 sources of the
precon medians (precon 38/13/51, player 36/15/51), but run a cheaper curve (3.09 against
3.69), more salt (27.3 against 20.3) and a tutor where precons run none. Precons, a product line built to a price, are a good proxy for mana (which drives
`MANA_SOURCES_LOW`, the most-fired finding) and a poor one for the rest. The player sample
is frozen (`data/raw/archidekt/`): a re-fetch would sample another week and move every band.
Rejected (HANDOFF "Explicitly NOT recommended"): a player-deck ingest for mana (buys nothing);
cEDH as baseline (bracket 5 would call every pod deck twenty sources short); Moxfield (no API).

**The field** (`audit._field_baselines`) is maindeck only, over lists of at least 55
maindeck cards so a truncated import cannot drag a median down. It is MTGO 5-0 leagues and
challenge top finishers, so it leans toward winning decks. There is no Commander field, no
viable Arena metagame source (checked twice) and no Bo1 data anywhere.

**Tenancy.** A member's file is `main` and the corpus is ATTACHed as `corpus`, and both have
`deck` and `deck_card`. Population queries must say `corpus.deck`: a bare `deck` reads the
member's decks and the bands quietly vanish (`tests/test_tenancy.py` guards it).

**The word under each number.** A cell's `who` is `field` for FIELD formats, else `player`
or `precon` read off per-stat `labels`, so with no player sample the word falls back with the
number. `baseline.label` names the mix once; each finding prints `audit._population(b, stat)`
(a test forbids the mixed label). A literal "precon" once sat on every Modern deck for months.

## The stat strip and verdicts

`_deck_bundle` (`web/app.py`) rebuilds the strip every page load from `audit.deck_stats` and
`audit.baselines`, as cells of `{key, label, value, base, who, low, high, verdict}`.

| cell | what is counted (main + commander) |
|---|---|
| lands | `cards.land_sql` |
| ramp | nonland cards carrying the annotated `ramp` role (`audit.ramp_sql`, one count since 2026-09-15); a card with no annotation at all falls back to the text rule `RAMP_SQL` |
| mana sources | lands + ramp |
| avg cost / salt | mean mana value / summed EDHREC saltiness, nonland cards only |
| tutors | copies carrying `tutor_broad` or `tutor_typed` |
| combos | assembled combos legal in the format. No population, so no base and no verdict |

Both sides exclude lands from avg cost and salt ([design notes: "Commander baselines"](design-notes.md#commander-baselines-the-precons-for-mana-the-players-for-the-rest)). On 2026-09-04
deck 194 read avg 2.09 / salt 35.25 with its sideboard counted and 1.83 / 25.0 without.

**Each population keeps its own band rule** (D14, `audit._stat_bands`). Commander is p20–p80
(`role_budget.BAND_LO/HI`). The field is p10–p90 (`FIELD_BAND_LO/HI`) padded by
`FIELD_BAND_PAD = 1` card, on `COUNT_STATS` only (lands, ramp, sources, tutors, game
changers), which round to whole cards. Avg cost (2dp) and salt (1dp) are unpadded and match
their printed precision, so a reader can check the word against the band. A band always
comes from the same population as the median beside it.

**The verdict** is `audit.stat_verdict(value, low, high)`: `below`, `typical` or `above`,
inclusive at both edges, `None` without a band. Server-side, never a model (D8): "typical" is
a position in a population, and a model would be non-deterministic, vanish with no LLM
configured, and cost a call per page load. The page prints the word plus ▲/▼ and names the
population once as visible text. **No meter** (D1): too tall per cell on a phone, which has no
hover for a `title` either. The **sideboard line** describes, never judges (D11).

**Strip and findings share ONE judgement: the band** (2026-09-15). They used to disagree by
construction -- the strip compared with the band, findings with the median -- so a deck could
read `typical` on the strip and "10 short" three inches below it. Measured before the fix:
**2,991 of the 3,020 Modern field decks that got `MANA_SOURCES_LOW` read "typical" on the
strip.** Now a stat finding fires only where that stat's strip cell says `below`/`above`:
`MANA_SOURCES_LOW`, `SALT_HIGH` (Commander only -- salt measures a casual Commander table),
and the stat half of `CURVE_VS_MANA`, which stays a joint check (heavy curve AND light mana)
but needs at least one cell out of band and names both numbers. Severity keeps its old
escalation: `error` where the previous median-based error threshold is ALSO crossed, `warn`
otherwise.

## Role bands

Roles come from LLM annotations at `annotate.active_version()`, over nonland cards (the
pipeline never annotates a land). Claims are comparisons, "removal spot 4 (below the 5-10
band)": outside a band means unusual, not wrong.

**Commander** (`role_budget.effective_targets`, `evaluate`): p20–p80 of the player decks
clearing `COVERAGE_GATE = 0.95` once `MIN_N = 8` exist, else the precons, else heuristic
`TARGETS`, counting distinct cards. Percentiles replaced `median * 0.40`, whose `protection`
band excluded 56% of the precons it came from. Players replaced precons 2026-09-02: at n=812
over 2,000 bootstrap resamples every role differed at one edge or more, `tutor` went 0–1 to
0–4, and a pod deck dropped from 6 off-band roles to 3 ([design notes: "Commander
baselines"](design-notes.md#commander-baselines-the-precons-for-mana-the-players-for-the-rest)).

**Constructed** (`field_baselines`, `field_targets`, `evaluate_field`): per archetype,
p10–p90 ±1 card, in **copies**, **maindeck only** (`4x Fatal Push` is four removal slots;
[design notes: "A single card is never reliable in constructed"](design-notes.md#a-single-card-is-never-reliable-in-constructed) says why effects, not copies, count).
Set by three measurements on Modern, 2026-09-02:

- format-wide `ramp` p20–p80 was 0–18, a third of a deck (Eldrazi 17–22, Temur Aggro 0–0);
  conditioning on archetype cut band width by 75–100%;
- per archetype, p20–p80 was zero-width on 47% of 301 role/archetype pairs, because
  tournament decks copy each other;
- p10–p90 ±1 contains 97.7% (Standard 98.3%) with no zero-width band;
  `tests/test_field_bands.py` holds each band to ≥80% (worst measured 83.3%), the mean to ≥95%.
  ([design notes: "A constructed role band is meaningless until it is conditioned on archetype"](design-notes.md#a-constructed-role-band-is-meaningless-until-it-is-conditioned-on-archetype).)

**Gates.** A population deck counts only if it clears `COVERAGE_GATE` in the budget's unit
(distinct cards for Commander, nonland maindeck copies for the field, unresolved names
uncovered): partial annotation biases counts down, unscalably, because staples are annotated
first. An archetype needs `MIN_FIELD_N = 30` confidently matched decks before and after the
gate, or `field_baselines` returns `None`. The audited deck is `usable` once any card is
annotated. Otherwise `ROLE_BUDGET_UNAVAILABLE` names the reason: no field ingested (with the
command), no archetype matched (declare one), too few decks of it, or no annotations.

## Archetypes

`decksmith/archetypes.py` evaluates Badaro/MTGOFormatData definitions locally as a small DSL
(`InMainboard`, `DoesNotContain`, ...). All conditions must hold, and unknown condition types
fail closed. `assign()` tries specific definitions (kind `archetype`), then colour fallback
buckets sharing ≥2 `CommonCards` (`fallback`), then `<Colour> Unknown` (`unmatched`). A rising
fallback/unmatched share means stale definitions. **The colour part of a name comes from the
MAIN deck only** (`archetypes.card_colours`, since 2026-11-05), lands included, less any colour a
card shows only as Phyrexian mana: a sideboard Surgical Extraction had made 870 Boros lists
"Mardu Energy", and a main-deck Mutagenic Growth made 892 Izzet lists "Temur Aggro". The daily
cron runs `classify_all` straight after ingest, since an unclassified deck is invisible to
per-archetype bands (failing since 2026-11-18: `docs/SOURCES.md` *Refresh*). Historic is never
classified; each magic.gg deck keeps WotC's own label. A member's deck
goes through **the same `assign()`** via `classify_deck`, or it could land in a different
bucket than an identical tournament deck. Only the deck side is folded (`_aliases`:
`Wear/Tear`, DFC front faces), so classified field decks never re-match; `maybe` is ignored.
Of the kinds (`declared`, `archetype`, `fallback`, `unmatched`, `unavailable`) only the first
two read a band, and field bands read only `archetype_kind = 'archetype'` decks: pooling a
colour bucket would rebuild the useless format-wide band.

**Declaring an archetype.** A wrong automatic match fails quietly, so the archetype always
shows on the deck page's meta line, is always changeable, and is tagged `you said` once set.
`POST /api/deck/{id}/archetype?archetype=` (empty clears it) is FIELD-only (400 otherwise),
validates against `archetypes.candidates()` (a name with no decks silently yields no band),
writes `deck.archetype` and re-audits. The picker offers only names with ≥`MIN_FIELD_N` decks.

**The clean pass.** A deck with every role in band emits no finding, which once read like "not
supported". The bundle carries `archetype.pass = {archetype, n, roles}` (null if not clean;
`archetype` is null for Commander), shown as "Compared against N … tournament decks — every
role inside the band": a field, not an `ok`-severity finding (D13), so no count has to skip it.

## The Command Zone and Sideboard pages

The two pages never merge: their populations differ. **Command Zone** (`/command-zone`,
`GET /api/command-zone`) is the Commander yardstick. It composes `baselines("commander")`,
`effective_targets`, `deck_stats` and `role_budget.evaluate` into: the medians with one caption
(when `n` is non-zero); the role bands needle-less on one shared scale (`max(high) * 1.15`;
per-row scaling drew `tutor 0-1` widest); each Commander and Brawl deck on them with
`annotated/nonland`; and a footnote built from `comparison` at request time, because the typed
one rotted to "tutors 0–5" against a live 0–4. Its 814 and 812 (clearing the gate) are both right.

**Sideboard** (`/sideboard`, `GET /api/sideboard?format=&colors=`) is the constructed field, one
payload for every member; the switcher lists formats actually ingested (Pauper would be dead):

- **the field:** top 15 archetypes by share of *every* deck, `?` for unmatched buckets, and
  "winning records", the share of that archetype's decks with more wins than losses;
- **the trend:** the six biggest archetypes' share of classified decks per month, with deck
  counts. The current month is `partial` and excluded from `change`: on 2026-09-04, 257
  September decks against ~3,100 for a full month had printed a "-9.3";
- **staples** (maindeck play rate, lands excluded, strictly-winning column), **role demand**
  (share of *annotated* sideboard slots, copies-weighted, coverage shown), and **cards you
  could run** (by role, castable in chosen colours: a reading, not a built sideboard);
- **no matchup win rates** while the largest pairing has under 100 matches
  (`matchup_power.usable`). Modern's largest was 19, measured 2026-09-02;
- **one real list** of an archetype on a tap (`GET /api/field/list`, `fieldlist.py`,
  2026-11-06): its most typical list of the last two weeks, widening to a month, then
  everything, with flex cards marked, and importable as a deck;
- **your field**, on the Historic tab only (`GET /api/field/{fmt}/record`,
  `arenalog.field_record`, 2026-11-05): the decks a member has faced, from pasted lists and
  their own Arena log. It is that member's, not the shared field, and the only Bo1 data there is.

`sideboard.MIN_DECKS = 25` marks `profile()` `reliable: False` and empties `lift()` under 25
decks with results; `MIN_CARD_DECKS = 8` drops lift cards run by fewer decks (or all). Both
feed `decksmith sideboard profile|lift` and the advisor's grounding ("a sketch, not a
consensus"), not the page ([design notes: "Sideboard numbers are reported only where the sample
carries them"](design-notes.md#sideboard-numbers-are-reported-only-where-the-sample-carries-them)).

## Land counting

`decksmith/cards.py` is one answer in four forms: `land_sql`, `nonland_sql`, `is_land`,
`casts_as_spell`. About 20 sites tested `type_line LIKE '%Land%'`, which matches anywhere in a
DFC's full type line. Measured 2026-09-11, 82 cards are lands on the back face only:

- **`transform` (32): not a land.** *Journey to Eternity* is an Aura; Atzal exists only after
  the creature dies. Deck 196 read `LANDS 38` on a real 37, against a 37–39 band.
- **`modal_dfc` (50): still a land** (D2, closed by Chris 2026-09-11: "leave it as is"). Under
  either reading the precon lands band, the one Commander decks face, is identical (38,
  37–39); the player sample's lands low edge moves 34 → 33 and sources median 44 → 43; 96 of
  814 player decks (none of Chris's 5) change verdict. Neither boolean is true: *Agadeem's
  Awakening* is chosen on play. If revisited, weight it ~0.5 land (Karsten), which needs
  `audit.COUNT_STATS` to stop rounding. Never a one-line flip.

Land and nonland are exact NULL-safe complements (`COALESCE`), so no density exceeds 100%
(D3). The curve is a different question (D4): `sheet.curve` uses `casts_as_spell`, so an MDFC
is in both the land count and the curve, while avg cost, salt, ramp and roles use
`nonland_sql` on both sides of every comparison. `annotate.py`'s six `LIKE` sites stay as-is.

## Caches and the corpus epoch

Baselines are corpus-wide constants, slow cold (2026-09-12: Modern 2,549ms, Commander
1,159ms, `effective_targets` 1,118ms), so they are cached per process: `audit._BASELINE_CACHE`,
`role_budget._BASELINE_CACHE`, `metagame._PLAYRATE_CACHE`, `sideboard._INDEX_CACHE`,
`sideboard._DEMAND_CACHE` (2026-09-11's list; `sideboard._INDEX_CACHE` has since gone). Their old `COUNT(*)` keys could not see rows *replaced*:
`metagame.reresolve()` rewrites `oracle_id` in place, `archetypes.classify_all()` fills
`archetype`, and `predicates.annotate_corpus()` and `magnitude.import_from()` delete then
re-insert. Baselines moved, keys did not, and stale bands were served until restart.

**`db.corpus_epoch(conn)`** is `(PRAGMA data_version, local counter, corpus stat, WAL stat)`,
one key element beside the real parameters (source, format, archetype, annotation version).
`data_version` changes when another connection commits (cron, the CLI) and is ~1,600× cheaper
than a count (1,000 calls in 9ms against 100 counts in 1,443ms, 2026-09-11). It is per schema,
so the epoch reads `corpus` when attached, else `main`. Same-connection commits do not bump it,
so every mutator calls `db.touch_corpus()` (seven on 2026-11-20: `archetypes`, `metagame`,
`predicates`, `magnitude`, `mechanics`, `mechanics_read`, `magicgg`).

**Why the file `stat` joined it, 2026-09-15.** `data_version` moves only for commits another
connection makes *while this connection is open*, and `web/app.py` opens one per request — so
a request-scoped connection read the same starting value forever and **the running app never
saw the nightly ingest**; every deploy silently "fixed" it. Reproduced: three commits from a
second process, and a connection opened after each read `1` every time, while one held open
across them went 1 → 2. Size and mtime of `corpus.sqlite` and its `-wal` move on every commit,
cost microseconds, and are stable across reads. The path comes off the connection
(`PRAGMA database_list`), not `CORPUS_PATH`, so a test's temporary corpus keys separately.

**Warming.** `_warm_baselines` (`web/app.py`) fills every format's baseline and the Commander
role targets in the `lifespan` hook, over `db.connect_shared()` (corpus read-only, empty
in-memory user): a bare `connect()` raises `SystemExit` once a second member exists, which
stopped the app booting when reproduced 2026-09-15. It was **synchronous** until 2026-10-08: a
background thread had made the first request slower (6.6s against 4.2s unwarmed) by recomputing
alongside it, and blocking moved ~6s onto the deploy and cut the first Modern deck view from
4.20s to 0.27s. Then the warm-up grew to **28.8s** (mechanics populations, then Brew's caches),
half a minute after every deploy in which the site refused connections, so it runs on a daemon
thread now and the server answers at once; a request landing mid-warm pays the 6.6s case. That
became affordable once a warm cache stayed warm (`plans/brew-polish.md` 4b). Each format warms
in its own `try`. A baseline also carries its
`format`, and `audit.audit()` discards a mismatched one: a script once told a Modern deck its
22 lands were "24 short of 46".

## Limits and known gaps

- ~~Saved findings go stale~~ **fixed 2026-10-13** (`plans/stale-findings.md`). They are
  stored per audit run; a run now records the engine that made it and when it was last
  confirmed, and `audit.refresh_stale` re-audits every member's stale decks at web startup and
  hourly from cron (`audit --stale`). A deck whose findings did not change is stamped, not
  re-run. A GET never re-audits. (On 2026-09-12 deck 211 had shown 4 findings against a fresh
  audit's 3.)
- ~~Constructed stat bands are format-wide~~ **fixed 2026-09-15.** They are the deck's own
  archetype's at `MIN_FIELD_N` (30) decks, format-wide below that, the same conditioning the
  role bands use. Deck 194 moved from Modern's 17–42 sources band to Boros Energy's 25–30
  (avg cost 1.42–4.07 → 1.73–2.16); `MANA_SOURCES_LOW` across the field fell from 4,862 of
  14,572 Modern decks to 186, and 2,324 of 6,225 Standard to 50.
- **A declared archetype with no band gets the wrong reason:** `audit.audit`'s
  `kind != "archetype"` branch catches `declared` before the fewer-than-`MIN_FIELD_N` one, so it
  says nothing matched. The picker cannot reach this (every offered name had a band,
  2026-09-15); the API accepts any confidently matched name, below the floor included.
- ~~Commander role counts read every zone~~ **fixed 2026-09-15.** `formats.SIZE_ZONES` is
  threaded through `role_budget`, `combos.deck_identity`, `audit.combos_present`,
  `coherence.plan_alignment` and the `COLOR_IDENTITY` query. It stopped being latent the
  moment Archidekt `[Maybeboard]` tags started landing cards in `maybe`: reproduced with three
  off-colour cards there, it gave a false `COLOR_IDENTITY` error, identity pips BG → BGUW, 12
  off-identity combo picks and a bracket jump 1 → 3.
- **"Winning records" on Sideboard measures League share, not winning** (found 2026-11-06).
  `metagame._parse_result` reads "5-0" but not "1st Place", so every Challenge deck has NULL
  wins and counts as not winning: 11,548 of 19,167 Modern decks on 2026-11-20. The staples
  table's strictly-winning column has the same cause. The head-to-head rate from `meta_match`
  is what it wants to be.
- **Sample bias does not shrink with n:** Archidekt users who saved a deck one week (only the
  finished ~half); a field leaning toward winners. **Bracket 5 is undetectable** (WotC defines
  it by intent), though declared-5 decks separate on stats (medians of 16 game changers and 9
  tutors, 2026-09-02); no signal is built.
- **Two caches still key on counts**, `annotate._VERSION_CACHE` (file off limits) and
  `corpus._SUMMARY_CACHE`. The guard in `tests/test_corpus_epoch.py` scans only four modules.

## Code and tests

| file | owns |
|---|---|
| `decksmith/formats.py` | the table, `population`, `get`, `SIZE_ZONES`, `slots` |
| `decksmith/audit.py` | `deck_stats`, `baselines`, `_field_baselines`, `_stat_bands`, `stat_verdict`, `_population`, `commander_comparison`, `MIN_POPULATION`, findings |
| `decksmith/role_budget.py` | `COVERAGE_GATE`, `effective_targets`, `field_targets`, `evaluate_field`, `MIN_N`, `MIN_FIELD_N` |
| `decksmith/archetypes.py` | the DSL, `assign`, `classify_deck`, `declare`, `candidates`, `breakdown` |
| `decksmith/metagame.py`, `decksmith/sideboard.py` | ingest, `reresolve`, `playrate`, `trend`; `profile`, `lift`, `role_demand`, `plan`, `matchup_power`, `MIN_DECKS`, `MIN_CARD_DECKS` |
| `decksmith/legality.py` | `problems`, `copy_limit`, `deck_entries`; the `ILLEGAL_CARD`/`COPY_LIMIT`/`UNRELEASED_CARD` rules, shared with Brew's `propose` check and Ask's handoff (Build's `verify_draft` until 2026-11-05) |
| `decksmith/names.py` | the one name → `oracle_id` resolver: `index`, `resolve`, `resolve_in`, `fold`, `_NOT_PLAYABLE` |
| `decksmith/cards.py`, `decksmith/db.py` | land predicates; `corpus_epoch`, `touch_corpus`, `connect_shared` |
| `web/app.py`, `webapp/src/pages/` | `_deck_bundle`, `/api/formats`, `/api/command-zone`, `/api/sideboard`, `_warm_baselines`; `Deck`, `CommandZone`, `Sideboard`, and `Corpus`/`CorpusRole` (the annotation precision and recall every role band inherits) |

Tests: `test_legality.py`, `test_names.py`, `test_stat_bands.py`, `test_field_bands.py`, `test_role_budget_bands.py`, `test_cards.py`,
`test_formats.py`, `test_corpus_epoch.py`, `test_tenancy.py`, `test_sideboard.py`, and the strip,
clean-pass, sideboard-line, formats and Command Zone contracts in `test_web.py`. Decision
records live in the local, untracked `plans/` directory.
