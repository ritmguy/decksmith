# Data sources

Probed 2026-08-31; Arena re-probed 2026-09-04; `magic.db` added 2026-09-11.
**Last verified against the code: 2026-09-15.**

Two pipelines: card metadata (solved) and metagame (fragile). A row's *Status*
is what the URL returned on its probe date. Whether the code still **uses** the
source is said in the row, and that part is the one that goes stale.

Counts are not written here. `decksmith corpus status` prints them live.

## Refresh: `crontab` is the truth

Only the `cron` compose service refreshes anything on its own (supercronic, uid
1000, America/New_York). Every run writes a row to `corpus.sqlite.ingest_log`
(timestamps in UTC), and the Corpus page reads that table.

| Job | When (ET) | Source |
|---|---|---|
| `ingest printings` | daily 04:15 | Scryfall `default_cards` (prices) |
| `ingest oracle` | Sun 04:40 | Scryfall `oracle_cards` |
| `meta ingest modern` / `standard` | daily 05:10 / 05:25 | MTGODecklistCache, current month |
| `meta classify modern` / `standard` | daily 05:40 / 05:45 | MTGOFormatData, re-fetched every run |
| `ingest combos` | Sun 06:00 | Commander Spellbook local file (see B: broken until 2026-09-15). |
| `annotations export` | Sun 06:30 | `card_predicate` → `data/db/backup/annotations-latest.json.gz` (G) |
| `ingest precons` | 1st of month 07:00 | MTGJSON |

Nothing else is scheduled. `magic.db` has no upstream (D), the Archidekt sample
is frozen on purpose (E), and AtomicCards, the Scryfall catalogs and the
scanner assets were one-off fetches (A, F).

**A stopped `cron` is now visible.** `corpus.cron_health()` returns
`{last_ok_at, stale}` in `/api/corpus`, stale meaning no `ok` row from a
scheduled source in 36 hours, and the Corpus page says so in one plain
sentence. `ingest_log` cannot tell a scheduled run from a by-hand one, so the
proxy is the latest `ok` row from a source this crontab schedules
(`corpus.SCHEDULED`, held against this file by a test; `magnitude` is excluded
because only a person runs it). Measured against the real log: the 2026-09-04
outage was a 7d 22.5h gap between scheduled `ok` rows against a normal maximum
of 22.5h, so 36h separates them cleanly. The known gap: running a scheduled
source by hand during an outage hides it for up to 36h. Deliberately NOT in
`/healthz` — a cron outage must not restart-loop `web`.

## A. Card metadata — Scryfall is authoritative

| Endpoint | Status | Use |
|---|---|---|
| `api.scryfall.com/bulk-data` | 200 | Index of dumps. Read on every `ingest oracle` / `ingest printings`; the dump's `updated_at` goes to `ingest_log`. |
| ↳ `oracle_cards` (25MB gz) | 200 | Gameplay entities + errata. **Ingested**, weekly. Also carries `game_changer` and `edhrec_rank`. |
| ↳ `default_cards` (78MB gz) | 200 | Every print, set, rarity, prices. **Ingested**, daily. Also the source of `printed_name` (name-resolution pass 3), of the `image_normal` URLs the browser loads (F), and of `printing.released_at` — which is how `legality.unreleased` tells a previewed card from an illegal one. **It carries previews**: Reality Fracture was complete in the corpus on 2026-09-21, 11 days before release. |
| ↳ `rulings` | — | Judge rulings. **Not used.** |
| ↳ `all_cards` | — | All languages. **Not used.** |
| `api.scryfall.com/sets` | 200 | 1049 sets incl. **future** `released_at`, a possible new-print early warning. **Not used.** |
| `api.scryfall.com/cards/search` | 200 | Targeted pulls (`set:xyz`) on release day. **Not used.** |
| `api.scryfall.com/catalog/*` | 200 | Keyword abilities, creature types, land types, ability words. **Fetched by hand once** (2026-08-31) into `data/raw/catalog/`, and no command refreshes it. Only `decksmith/predicates.py` reads it (`creature-types.json`, for tutor classification), and today only the tests import that module. |
| `mtgjson.com/api/v5/AtomicCards.json` | — | `card.salt` (`edhrecSaltiness`) and `card.leadership`, which Scryfall lacks (`sql/003_atomic.sql`). **Loaded once**, 2026-08-31, from `data/raw/AtomicCards.json.gz`. No code in the repo reads it now, so a card added since carries NULL salt and the audit's salt sum skips it. |

