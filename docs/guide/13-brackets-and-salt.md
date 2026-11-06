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
- **Two-card combos** — strong combos that win or go infinite with just two cards. Whetstone looks at what the combo actually does, not only how it's tagged: a cheap two-card infinite reads as bracket 4 even when its tag is milder.

Then it reports the lowest bracket the list doesn't break:

- **1-2** — no Game Changers, no mass land destruction, no two-card combos and no extra turns.
- **2** — the same, but with an extra-turn card.
- **3** — up to three Game Changers or a two-card combo, and still no mass land destruction.
- **4** — four or more Game Changers, any mass land destruction, or a cheap two-card infinite combo.

You'll see it as a note on the Findings tab, like "Plays as bracket 3", with the rules that put it there listed underneath. The bracket also appears on the line under the deck's name, written the same way: **bracket 1-2**, **bracket 3**, **bracket 4**.

## Why it says 1-2

Bracket 1 and bracket 2 differ by one hard rule — an extra-turn card is out of bounds at 1 and merely discouraged at 2 — and past that it's intent: bracket 1 is theme-first with winning second, bracket 2 is precon strength. A list can't show intent, so when nothing in the deck rules out bracket 1, Whetstone says 1-2 rather than guess. The finding says it in full: "whether it plays as 1 or 2 is about intent, which a list can't show".

## Why it never says 5

Bracket 4 and bracket 5 have no hard rules left: anything legal goes. What makes a deck cEDH is that it's built and played to win at a competitive table, and a list can't show that either. A cEDH deck reads as 4.

## What it doesn't judge

- How many tutors you run. The strip compares your tutors with player decks, but the bracket doesn't depend on them.
- Whether extra turns chain together, or a combo comes together cheaply and early. WotC treats those as a matter of degree, not a hard rule.
- Your pod's own agreement. A bracket is a conversation starter; your table has the final say.

## Brackets elsewhere in the app

- [Upgrades](#upgrades) warns when a pick would raise your bracket, and **Bracket ceiling** hides those picks.
- When combo suggestions are held back for power, a note under Suggested fixes says so, like "further combos excluded as too powerful for bracket 2".
- A Commander brew can aim at a bracket. [Build the rest](#brew-build-the-rest) adds no Game Changer or two-card combo above it, and a card you ask for that goes over turns the bracket amber on the strip. See [Budget and bracket](#brew-budget-and-bracket).

## Salt

Salt is how much Commander players dislike seeing a card across the table, taken from EDHREC's saltiness scores. Whetstone adds up the salt of your non-land cards. Lands are left out, because basics carry a little salt and counting them would mostly measure your land count.

- The **salt** box on the strip compares your total with the middle player-built deck.
- If your total sits above the range most player decks fall in, you'll get a finding saying the deck "reads as more oppressive than its bracket suggests". Inside that range, there's no finding: the box and the finding always agree.
- Salt and bracket really are separate. Sol Ring is hugely powerful and barely salty. Armageddon is far saltier than it is strong.

### What to do about high salt

- It isn't a rule. It's a heads-up about how the deck may land at a casual table.
- Whetstone shows the total, not each card's score. EDHREC's list of the saltiest cards is the place to see which of yours drive it.
- Talk to your pod. A deck that's salty on purpose is fine when everyone's in on it.

### Salt outside Commander

Salt is a casual-Commander idea, so Modern and Standard decks don't show it at all — no salt box on the strip, and no salt in the sideboard line. Nothing there judges it, so nothing there measures it.
