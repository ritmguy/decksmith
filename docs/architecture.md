# Architecture

How Whetstone is put together, for anyone reading or changing the code. The
measured reasons behind most of these choices are in
[design-notes.md](design-notes.md). To install and run it, see
[install.md](install.md).

**Contents**

- [Two rules everything else follows](#two-rules-everything-else-follows)
- [The stack](#the-stack)
- [What is built, by layer](#what-is-built-by-layer)
- [Repository layout](#repository-layout)
- [One corpus, one file per person](#one-corpus-one-file-per-person)
- [The findings normaliser](#the-findings-normaliser)
- [Key design decisions](#key-design-decisions)
- [Testing](#testing)

## Two rules everything else follows

1. **The engine measures; the model explains. Never the reverse.** Every
   finding, band and verdict comes from `decksmith/`, from data in the corpus.
   A language model narrates those findings (Ask, Explain) or proposes cards
   that the engine then checks (Brew). It never produces a number the page
   shows as measured.
2. **Refuse to report noise.** Where a sample is too thin to carry a number
   (`MIN_DECKS = 25` decks per archetype, `MIN_CARD_DECKS = 8` per card, 30
   confidently classified decks per archetype band), the function returns
   `reliable: False`, or says so, rather than a confident wrong number. New
   analysis code keeps that posture.

## The stack

A **Svelte 5 SPA** (Vite + TypeScript, in `webapp/`) over a **FastAPI JSON API** (`web/app.py`) over a **pure-Python engine** (`decksmith/`) over **SQLite**. Each layer only looks down:

- the engine **never imports a web framework** — the CLI and the API are thin adapters over the same functions;
- every API read opens the corpus **read-only**, enforced by test, so no handler bug can touch shared card data;
- isolation is **structural** — one SQLite file per person, and another person's decks are unreachable because their file is not attached, not because a filter was remembered. The signed-in session is the only thing that picks the file: no request parameter names another member.

No host Node needed: `./build-npm.sh` runs npm in a container, and the Docker build compiles the UI in its own stage. `svelte-check` runs first in both, so a type error fails the build.

Three more rules hold at the boundaries:

- **The browser never talks to an LLM provider.** Every model call is
  server-side, and the page receives one streaming contract (server-sent
  events, `data: <json>`) whatever provider answered.
- **Graceful absence.** With no provider configured, `advisor.available()` is
  false, every API payload carries `llm: false`, and the UI renders no LLM
  affordance at all. The card scanner does the same with `scan: false` when
  its assets are missing.
- **SQLite and threads.** A streaming response runs on another thread, and an
  SQLite connection does not cross threads: database reads happen before an
  iterator is returned, and a generator that must hold a connection across its
  yields is pinned to one thread (`_pinned` in `web/app.py`).

## What is built, by layer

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

## Repository layout

```
decksmith/            pure engine. MUST NOT import a web framework.
  cli.py              `decksmith <command>`; `__main__.py` runs it
  db.py               shared corpus + one file per member; both migrations; corpus_epoch
  auth.py             passwords (scrypt), stateless signed sessions, admin -- stdlib only
  usage.py            model usage per member, in tokens; the one reader of every file
  formats.py          format rules as data; get() refuses to guess; slots() is the one answer
  cards.py            one answer to "is this a land" (a transform back face is not)
  prices.py           which price market a member reads (TCGplayer $ or Cardmarket €); the one reader of a price column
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
  annotation_snapshot.py  the card-role file a clone imports, and a restore that skips unknown cards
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
docs/                 this documentation; guide/ is the player guide
data/annotations.json.gz   what a clone imports: hand baseline + active pass (`annotations ship`) -- not a backup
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

## One corpus, one file per person

**One corpus, one file per person.** The user's database opens as `main` and the
corpus is ATTACHed, so unqualified table names find that user's decks and the
shared cards without either side knowing about the other. The cost is that
`deck` and `deck_card` exist on both sides: **any query meaning the precons
must say `corpus.deck`**, or it silently reads the user's own decks and returns
nothing. `tests/test_tenancy.py` fails loudly if one is left unqualified.

## The findings normaliser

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
    on a row count cannot see a row change](design-notes.md#a-cache-keyed-on-a-row-count-cannot-see-a-row-change).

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
the entrypoint and the scanner seed script agree — and the README must keep
naming `seed-scan-assets.sh`).
