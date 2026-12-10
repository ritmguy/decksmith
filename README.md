<div align="center">

# 🪨 Whetstone

**Paste a decklist. Get told the truth about it.**

A self-hosted deck analyser for Magic: The Gathering. Whetstone measures your
Commander, Modern, Standard or Historic deck against real decks (WotC's
Commander precons, hundreds of player-built Commander decks and tens of
thousands of recent tournament lists) and tells you what it found in plain
words. An optional AI advisor explains the measurements and helps you build.
It never makes them up.

[![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab.svg?logo=python&logoColor=white)](https://python.org)
[![Svelte 5](https://img.shields.io/badge/svelte-5-ff3e00.svg?logo=svelte&logoColor=white)](https://svelte.dev)
[![Docker Compose](https://img.shields.io/badge/docker-compose-2496ED.svg?logo=docker&logoColor=white)](compose.yaml)

<br>

![A Commander deck page: the commander's art, a verdict banner, a strip of stats each marked typical, above or below with the population it was measured against, the deck's themes, and the Ask panel alongside](docs/images/deck-page.png)

<sub>A Commander deck page. Every number carries a verdict and names the decks
it was measured against: mana against WotC's precons; curve, tutors and salt
against decks players built. Ask sits alongside, already reading this deck's
numbers.</sub>

</div>

---

## Why Whetstone

**It measures against real decks, not rules of thumb.** "Run ten ramp" is a
heuristic. Whetstone counts what real decks in your format actually run and
puts your deck on that band. A Commander deck's mana is compared with WotC's
precons, and its curve, tutors and salt with decks players built. A Modern deck
is compared with its own archetype in the tournament field, so 22 lands reads
as normal rather than "24 short" of a Commander deck.

**The engine measures; the AI explains.** Every finding, band and verdict
comes from the engine and the card database. The AI narrates them, answers
questions from them, and suggests cards. Every card it suggests is checked
before it reaches your deck: that it exists, is legal in the format, is within
copy limits, fits the deck size and, in Commander, matches your colour
identity. A made-up card fails exactly like a typo.

**It says "I don't know" rather than guess.** When a sample is too small to
carry a number, the page says so instead of printing one. The phone scanner
refuses a card it cannot read cleanly: on 150 real cards it accepted 111 and
got none wrong. A pasted line it cannot match is reported by name, never
dropped.

**It reads your own games.** Upload MTG Arena's log and Whetstone keeps every
match turn by turn, with the decks you faced. For Arena's best-of-one queues,
the decks you meet on the ladder are the only field data there is.

**It runs on your machine, for your playgroup.** Accounts with one private
database per player, a phone-friendly page for the game store, and a
plain-language guide behind a **?** on every page. The AI features appear only
once you add a key, and every AI call is made by the server, never the
browser. The page's only outside request is card art from Scryfall.

## What it does

### Check a deck

- **Paste any list:** Moxfield, Arena, MTGO, Archidekt or a plain `1 Sol Ring`
  per line. Or point your phone's camera at a card.
- **A three-part check:** what we noticed, how it measures up, and suggested
  fixes. It re-checks the moment you change a card and keeps a history of what
  appeared and what you fixed.
- **Role bands** for ramp, removal, card advantage, protection and the rest,
  drawn against what real decks run, with "how much" wherever it can be
  measured.
- **Castability** from Frank Karsten's colour-source maths, counting copies and
  fetchlands.
- **Commander brackets 1–5**, read from the list: Game Changers, tutors, extra
  turns, mass land denial and two-card combos. **Salt** is measured on its own
  axis, because a deck can be low-power and still miserable to play against.
- **Upgrades:** the best set of cards for your budget *and* your free slots,
  under a bracket ceiling, with cards you already own counted as free. Each
  player picks their prices: TCGplayer in US dollars or Cardmarket in euros.
- **Edit in place:** add, cut and swap cards, update from a pasted list with a
  diff, export, save versions, and compare two decks side by side.

### Know the field

- **Modern and Standard metagames** from MTGO results, refreshed daily and
  sorted into archetypes. **Historic** from WotC's official event lists.
- **Sideboard:** who you'll sit across from, how the field is moving, what
  sideboards bring in, and one real list per archetype, ready to import.
- **Command Zone:** the Commander yardstick itself, precons against player
  decks, statistic by statistic.

### Build with the AI (optional)

- **Ask** chats about one deck from its measurements, and looks up legality,
  prices, roles and rules text in the card database instead of recalling them.
  Every finding has an **Explain this** button. Ask never edits your deck: a
  change it settles is handed to Brew.
- **Brew** builds a Commander or 60-card deck with you, from an idea, a card, a
  pasted list or one of your decks. The AI suggests cards in batches, you keep
  or strike them, and the engine measures the draft every turn. **Build the
  rest** fills the empty slots within your budget and bracket, and **Apply**
  writes the result back to your deck after showing what comes in and goes out.
- Runs on Anthropic's Claude by default, or on any OpenAI-compatible provider,
  including a local model.

### Track your Arena games

- **Match log** from MTG Arena's `Player.log`: the list you played, the deck you
  faced, and each game turn by turn.
- **Game review** on a press. The AI's observations become notes, which the
  engine then counts against your actual games rather than taking the AI's word.
- **Your field:** the decks you actually face, beside the tournament field.

<table>
<tr>
<td width="50%"><img src="docs/images/decks.png" alt="The Decks page: decks grouped by format, Commander decks as tiles with the commander's art, each with its colours and a badge saying how many findings it has"></td>
<td width="50%"><img src="docs/images/sideboard.png" alt="The Sideboard page for Modern: the field's archetypes with their share of decks, winning records and movement since May"></td>
</tr>
<tr>
<td><sub>Your decks, by format, each with what its last check found.</sub></td>
<td><sub>The Modern field: who you'll face, and how it is moving.</sub></td>
</tr>
</table>

## Quick start

You need Docker with Compose. [docs/install.md](docs/install.md) explains each
step, and what a fresh install does not include.

```sh
git clone https://github.com/ritmguy/decksmith.git && cd decksmith
cp .env.example .env       # set DECKSMITH_BIND; add ANTHROPIC_API_KEY for the AI features
docker compose build

# The card corpus: cards, prices, precons, combos, card roles and bracket rules
mkdir -p data/raw
curl -fL https://json.commanderspellbook.com/variants.json -o data/raw/cs_variants.json
for s in oracle printings precons combos; do docker compose run --rm decksmith ingest $s; done
docker compose run --rm decksmith annotations import /data/annotations.json.gz
docker compose run --rm --entrypoint python decksmith scripts/seed_brackets.py

# Your account (sign-up on the page is closed by default)
docker compose run --rm decksmith user add <name>
docker compose run --rm decksmith user admin <name>

# A tournament field, the optional card scanner, then the app and its daily refresh
docker compose run --rm decksmith meta ingest modern
docker compose run --rm decksmith meta classify modern
./scripts/seed-scan-assets.sh
docker compose up -d web cron
```

Then open `http://<DECKSMITH_BIND>:8811` and sign in.

## Documentation

| | |
|---|---|
| **[Player guide](docs/guide/)** | How to read and use every page, in plain language. Also in the app, under **?** |
| **[Install](docs/install.md)** | Step by step from a fresh clone, and what a fresh install lacks |
| **[Configuration](docs/configuration.md)** | Exposure and HTTPS, sign-up, models and effort, other providers and local models |
| **[Operations](docs/operations.md)** | The refresh schedule, backups, disk space, troubleshooting, the command line |
| **[Architecture](docs/architecture.md)** | The stack, the repository layout, the key design decisions, the tests |
| **[Design notes](docs/design-notes.md)** | The measurements behind the design: why the bands, brackets and name matching work as they do |
| **[Everything else](docs/README.md)** | Data sources, accounts, Brew, the scanner, mechanics |

## How it's built

A Svelte 5 single-page app over a FastAPI JSON API over a pure-Python engine
over SQLite, in one Docker image, with a second container that refreshes the
data daily. The engine never imports a web framework: the API and the command
line are thin layers over the same functions. Each player's decks live in
their own SQLite file, so another player's decks are out of reach because
their file is never opened, not because a query remembered a filter.

Card roles come from a Claude pass over the whole card pool, scored against a
5,843-card hand-labelled baseline at a micro-F1 of about 0.90. The scores, and
the cards the model and the baseline disagree on, are browsable in the app.
[architecture.md](docs/architecture.md) has the rest.

## Limits

- **Arena formats have almost no public metagame data.** magic.gg's event lists
  are too few for Historic to clear the sample thresholds, and no best-of-one
  data exists anywhere but your own Arena log.
- **A collection loads only from a ManaBox CSV**, from the command line.
- **The phone scanner needs HTTPS**, because browsers only open the camera on
  a secure page.
- **Some of the original deployment's data cannot be shared:** the
  player-built Commander sample, salt scores and card magnitudes. A fresh
  install falls back or shows them as unknown; see
  [install.md](docs/install.md#what-a-fresh-install-has-and-what-it-lacks).

## The name

Whetstone is an Urza's Saga artifact, in the tradition of tools named after
cards. The app is Whetstone; the engine, command line, Python package and
Docker image are all `decksmith`.

## Credits and legal

Card data and images from [Scryfall](https://scryfall.com). Precons and salt
data from [MTGJSON](https://mtgjson.com). Combos from
[Commander Spellbook](https://commanderspellbook.com). Tournament results from
MTGODecklistCache, and archetype definitions from MTGOFormatData. Historic
event lists from [magic.gg](https://magic.gg). Arena card ids from
[17Lands](https://www.17lands.com), CC BY 4.0. In-browser OCR by tesseract.js
(Apache-2.0). [docs/SOURCES.md](docs/SOURCES.md) lists every source.

Whetstone is unofficial Fan Content permitted under the Fan Content Policy. Not
approved/endorsed by Wizards. Portions of the materials used are property of
Wizards of the Coast. ©Wizards of the Coast LLC.
