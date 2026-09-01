<script lang="ts">
  // One series, direct-labelled, lands out, commander in -- no legend due.
  let { curve }: { curve: { buckets: number[]; top: number } } = $props()
</script>

{#if curve.buckets.some(n => n > 0)}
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
