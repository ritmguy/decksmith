// The one-sentence headlines on Command Zone and Sideboard (UI revamp Stage 3).
//
// Findings taught the pattern the revamp spreads: say what the numbers add up
// to, THEN show them. Every sentence here is computed from the payload the
// page already holds -- nothing is written in, and nothing comes from a model
// (the browser never talks to one). When the data changes, the sentence does:
// on 2026-11-05 Modern's "Mardu Energy fell 7.6" became "Boros Energy fell
// 7.3" with no change here, once the classifier stopped reading the sideboard
// (a Surgical Extraction there had made ~870 Boros Energy decks "black").
//
// Pure functions over plain data, so a page passes what it has and nothing
// here knows about Svelte.

import { arch, nice } from './util'
import { roleName } from './roles'

const WORDS = ['no', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten']
/** 4 -> "four", 12 -> "12": words where a reader says them, figures past ten. */
export const count = (n: number) => (n >= 0 && n <= 10 ? WORDS[n] : String(n))
export const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)
/** ["a", "b", "c"] -> "a, b and c" */
export const and = (xs: string[]) =>
  xs.length <= 1 ? (xs[0] ?? '') : `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`
/** "2026-05" -> "May"; with the year when the span crosses one. English on
 *  purpose, unlike the app's dates: the name sits inside an English sentence
 *  ("Eldrazi rose 4.3 points since May"), and a German browser would make it
 *  "since Mai" (regional-settings R2, 2026-12-10). */
export function monthName(ym: string, withYear = false): string {
  const [y, m] = ym.split('-').map(Number)
  if (!y || !m) return ym
  const name = new Date(Date.UTC(y, m - 1, 1)).toLocaleString('en', { month: 'long', timeZone: 'UTC' })
  return withYear ? `${name} ${y}` : name
}
const pts = (x: number) => (Math.abs(x) * 100).toFixed(1)
const pct = (x: number) => (x * 100).toFixed(1)

// ------------------------------------------------------------- Command Zone

export type ZoneDeck = { name: string; usable: boolean
  rows: { role: string | null; status: string }[] }

/** What the decks × roles table adds up to, verdict first: which roles the
 *  pod's decks run more of than the band, which they run less of, and how
 *  many of the counts sit outside at all. Outside is "unusual, not wrong",
 *  so the words are "more" and "less", never "too many". */
export function zoneHeadline(decks: ZoneDeck[], roles: string[],
                             label: (d: ZoneDeck) => string): { lead: string; more: string } {
  const live = decks.filter(d => d.usable)
  if (!live.length) return { lead: '', more: '' }
  const above = new Map<string, ZoneDeck[]>(), below = new Map<string, ZoneDeck[]>()
  for (const r of roles) { above.set(r, []); below.set(r, []) }
  for (const d of live) for (const row of d.rows) {
    if (!row.role || !above.has(row.role)) continue
    if (row.status === 'high') above.get(row.role)!.push(d)
    else if (row.status === 'low') below.get(row.role)!.push(d)
  }
  const nAbove = [...above.values()].reduce((n, xs) => n + xs.length, 0)
  const nBelow = [...below.values()].reduce((n, xs) => n + xs.length, 0)
  const cells = live.length * roles.length
  if (!nAbove && !nBelow) {
    return { lead: `All ${count(live.length)} decks sit inside every band.`, more: '' }
  }
  const byCount = (m: Map<string, ZoneDeck[]>) =>
    roles.filter(r => m.get(r)!.length).sort((a, b) => m.get(b)!.length - m.get(a)!.length)
  const up = byCount(above), down = byCount(below)

  // The lead: the roles most decks run MORE of, else the ones they run less of.
  const leanUp = up.filter(r => above.get(r)!.length >= 2).slice(0, 2)
  const leanDown = down.filter(r => below.get(r)!.length >= 2).slice(0, 2)
  const lead = leanUp.length ? `Your decks lean on ${and(leanUp.map(roleName))}.`
    : leanDown.length ? `Your decks run light on ${and(leanDown.map(roleName))}.`
    : `${cap(count(nAbove + nBelow))} of ${cells} counts sit outside their band.`

  const said: string[] = []
  // Above: the two biggest, as counts -- or the deck, when it is one.
  // "Four run more anthems than the band, and three more spot removal."
  const ups = up.slice(0, 2).map((r, i) => {
    const ds = above.get(r)!
    const who = ds.length === 1 ? label(ds[0]) : count(ds.length)
    return i ? `${who} more ${roleName(r)}`
      : `${who} ${ds.length === 1 ? 'runs' : 'run'} more ${roleName(r)} than the band`
  })
  if (ups.length) said.push(`${cap(ups.join(', and '))}.`)
  // Below: decks named, roles that the same decks share grouped together.
  const groups = new Map<string, { decks: ZoneDeck[]; roles: string[] }>()
  for (const r of down) {
    const ds = below.get(r)!
    const key = ds.map(label).join('|')
    const g = groups.get(key) ?? { decks: ds, roles: [] }
    g.roles.push(r)
    groups.set(key, g)
  }
  for (const g of [...groups.values()].sort((a, b) => b.decks.length - a.decks.length).slice(0, 2)) {
    said.push(`${and(g.decks.map(label))} ${g.decks.length === 1 ? 'runs' : 'run'} less ${and(g.roles.map(roleName))}.`)
  }
  said.push(`In all, ${nAbove} of ${cells} counts are above their band and ${nBelow} below.`)
  return { lead, more: said.join(' ') }
}

