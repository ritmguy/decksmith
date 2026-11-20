---
title: Match log
summary: Your MTG Arena games, read from your own MTGA log — what you played, who you faced, and each game turn by turn.
pages: /match-log
---

The **Match log** is for players who play MTG Arena. MTGA writes a log of what happens in your games. Add it to Whetstone after you play, and it keeps your games: the deck you played, the deck you faced, whether you won, and each game turn by turn. The top of the page counts how you're playing with each deck, the AI can review any game you open and turn what it notices into notes Whetstone counts, and your [field](#sideboard-your-field), Brew, Ask and your deck pages learn from it too. It's yours alone: nobody else in the pod sees it. Adding a log doesn't use the AI and costs nothing; only a review does.

**Match log** shows in the menu once you've added your first log. Before that, get to it from **Your field** on the [Sideboard](#sideboard-your-field) page's Historic tab.

## Adding your MTGA log

**Before your first one:** in MTGA, open **Options**, then **Account**, and turn on **Detailed Logs (Plugin Support)**. Then quit MTGA and start it again. Games played before that aren't in the log. It's a setting on each computer, so on a new computer, turn it on again.

**Adding it:**

1. On the **Match log**, press **Add your MTGA log**.
2. Pick **Player.log** and **Player-prev.log**. You can pick both at once. On a Mac they're in `~/Library/Logs/Wizards Of The Coast/MTGA/`, and Finder hides that folder, so you can't click your way to it. Pressing the button copies the folder for you: in the window that opens, press **⌘⇧G**, then **⌘V** and **Return**.
3. Whetstone reads them and says what came in, like **Added 3 matches: you won 2.** If something went wrong, like Detailed Logs being off, it says so right under that line. Press **See what came in** for the rest. It opens a window with three tabs, and it never opens by itself.

**Add them after every session or two.** MTGA keeps only your last two sessions: **Player.log** is this one and **Player-prev.log** the one before. Each time MTGA starts, the oldest is gone, and the games in it go with it. Adding the same log twice is fine: matches already in are counted once.

## How the page is laid out

The deck buttons at the top pick the deck for everything on the page: the record, the notes and your games. It opens on the deck you played last, and **All decks** counts everything together. A deck gets a button once you've played it three times.

- **On a laptop**, your games run down the left, and everything else sits on the right. A game you open shows on the right, beside the list, so you can go from one game to the next. **Close** puts the rest back.
- **On a phone**, each part is a card with its first few lines. Press the button on a card, like **trend and counts** or **all 25 games**, to open the whole of it, and **×** to close it. In a game, **Back** takes you to where you opened it from.

## How you're playing

The record for the deck picked at the top, counted from your games.

- **Record** is your wins and losses in matches, with the win %. **On the play** and **On the draw** split your games by who went first. **Mulligans** counts the games you sent a hand back. **Last 10** is your last ten matches, oldest on the left: a filled square is a win.
- These are counts, and small ones say little. Whetstone only calls a difference a pattern, like doing better on the draw than on the play, once there are 25 games on each side. Until then, read 3–2 as "five games", not as "60%".
- **How this deck is trending** is your win % after each match, oldest on the left, so the line ends on the record's own %. A dashed **new list** line marks where the deck's 60 changed in MTGA: point at it, or tap it, to see the cards that came in and went out.
- **When games end** puts each game on the turn it ended, wins on one row and losses on the other. Turns count both players', so turn 10 is your fifth turn or theirs.
- Press a point in either chart to open that game turn by turn. A game with no record is found in the list instead.
- **From the turn-by-turn records** counts three things across the deck's games: cards you **could have cast**, cards you **held** (both explained under [Turn by turn](#match-log-turn-by-turn)), and your **discard picks**, the cards you took after seeing their hand. **Show these games** narrows your games to the ones behind a count; **show all** brings the rest back.
- On a laptop, **When games end** and the three counts are folded under one line: press it to open them.

## Your games

Every game in the logs you've added for the deck picked at the top, newest first: the day, the deck you faced, and whether you won, with on the play or the draw, how many turns, and who conceded. Under **All decks** it says the deck you played too. Press a game to open it turn by turn.

- A game added before Whetstone kept games turn by turn, or played with Detailed Logs off, says **no record**. Its result still counts, but it can't be opened.
- On a deck's page, **turn by turn** in the [on MTGA](#reading-a-deck-on-mtga) line opens the Match log with just that deck's games.

