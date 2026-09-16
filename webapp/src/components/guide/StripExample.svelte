<!--
  The strip, with a number the reader can move.

  The cells are the deck page's own `StatCell`. The verdict is NOT the
  server's here -- there is no deck -- so it imitates `audit.stat_verdict`
  against one fixed sample band: below when the count is under the band's
  low edge, above when it is over the high edge, typical otherwise, and
  inclusive at both edges exactly as the engine is ("a deck AT the p20 edge is
  one of the population"). 10-16 ramp against a median of 13 is the real
  Commander precon band, so the example moves through the same thresholds a
  real Commander deck would. Renumbered 2026-09-15 with S7: ramp counts the
  annotated role now, and the old 5-10/median-7 sample read as a different
  game from the precon 13 on the reader's own deck page.

  The buttons say `fewer ramp` / `more ramp`, not `fewer` / `more`: printed
  under a lands box AND a ramp box, a bare "more" did not say more of which,
  and the full names lived only in `aria-label` (first-look G2).
-->
<script lang="ts">
  import StatCell from '../StatCell.svelte'
  import type { StripCell } from '../../lib/types'

  const LOW = 10
  const HIGH = 16
  let n = $state(13)

  const verdict = $derived(n < LOW ? 'below' : n > HIGH ? 'above' : 'typical')
  const cells = $derived<StripCell[]>([
    { key: 'lands', label: 'lands', value: '37', base: '38', who: 'precon',
      low: 37, high: 39, verdict: 'typical' },
    { key: 'ramp', label: 'ramp', value: String(n), base: '13', who: 'precon',
      low: LOW, high: HIGH, verdict },
  ])
  const said = $derived(
    verdict === 'typical'
      ? `${n} ramp cards is inside this sample's band of ${LOW} to ${HIGH}, so it reads typical.`
      : `${n} ramp cards is ${verdict === 'above' ? 'over' : 'under'} this sample's band of ${LOW} to ${HIGH}, so it reads ${verdict}.`)
</script>

<dl class="stats">
  {#each cells as c (c.key)}<StatCell cell={c} />{/each}
</dl>
<div class="gexctl">
  <button class="btn" type="button" onclick={() => (n = Math.max(0, n - 1))}
          disabled={n <= 0} aria-label="Fewer ramp cards">fewer ramp</button>
  <button class="btn" type="button" onclick={() => (n = Math.min(24, n + 1))}
          disabled={n >= 24} aria-label="More ramp cards">more ramp</button>
  <p class="gexsay" aria-live="polite">{said}</p>
</div>
