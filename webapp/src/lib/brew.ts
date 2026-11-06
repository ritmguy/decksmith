// Brew's pure helpers (plans/brew.md): the words and small sums the page and
// its panes share. No fetching here -- that is `api.ts` -- and no state but
// `firstTurn`, which exists precisely because it must outlive a component.

import type { BrewBatch, BrewBatchCard, BrewChip, BrewGuide, BrewRisk, BrewStripItem, PackageKind,
              Wildcards, FieldEdit } from './types'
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

/** One chip of the status bar, by what its panel opens onto. */
export type GuideKey = 'size' | 'lands' | 'wincons' | 'spells' | 'thesis' | 'drift' | 'waiting'
export type GuidePart = { key: GuideKey; text: string; off?: boolean }

/** Copies an open batch still has waiting on the person: adds and removals
 *  alike, struck ones not -- the deck page chip's `pencilled`, counted here
 *  from the batches the page already holds. */
export function waiting(batches: BrewBatch[]): number {
  let n = 0
  for (const b of batches.filter(isOpen))
    for (const c of [...b.add, ...b.remove]) if (!isStruck(b, c)) n += c.qty
  return n
}

/** A best-of-one deck's sideboard cap: a wishboard, for cards fetched from
 *  outside the game -- Karn, the Great Creator; the wishes (plans/brew-import.md
 *  D53). Arena's Bo1 limit, a companion included. Mirrors `WISHBOARD` in
 *  decksmith/brew.py; tests/test_brew_contracts.py reads both. */
export const WISHBOARD = 7

/** Is the main deck (or a Bo3 sideboard) not the size the format aims for?
 *  D33: the ONE number on the bar that takes a colour. Over 60 is legal in
 *  constructed -- the colour says "not what you aimed for", not "illegal".
 *  A Bo1 wishboard has a ceiling, not a target: only over it is off. */
export function offTarget(g: BrewGuide, bo: 1 | 3): boolean {
  return g.main !== g.size || (bo === 3 ? g.side !== g.sideboard : g.side > g.sideboard)
}

/** The status bar (D5, D32): the deck's own state in plain words, one chip
 *  each, in the order a returning player reads it -- how big, how many
 *  lands, how it wins, what the spells are, whether the thesis is down, how
 *  far it has moved, and what is waiting on them. Only the size is ever
 *  coloured (D33); everything else is a statement, never a verdict -- "no
 *  lands" on a 16-card core is where a build is, not something wrong with it.
 *  Brew live test 2's strip said "core 45 in 9 packages", which Chris read
 *  past: "45 spells in 9 packages" is the same count in a player's words. */
export function guideParts(g: BrewGuide, bo: 1 | 3, intent: boolean, wins: boolean,
                           pencil: number): GuidePart[] {
  // Bo1 has no sideboard phase (D8), so no zero to stare at -- but a
  // wishboard, once it holds something, is counted against its cap (D53).
  const side = bo === 3 ? ` · side ${g.side} of ${g.sideboard}`
    : g.side ? ` · wishboard ${g.side} of ${g.sideboard}` : ''
  const out: GuidePart[] = [
    { key: 'size', text: `${g.main} of ${g.size} cards${side}`, off: offTarget(g, bo) },
    { key: 'lands', text: g.lands ? plural(g.lands, 'land') : 'no lands' },
    { key: 'wincons', text: winconParts(g.win_cons) },
    { key: 'spells', text: g.core.cards
        ? `${plural(g.core.cards, 'spell')} in ${plural(g.core.packages, 'package')}`
        : 'no spells yet' },
    { key: 'thesis', text: intent && wins ? 'thesis set'
        : !intent && !wins ? 'no thesis yet'
        : !intent ? 'thesis: intent missing' : 'thesis: how it wins missing' },
  ]
  // Once applied, "how far from my main deck" is from what the main deck now
  // holds (brew-apply D41), and the chip says which baseline it reads.
  // "nothing changed", not "0 changed": the strip reads as a sentence now
  // (UI revamp Stage 4), and a zero there read as a count to worry about.
  if (g.drift)
    out.push({ key: 'drift', text: `${g.drift.changed ? `${g.drift.changed} changed` : 'nothing changed'} since ${
      g.drift.kind === 'applied' ? 'you applied' : g.drift.kind}` })
  if (pencil) out.push({ key: 'waiting', text: `✎ ${pencil} waiting` })
  return out
}