## Turn by turn

One game, a turn at a time, as your log recorded it. It says what happened, not whether it was right.

- The top line says whether you won, on the play or the draw, how many turns, and who conceded. Under it is both players' life at the end. Lots of games end in a concession, so life at the end doesn't say who was ahead.
- **You kept** is your opening hand.
- Each turn says whose it was and both life totals at its end. Your turns also say how many lands you had by the end of the turn, how much mana you spent, and your **hand** after your draw.
- **You** and **They** say what each of you drew, played and cast, in order. Their draws are hidden from you, so they're counted, not named.
- **Their hand showed** is what a card like Thoughtseize revealed, and **you took** the card you picked from it.
- **Combat** is its own line: what attacked and what it attacked, what blocked what, and each hit. **Hit you for 3** adds up one attacker's damage to you; damage to a creature is said hit by hit, because that's what killed it. A token is named by its creature types, like **Elf Warrior token**.
- Lines also say what did things: **died to** an Elf Warrior token, **was destroyed by** Go for the Throat, **discarded** a card **to** Hopeless Nightmare. A planeswalker's ability shows as its loyalty cost, like **used Liliana of the Veil's +1**. Life lost or gained other than by damage says where it came from, like **lost 2 life to Hopeless Nightmare**.
- **Battlefield** is everything on each side as the turn's main phase began. The AI's review also knows each creature's power and toughness and each planeswalker's loyalty.
- Games added before Whetstone kept combat or the battlefield don't have those lines, unless their log is added again.
- **Could have cast** is a card you could still have paid for, with the lands you had untapped, when you passed the turn, and couldn't cast later in the turn because it's sorcery speed.
- **Held** is an instant, or a card with flash, that you kept with the mana up for it. That's usually a choice, not a mistake.
- Mana from something other than a land, like a creature or a Treasure, isn't counted, so a card can be missing from those two lines, but it's never in them by mistake.
- If Whetstone couldn't follow every turn of a game, it says so at the top, and some of the turns may be missing things.
- Card names open the card viewer.

## Reviewing a game

Open a game turn by turn and press **Review this game**. The AI reads the game's record and explains what happened. It takes about a minute, and it uses the AI, so it costs a little.

- A review always has the same parts: the game in one sentence, the **turning points**, **what the counts mean in this game** (which "could have cast" and "held" lines were mistakes and which were right, like a spare copy of a card already on the battlefield), **what to try**, and **what the record can't tell**.
- **What to try** is the AI's opinion from one game. One game can't say how a deck plays in general; that takes counting many games.
- A turn named in the review, like "turn 14", is a link: press it to jump to that turn, which lights up.
- The AI only sees the record, the 60 you played and what each card does, and the deck you faced if you've named it. For a game with combat in its record, it knows what attacked, blocked, hit and killed what. For an older game without it, it reads damage from life totals and says so when it can't tell.
- The review is kept with the game, so it's there next time you open it. **Review again** writes a new one and replaces it.
- If a review stops partway, nothing is kept, and the one you had before stays.

## Notes

A note is something a review noticed that might be a habit, like **When a game goes past turn 12, you lose.** When a review finishes, the AI turns its **What to try** into up to two notes, and they show under the review. For a review written before notes existed, press **make notes from this review**. Making notes uses the AI, so it costs a little; counting them doesn't.

- **Whetstone counts every note itself**, across all your games with that deck, so the number is never the AI's word: **held in 5 of 9 games**. A note about turns counts turns instead: **held on 9 of 13 turns, in 9 games**.
- **A second AI checks each note first.** It reads the note and three of your games, and tries to show that the count doesn't match the sentence. A note that fails is set aside, with what the check said.
- **How sure a note is** follows the count:
  - **too few games yet**: it applies in fewer than 3 games, so it says nothing yet;
  - **hunch**: 3 games or more;
  - **finding**: 25 games or more;
  - **held up**: games you played *after* the note was written agree with it, the strongest test there is;
  - **retired**: it held in half its games or fewer, or the games after it disagree.
