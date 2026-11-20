# Magnitude

A role annotation says what a card *is*, never how much: `card_predicate.value`
is prose (`{"note": "Mana dork"}`), so a role budget could say "13 ramp cards,
median 13" and not how much mana that is. Magnitude imports per-card quantities
(mana added, cards drawn, life gained, tokens made, stat points granted) from a
co-worker's parse of oracle text and prints them under the role-budget row:
`ramp 13` over `9 mana from 6 · 7 another way`. The rule: **an unmeasured card
is unknown, not zero.** A total without its remainder is a floor posing as one.

Last verified against the code: 2026-11-20

## The input: `data/db/magic.db`

A ~544MB SQLite file from a co-worker, received 2026-09-11: 34,566 playable
cards as parsed abilities (`ability_index`), tags (`card_tag`), and a self-audit
against Forge's scripts (`forge_compare`, 15,407 cards). **It has no
upstream.** The pipeline is not ours, so it cannot be downloaded or
regenerated. `docs/SOURCES.md` section D lists it as an input artifact. Lose it
and `card_magnitude` cannot be rebuilt short of asking the co-worker again.

It lives at `cli.MAGIC_DB` = `db.DB_DIR / "magic.db"` (reaching containers
through the `./data` bind mount, never the image). It is an ingest input like the MTGJSON
precon file, copied into the corpus rather than attached per request, so
`db.py`'s "everything `decksmith ingest` can rebuild" holds and the web process
never opens it. **Missing file:** `import_from` returns `{"missing": 1, ...}`
and leaves any existing table alone. With no table, role budgets omit the line.

## The import

Run `decksmith ingest magnitude` (also the last step of `ingest all`, after
migrations). `decksmith magnitude import` skips migrations and `ingest_log`.

**What is read.** The importer attaches the file `mode=ro` (committing around
it, because `ATTACH`/`DETACH` refuse to run inside a transaction). It reads
`ability_index` rows for `magnitude.ACTIONS` (`ADD_MANA`, `DRAW`, `GAIN_LIFE`,
`CREATE_TOKEN`, `BUFF`, from `ROLE_ACTION`) grouped by name, action and
`zone_from`. Every name in `ability_index` also gets an `_indexed` marker row.
Rows passing this gate sum into `units`, and the rest count as `held`:

```sql
units IS NOT NULL AND COALESCE(assumed,'')='' AND COALESCE(scales_with,'')=''
  AND COALESCE(has_x,0)=0
```

**Matching.** `magnitude.name_index()` maps a name to an `oracle_id` only when
exactly one card has that name outside `metagame._NOT_PLAYABLE` (token,
double_faced_token, emblem, front_card, art_series, planar, scheme, vanguard).
Ambiguous names are dropped, not guessed. Resolving once and storing
`oracle_id` avoids the read-time name join that once put 2,881 maindeck slots
on tokens. On 2026-09-15, 29,440 of 29,456 parsed names resolved.
`_SKIP_LAYOUTS` (now an alias) excluded `art_series` locally before the global
list did. **A local fix to this family is a bug report about the global list.**

**What is written** (`sql/010_magnitude_zone.sql` recreates 009's table):

| column | meaning |
|---|---|
| `oracle_id`, `action`, `zone_from` | primary key; `zone_from` is `'none'` except some `DRAW` rows (`'library'`) |
| `units` | sum of rows that passed the gate; **NULL = the ability exists but its size cannot be known** |
| `unit` | `mana`, `cards`, `life`, `stat points`, `1/1 tokens`, `Treasure tokens`, ... |
| `abilities` / `held` | rows that passed / rows the gate held |
| `source` | `magic.db:<filename>` |

Each card is in one of four states: a row with `units` (measured), a row with
NULL `units` (held), only `_indexed` (parsed, no ability of that kind), or
nothing (never indexed). The last covers 4,237 text-bearing cards (2026-09-11),
Panharmonicon among them. **Corrected 2026-09-18: they were parsed.** 4,215
have a full JSON reading in `card_reading` and no `ability_index` rows. About
1,800 carry only actions the index never stores (`OTHER`, keyword-only,
`CHOOSE`); about 2,400 are the last three runs (b031–b033), which the index
build never reached, and do carry real effects (411 `CREATE_TOKEN`, 231
`DRAW`, 153 `ADD_MANA` cards). [`mechanics.md`](mechanics.md) reads the JSON
for this reason.

**Recovered 2026-09-18.** `magnitude.from_reading` reads those cards' JSON and
`import_from` adds them after the index rows: **4,559 cards, 5,786 rows**,
`source = magic.db:<file>#reading`, each with an `_indexed` marker (read is
read). The index stays the source for every card it covers, so nothing already
on a page moved. The field a quantity lives in differs per action (`amount.value`
for mana, cards and life; `count.value` for tokens, 1 when there is no count;
`|power|+|toughness|` for a buff), so the mapping was measured against every
card both sources cover: `ADD_MANA` 99.2%, `BUFF` 98.4%, `DRAW` 97.3%,
`GAIN_LIFE` 95.6%, `CREATE_TOKEN` 90.0%. The token gap is mostly the index
holding a number the card states plainly (Deadly Dispute makes one Treasure),
and some of the rest is the index counting a card's alternative costs twice
(Mulldrifter reads 4 cards there, 2 here). On top of the mapping a **modal**
effect is held, which the index sums: Kozilek's Command draws *or* makes tokens.

Effect on Chris's five Commander decks: one line (deck 195 lifegain, 4 unknown
to 2). The missing runs were a specific late batch, Mana Crypt among them (2
mana, now measured), not a slice of every deck.