/** The deck's win conditions as ONE phrase, the same on the bar and under
 *  the thesis: conditions, then the distinct cards they name -- "4 win cons ·
 *  8 cards" (D34). Item 5's "2 win cons (4 cards)" counted CARDS as win cons,
 *  and brew 218 read "8 win cons" beside four written conditions. The `·` is
 *  safe now: each part of the bar is its own chip, not a run of text split
 *  by dots, which is where "4 cards" once read as a stat of its own. */
export function winconParts(w: { conditions: number; cards: number }): string {
  if (!w.conditions && !w.cards) return 'no win con yet'
  if (!w.conditions) return `no win con written · ${plural(w.cards, 'card')} filed`
  return `${plural(w.conditions, 'win con')} · ${plural(w.cards, 'card')}`
}

/** Whether a draft card fills a land slot: the engine's own flag
 *  (`land_sql`, which counts a modal spell//land as a land), so the lands
 *  panel lists exactly what the bar's "19 lands" counted. Guessing from a
 *  missing mana cost would miss a modal land, which carries its spell's cost. */
export function isLand(c: { is_land: boolean }): boolean {
  return c.is_land
}

/** The deck page's chip for a deck that is a brew (brew-polish item 2): where
 *  the build stands, in the order a returning player needs it. A risk the
 *  engine brought back outranks pencilled cards, which outrank the status. */
export function chipText(c: BrewChip): { text: string; tone: 'warn' | 'pencil' | 'plain' } {
  if (c.reraised)
    return { text: `⚠\uFE0E Brewing — ${c.reraised === 1 ? 'a risk came back' : `${c.reraised} risks came back`}`,
             tone: 'warn' }
  if (c.pencilled) return { text: `✎ Brewing — ${c.pencilled} pencilled, waiting on you`, tone: 'pencil' }
  return { text: c.status === 'done' ? 'Brewed · finished' : 'Brewing · draft', tone: 'plain' }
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
  /** Counted as a win condition (the thesis names it, or it is filed as one). */
  wincon?: boolean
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
  /** Field tidy-ups this turn proposed (U6), drawn as buttons under it. */
  field_edits: FieldEdit[]
  /** A Build-the-rest turn (M2): sent as `{fill: true}` with no words, and
   *  shown as the member saying "Build the rest". */
  fill?: boolean
  /** The batch this turn pencilled, once its `batch` event lands: the chat
   *  draws it under the answer straight away (brew-merge M8). */
  batch?: number | null
}

// ------------------------------------------------------- brew-merge (U2)

/** The member's line for a Build-the-rest turn, here and in the transcript
 *  the engine saves (brief 5.3: "the transcript records the member's line as
 *  'Build the rest'"). */
export const FILL_LINE = 'Build the rest'

/** A strip item as words and numbers, in the order a player reads it: "22
 *  lands", "✎ 5 waiting", "63 of 100", but "bracket 2", "wishboard 3 of 7",
 *  "to craft 8M 16R". The ENGINE picks and orders the items per frame (M8);
 *  this only decides which side of its number a label sits on, by the kind
 *  of word it is -- a count's noun follows the number, a named quantity
 *  leads it. An empty label is just the number. */
const LEADS = new Set<BrewStripItem['key']>(['bracket', 'side', 'wildcards', 'bill'])
export function stripWords(i: BrewStripItem): { t: string; n?: boolean }[] {
  const nums: { t: string; n?: boolean }[] = [{ t: i.value, n: true }]
  if (i.of) nums.push({ t: ' of ' }, { t: i.of, n: true })
  const label = (i.label ?? '').trim()
  const out = !label ? nums
    : LEADS.has(i.key) ? [{ t: `${label} ` }, ...nums]
    : [...nums, { t: ` ${label}` }]
  return i.key === 'waiting' ? [{ t: '✎ ' }, ...out] : out
}

