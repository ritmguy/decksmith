// Card names in an answer, found so they can be tapped (brew-polish item 12,
// D35). Pure: `Prose` splits its text runs with it, and the conversation
// orders the card viewer by it, so the two agree on what a "link" is.
//
// EXACT on purpose -- case-sensitive, whole words, never fuzzy. The cards an
// answer may link are the ones the server says that turn touched, plus the
// draft and the win-con cards; a loose match inside that list would still
// turn "Island" in "Islands are short" into a link to the basic, and a word a
// player reads as English must never become a button.

import type { BrewCardRef } from './types'

export type Piece = { text: string; ref?: BrewCardRef }

export type Matcher = {
  /** `s` cut into plain text and linked names, in order. */
  split: (s: string) => Piece[]
  /** The cards `text` names, in order of first appearance, each once. */
  order: (text: string) => BrewCardRef[]
}

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** The forms a card is written in. Its full name always; a split or
 *  double-faced card's front face ("Fable of the Mirror-Breaker"), which is
 *  how every player names one; and a legend's name before the comma
 *  ("Sheoldred"), but only when no other card here shares that short form --
 *  brew 216 held two Jaces, and "Jace" must link neither. */
function forms(cards: BrewCardRef[]): Map<string, BrewCardRef> {
  const out = new Map<string, BrewCardRef>()
  const full = new Set(cards.map(c => c.name))
  for (const c of cards) out.set(c.name, c)
  for (const c of cards) {
    const front = c.name.split(' // ')[0]
    if (front !== c.name && !out.has(front)) out.set(front, c)
  }
  const short = new Map<string, BrewCardRef[]>()
  for (const c of cards) {
    const front = c.name.split(' // ')[0]
    const i = front.indexOf(',')
    if (i <= 0) continue
    const s = front.slice(0, i).trim()
    if (!s || full.has(s)) continue
    short.set(s, [...(short.get(s) ?? []), c])
  }
  for (const [s, cs] of short) {
    const ids = new Set(cs.map(c => c.oracle_id))
    if (ids.size === 1 && !out.has(s)) out.set(s, cs[0])
  }
  return out
}

/** A matcher over these cards, or null when there is nothing to link. */
export function matcher(cards: BrewCardRef[] | undefined): Matcher | null {
  if (!cards?.length) return null
  const by = forms(cards)
  // Longest first, so "Urza's Saga" wins over a card called "Urza" and a
  // full name over its own short form.
  const keys = [...by.keys()].filter(Boolean).sort((a, b) => b.length - a.length)
  if (!keys.length) return null
  // Word boundaries that understand accents: `\b` is ASCII-only, so it
  // finds a boundary in the middle of "Lórien". An apostrophe after a name
  // is fine ("Ornithopter's ability"); a letter after it is a different word
  // ("Ornithopters" is not a link -- exact, as above).
  const re = new RegExp(`(?<![\\p{L}\\p{N}])(${keys.map(escape).join('|')})(?![\\p{L}\\p{N}])`, 'gu')

  const split = (s: string): Piece[] => {
    const out: Piece[] = []
    let at = 0
    for (const m of s.matchAll(re)) {
      const i = m.index ?? 0
      if (i > at) out.push({ text: s.slice(at, i) })
      out.push({ text: m[0], ref: by.get(m[0]) })
      at = i + m[0].length
    }
    if (at < s.length) out.push({ text: s.slice(at) })
    return out
  }

  const order = (text: string): BrewCardRef[] => {
    const seen = new Set<string>()
    const out: BrewCardRef[] = []
    // Code spans are never linked (`Prose` renders them literally), so they
    // must not put a card into the viewer's order either.
    for (const m of (text ?? '').replace(/`[^`]+`/g, '').matchAll(re)) {
      const c = by.get(m[0])
      if (c && !seen.has(c.oracle_id)) { seen.add(c.oracle_id); out.push(c) }
    }
    return out
  }

  return { split, order }
}
