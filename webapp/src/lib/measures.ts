// Plain names for the engine's measure paths (plans/brew-polish.md 4c).
//
// `measure`'s result is addressed by dotted path -- `sources.U`,
// `castability.Counterspell.p`, `curve.buckets.2` -- because a recorded risk
// stores one and Compare walks the same keys (decksmith/compare.py). Those
// paths are the engine's handles, not words: the Compare table printed them
// raw, and "castability.Counterspell.p" is not something the pod reads. This
// is the one place they become words, so Compare and anything else that
// shows a path (a risk's number) say the same thing.
//
// Anything unrecognised falls back to the path with its dots and underscores
// spaced out: readable, never a crash, and a new measure shows up in plain
// sight rather than disappearing.

import { roleName } from './roles'
import { num, signed } from './brew'

const COLOUR: Record<string, string> = {
  W: 'white', U: 'blue', B: 'black', R: 'red', G: 'green', C: 'colourless',
}

// The engine's own theme words (`mechanics.MECHANIC_LABELS`, `_PAGE_WORDS`),
// repeated because Compare's rows carry only the path. Twelve mechanics,
// fixed vocabulary; a type or tribe theme is named from its subject below.
const MECHANIC: Record<string, string> = {
  graveyard: 'the graveyard', death: 'creatures dying', sacrifice: 'sacrificing',
  lifegain: 'gaining life', landfall: 'lands entering',
  spellcast: 'instants and sorceries', tokens: 'creature tokens',
  counters: '+1/+1 counters', etb: 'blinking your permanents',
  discard: 'discarding', attack: 'attacking', draw: 'drawing cards',
}
// What the two theme numbers count where "payoffs"/"enablers" would be wrong.
const THEME_WORDS: Record<string, [string, string]> = {
  etb: ['blink effects', 'cards with enter effects'],
  spellcast: ['payoffs', 'instants and sorceries'],
  draw: ['payoffs', 'ways to draw extra cards'],
}
const TOP_TYPES = new Set(['artifact', 'creature', 'enchantment', 'land',
  'planeswalker', 'instant', 'sorcery', 'battle', 'legendary', 'snow', 'basic'])

/** A type or tribe theme as a player says it: `artifacts`, `Wizards`. Rough
 *  plurals are fine here; the deck page carries the engine's exact label. */
function themeName(subject: string): string {
  if (MECHANIC[subject]) return MECHANIC[subject]
  const s = subject.toLowerCase()
  const many = /(s|x|ch|sh)$/.test(s) ? `${s}es`
    : /[^aeiou]y$/.test(s) ? `${s.slice(0, -1)}ies` : `${s}s`
  return TOP_TYPES.has(s) ? many : many[0].toUpperCase() + many.slice(1)
}

const ordinal = (n: number) => (n === 0 ? '0-cost spells' : n >= 7 ? '7+ drops' : `${n}-drops`)

/** The section a path belongs to, as a heading: Compare groups its rows by it. */
export function measureSection(path: string): string {
  const head = path.split('.', 1)[0]
  return ({
    size: 'size', lands: 'lands', curve: 'curve', sources: 'colour sources',
    castability: 'cast on time', roles: 'roles', themes: 'themes',
    wildcards: 'wildcards', wincons: 'win conditions',
  } as Record<string, string>)[head] ?? head.replaceAll('_', ' ')
}

/** `castability.Counterspell.p` -> "Counterspell cast on time". */
export function measureLabel(path: string): string {
  const parts = String(path ?? '').split('.')
  const [head] = parts
  const last = parts[parts.length - 1]
  // Card names hold dots ("Dr. Julius Jumblemorph"), so a castability path is
  // section, then everything up to the last segment, then the field.
  const middle = parts.slice(1, -1).join('.')
  switch (head) {
    case 'size':
      if (last === 'main') return 'main deck'
      if (last === 'side') return 'sideboard'
      break
    case 'lands':
      if (last === 'n') return 'lands'
      break
    case 'curve':
      if (last === 'avg') return 'average cost'
      if (parts[1] === 'buckets' && /^\d+$/.test(last)) return ordinal(Number(last))
      break
    case 'sources':
      if (parts.length === 2) return `${COLOUR[last] ?? last} sources`
      break
    case 'castability':
      if (last === 'p' && middle) return `${middle} cast on time`
      break
    case 'roles':
      if (last === 'n' && middle) return roleName(middle)
      break
    case 'themes':
      if (middle && last === 'payoffs')
        return `${themeName(middle)}: ${THEME_WORDS[middle]?.[0] ?? 'payoffs'}`
      if (middle && last === 'enablers')
        return `${themeName(middle)}: ${THEME_WORDS[middle]?.[1]
          ?? (MECHANIC[middle] ? 'enablers' : 'in the deck')}`
      break
    case 'wildcards':
      if (parts.length === 2)
        return last === 'unknown' ? 'cards of unknown rarity' : `${last} wildcards`
      break
    case 'wincons':
      if (last === 'cards' && parts.length === 2) return 'win-con cards'
      if (last === 'copies' && parts.length === 2) return 'win-con copies'
      if (parts[1] === 'p_by_turn' && /^\d+$/.test(last)) return `a win con seen by turn ${last}`
      break
  }
  return parts.join(' ').replaceAll('_', ' ')
}

/** A chance (0..1) rather than a count: shown as a percentage, its change in
 *  points. `castability.<card>.p` and `wincons.p_by_turn.<turn>`. */
export function isChance(path: string): boolean {
  return /^castability\..+\.p$/.test(path) || /^wincons\.p_by_turn\.\d+$/.test(path)
}

/** One value of a measure, in the unit its label implies. */
export function measureValue(path: string, v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—'
  return isChance(path) ? `${Math.round(v * 100)}%` : num(v)
}

/** A change, signed. A chance moves in percentage POINTS: 62% -> 68% is
 *  "+6 pts", which "+0.06" hid and "+10%" would misstate. */
export function measureDelta(path: string, d: number | null | undefined): string {
  if (d === null || d === undefined || Number.isNaN(d)) return '—'
  if (!isChance(path)) return signed(d)
  const pts = d * 100
  if (pts === 0) return '0'
  // A real move smaller than half a point still shows, rather than reading "0".
  const shown = Math.abs(pts) < 0.5 ? Math.abs(pts).toFixed(1) : String(Math.round(Math.abs(pts)))
  return `${pts > 0 ? '+' : '−'}${shown} pts`
}
