<script lang="ts">
  import { nice } from '../lib/util'
  import { roleName } from '../lib/roles'
  import { link } from '../lib/router.svelte'
  import HelpLink from './HelpLink.svelte'
  import { tip } from '../lib/tip'
  import type { BandRow, BandsPayload, Magnitude } from '../lib/types'
  // The band meter: a value against the p20-p80 of 190 precons, drawn so being
  // out of band reads as distance rather than a number to compare.
  // `bare` draws the band with no needle: the yardstick before any deck is
  // laid against it, which is what the Command Zone page opens with. A needle
  // at 0 would read as a measurement rather than the absence of one.
  // `legend` prints the key under a measured panel (first-look L2). A page
  // stacking several panels -- Command Zone's one per deck -- can keep it to
  // the first; it defaults on, because a panel alone with no key was the bug.
  let { p, bare = false, legend = true }:
    { p: BandsPayload; bare?: boolean; legend?: boolean } = $props()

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
  //
  // As a SENTENCE since first-look L10. "13 mana from 9 · 2 another way, 1
  // unknown" read as a formula, and under an anthem count of 1, "Nothing
  // measurable · 1 unknown" read as a contradiction. The verb follows the
  // unit, the "another way" follows the action, and the first clause carries
  // the noun so a line that starts with an unmeasured count still says what
  // it is counting.
  // Keyed on `magnitude.ROLE_ACTION`'s five mappings; an action added there
  // without a line here still reads, as "give" / "work another way".
  const VERB: Record<string, string> = {
    mana: 'make', cards: 'draw', tokens: 'make', life: 'gain',
  }
  const OTHER: Record<string, string> = {
    ADD_MANA: 'ramp another way', DRAW: 'get cards another way',
    BUFF: 'pump another way', CREATE_TOKEN: 'make tokens another way',
    GAIN_LIFE: 'gain life another way',
  }
  const cards = (n: number) => `${n} card${n === 1 ? '' : 's'}`
  function measure(m: Magnitude): { main: string; rest: string } {
    const parts: string[] = []
    if (m.units !== null && m.cards) {
      parts.push(`${cards(m.cards)} ${VERB[m.unit ?? ''] ?? 'give'} ${fmt(m.units)} ${m.unit ?? ''}`.trim())
    }
    if (m.elsewhere) {
      const other = OTHER[m.action] ?? 'work another way'
      parts.push(`${parts.length ? m.elsewhere : cards(m.elsewhere)} ${other}`)
    }
    if (m.unknown) {
      parts.push(`${parts.length ? m.unknown : cards(m.unknown)} couldn't be measured`)
    }
    if (!parts.length) return { main: 'nothing measurable', rest: '' }
    // The measured clause keeps the ink; the qualifiers after it stay quieter,
    // as `.unk` always drew them.
    const [first, ...more] = parts
    return m.units !== null && m.cards
      ? { main: first, rest: more.length ? `\u00a0· ${more.join(' · ')}` : '' }
      : { main: '', rest: parts.join(' · ') }
  }

  // Where the needle sits, for the track's hover note.
  const WHERE: Record<string, string> = { high: 'above the band', low: 'below the band', ok: 'in the band' }

  const anyOver = $derived(!bare && p.rows.some((b: BandRow) => b.value > top))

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
        <!-- The player's name for the role, not its key (D4): "removal mass"
             was engine word order; "board wipes" is what the table says. -->
        <a class="lbl" href="/corpus/{b.role}" use:link>{roleName(b.role)}</a>
      {:else}
        <span class="lbl">{nice(b.label)}</span>
      {/if}
      <!-- What the row says, in words, on hover or focus of its track. -->
      <span class="track" use:tip={bare ? `${b.role ? roleName(b.role) : nice(b.label)}: band ${b.low}–${b.high}`
        : `${b.role ? roleName(b.role) : nice(b.label)} ${b.value}, band ${b.low}–${b.high}, ${WHERE[b.status] ?? 'in the band'}`}>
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
      <!-- Direction rides on a glyph as well as the colour (blue below,
           amber above since UI revamp Stage 3; both were amber), so a
           red-green or greyscale reader still gets it. -->
      <span class="val">{bare ? `${b.low}–${b.high}` : b.value}{#if !bare && b.status === 'high'}<span
        class="g" aria-hidden="true">▲</span><span class="vh">{' '}above the band</span>{:else if !bare && b.status === 'low'}<span
        class="g" aria-hidden="true">▼</span><span class="vh">{' '}below the band</span>{/if}</span>
      <!-- The engine measured how much, not just how many -- but only for the
           roles with a mechanical counterpart, and only for the cards whose
           quantity was not assumed. `unknown` is printed BESIDE the total on
           purpose: without it the number is a floor wearing a total's clothes.
           `bare` is the yardstick with no deck laid against it, so it has
           nothing to measure. -->
      {#if !bare && b.magnitude}
        {@const m = measure(b.magnitude)}
        <span class="mag">{m.main}<span class="unk">{m.rest}</span></span>
      {/if}
    </div>
  {/each}
</div>
<!-- The key (first-look L2). Deck 196's role finding drew a shaded block, a
     thin line and, on recursion, a bare `»` -- with nothing on screen to say
     which was the deck. A caption rather than a legend of swatches: three
     marks, and the words are shorter than the boxes would be. The number at
     the right is the deck's count HERE and the band itself on the bare
     yardstick, which is why the bare panel gets no key: its own note says
     what the band is. -->
{#if !bare && legend && p.rows.length}
  <p class="bandkey">shaded: where most decks sit · line and number: this
    deck, ▼ blue below the band and ▲ amber above it{#if anyOver}{' '}· »: past the end of the scale{/if}
    <!-- The key names the marks; what a band IS -- the middle of which decks,
         and why outside is not a grade -- is a paragraph (first-look H3). -->
    <HelpLink at="command-zone-your-decks-against-it" sep=" · " /></p>
{/if}
