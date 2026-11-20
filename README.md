<div align="center">

# 🪨 Whetstone

**Paste a decklist. Get told the truth about it.**

Whetstone audits Commander, Modern, Standard and Historic decks against measured reality — every card annotated by role, baselines drawn from WotC precons, player-built Commander decks and a real tournament field, Karsten mana math — and says what it found in plain words, under the commander's own art. It doesn't guess, and it doesn't flatter.

[![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab.svg?logo=python&logoColor=white)](https://python.org)
[![Svelte 5](https://img.shields.io/badge/svelte-5-ff3e00.svg?logo=svelte&logoColor=white)](https://svelte.dev)
[![Docker Compose](https://img.shields.io/badge/docker-compose-2496ED.svg?logo=docker&logoColor=white)](compose.yaml)

<br>

![A deck page — commander art banner, a stat strip with a verdict and a population under every number, the mana curve, and the sheet in type columns with edit controls](docs/images/deck-page.png)

<sub>A deck page: the commander's art band up top; every number carries a verdict — *typical*, *above*, *below* — and the population it was measured against (mana against the precons; curve, salt and tutors against player-built decks); then the mana curve and the sheet laid out the way a deck sheet reads, every row editable in place. *Findings, upgrades and Ask live one tab away.*</sub>

</div>

---

## ✨ What it does

- 🃏 **Any decklist pastes in** — Moxfield sections, Arena `(SET) 123` suffixes, MTGO `SB:`, Archidekt markers, or a plain `1 Sol Ring` per line. Typos are reported **by name**, never swallowed, and a nameless deck names itself after its commander.
- 📷 **Scan cards with a phone** — point the camera at a card and it reads the *name*: OCR runs in the browser and only a string reaches the server, matched against the closed set of playable card names. It refuses rather than guesses — measured on 150 real cards, 111 accepted, none wrong -- and the query is capped at 40 characters before matching, which took a garbage 280-character read from 13.0s to 0.8s (2026-09-15). Needs HTTPS and the assets `seed-scan-assets.sh` fetches.
- 🖼️ **The commander leads** — portrait tiles on the deck list, an art-band banner on every deck page, names set in engraved lapidary capitals. Your pod says "my Aurelia deck"; the app agrees.
- ✏️ **Edit in place** — a `− n +` stepper on every row that knows its zone, so the commander can change and the sideboard can grow; a first-class swap (`⇄`: one request, one audit); add by name; rename; delete. **Update from list** diffs a pasted list against the deck and shows every change before applying it, because there is no undo. **Export** shows the list in the dialect every deck site reads.
- 🩺 **A three-layer audit** — *what we noticed*, *how it measures up*, *suggested fixes*. Every finding renders as one of exactly four shapes, and the deck re-audits the moment a card changes — the findings badge moves while you edit — and every check is kept, so the page says what appeared and what was fixed since the one before.
- ⚖️ **Every format judged by its own population** — a Commander deck's mana against WotC's precons, and its curve, salt, tutors and role bands against player-built decks, because precons are built to a price and deliberately light on tutors and salt; Modern, Standard and Historic against the ingested tournament field, per archetype where the archetype is deep enough. Every number on the strip carries a verdict and names its population. A Modern deck's 22 lands are measured against Modern, not called "24 short" of a Commander baseline; a format with no population says so rather than borrowing one; and brackets, salt and commander findings do not fire where they mean nothing.
- 📏 **Band meters, not vibes** — each role's count drawn against the band its population sets — the middle 60% of player-built Commander decks, or p10–p90 of a constructed deck's archetype — so "too few" reads as *distance*. Where it can be measured the row also says how much (`ramp` · `9 mana from 6 · 7 another way, 2 unknown`), and an unmeasured card is unknown, not zero. Castability is Karsten colored-source math over sources that count *copies* and *fetchlands*.
- 💰 **Upgrades that know your collection** — an exact knapsack over budget *and* deck slots, bracket-ceilinged, where cards you already own cost nothing. A collection arrives as a ManaBox export, loaded from the CLI; there is no upload in the web yet.
- 🧭 **The field** — a real tournament metagame, months deep in Modern and Standard, plus Historic from magic.gg's official event lists, which is one event so far (2026-11-20; `decksmith corpus status` prints what is ingested right now): who you'll sit across from, what sideboards want, and what you could run in your colours. Tap an archetype for one real list of it, ready to import. **Your field** is the decks *you* face, named by you or read from your Arena log. The **Command Zone** lays the Commander yardstick itself out, precon against player, statistic by statistic.
- 💬 **Ask the deck anything** — a chat tab grounded in *this* deck's own audit. It answers with the engine's numbers and says so when the data cannot answer; it can look things up in the corpus as it goes — legality, price, roles, rules text — rather than recall them, but it never writes: a change it settles is handed to Brew. Every finding carries an **Explain this** button that hands the question straight to it.
- 🏗️ **Brew a deck with the model** — Commander or 60-card, from an idea, a card, a pasted list or one of your decks. The model pencils cards in batches and the engine **checks every one before it is pencilled** — the name resolved against the corpus, **format legality**, copy limits, colour identity and deck size — then measures the draft every turn; you keep or strike. Hallucinated cards fail exactly like typos. **Build the rest** fills the empty slots with budget and bracket as hard limits, and **Apply** writes the result back to the deck it came from, after showing what comes in and goes out. (Build, the one-shot builder, retired into Brew on 2026-11-05.)
- 🎮 **A match log from MTG Arena** — upload MTGA's own `Player.log` and Whetstone keeps your matches: the list you played, the deck you faced, and each game turn by turn. The model can review a game on a press and turn what it noticed into notes, which the engine then counts against your games rather than taking on the model's word. It is the only Bo1 data there is.
- 🔐 **Accounts for a pod** — a name and a password; your decks are yours alone. Sign-up on `/login` is closed unless `DECKSMITH_SIGNUP=open` (2026-11-18); otherwise the operator makes each account from the shell. Every `/api/` route sits behind a signed session, enforced by a middleware rather than remembered per route. Model usage is logged per member, in tokens, and admins get a usage page.
- ❓ **Help where you are** — a `?` in the nav explains the page you are on in plain words, with live examples, and opens the full guide.
- 🔬 **Corpus QA in the open** — the annotation run in use scores itself against a 5,843-card hand baseline (micro-F1 **0.908**), with disputed and missed cards browsable per role, and the Corpus page says when each source last refreshed.
- 📱 **Phone-ready at the game shop** — fonts, the UI bundle and the scanner's OCR are served from this host. The one outside request is card imagery from Scryfall's CDN: commander art on tiles and banners, and a card's scan when you open it.

## 📚 Documentation

| | for | what it covers |
|---|---|---|
| [`docs/guide/`](docs/guide/) | players | the plain-language guide, also shown in the app under `?` and at `/guide` |
| [`docs/accounts.md`](docs/accounts.md) | operator | accounts, sessions, the admin usage page, resetting a password |
| [`docs/measurement.md`](docs/measurement.md) | operator, developer | formats, populations, the stat strip, role bands, archetypes, caches |
| [`docs/deck-editing.md`](docs/deck-editing.md) | developer | import dialects, the editor's vocabulary, update-from-list, export, runs |
| [`docs/ask-and-builder.md`](docs/ask-and-builder.md) | operator, developer | Ask, Explain, providers, usage logging, guardrails; the deck builder, retired into Brew 2026-11-05 |
| [`docs/brew.md`](docs/brew.md) | developer | Brew: building a deck with the model over many turns, its tools and checks, Build the rest, Apply |
| [`docs/card-scanner.md`](docs/card-scanner.md) | operator, developer | the camera pipeline, its thresholds and why, running it |
| [`docs/magnitude.md`](docs/magnitude.md) | developer | "how much" quantities from `magic.db`, and the disagreement queue |
| [`docs/mechanics.md`](docs/mechanics.md) | developer | what a card wants, gives and is hostile to; a deck's themes and a card's fit |
| [`docs/SOURCES.md`](docs/SOURCES.md) | operator | every external source, how it arrives, and its refresh schedule |
| [`docs/ANNOTATION_RULINGS.md`](docs/ANNOTATION_RULINGS.md) | developer | how edge cases in the role taxonomy were ruled |
| [`docs/doppler.md`](docs/doppler.md) | operator | optional secret injection at container start |

## 🧱 The stack

A **Svelte 5 SPA** (Vite + TypeScript, in `webapp/`) over a **FastAPI JSON API** (`web/app.py`) over a **pure-Python engine** (`decksmith/`) over **SQLite**. Each layer only looks down:

- the engine **never imports a web framework** — the CLI and the API are thin adapters over the same functions;
- every API read opens the corpus **read-only**, enforced by test, so no handler bug can touch shared card data;
- isolation is **structural** — one SQLite file per person, and another person's decks are unreachable because their file is not attached, not because a filter was remembered. The signed-in session is the only thing that picks the file: no request parameter names another member.

No host Node needed: `./build-npm.sh` runs npm in a container (the smartclaw pattern), and the Docker build compiles the UI in its own stage. `svelte-check` runs first in both, so a type error fails the build.

## 🚀 Run it

```sh
cp .env.example .env                    # bind address, and a key if you want the LLM features
./scripts/seed-scan-assets.sh           # ONCE: the card scanner's 9.5MB of
                                        # browser assets, onto the data mount
docker compose up -d --build web cron   # BOTH: they share one image -- see below
docker compose logs web --tail 20
docker compose run --rm ingest          # ONCE, by hand: cards, printings, Arena card
                                        # ids, precons, combos, magnitudes, mechanics.
                                        # Not everything -- see
                                        # "Not everything in the corpus is rebuildable"
```

**`web` alone refreshes nothing.** The data ages out unless the `cron` service
is up: it runs **supercronic** (`entrypoint.sh cron`) on `America/New_York`,
which is what re-pulls Scryfall, re-ingests the metagame, re-resolves card
names, and re-audits every deck whose findings the new data has made stale
(hourly; the web app does it once more at startup). A deploy that brings up `web` and stops there serves a corpus frozen on
the day it was built — and nothing on the page says so. `web` and `cron` run the
same image, so rebuilding for `web` alone leaves `cron` on yesterday's code until
it is recreated: name both. `DOPPLER_TOKEN` is how the services get their
secrets when Doppler is used; see [`docs/doppler.md`](docs/doppler.md).

`.env.example` documents the variables the code reads, in three parts: what
Compose itself uses, what is passed **into** the containers, and what is host
CLI only. That last part matters — a path set in `.env` does not reach a
container unless `compose.yaml` names it. It has fallen behind: checked
2026-11-20, seven variables the code reads are in neither file
(`DECKSMITH_SIGNUP`, `DECKSMITH_REVIEW_EFFORT`, `DECKSMITH_NOTE_WRITER_MODEL`,
`DECKSMITH_NOTE_CHECKER_MODEL`, `DECKSMITH_CHAT_CUTOFF`,
`DECKSMITH_MECHANICS_EFFORT`, `DECKSMITH_SCAN_ASSETS`), so they reach a
container through Doppler only. With no API key set, `advisor.
available()` is false, the API reports `llm: false`, and the UI renders no LLM
affordances at all; nothing breaks, the features simply are not there.

**Accounts.** Every page is behind a sign-in. Sign-up on `/login` is closed
unless `DECKSMITH_SIGNUP` is `open` (2026-11-18; a missing or mistyped value
reads as closed), so on first run make the account from the shell, then make it
an admin — there is deliberately no web path to that:

```sh
docker compose run --rm decksmith user add <name>     # asks for a password
docker compose run --rm decksmith user admin <name>
```

Opened, sign-up takes anyone who can reach the page, so `DECKSMITH_BIND` is the
gate on who that is; bound to `0.0.0.0`, that is the LAN as well as the
tailnet. The app speaks plain HTTP, so a password crosses a LAN in
the clear where the tailnet path is WireGuard. A forgotten password is reset with
`user passwd <name>`, which signs that member out everywhere else. Sessions are
signed with `data/db/session.key`, made once; delete it and everyone is signed
out. A user file made before accounts has no password and cannot sign in until
`user passwd` gives it one. Details: [`docs/accounts.md`](docs/accounts.md).

**The camera needs HTTPS.** Browsers expose it only in a secure context, so over
`http://` the scanner explains itself instead of opening. Put HTTPS in front of
`:8811` — on a tailnet, `tailscale serve` does it.

Frontend development without touching the host:

```sh
./build-npm.sh install                  # deps -> webapp/node_modules
./build-npm.sh run build                # svelte-check, then vite build -> web/dist
```

The image holds only code; the corpus lives on a **bind mount** of `./data`, shared with the host CLI so there is exactly one copy of the truth.

> Whetstone is a real Urza's Saga artifact — named in the Moxfield/Scryfall tradition of naming tools after cards. The display name is Whetstone; the engine, CLI, package and image all remain `decksmith`.

## ⌨️ Usage

`decksmith` below means `.venv/bin/python -m decksmith` on the host, or
`docker compose run --rm decksmith` in a container. Bare, it prints every command.

```sh
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt

decksmith corpus status                     # live counts -- the numbers this file won't carry
decksmith ingest all                        # Scryfall + Arena card ids + precons + combos + magnitudes + mechanics
decksmith ingest arena-db <Raw_CardDatabase_*.mtga>  # by hand: Arena's own ids, for the few the daily sources lack
decksmith meta ingest 2026 8 standard       # one month of a field; no date = this month
decksmith meta ingest historic              # magic.gg's Historic events, the last 12 months
decksmith meta classify standard            # archetype definitions + labels (never Historic:
                                            # its decks keep WotC's own names)
decksmith sideboard field                   # what the metagame is
decksmith sideboard profile Eldrazi         # what one archetype sideboards

decksmith user list                         # members, deck counts, admin / no-password flags
decksmith user add <name>                   # a member from the shell; asks for a password
decksmith user passwd <name>                # reset a password; signs them out everywhere else
decksmith user admin <name> [off]           # the usage page

decksmith --user <name> import collection.csv       # ManaBox export: collection + its decks
decksmith --user <name> decks                       # ids
decksmith --user <name> audit [deck_id]             # all layers, in the terminal
decksmith --user <name> upgrade <deck_id> 25 --bracket 3
decksmith --user <name> commander <deck_id> "<card name>"
decksmith --user <name> mechanics <deck_id>               # what the deck wants and supplies; its themes
decksmith --user <name> mechanics fit <deck_id> "<card>"  # how well a card suits THIS deck
decksmith --user <name> arena add <folder or Player.log>  # MTGA logs, exactly as the web upload
decksmith arena recount                     # every member's notes re-counted; queries only

decksmith annotate estimate                 # LLM cost before you spend
decksmith --user <name> annotate decks      # needs ANTHROPIC_API_KEY
decksmith annotations export [file]         # back up what ingest cannot rebuild
                                            # default: data/db/backup/annotations-latest.json.gz
decksmith magnitude                         # where magic.db and the annotations disagree
```

`--user` can be left off while one member exists; after that the CLI refuses to
guess whose decks you mean. A second member has existed since 2026-11-17.

## 🗺️ Shape

```
decksmith/            pure engine. MUST NOT import a web framework.
  cli.py              `decksmith <command>`; `__main__.py` runs it
  db.py               shared corpus + one file per member; both migrations; corpus_epoch
  auth.py             passwords (scrypt), stateless signed sessions, admin -- stdlib only
  usage.py            model usage per member, in tokens; the one reader of every file
  formats.py          format rules as data; get() refuses to guess; slots() is the one answer
  cards.py            one answer to "is this a land" (a transform back face is not)
  scryfall.py         bulk ingest (gzipped JSONL); upserts so annotations survive
  mtgjson.py          WotC precons -- the labelled bracket-2 Commander population
  spellbook.py        Commander Spellbook combos, streamed from a local dump
  metagame.py         tournament ingest; reresolve() heals stored names as the index improves
  magicgg.py          the Historic field, from magic.gg's official event lists
  names.py            card name -> oracle_id: the ONE resolver every decklist goes through
  archetypes.py       archetype classification from MTGOFormatData's rule DSL
                      (colours from the main deck only, since 2026-11-05)
  arenacards.py       Arena card ids -> cards (`arena_card`), for reading a Player.log
  predicates.py       rule-based annotation (v1): the deterministic baseline
  roles.py            the role taxonomy the LLM pass is asked for
  annotate.py         LLM role annotation, sync + Batches; Anthropic-native by design
  evaluate.py         scores a prompt against the hand pass before paying for the corpus
  annotation_agreement.py  LLM annotations against the rule baseline
  corpus.py           the annotations browsed for judging, plus source freshness
  magnitude.py        how MUCH a card does, from magic.db; unmeasured is unknown, not zero
  mechanics.py        what a card WANTS and GIVES, from magic.db's JSON; themes need a population
  mechanics_read.py   our own paid reading pass for cards magic.db never read
  role_names.py       what a PLAYER calls each role (role_names.json, which the SPA reads too)
  cardtext.py         a card's rules text and cost as a person reads them, faces included
  audit.py            diagnosis + measurement -> typed findings; per-format baselines
  legality.py         format legality and copy limits: the one check, for audit and Brew
  findings.py         finding evidence normalised into four renderable shapes
  coherence.py        commander plan support; shroud anti-synergy
  mana.py             Karsten colour-source math
  role_budget.py      role counts against population bands
  copies.py           copies needed to see one by turn N (kept deliberately)
  combos.py           combo completion, priced, colour-legal, bracket-ceilinged
  manafix.py          mana-base repair: a priced land list
  upgrade.py          the collection-aware knapsack over budget and slots
  sideboard.py        field weights, profiles, lift, role demand, colour plan
  fieldlist.py        one real list behind a field archetype, to read or import
  field.py            the member's own field: the decks they face, tidied by hand
  manabox.py          ManaBox CSV import, joined on Scryfall ID
  edit.py             deck mutation, swap, paste-diff, decklist parse + export
  versions.py         deck history as snapshots; compare.py diffs two decks or versions
  sheet.py            type groups + curve, shared by the web and the advisor
  scanner.py          an OCR'd title -> a card name, refusing rather than guessing
  advisor.py          Ask and Explain; the Provider seam; whole_turn retries down the chain
  turn.py             the ONE tool loop: Brew (every frame) and Ask (read-only tools)
  brew.py             Brew: a deck built WITH the model; Build the rest; Apply
  tools.py            what the model can look up, and propose, during a turn
  measure.py          a deck measured as one dict, for the Brew model and Compare
  reach.py            where a card can live, and finding cards by what they do
  shortlist.py        real cards per role for a model to build from
  manabase.py         the land base a 60-card draft's own spells ask for
  wildcards.py        what a deck costs on Arena, in wildcards
  arenalog.py         MTGA's Player.log -> matches, the decks played, your field
  arenagame.py        one Arena game, turn by turn, from the same log
  gamereview.py       one recorded game reviewed by the model, on a press
  gamenotes.py        notes about your games that the ENGINE counts, never the model
web/app.py            FastAPI JSON API + session gate; serves the built SPA
web/static/           self-hosted fonts
webapp/               Svelte 5 SPA (Vite + TS); builds into web/dist
  src/pages/          Decks, Deck, Brew, Compare, Sideboard, MatchLog, CommandZone,
                      Corpus, CorpusRole, Login, Account, Admin, Guide
  src/components/     the four finding shapes; deck cards, swap, paste, export and
                      import dialogs; Scanner, AskDeck, DeckPanel, Upgrade, help;
                      brew/ (the Brew workspace and the MTGA upload); the Match
                      log's stats, notes and game review
  src/lib/            api, router, SSE stream, scan imaging, types.ts (tested
                      against the live API)
scripts/              adapters and one-offs over the engine
  audit.py annotate.py          what `decksmith audit` / `annotate` run
  seed_brackets.py              the bracket_rule rows
  ingest_archidekt.py           the Commander player-deck sample, from a frozen cache
  research/                     the Archidekt fetch that cache came from
  seed-scan-assets.sh           the scanner's browser assets, ONCE
  session_cookie.py             a session for screenshot rigs, no password needed
  preview.sh                    a frozen copy of the app on :8812, over data copies
  shots.js scan-shot.js scan-bench.js   puppeteer rigs: UI sweep, camera, OCR bench
  arena*_probe.py               the probes the Arena log reader was built on
sql/                  schema.sql + numbered corpus migrations, gated on PRAGMA
                      user_version; user_schema.sql, the per-member side
tests/                pytest over a throwaway copy of data/db -- see Testing
docs/                 see Documentation above; guide/ is the player guide
data/annotations.json.gz   a committed, dated export of card_predicate -- not a backup
data/eval_set*.json        pinned eval sets; tracked, because changing one breaks
                           every past score
data/db/  corpus.sqlite    shared: cards, printings, combos, precons, player decks,
                           metagame, annotations, magnitudes -- NOT all rebuildable
          users/<name>.sqlite   one member: decks, versions, brews, collection,
                           findings, account, usage, Arena matches and game
                           records, notes, their own field
          magic.db         a co-worker's parsed-card database; an input with no upstream
          session.key      signs web sessions; delete it and everyone is signed out
          backup/          hand-made snapshots before risky changes, plus the
                           weekly annotations-latest.json.gz from `cron`
data/raw/             Scryfall bulk dumps, the Spellbook dump, Scryfall catalogs,
                      the Archidekt cache, magic.gg event pages, 17lands' card
                      list, the paid batch files; arena/ holds log copies put
                      there by hand for tests and backfills (a web upload is
                      read and dropped, never stored)
data/scan/            tesseract.js + WASM cores + eng.traineddata.gz -- the card
                      scanner's browser assets, served at /scan. NOT in the image
                      and NOT rebuilt by `ingest`: 9 files that change never, so
                      they live with the corpus rather than growing every UI
                      build. Absent -> `scan: false` in every API payload and the
                      UI shows no camera at all.
```

**One corpus, one file per person.** The user's database opens as `main` and the
corpus is ATTACHed, so unqualified table names find that user's decks and the
shared cards without either side knowing about the other. The cost is that
`deck` and `deck_card` exist on both sides: **any query meaning the precons
must say `corpus.deck`**, or it silently reads the user's own decks and returns
nothing. `tests/test_tenancy.py` fails loudly if one is left unqualified.

### Not everything in the corpus is rebuildable

`decksmith ingest` rebuilds cards, printings, prices, Arena card ids, precons
and combos (any Arena ids that came from an uploaded card database need that
file again, `ingest arena-db`; the corpus held none on 2026-11-20). It cannot
rebuild the following, and
deleting `corpus.sqlite` on the strength of "it is rebuildable" loses them:

- **`card_predicate`, the role annotations.** The hand pass (version 2) was done
  conversationally and is reproducible by nothing; the corpus runs were paid for.
  Back it up before deleting anything:

      decksmith annotations export [file]     # every version -> data/db/backup/
      decksmith annotations import <file>     # idempotent restore

  The default is now the ABSOLUTE `data/db/backup/annotations-latest.json.gz`
  (`cli.ANNOTATIONS_BACKUP`), which is inside the bind mount: the old default
  was relative to the working directory, so an export run inside a container
  was written into the container's filesystem and vanished with it, and running
  it from the repo root overwrote the git-tracked snapshot. `cron` runs this
  export every **Sunday 06:30 ET**; the export writes a `.part` file and
  renames it, and refuses outright when `card_predicate` is empty, so a broken
  run cannot replace the last good copy. Copying it OFF this box is a host job
  and is not in this repo — keep dated copies, because the weekly run
  overwrites this one. The committed `data/annotations.json.gz` is a dated
  snapshot, not a backup — check the versions it holds before restoring.
- **`card.salt` and commander eligibility**, from MTGJSON AtomicCards, loaded
  once. No ingester for them is in the repo.
- **`card_magnitude` and `card_mechanic`**, which `ingest` rebuilds only from
  `data/db/magic.db` — a file with no upstream. Lose it and both go with it.
  Not all of `card_mechanic` comes from it: the rows of our own paid reading
  pass (`source LIKE 'whetstone:%'`, 531 cards on 2026-11-20) live only in its
  results files under `data/raw/` (`scripts/mechanics_read.py import` writes
  them back), and `annotations export` does not carry them.
- **The Archidekt player decks** Commander's curve, salt, tutor and role bands are
  drawn from, read by `scripts/ingest_archidekt.py` from a frozen cache, never the
  network: a re-fetch samples a different week and moves every band.
- **Metagame months before this one.** `cron` ingests the current month; history
  is `decksmith meta ingest YYYY MM <format>`, a month at a time, by hand.
  Historic is magic.gg's last 12 months; `meta ingest historic <YYYY-MM-DD>`
  walks the older event pages.

[`docs/SOURCES.md`](docs/SOURCES.md) records every source and how it last arrived.

### The findings normaliser

`finding.evidence` is a different JSON shape for every code, and a renderer that
branches per code has to be written once per consumer. Sorting the codes by what
their evidence *is* rather than what it is called, there are only four shapes --
`card_list`, `table`, `bands`, `prose` -- so `decksmith/findings.py` normalises
on read and every renderer needs four cases instead of one per code. The
terminal, the web view and the advisor's context draw the same four, and a new
finding code declares a kind and appears in all three without any renderer
changing — the advisor once received MANA_PLAN's "swap in 5 lands" with the five
lands deleted, because it read the claim and dropped the payload.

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
   Never store a global "power" number. `formats.get()` raises on a name it does
   not know: its old Commander fallback audited 60-card decks against the
   precons, with confidence.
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
8. **A baseline belongs to a format — and inside Commander, to a statistic.**
   `audit.baselines(conn, fmt)` measures constructed against the tournament
   field, and Commander against two populations: mana against the precons, and
   curve, salt, tutors and role bands against player-built decks, because a
   precon is built to a price (medians measured 2026-09-02, precon vs player:
   tutors 0 vs 1, salt 20.3 vs 26.6). Every number names the population it came
   from. Findings gate on two separate questions: does this finding MEAN
   anything in this format (brackets and salt are Commander constructs), and
   is there a population to compare against at all. Taking no format was the
   bug: precon medians told a Modern deck its 22 lands were "24 short of 46",
   at error severity.
9. **The model proposes, the engine verifies.** The extension of #7 to
   generation. Every card Brew's model proposes is checked against the corpus
   *before it is pencilled* (`brew._check_propose`) — name resolved, format
   legality, copy limits across main and side, and for Commander colour
   identity and the 100 — against the draft as it will stand. A card the model
   invented fails resolution the same way a typo in a pasted list does, because
   it goes through the same resolver rather than being trusted. (Build's
   `verify_draft` checked a whole drafted list the same way until Build retired,
   2026-11-05.)
10. **The provider is a seam, one method wide.** `Provider.stream(system,
    messages, max_tokens)` is the whole required contract. `stream_events`
    (typed text and thinking, so reasoning never rides on the text the page
    renders as the answer), `tool_events` (tool use, which `decksmith/turn.py`,
    the one tool loop under Brew and Ask, drives) and a `usage` list are
    optional; `advisor.events()` wraps any provider without the first. Usage is an
    attribute, never an event, for the same reason: every consumer treats an
    unknown event as answer text. Anthropic is native; the OpenAI-dialect
    providers in `advisor.OPENAI_COMPAT` share one class behind the same seam,
    with an ordered fallback chain (`DECKSMITH_PROVIDERS`). The annotation
    pipeline stays deliberately outside it — it leans on the Batches API at half
    price and its evals are calibrated per model.
11. **A member is a file; a session says which.** Tenancy was structural
    before it had an identity, and accounts kept it that way: the password
    hash, admin flag and session epoch live in the member's own `user_meta`,
    so there is no registry to disagree with the files — `rm` removes a
    person, `cp` backs one up. `?user=` left the web after `?user=../corpus`
    was reproduced opening the shared corpus writable, as `main`, on a GET
    (2026-09-15). A middleware, not a per-route check, refuses unsigned
    `/api/` requests, so a route added later is behind the login whether or
    not its author remembered.
12. **Caches key on `db.corpus_epoch()`, never on a count.** See [A cache keyed
    on a row count cannot see a row change](#a-cache-keyed-on-a-row-count-cannot-see-a-row-change).

## Testing

```sh
.venv/bin/python -m pytest -q          # from the repo root; pytest.ini sets the path
```

`requirements-dev.txt` holds pytest, PyYAML and `httpx2`. Without PyYAML,
`test_deploy_wiring.py` skips rather than checking compose and crontab. Do not
write the test count down; `pytest --collect-only -q | tail -1` says it.

`tests/conftest.py` copies the corpus **and the operator's user file** into a
throwaway directory and points `DECKSMITH_DB_DIR` at it before any test imports
the engine. The operator is `DECKSMITH_USER`, else the one admin: copying every
member stopped the whole suite from collecting the day a second member was
made (2026-11-17, 0 tests ran), and it put another member's private decks in
`/tmp` on every run. This is not hygiene theatre: the annotation test deletes
`card_predicate` rows as cleanup, and pointed at the real database it silently
destroyed a live annotation run. `test_annotate_pipeline.py` asserts the
redirect took before it writes anything. The copy is removed at exit — before
it was, runs had left 132GB in `/tmp` (2026-09-04).

Most tests measure against the real corpus, so a machine without
`data/db/corpus.sqlite` does not pass vacuously: it fails, and `conftest` prints
one banner naming the missing database. The same property cuts the other way:
**a test that starts failing after a data change is evidence about the data.**
Four combo and upgrade tests failed for two days in September 2026 and were
written off as unrelated; they were reporting that a broken refresh had emptied
the combo table.

Guards worth knowing by name: `test_tenancy.py` (an unqualified `deck` reads the
user's decks, not the precons), `test_web.py` (every `/api/` route refuses a
request with no session, enumerated from the app, and a probe route with no
dependency proves the gate alone; the API still sends what
`webapp/src/lib/types.ts` declares), `test_deploy_wiring.py` (compose, crontab,
the entrypoint and the scanner seed script agree — and this README must keep
naming `seed-scan-assets.sh`).

## Status

> **Numbers are not written down here.** `cron` refreshes the data daily and
> nothing refreshes a sentence, so ~15 counts in this file had rotted by
> 2026-09-04 — "284 tests" against 404, Modern "13,277" against 13,534,
> "~460MB" against a corpus past 600MB. Run **`decksmith corpus status`** for
> the live figures.

**Built**, by layer:

- **Corpus** — Scryfall cards, printings, legality, Game Changers and daily
  prices; MTGJSON precons; Commander Spellbook combos and their bracket tags;
  AtomicCards salt and commander eligibility (loaded once); magic.db magnitudes
  and mechanics, plus our own reading pass for newer cards; Arena card ids;
  a name index that reads every decklist dialect and refuses tokens, emblems,
  art cards and Jumpstart dividers, and retires a card Scryfall drops
  (`card.retired_at`, so a reverted Arena `A-` card resolves to its original).
- **Annotation** — rule predicates (tutors, extra turns, mass land denial) as the
  deterministic baseline; the LLM role pass over the whole corpus (`roles.ROLES`
  is the taxonomy; batch and sync, cost-estimated, resumable, versioned); an eval
  harness scored against the hand pass, browsable per role.
- **Commander** — brackets 1–5 as data, two-card infinites included; commander
  coherence (plan support, mentor reach) and shroud anti-synergy; combos
  assembled and one card away, colour-identity filtered, anchor zone kept; mana
  against the precons, curve, salt, tutors and role bands against player decks.
- **Constructed** — Modern and Standard fields with sideboards and standings,
  archetype-classified (colours from the main deck only), and Historic from
  magic.gg with WotC's own archetype names; role bands per archetype; one real
  list per archetype to import; Arena wildcard costs; sideboard field weights,
  profiles, within-archetype lift, role demand and a colour-filtered plan; the
  copies optimiser.
- **Prescription** — Karsten colour sources over copies and fetchlands; priced
  land plans, fill or swap; combo completion; an exact knapsack over budget AND
  slots, collection-aware and bracket-ceilinged; recommenders that do not
  contradict each other.
- **Web** — a Svelte SPA where every mutation returns the whole re-audited
  bundle; edit, swap, paste-to-update with a diff, export, delete; deck
  versions and Compare; the phone scanner; run history with what changed;
  contextual help and a player guide.
- **LLM** — Ask-this-deck (read-only lookups, and a hand-off to Brew) and
  Explain-a-finding, grounded in the audit and the corpus; Brew for Commander
  and 60-card decks, every proposed card checked before it is pencilled, with
  Build the rest and Apply; Anthropic plus the OpenAI-dialect providers behind
  one seam, with a fallback chain.
- **Arena** — MTGA log upload into matches, your field and a turn-by-turn record
  of each game; the Match log; a model review of a game on a press; notes the
  engine counts, recalled into Brew and Ask.
- **Accounts** — name and password, private decks, sign-up closed unless
  `DECKSMITH_SIGNUP` opens it, a session gate on every API route, per-member
  token usage, an admin page.
- **Ops** — Compose with `cron` (supercronic), optional Doppler secrets, baselines
  warmed in the background at startup, stale findings re-audited at startup and
  hourly, `decksmith corpus status`.

**Known gaps** — no numbers, so they only go stale by being fixed:

- A collection loads only from the CLI, so "owned first" is empty for everyone
  the operator has not imported.
- The scanner needs HTTPS.
- Nothing downloads a fresh Commander Spellbook dump; the weekly refresh re-reads
  the one on disk.
- Arena formats have no metagame source beyond magic.gg's event lists, which
  are too few for Historic to clear `MIN_DECKS`, and there is no Bo1 data
  anywhere but a member's own Arena log.

---

# Why it is built this way

The sections below record measured findings and the decisions they forced. The
numbers in them are **evidence, dated where they could be mistaken for current
state** — do not refresh them to today's counts; the decision was made on these.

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
[`docs/ANNOTATION_RULINGS.md`](docs/ANNOTATION_RULINGS.md) records how the edges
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
