---
title: Findings
summary: What the check found, what "fix this" and "worth a look" mean, and what to do next.
pages: /deck/*
---

Whenever a deck changes, Whetstone checks it again. Each thing the check has something to say about becomes a finding, on the **Findings** tab.

## How findings are sorted

Findings come in three groups:

- **What we noticed** — facts about the deck: its commander, its bracket, whether the cards support what the commander wants.
- **How it measures up** — comparisons: mana, how castable your spells are, roles, deck size.
- **Suggested fixes** — specific cards: lands for your mana, combos one card away.

Each finding wears one of three labels:

- **fix this** — something is actually broken. The deck is the wrong size, a spell is castable on curve less than half the time, you're well short on mana, or no commander covers the deck's colours.
- **worth a look** — something unusual. Not wrong, but worth a second thought.
- **note** — information: your commander, your bracket, a suggestion.

:::example finding

Tap a finding to open it. Inside are the cards or numbers behind it, and a small grey line naming the check that produced it. When the AI is switched on, there's also an **Explain this →** button (more below).

## The sentence at the top

Above the list, one line adds it all up, like "3 to fix. 3 worth a look." or "Nothing broken. 3 things worth a look." A deck with nothing to report says **Nothing broken.** A clean Modern or Standard deck also says which tournament decks it was compared with.

## The badges on your Decks page

Each deck tile sums up its findings in one badge:

:::example tiles

- **1 to fix** — at least one finding says fix this.
- **3 worth a look** — findings to read that aren't broken.
- A deck with both shows both, like "3 to fix · 3 worth a look", so the tiles add up to the count at the top of the Decks page.
- **nothing broken** — nothing to fix and nothing worth a look. Notes don't count.
- **not checked yet** — the deck has never been checked. Open it, go to Findings and press **Check this deck**.

## Findings you'll see often

- **Banned or not allowed** — a card that isn't legal in the deck's format, like "Phlage, Titan of Fire's Fury is banned in Modern". Always fix this one: the deck can't be played as it stands.
- **Over the copy limit** — too many copies of one card, like "Lightning Bolt: 5 copies — Modern allows 4". Main deck and sideboard count together. Basic lands don't count, and nor do cards that say a deck can have any number of them, like Relentless Rats.
- **Mana sources short** — "36 mana sources (29 lands + 7 ramp) — below the 48-54 band for 190 Commander precons". Add lands or ramp.
- **Castable on curve** — a table of spells with the chance you'll have the right colours to cast each one on the turn its mana value says. Under 50% is fix this; 50–75% is worth a look. Where the table has **have** and **want** columns, have is the coloured pips and how many sources of that colour you run, and want is how many sources the spell needs. More sources of that colour is the cure.
- **Curve vs mana** — your avg cost is above the middle deck while your mana sources are below it, "the worst pairing for consistency". Lower the curve or add sources.
- **Role bands** — like "removal spot 11 (above the 5-10 band)", with a bar for each role. See [Command Zone](#command-zone) for how to read the bars.
- **Commander cares about …** — your commander wants something, like +1/+1 counters, and few cards in the deck provide it.
- **Shroud** — a card like Lightning Greaves gives shroud, which also stops you putting your own equipment and auras on that creature.
- **Land plan** — "swap in with 5 lands for $1.07", naming lands that fix your colours and, when the deck is full, the spells to cut for them.
- **Combos one card away** — cards that complete a combo with pieces you already run, with prices. Check the bracket first: see [Brackets and salt](#brackets-and-salt).
- **Deck size** and **colour identity** — the list breaks a Commander rule. Always fix these.

> A stat finding and the strip now say the same thing. If the strip calls your mana **typical**, there's no mana finding to contradict it; a finding appears only where the strip says **above** or **below**.

## Explain this →

**Explain this →** jumps to the **Ask** tab and asks the AI to explain that finding and what you should do about it. The answer starts right away, and like any question it costs a few cents. See [Ask](#ask).

## Keeping findings fresh

Findings are saved from the last check. The strip above them is always live.

- **Last checked 2d ago** says when the check ran.
- Prices and the tournament field update every day, so an old check can drift. Press **Check deck again** to bring the findings up to date with what the strip shows now. It doesn't use the AI, so it costs nothing.
- "Since the check before this one:" lists what's **new** and what's **fixed**. New findings carry a **new** tag.
- **older checks** opens earlier checks. **back to the latest** brings you back.

## What findings don't check

- House rules, your pod's power level, and whether a card is fun at your table.
- Whether your sideboard is any good. It's described, not judged.
- A few findings end with an instruction meant for whoever runs Whetstone. You can skip those.
