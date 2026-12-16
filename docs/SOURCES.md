# Data sources

Probed 2026-08-31; Arena re-probed 2026-09-04; `magic.db` added 2026-09-11;
magic.gg probed for discovery and ingested by code from 2026-10-08; Arena's
card ids (17lands, Arena's own database) probed and ingested 2026-10-16 (H);
a member's own Arena log read from 2026-11-04 (I).
**Last verified against the code: 2026-11-20**, the refresh table against
`crontab` and the cron service's own log.

Two pipelines: card metadata (solved) and metagame (fragile). A row's *Status*
is what the URL returned on its probe date. Whether the code still **uses** the
source is said in the row, and that part is the one that goes stale.

Counts are not written here. `decksmith corpus status` prints them live.

## Refresh: `crontab` is the truth

Only the `cron` compose service refreshes anything on its own (supercronic, uid
1000, America/New_York). Every corpus refresh that gets as far as the corpus
writes a row to `corpus.sqlite.ingest_log` (timestamps in UTC), and the Corpus
page reads that table. A job that dies before it opens the corpus writes no
row at all, `failed` included; only `docker compose logs cron` sees it.

| Job | When (ET) | Source |
|---|---|---|
| `ingest oracle` | daily 04:15 | Scryfall `oracle_cards` (text, **legality**) |
| `ingest printings` | daily 04:40 | Scryfall `default_cards` (prices, rarity, `games`) |
| `ingest arena-ids` | daily 04:55 | Scryfall `arena_id` (the dump `printings` fetched) + 17lands `cards.csv` (H) |
| `meta ingest modern` / `standard` | daily 05:10 / 05:25 | MTGODecklistCache, current month |
| `meta classify modern` / `standard` | daily 05:40 / 05:45 | MTGOFormatData, re-fetched every run |
| `meta ingest historic` | Sun 05:50 | magic.gg event decklists, last 12 months (C) |
| `ingest combos` | Sun 06:00 | Commander Spellbook's export, downloaded when it is newer than the copy on disk (B) |
| `annotations export` | Sun 06:30 | `card_predicate` → `data/db/backup/annotations-latest.json.gz` (G) |
| `ingest precons` | 1st of month 07:00 | MTGJSON |
| `arena recount` | daily 06:10 | No source: each member's game notes re-counted over their own game records (I) |
| `audit --stale` | hourly at :20 | No source: re-audits decks whose findings predate the last ingest; logs no `ingest_log` row |

**`meta ingest` and `meta classify` have failed every morning since
2026-11-18** (checked 2026-11-20). Both open a member's file (`cli._meta` calls
`db.connect()`), and with a second member on disk since 2026-11-17
`db.resolve_user()` refuses to guess: the cron log reads "more than one user
(chris, pattrick) -- name one" at 05:10, 05:25, 05:40 and 05:45, and the last
`metagame:modern` / `archetypes:*` rows are 2026-11-17. Historic is unaffected:
`meta ingest historic` dispatches before `db.connect()`.
`cron_health()` cannot see it, because `oracle` and `printings` still log `ok`
daily; only the per-source freshness rows on the Corpus page go stale.

`oracle` went daily on 2026-10-08 (plans/brew.md D28): legality comes from
nowhere else, and weekly left a mid-week release reading `not_legal` for up to
seven days. It runs before `printings` because `ingest_printings` skips every
printing whose card does not exist yet; the old order gave a new card no
rarity, price or Arena flag until the next night.

Nothing else is scheduled. `magic.db` has no upstream (D), the Archidekt sample
is frozen on purpose (E), Arena's own card database is uploaded by hand
(`ingest arena-db`, H), and AtomicCards, the Scryfall catalogs and the scanner
assets were one-off fetches (A, F).

**A stopped `cron` is now visible.** `corpus.cron_health()` returns
`{last_ok_at, stale}` in `/api/corpus`, stale meaning no `ok` row from a
scheduled source in 36 hours, and the Corpus page says so in one plain
sentence. `ingest_log` cannot tell a scheduled run from a by-hand one, so the
proxy is the latest `ok` row from a source this crontab schedules
(`corpus.SCHEDULED`, held against this file by a test; `magnitude` is excluded
because only a person runs it). Measured against the real log: the 2026-09-04
outage was a 7d 22.5h gap between scheduled `ok` rows against a normal maximum
of 22.5h, so 36h separates them cleanly. The known gaps: running a scheduled
source by hand during an outage hides it for up to 36h, and one job failing
while the others run is not an outage to it (the 2026-11-18 metagame failure
above). Deliberately NOT in `/healthz` — a cron outage must not restart-loop
`web`.

