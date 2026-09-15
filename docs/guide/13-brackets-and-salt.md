---
title: Brackets and salt
summary: How Whetstone reads a Commander bracket from a list, why it can't tell some brackets apart, and what salt measures.
---

Brackets and salt answer different questions. A bracket is about power. Salt is about how a deck feels to sit across from. A deck can be low on one and high on the other.

## How Whetstone reads a bracket

WotC's brackets include a few hard rules that you can check in a decklist. Whetstone checks exactly those:

- **Game Changers** — how many cards from WotC's Game Changers list the deck runs.
- **Mass land destruction** — cards like Armageddon.
- **Extra turns** — cards like Time Warp.
- **Two-card combos** — strong combos that win or go infinite with just two cards.

Then it reports the lowest bracket the list doesn't break:

- **1-2** — no Game Changers, no mass land destruction, no two-card combos and no extra turns.
- **2** — the same, but with an extra-turn card.
- **3** — up to three Game Changers or a two-card combo, and still no mass land destruction.
- **4** — four or more Game Changers, or any mass land destruction.

You'll see it as a note on the Findings tab, like "Plays as bracket 3 by hard rules". A deck that reads as 4 lists the rule that pushed it there. The bracket also appears on the line under the deck's name.

> When the finding says 1-2, the line under the deck name shows **bracket 1**. Read that as "1 or 2".

## Why 1 and 2 look the same

Brackets 1 and 2 have the same hard rules. What separates them is intent: bracket 1 is theme-first and winning comes second, bracket 2 is precon strength. A list can't show intent, so Whetstone says 1-2 rather than guess.

## Why it never says 5

Bracket 4 and bracket 5 have no hard rules left: anything legal goes. What makes a deck cEDH is that it's built and played to win at a competitive table, and a list can't show that either. A cEDH deck reads as 4.

## What it doesn't judge

- How many tutors you run. The strip compares your tutors with player decks, but the bracket doesn't depend on them.
- Whether extra turns chain together, or a combo comes together cheaply and early. WotC treats those as a matter of degree, not a hard rule.
- Your pod's own agreement. A bracket is a conversation starter; your table has the final say.

## Brackets elsewhere in the app

- [Upgrades](#upgrades) warns when a pick would raise your bracket, and **Bracket ceiling** hides those picks.
- When combo suggestions are held back for power, a note under Suggested fixes says so, like "further combos excluded as too powerful for bracket 2".
- [Build](#build) lets you choose a bracket for the new deck.

## Salt

Salt is how much Commander players dislike seeing a card across the table, taken from EDHREC's saltiness scores. Whetstone adds up the salt of your non-land cards. Lands are left out, because basics carry a little salt and counting them would mostly measure your land count.

- The **salt** box on the strip compares your total with the middle player-built deck.
- If your total runs a quarter or more above that, you'll get a worth-a-look finding saying the deck "reads as more oppressive than its bracket suggests".
- Salt and bracket really are separate. Sol Ring is hugely powerful and barely salty. Armageddon is far saltier than it is strong.

### What to do about high salt

- It isn't a rule. It's a heads-up about how the deck may land at a casual table.
- Whetstone shows the total, not each card's score. EDHREC's list of the saltiest cards is the place to see which of yours drive it.
- Talk to your pod. A deck that's salty on purpose is fine when everyone's in on it.

### Salt outside Commander

Modern and Standard decks show a salt number too, but salt is a casual-Commander idea. No finding uses it there, so you can ignore it.
