import { heard } from './money.svelte'
import type { AskTurn, BrewApply, BrewListRead, BrewSeed, BrewState, BrewSummary, Comparison, DeckVersion, FieldList, FieldRecord, Handoff, LandingResult, Thesis } from './types'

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
 * below is cached, `firstTurn` holds a brew's pending line -- and deck ids are
 * per user, so whoever signs in next must start from a fresh module graph or
 * they can meet the previous person's conversation under their own deck 3.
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
  // Every `_base()` answer says whose money its prices are in.
  const out = await r.json()
  heard(out)
  return out
}

export const get = (path: string) => req('GET', path)
export const post = (path: string, body?: unknown) => req('POST', path, body)
export const patch = (path: string, body?: unknown) => req('PATCH', path, body)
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

// Fetched ONCE per page load and shared: Import and the Brew start box sit on
// the same page, and two selects disagreeing about which formats exist is the
// bug this endpoint was added to end (5a finding 20). A rejection is not
// cached -- a retry after the engine comes back must be able to succeed.
let _formats: Promise<Format[]> | null = null

export const formats = (): Promise<Format[]> =>
  (_formats ??= get('/api/formats').catch((e) => { _formats = null; throw e }))

// ----------------------------------------------------------------- brew
//
// plans/brew.md. One helper per route in `decksmith/brew.py`'s docstring, so
// the route list lives in one place on this side too, and every caller gets
// the contract's type rather than the `any` that `req` answers with. The turn
// itself streams, so it goes through `readSse`, not here -- `brewTurnUrl` is
// only its address.

export type Effort = 'low' | 'medium' | 'high'

/** What `POST /api/brew` takes. `name` is optional: the server names a brew
    after its seed when none is given. So is `effort`: the deck page's "Brew
    this deck" leaves it to the server's default (D12). */
/** brew-merge: `bo` is ignored on a Commander format; effort defaults by
    frame when omitted (M10: medium Commander, high 60-card); `from_ask` is
    Ask's handoff (M4). */
export type BrewStart = { seed: BrewSeed; format: string; bo?: 1 | 3; effort?: Effort; name?: string
                          commander?: string; budget?: number | null; bracket?: number | null
                          prefer_owned?: boolean
                          from_ask?: { transcript: AskTurn[]; handoff: Handoff } }

/** `PATCH /api/brew/{id}`. `thesis` is PARTIAL -- the person may write any one
    field, `job.mine` included -- so nothing here has to resend the rest. */
/** `thesis.win_cons` goes up as lines of text: a line that comes back
 *  unchanged keeps the cards it named. `clear_side` empties the sideboard,
 *  sent with `bo: 1` only when the person said yes to clearing it (4d). */
export type ThesisPatch = Partial<Omit<Thesis, 'win_cons'>> & { win_cons?: string[] }
export type BrewPatch = { bo?: 1 | 3; effort?: Effort; status?: 'draft' | 'done'
                          thesis?: ThesisPatch; clear_side?: boolean
                          /** Commander only (brew-merge); `bo` is refused there. */
                          budget?: number | null; bracket?: number | null; prefer_owned?: boolean }

export const brews = (): Promise<{ brews: BrewSummary[] }> => get('/api/brew')
export const createBrew = (b: BrewStart): Promise<{ deck_id: number }> => post('/api/brew', b)
export const brewState = (id: number): Promise<BrewState> => get(`/api/brew/${id}`)
/** The start page's three suggestions (Build's openers, moved in M5). */
export const brewOpeners = (): Promise<{ openers: string[] }> => get('/api/brew/openers')
/** Your field on MTGA, per format (brew-merge M7, the Sideboard page). */
export const fieldRecord = (fmt: string): Promise<FieldRecord> => get(`/api/field/${fmt}/record`)
/** What a box's text would read as before it is sent: the decklists in it,
    read by the server's own parser (plans/brew-import.md D45). No AI call. */
export const readBrewText = (text: string, format?: string): Promise<BrewListRead> =>
  post('/api/brew/read', { text, format })
export const updateBrew = (id: number, p: BrewPatch): Promise<BrewState> =>
  patch(`/api/brew/${id}`, p)
/** Toggle one card of a pencilled (or reopened) batch. Striking an ADD takes
    it out of the deck; striking a REMOVE puts the card back. Again undoes. */
export const strikeCard = (id: number, c: { batch_id: number; oracle_id: string; zone: string }):
  Promise<BrewState> => post(`/api/brew/${id}/strike`, c)
/** Put a kept batch back under the pencil (D5: nothing committed is locked). */
export const reopenBatch = (id: number, batch_id: number): Promise<BrewState> =>
  post(`/api/brew/${id}/reopen`, { batch_id })
/** Keep all (M11): keep what is pencilled without sending a message -- every
    open batch, or only `batch_id`. Struck cards stay out, as a message keeps. */
export const keepBatches = (id: number, batch_id?: number): Promise<BrewState> =>
  post(`/api/brew/${id}/keep`, batch_id === undefined ? {} : { batch_id })
export const brewTurnUrl = (id: number) => `/api/brew/${id}/turn`
/** What Apply would do to the deck the brew came from (brew-apply D38-D41). */
export const applyPreview = (id: number): Promise<BrewApply> => get(`/api/brew/${id}/apply`)
/** Apply it. A conflict without `force` writes nothing: `apply.applied` is
    false and `apply.conflict` says what moved on the original. */
export const applyBrew = (id: number, force = false): Promise<BrewState & { apply: BrewApply }> =>
  post(`/api/brew/${id}/apply`, { force })

// Deck history (D25) and the diff (D26). For ANY deck, not only a brew.
export const deckVersions = (deckId: number): Promise<{ versions: DeckVersion[] }> =>
  get(`/api/deck/${deckId}/versions`)
export const saveVersion = (deckId: number, label?: string): Promise<DeckVersion> =>
  post(`/api/deck/${deckId}/versions`, label ? { label } : {})
/** `a`/`b` are refs: `deck:<id>` (the list as it is now) or `version:<id>`. */
export const compareRefs = (a: string, b: string): Promise<Comparison> =>
  get(`/api/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`)

// ------------------------------------------------- a list behind the field
//
// plans/field-lists.md. The archetype's most typical recent list, and the one
// button that makes it the member's own deck. The format is the list's own
// event's, chosen by the server; the page only names the deck.

export const fieldList = (format: string, archetype: string): Promise<FieldList> =>
  get(`/api/field/list?format=${encodeURIComponent(format)}&archetype=${encodeURIComponent(archetype)}`)

export const importFieldList = (metaDeckId: number, name: string): Promise<LandingResult> =>
  post(`/api/field/list/${metaDeckId}/import`, { name })