## A. Card metadata — Scryfall is authoritative

| Endpoint | Status | Use |
|---|---|---|
| `api.scryfall.com/bulk-data` | 200 | Index of dumps. Read on every `ingest oracle` / `ingest printings`; the dump's `updated_at` goes to `ingest_log`. |
| ↳ `oracle_cards` (25MB gz) | 200 | Gameplay entities + errata. **Ingested**, daily since 2026-10-08 (it is the only source of legality). Also carries `game_changer` and `edhrec_rank`. |
| ↳ `default_cards` (78MB gz) | 200 | Every print, set, rarity, prices. **Ingested**, daily. Also the source of `printed_name` (name-resolution pass 3), of `printing.games` (which platforms a printing exists on; migration 014, read by `wildcards.py` for a deck's Arena crafting cost — 21,374 of 118,601 printings were on Arena in the 2026-10-08 dump, 3,465 on Arena alone), of the `image_normal` URLs the browser loads (F), and of `printing.released_at` — which is how `legality.unreleased` tells a previewed card from an illegal one. **It carries previews**: Reality Fracture was complete in the corpus on 2026-09-21, 11 days before release. |
| ↳ `rulings` | — | Judge rulings. **Not used.** |
| ↳ `all_cards` | — | All languages. **Not used.** |
| `api.scryfall.com/sets` | 200 | 1049 sets incl. **future** `released_at`, a possible new-print early warning. **Not used.** |
| `api.scryfall.com/cards/search` | 200 | Targeted pulls (`set:xyz`) on release day. **Not used.** |
| `api.scryfall.com/catalog/*` | 200 | Keyword abilities, creature types, land types, ability words. `creature-types` is **fetched by every `ingest oracle`** since 2026-12-16, into `data/raw/catalog/creature-types.json`; `decksmith/predicates.py` reads it to tell a tribal tutor from a land search. Before that it was one hand download (2026-08-31, 350 types against 377 now), so a fresh clone had none and its rule pass refused. The other five catalogs are from the same hand download and nothing reads them. |
| `mtgjson.com/api/v5/AtomicCards.json` | — | `card.salt` (`edhrecSaltiness`) and `card.leadership`, which Scryfall lacks (`sql/003_atomic.sql`). **Loaded once**, 2026-08-31, from `data/raw/AtomicCards.json.gz`. No code in the repo reads it now, so a card added since carries NULL salt and the audit's salt sum skips it. |

**Alchemy rebalances left the bulk dumps between 2026-09-22 and 09-24.**
Counted by top-level name in the cached files: `default_cards` held 222 `A-`
printings of 217 cards on 09-22 and 1 (`A-Town`, a paper oddity) on 09-24;
`oracle_cards` went from 217 to 1. The original Alchemy `y`-sets are still
there (573 printings on 10-08). Upsert never deletes, so the 217 `A-` cards
stay in the corpus as of their last dump: their names still resolve (AC12's 7
did), but their text and legality are frozen at 2026-09-22, their `games` is
never filled, and a rebalance published since will not arrive. `wildcards.py`
prices a rebalance through its original, which is how Arena owns one. Whether
Scryfall now serves them elsewhere (`all_cards`, a search flag) is not probed.

**Since 2026-10-08 the corpus forgets what Scryfall drops** (`sql/015`,
`scryfall.retire`). `ingest oracle` sets `card.retired_at` on every card the
full dump no longer carries, in the same run that refreshes legality: the row
stays, its legality goes, and it leaves the name index, so a retired `A-X`
resolves to `X`. 216 cards are retired (2026-11-20), all but one of the 217
`A-` names; `A-Town` is still live.

MTGJSON's precon decklists are a population, not card metadata. They are in E.

Cadence: see the table above. Each run downloads a dump only when its date is
new (cached as `data/raw/<type>-<date>.jsonl.gz`) and re-ingests either way.
Nothing prunes `data/raw/`, so every new `default_cards` date leaves another
~78MB file behind: 59 `default_cards` files, and 6.8 GB under `data/raw/` in
all, on 2026-11-20.
Etiquette: descriptive User-Agent, bulk files not per-card loops.

## B. Combos & synergy priors

| Source | Status | Notes |
|---|---|---|
| Commander Spellbook bulk variants export, `https://json.commanderspellbook.com/variants.json` | 200, 801 MB, 132,320 combos, `Last-Modified` 2026-12-10 20:20 GMT (probed 2026-12-10; no gzip, S3 behind it) | **Ingested weekly.** `ingest combos` downloads it to `data/raw/cs_variants.json` when the server's copy differs in size or Last-Modified (stamped on the file as its mtime), then streams it. The replace is one transaction, and an export under 90% of the loaded count is refused unless `--force`. Until 2026-12-10 nothing downloaded it: every Sunday re-read the 2026-08-31 file (108,573 combos). |
| `backend.commanderspellbook.com/variants/` | 200 | The paginated API. **Not used**: the code reads the bulk file instead of paging. |
| `json.edhrec.com/pages/...` | 200 | Unofficial, no ToS guarantee. **Not used directly.** EDHREC data arrives second-hand: `edhrec_rank` via Scryfall, salt via MTGJSON AtomicCards. |

**`ingest combos` was broken in the container, and it deleted the table before it
failed** (found and fixed 2026-09-15). `spellbook.BULK` is built from the source tree
(`decksmith/spellbook.py:18`) rather than `DECKSMITH_RAW`, so inside the image
it points at `/app/data/raw/cs_variants.json`, which does not exist.
`spellbook.ingest()` deletes and commits the four combo tables *before* opening
the file (`spellbook.py:26-29`). The Sunday 2026-09-13 run logged `failed` in
`ingest_log` and left `combo` empty. `decksmith corpus
status` read `combos 0`, against 108,573 before. **Fixed 2026-09-15:** `BULK` now
lives under `scryfall.RAW_DIR`, and `ingest()` refuses a missing or empty file
*before* deleting anything, so a failed refresh leaves the old combos in place
(`tests/test_untested_modules.py`). The table was restored from the host the
same day (108,573 combos, 383,152 card links). What remained true: even a working
run only re-read the 2026-08-31 file, because nothing downloaded a new one.

**Fixed 2026-12-10, both halves.** `spellbook.download()` fetches the export
when it is newer (801 MB; 52 s with the ingest), and the replace is now one
transaction: the old DELETE-and-commit-first had also shown the web app missing
or partial combos for the 2-2.5 minutes of every Sunday's run. Live went from
108,573 to 132,320 combos (471,894 card links). On the pod's six Commander
decks the combos present, the combos one card away and the bracket did not
change; the gain is for decks built from now on.

## C. Metagame / decklists / SIDEBOARDS — resolved (re-probed 2026-08-31)

EDHREC is **not** a source here: it is Commander-only, and Commander has no
sideboards. Sideboard data lives in constructed tournament results.

**Use `brossignol/MTGODecklistCache`**, a maintained fork. Upstream is dead.

| Source | Status | Notes |
|---|---|---|
| `Badaro/MTGODecklistCache` (upstream) | **stale** | Last push 2025-06-10, 14 months old. Do not use. |
| `brossignol/MTGODecklistCache` | **live** | **Ingested**, daily (not since 2026-11-18: see *Refresh*). `meta ingest <fmt>` reads only `Tournaments/mtgo.com_limited_data/YYYY/MM/`, keeping files whose name *starts* with the format. Each run makes 3 unauthenticated GitHub API calls (head commit, year listing, month tree) and fetches the decklists from `raw.githubusercontent.com`, which does not count against the 60/hour API budget. |
| `Jiliac/MTGODecklistCache` | live-ish | Pushed 2026-07 when probed. Named `BACKUP_REPO` (`metagame.py:32`) but **nothing calls it**, so there is no failover. `metagame.verify()`'s docstring records that it no longer carries current files. |
| `Badaro/MTGOFormatData` | live | **Ingested**, daily. Archetype definitions (a rule DSL under `Formats/<Format>/Archetypes/` and `Fallbacks/`), re-fetched on **every** `meta classify` and stored with the commit SHA in `archetype.source_sha`. Covers Legacy, Modern, Pauper, Pioneer, Standard and Vintage, and no Arena format. |
| mtgo.com/decklists | 200 | Official HTML, no API. **Provenance check only.** `decksmith meta verify [fmt]` fetches a sample of decks' `AnchorUri` pages to confirm the mirror matches the primary. Never ingested. |
| mtgtop8.com | 200 | HTML scrape. **Not used.** |
| mtggoldfish.com | 200 | HTML scrape. **Not used.** |
| melee.gg direct | **403** | Melee data is mirrored inside the cache repo, but `meta ingest` reads only the `mtgo.com_limited_data` path, so **none of it is ingested**. |
| mtgdecks.net | **403** | Blocked. |
| Moxfield API | **403** | Still blocked. Do not build on it. See E. |

### What the cache actually contains

Verified against a Modern Challenge 64 from 2026-08-30:

- `Tournament`, `Decks`, **`Rounds`**, **`Standings`**: match results, not just lists
- Each deck: `Player`, `Result`, `AnchorUri`, `Mainboard` (60), **`Sideboard` (15)**
- Cadence: 3–6 Modern events per day; live path covers 2024–2026
- `melee.gg` mirrored and current to 2026; `topdeck.gg` to 2025 (neither ingested)

`Rounds` and `Standings` matter more than the lists. Sideboarding is optimised
against a *weighted opponent field*, and win-rate-by-matchup is what weights it.
Both are ingested, into `meta_match` and `meta_standing` (`sql/007_matches.sql`).

**Licence: none declared.** Fine for personal analysis; do not redistribute the
data or bake it into a public image. Pull at runtime, cache locally. The image
copies no data (`Dockerfile`), so nothing is baked in today.

**Risk now:** a single volunteer-maintained fork. The mitigation this section
asked for is in place. Ingest sits behind one module (`metagame.py`), every event
row records the upstream commit in `meta_event.source_sha`, and `decksmith meta
status` prints the newest event, the last ingest and the upstream head, so a
stall is visible. What is still missing is a second live mirror to fail over to.

### Arena formats — no metagame source but magic.gg (probed 2026-08-31 and 2026-09-04)

Closed twice for every aggregator; magic.gg, the one official source, is now
ingested (next section). `plans/INDEX.md` says not to re-open the rest without
a new source.

- `MTGODecklistCache` has **zero** Arena events.
- **Aetherhub**: the Historic metagame page is ~217 decks over 60 days and its
  top archetype is 7 decks, against `MIN_DECKS = 25` (`sideboard.py:25`). Its
  default page is Bo1, which has no sideboard. Its archetype labels are colour
  buckets, and the site sits behind a Cloudflare managed challenge.
- mtgdecks.net is behind a Cloudflare WAF block. untapped.gg hydrates from a
  private API. MTGGoldfish returns no Arena archetypes.
- `MTGOFormatData` has no Historic, Alchemy, Timeless or Explorer definitions.
- **`magic.gg` is the one good source.** It is official, its `robots.txt`
  disallows nothing, and its `<deck-list>` custom element parses without JS,
  with a WotC-curated archetype name in `subtitle`. **Ingested since
  2026-10-08** by `decksmith/magicgg.py`; see the next section.
  Limits: Bo3 only, and **no Bo1 list exists anywhere**. magic.gg publishes no
  W/L.

### magic.gg — the Historic field (probed 2026-10-08)

`decksmith meta ingest historic [YYYY-MM-DD]`, weekly from cron (plans/brew.md
D15). Writes `meta_event.source = 'magic.gg'`, `format = 'historic'`, one event
per (name, date) however many pages it spans; `meta_deck.archetype` = the
`subtitle`, `archetype_kind = 'archetype'` (the kind every per-archetype
reader selects; the WotC origin is `meta_event.source`); `result`/`wins`/
`losses` NULL; every event dated, an undated deck refused. Never
classified: `meta classify historic` refuses, because `classify_all` would
replace every WotC label with nothing. Logged in `ingest_log` as
`metagame:historic`. Events older than 12 months are pruned on every run, so
the field is D15's window for every reader; the pages stay cached.

| Endpoint | Status | Use |
|---|---|---|
| `magic.gg/robots.txt` | 200 | `User-agent: *` / `Disallow:` — nothing disallowed. |
| `magic.gg/sitemap.xml` | 200, but the app shell | **No sitemap.** The site is Nuxt over Contentful and answers any path with its HTML shell. |
| `magic.gg/decklists` | 200, 768KB | **Read every run.** Server-renders the newest 20 decklist articles, which reached back to 2026-07-17 (~80 days) on the probe date; the busiest 7 days of the year before held 7. A slug containing `historic` is a candidate; all 144 Historic-titled articles since 2020 have one. |
| `magic.gg/decklists/<slug>` | 200, ~285KB | **Ingested.** The `<deck-list>` elements. Each list is on the page twice, rendered and again escaped in the Nuxt state, so only the rendered copy is read. Cached once, forever, under `$DECKSMITH_RAW/magicgg/<slug>.html`. |
| `magic.gg/events/event-archive` | 200, 3.2MB | **Read on a walk only** (first run, an explicit date, or no good run in 10 days): lists `/events/arena-championship-1` … `-12`. |
| `magic.gg/events/arena-championship-<n>` | 200 (`-13`: 404) | **Read on a walk only**, newest first, ~one per 90 days of window plus one. Each links its own decklist pages. |
| "Load More" / search on `/decklists` | — | **Not used.** The button asks Contentful's CDN (`cdn.contentful.com`, space `ryplwhabvmmk`) directly, with a delivery token from the page's bundle. The probe made two read-only queries through it, the same ones the page's own search box makes, to measure the population below; the code does not borrow the token. |

**What it holds, measured 2026-10-08.** 122 decklist articles in the 12 months
before: 51 weekly *Traditional Standard Ranked* lists (Arena Standard, Bo3),
the rest paper events and Arena Championships, and **exactly two Historic
pages**, Arena Championship 12's `-a-k` and `-l-z` (2026-05-23). They parse to
109 decks, every main exactly 60 and every side exactly 15, 474 distinct names,
**0 unresolved** through `names.index()` (7 `A-` Alchemy names among them),
all Historic-legal. 24 archetypes; the largest, Azorius High Noon, is 15
decks, under `MIN_DECKS = 25`, so **no Historic archetype is reliable**, and
every per-archetype reading says so. The weekly Historic ranked lists ran
from 2020-09-25 to **2022-10-17**; Qualifier Weekends publish no lists. The
Arena Championships rotate format: AC9 (Aug 2025) and AC11 (Feb 2026)
Standard, AC10 (Dec 2025) Timeless with no lists published, AC12 (May 2026)
Historic.

**WotC's CMS metadata is wrong often enough to matter, so only the
`<deck-list>` attributes are trusted.** AC12's event page says `eventFormat:
"Standard"` and its article says "Standard decklists"; AC11's start date reads
2025-12-21 for a February 2026 event; AC9's format reads "Explorer". Every
deck's own `format` and `event-date` were right.

**Not ingested, and worth knowing:** the weekly Traditional Standard Ranked
lists are the one Arena *feed* magic.gg still publishes. They would be an Arena
Standard field; the corpus's `standard` field is MTGO paper, and mixing the two
is a decision, not an ingest.

## D. Parsed card abilities — `magic.db`, and it has NO upstream

| Source | Status | Notes |
|---|---|---|
| `data/db/magic.db` | **local file only** | 544MB SQLite from a co-worker, received 2026-09-11. 34,566 playable cards parsed into structured abilities. **Cannot be re-downloaded, re-probed or regenerated.** The pipeline that produced it is not ours. |

**This is the most important row in this file, because it is the one that will
be forgotten.** Every other source here can be re-fetched from a URL. This one
cannot. If `data/db/magic.db` is lost, `card_magnitude` and `card_mechanic` cannot be rebuilt and
the only remedy is asking the co-worker again. It is gitignored (`data/db/`),
and `data/db/backup/` holds no copy (checked 2026-09-15).

- Treated as an ingest **input**, not a product: `decksmith ingest magnitude`
  reads it into `corpus.sqlite.card_magnitude`, so the derived table is
  rebuildable for as long as the file is present. `db.py`'s rule that the
  corpus holds "everything `decksmith ingest` can rebuild" survives on that
  condition and no other.
- **Not** in the docker image and **not** on the web read path. The web
  container reads `card_magnitude` from the corpus; it never opens `magic.db`.
  The file is still visible to every container through the `./data` bind mount,
  so `ingest all` (the compose `ingest` service) re-imports it. `cron` does
  not run it.
- **A frozen snapshot (2026-09-18).** The co-worker has moved on from the
  pipeline that produced it, so there will be no refreshed file in this shape.
  Anything built on it reads a table decksmith owns, behind one adapter.
- `decksmith ingest mechanics` reads the JSON readings (`card_reading`) into
  `corpus.sqlite.card_mechanic`: what each card wants, gives and is hostile
  to. See [`mechanics.md`](mechanics.md).
- **Forge rides inside it.** `magic.db`'s `forge_card` table holds Forge's
  card scripts (GPL-3), which `mechanics.crosscheck` and `decksmith mechanics
  crosscheck` read as a second annotator for `sweeps` only: nothing of them is
  stored but a 0/1. There is no separate Forge download; lose `magic.db` and
  this goes with it.
- What `magnitude` imports: quantities only, and only where nothing was assumed:
  `ADD_MANA`, `DRAW`, `GAIN_LIFE`, `CREATE_TOKEN`, and (since 2026-09-12, for `anthem`) `BUFF`. See `decksmith/magnitude.py`.
- What is **not** imported: its value model (`per_mana`, `per_horizon`,
  `per_gated`, `uses`, `toll`). It scores a card's own drawback as upside on
  846 cards and hardcodes a 5–6 turn game. `tests/test_magnitude.py` asserts
  those column names never appear in the read path.
- Its own error rate is measurable: `forge_compare` holds 24,957 agreement rows
  against Forge's card scripts over 15,407 cards: 93.8% on triggers, 99.8% on
  `ADD_MANA`, 77% on `GAIN_CONTROL`.
- Known hole: the ability build is truncated (runs b031/b032/b033 indexed
  156/13/6 of ~1000 each). 4,237 text-bearing cards have no parsed abilities,
  Deflecting Swat and Panharmonicon among them. The `_indexed` marker exists so
  these read as unknown rather than zero.

## E. Commander populations — precons and player decks

| Source | Status | Notes |
|---|---|---|
| `mtgjson.com/api/v5/DeckList.json` + `decks/<fileName>.json` | 200 | **Ingested**, monthly, and by `ingest all`. Since 2026-09-15 the index and every deck are fetched into memory BEFORE anything is deleted, and the run REFUSES (deleting nothing, logging `failed`) if fewer than 90% of the current count come back (`mtgjson.MIN_SHARE`; 171 against the 190 of that day) or fewer than 30 on an empty corpus; `--force` overrides. The delete and inserts are one transaction. Before that, a dead network left the corpus with 0 precons and exited 0, and every Commander page 500s with no precons to compare against. Every `type == "Commander Deck"` precon, as `deck.source='mtgjson_precon'`, `target_bracket=2`. Cards join by `scryfallOracleId`, with no name matching. One request per deck, 0.12s apart. The 2026-10-01 run fell inside the 09-25 → 10-08 outage, so the first scheduled run on record is 2026-11-01: `ok`, 198 decks (+8, none removed). |
| Archidekt `www.archidekt.com/api/decks/v3/` (search), `/api/decks/<id>/` | worked 2026-09-02 | **Ingested once, frozen.** `scripts/research/archidekt_index.py` and `archidekt_fetch.py` cached 1,500 deck payloads plus `_index.json` in `data/raw/archidekt/`. `scripts/ingest_archidekt.py` reads only that cache, as `deck.source='archidekt'`. It is not refreshed, on purpose: a re-fetch samples a different week and moves every band. Unofficial, undocumented API. |
| Moxfield | **403** | **Not used.** No public API: access is a user-agent whitelist requested from support, behind Cloudflare. Archidekt reaches the same population without asking. |
| EDHTop16, cEDH Decklist Database | not probed here | **Not used.** Both are bracket 5, so never the default Commander population. EDHTop16's REST API returns Moxfield URLs, not cards. |

Which population measures what (`audit.py`, `role_budget.py`): lands, ramp and
sources stay on the precons, because a player population moves those by about a
card. Role bands, curve, tutors, Game Changers and salt use the Archidekt decks. That
sample carries two selection effects no amount of fetching removes: users who
saved a deck that week, and only the finished fraction of those. Anything
printed from it has to say whose decks they are.

The Moxfield, cEDH and "more player decks for mana" decisions are recorded
with their reasons in `HANDOFF.md` → *Explicitly NOT recommended*.

## F. Outbound calls that are not corpus data

| What | Who calls it | Notes |
|---|---|---|
| jsDelivr: `tesseract.js@7.0.0`, `tesseract.js-core@7.0.0` (three LSTM cores), `@tesseract.js-data/eng@1.0.0` | the operator, once | `scripts/seed-scan-assets.sh` → `data/scan/` (9 files, 23MB on disk). The web app serves them at `/scan`, so the browser makes no CDN request. Without them the API reports `scan: false` and the UI shows no camera. Not in the image, not refreshed; versions pinned in the script. |
| Scryfall image CDN (the `image_normal` URLs) | the **browser** | The one external request the page makes: commander art on deck tiles (`web/app.py:424`) and the card scan in the card modal, loaded lazily. Offline, text and audits still work and the images do not. |
| LLM providers: Anthropic, plus the OpenAI-compatible chain in `advisor.OPENAI_COMPAT` (OpenAI, Groq, OpenRouter, DeepInfra, Together, Fireworks, Baseten, Hugging Face, Cerebras, or any `OPENAI_BASE_URL`) | the server only | Not a data source: the engine measures, the model explains. Keys and chain order are in `.env.example` Part 2. Annotation is Anthropic Batches only. |
| Doppler API | `entrypoint.sh`, at container start, when `DOPPLER_TOKEN` is set | Secrets only. See `docs/doppler.md`. |

## G. The annotation backup — the one thing no ingest can rebuild

`card_predicate` is a hand pass plus paid batch runs: every other table in the
corpus can be refetched, and this one cannot. Measured 2026-09-15, the active
version (v18) existed in **no backup at all** — the git-tracked
`data/annotations.json.gz` ends at v15 — so the cron line above now writes
`data/db/backup/annotations-latest.json.gz` every Sunday at 06:30 ET, inside the
bind mount.

- The CLI default is the same absolute path (`cli.ANNOTATIONS_BACKUP`). The old
  default was relative to the working directory, which inside a container wrote
  the export into the container's own filesystem.
- It writes a `.part` file and renames it, and **refuses an empty
  `card_predicate`**, so a broken run cannot replace the last good copy.
- It is one "latest" file on the **same disk as the corpus**. Getting a copy off
  this box is a host job, outside this repo, and it wants DATED copies: a
  slowly-corrupted table would otherwise overwrite the good copy within a week.
- **The tracked file is no longer stuck at v15.** Since 2026-12-10 it is written
  by `annotations ship`: the hand baseline (v2) and the active pass (v18) only,
  76,867 rows, nothing on a retired card. Until then it held 5 rows on retired
  `A-` cards, and a fresh install's import failed on them and loaded nothing
  ([operations.md](operations.md#shipping-card-roles-to-clones)).

## H. Arena card ids — what a Player.log's numbers are (probed 2026-10-16)

A Player.log names every card by Arena's `grpId` and nothing else
(`plans/brew-import.md` D52, D55). `arena_card` (sql/016, corpus) holds one
row per id; `decksmith/arenacards.py` builds it and its docstring holds the
rules. Names go through `names.py` like any pasted name; a name that does not
resolve keeps its row with `oracle_id` NULL and heals on a later refresh. In
order of trust:

| Source | Status | Use |
|---|---|---|
| Scryfall `arena_id` on `default_cards` | 200 (A) | **Ingested**, daily by `ingest arena-ids`, from the dump `ingest printings` already downloaded. Its oracle_id is taken as given. On the 2026-10-15 dump it named 19,807 ids but had none for 747 Historic-legal Arena cards (268 FRA), nor for Ancient Den or Drix Interlacer. Token printings carry arena ids too and are skipped. |
| 17lands `https://data.17landscapes.com/analysis_data/cards/cards.csv` (until 2026-11-24 `17lands-public.s3.amazonaws.com`, now 403 to everything) | 200, 1.8 MB, 27,423 rows, `Last-Modified` 2026-11-26 13:09 GMT (re-probed 2026-12-10; first probed 2026-10-16 on S3: 26,907 rows). The new host is the one 17lands' own index, `www.17lands.com/api/public_datasets`, names for every file. Same path, same eight columns | **Ingested**, daily by `ingest arena-ids`, cached as `data/raw/17lands-cards-<date>.csv` (the newest 3 kept). Columns `id,expansion,name,rarity,color_identity,mana_value,types,is_booster`; `id` is the Arena id. **It lists tokens beside cards** (1,287 rows, set code `T` + a set: `TMH2`, `TAKR`, `TOM1`) and Arena event objects (48, `ARENASUP`); both are left out, because 91 token rows otherwise resolved to real cards (an eternalize token is named "Adorned Pouncer"). It also lists 336 `A-` rebalances; 53 the corpus never held read as their originals. **Licence: CC BY 4.0** — see *Legal*. |
| Arena's `Raw_CardDatabase_*.mtga` (SQLite, 260 MB, in the client's `Downloads/Raw`) | read 2026-10-16 from Chris's copy | **By hand only**: `decksmith ingest arena-db <file>`. Opened read-only, reduced to rows for ids the daily sources lack, never copied or kept. 25,823 non-token ids; it added 203 the other two lack (OM1's renamed printings among them). |

