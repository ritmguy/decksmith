---
title: Adding a deck
summary: Pasting a list from Moxfield, Arena, MTGO or anywhere else, picking the format, and fixing lines that didn't match.
pages: /
---

There are three ways to get a deck in: paste a list, scan your paper cards, or build one with the AI. This section covers pasting. See [Scanning cards](#scanning-cards) and [Brew](#brew) for the other two.

Two more shortcuts: a deck you've played on MTG Arena can be brought in from the [Match log](#match-log-naming-the-decks-you-faced) with **bring it in**, and a tournament list can be imported from [Sideboard](#sideboard-one-real-list-of-an-archetype) with **Import this deck**.

## Open the paste box

- On **Decks**, press the **Import a deck** tile (or **Import your first deck** if you have none yet).
- Or on **Brew**, press **Import a decklist** next to "Already have a deck?".

Either way, a box opens over the Brew page, called **Add a deck you have**. Importing doesn't use the AI, so it works even when the AI isn't switched on.

## Paste your list

Copy the list from wherever it lives and paste it into **Decklist**. Whetstone reads the usual export styles:

- Moxfield and Archidekt exports, including their section headings. Archidekt's category tags, like "Sol Ring [Ramp]" or "[Maybeboard{noDeck}]", are read and then dropped.
- Arena lists. Set codes and collector numbers after a card name are ignored, including the ★ on a special printing. A **Companion** section goes to the sideboard.
- MTGO lists, where sideboard lines start with SB:, or where the sideboard is simply the last block after a blank line.
- ManaBox lists, or just one card per line, like 1 Sol Ring.

The headings it understands are **Commander**, **Deck** (or Main, Mainboard), **Sideboard** and **Maybeboard**. Maybeboard cards stay with the deck but never count toward anything — not the size, not the colours, not a single band.

### Commander decks: mark your commander

Put your commander under a **Commander** heading. The grey example inside the empty box shows the shape: a Commander line, your commander, a blank line, then Deck and the other 99. Most site exports already do this.

If you forget, the deck arrives with no commander in the command zone. You can fix that afterwards with **Update from list**. See [Editing a deck](#editing-a-deck).

## Pick the format

Choose **Format** before you import. It decides what your deck is compared with, and **it can't be changed later**.

- **Commander** and **Brawl** are compared with WotC precons and player-built Commander decks.
- **Modern** and **Standard** are compared with recent tournament decks in that format.
- **Historic** is compared with 109 Historic tournament decks: the lists from Arena Championship 12 (May 2026), the only ones published in the last year. That's a thin, dated yardstick, so read Historic comparisons loosely.
- **Pioneer**, **Legacy**, **Vintage** and **Pauper** sit under "checks only — no measured population yet". You can keep those decks here, but there's nothing to compare them with yet, so you only get the basic checks.

The line under the format says exactly what the deck will be measured against.

## Name it, or don't

- Type a **Deck name**, or leave it blank.
- A blank Commander deck is named after its commander, the way your pod says it: "Aurelia". If you already have an "Aurelia", the new one gets the commander's full name.
- A list that carries its own name (Arena exports often do) keeps that name.
- A blank Modern or Standard deck arrives with a placeholder name like "New deck". Press **rename** on the deck page to fix it.

## Import it

Press **Import deck**. Whetstone reads the list, checks every card, and measures the deck straight away. You'll see a line like "Aurelia is in — 100 cards." with a one-line summary of what the check found. Press **Open** and the deck's name to go to it.

## Lines that didn't match

A typo doesn't stop the import. Whetstone brings in every card it recognised and names the rest: "2 lines were not recognised as a card and left out:".

- Capitals don't matter. Spelling does: "Sol Rnig" won't match.
- For split and double-faced cards, the front name, the back name and the full name with // between the halves all match. A / with no spaces works too, the way Arena writes it.
- Accents and curly apostrophes don't have to be exact: "Nazgul" finds Nazgûl. Names printed in another language don't match — use the English name.
- Tokens, emblems and art cards aren't playable cards, so they're never added.
- Add the missing cards on the deck page with **Add a card**, or fix the lines with **Update from list**.

> If the import fails outright with "That import didn't work.", the box probably held no card lines. Check that you pasted the list itself and not a link to it.

## Quirks worth knowing

- A handful of card names belong to two different cards — "Fire" is the front of both Fire // Ice and Start // Fire. Rather than guess, Whetstone leaves the line out and lists it as unrecognised. Paste the full name, like "Fire // Ice", and it comes straight in.
- Pasting the same list twice makes two decks. To change a deck you already have, use **Update from list** on its page.