// ---------------------------------------------------------------- Sideboard

export type TrendRowLite = { archetype: string; shares: number[]; change: number | null }
export type MonthLite = { month: string; partial: boolean }

/** "Eldrazi rose 6.1 points since May and leads the field. Boros Energy fell
 *  7.3." The biggest riser and the biggest faller among the rows the table
 *  shows, from the first month to the last COMPLETE one (the month still
 *  filling is left out, as the change column leaves it out). */
export function trendHeadline(rows: TrendRowLite[], months: MonthLite[], leader: string): string {
  if (!rows.length || !months.length) return ''
  const done = months.filter(m => !m.partial)
  const first = months[0].month, last = done[done.length - 1]?.month ?? first
  const since = monthName(first, first.slice(0, 4) !== last.slice(0, 4))
  const moved = rows.filter(r => r.change != null)
  if (!moved.length) return `Shares by month since ${since}.`
  const riser = moved.reduce((a, b) => (b.change! > a.change! ? b : a))
  const faller = moved.reduce((a, b) => (b.change! < a.change! ? b : a))
  const name = (r: TrendRowLite) => nice(arch(r.archetype))
  const out: string[] = []
  if (riser.change! > 0) {
    out.push(`${name(riser)} rose ${pts(riser.change!)} points since ${since}`
      + `${riser.archetype === leader ? ' and leads the field' : ''}.`)
  }
  if (faller.change! < 0) {
    out.push(out.length ? `${name(faller)} fell ${pts(faller.change!)}.`
      : `${name(faller)} fell ${pts(faller.change!)} points since ${since}.`)
  }
  return out.join(' ') || `Shares held within a point since ${since}.`
}

export function fieldHeadline(field: { archetype: string; share: number }[]): string {
  if (!field.length) return ''
  const n = (r: { archetype: string }) => nice(arch(r.archetype))
  const [a, ...rest] = field
  const next = rest.slice(0, 2).map(r => `${n(r)} at ${pct(r.share)}%`)
  return `${n(a)} leads the field at ${pct(a.share)}% of decks`
    + (next.length ? `, then ${and(next)}.` : '.')
}

export function staplesHeadline(staples: { name: string; share: number; avg_copies: number }[]): string {
  const s = staples[0]
  if (!s) return ''
  return `${s.name} is the most-played card outside lands: in ${pct(s.share)}% of decks, `
    + `${s.avg_copies.toFixed(1)} copies on average.`
}

export function demandHeadline(roles: { role: string; share: number }[]): string {
  const [a, b] = roles
  if (!a) return ''
  return b
    ? `${cap(roleName(a.role))} and ${roleName(b.role)} fill the most sideboard slots: `
      + `${pct(a.share)}% and ${pct(b.share)}% of the role-tagged ones.`
    : `${cap(roleName(a.role))} fills the most sideboard slots: ${pct(a.share)}% of the role-tagged ones.`
}

export function planHeadline(groups: { role: string; cards: { name: string }[] }[]): string {
  const g = groups[0]
  if (!g) return ''
  return `In these colours, ${roleName(g.role)} leads, with ${and(g.cards.slice(0, 3).map(c => c.name))}.`
}
