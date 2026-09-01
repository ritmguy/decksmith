<script lang="ts">
  import { nice } from '../lib/util'
  // The band meter: a value against the p20-p80 of 190 precons, drawn so being
  // out of band reads as distance rather than a number to compare.
  let { p }: { p: any } = $props()
  function geom(b: any) {
    const lo = b.low ?? 0
    const hi = b.high ?? (lo ? lo * 1.6 : 1)
    const top = Math.max(hi * 1.5, b.value * 1.15, 1)
    return {
      left: Math.round(lo / top * 1000) / 10,
      width: Math.max(Math.round((hi - lo) / top * 1000) / 10, 0.9),
      needle: Math.round(b.value / top * 1000) / 10,
    }
  }
</script>

<div class="bands">
  {#each p.rows as b}
    {@const g = geom(b)}
    <div class="band" data-status={b.status}>
      <span class="lbl">{nice(b.label)}</span>
      <span class="track">
        <span class="range" style="left:{g.left}%;width:{g.width}%"></span>
        <span class="needle" style="left:{g.needle}%"></span>
      </span>
      <span class="val">{b.value}</span>
    </div>
  {/each}
</div>
