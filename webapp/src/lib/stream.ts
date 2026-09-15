/**
 * The one SSE reader. Three surfaces stream from this engine — the deck's Ask
 * tab, the builder's brief, and the build itself — and each had (or was about
 * to have) its own copy of the same twenty lines: read, decode, split on a
 * blank line, strip `data: `, JSON.parse.
 *
 * Copies of a parser are how a contract drifts. The contract is one thing
 * (`{delta} | {thinking} | {stage} | {spec} | {error} | {done}`), so its
 * reader is one thing too.
 *
 * `on` is called per event with the parsed object. It throws whatever the
 * server sent as `error`, so every caller's try/catch keeps working the way
 * AskDeck's already did.
 *
 * A 401 here is a session that expired mid-page, and it goes to sign-in the
 * same way `api.ts` sends one -- one rule for "signed out", in one place.
 */
import { signedOut, never } from './api'

export type SseEvent = {
  delta?: string
  thinking?: string
  stage?: string
  spec?: Record<string, unknown>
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
  // — "no LLM provider is configured" beats "Service Unavailable".
  if (!r.ok || !r.body) {
    if (signedOut(url, r.status)) return never()
    throw new Error((await r.json().catch(() => null))?.detail ?? r.statusText)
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
