<script lang="ts">
  // One series, direct-labelled, lands out, commander in -- no legend due.
  //
  // But a TITLE is due. The first bug report from outside the developer
  // (2026-09-16) was this chart: eight bars over 0..7+ with nothing on screen
  // saying what they were, and it took a few looks to read as a curve. The
  // `aria-label` said "Mana curve" all along -- to a screen reader, and to no
  // one else. The line under the title answers the two questions the bars
  // raise next: what the 0..7+ row counts, and why deck 196's 100 cards
  // draw bars that add up to 63.
  import type { Curve } from '../lib/types'

  let { curve, maindeck = false }: { curve: Curve; maindeck?: boolean } = $props()

  const total = $derived(curve.buckets.reduce((a, b) => a + b, 0))
</script>

{#if total}
  <!-- `maindeck` when the deck has a sideboard: the list below shows those 15
       cards and the bars do not count them (`sheet.curve` defaults to the
       measured zones). -->
  <div class="curvehead">
    <h3>Mana curve</h3><span class="n">{total}</span>
    <span class="what">{maindeck ? 'maindeck spells' : 'spells'} at each mana
      value · lands not counted</span>
  </div>
  <div class="curve" role="img" aria-label="Mana curve, nonland cards">
    {#each curve.buckets as n, i}
      <div class="curvecol" title="{n} card{n === 1 ? '' : 's'} at mana value {i}{i === 7 ? '+' : ''}">
        <span class="cnt">{n || ''}</span>
        <span class="cbar2" style="height:{n ? Math.round(n / curve.top * 820) / 10 : 2}%"
              style:background={n ? undefined : 'var(--panel-2)'}></span>
      </div>
    {/each}
  </div>
  <div class="curvelabels" aria-hidden="true">
    {#each curve.buckets as _, i}<span>{i}{i === 7 ? '+' : ''}</span>{/each}
  </div>
{/if}