MTGJSON's precon decklists are a population, not card metadata. They are in E.

Cadence: see the table above. Each run downloads a dump only when its date is
new (cached as `data/raw/<type>-<date>.jsonl.gz`) and re-ingests either way.
Nothing prunes `data/raw/`, so every new `default_cards` date leaves another
~78MB file behind.
Etiquette: descriptive User-Agent, bulk files not per-card loops.

## B. Combos & synergy priors

| Source | Status | Notes |
|---|---|---|
| Commander Spellbook bulk variants export | — | **Ingested from a local file.** `ingest combos` streams `data/raw/cs_variants.json` (618MB, downloaded by hand 2026-08-31). No code downloads it, and the download URL is not recorded in the repo. |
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
same day (108,573 combos, 383,152 card links). What remains true: even a working
run only re-reads the 2026-08-31 file, because nothing downloads a new one.

## C. Metagame / decklists / SIDEBOARDS — resolved (re-probed 2026-08-31)

EDHREC is **not** a source here: it is Commander-only, and Commander has no
sideboards. Sideboard data lives in constructed tournament results.

**Use `brossignol/MTGODecklistCache`**, a maintained fork. Upstream is dead.

| Source | Status | Notes |
|---|---|---|
| `Badaro/MTGODecklistCache` (upstream) | **stale** | Last push 2025-06-10, 14 months old. Do not use. |
| `brossignol/MTGODecklistCache` | **live** | **Ingested**, daily. `meta ingest <fmt>` reads only `Tournaments/mtgo.com_limited_data/YYYY/MM/`, keeping files whose name *starts* with the format. Each run makes 3 unauthenticated GitHub API calls (head commit, year listing, month tree) and fetches the decklists from `raw.githubusercontent.com`, which does not count against the 60/hour API budget. |
| `Jiliac/MTGODecklistCache` | live-ish | Pushed 2026-07 when probed. Named `BACKUP_REPO` (`metagame.py:27`) but **nothing calls it**, so there is no failover. `metagame.verify()`'s docstring records that it no longer carries current files. |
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

### Arena formats — no viable metagame source (probed 2026-08-31 and 2026-09-04)

Closed twice. `plans/INDEX.md` says not to re-open it without a new source.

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
  with a WotC-curated archetype name in `subtitle`. Arena Championship 12 (May
  2026) parsed to 109 Historic decks, all 60/15, and every card name resolved
  through the shared resolver (then `metagame._name_index()`, now `names.index()`). **Not ingested: no code reads it.**
  Limits: Bo3 only, and **no Bo1 list exists anywhere**. The weekly Historic
  ranked lists were discontinued after 2021, so Historic is event snapshots,
  not a feed. magic.gg publishes no W/L.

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
| `mtgjson.com/api/v5/DeckList.json` + `decks/<fileName>.json` | 200 | **Ingested**, monthly, and by `ingest all`. Since 2026-09-15 the index and all 190 decks are fetched into memory BEFORE anything is deleted, and the run REFUSES (deleting nothing, logging `failed`) if fewer than 90% of the current count come back — 171 against the live 190 — or fewer than 30 on an empty corpus; `--force` overrides. The delete and inserts are one transaction. Before that, a dead network left the corpus with 0 precons and exited 0, and every Commander page 500s with no precons to compare against. Every `type == "Commander Deck"` precon, as `deck.source='mtgjson_precon'`, `target_bracket=2`. Cards join by `scryfallOracleId`, with no name matching. One request per deck, 0.12s apart. `ingest_log` has no `precons` row yet; the first scheduled run is 2026-10-01. |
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
| Scryfall image CDN (the `image_normal` URLs) | the **browser** | The one external request the page makes: commander art on deck tiles (`web/app.py:267`) and the card scan in the card modal, loaded lazily. Offline, text and audits still work and the images do not. |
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

## Legal
Card data/text usable under WotC Fan Content Policy; card **images** are restricted.
Review before anything public or commercial. Specifically:

- The page hotlinks Scryfall's scans and says so ("Card images and prices come
  from Scryfall.", `webapp/src/components/DeckCards.svelte:220`). No Fan Content
  Policy notice appears anywhere in `webapp/src`.
- MTGODecklistCache declares no licence (C). The licences of MTGOFormatData,
  Commander Spellbook's export and Archidekt's API have not been checked.
- `magic.db` is a co-worker's private artifact. Do not redistribute it.
- tesseract.js and its English model are Apache-2.0.
