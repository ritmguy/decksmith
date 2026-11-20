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

Tap a finding to open it. Inside are the cards or numbers behind it, and a small grey line naming the check that produced it, like **check: mana strained**. When the AI is switched on, there's also an **Explain this →** button (more below).

## The sentence at the top

Above the list, one line adds it all up, like "3 to fix. 3 worth a look." or "Nothing broken. 3 things worth a look." A deck with nothing to report says **Nothing broken.** A clean Modern or Standard deck also says which tournament decks it was compared with.

## The badges on your Decks page

Each deck tile sums up its findings in one badge:

:::example tiles

- **1 to fix** — at least one finding says fix this.
- **3 worth a look** — findings to read that aren't broken.
- A deck with both shows both, like "3 to fix · 3 worth a look", so the tiles add up to the count at the top of the Decks page.
- **nothing flagged** — nothing to fix and nothing worth a look, in green. Notes don't count.
- **not checked yet** — the deck has never been checked. Open it, go to Findings and press **Check this deck**.

## Findings you'll see often

- **Banned or not allowed** — a card that isn't legal in the deck's format, like "Phlage, Titan of Fire's Fury is banned in Modern". Always fix this one: the deck can't be played as it stands.
- **Over the copy limit** — too many copies of one card, like "Lightning Bolt: 5 copies — Modern allows 4". Main deck and sideboard count together. Basic lands don't count, and nor do cards that say a deck can have any number of them, like Relentless Rats.
- **Mana sources short** — "36 mana sources (29 lands + 7 ramp) — below the 48-54 band for 198 Commander precons". Add lands or ramp.
- **Castable on curve** — a table of spells with the chance you'll have the right colours to cast each one on the turn its mana value says. Under 50% is fix this; 50–75% is worth a look, like "1 spell castable on curve only 50–75% of the time". On the fix-this table, the **sources** column says how many sources of the spell's colour you run and how many it needs, like **0 black · needs 12**, and the line under the table lists all your sources: "your sources: 10 white, 18 blue, 0 black, 20 red". More sources of that colour is the cure.
- **Curve vs mana** — your avg cost is above the middle deck while your mana sources are below it, "the worst pairing for consistency". Lower the curve or add sources.
- **Role bands** — like "spot removal 11 (above the 5-10 band)", with a bar for each role. A key under the bars says what the shaded part, the line and **»** mean, and the line below it says how many of your cards have known roles, like "roles known for 62 of 63 nonland cards". See [Command Zone](#command-zone) for more on the bars.
- **Commander cares about …** — your commander wants something and few cards in the deck provide it, like "Commander cares about +1/+1 counters, but only 2 of 63 nonland cards (3%) use +1/+1 counters".
- **Shroud** — a card like Lightning Greaves gives shroud, which also stops you putting your own equipment and auras on that creature.
- **Land plan** — "swap in 5 lands for $1.07, cutting the spells hardest to cast", or "fill the empty slots with 5 lands for $1.07" when the deck has room. It names lands that fix your colours and, when the deck is full, the spells to cut for them. The line under the list says how short you are, like "you're short 12 black sources and 5 white".
- **Combos one card away** — cards that complete a combo with pieces you already run, with prices and Commander Spellbook's rating, like **Spellbook: Spicy**. Check the bracket first: see [Brackets and salt](#brackets-and-salt).
- **Deck size** and **colour identity** — the list breaks a Commander rule. Always fix these.

> A stat finding and the strip now say the same thing. If the strip calls your mana **typical**, there's no mana finding to contradict it; a finding appears only where the strip says **above** or **below**.

## Explain this →

**Explain this →** jumps to **Ask** (the tab, or the panel beside the deck on a bigger screen) and puts a question about that finding in the box, ready to send. Nothing is sent until you press **Ask**, so tapping it costs nothing. The answer, like any question, costs a few cents. See [Ask](#ask).

## Keeping findings fresh

Findings are saved from the last check. The strip above them is always live.

- **Last checked 1h ago** says when the findings were last confirmed.
- Prices and the tournament field update every day, and Whetstone itself gets updated. Whetstone checks every deck again on its own: within the hour after the daily update, and right after Whetstone is updated. If nothing changed, the check stays as it was and only **Last checked** moves.
- **Check deck again** does it now. It doesn't use the AI, so it costs nothing.
- "Since the check before this one:" lists what's **new** and what's **fixed**. New findings carry a **new** tag.
- **older checks** opens earlier checks, listed by date and time, like **Sep 12, 9:08 PM**. A check only joins this list when its findings changed. **back to the latest** brings you back.

## What findings don't check

- House rules, your pod's power level, and whether a card is fun at your table.
- Whether your sideboard is any good. It's described, not judged.
- A few notes are about Whetstone's own data rather than your deck, like "No Pioneer tournament results are loaded yet". There's nothing for you to do about those.
