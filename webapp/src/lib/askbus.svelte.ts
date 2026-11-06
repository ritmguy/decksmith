/**
 * The Ask tab's conversation, and one question in flight from anywhere to it.
 *
 * It lives outside the component for two reasons. "Explain this finding"
 * fires from inside a `<details>` three components deep while the chat sits
 * in a sibling tab that is not even mounted yet — `pending` carries the
 * question across that gap. And the deck page destroys a tab's component when
 * you leave it, so a conversation held in `AskDeck` died every time someone
 * went back to the findings to look something up; holding it here means you
 * can check a number mid-answer and come back to it. A stream in flight even
 * keeps writing while you are on another tab.
 *
 * `scope` is the identity, and it is NOT the deck id alone. Deck ids are
 * recycled: `deck.id` is a rowid alias, so deleting the newest deck and making
 * another hands the new one the dead deck's number. Measured live -- deck 199
 * created, asked about, deleted, and the replacement came back as 199 -- and
 * the guard below then read "same deck, keep the log", so the FIRST deck's
 * conversation surfaced under the SECOND one and was posted back as history.
 * The model, shown a deck missing the cards it could see itself recommending,
 * concluded it had got the card names wrong. It had not.
 *
 * `edit._next_deck_id` stopped the recycling at the source; this key means the
 * chat is right anyway -- on a database that already recycled one, and on any
 * future path that inserts a deck without going through there.
 */
// `thinking` arrived with the reasoning-delta work and this type never learned
// about it -- fine at runtime, wrong on paper, and invisible because nothing
// ran svelte-check. It is the first thing that tooling ever caught. Optional
// because only an assistant reply carries one, and only when the model streams
// reasoning; `content` is always present.
import type { DeckBundle, Handoff } from './types'

export type Msg = {
  role: 'user' | 'assistant'
  content: string
  thinking?: string
  /** The lookups an answer made (brew-merge M4: Ask runs on the engine's tool
   *  loop), one line each, as the stream's `tool` events said them. */
  tools?: { name: string; summary: string }[]
  /** What Ask settled when the person asked for a change: Ask never writes,
   *  so this is offered as "Brew these changes". */
  handoff?: Handoff
  /** The deck's `updated_at` when the handoff arrived. The button stands
   *  while the deck still reads the same; an edit since makes it stale. */
  at?: string | null
  /** The brew the button opened, once pressed: pressed again it would hand
   *  the same change over twice, so it becomes a link instead. */
  brewed?: number
}

/** What Ask needs from the deck page to start a brew from a handoff
 *  (`createBrew`): the format, Bo1 for a 60-card deck with no sideboard as
 *  "Brew this deck" sends it (none for Commander, which has no best-of), and
 *  the deck's version, so a handoff from before an edit is not pressed.
 *  `singleton`: a Commander-frame deck, one of each card. */
export type Brewing = { format: string; bo?: 1 | 3; version: string | null; singleton: boolean }

export const brewing = (b: DeckBundle, commander: boolean | null): Brewing => ({
  format: b.deck.format,
  version: b.deck.updated_at,
  singleton: !!commander,
  ...(commander ? {} : { bo: b.sideboard?.size ? 3 : 1 }),
})

export const askbus = $state({
  pending: '',
  deckId: null as number | null,
  scope: '' as string,
  messages: [] as Msg[],
  draft: '',
  busy: false,
  error: '',
})

/** The identity a conversation belongs to: the deck's id AND when that row was
 *  created, because the id on its own is reused. */
export const scopeOf = (deckId: number, createdAt: string | null | undefined) =>
  `${deckId}:${createdAt ?? ''}`

/** Called by AskDeck at mount. A different deck starts a new conversation. */
export function focus(deckId: number, scope: string) {
  if (askbus.scope === scope) return
  askbus.deckId = deckId
  askbus.scope = scope
  askbus.messages = []
  askbus.draft = ''
  askbus.busy = false
  askbus.error = ''
}
