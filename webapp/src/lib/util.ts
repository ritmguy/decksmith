export const COLOR: Record<string, string> = {
  W: 'var(--W)', U: 'var(--U)', B: 'var(--B)', R: 'var(--R)', G: 'var(--G)',
}

/** `removal_spot` -> `removal spot`; the reader is not an audience for underscores. */
export const nice = (s: string) => String(s).replaceAll('_', ' ')

/** `GoryoReanimator` -> `Goryo Reanimator`, display-only. */
export const arch = (s: string) =>
  String(s).replace(/(?<=[A-Za-z0-9])(?=[A-Z][a-z])|(?<=[a-z0-9])(?=[A-Z])/g, ' ')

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

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`
