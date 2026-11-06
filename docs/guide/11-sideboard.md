---
title: Sideboard
summary: The tournament field for Modern, Standard and Historic — who you'll face, what's rising, and what sideboards want — and your own field from your MTGA log.
pages: /sideboard
---

The **Sideboard** page is for 60-card players. It reads recent tournament decks and shows you the field: what's popular, what's winning, what's rising, and what people bring in after game one. On the **historic** tab it also shows [your field](#sideboard-your-field): the decks you've faced on MTGA, from your own log.

Switch formats with **modern**, **standard** and **historic** under the title. The tournament field is the same for every member; your field is yours alone. Each section's **ⓘ**, beside its heading, says how its numbers were counted.

## Where the decks come from

- **Modern and Standard:** public decklists from online tournament events, added every morning. They lean toward decks that did well, because the lists that get published are mostly strong finishes.
- **Historic:** the **109 decks from Arena Championship 12** (May 2026), from magic.gg, the only Historic tournament lists published in the last year. It's one event with no match results, so read it as a sketch of what strong players brought.
- **Best of one:** no one publishes best-of-one lists. Your own MTGA log is the only best-of-one record there is, and it's what [Your field](#sideboard-your-field) reads.

## The numbers at the top

- **sideboard slots** — every sideboard card across the field, counting copies.
- **role-tagged** — how many of those slots have roles tagged.
- **archetypes** — how many are listed below.
- **matches** — recorded matches between known archetypes, and how many different pairings they cover. Historic has no match results, so it doesn't show there.

## Your field

On the **historic** tab, above the tournament field, **Your field** shows the decks you've faced on MTGA and how you did against each. It comes from your own MTGA log, so it's best of one, and it's yours alone: nobody else in the pod sees it.

- The line at the top counts your matches and your wins, like **7 matches on Nov 4 · you won 3**.
- The table lists each deck you faced, how many times, and your result: **won** or **lost**, or counts like **won 2, lost 1** when you've met it more than once. **Not named yet** holds the opponents you haven't named, and any who showed no cards before the match ended.
- **2 to name** opens the decks Whetstone couldn't recognise, one at a time. See [Naming the decks you faced](#sideboard-naming-the-decks-you-faced).
- **rename or merge** puts right a deck you've spelled two ways.
- Brew reads your field when it builds a 60-card deck, and so does Ask on a 60-card deck.

Other tabs don't show it.

### Adding your MTGA log

MTG Arena writes a log of what happens in your games. Add it to Whetstone after you play, and your field, Brew, Ask and your deck pages learn what you faced and how your decks did. Adding a log doesn't use the AI and costs nothing.

**Before your first one:** in MTGA, open **Options**, then **Account**, and turn on **Detailed Logs (Plugin Support)**. Then quit MTGA and start it again. Games played before that aren't in the log.

**Adding it:**

1. On **Sideboard**, open the **historic** tab and press **Add your MTGA log** under **Your field**.
2. Pick **Player.log** and **Player-prev.log**. You can pick both at once. On a Mac they're in `~/Library/Logs/Wizards Of The Coast/MTGA/`, and Finder hides that folder, so you can't click your way to it. Pressing the button copies the folder for you: in the window that opens, press **⌘⇧G**, then **⌘V** and **Return**.
3. Whetstone reads them and says what came in, like **Added 3 matches: you won 2.** Press **See what came in** for the rest. It opens a window with three tabs, and it never opens by itself.

**Add them every other day you play.** MTGA keeps only your last two sessions: **Player.log** is this one and **Player-prev.log** the one before. Each time MTGA starts, the oldest is gone. Adding the same log twice is fine: matches already in are counted once.

### Naming the decks you faced

The MTGA window has three tabs:

- **What came in** lists each match, the deck you played and whether you won, and the wildcards you had. **On MTGA, not in your decks** lists decks you played, queued or saved in MTGA that aren't in your Whetstone decks. Press **bring it in** to add one. Nothing is added unless you press it. At the end, **Next: name N opponents** takes you on.
- **To name** shows one opponent at a time whose cards don't match any deck Whetstone knows: the day, your deck, whether you won, and what they showed. Type what deck it was, like "Goblins". The box suggests names you've used before and the archetypes Whetstone knows, but what you type is kept exactly as you typed it. Press **Name it**: you only name a deck once, because later matches with the same cards get the name too. **Skip** leaves it for next time. **Don't know** means it's never asked about again: the match still counts in your record, but it isn't listed in the table. The **2 to name** link under **Your field** opens straight on this tab, and the AI may also ask you what one was.
- **Your field** lists the decks you've named or pasted, with **rename**, **merge** and **forget**. Use **merge** when two names mean one deck, like "Azorious Control" and "Azorius Control": pick the name to keep, and their sightings and key cards add up. **Forget** removes one, and its MTGA matches go back to **To name**. Merge and forget ask once more, because they can't be undone. **rename or merge** on the page opens this tab.
- A match that was still going when the log ended comes in with your next log.

