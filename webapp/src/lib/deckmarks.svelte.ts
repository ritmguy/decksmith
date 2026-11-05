/**
 * Marks on the deck page's card list, set from beside it (plans/deck-panel.md
 * F4). The panel and the list are siblings: an answer in Ask names a card,
 * an Add in Upgrades picks one to take out, and in both the reader's eye
 * belongs on the row in the list, which neither component owns. One store,
 * read by `CardRow`, rather than threading two props through `DeckCards`.
 *
 *   lit  the card a link or a suggestion is pointed at (hover or focus)
 *   out  the card an Add will take out, until the swap lands or is cancelled
 *
 * Both are oracle ids, '' for none. The deck page clears them when it opens
 * another deck: ids are global, and a mark must not follow the reader.
 */
export const deckmarks = $state({ lit: '', out: '' })

export function clearMarks() {
  deckmarks.lit = ''
  deckmarks.out = ''
}
