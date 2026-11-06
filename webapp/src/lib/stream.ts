/**
 * The one SSE reader. Two surfaces stream from this engine — the deck's Ask
 * tab and the Brew turn (Build's brief and one-shot build did too, until
 * Build retired in brew-merge Stage B) — and each had, or was about to have,
 * its own copy of the same twenty lines: read, decode, split on a blank line,
 * strip `data: `, JSON.parse.
 *
 * Copies of a parser are how a contract drifts. The contract is one thing
 * (`{delta} | {thinking} | {stage} | {error} | {done}`, plus the tool loop's
 * `{tool, summary}`, Brew's `{batch} | {thesis} | {risk} | {field_edit}` and
 * Ask's `{handoff}`), so its reader is one thing too.
 *
 * `on` is called per event with the parsed object. It throws whatever the
 * server sent as `error`, so every caller's try/catch keeps working the way
 * AskDeck's already did.
 *
 * A 401 here is a session that expired mid-page, and it goes to sign-in the
 * same way `api.ts` sends one -- one rule for "signed out", in one place.
 */
import { ApiError, signedOut, never } from './api'
import type { BrewBatch, BrewRisk, Thesis, FieldEdit, Handoff } from './types'

export type SseEvent = {
  delta?: string
  thinking?: string
  stage?: string
  /** Brew and Ask (the tool loop, `turn.py`): a lookup the model made, as one
   *  line. */
  tool?: string
  summary?: string
  /** Brew only: a batch, after the engine checked it, now pencilled in. */
  batch?: BrewBatch
  thesis?: Thesis
  risk?: BrewRisk
  /** Brew only (UI revamp U6): a field tidy-up the turn PROPOSED; the page
   *  draws it as a button and nothing changes until the member presses it. */
  field_edit?: FieldEdit
  /** Ask only (brew-merge M4): what Ask settled, offered as "Brew these
   *  changes". Typed, never on `delta`: a fenced json block dug out of prose
   *  would put structure where the page renders words. */
  handoff?: Handoff
  /** Brew's fill turn opens with `{stage: 'filling', slots: N}` (M2). */
  slots?: number
  error?: string
  done?: boolean
  [k: string]: unknown
}

export async function readSse(
  url: string,
  body: unknown,
  on: (e: SseEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const r = await fetch(url, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  // A non-200 carries FastAPI's `detail`, which is the sentence worth showing
  // — "no LLM provider is configured" beats "Service Unavailable". Thrown as
  // an `ApiError` so the status and the rest of the body survive for a caller
  // that wants them (Build's 400 carried a ready-made Brew handoff in its body
  // until Build retired); a plain Error would throw them away. `.message` is
  // what Ask and the Brew turn show, unchanged.
  if (!r.ok || !r.body) {
    if (signedOut(url, r.status)) return never()
    const payload = await r.json().catch(() => null)
    throw new ApiError(typeof payload?.detail === 'string' ? payload.detail : r.statusText,
                       r.status, payload)
  }
  const reader = r.body.getReader()
  const dec = new TextDecoder()
  let buf = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buf += dec.decode(value, { stream: true })
    let i
    while ((i = buf.indexOf('\n\n')) >= 0) {
      const chunk = buf.slice(0, i)
      buf = buf.slice(i + 2)
      if (!chunk.startsWith('data: ')) continue
      const e: SseEvent = JSON.parse(chunk.slice(6))
      if (e.error) throw new Error(e.error)
      on(e)
    }
  }
}
