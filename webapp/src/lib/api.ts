// Thin fetch layer. Every call carries ?user= when the URL has one -- the
// same convenience-not-security convention the server has always had.
import { route } from './router.svelte'

async function req(method: string, path: string, body?: unknown) {
  const user = route.params.get('user')
  const sep = path.includes('?') ? '&' : '?'
  const url = user ? `${path}${sep}user=${encodeURIComponent(user)}` : path
  const r = await fetch(url, {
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
