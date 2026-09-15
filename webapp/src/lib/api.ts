// Thin fetch layer. Identity rides on the session cookie, which the server sets
// HttpOnly and the browser sends by itself -- this file never names a user.
// (Until 2026-09-15 every call carried `?user=` copied off the page's URL.)

/** A non-2xx answer, with the status kept. The message is still FastAPI's
    `detail`, so every existing `e.message` catch reads the same sentence it
    always did; the status is for the few callers whose answer depends on it
    -- the admin page's 403, the sign-in form's 429 -- and `body` carries the
    rest of the payload, e.g. `retry_after`. */
export class ApiError extends Error {
  status: number
  body: Record<string, unknown> | null
  constructor(message: string, status: number, body: Record<string, unknown> | null) {
    super(message)
    this.status = status
    this.body = body
  }
}

/**
 * The session is gone: go and get a new one, then come back here.
 *
 * A FULL page load, not `navigate()` (plan D20). Module state outlives
 * components in this app -- `askbus` keeps a deck's conversation, `formats()`
 * below is cached, Build holds its messages -- and deck ids are per user, so
 * whoever signs in next must start from a fresh module graph or they can meet
 * the previous person's conversation under their own deck 3.
 *
 * Not for `/api/auth/*`: a wrong password is a 401 too, and it belongs on the
 * form as a sentence, not as a bounce back to the page the form is already
 * on. Not on `/login` itself either, which would reload itself forever.
 *
 * Returns true when it has started the redirect; the caller then hands back a
 * promise that never settles, so the page underneath does not flash "Couldn't
 * reach the engine" in the half-second before the browser leaves.
 */
export function signedOut(path: string, status: number): boolean {
  if (status !== 401 || path.startsWith('/api/auth/')) return false
  if (location.pathname === '/login') return false
  location.assign('/login?next=' + encodeURIComponent(location.pathname + location.search))
  return true
}

export const never = <T>() => new Promise<T>(() => {})

async function req(method: string, path: string, body?: unknown) {
  const r = await fetch(path, {
    method,
    headers: body !== undefined ? { 'content-type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (!r.ok) {
    if (signedOut(path, r.status)) return never()
    let detail = r.statusText
    let payload: Record<string, unknown> | null = null
    try {
      payload = await r.json()
      if (typeof payload?.detail === 'string') detail = payload.detail
    } catch { /* not json */ }
    throw new ApiError(detail, r.status, payload)
  }
  return r.json()
}

export const get = (path: string) => req('GET', path)
export const post = (path: string, body?: unknown) => req('POST', path, body)
export const del = (path: string) => req('DELETE', path)

/** For the endpoints that answer in text rather than JSON -- the decklist
    export is the only one, because a decklist IS text and wrapping 100 lines
    in JSON only to unwrap them here buys nothing. It lives in this file and
    not at the call site so a signed-out 401 is handled once, the same way. */
export async function text(path: string): Promise<string> {
  const r = await fetch(path)
  if (!r.ok) {
    if (signedOut(path, r.status)) return never()
    throw new ApiError(r.statusText, r.status, null)
  }
  return r.text()
}

/** One row of `GET /api/formats` (contract C5). `measured` is the server's
    answer to "can a deck in this format be compared to anything?" -- the
    format table crossed with `baselines(fmt)["n"] >= MIN_POPULATION`. */
export type Format = {
  key: string
  name: string
  deck_size: number
  has_commander: boolean
  sideboard: boolean
  measured: boolean
  population: string | null
  n: number
}

// Fetched ONCE per page load and shared: Import and BuildDeck sit on the same
// page 650px apart, and two selects disagreeing about which formats exist is
// the bug this endpoint was added to end (5a finding 20). A rejection is not
// cached -- a retry after the engine comes back must be able to succeed.
let _formats: Promise<Format[]> | null = null

export const formats = (): Promise<Format[]> =>
  (_formats ??= get('/api/formats').catch((e) => { _formats = null; throw e }))
