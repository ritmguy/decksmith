<script lang="ts">
  import { get } from '../lib/api'
  import { link, withUser } from '../lib/router.svelte'
  import { COLOR, ago, plural, titleCase } from '../lib/util'
  import Pips from '../components/Pips.svelte'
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
  const errs = $derived(data?.decks.reduce((n: number, d: DeckSummary) => n + d.errors, 0) ?? 0)
  const wrns = $derived(data?.decks.reduce((n: number, d: DeckSummary) => n + d.warns, 0) ?? 0)
  const cards = $derived(data?.decks.reduce((n: number, d: DeckSummary) => n + d.cards, 0) ?? 0)

  // Split by format, most-recently-updated first within each. The server
  // already returns them in that order, so the grouping preserves it -- and
  // the GROUPS are ordered by their own newest deck, so the format you are
  // actually working in floats to the top instead of sitting under an
  // alphabetical accident.
  const groups = $derived.by(() => {
    const by = new Map<string, any[]>()
    for (const d of data?.decks ?? []) {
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
         in the tiles below (5a finding 23). -->
    <h1 class="title plain">Decks</h1>
    <p class="meta">{plural(data.decks.length, 'deck')}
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

  {#if data.decks.length}
    {#each groups as g (g.format)}
      <div class="fmthead">
        <h2>{titleCase(g.format)}</h2><span class="line"></span>
        <span class="n">{plural(g.decks.length, 'deck')}</span>
      </div>
    <div class="tiles">
      {#each g.decks as d (d.id)}
        <a class="tile" href={withUser(`/deck/${d.id}`)} use:link
           style="--accent:{COLOR[d.identity[0]] ?? 'var(--ink-3)'};--accent-2:{COLOR[d.identity[d.identity.length - 1]] ?? 'var(--rule-2)'}">
          <span class="artcrop">
            {#if d.art}
              <img src={d.art} alt="" loading="lazy" decoding="async" />
            {:else}
              <!-- Every constructed deck lacks a commander by definition, so
                   this is the normal case there, not an edge case. -->
              <span class="fallback fmt">{titleCase(d.format)}</span>
            {/if}
          </span>
          <!-- On EVERY tile, not only the ones without art. The device only
               becomes learnable if it is always in the same place meaning the
               same thing (5a finding 23); previously it lived on the deck page
               and on nothing else, so nobody could learn it. The pips below
               still carry the letters -- this is the redundant encoding, not
               the only one. -->
          <span class="identity-rule"></span>
          <span class="tbody">
            <span class="tname">{titleCase(d.name)}</span>
            <span class="tcmdr">{d.commander ?? ''}</span>
            <span class="trow">
              <Pips identity={d.identity} />
              <!-- No format tag: the heading above the group already says it,
                   and repeating it on every tile spent a slot on the one fact
                   that is now constant within the group. `updated` took it. -->
              <span class="tag" title={d.updated_at ?? ''}>{ago(d.updated_at ?? '')}</span>
              {#if d.source === 'llm'}<span class="tag">llm-built</span>{/if}
              <!-- A deliberate break. Five items do not fit a 13.5rem column,
                   so without it the row wraps only on SOME tiles and the grid
                   goes ragged again -- which is the thing being fixed here.
                   Line one is what the deck is, line two is how it is doing. -->
              <span class="brk"></span>
              {#if d.audited}
                <!-- D5: what to DO, not what the engine calls it. "3 problems"
                     names a category; "3 to fix" names the next action, and
                     "nothing broken" is the sentence a player actually wants
                     to read. `not checked yet` is unchanged -- it was already
                     the only one of the four in the right voice. -->
                {#if d.errors}<span class="sev err">{d.errors} to fix</span>
                {:else if d.warns}<span class="sev wrn">{d.warns} worth a look</span>
                {:else}<span class="sev ok">nothing broken</span>{/if}
              {:else}<span class="sev">not checked yet</span>{/if}
              <span class="sub">{d.cards} cards</span>
            </span>
          </span>
        </a>
      {/each}
    </div>
    {/each}
    <!-- Its own row, clearly after the last group. Without the separation it
         sits directly beneath the final format's tiles and reads as "import a
         Modern deck" rather than "import anything". -->
    <div class="tiles addrow">
      <a class="tile newdeck" href={withUser('/import')} use:link>
        <span class="inner"><span class="plus">+</span>Import a deck<br>
          <span class="note">paste any decklist</span></span>
      </a>
    </div>
  {:else}
    <State kind="empty" text="No decks here yet."
           action={{ label: 'Import your first deck', href: withUser('/import') }}>
      <p class="note">Copy a decklist from Moxfield, Archidekt, Arena or ManaBox and paste it in.</p>
    </State>
  {/if}
{:else if error}
  <State kind="failed" text="Couldn't reach the engine."
         action={{ label: 'Try again', onclick: load }}>
    <p class="note">{error}</p>
  </State>
{:else}
  <State kind="loading" text="Reading your decks…" />
{/if}
