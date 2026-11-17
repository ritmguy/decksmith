---
title: Match log
summary: Your MTG Arena games, read from your own MTGA log — what you played, who you faced, and each game turn by turn.
pages: /match-log
---

The **Match log** is for players who play MTG Arena. MTGA writes a log of what happens in your games. Add it to Whetstone after you play, and it keeps your games: the deck you played, the deck you faced, whether you won, and each game turn by turn. Your [field](#sideboard-your-field), Brew, Ask and your deck pages learn from it too. It's yours alone: nobody else in the pod sees it. Adding a log doesn't use the AI and costs nothing.

**Match log** shows in the menu once you've added your first log. Before that, get to it from **Your field** on the [Sideboard](#sideboard-your-field) page's historic tab.

## Adding your MTGA log

**Before your first one:** in MTGA, open **Options**, then **Account**, and turn on **Detailed Logs (Plugin Support)**. Then quit MTGA and start it again. Games played before that aren't in the log. It's a setting on each computer, so on a new computer, turn it on again.

**Adding it:**

1. On the **Match log**, press **Add your MTGA log**.
2. Pick **Player.log** and **Player-prev.log**. You can pick both at once. On a Mac they're in `~/Library/Logs/Wizards Of The Coast/MTGA/`, and Finder hides that folder, so you can't click your way to it. Pressing the button copies the folder for you: in the window that opens, press **⌘⇧G**, then **⌘V** and **Return**.
3. Whetstone reads them and says what came in, like **Added 3 matches: you won 2.** If something went wrong, like Detailed Logs being off, it says so right under that line. Press **See what came in** for the rest. It opens a window with three tabs, and it never opens by itself.

**Add them after every session or two.** MTGA keeps only your last two sessions: **Player.log** is this one and **Player-prev.log** the one before. Each time MTGA starts, the oldest is gone, and the games in it go with it. Adding the same log twice is fine: matches already in are counted once.

## Your games

Every game in the logs you've added, newest first: the day, the deck you played, the deck you faced, and whether you won, with on the play or the draw, how many turns, and who conceded. Press **turn by turn** to open one.

- A game added before Whetstone kept games turn by turn, or played with Detailed Logs off, says **no record**. Its result still counts, but it can't be opened.
- On a deck's page, **turn by turn** in the [on MTGA](#reading-a-deck-on-mtga) line opens the Match log with just that deck's games.

## Turn by turn

One game, a turn at a time, as your log recorded it. It says what happened, not whether it was right.

- The top line says whether you won, on the play or the draw, how many turns, and who conceded. Lots of games end in a concession, so life at the end doesn't say who was ahead.
- **You kept** is your opening hand.
- Each turn says whose it was and both life totals at its end. Your turns also say how many lands you had by the end of the turn, how much mana you spent, and your **hand** after your draw.
- **You** and **They** say what each of you drew, played and cast, in order. Their draws are hidden from you, so they're counted, not named.
- **Their hand showed** is what a card like Thoughtseize revealed, and **you took** the card you picked from it.
- **Could have cast** is a card you could still have paid for, with the lands you had untapped, when you passed the turn, and couldn't cast later in the turn because it's sorcery speed.
- **Held** is an instant, or a card with flash, that you kept with the mana up for it. That's usually a choice, not a mistake.
- Mana from something other than a land, like a creature or a Treasure, isn't counted, so a card can be missing from those two lines, but it's never in them by mistake.
- If Whetstone couldn't follow every turn of a game, it says so at the top, and some of the turns may be missing things.
- Card names open the card viewer.

## Naming the decks you faced

The MTGA window has three tabs:

- **What came in** lists each match, the deck you played and whether you won, and the wildcards you had. **On MTGA, not in your decks** lists decks you played, queued or saved in MTGA that aren't in your Whetstone decks. Press **bring it in** to add one. Nothing is added unless you press it. At the end, **Next: name N opponents** takes you on.
- **To name** shows one opponent at a time whose cards don't match any deck Whetstone knows: the day, your deck, whether you won, and what they showed. Type what deck it was, like "Goblins". The box suggests names you've used before and the archetypes Whetstone knows, but what you type is kept exactly as you typed it. Press **Name it**: you only name a deck once, because later matches with the same cards get the name too. **Skip** leaves it for next time. **Don't know** means it's never asked about again: the match still counts in your record, but it isn't listed in the table. The **2 to name** link beside **Add your MTGA log** opens straight on this tab, and the AI may also ask you what one was.
- **Your field** lists the decks you've named or pasted, with **rename**, **merge** and **forget**. Use **merge** when two names mean one deck, like "Azorious Control" and "Azorius Control": pick the name to keep, and their sightings and key cards add up. **Forget** removes one, and its MTGA matches go back to **To name**. Merge and forget ask once more, because they can't be undone. **rename or merge** beside **Add your MTGA log** opens this tab.
- A match that was still going when the log ended comes in with your next log.

## What's kept, and what isn't

Whetstone keeps your matches and each game turn by turn: when you played, won or lost, on the play or the draw, mulligans and turns, the deck you played, your hand, what each of you drew, played and cast, life totals, the cards your opponents showed, and your wildcards. The log file itself is thrown away as soon as it's read, along with every name in it, yours and your opponents', and your account. Like your decks, what's kept is only yours.

**Cards they showed** are the ones that hit the table or were revealed. A card they never drew is never seen, so "Thoughtseize in 3 of 20 matches" means at least 3.
