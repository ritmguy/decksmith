---
title: Brew
summary: Building a 60-card deck together with the AI — starting one, the status bar, pencilled cards and striking, the thesis, why it pushes back, Bo1 or Bo3, effort, what it costs, applying a brew to the deck it came from, and adding your MTGA log.
pages: /brew /brew/*
---

**Brew** builds a 60-card deck together with you: Historic, Modern, Standard or any other 60-card format. The AI suggests cards a few at a time, Whetstone measures every one, and you decide what stays. It's slower than [Build](#build) on purpose. It's for when you want to shape the deck yourself, not be handed one.

Commander and Brawl decks are made on [Build](#build) instead.

If there's no **Brew** link in the menu, the AI isn't switched on for your Whetstone. The page says "Brewing needs the AI, and it isn't switched on for this Whetstone."

## Start a brew

Press **Brew** in the menu. Your brews come first, newest first. Press one to open its deck page; press **continue →** at the end of its line to pick the build up where you left off. A brew is saved as you go, so it can run over days and on any device.

Under **Start a brew**, say in the box what you want to build, in your own words. The **ⓘ** beside it lists the five ways to start, with an example of each:

- **A card**: "The Theorist, Jace Beleren". The AI looks it up and pencils it in, one copy, because how many the deck wants is the first thing to work out.
- **An idea**: "Punish people for drawing cards".
- **One of your decks**: "My Dimir deck, but faster". The AI finds it among your decks and copies its main deck and sideboard in as your starting list. Your original deck isn't touched until you [apply the brew to it](#brew-apply-to-your-deck). If two of your decks could be the one you mean, it asks which. If you already have a brew of that deck open, it tells you, and starts a second one only if you say you want a separate build.
- **A known archetype**: "Izzet Prowess, made mine".
- **A pasted decklist**: copy a list into the box (Arena's **Export**, or any deck site's), with a line saying what you want. Under the box, Whetstone says what it read, like **Reads as a decklist · 60 main · 15 sideboard**, and names any card it couldn't read, so you can fix a typo before you start.
  - If it's **your** deck ("beef this up", "help me update this"), it's saved to your decks first, and the brew starts from it. If it's a deck you already have here, the AI says which one and asks: carry on with that deck, or keep this as a separate one.
  - If it's a deck **you keep facing** ("a deck I keep losing to, how do I beat it?"), it goes into **your field**: your own record of decks you meet, which only you see. Then the AI asks which of your decks you want to beat it with.
  - If your words don't make it clear whose list it is, the AI asks.

You don't pick which kind it is. The AI works that out from what you wrote, and says which way it read you if it could have been two. Whatever else you write (what you see in the card, what should change) is part of the same first message.

Then:

- **format** — Historic is first. Any 60-card format works.
- **games** — **Bo1** or **Bo3**. See [Best of one or best of three](#brew-best-of-one-or-best-of-three).
- **effort** — **low**, **medium** or **high**. See [Effort and cost](#brew-effort-and-cost).
- **name** — optional. Left blank, the brew is named after where it started.

Press **Start a Historic brew** (or whichever format). The brew opens and your first message is sent straight away.

**From a deck's page.** On a 60-card deck's page, the line under the name has **Brew this deck**. It starts a brew from that deck at once, with its cards in, and waits for your first message: say what you want to change. If the deck already has a brew open, the button reads **Continue brew** and opens that one instead, with **start a separate one** beside it. Brews of a deck are kept off your deck list; see [Where brews of your decks live](#brew-where-brews-of-your-decks-live).

## The page

The conversation is on the left and the draft is on the right. On a phone they're two tabs, **Conversation** and **Draft**. The Draft tab shows the deck's size, like **64/60**, in amber when it isn't the size you're aiming for, and a ✎ when pencilled cards are waiting for you.

The line under the name shows the format, **Bo1** or **Bo3**, the effort, whether it's a **draft** or **finished**, and where it started. **Open the deck page** takes you to the full check, the export and the card list. A brew is a real deck in your account from its first message.

On that deck page, beside **versions**, a small link says where the build stands and opens it again:

- **✎ Brewing — 8 pencilled, waiting on you**: cards the AI pencilled in that you haven't kept or struck yet.
- **⚠ Brewing — a risk came back**: a concern you overruled got worse, and the AI raised it again. It goes once you've answered.
- **Brewing · draft** or **Brewed · finished** otherwise.

On a brew of one of your decks, **apply to …** beside it opens [Apply to your deck](#brew-apply-to-your-deck).

### The status bar

The bar across the top says where the deck is, in one line like:

**64 of 60 cards** · **19 lands** · **4 win cons · 8 cards** · **45 spells in 9 packages** · **thesis set** · **15 changed since start** · **✎ 4 waiting**

Each part opens what's behind its number when you press it. Only a count that's off its target is coloured, like **64 of 60 cards**.

It stays at the top of the screen however far down the conversation you've read, on a phone too. On a phone it's one line; swipe it sideways to see the rest.

On a brew of one of your decks, **Apply to your deck** sits at the end of the bar (just **Apply** on a phone). See [Apply to your deck](#brew-apply-to-your-deck).

- **64 of 60 cards** is the main deck against the size you're aiming for. In Bo3 it adds the sideboard, like **side 9 of 15**; in Bo1 a wishboard shows once it holds something, like **wishboard 6 of 7**. It turns **amber** when either isn't on target (a wishboard only when it's over 7). That's the only part that ever changes colour. More than 60 is legal; amber means "not what you aimed for", not "wrong".
- **19 lands** counts the lands in the main deck.
- **4 win cons · 8 cards** counts the ways the deck wins that the thesis writes down, then the different cards they name. A card filed as a win condition counts too. "no win con yet" means neither has been written.
- **45 spells in 9 packages** counts the non-land cards in the main deck and the packages they sit in.
- **thesis set** appears once the deck's intent and a way to win are both written down. Otherwise it says which is missing, like **thesis: how it wins missing**.
- **15 changed since start** shows for a brew that started from one of your decks or a list: how many cards have changed since then. Once you've applied the brew to your deck, it counts from what you applied instead (**changed since you applied**). Otherwise it reads from the AI's last checkpoint, once there is one (**changed since checkpoint**).
- **✎ 4 waiting** shows while pencilled cards are waiting for you.

**Tap any part to see what's behind its number**: the batch that put the deck over 60, the lands with their copies, each win con with its cards and the chance of seeing one by turns 4, 6 and 8, the packages, what the thesis still needs, the cards that came in and went out since the start, or the cards waiting, with **see it in the draft**. One opens at a time; tap it again, tap anywhere else, or press Esc to close it.

It's a signpost, not a checklist. Nothing on it blocks you, and "no lands" on a 16-card start is just where the build is today.

## Talking to it

Type in the box and press **Send**, or Enter. Shift+Enter starts a new line. Answer it, push back, or ask for the next batch.

- While it works you'll see one line for each thing it looks up, like "looking up reach for The Theorist, Jace Beleren", "reading the Historic field" or "working out the mana base", then **thinking…** with a timer. At high effort an answer can take a minute or more.
- You can write your next message while it works. It sends once this answer is finished.
- **Stop** ends the turn, and the page says "stopped before the end of the turn, so nothing was pencilled in". The AI's cards only go into the deck once it has finished answering.
- **retrying with …** means the AI service failed partway and the whole answer is starting again with the next one. What you'd seen so far is cleared, so nothing from the failed attempt mixes in.
- When an answer adds cards, a line under it says so, like **✎ batch 2 · +8 −2**, with **see it in the draft**. Batches are numbered 1, 2, 3 in the order this build made them, and the AI uses the same numbers, so "strike batch 3" means the one your screen calls batch 3.
- **Card names in the AI's answers are links.** They have a dotted underline; tap one to see the card: its picture, its text and, if it's in your draft, why. The arrows (or ← →) step through every card that answer mentions, in order. Only the cards that answer could be talking about are links: the ones it looked up or pencilled in, your draft, and your win cons. Each card is a link the first time an answer names it; after that it's plain words, so a long answer doesn't read as a page of links.
- **Tidying your field.** If you ask, or two decks in your field look like one deck under two names ("Azorious Control and Azorius Control share 9 cards: same deck?"), the AI can propose renaming, merging or forgetting one. It shows as a line under its answer with one button, like **Rename it**. Nothing changes until you press it. Merging and forgetting ask once more first, because they can't be undone.
- **You can paste a list in any message**, not just the first. In your message it shows as one line, like **LIST B · Rakdos Midrange · 60 main**, with **show list** to open it. The AI can compare your brew with it, take cards from it, or add it to your field.
- **✎ Nothing was pencilled.** Sometimes the AI writes as if it changed the deck ("I took the Ornithopters") without actually doing it. Whetstone notices, and asks it once more to make the change or say plainly that nothing changed. If it still hasn't, this line shows under the answer: "The answer above describes changes the AI didn't make; ask it to pencil them." Nothing in your deck moved. Ask it again, or make the change yourself.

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

The draft is grouped by what cards do for the deck, not by card type: a package like "Counter backup" or "Card draw engine", each marked with its job (**win condition**, **engine**, **interaction**, **card flow**, **mana** or **other**), in that order. Tap a card's name to open it: the card, its text and why it's in the deck, with arrows to step through the rest of that package. With a mouse, resting on a name shows why it's in without opening anything.

- Cards copied from a starting deck, or added on the deck page, sit in **Not in a package yet**.
- A brew started from a card keeps it under **Starting card**.
- **win con** beside a card means it's counted as one of the deck's win conditions: the thesis says the deck wins with it, or it's filed as a win condition. It shows whatever package the card is in, like a Psychic Frog under card flow.

Under the packages is what the deck costs:

- **Historic:** **to craft**, like **at most 1M 11R 3U · 45 of 60 owned**: the wildcards you'd still need on MTGA. A card counts as yours when another of your Historic, Pioneer or Modern decks here has it, or when it was in a deck your [MTGA log](#brew-your-mtga-log) shows you playing, up to the most copies any one of those decks has. Whetstone can't see cards you own but haven't put in a deck here, so this is the most it could take, never less. Press **which cards** for the list, so you know what to craft. Basic lands are free, and no card counts more than four. Nothing is left out of the deck because of what it costs: there's no budget limit.
  - **on hand** under it is the wildcards you had at your last MTGA log, with its date.
  - Cards a brew's **Apply** wrote into one of your decks don't count as owned until a log shows you playing them, because applying doesn't craft anything on MTGA.
  - "with no Arena rarity on file" counts cards Whetstone can't price in wildcards.
- **Other formats:** the **paper price** of the cheapest printings.

## The thesis

The **Thesis** is what the deck is for: **intent**, **wins with** (one per line), **colours**, **in the field** (where it sits among what people play, or the gap it fills) and **notes**. Tap any of them to change it. The AI writes here too.

The two that matter most are what the deck is trying to do and how it wins. They often get settled early, but they don't have to, and they can change at any time. When something the AI proposes goes against the thesis, it says so and asks which should change.

Under each line of **wins with** are the cards it rests on, and how many copies the main deck has. If one of them leaves the deck, it shows in amber with why, like "⚠ Kaito, Bane of Nightmares — struck in turn 1", and the AI is told every turn until the win con is rewritten or the card comes back.

Under the list is the same count as the status bar, like **4 win cons · 8 cards**: four ways to win, naming eight different cards. Then the chance of having seen at least one of those cards by turns 4, 6 and 8. That's the same maths as the mana checks. "a win con seen by turn 4: 53%" is a deck that has drawn none of them about half the time. A win con names the cards that actually win, not the ones that help them, so a Mox or a removal spell doesn't make the chance look better than it is. How many is enough is your call. Before it saves a checkpoint at a full sixty, the AI says the number, and makes its case once if it thinks it's thin.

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

- **Bo1** has no sideboarding between games. The main deck has to deal with everything other decks do on its own, so flexible answers beat narrow ones. It can still carry a **wishboard** of up to 7 sideboard cards, the way Arena allows, for cards that fetch from outside the game, like Karn, the Great Creator. The AI only puts cards there for that, and refuses an eighth.
- **Bo3** builds a 15-card sideboard last, against the decks people play.

Change it any time under **Settings**. Switching a Bo3 brew to **Bo1** keeps a sideboard of 7 or fewer as its wishboard. A bigger one asks first: "Bo1 keeps up to 7 sideboard cards, for cards that fetch from outside the game. Clear the 15 sideboard cards?" **Clear the 15** saves a version of the deck first (see [Versions and Compare](#versions-and-compare)), then empties the sideboard. **Keep them** leaves the cards in the list, and the status bar marks it amber until it's down to 7.

## Effort and cost

**Effort** is how long the AI thinks before each answer: **low**, **medium** or **high**. High is the default. It's the most thoughtful, the slowest and the most expensive. Change it any time under **Settings**.

**Every message you send is a paid AI call**, in real money. One message can be several calls behind the scenes while the AI looks things up, so a Brew answer costs more than an Ask question, and higher effort costs more again. Starting a brew costs nothing until the first message is sent.

## Apply to your deck

A brew started from one of your decks is a copy: your deck isn't touched while you brew. When you're happy with the brew, **Apply** makes your deck this brew's list.

Press **Apply to your deck** at the end of the status bar, or **apply to …** on the brew's deck page. First it shows what would happen, and nothing is changed yet:

- the cards that **come in** to your deck and **go out** of it;
- for a **Bo1** brew, what happens to your deck's sideboard: its wishboard replaces it, or, if the brew holds no wishboard, your sideboard stays as it is. A Bo3 brew replaces the sideboard too;
- anything still pencilled ✎, which goes with it and is kept;
- that your deck's list as it is now is saved in its versions first, so nothing is lost. See [Versions and Compare](#versions-and-compare).

Press **Apply**. Your deck now holds the brew's list and is checked again. The brew stays open, so you can keep updating it and apply again later. The status bar then counts from what you applied (**changed since you applied**). Mark it finished whenever you're done.

**If your deck changed since the brew last matched it** (you used **Update from list** on it, say, or another brew of the same deck was applied first), Whetstone won't overwrite it without asking. It says "… has changed since this brew last matched it" and lists what changed there, which applying would undo. **Compare … with this brew** shows the two side by side. **Overwrite anyway** applies it regardless; **Cancel** leaves both as they are.

### Where brews of your decks live

A brew of one of your decks isn't in your deck list, so the list stays your real decks. You'll find it:

- on that deck's page, where the line under the name says **1 brew** (press it for the list, with when each last changed and whether it's open);
- under **Brew** in the menu, with all your brews.

A brew started from a card, an idea or an archetype is a deck of its own, and stays in your deck list. If you delete a deck, its brews stay too, as decks of their own, and appear in your list.

## Finishing

Press **Mark finished** under **Settings** when the deck is done.

While a brew is a draft and still short of 60 cards, its deck page holds back the size and land checks, so a 16-card start doesn't read "44 cards short, no lands". A note says what's waiting instead. Those checks come on by themselves once the main deck reaches 60, or when you mark it finished. Finished isn't a lock: **Back to a draft** undoes it, and you can keep brewing either way.

## Where its information comes from

- **Cards**, prices and legality come from Whetstone's card data, including cards newer than the AI itself. Cards printed after mid-September 2026 haven't had their mechanics read by Whetstone yet. For those, the AI works from the card's text and says so.
- **Modern and Standard:** thousands of recent tournament decks.
- **Historic:** the only tournament lists published in the last year are the **109 decks from Arena Championship 12** (May 2026), from magic.gg. No Historic archetype has enough decks to be sure about, so take what the AI says about the Historic field as a sketch of what strong players brought, not a full picture. It's told to say so. There are no best-of-one lists anywhere.
- **Your own decks:** it can read any deck in your account and compare them with the brew.
- **Your MTGA log:** your matches, what you played and what your opponents showed. See [Your MTGA log](#brew-your-mtga-log).
- **Your field:** the decks you face, each dated the day you added it: lists you've pasted, decks you've only named, and the opponents in your MTGA logs. Say "I keep seeing Elves" and Elves goes in by name. A name that can mean different decks, like "Jund", goes in with the cards that make it that deck, and the AI asks you for them. Naming a deck again counts it as seen again. For best of one it's the only field there is. The AI treats them as decks you've met, not as a share of the whole field: a handful of decks can't say what everyone plays.

At a natural point, like a thesis agreed or a core settled, the AI saves a **checkpoint**, a version of the deck you can compare with later. See [Versions and Compare](#versions-and-compare).

## Your MTGA log

MTG Arena writes a log of what happens in your games. Add it to Whetstone after you play, and Brew, Ask and your deck pages learn what you faced and how your decks did. For best of one it's the only record there is of what people actually play. Adding a log doesn't use the AI and costs nothing.

**Before your first one:** in MTGA, open **Options**, then **Account**, and turn on **Detailed Logs (Plugin Support)**. Then quit MTGA and start it again. Games played before that aren't in the log.

**Adding it:**

1. At the top of the **Brew** page, under **MTGA**, press **Add your MTGA log**.
2. Pick **Player.log** and **Player-prev.log**. You can pick both at once. On a Mac they're in `~/Library/Logs/Wizards Of The Coast/MTGA/`, and Finder hides that folder, so you can't click your way to it. Pressing the button copies the folder for you: in the window that opens, press **⌘⇧G**, then **⌘V** and **Return**.
3. Whetstone reads them and says what came in, like **Added 3 matches: you won 2.** Press **See what came in** for the rest. It opens a window with three tabs, and it never opens by itself.

The **ⓘ** beside **MTGA** says what the log is for and the one setting it needs.

**Add them every other day you play.** MTGA keeps only your last two sessions: **Player.log** is this one and **Player-prev.log** the one before. Each time MTGA starts, the oldest is gone. Adding the same log twice is fine: matches already in are counted once.

**The MTGA window:**

- **What came in** lists each match, the deck you played and whether you won, and the wildcards you had. **On MTGA, not in your decks** lists decks you played, queued or saved in MTGA that aren't in your Whetstone decks. Press **bring it in** to add one. Nothing is added unless you press it. At the end, **Next: name N opponents** takes you on.
- **To name** shows one opponent at a time whose cards don't match any deck Whetstone knows: the day, your deck, whether you won, and what they showed. Type what deck it was, like "Goblins". The box suggests names you've used before and the archetypes Whetstone knows, but what you type is kept exactly as you typed it. Then:
  - **Name it**: you only name a deck once. Later matches with the same cards get the name too.
  - **Skip**: leaves it for next time.
  - **Don't know**: it's never asked about again. The match still counts in your results.
  The **N to name** link under **MTGA** opens straight on this tab. The AI may also ask you what one was.
- **Your field** lists the decks you've named or pasted, with **rename**, **merge** and **forget**. Use **merge** when two names mean one deck, like "Azorious Control" and "Azorius Control": pick the name to keep, and their sightings and key cards add up. **Forget** removes one, and its MTGA matches go back to **To name**. Merge and forget ask once more, because they can't be undone.
- A match that was still going when the log ended comes in with your next log.

**What's kept, and what isn't.** Whetstone keeps your matches: when you played, won or lost, on the play or the draw, mulligans and turns, the deck you played, the cards your opponents showed, and your wildcards. The log file itself is thrown away as soon as it's read, along with every name in it, yours and your opponents', and your account. Like your decks, what's kept is only yours.

**Cards they showed** are the ones that hit the table or were revealed. A card they never drew is never seen, so "Thoughtseize in 3 of 20 matches" means at least 3.

## When an answer goes wrong

- "That answer hit the length limit and stopped early" or "This turn stopped after 12 rounds of lookups": whatever it proposed is pencilled in. Say "go on" and it picks up from there.
- A message whose answer failed or was stopped isn't saved. It stays on screen until the page reloads, so copy it first if you want to send it again.
- Your brews are private to you, like your decks.
