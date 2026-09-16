---
title: The Corpus
summary: For the curious — where every card's role tags come from, how far to trust them, and how fresh the data is.
pages: /corpus /corpus/*
---

You never need this page to use Whetstone. It's here so you can check the work.

## What the corpus is

The corpus is every card Whetstone knows. Each card is tagged with the roles it plays in a deck: ramp, removal spot, card advantage, protection and so on. Those tags are what the role counts on your deck and the bands on [Command Zone](#command-zone) are built from.

Most tags were written by the AI in bulk. A few thousand cards were also tagged carefully by hand, and the AI's tags are scored against those.

## The numbers at the top

- **cards** — how many cards carry tags.
- **judged by hand** — cards a person tagged, used to check the AI.
- **precision** — when the AI says a card has a role, how often the hand check agrees.
- **recall** — of the roles the hand check found, how many the AI found too.
- **micro F1** — the balance of those two. Closer to 1 is better.
- **exact match** — how often the AI got a card's whole set of roles exactly right, not just one of them.

The sentence under the numbers puts the same thing in plain percentages.

## Sources

When each kind of data was last refreshed, with how fresh it ought to be, like **want ≤ 2d**.

- **oracle** is card text, **printings** is prices and art, **precons** and **combos** are what they say, and the **archetypes** and **metagame** rows are the Modern and Standard fields.
- These update on their own every night, New York time. A row that's older than it wants to be means prices or the field may be out of date. Tell whoever runs Whetstone.
- "never recorded" means it hasn't updated since tracking began — the data is still there.
- "The last update didn't finish" under a row means the most recent attempt failed, so what you're looking at is the last good copy, from the date it names.
- If the nightly updates stop altogether, a line at the top says so and asks you to let whoever runs Whetstone know. Nothing on the page is wrong when that happens — it's just standing still.

## Roles

Every role, how many cards carry it, and a bar for how closely the AI agrees with the hand check. Weaker roles (under 0.85) are highlighted. **n/a** means the role was added after the hand check was done, so there's nothing to score it against.

Tap a role to open its page.

## A role's page

- **The exact instruction the annotator was given** — the definition the AI worked from. The page invites you to judge whether it was fair.
- **tagged** — every card with the role.
- **disputed** — the AI says yes, but the hand check said no.
- **missed** — the hand check says yes, but the AI didn't tag it.
- **text contains** — search the rules text, like "sacrifice this".
- **← previous** and **next →** page through the cards; **↑ top** and **← corpus** get you back out.

Each card lists all its roles. Tap one to jump to that role.

## Why it matters for your deck

If a card in your deck is tagged wrong, a role count is off by one. To check, open the card from your deck's Cards tab: "In this deck for:" lists its roles. If one looks wrong, tell whoever runs Whetstone which card and which role.

> A role band is only as good as the tags under it. That's why this page shows the disagreements instead of hiding them.
