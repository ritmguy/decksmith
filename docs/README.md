# Whetstone documentation

Pick the shelf for what you are doing. The [project README](../README.md) has
the overview and a quick start.

## Playing: the player guide

A plain-language guide for the people using the app. It is also built into the
app: the **?** in the menu opens the section for the page you are on, and the
whole guide is at `/guide`.

| | |
|---|---|
| [Welcome](guide/00-welcome.md) | What Whetstone is, what it compares your decks with, and who can see them |
| [Your account](guide/01-your-account.md) | Joining, signing in, changing or forgetting your password |
| [Adding a deck](guide/02-adding-a-deck.md) | Pasting a list from anywhere, picking the format, fixing lines that didn't match |
| [Reading your deck page](guide/03-reading-a-deck.md) | What the numbers, words and tabs on a deck page mean |
| [Findings](guide/04-findings.md) | What the check found, and what to do next |
| [Upgrades](guide/05-upgrades.md) | Budget, bracket ceiling, and how cards you own count |
| [Editing a deck](guide/06-editing-a-deck.md) | Changing, swapping, updating from a list, exporting |
| [Ask](guide/07-ask.md) | Chatting with the AI about one deck, and its limits |
| [Brew](guide/08-brew.md) | Building a deck with the AI, Commander or 60-card |
| [Scanning cards](guide/09-scanning-cards.md) | Adding paper cards with your phone's camera |
| [Command Zone](guide/10-command-zone.md) | The yardstick Commander decks are measured against |
| [Sideboard](guide/11-sideboard.md) | The tournament field, and your own field from your MTGA log |
| [Card data](guide/12-the-corpus.md) | Where every card's role tags come from, and how fresh the data is |
| [Brackets and salt](guide/13-brackets-and-salt.md) | How a Commander bracket is read from a list, and what salt measures |
| [Match log](guide/14-match-log.md) | Your MTG Arena games, turn by turn |
| [Versions and Compare](guide/15-versions-and-compare.md) | A deck's saved versions, and two decks side by side |
| [Glossary](guide/99-glossary.md) | The words Whetstone uses, in plain terms |

## Hosting: install, configure, run

| | |
|---|---|
| [install.md](install.md) | From a fresh clone to a running app, step by step, and what a fresh install lacks |
| [configuration.md](configuration.md) | Every setting: exposure and HTTPS, sign-up, models and effort, other providers and local models, paths |
| [operations.md](operations.md) | Services, the refresh schedule, health, backups, disk space, troubleshooting, the CLI |
| [accounts.md](accounts.md) | Members, passwords, sessions and the admin usage page |
| [doppler.md](doppler.md) | Optional: secrets from Doppler instead of `.env` |
| [SOURCES.md](SOURCES.md) | Every external data source, how it arrives, its refresh and its licence |

## Building: how it works

| | |
|---|---|
| [architecture.md](architecture.md) | The stack, the repository layout, the key design decisions, and the tests |
| [design-notes.md](design-notes.md) | Why it is built this way: the measurements behind the baselines, bands, brackets and name resolution |
| [measurement.md](measurement.md) | Formats, populations, the stat strip, role bands, archetypes, caches |
| [deck-editing.md](deck-editing.md) | Import dialects, the editor's vocabulary, update-from-list, export |
| [brew.md](brew.md) | Brew: building a deck with the model over many turns, its tools and checks |
| [ask-and-builder.md](ask-and-builder.md) | Ask, Explain, the provider seam, usage logging and guardrails |
| [card-scanner.md](card-scanner.md) | The camera pipeline, its thresholds and why |
| [magnitude.md](magnitude.md) | "How much" a card does, and where two sources disagree |
| [mechanics.md](mechanics.md) | What a card wants, gives and is hostile to; a deck's themes and a card's fit |
| [ANNOTATION_RULINGS.md](ANNOTATION_RULINGS.md) | How edge cases in the role taxonomy were ruled |
