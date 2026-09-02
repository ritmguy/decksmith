<script lang="ts">
  import { get } from '../lib/api'
  import { link, withUser } from '../lib/router.svelte'
  import { COLOR, ago, plural, titleCase } from '../lib/util'
  import Pips from '../components/Pips.svelte'

  let data = $state<any | null>(null)
  $effect(() => {
    document.title = 'decks · Whetstone'
    get('/api/decks').then(d => (data = d))
  })
  const errs = $derived(data?.decks.reduce((n: number, d: any) => n + d.errors, 0) ?? 0)
  const wrns = $derived(data?.decks.reduce((n: number, d: any) => n + d.warns, 0) ?? 0)
  const cards = $derived(data?.decks.reduce((n: number, d: any) => n + d.cards, 0) ?? 0)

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
    <h1 class="title">Decks</h1>
    <p class="meta">{plural(data.decks.length, 'deck')}
      <span class="dot">·</span> {cards.toLocaleString()} cards
      {#if errs || wrns}<span class="dot">·</span>
        <!-- `{', '}` rather than a literal: the trailing space inside the
             block is collapsed away, printing "3 problems,9 warnings". -->
        <span>{#if errs}{plural(errs, 'problem')}{/if}{#if errs && wrns}{', '}{/if}{#if wrns}{plural(wrns, 'warning')}{/if} to look at</span>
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
                {#if d.errors}<span class="sev err">{plural(d.errors, 'problem')}</span>
                {:else if d.warns}<span class="sev wrn">{plural(d.warns, 'warning')}</span>
                {:else}<span class="sev ok">looks good</span>{/if}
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
    <div class="empty">
      <p>No decks here yet.</p>
      <p><a class="btn primary" href={withUser('/import')} use:link>Import your first deck</a></p>
      <p class="note">Copy a decklist from Moxfield, Archidekt, Arena or ManaBox and paste it in.</p>
    </div>
  {/if}
{/if}
