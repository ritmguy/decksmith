<!--
  Compare -- two decks, or two versions of one, side by side (D26).

  `/compare?a=<ref>&b=<ref>`, where a ref is `deck:<id>` (the list as it is
  now) or `version:<id>` (a saved snapshot, D25). The engine does the diff;
  this page only lays it out: the cards that came in and went out, then every
  measurement's a → b with its change. No AI anywhere on it -- the same diff
  is one of the AI's lookups in Brew, and here a person reads it directly.

  The changes are NOT coloured good or bad. Whether three more lands is
  better depends on the deck, and the page that knows that is the deck page;
  here the sign carries the direction and nothing pretends to a verdict.

  Arriving with no refs (from the nav-less address, or "compare something
  else") opens the picker: a deck for each side, and optionally one of its
  saved versions instead of how it is now.
-->
<script lang="ts">
  import { untrack } from 'svelte'
  import { compareRefs, deckVersions, get } from '../lib/api'
  import { link, route, setParams } from '../lib/router.svelte'
  import { plural, titleCase, when } from '../lib/util'
  import { measureDelta, measureLabel, measureSection, measureValue } from '../lib/measures'
  import State from '../components/State.svelte'
  import type { Comparison, DeckSummary, DeckVersion } from '../lib/types'

  const a = $derived(route.params.get('a') ?? '')
  const b = $derived(route.params.get('b') ?? '')

  let cmp = $state<Comparison | null>(null)
  let error = $state('')
  let loading = $state(false)

  async function load() {
    if (!a || !b) { cmp = null; return }
    error = ''
    loading = true
    try { cmp = await compareRefs(a, b) }
    catch (e: any) { cmp = null; error = String(e.message ?? e) }
    finally { loading = false }
  }
  $effect(() => { void a; void b; load() })
  $effect(() => { document.title = 'compare · Whetstone' })

  // ------------------------------------------------------------ the picker
  let picking = $state(false)
  const showPicker = $derived(picking || !a || !b)

  let decks = $state<DeckSummary[] | null>(null)
  $effect(() => {
    if (!showPicker || decks) return
    get('/api/decks').then(d => (decks = d.decks)).catch(() => (decks = []))
  })
  // Main decks first, then the brews of them (brew-apply D43): off the Decks
  // list, but "this brew against the deck it came from" is exactly what this
  // page is for.
  const mains = $derived((decks ?? []).filter(d => d.brew_of == null))
  const brewsOf = $derived((decks ?? []).filter(d => d.brew_of != null))

  type Side = { deck: number | null; ver: number | null; versions: DeckVersion[] }
  let sa = $state<Side>({ deck: null, ver: null, versions: [] })
  let sb = $state<Side>({ deck: null, ver: null, versions: [] })

  async function pickDeck(s: Side, id: number | null) {
    s.deck = id
    s.ver = null
    s.versions = []
    if (id === null) return
    try { s.versions = (await deckVersions(id)).versions }
    catch { s.versions = [] }
  }
  // A one-sided address -- the deck page's Compare on a deck with nothing
  // to pair it with yet (D36) -- opens the picker with that side filled, so
  // the person chooses one deck, not two. Version presets always arrive with
  // both sides set, so only a lone `deck:N` needs seeding here.
  // Once per address, and not `$state`: a person who then clears the side
  // has chosen to, and must not have it filled back in under them.
  let seeded = ''
  $effect(() => {
    if (!showPicker || !decks || seeded === `${a}|${b}`) return
    seeded = `${a}|${b}`
    for (const [side, r] of [[sa, a], [sb, b]] as const) {
      const n = deckOf(r)
      if (n !== null && decks.some(d => d.id === n)) untrack(() => pickDeck(side, n))
    }
  })

  const ref = (s: Side) => (s.ver !== null ? `version:${s.ver}` : s.deck !== null ? `deck:${s.deck}` : '')
  const ready = $derived(!!ref(sa) && !!ref(sb) && ref(sa) !== ref(sb))
  function go(e: SubmitEvent) {
    e.preventDefault()
    if (!ready) return
    picking = false
    setParams({ a: ref(sa), b: ref(sb) }, true)
  }

  const deckOf = (r: string) => (r.startsWith('deck:') ? Number(r.slice(5)) : null)
  const qty = (cs: { qty: number }[]) => cs.reduce((s, c) => s + c.qty, 0)

  // The measures in their sections (colour sources, cast on time, roles...),
  // each under a quiet heading: a Modern draft compares sixty-odd rows, and a
  // flat list of them is a column to search rather than a table to read. The
  // engine already orders them by section (compare._SECTIONS), so grouping is
  // just cutting the list where the section changes.
  type Row = Comparison['measures'][number]
  const groups = $derived.by(() => {
    const out: { section: string; rows: Row[] }[] = []
    for (const m of cmp?.measures ?? []) {
      const section = measureSection(m.metric)
      const last = out[out.length - 1]
      if (last?.section === section) last.rows.push(m)
      else out.push({ section, rows: [m] })
    }
    return out
  })
  // "lands" over a single row called "lands" says it twice.
  const heading = (g: { section: string; rows: Row[] }) =>
    g.rows.length > 1 || measureLabel(g.rows[0].metric) !== g.section
</script>

{#snippet sidePick(s: Side, label: string)}
  <div class="diffpick">
    <span class="brewlabel">{label}</span>
    <select value={s.deck ?? ''} aria-label={`Deck ${label}`}
            onchange={e => pickDeck(s, e.currentTarget.value ? Number(e.currentTarget.value) : null)}>
      <option value="">Choose a deck</option>
      {#each mains as d (d.id)}<option value={d.id}>{titleCase(d.name)} — {d.format}</option>{/each}
      {#if brewsOf.length}
        <optgroup label="Brews">
          {#each brewsOf as d (d.id)}<option value={d.id}>{titleCase(d.name)} — {d.format}</option>{/each}
        </optgroup>
      {/if}
    </select>
    <!-- Not `bind:` -- a snippet's parameter is not a place Svelte will bind
         into, so the side is written through its proxy by hand. -->
    <select value={s.ver ?? ''} disabled={s.deck === null} aria-label={`Version of deck ${label}`}
            onchange={e => (s.ver = e.currentTarget.value ? Number(e.currentTarget.value) : null)}>
      <option value="">as it is now</option>
      {#each s.versions as v (v.id)}
        <option value={v.id}>{when(v.at)}{v.label ? ` — ${v.label}` : ''}</option>
      {/each}
    </select>
  </div>
{/snippet}

<header class="pagehead">
  <p class="eyebrow"><span>compare</span></p>
  <h1 class="title plain">Compare</h1>
  <p class="meta">Two decks, or two versions of one: the cards that changed, and
    how every measurement moved.</p>
</header>

{#if showPicker}
  <form class="archpick diffform" onsubmit={go}>
    {#if decks === null}
      <p class="note">Reading your decks…</p>
    {:else if !decks.length}
      <p class="note">You have no decks to compare yet.</p>
    {:else}
      {@render sidePick(sa, 'a')}
      {@render sidePick(sb, 'b')}
      <div class="archrow">
        <button class="btn primary" type="submit" disabled={!ready}>Compare</button>
        {#if a && b}<button class="btn" type="button" onclick={() => (picking = false)}>Cancel</button>{/if}
      </div>
    {/if}
  </form>
{/if}

{#if error}
  <State kind="failed" text="Couldn't compare those two." action={{ label: 'Try again', onclick: load }}>
    <p class="note">{error}</p>
  </State>
{:else if loading && !cmp}
  <State kind="loading" text="Comparing…" />
{:else if cmp}
  <div class="diffsides">
    {#each [cmp.a, cmp.b] as s, i (i)}
      {@const deck = deckOf(s.ref)}
      <div class="diffside">
        <span class="brewlabel">{i ? 'b' : 'a'}</span>
        <span class="diffname">{#if deck !== null}<a href="/deck/{deck}" use:link>{titleCase(s.name)}</a>
          {:else}{titleCase(s.name)}{/if}</span>
        <span class="diffat">{s.at ? `version saved ${when(s.at)}` : 'as it is now'}</span>
      </div>
      {#if !i}<span class="diffarrow" aria-hidden="true">→</span>{/if}
    {/each}
  </div>
  {#if !showPicker}
    <p class="diffother"><button class="archbtn" type="button" onclick={() => (picking = true)}
      >compare something else</button></p>
  {/if}

  <section class="brewsec">
    <div class="brewhead"><h3>Cards</h3><span class="line"></span>
      <span class="n">+{qty(cmp.cards.in)} −{qty(cmp.cards.out)}</span></div>
    {#if !cmp.cards.in.length && !cmp.cards.out.length}
      <p class="brewunset">The same cards.</p>
    {:else}
      <div class="diffcards">
        <div>
          <p class="brewlabel">came in <span class="diffcount">{plural(qty(cmp.cards.in), 'card')}</span></p>
          {#if cmp.cards.in.length}
            <ul class="difflist">
              {#each cmp.cards.in as c (c.name + c.zone)}
                <li><span class="diffsign">+</span><span class="qty">{c.qty}</span>
                  <span class="diffcname">{c.name}</span>{#if c.zone === 'side'}<span class="tag">side</span>{/if}</li>
              {/each}
            </ul>
          {:else}<p class="brewunset">nothing</p>{/if}
        </div>
        <div>
          <p class="brewlabel">went out <span class="diffcount">{plural(qty(cmp.cards.out), 'card')}</span></p>
          {#if cmp.cards.out.length}
            <ul class="difflist">
              {#each cmp.cards.out as c (c.name + c.zone)}
                <li><span class="diffsign out">−</span><span class="qty">{c.qty}</span>
                  <span class="diffcname">{c.name}</span>{#if c.zone === 'side'}<span class="tag">side</span>{/if}</li>
              {/each}
            </ul>
          {:else}<p class="brewunset">nothing</p>{/if}
        </div>
      </div>
    {/if}
  </section>

  <section class="brewsec">
    <div class="brewhead"><h3>Measures</h3><span class="line"></span>
      <span class="n">{cmp.measures.length}</span></div>
    {#if cmp.measures.length}
      <div class="tblwrap">
        <table class="difftable">
          <thead><tr><th>measure</th><th class="num">a</th><th class="num">b</th><th class="num">change</th></tr></thead>
          {#each groups as g (g.section)}
            <tbody>
              {#if heading(g)}
                <tr><th class="diffgroup" colspan="4" scope="rowgroup">{g.section}</th></tr>
              {/if}
              {#each g.rows as m (m.metric)}
                <tr class:still={m.delta === 0}>
                  <td>{measureLabel(m.metric)}</td>
                  <td class="num">{measureValue(m.metric, m.a)}</td>
                  <td class="num">{measureValue(m.metric, m.b)}</td>
                  <td class="num">{measureDelta(m.metric, m.delta)}</td>
                </tr>
              {/each}
            </tbody>
          {/each}
        </table>
      </div>
    {:else}
      <p class="brewunset">Nothing was measured on both.</p>
    {/if}
  </section>
{:else if !showPicker}
  <State kind="empty" text="Choose two decks to compare." />
{/if}