### What's kept, and what isn't

Whetstone keeps your matches: when you played, won or lost, on the play or the draw, mulligans and turns, the deck you played, the cards your opponents showed, and your wildcards. The log file itself is thrown away as soon as it's read, along with every name in it, yours and your opponents', and your account. Like your decks, what's kept is only yours.

**Cards they showed** are the ones that hit the table or were revealed. A card they never drew is never seen, so "Thoughtseize in 3 of 20 matches" means at least 3.

## The field

"Who you'll sit across from." A sentence first names the biggest archetypes. Then each archetype with its **share** of all decks, how many decks that is, like **1,737 decks**, and **winning records**: the share of that archetype's decks that finished with more wins than losses. That counts decks, not games.

- The last column, like **since May**, says which way the archetype is moving: **▲** amber for growing, **▼** blue for shrinking, in percentage points, the same change as the table below. A stronger colour is a bigger move. **·** means it held level.
- Historic has no match results yet, so the **winning records** and **since May** columns don't show there. Its field is one event's decklists, so it shows who you'll face but not who is winning.

- Decks that matched no archetype are grouped by colour as Unknown, marked with a ?. Colour is all they have in common.
- The shares add up to less than 100%, because only the top archetypes are listed.

### One real list of an archetype

Tap an archetype's name to see one real decklist of it: the most typical of its recent lists, the one closest to what most of them play. It isn't the newest list or the best finish. The newest is whichever happened to be posted last, and every published list finished well, so neither says what the deck usually looks like.

- The line under the name says what it was picked from, like **The most typical of 163 Eldrazi lists from the last two weeks.** When there aren't 25 lists in two weeks it looks back a month, then at every list there is.
- Under that: who played it, the event, how they finished, the date, and a link to the original list.
- **FLEX** marks a card that fewer than half of those lists play: that player's own choice rather than the deck's core. With fewer than 8 lists nothing is marked, because there are too few to tell.
- Tap a card's name to see the card. **‹** and **›** step through the rest of its group.
- **Import this deck** adds the list to your decks, in that format, and opens it.
- The Unknown groups can't be opened: each is a mix of decks, not one deck.

## How it is moving

The biggest archetypes' share month by month, with how many decks each month holds. Historic's field is a single event, so this table doesn't show on that tab. A sentence above the table says who moved most, like "Eldrazi rose 6.1 points since May and leads the field. Boros Energy fell 7.3." Whetstone works it out from the table each time.

- Each share square is shaded: darker is a bigger share of that month, on one scale for the whole table.
- The small line beside each name draws the same months, on one scale for every row, so you can compare the rows' shapes. The hollow dot at the end is the month still filling.
- **change** is the share in the last full month minus the share in the first month shown, in percentage points, like **▲ 6.1 pts**. **▲** amber is rising and **▼** blue is falling, and the colour gets stronger as the move gets bigger. Its heading names the months it runs between, like **May to Oct**.
- The current month has a dashed border and says "to date", because it's still filling. It's left out of the change.
- Point at any square, or tap it, to read it in words.
- On a phone only the line, the last full month and the change fit. The line still draws every month.

## What the field plays

The most-played non-land maindeck cards:

- **copies** — the average number of copies in decks that run it.
- **share** — how many decks run it.
- **in winning decks** — the same share, among decks with a strictly winning record. Compare it with the share beside it. A 3-3 finish doesn't count. On Historic it reads **—**, because there are no results.

Tap a card's name to see the card.

## What sideboards want

The roles sideboard cards fill across the field: counterspells, spot removal, graveyard hate and so on, each with its share of the role-tagged slots and how many slots that is, like **57,752 slots**. It's weighted by copies, so four Leylines count four times. A card with several roles counts under each, so the column doesn't add up to 100%.

## Cards you could run

The sideboard cards the field plays most for each role, filtered to your colours.

- The line **Show cards castable in:** holds the colours **W U B R G**. Tap the ones your deck plays; a colour that's switched off shows as a hollow circle.
- Each role's heading gives its share of sideboard slots, like **counterspells 26.7% of sideboard slots**.
- Tap a role's name to see what counts as that role, and a card's name to see the card.
- **Show all** reveals the roles past the first eight.

It's a shortlist to start from, not a finished sideboard, and it hasn't seen your deck. Pick what answers the decks you expect to face and covers your own weak spots.

## No matchup win rates

You'll see "No matchup win rates." Archetype-against-archetype results need roughly a hundred matches per pairing to mean anything, and the biggest pairing is well short of that. Rather than show a number that could easily be wrong, the page shows none.

On Historic there are no matches to count at all: only the decklists were published, not the results.

## Your own sideboard

On a Modern or Standard deck page, the sideboard line under the strip describes your 15 cards but doesn't judge them. See [Reading your deck page](#reading-a-deck).
