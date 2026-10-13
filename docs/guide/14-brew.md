---
title: Brew
summary: Building a 60-card deck together with the AI — starting one, pencilled cards and striking, the thesis, why it pushes back, Bo1 or Bo3, effort, and what it costs.
pages: /brew /brew/*
---

**Brew** builds a 60-card deck together with you: Historic, Modern, Standard or any other 60-card format. The AI suggests cards a few at a time, Whetstone measures every one, and you decide what stays. It's slower than [Build](#build) on purpose. It's for when you want to shape the deck yourself, not be handed one.

Commander and Brawl decks are made on [Build](#build) instead.

If there's no **Brew** link in the menu, the AI isn't switched on for your Whetstone. The page says "Brewing needs the AI, and it isn't switched on for this Whetstone."

## Start a brew

Press **Brew** in the menu. Your brews come first, newest first. Press one to open its deck page; press **continue →** at the end of its line to pick the build up where you left off. A brew is saved as you go, so it can run over days and on any device.

Under **Start a brew**, say in the box what you want to build, in your own words. The **ⓘ** beside it lists the four ways to start, with an example of each:

- **A card**: "The Theorist, Jace Beleren". The AI looks it up and pencils it in, one copy, because how many the deck wants is the first thing to work out.
- **An idea**: "Punish people for drawing cards".
- **One of your decks**: "My Dimir deck, but faster". The AI finds it among your decks and copies its main deck and sideboard in as your starting list. Your original deck isn't touched. If two of your decks could be the one you mean, it asks which.
- **A known archetype**: "Izzet Prowess, made mine".

You don't pick which kind it is. The AI works that out from what you wrote, and says which way it read you if it could have been two. Whatever else you write (what you see in the card, what should change) is part of the same first message.

Then:

- **format** — Historic is first. Any 60-card format works.
- **games** — **Bo1** or **Bo3**. See [Best of one or best of three](#brew-best-of-one-or-best-of-three).
- **effort** — **low**, **medium** or **high**. See [Effort and cost](#brew-effort-and-cost).
- **name** — optional. Left blank, the brew is named after where it started.

Press **Start a Historic brew** (or whichever format). The brew opens and your first message is sent straight away.

## The page

The conversation is on the left and the draft is on the right. On a phone they're two tabs, **Conversation** and **Draft**. A ✎ on the Draft tab means pencilled cards are waiting for you.

The line under the name shows the format, **Bo1** or **Bo3**, the effort, whether it's a **draft** or **finished**, and where it started. **Open the deck page** takes you to the full check, the export and the card list. A brew is a real deck in your account from its first message.

On that deck page, beside **versions**, a small link says where the build stands and opens it again:

- **✎ Brewing — 8 pencilled, waiting on you**: cards the AI pencilled in that you haven't kept or struck yet.
- **⚠ Brewing — a risk came back**: a concern you overruled got worse, and the AI raised it again. It goes once you've answered.
- **Brewing · draft** or **Brewed · finished** otherwise.

### The guide strip

The line across the top says where the deck is, like "thesis ✓ · 2 win cons (4 cards) · core 14 in 3 packages · main 16/60 · no lands · side 0/15".

- **thesis ✓** appears once the deck's intent and a way to win are both written down.
- **2 win cons (4 cards)** counts the different cards the deck wins with, then their copies in the main deck. A card counts if the thesis says the deck wins with it, or if it's filed as a win condition. The thesis and the packages count the same way.
- **core** counts the non-land cards and the packages they sit in.
- **side** only shows for Bo3.

It's a signpost, not a checklist. Nothing on it is wrong and nothing on it blocks you. "No lands" on a 16-card start is just where the build is today.

## Talking to it

Type in the box and press **Send**, or Enter. Shift+Enter starts a new line. Answer it, push back, or ask for the next batch.

- While it works you'll see one line for each thing it looks up, like "looking up reach for The Theorist, Jace Beleren", "reading the Historic field" or "working out the mana base", then **thinking…** with a timer. At high effort an answer can take a minute or more.
- You can write your next message while it works. It sends once this answer is finished.
- **Stop** ends the turn, and the page says "stopped before the end of the turn, so nothing was pencilled in". The AI's cards only go into the deck once it has finished answering.
- **retrying with …** means the AI service failed partway and the whole answer is starting again with the next one. What you'd seen so far is cleared, so nothing from the failed attempt mixes in.
- When an answer adds cards, a line under it says so, like **✎ batch 2 · +8 −2**, with **see it in the draft**.

## Pencilled cards and striking ✎

The AI never asks card by card. It adds a **batch** of cards at once, straight into the deck, and marks each one ✎: **pencilled in**. You strike what you don't want.

In the draft, each pencilled card has a button:

- **strike** takes it out. It stays on screen, struck through, with **put back**.
- A card the AI wants to take out shows **−** and **keep it**. Press **keep it** and the card stays (marked **kept**, with **take out** to change your mind).

**Your next message keeps the rest.** Whatever you didn't strike is in. The AI is told what you struck, so striking is also how you show it what you like without having to explain. Pressing **Send** is what keeps them, even if you stop the answer afterwards.

Each strike re-checks the deck ("checking…"). That's usually instant, but can take a few seconds just after Whetstone's card data has updated. Edits to the draft wait while the AI is answering.

### Batches and reopening

**Batches** lists every batch, newest first: its number, when, how many cards came in and out, how many you struck, and how many were refused. Open one to see its cards and why each is in.

- **refused** cards are ones Whetstone turned down, with the reason: a name that isn't a real card, a card not legal in the format, or too many copies. The AI is told, and usually replaces them in the same answer.
- **reopen** on a kept batch puts its cards back under the pencil, so you can strike them again. The AI is told which batch you reopened. Nothing you keep is ever locked.

## Packages

The draft is grouped by what cards do for the deck, not by card type: a package like "Counter backup" or "Card draw engine", each marked with its job (**win condition**, **engine**, **interaction**, **card flow**, **mana** or **other**), in that order. Tap a card's name to read why it's in.

- Cards copied from a starting deck, or added on the deck page, sit in **Not in a package yet**.
- A brew started from a card keeps it under **Starting card**.
- **win con** beside a card means it's counted as one of the deck's win conditions: the thesis says the deck wins with it, or it's filed as a win condition. It shows whatever package the card is in, like a Psychic Frog under card flow.

Under the packages is what the deck costs:

- **Historic:** **wildcards**, like **8M 16R 6U**: mythic, rare and uncommon wildcards to craft it on Arena. Basic lands are free, and no card counts more than four. "with no Arena rarity on file" counts cards Whetstone can't price in wildcards. There's no budget limit.
- **Other formats:** the **paper price** of the cheapest printings.

## The thesis

The **Thesis** is what the deck is for: **intent**, **wins with** (one per line), **colours**, **in the field** (where it sits among what people play, or the gap it fills) and **notes**. Tap any of them to change it. The AI writes here too.

The two that matter most are what the deck is trying to do and how it wins. They often get settled early, but they don't have to, and they can change at any time. When something the AI proposes goes against the thesis, it says so and asks which should change.

Under each line of **wins with** are the cards it rests on, and how many copies the main deck has. If one of them leaves the deck, it shows in amber with why, like "⚠ Kaito, Bane of Nightmares — struck in turn 1", and the AI is told every turn until the win con is rewritten or the card comes back.

Under the list is the same count as the guide strip, and the chance of having seen at least one win con by turns 4, 6 and 8. That's the same maths as the mana checks. "2 win cons (4 cards)" with "a win con seen by turn 4: 53%" is a deck that has drawn none of them about half the time. How many is enough is your call. Before it saves a checkpoint at a full sixty, the AI says the number, and makes its case once if it thinks it's thin.

## Your read leads

For a brew built around a card, **What … does here** shows three readings of that card's job side by side:

- **your read**, marked **leads**: yours to write, from your experience with the card.
- **the engine's read**: Whetstone's measurement. Cards like it, which decks play them, and whether those decks' mana can cast it on time.
- **the AI's read**: what it makes of the card's own text.

"Your read leads" means the AI treats yours as the one that counts. Where the three differ, that's worth knowing, not something to settle: you may know something about the card that neither of the others can see.

## Why it pushes back, with numbers

When the AI thinks you're making a mistake, it makes its case **once**, with a number Whetstone measured, like "15 blue sources cast this on turn four 78% of the time; 20 get there 92%". It doesn't argue from opinion.

If you overrule it, it lets it go and writes the concern down under **Risks you overruled**, with the number then and now. It only raises it again if a later change makes that number **worse**, and the risk is marked **raised again**. It never comes back just because the AI changed its mind.

## Best of one or best of three

- **Bo1** has no sideboard. The main deck has to deal with everything other decks do on its own, so flexible answers beat narrow ones. Sideboard cards are refused.
- **Bo3** builds a 15-card sideboard last, against the decks people play.

Change it any time under **Settings**. Switching a Bo3 brew with a sideboard to **Bo1** asks first: "Bo1 has no sideboard. Clear the 15 sideboard cards?" **Clear the 15** saves a version of the deck first (see [Versions and Compare](#versions-and-compare)), then empties the sideboard. **Keep them** leaves the cards in the list, where they play no part in a best-of-one deck.

## Effort and cost

**Effort** is how long the AI thinks before each answer: **low**, **medium** or **high**. High is the default. It's the most thoughtful, the slowest and the most expensive. Change it any time under **Settings**.

**Every message you send is a paid AI call**, in real money. One message can be several calls behind the scenes while the AI looks things up, so a Brew answer costs more than an Ask question, and higher effort costs more again. Starting a brew costs nothing until the first message is sent.

## Finishing

Press **Mark finished** under **Settings** when the deck is done.

While a brew is a draft and still short of 60 cards, its deck page holds back the size and land checks, so a 16-card start doesn't read "44 cards short, no lands". A note says what's waiting instead. Those checks come on by themselves once the main deck reaches 60, or when you mark it finished. Finished isn't a lock: **Back to a draft** undoes it, and you can keep brewing either way.

## Where its information comes from

- **Cards**, prices and legality come from Whetstone's card data, including cards newer than the AI itself. Cards printed after mid-September 2026 haven't had their mechanics read by Whetstone yet. For those, the AI works from the card's text and says so.
- **Modern and Standard:** thousands of recent tournament decks.
- **Historic:** the only tournament lists published in the last year are the **109 decks from Arena Championship 12** (May 2026), from magic.gg. No Historic archetype has enough decks to be sure about, so take what the AI says about the Historic field as a sketch of what strong players brought, not a full picture. It's told to say so. There are no best-of-one lists anywhere.
- **Your own decks:** it can read any deck in your account and compare them with the brew.

At a natural point, like a thesis agreed or a core settled, the AI saves a **checkpoint**, a version of the deck you can compare with later. See [Versions and Compare](#versions-and-compare).

## When an answer goes wrong

- "That answer hit the length limit and stopped early" or "This turn stopped after 12 rounds of lookups": whatever it proposed is pencilled in. Say "go on" and it picks up from there.
- A message whose answer failed or was stopped isn't saved. It stays on screen until the page reloads, so copy it first if you want to send it again.
- Your brews are private to you, like your decks.
