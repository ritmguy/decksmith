<script lang="ts">
  import { nice } from '../lib/util'
  // The band meter: a value against the p20-p80 of 190 precons, drawn so being
  // out of band reads as distance rather than a number to compare.
  // `bare` draws the band with no needle: the yardstick before any deck is
  // laid against it, which is what the Command Zone page opens with. A needle
  // at 0 would read as a measurement rather than the absence of one.
  let { p, bare = false }: { p: any; bare?: boolean } = $props()

  // With a needle, each row is its own question -- "where in ITS band does
  // this deck sit" -- so a per-row scale is right. With no needle the rows are
  // read ACROSS, and a per-row scale inverts them: `tutor` 0-1 drew the widest
  // bar on the page and `card_advantage` 13-20 a middling one. Bare rows share
  // one scale so a narrow band looks narrow.
  const shared = $derived(!bare ? 0 : Math.max(
    1, ...p.rows.map((b: any) => b.high ?? b.low ?? 1)) * 1.15)

  function geom(b: any) {
    const lo = b.low ?? 0
    const hi = b.high ?? (lo ? lo * 1.6 : 1)
    const top = bare ? shared : Math.max(hi * 1.5, b.value * 1.15, 1)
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
        {#if !bare}<span class="needle" style="left:{g.needle}%"></span>{/if}
      </span>
      <span class="val">{bare ? `${b.low}–${b.high}` : b.value}</span>
    </div>
  {/each}
</div>