**Idempotent:** delete all, re-insert, commit, `db.touch_corpus()`. **Re-run**
after a migration that recreates the table, a change to `_NOT_PLAYABLE`, or a
new `ROLE_ACTION` action. Cron never needs it, because the input never changes.
Live row count: `decksmith corpus status`.

## Where the engine uses it

1. **`magnitude.role_magnitude()`** returns `{role: {units, unit, cards,
   elsewhere, unknown, action}}`, **scoped to the role**. It joins the deck to
   `card_predicate` at the active version, drops lands, then left-joins
   `card_magnitude`. Scoping matters because 15 of deck 196's 21 `ADD_MANA`
   cards were lands. `copies`/`zone` follow `role_budget.role_counts`, so
   `cards + elsewhere + unknown` equals the count beside it (a draft that
   missed the `commander` zone read 12+8=20 against 21). `unit` is set only
   when all rows agree on it, and `units` is `None`, never `0`, when nothing
   was measured. A missing table is caught (`no such table`) and returns `{}`.
2. **`role_budget.evaluate()`** (Commander) and **`evaluate_field()`**
   (constructed, `copies=True, zone="main"`) put the result on each row. Only
   three of the eight `TARGETS` have a mapping: `ramp`, `card_advantage`, `anthem`.
3. **`findings.band_rows()`** passes it through and drops the key when it is
   `None`. Its callers are the `ROLE_BUDGET` finding in `audit.py` (off-band
   rows only, saved to `finding.evidence`, so a re-import shows on the deck page
   after the next audit) and `/api/command-zone` in `web/app.py` (all rows,
   computed live).
4. **`webapp/src/components/BandsShape.svelte`** renders a sub-line (type
   `Magnitude` in `webapp/src/lib/types.ts`), not a column. A column filled on
   3 of 8 rows would narrow every track on the panel's shared scale.

## The disagreement queue

`decksmith magnitude` with no argument is read-only. It attaches `magic.db`
`mode=ro`, reads `card_predicate` and `mag.card_tag`, and does not need
`card_magnitude`. For the 15 hand-checked predicate/tag pairs in
`magnitude.OVERLAP` it prints `agree`, `ds-only`, `magic.db-only` and
`agree / union` %, sorted by that %. Only cards annotated at the active version
**and** carrying some magic.db tag count, so neither side's silence reads as a
disagreement. The decksmith side reads each predicate at any version, as
`audit.py` does.

**Read it as a gradient, not a bug count.** On 2026-09-11 `counterspell` agreed
85.1% and `stax` 16.2%. Two independent annotators converge where a concept is
crisp and diverge where it is subjective, so a low score means the two do not
share a definition.

**Use it as a review queue, not a verdict**, like `evaluate.py`. It prints
counts, not names: pull a pair's one-sided cards yourself, check them by hand,
fix `predicates.py` or the ruling where decksmith is wrong, and re-run when the
annotation version moves. The plan-time comparison found a real bug on
`extra_turn` (not one of the 15 pairs): the regex wanted `takes? an extra turn`,
so **Time Stretch** and **Teferi, Master of Time** escaped the `extra_turns`
bracket rule (fixed 2026-09-11, 64 → 66 cards). A mechanical `DESTROY`+land
mapping for `mass_land_denial` produced 131 false misses, so pairs stay manual.