- Counts update every time you add a log, and once a night.
- A note that needs combat or the battlefield only counts games whose record has them, and says how many older games it left out.
- **Show these games** narrows **Your games** to the ones the note applies in. **The game it came from** opens the reviewed game.
- **Set aside** holds the notes waiting for the check, the ones that didn't pass it, retired ones, and the ones you dismissed. **Dismiss** sets a note aside; it's kept, not deleted. **Check again** asks the checker about a note whose check didn't finish.
- **Brew and Ask use your notes.** When you [Ask](#ask) about a deck or [Brew](#brew) from it, the AI sees that deck's notes that passed the check, with their counts: hunches, findings and notes that held up, plus retired ones as notes that *didn't* hold, so it doesn't suggest them again. It calls a hunch a hunch. Each note says whether Brew and Ask use it, or what it's waiting for.
- A note about a deck that isn't in your decks yet can't be used: Ask and Brew both work on a deck in your decks. Bring the deck in from your MTGA log and its games and notes move onto it.

## Opponents

**Opponents** lists every deck you've faced on MTGA: how many times, how you did, and who named it. **you** means you named it; **Whetstone** means it matched a deck from the tournament lists. Press a deck to see the cards it showed and what you can do with it. These are counts, not win rates: a few matches against a deck can't say how the matchup goes. On a laptop it's under Notes, with the decks you've faced most first and **show all** for the rest. On a phone, its card shows the top five, and **all decks** opens the full list in the MTGA window below.

Some decks come in more than one list: a Weenie White built around Heliod, and a faster one with Archangel of Thune. Those are **builds**: the same plan with different cards, counted under one name and kept apart. A deck with builds says **2 builds** beside its name, and opening it shows each build with its own cards and record. A build you haven't named is shown by the cards only it has shown.

- **rename** renames the deck and every build of it.
- **merge** is for one deck you've spelled two ways, like "Azorious Control" and "Azorius Control": pick the name to keep, and their cards and matches join. It asks once more, because it can't be undone.
- **make it a build of…** puts this deck under another name as a build. It keeps its old name as the build's name, so nothing is lost.
- **make it its own deck** takes a build back out, under its build name. That undoes **make it a build of…**.
- **name this build** gives a build a name of its own, like "the aggressive one".
- **forget** removes the deck and its builds, and its matches go back to **to name**. It asks once more, because it can't be undone.

## Naming the decks you faced

The teal **Opponents** button beside **Add your MTGA log** says **· 2 to name** when there are decks to name, and opens the window where you name them. With nothing to name, it takes you to the Opponents list. The window has three tabs:

- **What came in** lists each match, the deck you played and whether you won, and the wildcards you had. **On MTGA, not in your decks** lists decks you played, queued or saved in MTGA that aren't in your Whetstone decks. Press **bring it in** to add one. Nothing is added unless you press it. At the end, **Next: name N opponents** takes you on.
- **To name** shows one opponent at a time whose cards don't match any deck Whetstone knows: the day, your deck, whether you won, and the cards they showed, as cards. Tap one to read it. Under **what deck was it?** are the names you've used, most faced first, with the cards each has shown, and a name that shares a card with this opponent says so. Pick one, or type: typing narrows the list, offers the archetypes Whetstone knows, and keeps a new name exactly as you typed it.
  - When you pick a name you've used, it asks **which build** it was. It picks the build that shares the most cards with this opponent, or **a new build** when none shares any. Change it if you know better, and give a new build a name if you like.
  - Press **Name it**. You only name a deck once: later matches with the same cards get the name too. **Skip** leaves it for next time. **Don't know** means it's never asked about again: the match still counts in your record, but it isn't listed.
  - On a phone the window fills the screen, and **Name it**, **Skip** and **Don't know** stay at the bottom.
- **Opponents** is the same list as the Opponents section, with the same buttons.
- A match that was still going when the log ended comes in with your next log.

## What's kept, and what isn't

Whetstone keeps your matches and each game turn by turn: when you played, won or lost, on the play or the draw, mulligans and turns, the deck you played, your hand, what each of you drew, played and cast, combat, what was on the battlefield, life totals, the cards your opponents showed, and your wildcards. Reviews and notes are kept with your games. The log file itself is thrown away as soon as it's read, along with every name in it, yours and your opponents', and your account. Like your decks, what's kept is only yours.

**Cards they showed** are the ones that hit the table or were revealed. A card they never drew is never seen, so "Thoughtseize in 3 of 20 matches" means at least 3.
