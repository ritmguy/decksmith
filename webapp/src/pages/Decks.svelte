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
      {#if decks.length}<a class="btn" href="/import" use:link>Import a deck</a>{/if}
    </div>
    <p class="meta">{plural(decks.length, 'deck')}
      <span class="dot">·</span> {cards.toLocaleString()} cards
      {#if errs || wrns}<span class="dot">·</span>
        <!-- D5's voice, and the same words the tiles use: a player reads the
             header and the tile as one sentence. `{', '}` rather than a
             literal comma -- the trailing space inside the block is collapsed
             away, printing "2 to fix,9 worth a look". No noun after the
             number: "to fix" and "worth a look" already imply it. -->
        <span>{#if errs}{errs} to fix{/if}{#if errs && wrns}{', '}{/if}{#if wrns}{wrns} worth a look{/if}</span>
      {/if}</p>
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
      <a class="tile newdeck" href="/import" use:link>
        <span class="inner"><span class="plus">+</span>Import a deck<br>
          <span class="note">paste any decklist</span></span>
      </a>
    </div>
  {:else}
    <State kind="empty" text="No decks here yet."
           action={{ label: 'Import your first deck', href: '/import' }}>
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
