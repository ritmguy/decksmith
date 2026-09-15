<!--
  The strip, with a number the reader can move.

  The cells are the deck page's own `StatCell`. The verdict is NOT the
  server's here -- there is no deck -- so it imitates `audit.stat_verdict`
  against one fixed sample band: below when the count is under the band's
  low edge, above when it is over the high edge, typical otherwise, and
  inclusive at both edges exactly as the engine is ("a deck AT the p20 edge is
  one of the population"). 5-10 ramp against a median of 7 is deck 196's real
  Commander precon band, so the example moves through the same thresholds a
  real Commander deck would.
-->
<script lang="ts">
  import StatCell from '../StatCell.svelte'
  import type { StripCell } from '../../lib/types'

  const LOW = 5
  const HIGH = 10
  let n = $state(8)

  const verdict = $derived(n < LOW ? 'below' : n > HIGH ? 'above' : 'typical')
  const cells = $derived<StripCell[]>([
    { key: 'lands', label: 'lands', value: '37', base: '38', who: 'precon',
      low: 37, high: 39, verdict: 'typical' },
    { key: 'ramp', label: 'ramp', value: String(n), base: '7', who: 'precon',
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
          disabled={n <= 0} aria-label="Fewer ramp cards">fewer</button>
  <button class="btn" type="button" onclick={() => (n = Math.min(20, n + 1))}
          disabled={n >= 20} aria-label="More ramp cards">more</button>
  <p class="gexsay" aria-live="polite">{said}</p>
</div>
