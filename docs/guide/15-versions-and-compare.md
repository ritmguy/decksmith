---
title: Versions and Compare
summary: Saved versions of a deck, and putting two decks, or two versions of one, side by side to see what changed.
pages: /compare /deck/*
---

Any deck in Whetstone can keep **versions**: saved copies of its list from earlier. **Compare** puts two of them side by side, or two different decks, and shows what changed. Neither one uses the AI, so both work whether or not it's switched on.

## Versions

On a deck page, press **versions** at the end of the line under the deck's name, the one with the card count. "Saved versions of this deck. One is kept whenever the list is replaced (a brew applied to it included), at each Brew checkpoint, and whenever you save one here."

A version is kept:

- **what the brew started from**: when a brew starts from one of your decks or a pasted list, the list it started with is saved as soon as its cards come in. That's what the status bar's "changed since start" counts from. See [Brew](#brew);
- **before the list was replaced**: whenever you change the deck with **Update from list**, the list as it was just before is saved, so you can always see what an update changed. Applying a brew to the deck saves one too, labelled **before applying** and the brew's name. See [Apply to your deck](#brew-apply-to-your-deck);
- **the list Apply sent**: on a brew, each time you apply it to the deck it came from. The status bar's "changed since you applied" counts from the latest one;
- at each **Brew checkpoint**, when the AI marks a natural point in a build. See [Brew](#brew);
- **before clearing the sideboard**, when a brew switches to Bo1 and you choose to clear it;
- **saved by hand**: type a label if you like ("before the new set") and press **Save this version**.

A single **− 1 +** or **⇄ swap** doesn't save one. A version for every card would bury the ones that matter.

Each version shows when it was saved, its label or why it was kept, and how many cards it had. **compare with now** opens Compare between that version and the deck as it is today.

> A version is a record, not an undo button. Whetstone can't put an old version back for you, but Compare shows exactly which cards changed, so you can put them back with **− 1 +** or **Update from list**.

## Compare

The quickest way in is the **Compare** button on a deck page, next to **Export**. It opens on the comparison you most likely want:

- **a brew that started from one of your decks**: what it started from against how it is now, so you see everything the build changed. Once you've applied it, it starts from what you last applied instead;
- **a deck you started a brew from**: the deck against that brew (the newest one, if there are several);
- **any other deck**: the picker, with this deck already on **b**. Choose **a** and press **Compare**.

You can also open it from **compare with now** on a version, or go to [Compare](/compare) and pick two things:

1. A deck for **a**, and a deck for **b**.
2. For each side, leave it on **as it is now**, or choose one of that deck's saved versions.
3. Press **Compare**.

Everything reads from **a** to **b**: what b has that a doesn't.

- **Cards** lists what **came in** and what **went out**, in copies. Trimming a playset to two shows as 2 going out, not a changed line. Sideboard cards are tagged **side**. "The same cards." means nothing moved.
- **Measures** is every number Whetstone measures on both, with **a**, **b** and the **change**, grouped under headings: the deck size, lands, the curve, **colour sources** ("blue sources"), **cast on time** ("Counterspell cast on time"), for a brew its **win conditions** ("a win con seen by turn 4"), the roles, the themes, and for Historic the wildcard cost. Chances show as percentages, and a chance's change in points: 62% to 68% is **+6 pts**.

The changes aren't coloured good or bad. Whether three more lands is better depends on the deck, and the deck page is where that gets judged. Here the sign only says which way it moved.

Press **compare something else** to pick again.

## Good uses

- What changed since the last time you pasted a new list in from Moxfield or Arena.
- A deck now against the same deck before a new set came out.
- Two of your decks of the same archetype, to see where they really differ.
- A brew against the deck it started from (that's what its **Compare** button opens), or against the AI's last checkpoint. In Brew, the AI can make the same comparison itself.
