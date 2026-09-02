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
 * `deckId` is the scope: AskDeck clears the log when it mounts for a
 * different deck, so one deck's conversation can never surface on another.
 */
export type Msg = { role: 'user' | 'assistant'; content: string }

export const askbus = $state({
  pending: '',
  deckId: null as number | null,
  messages: [] as Msg[],
  draft: '',
  busy: false,
  error: '',
})

/** Called by AskDeck at mount. A different deck starts a new conversation. */
export function focus(deckId: number) {
  if (askbus.deckId === deckId) return
  askbus.deckId = deckId
  askbus.messages = []
  askbus.draft = ''
  askbus.busy = false
  askbus.error = ''
}
