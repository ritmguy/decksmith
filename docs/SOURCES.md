# Data sources

Probed 2026-08-31. Two pipelines: card metadata (solved) and metagame (fragile).

## A. Card metadata — Scryfall is authoritative

| Endpoint | Status | Use |
|---|---|---|
| `api.scryfall.com/bulk-data` | 200 | Index of dumps. Poll daily, compare `updated_at` vs `ingest_log`. |
| ↳ `oracle_cards` (25MB gz) | 200 | Gameplay entities + errata. **Ingested.** |
| ↳ `default_cards` (78MB gz) | 200 | Every print, set, rarity, prices. **Ingested.** |
| ↳ `rulings` | — | Judge rulings; useful to disambiguate predicates. |
| ↳ `all_cards` | — | All languages. Only if non-English needed. |
| `api.scryfall.com/sets` | 200 | 1049 sets incl. **future** `released_at` → new-print early warning. |
| `api.scryfall.com/cards/search` | 200 | Targeted pulls (`set:xyz`) on release day before bulk refresh. |
| `api.scryfall.com/catalog/*` | 200 | **Ontology seed** — canonical keyword-abilities, creature-types, land-types, ability-words. |
| `mtgjson.com/api/v5/Meta.json` | 200 | Optional. Mostly redundant w/ Scryfall; has foreign data + purchase URLs. |

Cadence: card data updates as needed, prices daily. One poll/day of `/bulk-data` is enough.
Etiquette: descriptive User-Agent, bulk files not per-card loops.

## B. Combos & synergy priors

| Source | Status | Notes |
|---|---|---|
| `backend.commanderspellbook.com/variants/` | 200 | **Works.** Curated combo corpus — the combo-graph head start. Paginated. |
| `json.edhrec.com/pages/...` | 200 | Unofficial, no ToS guarantee. Inclusion rates per commander. Cache hard, be polite. |

## C. Metagame / decklists / SIDEBOARDS — resolved (re-probed 2026-08-31)

EDHREC is **not** a source here: it is Commander-only, and Commander has no
sideboards. Sideboard data lives in constructed tournament results.

**Use `brossignol/MTGODecklistCache`** — a maintained fork. Upstream is dead.

| Source | Status | Notes |
|---|---|---|
| `Badaro/MTGODecklistCache` (upstream) | **stale** | Last push 2025-06-10, 14 months old. Do not use. |
| `brossignol/MTGODecklistCache` | **live** | Pushed daily. Live path `Tournaments/mtgo.com_limited_data/YYYY/MM/DD/`. |
| `Jiliac/MTGODecklistCache` | live-ish | Pushed 2026-07. Backup fork. |
| mtgo.com/decklists | 200 | Official HTML, no API. |
| mtgtop8.com | 200 | HTML scrape. |
| mtggoldfish.com | 200 | HTML scrape. |
| melee.gg direct | **403** | But melee data is mirrored inside the cache repo. |
| mtgdecks.net | **403** | Blocked. |
| Moxfield API | **403** | Still blocked. Do not build on it. |

### What the cache actually contains

Verified against a Modern Challenge 64 from 2026-08-30:

- `Tournament`, `Decks`, **`Rounds`**, **`Standings`** — match results, not just lists
- Each deck: `Player`, `Result`, `AnchorUri`, `Mainboard` (60), **`Sideboard` (15)**
- Cadence: 3–6 Modern events per day; live path covers 2024–2026
- `melee.gg` mirrored and current to 2026; `topdeck.gg` to 2025

`Rounds` and `Standings` matter more than the lists. Sideboarding is optimised
against a *weighted opponent field*, and win-rate-by-matchup is what weights it.

**Licence: none declared.** Fine for personal analysis; do not redistribute the
data or bake it into a public image. Pull at runtime, cache locally.

**Risk now:** a single volunteer-maintained fork. Mitigate by keeping ingest
behind one interface and recording the upstream commit SHA with each pull, so a
stall is detectable rather than silent.


## D. Parsed card abilities — `magic.db`, and it has NO upstream

| Source | Status | Notes |
|---|---|---|
| `data/db/magic.db` | **local file only** | 544MB SQLite from a co-worker, received 2026-09-11. 34,566 playable cards parsed into structured abilities. **Cannot be re-downloaded, re-probed or regenerated** — the pipeline that produced it is not ours. |

**This is the most important row in this file, because it is the one that will
be forgotten.** Every other source here can be re-fetched from a URL. This one
cannot. If `data/db/magic.db` is lost, `card_magnitude` cannot be rebuilt and
the only remedy is asking the co-worker again.

- Treated as an ingest **input**, not a product: `decksmith ingest magnitude`
  reads it into `corpus.sqlite.card_magnitude`, so the derived table is
  rebuildable for as long as the file is present. `db.py`'s rule that the
  corpus holds "everything `decksmith ingest` can rebuild" survives on that
  condition and no other.
- **Not** in the docker image and **not** in the deploy path. The web container
  reads `card_magnitude` from the corpus; it never opens `magic.db`.
- What is imported: quantities only, and only where nothing was assumed —
  `ADD_MANA`, `DRAW`, `GAIN_LIFE`, `CREATE_TOKEN`. See `decksmith/magnitude.py`.
- What is **not** imported: its value model (`per_mana`, `per_horizon`,
  `per_gated`, `uses`, `toll`). It scores a card's own drawback as upside on
  846 cards and hardcodes a 5–6 turn game. `tests/test_magnitude.py` asserts
  those column names never appear in the read path.
- Its own error rate is measurable: `forge_compare` holds 24,957 agreement rows
  against Forge's card scripts over 15,407 cards — 93.8% on triggers, 99.8% on
  `ADD_MANA`, 77% on `GAIN_CONTROL`.
- Known hole: the ability build is truncated (runs b031/b032/b033 indexed
  156/13/6 of ~1000 each). 4,237 text-bearing cards have no parsed abilities,
  Deflecting Swat and Panharmonicon among them. The `_indexed` marker exists so
  these read as unknown rather than zero.

## Legal
Card data/text usable under WotC Fan Content Policy; card **images** are restricted.
Review before anything public or commercial.
