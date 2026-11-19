---
title: Brew
summary: Building a deck with the AI, Commander or 60-card — starting one, striking cards, Build the rest, the drawer, budget and bracket, what it costs, and applying a brew to your deck.
pages: /brew /brew/*
---

**Brew** builds a deck together with you: a Commander deck for the pod, or a 60-card deck for Historic, Modern, Standard or any other format. The AI suggests cards a few at a time, Whetstone measures every one, and you decide what stays. When you'd rather not pick every card yourself, **Build the rest** fills the empty slots in one go, and you strike what you don't like.

Brew is also where you bring in a deck you already have. See [Import a decklist](#brew-import-a-decklist).

Brew replaced the old **Build** page. A saved link to Build opens Brew now, and decks Build made keep their **made with Build** label.

If the AI isn't switched on for your Whetstone, the page says "Brewing needs the AI, and it isn't switched on for this Whetstone." Importing a decklist still works.

## Start a brew

Press **Brew** in the menu. Under **What do you want to build?**, say it in the box, in your own words, and press **Start** (or Enter; Shift+Enter starts a new line). Three suggestions sit above the box. Tapping one puts it in the box without sending it, so you can change it first.

You can start from:

- **A commander**: "Meren for the pod, about $100".
- **A card**: "The Theorist, Jace Beleren, for Historic". The AI looks it up and pencils it in.
- **An idea**: "Punish people for drawing cards, in Modern".
- **One of your decks**: "My Dimir deck, but faster". The AI finds it among your decks and copies it in as your starting list. Your deck isn't touched until you [apply the brew to it](#brew-apply-to-your-deck). If two of your decks could be the one you mean, it asks which. If you already have a brew of that deck open, it says so, and starts a second one only if you want a separate build.
- **A known archetype**: "Izzet Prowess, made mine".
- **A pasted decklist**: see [Pasting a list into the box](#brew-pasting-a-list-into-the-box).

You don't pick which kind it is. The AI works that out from what you wrote, and says which way it read you if it could have been two. Whatever else you write is part of the same first message.

The brew opens and your first message is sent straight away. The brew is named from what you wrote; press **rename** on its deck page to change it.

### What it reads from your words

As you type, the line under the box says what Whetstone reads your words as. This doesn't use the AI and costs nothing.

- **Reads as Commander · commander Meren of Clan Nel Toth · budget $100 · change**
- **Reads as Historic · Bo1 · change**

It looks for a format ("Historic", "EDH", "for the pod"), a commander's name, a dollar figure ("$100", "about 100 bucks"), and best of one or three ("Bo1", "ladder"). A commander's name with no other format means Commander. A 60-card brew is best of three unless you say otherwise.

**change** opens a small box where you set it yourself: the **Format**, then the **Commander**, **Budget** and **Bracket** for Commander, or **Bo1** or **Bo3** for a 60-card format. What you set there wins over your words, and the line then starts **Set to** instead of **Reads as**. **Go back to what it reads** undoes it.

**When it isn't sure.** If your words name no format, or two, the line reads **Format: not sure yet —** with buttons: **Commander**, **Historic**, **Modern**, and **other ▾** for the rest. Tap one. **Start** waits until you do, because a brew can't change format once it starts. Press it early and the page says "Pick a format first: a brew can't change format once it starts."

**When a name fits more than one commander.** A short name like "Krenko" belongs to more than one card, so the line asks **Krenko — which one?**, with a button for each of the three Krenkos. Tap the one you mean. You can also start without choosing, and the AI asks.

### Pasting a list into the box

Copy a list into the box (Arena's **Export**, or any deck site's), with a line saying what you want. Under the box, Whetstone says what it read, like **Reads as a decklist · 60 main · 15 sideboard**, and names any card it couldn't read, so you can fix a typo before you start.

- If it's **your** deck ("beef this up", "help me update this"), it's saved to your decks first, and the brew starts from it. If it's a deck you already have here, the AI says which one and asks: carry on with that deck, or keep this as a separate one.
- In a 60-card format, if it's a deck **you keep facing** ("a deck I keep losing to, how do I beat it?"), it goes into [your field](#sideboard-your-field). Then the AI asks which of your decks you want to beat it with.
- If your words don't make it clear whose list it is, the AI asks.

### From a deck's page

On a deck's page, the line under the name has **Brew this deck**, for Commander decks and 60-card decks alike. It starts a brew from that deck at once, with its cards in, and waits for your first message: say what you want to change. If the deck already has a brew open, the button reads **Continue brew** and opens that one, with **start a separate one** beside it.

### Your brews

Your brews are listed under the box, newest first, with the format, how many cards of how many (like **63 of 100**), whether it's a draft or finished, and when you last worked on it. Press one to open its deck page. Press **continue →** at the end of its line to pick the build up where you left off. A brew is saved as you go, so it can run over days and on any device.

## Import a decklist

Already have the deck? At the top of **Brew**, beside "Already have a deck?", press **Import a decklist**. The **Import a deck** tile on your Decks page opens the same box. Paste the list, pick the format and press **Import deck**, or press **Scan instead** to add paper cards with your phone's camera. Importing doesn't use the AI and costs nothing.

See [Adding a deck](#adding-a-deck) and [Scanning cards](#scanning-cards).

## The page

The top of the page reads **Brew / Commander** (or **Brew / Historic · Bo1**, and so on), with the brew's name under it. Then comes the strip, then the conversation, then the box you type in. The draft itself, with its packages, its bill and the settings, is in a drawer: press **Draft ▸** to open it. See [The drawer](#brew-the-drawer).

On the brew's deck page, beside **versions**, a small link says where the build stands and opens it again:

- **✎ Brewing — 8 pencilled, waiting on you**: cards the AI pencilled in that you haven't kept or struck yet.
- **⚠ Brewing — a risk came back**: a concern you overruled got worse, and the AI raised it again. It goes once you've answered.
- **Brewing · draft** or **Brewed · finished** otherwise.

On a brew of one of your decks, **apply to …** beside it opens [Apply to your deck](#brew-apply-to-your-deck).

### The strip

One line across the top says where the deck is. It stays at the top of the screen however far down the conversation you've read. A Commander brew reads like:

**63 of 100 cards · 22 lands · ✎ 5 waiting · bill $68 of $100 · bracket 2**

and a 60-card brew like:

**60 of 60 cards · 19 lands · 4 win cons · wishboard 0 of 7 · to craft 1M 11R 3U**

- **63 of 100 cards** is the deck against its size. In Commander, the commander counts.
- **22 lands** counts the lands in the main deck. Once a Commander deck has all 100 cards, it turns blue if that's fewer lands than precons run, or amber if it's more.
- **✎ 5 waiting** (Commander) counts the pencilled cards waiting for you. It's amber while there are any.
- **4 win cons** (60-card) counts the ways to win the plan writes down.
- **sideboard 9 of 15** in Bo3, or **wishboard 0 of 7** in Bo1. The wishboard turns amber past 7.
- **bill $68 of $100** is the paper price, against your budget if you set one. It turns amber when it's over.
- **to craft 1M 11R 3U** is, on Historic, the wildcards you'd still need on MTGA, in place of a price.
- **bracket 2** (Commander) is the bracket the deck reads as now. It turns amber when that's above the bracket you're aiming for.

Then come the buttons:

- **Draft ▸** opens the drawer.
- **Build the rest** shows while the deck has empty slots. See [Build the rest](#brew-build-the-rest).
- **Apply to your deck** shows once the deck is full, on a brew of one of your decks. See [Apply to your deck](#brew-apply-to-your-deck).
- **Stop** shows while the AI is answering.

It's a signpost, not a checklist. Nothing on it blocks you, and a colour means "not what you aimed for", not "wrong".

## Talking to it

Type in the box and press **Send**, or Enter. Shift+Enter starts a new line. Answer it, push back, or ask for the next batch.

- While it works you'll see one line for each thing it looks up, like "looking up reach for The Theorist, Jace Beleren", "reading the Historic field" or "working out the mana base", then **thinking…** with a timer. At high effort an answer can take a minute or more. Once it has answered, more than three lookups fold into one line, like **looked up 7 things**. Tap it to see them.
- You can type your next message while it works, and send it once the answer is finished.
- **Stop**, on the strip, ends the turn. The page says "stopped before the end of the turn, so nothing was pencilled in". The AI's cards only go into the deck once it has finished answering.
- **retrying with …** means the AI service failed partway and the whole answer is starting again with the next one. What you'd seen so far is cleared, so nothing from the failed attempt mixes in.
- **Card names in the AI's answers are links.** They have a dotted underline. Tap one to see the card: its picture, its text and, if it's in your draft, why. The arrows (or ← →) step through every card that answer mentions, in order. Each card is a link the first time an answer names it; after that it's plain words, so a long answer doesn't read as a page of links.
- **You can paste a list in any message**, not just the first. In your message it shows as one line, like **LIST B · Rakdos Midrange · 60 main**. Tap it to see the list. The AI can compare your brew with it, take cards from it, or, in a 60-card brew, add it to your field.
- **Tidying your field** (60-card). If you ask, or two decks in your field look like one deck under two names ("Azorious Control and Azorius Control share 9 cards: same deck?"), the AI can propose renaming, merging or forgetting one. It shows as a line under its answer with one button, like **Rename it**. Nothing changes until you press it. Merging and forgetting ask once more first, because they can't be undone.
- **✎ Nothing was pencilled.** Sometimes the AI writes as if it changed the deck ("I took the Ornithopters") without actually doing it. Whetstone notices, and asks it once more to make the change or say plainly that nothing changed. If it still hasn't, this line shows under the answer: "The answer above describes changes the AI didn't make; ask it to pencil them." Nothing in your deck moved. Ask it again, or make the change yourself.

## Pencilled cards and striking ✎

The AI never asks card by card. It adds a **batch** of cards at once, straight into the deck, and marks each one ✎: **pencilled in**. The batch shows in the conversation, under the answer that made it, headed like **✎ batch 2 · +8 −2**.

- The cards are grouped by package. Each row has the count, the name, the price (on Historic, the wildcards instead, like **4R**) and a **–** button.
- **–** strikes a card. It stays on screen, crossed out, with **↺** to put it back.
- **Out** lists the cards the AI wants to take out. Striking one of those keeps it in your deck, and it says **stays in**.
- **Refused** lists any cards Whetstone turned down, with the reason. See [Batches and reopening](#brew-batches-and-reopening).
- Tap a card's name to see it, and why it's in.
- A batch of more than 12 cards, like the one Build the rest makes, folds to one line per package. Press **open** on a package to see its cards and strike them.

**Your next message keeps the rest.** Whatever you didn't strike is in. The AI is told what you struck, so striking is also how you show it what you like without having to explain. Pressing **Send** (or **Build the rest**) is what keeps them, even if you stop the answer afterwards.

**Keep all** keeps them without a message, for when you're happy with the cards and done for now. It's on the newest batch, and like a message it keeps every batch still pencilled in. Struck cards stay out, the batch says **kept**, and the AI still hears what you struck the next time you write.

The packages in the drawer have the same buttons, in words: **strike** and **put back**, and for a card the AI would take out, **keep it** (then **take out** to change your mind).

Each strike re-checks the deck ("Re-checking the draft…"). That's usually instant, but can take a few seconds just after Whetstone's card data has updated. Edits to the draft wait while the AI is answering.

### Batches and reopening

Batches are numbered 1, 2, 3 in the order this build made them, and the AI uses the same numbers, so "strike batch 3" means the one your screen calls batch 3. Once you've moved on, a batch says **kept**, with **reopen**.

- **reopen** puts a kept batch's cards back under the pencil, so you can strike them again. The AI is told which batch you reopened. Nothing you keep is ever locked.
- **refused** cards are ones Whetstone turned down: a name that isn't a real card, a card not legal in the format, too many copies, or in Commander, a card outside your commander's colours or past 100 cards. The AI is told, and usually replaces them in the same answer.
- **Batches**, in the drawer, lists every batch, newest first: when, how many cards came in and went out, how many you struck and how many were refused.

## Build the rest

**Build the rest** fills every empty slot in one turn. It's on the strip whenever the deck is short of its size, at any point in the conversation: after your first message or your twentieth.

- The AI fills in around the plan so far: the lands it still needs, the jobs the deck is short on (ramp, removal, card draw and the rest), and in Commander, cards in your commander's colours that Commander players run most.
- The cards arrive as one batch, pencilled in like any other, grouped by package. Strike what you don't want, then keep talking, or stop there.
- While it works, the strip says **filling 37 slots…** with a timer. It takes a minute or two.
- It costs more than an ordinary message: a few tens of cents to fill most of a Commander deck.
- It never takes out a card you've kept.
- In a Commander brew it stays inside your budget (give or take 5%) and adds no Game Changer or two-card combo above your bracket. A card that would break either is turned down, and the AI picks another. See [Budget and bracket](#brew-budget-and-bracket).
- With **Prefer cards I own** on, it reaches for cards in your collection first.
- In a 60-card brew it fills the main deck. It fills a sideboard or wishboard only if you ask for one in a message.
- If it comes up short, the AI is asked once more to finish. If it still can't, **Build the rest** stays on the strip for the slots that are left.

Your line in the conversation reads **Build the rest**.

## The drawer

Press **Draft ▸** on the strip to see the draft.

- It starts closed. Opened, it sits over the conversation; on a phone it covers the screen. **✕** or Esc closes it.
- On a wide screen, **Pin** keeps it open beside the conversation instead. This browser remembers: once you've pinned it, it's pinned every time you open a brew here, until you press **Unpin**. Narrower screens don't offer **Pin**.
- While the AI is answering, the drawer says "Edits wait until the AI has answered."

On top is what you check at a glance:

- **Plan**: what the deck is trying to do, then **Wins with** and the cards it wins with, with their copies, and the chance of having seen one of them by turns 4, 6 and 8 (6, 8 and 10 in Commander). See [The plan](#brew-the-plan).
- **Commander**: your commander and its colours. Tap the name to see the card.
- **By package**: one line per package, with ✎ and the number still waiting, and its card count. Open one to see its cards and strike them. See [Packages](#brew-packages).
- **Against other Commander decks** (or **Against Historic**, and so on): chips for numbers like lands, ramp and average cost. They're the same numbers the deck page shows. Blue ▼ means below the usual range and amber ▲ above, with the range beside it. A line under them says which decks they're measured against. A 60-card brew also names the nearest archetype.
- **Bill**, or **Wildcards** on Arena formats: what the deck costs. See [What it costs](#brew-what-it-costs).

Folded underneath, to open when you need them:

- **What … does here**: three readings of your starting card. See [Your read leads](#brew-your-read-leads).
- **The plan in full**: the whole plan, to read or change.
- **Batches**: every batch, with **reopen**.
- **Risks you overruled**. It opens by itself when one has come back. See [Why it pushes back, with numbers](#brew-why-it-pushes-back-with-numbers).
- **Settings**: effort, **Bo1** or **Bo3** for a 60-card brew, the budget, bracket and **Prefer cards I own** for Commander, and **Mark finished**.
- **Open the deck page**: the full check, the export and the card list. A brew is a real deck in your account from its first message.

### What it costs

- **Commander and other paper formats:** the price of the cheapest printings, like **$68 of $100 · your budget**. Over budget it says by how much, like **$12 over your budget**, in amber. With no budget set it says "paper price, no budget set". With **Prefer cards I own** on, it also counts the cards you own, like **12 cards you own**.
- **Historic:** **to craft**, like **at most 1M 11R 3U · 45 of 60 owned**: the wildcards you'd still need on MTGA. A card counts as yours when another of your Historic, Pioneer or Modern decks here has it, or when it was in a deck your [MTGA log](#sideboard-your-field) shows you playing, up to the most copies any one of those decks has. Whetstone can't see cards you own but haven't put in a deck here, so this is the most it could take, never less. Press **which cards** for the list, so you know what to craft. Basic lands are free, and no card counts more than four.
- **Brawl:** the wildcards it would take to craft.

On Historic, **on hand** under the bill is the wildcards you had at your last MTGA log, with its date. Cards a brew's **Apply** wrote into one of your decks don't count as owned until a log shows you playing them, because applying doesn't craft anything on MTGA. "with no Arena rarity on file" counts cards Whetstone can't price in wildcards.

Only a Commander brew has a budget. A 60-card brew leaves nothing out because of what it costs.

## Packages

The AI files every card into a **package**: a group of cards doing one job for the deck, like "Counter backup" or "Card draw engine". The drawer lists the draft that way, not by card type. Tap a card's name to open it: the card, its text and why it's in the deck, with arrows to step through the rest of that package. With a mouse, resting on a name shows why it's in without opening anything.

- In a Commander brew, your commander leads, under **Commander**.
- Cards copied from a starting deck, or added on the deck page, sit in **Not in a package yet**.
- A brew started from a card keeps it under **Starting card**.
- **win con** beside a card means it's counted as one of the deck's win conditions: the plan says the deck wins with it, or the AI filed it as a win condition. It shows whatever package the card is in, like a Psychic Frog under card flow.

## The plan

**The plan in full**, in the drawer, is what the deck is for (it's headed **Thesis**, and the AI may call it that): **intent**, **wins with** (one per line), **colours**, **in the field** (60-card only: where it sits among what people play, or the gap it fills) and **notes**. Tap any of them to change it. The AI writes here too.

The two that matter most are what the deck is trying to do and how it wins. They often get settled early, but they don't have to, and they can change at any time. When something the AI proposes goes against the plan, it says so and asks which should change.

Under each line of **wins with** are the cards it rests on, and how many copies the deck has. If one of them leaves the deck, it shows in amber with why, like "⚠ Kaito, Bane of Nightmares — struck in turn 1", and the AI is told every turn until the win con is rewritten or the card comes back.

Under the list is a count, like **4 win cons · 8 cards**: four ways to win, naming eight different cards. Then the chance of having seen at least one of those cards by turns 4, 6 and 8, or 6, 8 and 10 in Commander, where games run longer. That's the same maths as the mana checks. "a win con seen by turn 4: 53%" is a deck that has drawn none of them about half the time. A win con names the cards that actually win, not the ones that help them, so a Mox or a removal spell doesn't make the chance look better than it is. How many is enough is your call. Before it saves a checkpoint at a full deck, the AI says the number, and makes its case once if it thinks it's thin.

## Your read leads

For a brew built around a card, **What … does here**, in the drawer, shows three readings of that card's job side by side:

- **your read**, marked **leads**: yours to write, from your experience with the card.
- **the engine's read**: Whetstone's measurement. Cards like it, which decks play them, and whether those decks' mana can cast it on time.
- **the AI's read**: what it makes of the card's own text.

"Your read leads" means the AI treats yours as the one that counts. Where the three differ, that's worth knowing, not something to settle: you may know something about the card that neither of the others can see.

## Why it pushes back, with numbers

When the AI thinks you're making a mistake, it makes its case **once**, with a number Whetstone measured, like "15 blue sources cast this on turn four 78% of the time; 20 get there 92%". It doesn't argue from opinion.

If you overrule it, it lets it go and writes the concern down under **Risks you overruled**, with the number then and now. It only raises it again if a later change makes that number **worse**, and the risk is marked **raised again**. It never comes back just because the AI changed its mind.

## Best of one or best of three

This is for 60-card brews. Commander has no best-of.

- **Bo1** has no sideboarding between games. The main deck has to deal with everything other decks do on its own, so flexible answers beat narrow ones. It can still carry a **wishboard** of up to 7 sideboard cards, the way Arena allows, for cards that fetch from outside the game, like Karn, the Great Creator. The AI only puts cards there for that, and refuses an eighth.
- **Bo3** builds a 15-card sideboard last, against the decks people play.

Change it any time under **Settings** in the drawer. Switching a Bo3 brew to **Bo1** keeps a sideboard of 7 or fewer as its wishboard. A bigger one asks first: "Bo1 keeps up to 7 sideboard cards, for cards that fetch from outside the game. Clear the 15 sideboard cards?" **Clear the 15** saves a version of the deck first (see [Versions and Compare](#versions-and-compare)), then empties the sideboard. **Keep them** leaves the cards in the list, and the strip marks it amber until it's down to 7.

## Budget and bracket

These are for Commander brews. Set them in your first words ("about $100"), with **change** on the start page, or later under **Settings** in the drawer:

- **budget**: dollars, for the whole deck.
- **bracket**: **none**, or a target from 1 to 5: 1 just for fun, 2 precon strength, 3 upgraded, 4 optimised, 5 cEDH. The note under it says what the draft reads as now. See [Brackets and salt](#brackets-and-salt).
- **Prefer cards I own**: Build the rest reaches for cards in your collection first. This only helps once your collection is loaded. See [Your card collection](#your-account-your-card-collection).

They work two ways:

- **Build the rest keeps inside them.** Its cards stay within the budget, give or take 5%, and add no Game Changer or two-card combo above the target bracket.
- **A card you ask for can go over.** The AI pencils it in, and the bill or the bracket on the strip turns amber. It says so once. If you keep the card, the AI writes it down under **Risks you overruled** with its number, and only raises it again if that number gets worse.

## Effort and cost

**Effort** is how long the AI thinks before each answer: **low**, **medium** or **high**. A Commander brew starts at **medium** and a 60-card brew at **high**. Higher is more thoughtful, slower and more expensive. Change it any time under **Settings** in the drawer.

**Every message you send is a paid AI call**, in real money. One message can be several calls behind the scenes while the AI looks things up, so a Brew answer usually costs more than an Ask question, and higher effort costs more again. **Build the rest** costs the most: a few tens of cents. Starting a brew costs nothing until the first message is sent, and the line under the start box, striking, reopening and importing never cost anything.

## Apply to your deck

A brew started from one of your decks is a copy: your deck isn't touched while you brew. When you're happy with the brew, **Apply** makes your deck this brew's list.

Press **Apply to your deck** on the strip (it shows once the deck is full), or **apply to …** on the brew's deck page. First it shows what would happen, and nothing is changed yet:

- the cards that **come in** to your deck and **go out** of it;
- for a **Bo1** brew, what happens to your deck's sideboard: its wishboard replaces it, or, if the brew holds no wishboard, your sideboard stays as it is. A Bo3 brew replaces the sideboard too;
- anything still pencilled ✎, which goes with it and is kept;
- that your deck's list as it is now is saved in its versions first, so nothing is lost. See [Versions and Compare](#versions-and-compare).

Press **Apply**. Your deck now holds the brew's list and is checked again. The brew stays open, so you can keep updating it and apply again later. Mark it finished whenever you're done.

**If your deck changed since the brew last matched it** (you used **Update from list** on it, say, or another brew of the same deck was applied first), Whetstone won't overwrite it without asking. It says "… has changed since this brew last matched it" and lists what changed there, which applying would undo. **Compare … with this brew** shows the two side by side. **Overwrite anyway** applies it regardless; **Cancel** leaves both as they are.

### Where brews of your decks live

A brew of one of your decks isn't in your deck list, so the list stays your real decks. You'll find it:

- on that deck's page, where the line under the name says **1 brew** (press it for the list, with when each last changed and whether it's open);
- under **Brew** in the menu, with all your brews.

A brew started from a commander, a card, an idea or an archetype is a deck of its own, and stays in your deck list, marked **made with Brew**. If you delete a deck, its brews stay too, as decks of their own, and appear in your list.

## From Ask

On a deck's **Ask** tab, once you and the AI settle on a change ("swap the Talisman for a Signet"), Ask offers **Take this to Brew**: what was agreed, what you said, and Ask's reading. Press **Brew these changes** and:

- a brew of that deck opens, or the one already open carries on, rather than a second one starting;
- the top of the conversation shows a **From Ask** box with the summary and what was agreed, and **read the Ask conversation** opens the talk itself;
- your first line reads **Brew these changes**, and the AI's first batch is the changes you agreed. Strike, keep, or keep talking. The AI keeps what was settled in Ask in mind for the rest of the brew.

Your deck isn't changed until you apply the brew. See [Apply to your deck](#brew-apply-to-your-deck) and [Ask](#ask).

## Finishing

Press **Mark finished** under **Settings** in the drawer when the deck is done.

While a brew is a draft and still short of its size, its deck page holds back the size and land checks, so a 16-card start doesn't read "44 cards short, no lands". A note says what's waiting instead. Those checks come on by themselves once the deck reaches its size (100 for Commander, 60 for most other formats), or when you mark it finished. Finished isn't a lock: **Back to a draft** undoes it, and you can keep brewing either way.

## Where its information comes from

- **Cards**, prices and legality come from Whetstone's card data, including cards newer than the AI itself. Cards printed after mid-September 2026 haven't had their mechanics read by Whetstone yet. For those, the AI works from the card's text and says so.
- **Commander:** WotC's precons for the mana, and hundreds of player-built decks for average cost, tutors, salt and how many cards do each job: the same as [Command Zone](#command-zone). How often Commander players run a card comes from EDHREC. There's no Commander "field" of decks you'll face, the way Modern has one: the player decks Whetstone has are spread over hundreds of different commanders, mostly one deck each.
- **Modern and Standard:** thousands of recent tournament decks.
- **Historic:** the only tournament lists published in the last year are the **109 decks from Arena Championship 12** (May 2026), from magic.gg. No Historic archetype has enough decks to be sure about, so take what the AI says about the Historic field as a sketch of what strong players brought, not a full picture. It's told to say so. There are no best-of-one lists anywhere.
- **Your own decks:** it can read any deck in your account and compare them with the brew.
- **Your field** (60-card): the decks you face, each dated the day you added it: lists you've pasted, decks you've only named, and the opponents in your MTGA logs. See [Your field](#sideboard-your-field). Say "I keep seeing Elves" and Elves goes in by name. A name that can mean different decks, like "Jund", goes in with the cards that make it that deck, and the AI asks you for them. Naming a deck again counts it as seen again. For best of one it's the only field there is. The AI treats them as decks you've met, not as a share of the whole field: a handful of decks can't say what everyone plays.
- **Your notes** (decks you play on MTGA): the [notes](#match-log-notes) from your game reviews that passed the check, for this deck and the deck it was built from, each with Whetstone's count. Retired notes come too, marked as ones that didn't hold.
- **Ask:** a brew that came from Ask also reads what was settled there.

At a natural point, like a plan agreed or a core settled, the AI saves a **checkpoint**, a version of the deck you can compare with later. See [Versions and Compare](#versions-and-compare).

## When an answer goes wrong

- "That answer hit the length limit and stopped early" or "This turn stopped after 20 rounds of lookups": whatever it proposed is pencilled in. Say "go on" and it picks up from there.
- "Build the rest hit the length limit before it finished": whatever it proposed is pencilled in. Press **Build the rest** again for the slots still empty.
- A message whose answer failed or was stopped isn't saved. It stays on screen until the page reloads, so copy it first if you want to send it again.
- Your brews are private to you, like your decks.