Measured 2026-10-16 on a copy of the corpus after all three: **25,747 of
Arena's 25,823 non-token ids are named** (Scryfall 19,801, 17lands 5,743,
Arena's database 203). 23 are names the corpus does not hold yet (Alchemy
`106xxx` cards, Arena-only starter cards, "Start", ability templates) and 53
are Arena objects that are not cards (`ArenaSUP` 49, `WC` 4). **All 153 ids in
Chris's first Player.log are named** (Scryfall 136, 17lands 17) — the 17 it
left unread, his own Ancient Den, Drix Interlacer and SLD basics among them,
with no database upload needed.

**17lands' file has not changed since.** Its `Last-Modified` still reads
2026-10-16: the daily job logs `cached: 17lands-cards-2026-10-16.csv` (cron log,
2026-11-20), and that is the only copy in `data/raw/`. So an Arena id from a set
after Reality Fracture is named only once Scryfall's dump carries it, or by an
`ingest arena-db` upload. On 2026-11-20 `arena_card` held 25,574 ids, 23 of
them unnamed.

## I. A member's own Arena log — the only Bo1 data there is (since 2026-11-04)

Not fetched: uploaded. A member sends MTGA's `Player.log` (and
`Player-prev.log`) from the Match log page (`POST /api/mtga/log`), or the
operator runs `decksmith --user <name> arena add <folder or files>`, which takes
the same path (`arenalog.upload`). `plans/brew-import.md` D47–D57 and
`plans/game-memory.md` hold the decisions; `decksmith/arenalog.py`'s docstring
holds the traps.

