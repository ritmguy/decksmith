<script lang="ts">
  import { nice } from '../lib/util'
  import { link } from '../lib/router.svelte'
  import type { BandRow, BandsPayload, Magnitude } from '../lib/types'
  // The band meter: a value against the p20-p80 of 190 precons, drawn so being
  // out of band reads as distance rather than a number to compare.
  // `bare` draws the band with no needle: the yardstick before any deck is
  // laid against it, which is what the Command Zone page opens with. A needle
  // at 0 would read as a measurement rather than the absence of one.
  let { p, bare = false }: { p: BandsPayload; bare?: boolean } = $props()

  // ONE scale for the whole panel, needle or not. `top` used to be per row --
  // `Math.max(hi * 1.5, value * 1.15, 1)` -- and that broke the component's
  // own contract twice (5a finding 8). Because `top >= value * 1.15` the
  // needle could never pass 1/1.15 = 86.96% of the track, so Meren's removal
  // mass (9 against a 1-5 band, four cards over) and recursion (13 against
  // 2-7, six cards over) both landed at exactly 87.0%: two ticks at the same
  // x, and "one card over" drawn where "six over" should be. And because the
  // scale followed each row's own value, the SAME 1-5 band was 53% of the
  // track wide in one deck's panel and 38.6% in another's -- side-by-side
  // comparison on a page titled "Your decks against it" was not valid.
  //
  // Headroom is a fixed multiple of the WIDEST band ceiling in the panel.
  // `bare` has no needle and needs only breathing room past the longest bar
  // (1.15). With a needle the space past the band IS the message, so 1.25
  // leaves a quarter of that ceiling to be above in: on deck 196's role
  // budget (widest ceiling 10, top 12.5) removal spot 11 draws at 88%,
  // removal mass 9 at 72% and recursion 13 runs off the end. Anything past
  // `top` gets the overflow mark rather than dragging every other row down
  // to a huddle at the left.
  const HEAD = $derived(bare ? 1.15 : 1.25)
  const top = $derived(Math.max(
    1, ...p.rows.map((b: BandRow) => b.high ?? b.low ?? 1)) * HEAD)

  // Whole cards where the number is whole -- "9 mana", not "9.0 mana".
  const fmt = (n: number) => Number.isInteger(n) ? String(n) : n.toFixed(1)

  // `another way` and `unknown` are NOT the same thing and were both printed
  // as "unknown" until 2026-09-12. Meren's seven unmeasured ramp cards are
  // fetchlands and Treasure makers -- they ramp, just never by adding mana,
  // and we know exactly what they do. Only a held-back scaling quantity or a
  // card magic.db never parsed is genuinely unknown.
  function qualify(m: Magnitude): string {
    const parts = []
    if (m.elsewhere) parts.push(`${m.elsewhere} another way`)
    if (m.unknown) parts.push(`${m.unknown} unknown`)
    return parts.length ? `\u00a0· ${parts.join(', ')}` : ''
  }

  function geom(b: BandRow) {
    const lo = b.low ?? 0
    const hi = b.high ?? (lo ? lo * 1.6 : 1)
    return {
      left: Math.round(lo / top * 1000) / 10,
      width: Math.max(Math.round((hi - lo) / top * 1000) / 10, 0.9),
      needle: Math.round(b.value / top * 1000) / 10,
      over: b.value > top,
    }
  }
</script>

<div class="bands">
  {#each p.rows as b}
    {@const g = geom(b)}
    <div class="band" data-status={b.status}>
      <!-- A role's name links to its own definition -- until 5a nothing in
           the app pointed at /corpus/<role>, and the reference pages were a
           cul-de-sac (finding 23). Only a ROLE, though, and the server says
           which rows are one: the link used to be built from the label, so
           "mana sources" and "Commander size" opened a role page that could
           only fail (sweep E9). -->
      {#if b.role}
        <a class="lbl" href="/corpus/{b.role}" use:link>{nice(b.label)}</a>
      {:else}
        <span class="lbl">{nice(b.label)}</span>
      {/if}
      <span class="track">
        <span class="range" style="left:{g.left}%;width:{g.width}%"></span>
        {#if !bare}
          {#if g.over}
            <!-- Off the end, and said so: a needle pinned at 100% would read
                 as "just at the top of the scale". -->
            <span class="over" aria-hidden="true">»</span>
          {:else}
            <span class="needle" style="left:{g.needle}%"></span>
          {/if}
        {/if}
      </span>
      <span class="val">{bare ? `${b.low}–${b.high}` : b.value}</span>
      <!-- The engine measured how much, not just how many -- but only for the
           roles with a mechanical counterpart, and only for the cards whose
           quantity was not assumed. `unknown` is printed BESIDE the total on
           purpose: without it the number is a floor wearing a total's clothes.
           `bare` is the yardstick with no deck laid against it, so it has
           nothing to measure. -->
      {#if !bare && b.magnitude}
        <span class="mag">
          {#if b.magnitude.units === null}<!--
            -->Nothing measurable{:else}<!--
            -->{fmt(b.magnitude.units)} {b.magnitude.unit} from {b.magnitude.cards}{/if}<!--
          --><span class="unk">{qualify(b.magnitude)}</span>
        </span>
      {/if}
    </div>
  {/each}
</div>
