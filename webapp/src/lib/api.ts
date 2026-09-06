// Thin fetch layer. Every call carries ?user= when the URL has one -- the
// same convenience-not-security convention the server has always had.
import { route } from './router.svelte'

function withParams(path: string) {
  const user = route.params.get('user')
  const sep = path.includes('?') ? '&' : '?'
  return user ? `${path}${sep}user=${encodeURIComponent(user)}` : path
}

async function req(method: string, path: string, body?: unknown) {
  const r = await fetch(withParams(path), {
    method,
    headers: body !== undefined ? { 'content-type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (!r.ok) {
    let detail = r.statusText
    try { detail = (await r.json()).detail ?? detail } catch { /* not json */ }
    throw new Error(detail)
  }
  return r.json()
}

export const get = (path: string) => req('GET', path)
export const post = (path: string, body?: unknown) => req('POST', path, body)
export const del = (path: string) => req('DELETE', path)

/** For the endpoints that answer in text rather than JSON -- the decklist
    export is the only one, because a decklist IS text and wrapping 100 lines
    in JSON only to unwrap them here buys nothing. Same `?user=` convention;
    that is the whole reason it lives in this file and not at the call site. */
export async function text(path: string): Promise<string> {
  const r = await fetch(withParams(path))
  if (!r.ok) throw new Error(r.statusText)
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
