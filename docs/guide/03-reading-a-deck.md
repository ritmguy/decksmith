---
title: Reading your deck page
summary: What the numbers, words and tabs on a deck page mean.
pages: /deck/*
---

Every deck page has the same shape: the name and what the check found, a row of numbers, the tabs, and the card sheet.

## The top of the page

- Commander decks show a strip of the commander's art above the deck name. The small line above the name says whose deck it is and its format.
- **rename** sits beside the name. See [Editing a deck](#editing-a-deck).
- The line under the name shows the colours, the commander, the bracket Whetstone reads from the list — **bracket 1-2** when it can't tell those two apart — and the card count. See [Brackets and salt](#brackets-and-salt).
- Modern and Standard decks show the split instead, like **60 maindeck · 15 sideboard**, and the archetype the deck was matched to, like **archetype: Boros Energy · change**. They carry no bracket and no salt: both are Commander ideas.
- Beside the name (under it on a phone), a box says what the check found, in the Findings tab's own words, like **Nothing broken. 2 things worth a look.** Under it is one line for each thing **to fix** or **worth a look**, four at most. **Open Findings** opens the full list.

## The stat strip

Each box is one number about your deck, a word saying where it sits, and the number it's compared with.

:::example strip

- The big number is your deck.
- **typical** means your number sits where most comparable decks sit. **▲ above** and **▼ below** mean it's outside that range, and the box is tinted: blue below, amber above. Neither colour means wrong. The word is the signal; the arrow and the colour only repeat it.
- The small line underneath is what the middle deck of the group you're compared with runs. **middle precon 38** means the middle precon runs 38. **middle player 3.09** means the middle player-built deck. On a Modern or Standard deck it reads like **middle deck 23**: the middle tournament deck of your archetype, or of the whole format. The **ⓘ** under the strip says which.
- On a phone each number is one row, with the word and the middle deck beside it: **37 typical · middle precon 38**. When that doesn't fit across, the middle deck drops to a second line under the number, so **middle player 1** is always the middle player-built deck, never player 1 at the table.

What each box counts:

- **lands** — your lands. A modal double-faced card with a land on one side counts as a land.
- **ramp** — non-land cards tagged with the **ramp** role: anything that gets you extra mana, including Treasure makers and cost reducers. It's the same count the role band under Findings uses.
- **mana sources** — lands plus ramp.
- **avg cost** — the average mana value of your non-land cards.
- **tutors** — cards that search your library for a card.
- **salt** — how much players dislike facing your cards, added up. Commander and Brawl only. See [Brackets and salt](#brackets-and-salt).
- **combos** — complete combos already in the list. There's nothing to compare it with, so it has no word.

### Who you're compared with

Press the **ⓘ** under the strip and a sentence names it every time, with **how to read this** to open this section.

- **Commander:** "Measured against 198 Commander precons for mana, and 814 player decks for avg cost, salt and tutors." (The counts grow as Whetstone adds decks; these are November 2026's.) Lands, ramp and mana sources are compared with WotC's precons, which are a steady yardstick for mana. Avg cost, tutors and salt are compared with player-built decks, because precons are built to a price, while real pods run cheaper curves, more tutors and more salt.
- **Modern and Standard:** every box is compared with tournament decks of **your own archetype**, once at least 30 of them have been matched — "Measured against 1,454 Modern Boros Energy tournament decks" in November 2026. A control deck and a burn deck want different amounts of mana, so the whole format's range is too wide to say anything. Without enough decks of your archetype, the comparison falls back to the whole format and the caption says so.
- **Other formats:** there's nothing to compare with yet, so the boxes show your numbers and no words.

> **above** and **below** aren't grades. Sixteen ramp against a precon's thirteen might be exactly the ramp deck you meant to build. The word tells you where you stand, so you can decide.

## What this deck is doing

Under the strip is a short list of what the deck is built around. Nobody picks it: Whetstone reads it off the cards. The **ⓘ** beside the heading says how many decks yours is compared with.

- Each line is a **theme**: something several of your cards care about, like **the graveyard**, **creatures dying**, **+1/+1 counters**, **creature tokens**, **attacking**, **Equipment** or **Angels**.
- **payoffs** are your cards that get better the more of that thing you have. Blood Artist is a payoff for creatures dying. Emry is a payoff for artifacts, even though she isn't one.
- The second number is what feeds them. For a mechanic it's **enablers**: a sacrifice outlet feeds creatures dying, and a card that mills you feeds the graveyard. For a card type it's how many of that type you run or make.
- **blinking your permanents** counts the other way round, because that's how players say it: the first number is your **blink effects** (Ephemerate, Conjurer's Closet) and the second is the cards with enter effects they can reuse.
- **drawing cards** counts **payoffs**, cards that reward you for drawing, like one that triggers "whenever you draw your second card each turn". Its second number is **ways to draw extra cards**: cards that draw two or more at once, or keep drawing turn after turn, like Divination, Mulldrifter or The Theorist, Jace Beleren, who draws on each opponent's turn. A single draw that happens once, like Opt or Ponder, doesn't count, or every deck with a cantrip would look like a draw deck. **light on ways to draw extra cards** means decks with as many draw payoffs usually run more.
- **more than 90% of decks** says how unusual your payoff count is. Commander decks are compared with every Commander deck Whetstone holds, precons and player-built (1,012 in November 2026). Modern and Standard decks are compared with every tournament deck in their format, not only their archetype, because a theme is what makes a deck different, and counts are in copies: four Considers are four. A theme only shows when you run at least three payoffs and at least as many as nine decks in ten.
- **light on enablers** means decks built around the same thing usually run more of them than you do. It's a prompt to look, not a grade: Whetstone counts what it can read off the cards, and some enablers it can't see.
- **1 card here sweeps it** means a card in your deck destroys or exiles that kind of thing for everyone, you included: Austere Command in an artifact deck, Rest in Peace in a graveyard deck. It's there so you know before you cast it. It only shows when two separate readings of the card agree.
- Press a line to see which cards were counted.

> A deck with no themes isn't a weak deck. It means nothing stands out among the things Whetstone reads so far, and the line says what those are. Energy, for one, isn't read yet, so a Boros Energy deck shows nothing.

The newest cards may not be read yet, and the list says how many of yours that is.

## Modern and Standard decks

- The archetype on the line under the name, like **archetype: Boros Energy**, decides which tournament decks your role counts are compared with. If it's wrong, press **change** and pick the right one. Your choice is marked **you said**.
- If nothing matched, you'll see **archetype not matched** and a **set it** button. Until you set it, role counts aren't compared.
- The **sideboard** line under the strip describes your 15 cards but doesn't judge them. Everything else on the page is about the maindeck.

## On MTGA

If you add your MTGA logs (on the [Match log](#match-log-adding-your-mtga-log)), a deck you've played on MTGA gets an **on MTGA** line under the strip: **1 match, won 1**.

- Whetstone matches what you played to this deck when at least 50 of the 60 main-deck cards are the same, or the same as one of its older versions.
- **MTGA has an older list** means the list you played on MTGA isn't this deck as it is now, like when you've applied a brew here but haven't updated the deck in MTGA. To bring MTGA up to date, use **Export** on this page and import the list in MTGA.
- Press **matches** to see each one: the date, best of one or three, on the play or the draw, how many turns, and what your opponent showed.
- Press **turn by turn** to open the [Match log](#match-log-your-games) with this deck's games, each one a turn at a time.
- A **win rate** only shows once a deck has 25 games. Before that the line counts wins and losses, because a percentage from a handful of games would swing by 20 points either way and mean nothing.

## The tabs

- **Cards** — the curve and the card sheet, below.
- **Findings** — what the check found. The number counts findings, and a **!** means some want attention. See [Findings](#findings).
- **Upgrades** — cards worth buying or swapping in. See [Upgrades](#upgrades).
- **Ask** — a chat with the AI about this deck. See [Ask](#ask).
- **Export**, **Compare** and **Update from list** sit together to the right of the tabs, with **Delete deck…** in red after them. See [Editing a deck](#editing-a-deck).

On a laptop or a bigger screen, **Upgrades** and **Ask** leave the tab row and sit in a panel to the right of the deck, so an answer or a pick is in view beside your cards. The **›** at the top of the panel hides it and brings the two tabs back; the **‹ Ask · Upgrades** handle on the right edge shows it again. Whetstone remembers your choice on that browser. Phones keep the tabs.

## The mana curve

The Cards tab opens with your **Mana curve**: how many spells sit at each mana value, from 0 to 7+. The line beside the title gives the total and says **lands not counted**; your commander is in. A deck with a sideboard says **maindeck spells**, because sideboard cards aren't on the curve.

:::example curve

A curve that piles up at 5 and above usually wants more ramp or more mana sources. Check the strip at the top of the page.

## The card sheet

Cards are grouped the way you'd lay out a deck sheet: Commander, Creatures, Planeswalkers, Instants, Sorceries, Artifacts, Enchantments, Lands, then Sideboard and Maybeboard if you have them. The number beside each heading counts copies, and the top line reads like "100 cards · 80 different".

- Tap a card's name to see its art, rules text, set and price, and what it does in this deck ("In this deck for: ramp"). Use ‹ and › to flip through the rest of that group.
- A card you own says **your copy** there.
- On a phone, a row of group names at the top jumps straight to a group.
- The **− 1 +** and **⇄ swap** controls change the deck. On a computer they show on the row you point at; on a phone, press **Edit cards** above the list. See [Editing a deck](#editing-a-deck).

Card images and prices come from Scryfall. Prices are in the money you picked on your account page: see [Prices](#your-account-prices).
