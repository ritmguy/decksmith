// Whose money a price is, for every figure the page writes itself.
//
// Each member reads prices in one market: TCGplayer dollars or Cardmarket
// euros (plans/regional-settings.md, Account page). The engine reads the
// numbers in that market already, so all the page has to get right is the
// SIGN -- and until 2026-12-10 it wrote `$` in six places of its own.
//
// Every API answer that carries `_base()` carries `money`, and `api.ts` hands
// each one to `heard()`, so the nav's `/api/meta` on every page load sets this
// before any price is on screen. A module, not a prop: the price sits four
// components deep in Brew, and threading a symbol through each of them is a
// prop every one of them would have to remember.

import type { Money } from './types'

const DOLLARS: Money = { market: 'usd', symbol: '$', code: 'USD', name: 'US dollars',
                         source: 'TCGplayer' }
const now = $state<{ m: Money }>({ m: DOLLARS })

/** Remember the market an API answer was priced in, when it says. */
export function heard(payload: unknown): void {
  const m = (payload as { money?: Money } | null)?.money
  if (m && typeof m.symbol === 'string' && typeof m.market === 'string') now.m = m
}

export const market = (): Money => now.m

/** "$1.35", "€1,250.00". English digits on purpose: the engine writes the
 *  same figures inside its own sentences ("swap in 5 lands for €12.40"), and
 *  a German browser's "€12,40" beside them would read as two numbers. */
export function money(v: number, places = 2): string {
  return now.m.symbol + v.toLocaleString('en-US', { minimumFractionDigits: places,
                                                   maximumFractionDigits: places })
}

/** A figure as Brew's strip and bill print one: "$68.40" under 100, where
 *  cents still matter to a 100 budget, whole units above ("$1,240"). */
export function amount(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—'
  return money(v, v < 100 ? 2 : 0)
}
