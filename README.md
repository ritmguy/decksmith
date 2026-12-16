<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/banner-dark.webp">
  <img src="docs/images/banner-light.webp" alt="Whetstone. Paste a decklist. Get told the truth about it." width="100%">
</picture>

**A self-hosted deck analyser for Magic: The Gathering.** It measures your deck
against real ones (WotC's Commander precons and thousands of recent tournament
lists) and tells you what it found in plain words. An optional AI advisor
explains the numbers. It never makes them up.

**Commander · Modern · Standard · Historic**

[![MIT licence](https://img.shields.io/badge/licence-MIT-5B49A8.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab.svg?logo=python&logoColor=white)](https://python.org)
[![Svelte 5](https://img.shields.io/badge/svelte-5-ff3e00.svg?logo=svelte&logoColor=white)](https://svelte.dev)
[![Docker Compose](https://img.shields.io/badge/docker-compose-2496ED.svg?logo=docker&logoColor=white)](compose.yaml)

**[Quick start](#quick-start)** · **[Player guide](docs/guide/)** · **[Install](docs/install.md)** · **[All docs](docs/README.md)**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/demo-dark.gif">
  <img src="docs/images/demo-light.gif" alt="A decklist is pasted in and imported. The deck page opens on the verdict: nothing broken, three things worth a look. The findings show that Lightning Greaves and Whispersilk Cloak stop the deck from targeting its own creatures, locking out 14 equipment, and that it holds an infinite combo." width="100%">
</picture>

<sub>A real list, pasted in. Whetstone spots that Lightning Greaves locks out 14
of the deck's own equipment, and that it's holding an infinite combo.</sub>

</div>

## 📏 Real decks set the bar

"Run ten ramp" is a rule of thumb. Whetstone counts what decks in your format
actually run, and shows where yours sits. A Modern list is measured against its
own archetype, so its 22 lands read as normal, not "24 short".

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/measured-dark.webp">
  <img src="docs/images/measured-light.webp" alt="Command Zone: six Commander decks in a grid against the band real decks run for ramp, card advantage, removal, board wipes, protection, recursion, tutors and anthems. Counts above the band are amber, counts below it are blue." width="100%">
</picture>

<sub>These bands come from player-built decks. A fresh install measures against
WotC's precons instead; see [Limits](#limits).</sub>

When a sample is too small to carry a number, the page says so instead of
printing one.

## 🔧 Know what to fix

Every deck gets a verdict: what's broken, what's worth a look, and what's fine.
See the odds of casting each spell on curve, your Commander bracket, and
upgrades that fit your budget.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/decks-dark.webp">
  <img src="docs/images/decks-light.webp" alt="Four Commander decks as tiles with their commander art, colours and a badge for what the last check found, such as 1 to fix and 2 worth a look." width="100%">
</picture>

## 🎯 Know who you'll face

Modern and Standard metagames built from MTGO results and updated daily: who's
out there, who's rising, what they bring in after game one, and a real list for
each archetype that you can import.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/field-dark.webp">
  <img src="docs/images/field-light.webp" alt="The Modern field: Eldrazi at 11.9 percent of decks, Boros Energy at 7.9 and Affinity at 6.2, each with its share, winning records and movement since May." width="100%">
</picture>

## 🧠 Build with an AI that gets checked

Start from an idea, a card or one of your decks. **Brew** pencils in cards a few
at a time, and you keep or strike them. **Ask** answers questions about a deck
from its actual numbers.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/brew-dark.webp">
  <img src="docs/images/brew-light.webp" alt="Brew: the AI explains its suggestions beside a batch of pencilled cards to keep or strike, with the plan and the draft so far in a side panel." width="100%">
</picture>

The engine measures and the AI explains, never the reverse. A made-up card fails
exactly like a typo:

```mermaid
flowchart LR
    data[(Your deck<br>and real decks)] --> engine[Engine<br>measures]
    engine -- the numbers --> ai[AI<br>suggests a card]
    ai --> check{Real? Legal?<br>In your colours?}
    check -- no, and why --> ai
    check -- yes --> you([You keep it<br>or strike it])
```

It's optional. Use Anthropic's Claude, any OpenAI-compatible provider, or a model
on your own machine. Without a key, the AI features don't appear at all.

## 🎮 Learn from your Arena games

Upload MTG Arena's log and every match is kept turn by turn, with the deck you
faced. The AI can review a game and point at the turn it slipped. Best-of-one has
no public data anywhere, so the decks you meet become your own field.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/game-dark.webp">
  <img src="docs/images/game-light.webp" alt="The Match log: a list of Arena games beside one game reviewed turn by turn, naming the turns where it was won and lost." width="100%">
</picture>

## 👥 Bring your playgroup

Everyone gets an account and a private database, prices in dollars or euros, a
page that works on a phone at the game store, and a plain-language guide behind
the **?** on every page. It all runs in Docker on your machine, with no account
anywhere else.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/phones-dark.webp">
  <img src="docs/images/phones-light.webp" alt="Whetstone on a phone: a Commander deck page, a Brew conversation, and the Modern field." width="100%">
</picture>

<details>
<summary><b>Everything it does</b></summary>

#### Check a deck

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

#### Know the field

- **Modern and Standard metagames** built from MTGO results, updated daily and
  sorted into archetypes. Historic comes from WotC's official event lists.
- **Sideboard** shows who you're likely to play against, which decks are rising
  or falling, what they bring in after game one, and a real list for each
  archetype that you can import.
- **Command Zone** puts WotC's precons next to player-built decks, stat by stat,
  so you can see what your Commander deck is being measured against.

#### Build with the AI (optional)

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

#### Track your Arena games

- **Match log** reads MTG Arena's `Player.log`: what you played, what you
  faced, and every game turn by turn.
- **Game review** has the AI look over a game. What it notices becomes a note,
  and Whetstone counts it across all your games before trusting it.
- **Your field** puts the decks you actually face next to the tournament field.

</details>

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

## Licence and credits

The code is [MIT licensed](LICENSE). That covers the code only: card data,
card art and tournament lists belong to their owners.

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