## Decisions and why

1. **The gate is `assumed`/`scales_with`/`has_x`, not `amount_kind`.**
   `amount_kind` is 94% `fixed` on `ADD_MANA` but only 1 of 3,292
   `CREATE_TOKEN` rows. Krenko's assumed 3 and Hordeling Outburst's real 3 both
   read `units=3.0, amount_kind='none'`. 41,288 of 57,697 rows (71.6%) pass.
2. **Take quantities, leave the value model** (`per_mana`, `uses`, `toll`,
   ...). It rates Howling Mine 2.5 over Phyrexian Arena's 1.67 by counting
   opponents' draws as yours (846 cards), and hardcodes a 5–6 turn game.
3. **Roles taken:** `ramp`, `card_advantage`, `lifegain`, `token_maker`
   (2026-09-11; 34.1% / 43.9% / 48.4% / 69.4% summable) and `anthem`
   (2026-09-12; `BUFF` counts stat points on all 4,191 rows). **Rejected:**
   `counterspell` (every row 1.0), `tutor` (2.3%), and `recursion`
   (`RETURN_TO_BATTLEFIELD` units are a value: Animate Dead 4.0, Goblin Welder 1.0).
4. **Every mapped action needs a hand-checked anchor card.** The gate only
   catches uncertainty the parse declared (`assumed` was empty on all 507
   recursion rows). Anchors: Sol Ring 2 mana, Divination 2 cards, Hordeling
   Outburst 3 tokens, Glorious Anthem 2 stat points; `GAIN_LIFE` has none yet.
5. **Totals are per role, never per deck.** `deck_totals` was deleted
   2026-09-11 after reading "27 mana, 0 unknown" for deck 196 while skipping 22
   basics, whose mana ability is intrinsic and has no text to parse.
6. **`elsewhere` is not `unknown`** (2026-09-12). Of 530 anthems: 84.0%
   summable, 7.2% scaling, 7.0% keywords only, 1.9% never parsed. A fetchland
   ramps without adding mana, and we know exactly what it does.
7. **Abilities of one action add up.** Lingering Souls stores 4.0 with
   `abilities=2`: right over a game, wrong per cast. `abilities` says which.

## Limits and known gaps

- **The gate cannot catch a wrong parse.** Tireless Provisioner's "Food or
  Treasure" became a single Food row.
- **Roles are not actions.** 1,366 ramp cards have no `ADD_MANA` row
  (fetchlands, cost reducers, Treasure). They count as `elsewhere`, never as mana.
- **The input stops at 2026-09-11.** Cards printed after it read `unknown`.
- **Constructed double-counts 6 cards.** They carry `DRAW` under both
  `zone_from` values (Foreshadow; Jace, Memory Adept; ...). The left join does
  not merge the two rows, so `copies=True` counts each twice in
  `cards`/`unknown`. Reproduced 2026-09-15: 4 Foreshadow read `cards: 8`.
- ~~The advisor never sees it~~ **fixed by 2026-09-16** (`792691b`):
  `advisor._payload_text` renders a band row's magnitude through
  `_magnitude_text`, remainder included. `lifegain` and `token_maker` still
  show nowhere, because neither has a role-budget row.
- `magnitude import` is unlogged (on 2026-09-15 `ingest_log`'s newest
  magnitude row was 2026-09-11, yet the 2026-09-12 `BUFF` rows were present);
  `ingest magnitude` logs. `mechanics import` logs since 2026-10-13, and this
  one still does not. The plan's "fail if
  the 34,325-card join moves" check was never built. `unindexed()` has no caller.

## Code and tests

| file | what |
|---|---|
| `decksmith/magnitude.py` | gate, `name_index`, `import_from`, `role_magnitude`, `ROLE_ACTION`, `OVERLAP`, `disagreements` |
| `decksmith/cli.py` | `MAGIC_DB`, `ingest magnitude`, `_magnitude`, the `corpus status` row |
| `sql/009_magnitude.sql`, `sql/010_magnitude_zone.sql` | the table; 010 adds `zone_from` to the key |
| `decksmith/role_budget.py`, `findings.py`, `audit.py`, `web/app.py` | consumers |
| `webapp/src/components/BandsShape.svelte`, `webapp/src/lib/types.ts` | the sub-line |
| `tests/test_magnitude.py` (21), `tests/test_predicates.py` | synthetic magic.db; the `extra_turn` fix |

Build record: `plans/magic-db-import.md` (local, untracked).
