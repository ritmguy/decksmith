---
title: Card data
summary: For the curious — where every card's role tags come from, how far to trust them, and how fresh the data is.
pages: /corpus /corpus/*
---

You never need this page to use Whetstone. It's here so you can check the work.

## What's in it

**Card data** is every card Whetstone knows. Each card is tagged with the roles it plays in a deck: ramp, spot removal, card advantage, protection and so on. Those tags are what the role counts on your deck and the bands on [Command Zone](#command-zone) are built from.

Most tags were written by the AI in bulk. A few thousand cards were also tagged carefully by hand, and the AI's tags are scored against those.

## The numbers at the top

- **cards** — how many cards carry tags.
- **judged by hand** — cards a person tagged, used to check the AI.
- **precision** — when the AI says a card has a role, how often the hand check agrees.
- **recall** — of the roles the hand check found, how many the AI found too.
- **F1** — the balance of those two. Closer to 1 is better.
- **exact match** — how often the AI got a card's whole set of roles exactly right, not just one of them.

The sentence under the numbers puts the same thing in plain percentages.

## Sources

When each kind of data was last refreshed, with how fresh it ought to be, like **no older than 2 days**.

- Each row says what it is and what its number counts: **Card text** in cards, **Prices and printings** in printings, **MTGA card ids** (how Whetstone reads the cards in your MTGA log), **Commander precons**, and **Combos**. For Modern and Standard, **archetypes** counts the decks sorted into an archetype, and **tournament decks** counts the decks **added last update**, not every deck Whetstone holds.
- These update on their own, New York time: most every night, Historic's tournament lists and the combos weekly, and the precons monthly. An age in amber is older than that source should be, which means prices or the field may be out of date. Tell whoever runs Whetstone.
- "never recorded" means it hasn't updated since tracking began — the data is still there.
- "The last update didn't finish" under a row means the most recent attempt failed, so what you're looking at is the last good copy, from the date it names.
- If the nightly updates stop altogether, a line at the top says so and asks you to let whoever runs Whetstone know. Nothing on the page is wrong when that happens — it's just standing still.

## Roles

Every role, in columns: **cards tagged**, a bar for **agreement with the hand check**, and that agreement as a score **of 1.00**. Amber means under 0.85, the roles to trust least. A striped bar reading **n/a** means there's nothing fair to score the role against: it was added after the hand check was done, or too few of its cards were checked by hand. Those roles sit at the bottom.

Tap a role to see its cards.

## A role's page

It opens with one sentence: how many cards the AI put under the role, how many a person put there by hand, and how often the two agree. Under it are the three scores, **precision**, **recall** and **F1**, with how many cards are disputed and missed. The ⓘ beside them says what each one means.

- **What counts as …** — the definition the AI tagged every card against. If a card below looks wrong, tell whoever runs Whetstone which card.
- **tagged** — every card with the role.
- **disputed** — the AI says yes, but the hand check said no.
- **missed** — the hand check says yes, but the AI didn't tag it.
- **text contains** — search the rules text, like "sacrifice this".
- **← previous** and **next →** page through the cards; **↑ top** and **← card data** get you back out.

Each card is one row: its name and cost, its type and roles, and the first line of its rules text, with the role you're looking at in colour. Tap a card to read all of its text; the other roles it plays are listed under it, and tapping one jumps to that role.

## Why it matters for your deck

If a card in your deck is tagged wrong, a role count is off by one. To check, open the card from your deck's Cards tab: "In this deck for:" lists its roles. If one looks wrong, tell whoever runs Whetstone which card and which role.

> A role band is only as good as the tags under it. That's why this page shows the disagreements instead of hiding them.
