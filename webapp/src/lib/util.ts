export const COLOR: Record<string, string> = {
  W: 'var(--W)', U: 'var(--U)', B: 'var(--B)', R: 'var(--R)', G: 'var(--G)',
}

/** `removal_spot` -> `removal spot`; the reader is not an audience for underscores. */
export const nice = (s: string) => String(s).replaceAll('_', ' ')

/** `GoryoReanimator` -> `Goryo Reanimator`, display-only. */
export const arch = (s: string) =>
  String(s).replace(/(?<=[A-Za-z0-9])(?=[A-Z][a-z])|(?<=[a-z0-9])(?=[A-Z])/g, ' ')

const SMALL = new Set('a an and as at but by for in of on or the to'.split(' '))

/** `Orzhov silverquill` -> `Orzhov Silverquill`, display-only.
 *
 * Cinzel has no lowercase and sets it as small caps, so a deck's stored casing
 * shows through as a SIZE difference and the grid reads as ragged. Evening it
 * out is a display choice: the stored name is never touched.
 *
 * A word already carrying a capital is left exactly as typed -- otherwise
 * `cEDH` becomes `Cedh` and `MonoU` becomes `Monou`.
 */
export const titleCase = (s: string) =>
  String(s).split(/(\s+)/).map((w, i) =>
    /[A-Z]/.test(w) || (i > 0 && SMALL.has(w))
      ? w : w.replace(/[a-z]/, c => c.toUpperCase())).join('')

/** Runs are identified by hex; a time is what tells them apart. */
export function ago(iso: string): string {
  const t = new Date(iso.includes('Z') || iso.includes('+') ? iso : iso + 'Z')
  if (isNaN(t.getTime())) return ''
  const secs = (Date.now() - t.getTime()) / 1000
  for (const [limit, div, unit] of [[60, 1, 's'], [3600, 60, 'm'],
      [86400, 3600, 'h'], [2592000, 86400, 'd']] as const) {
    if (secs < limit) return `${Math.floor(secs / div)}${unit} ago`
  }
  return t.toLocaleDateString(undefined, { day: '2-digit', month: 'short' })
}

/** `2026-09-13 14:02:11` (UTC, no zone) -> `Sep 13, 2:02 PM` in the reader's
 *  own locale and clock. Where `ago` blurs on purpose, this tells apart: the
 *  deck page's older checks were five chips reading `3d ago` apart from a hex
 *  id (`b2d2e1`), which named nothing a player could use (first-look L5).
 *  `seconds` for when minutes collide -- see `whens`. */
export function when(iso: string, seconds = false): string {
  const t = new Date(iso.includes('Z') || iso.includes('+') ? iso : iso + 'Z')
  if (isNaN(t.getTime())) return ''
  return t.toLocaleString(undefined, {
    month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
    ...(seconds ? { second: '2-digit' } : {}) })
}

/** `Oct 16`: a day and no time, for things dated by the day they happened --
 *  a match MTGA played, the wildcards on hand at an upload. `when`'s clock
 *  time would be the log's, which MTGA writes in the player's own locale. */
export function day(iso: string | null | undefined): string {
  if (!iso) return ''
  const t = new Date(iso.includes('Z') || iso.includes('+') ? iso : iso + 'Z')
  if (isNaN(t.getTime())) return ''
  return t.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

/** `when` for a LIST, with seconds only on the labels that would otherwise
 *  read the same. A re-audit of every deck lands its runs inside one minute:
 *  deck 211's five older checks were three chips reading "Sep 12, 9:00 PM"
 *  and two reading "9:08 PM", which is the hex-id problem again in new words. */
export function whens(isos: string[]): string[] {
  const plain = isos.map(i => when(i))
  return isos.map((i, k) =>
    plain.indexOf(plain[k]) !== plain.lastIndexOf(plain[k]) ? when(i, true) : plain[k])
}

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`

/** What a set of findings ADDS UP TO, in D5's vocabulary.
 *
 *  Lives here because two surfaces say it now: the deck page's findings tab,
 *  and the moment a deck is created on the build page. Not one finding row
 *  contains the word "problem" or "warning" (5a finding 9), so this sentence
 *  is the whole vocabulary — and two copies of a vocabulary is how a
 *  vocabulary stops being one. */
export const severityLine = (nErr: number, nWarn: number) =>
  nErr && nWarn ? `${nErr} to fix. ${nWarn} worth a look.`
  : nErr ? `${nErr} to fix.`
  : nWarn ? `Nothing broken. ${plural(nWarn, 'thing')} worth a look.`
  : 'Nothing broken.'

/** The ONE line under a format select, in the same slot whichever format is
 *  chosen, so the choice is informed BEFORE the paste (D3).
 *
 *  It says the size rather than putting it in the option text because the
 *  server's `n` is not always the whole population: Commander's is 190, but it
 *  is measured against `190 Commander precons (mana) + 814 player decks
 *  (curve, salt, tutors)` -- "(190 decks)" in the option would under-report the
 *  very thing D15 asks to be named honestly. The server's own `population`
 *  string is printed verbatim, so it cannot drift from what the deck page says.
 *
 *  An unmeasured format is still WORTH importing -- legality and construction
 *  are real checks -- so the other half states what is missing, not a refusal.
 *
 *  Structurally typed so `lib/util` stays free of `lib/api`. */
export const populationNote = (
  f: { name: string; measured: boolean; population: string | null },
) =>
  f.measured && f.population
    ? `${f.name} is measured against ${f.population}.`
    : `There is no measured population for ${f.name} yet — the deck gets legality and construction checks only.`
