<!--
  DeckTile -- one deck on the Decks page: art, identity rule, name, commander,
  pips, age, and the verdict word.

  Lifted out of `Decks.svelte` for the guide's `:::example tiles`, which has to
  render the real tile or it will be describing a tile the page stopped
  drawing. Markup moved unchanged.

  Props
    d      one `/api/decks` row
    href   where the tile goes; `null` draws the same tile as a plain block,
           which is what the guide's sample uses -- a sample deck has no page
           to open, and a link to `/deck/0` would be a 404 wearing a tile.
-->
<script lang="ts">
  import { link } from '../lib/router.svelte'
  import { COLOR, ago, titleCase } from '../lib/util'
  import Pips from './Pips.svelte'
  import type { DeckSummary } from '../lib/types'

  let { d, href }: { d: DeckSummary; href?: string | null } = $props()
  const to = $derived(href === undefined ? `/deck/${d.id}` : href)

  const style = $derived(`--accent:${COLOR[d.identity[0]] ?? 'var(--ink-3)'};--accent-2:${COLOR[d.identity[d.identity.length - 1]] ?? 'var(--rule-2)'}`)
</script>

{#snippet body()}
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
{/snippet}

{#if to}
  <a class="tile" href={to} use:link {style}>{@render body()}</a>
{:else}
  <div class="tile" {style}>{@render body()}</div>
{/if}
