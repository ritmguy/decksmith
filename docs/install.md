# Installing Whetstone

This guide takes a fresh clone to a running app with your first account, the
card corpus and a tournament field. Allow about half an hour, most of it
downloads.

**Contents**

1. [What you need](#1-what-you-need)
2. [Get the code and configure it](#2-get-the-code-and-configure-it)
3. [Build the image](#3-build-the-image)
4. [Load the card corpus](#4-load-the-card-corpus)
5. [Create your account](#5-create-your-account)
6. [Load the tournament field](#6-load-the-tournament-field)
7. [Turn on the card scanner (optional)](#7-turn-on-the-card-scanner-optional)
8. [Start it](#8-start-it)
- [What a fresh install has, and what it lacks](#what-a-fresh-install-has-and-what-it-lacks)
- [Updating](#updating)
- [Running without Docker](#running-without-docker)

---

## 1. What you need

- **Docker** with the Compose plugin (`docker compose`, v2). Node is not needed
  on the host: the UI is built inside the image.
- **Disk.** About 2 GB to start: roughly 1 GB of downloads (Commander
  Spellbook's combo export is most of it) and a corpus of several hundred MB
  that grows with the tournament field. The daily refresh adds about 100 MB of
  Scryfall downloads a day, which nothing deletes for you; see
  [operations.md](operations.md#disk-space).
- **Outbound network** to Scryfall, MTGJSON, Commander Spellbook, GitHub (the
  MTGO tournament data) and magic.gg.
- **Optional:** an Anthropic API key, or another provider, for the AI features;
  HTTPS in front of the app for the phone scanner.
- **Optional:** Python 3.12, only if you want the CLI or the tests on the host.

## 2. Get the code and configure it

```sh
git clone https://github.com/ritmguy/decksmith.git
cd decksmith
cp .env.example .env
```

Open `.env` and set two things:

- **`DECKSMITH_BIND`**, the address the app is published on. `127.0.0.1` keeps
  it on this machine; your Tailscale address shares it with your tailnet. See
  [configuration.md](configuration.md#letting-your-playgroup-in) before
  choosing `0.0.0.0`.
- **`ANTHROPIC_API_KEY`**, if you want Ask, Brew and game reviews. Leave it
  empty and the app runs without them; you can add it later. Other providers
  and local models are in
  [configuration.md](configuration.md#other-ai-providers-including-local-models).

Every service runs as user `1000:1000`. If `id -u` prints something else,
change the four `user:` lines in `compose.yaml` to your own ids now.

## 3. Build the image

```sh
docker compose build
```

One image serves all four services: `web` (the app), `cron` (the daily
refresh), and `decksmith` and `ingest` (the CLI, run by hand).

## 4. Load the card corpus

```sh
mkdir -p data/raw
curl -fL https://json.commanderspellbook.com/variants.json -o data/raw/cs_variants.json

docker compose run --rm decksmith ingest oracle      # cards, rules text, legality
docker compose run --rm decksmith ingest printings   # printings and prices
docker compose run --rm decksmith ingest precons     # WotC's Commander precons
docker compose run --rm decksmith ingest combos      # combos, from the file above
docker compose run --rm decksmith ingest arena-ids   # optional: reading MTGA logs

docker compose run --rm decksmith annotations import /data/annotations.json.gz
docker compose run --rm --entrypoint python decksmith scripts/seed_brackets.py
```

- The **combo export** is about 800 MB and no code downloads it. `ingest
  combos` reads whatever file is there, so re-run the `curl` when you want
  newer combos.
- **`ingest precons`** makes one request per precon and takes a few minutes.
- **`ingest arena-ids`** is only needed for the [Match log](guide/14-match-log.md).
  If it fails, everything else still works. If 17lands can't be reached, it
  still loads Scryfall's ids and reports `PARTLY DONE`.
- **The annotation import** loads card roles (ramp, removal, card advantage
  and the rest) from a snapshot committed to the repository. The roles are what
  most of the audit measures, and they come from a paid model pass you would
  otherwise have to run yourself. It holds the hand-labelled baseline and the
  current pass (v18, 31,462 cards, shipped 2026-12-10). A row on a card your
  card data doesn't have is skipped and counted, not fatal.
- **The seed script** loads WotC's Commander bracket rules, which no ingest
  fills. Without them every deck reads as bracket 1–2.

`ingest all` runs every source in one command, but it stops at the first one
that fails (an unreachable 17lands is the exception: it is reported and the run
goes on). One at a time, a failed optional source costs you nothing else.

## 5. Create your account

Sign-up on the web page is closed by default, so the first account is made from
the shell. Make it an admin to see the usage page.

```sh
docker compose run --rm decksmith user add <name>      # asks for a password
docker compose run --rm decksmith user admin <name>
```

To let people make their own accounts on the sign-in page instead, set
`DECKSMITH_SIGNUP=open` in `.env` (see
[configuration.md](configuration.md#accounts-and-sign-up)).

Once a second member exists, CLI commands that read one member's decks need to
be told whose: add `--user <name>`. [accounts.md](accounts.md) covers
passwords, admins and removing a member.

## 6. Load the tournament field

The daily refresh keeps the current month of Modern and Standard up to date,
but it starts from nothing. Load the current month now, and earlier months for
a deeper field:

```sh
docker compose run --rm decksmith meta ingest modern               # this month
docker compose run --rm decksmith meta ingest <YYYY> <MM> modern   # any earlier month
docker compose run --rm decksmith meta classify modern             # name the archetypes

docker compose run --rm decksmith meta ingest standard
docker compose run --rm decksmith meta classify standard

docker compose run --rm decksmith meta ingest historic             # magic.gg, last 12 months
```

Run `classify` after every batch of months. Per-archetype numbers need at least
30 classified decks per archetype, so two or three months gives a much more
useful Modern or Standard than one. Historic comes from magic.gg's official
event lists; there are few of them, so expect Historic to say its sample is too
small for most numbers.

## 7. Turn on the card scanner (optional)

```sh
./scripts/seed-scan-assets.sh
```

This fetches the scanner's OCR assets (23 MB) into `data/scan/`, from where the
app serves them; the browser never calls a CDN. The camera also needs the page
served over HTTPS: see
[configuration.md](configuration.md#letting-your-playgroup-in).

## 8. Start it

```sh
docker compose up -d web cron
docker compose logs web --tail 20
```

Open `http://<DECKSMITH_BIND>:8811` and sign in. Start both services every
time: `web` serves the page, and `cron` is the only thing that refreshes the
data. Without it the corpus stays frozen on the day you installed, and nothing
on the page says so.

Check what you loaded at any time:

```sh
docker compose run --rm decksmith corpus status
```

---

## What a fresh install has, and what it lacks

Some of the data behind the original deployment cannot be redistributed or
rebuilt from a public source. The app is built to say "unknown" rather than
guess, so the gaps show up as missing numbers, not wrong ones.

| Data | Where it comes from | On a fresh install |
|---|---|---|
| Cards, legality, prices, Game Changers | Scryfall | Loaded; refreshed daily. |
| Commander precons | MTGJSON | Loaded; refreshed monthly. |
| Combos and their bracket tags | Commander Spellbook | Loaded from the file you downloaded. Re-read weekly, but only refreshed when you download it again. |
| Card roles (ramp, removal, ...) | The committed snapshot | Loaded: the hand-labelled baseline and the v18 pass, 31,462 cards (2026-12-10). Newer cards count as ramp by their rules text and carry no other role until you run your own [annotation pass](configuration.md#the-paid-annotation-pipeline). |
| Bracket rules | `scripts/seed_brackets.py` | Loaded in step 4. |
| Modern and Standard fields | MTGO results, via MTGODecklistCache | The months you load in step 6, then the current month daily. |
| Historic field | magic.gg | Loaded; refreshed weekly. |
| Arena card ids | Scryfall and 17lands | Loaded if step 4's optional command succeeded. |
| Player-built Commander decks | A frozen Archidekt sample | **Not included.** Commander's curve, salt, tutor and role bands fall back to the precons, which are built to a price and light on tutors. `scripts/research/` holds the scripts that fetched the original sample. |
| Salt scores | MTGJSON AtomicCards | **Not included.** No loader is in the repository yet. |
| Card magnitudes and mechanics ("9 mana from 6 cards", themes, card fit) | A private parsed-card database | **Not included.** Amounts read as unknown and the mechanics views are empty. |

[SOURCES.md](SOURCES.md) records every source, its licence where known, and
its refresh schedule.

## Updating

```sh
git pull
docker compose up -d --build web cron
```

Rebuild and recreate **both** services. They share one image, so rebuilding for
`web` alone leaves `cron` running yesterday's code.

Corpus schema changes are applied by `ingest`. The nightly refresh does it on
its own; to apply one at once, run
`docker compose run --rm decksmith ingest oracle`.

## Running without Docker

For development, or to use the CLI on the host. You still need Docker for the
UI build, unless you have Node 22.

```sh
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt

./build-npm.sh install          # npm, inside a node container
./build-npm.sh run build        # type-check, then build the UI into web/dist
```

Then follow steps 4 to 6 with `.venv/bin/python -m decksmith` in place of
`docker compose run --rm decksmith`, and the seed script as
`.venv/bin/python scripts/seed_brackets.py`. The annotation snapshot is at
`data/annotations.json.gz`. Serve it with:

```sh
.venv/bin/python -m decksmith serve 127.0.0.1 8811
```

The host CLI and the containers share the same `./data`, so you can mix them
freely. Run the tests with `.venv/bin/python -m pytest -q`; they need a loaded
corpus, and copy it before touching anything ([architecture.md](architecture.md#testing)).
