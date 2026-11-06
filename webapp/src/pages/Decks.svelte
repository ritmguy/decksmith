<script lang="ts">
  import { get } from '../lib/api'
  import { link } from '../lib/router.svelte'
  import { plural, titleCase } from '../lib/util'
  import DeckTile from '../components/DeckTile.svelte'
  import State from '../components/State.svelte'
  import type { DeckSummary } from '../lib/types'

  let data = $state<any | null>(null)
  let error = $state('')

  // Named, so the failed state's [ Try again ] runs exactly the same fetch the
  // page ran on load. Before this the page had no `.catch` at all and a dead
  // engine rendered the same bare nav as a slow one (5a finding 15).
  function load() {
    error = ''
    data = null
    get('/api/decks').then(d => (data = d)).catch(e => (error = String(e.message ?? e)))
  }

  $effect(() => {
    document.title = 'decks · Whetstone'
    load()
  })
  // A brew OF one of these decks is not on this page (brew-apply D43, Chris:
  // "I don't want to clutter the main list page"): it is found from its
  // original's page and on the Brew page. A brew with no original IS a deck
  // and stays. Filtered here rather than on the server, because Compare's
  // picker reads the same list and still offers brews.
  const decks = $derived<DeckSummary[]>((data?.decks ?? []).filter((d: DeckSummary) => d.brew_of == null))
  const errs = $derived(decks.reduce((n, d) => n + d.errors, 0))
  const wrns = $derived(decks.reduce((n, d) => n + d.warns, 0))
  const cards = $derived(decks.reduce((n, d) => n + d.cards, 0))

  // Split by format, most-recently-updated first within each. The server
  // already returns them in that order, so the grouping preserves it -- and
  // the GROUPS are ordered by their own newest deck, so the format you are
  // actually working in floats to the top instead of sitting under an
  // alphabetical accident.
  const groups = $derived.by(() => {
    const by = new Map<string, any[]>()
    for (const d of decks) {
      if (!by.has(d.format)) by.set(d.format, [])
      by.get(d.format)!.push(d)
    }
    return [...by.entries()].map(([format, decks]) => ({ format, decks }))
  })
</script>

{#if data}
  <header class="pagehead">
    <p class="eyebrow"><span>{data.user}</span></p>
    <!-- "Decks" is a category word, not a name; Cinzel stays on the deck names
         in the tiles below (5a finding 23). Import sits beside it: its only way
         in was the last tile, under every deck -- ten tiles down on Chris's
         account, two phone screens on a member with more (2026-10-16). The
         tile stays for the reader who has scrolled there anyway. -->
    <div class="headrow">
      <h1 class="title plain">Decks</h1>
      {#if decks.length}<a class="btn" href="/brew?import" use:link>Import a deck</a>{/if}
    </div>
    <!-- A status row (UI revamp Stage 5): the counts in the data face and the
         verdicts as the same chips the tiles wear, so the header and a tile
         read as one sentence (D5's words). It was one line of small grey type. -->
    <p class="sumrow"><span><b>{decks.length}</b> {decks.length === 1 ? 'deck' : 'decks'}</span>
      <span><b>{cards.toLocaleString()}</b> cards</span>
      {#if errs}<span class="sev err">{errs} to fix</span>{/if}
      {#if wrns}<span class="sev wrn">{wrns} worth a look</span>{/if}
      {#if !errs && !wrns && decks.length}<span class="sev good">nothing flagged</span>{/if}</p>
  </header>

  {#if decks.length}
    {#each groups as g (g.format)}
      <div class="fmthead">
        <h2>{titleCase(g.format)}</h2><span class="line"></span>
        <span class="n">{plural(g.decks.length, 'deck')}</span>
      </div>
    <div class="tiles">
      {#each g.decks as d (d.id)}<DeckTile {d} />{/each}
    </div>
    {/each}
    <!-- Its own row, clearly after the last group. Without the separation it
         sits directly beneath the final format's tiles and reads as "import a
         Modern deck" rather than "import anything". -->
    <div class="tiles addrow">
      <a class="tile newdeck" href="/brew?import" use:link>
        <span class="inner"><span class="plus">+</span>Import a deck<br>
          <span class="note">paste any decklist</span></span>
      </a>
    </div>
  {:else}
    <State kind="empty" text="No decks here yet."
           action={{ label: 'Import your first deck', href: '/brew?import' }}>
      <p class="note">Copy a decklist from Moxfield, Archidekt, Arena or ManaBox and paste it in.</p>
      <!-- The one nudge toward the guide, and only here: a member with no
           decks is the member who does not know what this page will do yet.
           Nothing once they have a deck -- by then the `?` in the nav is the
           way in, and a standing banner would be noise on every visit. -->
      <p class="note">New here? <a href="/guide" use:link>Start with the guide</a></p>
    </State>
  {/if}
{:else if error}
  <State kind="failed" text="Couldn't reach Whetstone."
         action={{ label: 'Try again', onclick: load }}>
    <p class="note">{error}</p>
  </State>
{:else}
  <State kind="loading" text="Reading your decks…" />
{/if}