- **The log is never kept** (D50). It is parsed in memory into the member's own
  file: `arena_match` (one row per match, with the exact 60 played),
  `field_deck` (one per opponent, "your field"), `arena_upload`, and the game
  record (`arena_game`, `arena_turn`, `arena_event`, `arena_board`). Account
  id, display names and paths never leave `parse`.
- **Card ids** are Arena `grpId`s, named through `arena_card` (H) when read,
  so an id the corpus cannot name today is named after a refresh.
- **It needs Detailed Logs on** (MTGA: Options → Account → Detailed Logs). A
  log without game data reads as no new matches, and the upload says why
  under its result line on the Match log (found 2026-11-15 on a new MacBook).
- Nothing in `cron` reads it; `arena recount` only re-counts notes over what
  uploads already wrote.

## Legal
Card data/text usable under WotC Fan Content Policy; card **images** are restricted.
Review before anything public or commercial. Specifically:

- The page hotlinks Scryfall's scans and says so ("Card images and prices come
  from Scryfall.", `webapp/src/components/DeckCards.svelte:234`). No Fan Content
  Policy notice appears anywhere in `webapp/src`.
- **17lands' public datasets are CC BY 4.0** (checked 2026-10-16): the Public
  Data page, rendered by JavaScript and read from its bundle, says *"Unless
  otherwise noted, these data sets are licensed under a Creative Commons
  Attribution 4.0 International License"*, and its "Card Lists" section, where
  `cards.csv` is listed, notes no exception. Attribution: card ids from
  17Lands (17lands.com), CC BY 4.0. Only ids and names are taken (H).
- MTGODecklistCache declares no licence (C). The licences of MTGOFormatData,
  Commander Spellbook's export and Archidekt's API have not been checked.
- `magic.db` is a co-worker's private artifact. Do not redistribute it.
- tesseract.js and its English model are Apache-2.0.
