<div align="center">

# 🪨 Whetstone

**Paste a decklist. Get told the truth about it.**

A self-hosted deck analyser for Magic: The Gathering. Whetstone measures your
deck against real ones (WotC's Commander precons and thousands of recent
tournament lists) and tells you what it found in plain words. An optional AI
advisor explains the measurements and helps you build. It never makes them up.

**Commander · Modern · Standard · Historic**<br>
MTG Arena match log · phone card scanner · runs on your own machine · AI optional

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

### 📏 Real decks set the bar

"Run ten ramp" is a rule of thumb. Whetstone counts what decks in your format
actually run and puts yours on that band. Commander mana is weighed against
WotC's precons; a Modern list against its own archetype in the tournament
field, so its 22 lands read as normal, not "24 short".

### 🧠 The engine measures. The AI explains.

Every number and verdict comes from the engine and the card database. The AI
talks you through them and suggests cards, and each suggestion is checked
before it reaches your deck: real, legal, within copy limits and inside your
colour identity. A made-up card fails exactly like a typo.

### 🎯 It won't bluff

When a sample is too small to carry a number, the page says so instead of
printing one. The phone scanner refuses a card it can't read cleanly: 115 of
150 accepted on its test bench, none of them wrong. A pasted line it can't
match is named, never dropped.

### 🎮 It learns from your games

Upload MTG Arena's log and every match is kept turn by turn, with the deck you
faced. Best-of-one has no public data anywhere, so the decks you meet on the
ladder become your field.

### 👥 Made for a playgroup

Every player gets an account and a private database, their own prices
(TCGplayer in dollars or Cardmarket in euros), a page that works on a phone at
the game store, and a plain-language guide behind the **?** on every page.

### 🔒 Yours to run

Docker on your own machine, with no account anywhere else. The AI appears only
once you add a key: Anthropic's, any OpenAI-compatible provider's, or a local
model's. Every AI call is made by the server, and the page's only outside
request is card art from Scryfall.

## What it does

### Check a deck

- **Paste it in.** Moxfield, Arena, MTGO, Archidekt, or just `1 Sol Ring` on
  each line. You can also scan cards with your phone's camera.
- **Get a report.** What stands out, how the deck compares, and what to change.
  Change a card and it checks again, keeping a history of what you've fixed.
- **See where you stand on each role.** Ramp, removal, card draw, protection
  and more, each compared with what real decks in your format run.
- **Know whether you can cast your spells.** The odds of casting each one on
  curve, worked out with Frank Karsten's mana maths.
- **Know your bracket.** Whetstone reads the Commander bracket (1 to 5) from the
  list itself, by its Game Changers, tutors, extra turns, mass land denial and
  two-card combos. Salt gets a score of its own, because a weak deck can still
  be miserable to play against.
- **Upgrade on a budget.** Say what you'll spend and it picks the best cards
  that fit your budget and your open slots. Cards you already own count as
  free, and a bracket cap keeps it from pushing your deck past your pod.
- **Edit as you go.** Add, cut and swap cards, paste an updated list to see what
  changed, save versions, and compare two decks side by side.

### Know the field

- **Modern and Standard metagames** built from MTGO results, updated daily and
  sorted into archetypes. Historic comes from WotC's official event lists.
- **Sideboard** shows who you're likely to play against, which decks are rising
  or falling, what they bring in after game one, and a real list for each
  archetype that you can import.
- **Command Zone** puts WotC's precons next to player-built decks, stat by stat,
  so you can see what your Commander deck is being measured against.

### Build with the AI (optional)

- **Ask** answers questions about one deck using its actual numbers, and looks
  up legality, prices and rules text instead of going from memory. Every
  finding has an **Explain this** button. Ask never changes your deck: once you
  agree on a change, it hands it to Brew.
- **Brew** builds a deck with you, Commander or 60-card, starting from an idea,
  a card, a pasted list or one of your decks. The AI suggests cards a batch at
  a time, you keep or strike them, and the engine measures the draft every
  turn. **Build the rest** fills the empty slots within your budget and
  bracket, and **Apply** shows you what goes in and out before it touches your
  deck.
- Works with Anthropic's Claude out of the box, or any OpenAI-compatible
  provider, including a model running on your own machine.

### Track your Arena games

- **Match log** reads MTG Arena's `Player.log`: what you played, what you
  faced, and every game turn by turn.
- **Game review** has the AI look over a game. What it notices becomes a note,
  and Whetstone counts it across all your games before trusting it.
- **Your field** puts the decks you actually face next to the tournament field.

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

All you need is Docker with Compose. The commands below load the card
database, make your account and start the app; [docs/install.md](docs/install.md)
explains each step, and what a fresh install does not include.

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
