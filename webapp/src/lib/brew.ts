// Brew's pure helpers (plans/brew.md): the words and small sums the page and
// its panes share. No fetching here -- that is `api.ts` -- and no state but
// `firstTurn`, which exists precisely because it must outlive a component.

import type { BrewBatch, BrewGuide, BrewRisk, PackageKind, Wildcards } from './types'
import { plural } from './util'

/** The first turn of a brew that was just created, carried across the
 *  navigation that opens it: the start form (and Build's "Open in Brew") POST,
 *  park the seed's words here, and navigate; the workspace takes them on mount
 *  and sends them. Module state and not the address, so a reload of the new
 *  page can never send the same paid turn twice -- a reload finds the map
 *  empty and only PRE-FILLS the box from the seed instead. */
export const firstTurn = new Map<number, string>()

/** A package's kind, as a player says it. */
export const KIND: Record<PackageKind, string> = {
  wincon: 'win condition',
  engine: 'engine',
  interaction: 'interaction',
  cardflow: 'card flow',
  mana: 'mana',
  other: 'other',
}

/** The four ways in (D6), in the order a player reaches for them. */
export const SEED_KINDS = [
  { key: 'card', label: 'A card' },
  { key: 'idea', label: 'An idea' },
  { key: 'list', label: 'One of my decks' },
  { key: 'archetype', label: 'A known archetype' },
] as const

/** The guide strip (D5): the deck's own state, read as one line. Every part
 *  is a statement, never a verdict -- "no lands" on a 16-card core is where a
 *  build is, not something wrong with it, so nothing here turns red. */
export function guideParts(g: BrewGuide, bo: 1 | 3): string[] {
  const out = [
    g.thesis ? 'thesis ✓' : 'no thesis yet',
    g.win_cons ? plural(g.win_cons, 'win con') : 'no win con yet',
    g.core.cards ? `core ${g.core.cards} in ${plural(g.core.packages, 'package')}` : 'no core yet',
    `main ${g.main}/${g.size}`,
    g.lands ? plural(g.lands, 'land') : 'no lands',
  ]
  // Bo1 has no sideboard phase at all (D8), so it gets no zero to stare at.
  if (bo === 3) out.push(`side ${g.side}/${g.sideboard}`)
  return out
}

/** `8M 16R 6U 12C`, as Arena players write a crafting bill (D16). Zeros are
 *  dropped: a column of `0M` reads as a cost. */
export function wildcardParts(w: Wildcards): { n: number; letter: string; word: string }[] {
  return ([['mythic', 'M'], ['rare', 'R'], ['uncommon', 'U'], ['common', 'C']] as const)
    .map(([word, letter]) => ({ n: w[word], letter, word }))
    .filter(p => p.n > 0)
}

/** Has the number behind an overruled concern moved the way that matters
 *  (D13)? Only the server knows which way that is (`worse_if`); with no
 *  direction or no number, the honest answer is "can't say", which is false. */
export function riskWorse(r: BrewRisk): boolean {
  if (r.value === null || r.now === null || !r.worse_if) return false
  return r.worse_if === 'lower' ? r.now < r.value : r.now > r.value
}

/** A measurement for display: integers as they are, everything else to two
 *  places with the trailing zeros gone -- `0.85`, not `0.8500000001`. */
export function num(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—'
  return Number.isInteger(v) ? v.toLocaleString() : String(Number(v.toFixed(2)))
}

/** A change, with its sign always written. U+2212, not a hyphen: in Plex Mono
 *  the hyphen is half the width of `+` and a column of deltas stops lining up. */
export function signed(d: number | null | undefined): string {
  if (d === null || d === undefined || Number.isNaN(d)) return '—'
  if (d === 0) return '0'
  return (d > 0 ? '+' : '−') + num(Math.abs(d))
}

/** A row of the draft's decklist, as `BrewPackages` draws it -- a settled
 *  card, or one of the four states of a pencilled batch (see that file). */
export type Mark = 'plain' | 'pencil' | 'struck' | 'out' | 'kept'
export type Row = {
  key: string
  oracle_id: string
  name: string
  mana_cost: string | null
  qty: number
  zone: string
  why: string | null
  mark: Mark
  /** The batch whose strike this row's button toggles; null for a settled card. */
  batch: number | null
}

/** A turn sent from this page that the saved transcript does not hold yet:
 *  the one streaming now, and any that failed or were stopped. It stays on
 *  screen until the next successful turn reloads the transcript, so an error
 *  never takes the person's words, or the partial answer, away with it. */
export type LocalTurn = {
  user: string
  text: string
  thinking: string
  tools: { name: string; summary: string }[]
  /** Providers the turn restarted on (D10), in order. */
  retries: string[]
  error: string
  stopped: boolean
  /** A batch, thesis or risk arrived -- the end-of-turn writes happened. */
  applied: boolean
}

const same = (a: { oracle_id: string; zone: string }, b: { oracle_id: string; zone: string }) =>
  a.oracle_id === b.oracle_id && a.zone === b.zone

/** Whether this card of this batch has been struck. */
export const isStruck = (b: BrewBatch, c: { oracle_id: string; zone: string }) =>
  b.struck.some(s => same(s, c))

/** A batch still under the pencil -- its cards carry ✎ and can be struck. */
export const isOpen = (b: BrewBatch) => b.status !== 'kept'