/** "turn 4: 99% · turn 6: 100%": the chance of having seen a win con, at
 *  whichever turns the ENGINE measured -- 4/6/8 for 60-card, 6/8/10 for a
 *  Commander brew (brew-merge E1, an implementer default). */
export function winOdds(p: Record<string, number> | null | undefined): string {
  return Object.keys(p ?? {}).sort((a, b) => +a - +b)
    .map(t => `turn ${t}: ${Math.round((p![t] ?? 0) * 100)}%`).join(' · ')
}

/** "0:41" -- the fill's clock in the strip, as a stopwatch reads. */
export const clock = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`

/** A batch drawn in the chat (M8): its adds grouped by package in the order
 *  the AI filed them, then what it takes out, then what the engine refused.
 *  A card with no package files under `NEW`, so it still has a place to be
 *  struck from. */
export type BatchRow = { key: string; card: BrewBatchCard; out: boolean; struck: boolean }
export type BatchGroup = { name: string; kind: 'add' | 'out'; rows: BatchRow[]; copies: number }
const NEW = 'New cards'
export const OUT_GROUP = 'Out'
export function batchGroups(b: BrewBatch): BatchGroup[] {
  const groups = new Map<string, BatchGroup>()
  for (const c of b.add) {
    const name = c.package?.trim() || NEW
    if (!groups.has(name)) groups.set(name, { name, kind: 'add', rows: [], copies: 0 })
    const g = groups.get(name)!
    g.rows.push({ key: `b${b.id}|${c.oracle_id}|${c.zone}`, card: c, out: false, struck: isStruck(b, c) })
    g.copies += c.qty
  }
  const out = [...groups.values()]
  if (b.remove.length)
    out.push({ name: OUT_GROUP, kind: 'out', copies: b.remove.reduce((s, c) => s + c.qty, 0),
               rows: b.remove.map(c => ({ key: `b${b.id}|${c.oracle_id}|${c.zone}`, card: c,
                                          out: true, struck: isStruck(b, c) })) })
  return out
}

/** Past this many rows a batch folds to a line per package, each opened on
 *  its own: Build the rest lands ~37 cards at once, and 37 rows of strike
 *  buttons is a screen and a half of a phone before the AI's next sentence
 *  (mockup section 3). A normal batch is 2-10 rows and shows whole. */
export const FOLD_ROWS = 12

/** Is the drawer pinned beside the chat for this browser (M8)? A preference,
 *  not server state, so `localStorage` -- read and written in try/catch:
 *  a private window or blocked site data throws, and the drawer then just
 *  starts closed, which is the default anyway. */
const DRAWER_KEY = 'brew.drawer'
export function drawerPinned(): boolean {
  try { return localStorage.getItem(DRAWER_KEY) === 'pinned' } catch { return false }
}
export function rememberDrawer(pinned: boolean) {
  try {
    if (pinned) localStorage.setItem(DRAWER_KEY, 'pinned')
    else localStorage.removeItem(DRAWER_KEY)
  } catch { /* not remembered; the drawer still works this visit */ }
}

/** What each target bracket means, in the words Build's form used for the
 *  pod (Build.svelte, retiring in Stage B). */
export const BRACKETS: Record<number, string> = {
  1: 'just for fun', 2: 'precon strength', 3: 'upgraded', 4: 'optimised', 5: 'cEDH',
}

/** A dollar figure as the strip and bill print one: "$68", "$68.40" under
 *  $100 where cents still matter to a $100 budget, whole dollars above. */
export function dollars(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—'
  return v < 100 ? `$${v.toFixed(2)}` : `$${Math.round(v).toLocaleString()}`
}

const same = (a: { oracle_id: string; zone: string }, b: { oracle_id: string; zone: string }) =>
  a.oracle_id === b.oracle_id && a.zone === b.zone

/** Whether this card of this batch has been struck. */
export const isStruck = (b: BrewBatch, c: { oracle_id: string; zone: string }) =>
  b.struck.some(s => same(s, c))

/** A batch still under the pencil -- its cards carry ✎ and can be struck. */
export const isOpen = (b: BrewBatch) => b.status !== 'kept'
