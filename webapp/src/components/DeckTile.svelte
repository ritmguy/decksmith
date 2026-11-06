<!--
  DeckTile -- one deck on the Decks page: art, name, commander
  (and "made with Build"), pips, age, card count, and the verdict words.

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
  import { COLOR, ago, arch, nice, titleCase } from '../lib/util'
  import Pips from './Pips.svelte'
  import type { DeckSummary } from '../lib/types'

  let { d, href }: { d: DeckSummary; href?: string | null } = $props()
  const to = $derived(href === undefined ? `/deck/${d.id}` : href)

  const style = $derived(`--accent:${COLOR[d.identity[0]] ?? 'var(--ink-3)'};--accent-2:${COLOR[d.identity[d.identity.length - 1]] ?? 'var(--rule-2)'}`)
</script>

{#snippet body()}
  {#if d.art}
    <span class="artcrop"><img src={d.art} alt="" loading="lazy" decoding="async" /></span>
  {/if}
  <span class="tbody">
    <span class="tname">{titleCase(d.name)}</span>
    <!-- Provenance rides with the commander, in the reading face: it is a
         sentence about the deck, not a measurement. It was a mono tag on the
         first chip row, and "made with Build" (S19) is too long to share
         that row with four pips and an age -- it wrapped under the pips on
         every three-colour built deck. -->
    {#if d.art || d.commander}
      <span class="tcmdr">{d.commander ?? ''}{#if d.source === 'llm'}<span class="tsrc"
        >{d.commander ? ' · ' : ''}made with Build</span>{:else if d.source === 'brew'}<span
        class="tsrc">{d.commander ? ' · ' : ''}made with Brew</span>{/if}</span>
    {:else if d.archetype || d.source === 'llm' || d.source === 'brew'}
      <!-- What the engine reads it as, where it names one; the archetype
           line is absent rather than "unknown" when nothing matched. ABSENT,
           not empty: an empty span kept its min-height, so a pasted Historic
           deck (no archetype -- Historic is never classified -- and no "made
           with") showed a blank line under its name (2026-11-05). -->
      <span class="tcmdr">{#if d.archetype}plays like {nice(arch(d.archetype))}{/if}{#if d.source === 'llm'
        }{d.archetype ? ' · ' : ''}made with Build{:else if d.source === 'brew'}{d.archetype ? ' · ' : ''}made with Brew{/if}</span>
    {/if}
    <span class="trow">
      <Pips identity={d.identity} />
      <!-- No format tag: the heading above the group already says it,
           and repeating it on every tile spent a slot on the one fact
           that is now constant within the group. `updated` took it. -->
      <span class="tag" title={d.updated_at ?? ''}>{ago(d.updated_at ?? '')}</span>
      <!-- The card count is what the deck IS, so it closes line one. It
           used to close line two, and once a tile could show two verdict
           words (S8) "3 to fix  3 worth a look  100 cards" no longer fit a
           250px tile and the count dropped to a third line on some tiles
           only. -->
      <span class="sub">{d.cards} cards</span>
      {#if !d.art && d.lands != null}
        <span class="tfacts"><span><b>{d.lands}</b> lands</span>{#if d.avg_mv != null}<span>avg cost
          <b>{d.avg_mv.toFixed(2)}</b></span>{/if}</span>
      {/if}
      <!-- The week on MTGA (M13): a raw record, never a rate -- a week is a
           handful of matches (Chris's first: 6). Its own line, with the
           facts and above the verdicts; absent, not "0–0", on a deck that
           played nothing in the window, which is every Commander deck. -->
      {#if d.arena}
        <span class="tfacts tarena"><span>Arena <b>{d.arena.won}–{d.arena.lost}</b> · last 7 days</span></span>
      {/if}
      <!-- A deliberate break. Line one is what the deck is, line two is how
           it is doing -- so a tile's second line holds its verdict words and
           nothing else, and never wraps on some tiles and not others. -->
      <span class="brk"></span>
      {#if d.audited}
        <!-- D5: what to DO, not what the engine calls it. "3 problems"
             names a category; "3 to fix" names the next action, and
             "nothing broken" is the sentence a player actually wants
             to read. `not checked yet` is unchanged -- it was already
             the only one of the four in the right voice. -->
        <!-- BOTH counts when a deck has both (S8). It showed only the worse
             one, so the tiles summed to fewer than the Decks header's
             "… worth a look" and the page did not add up. Two bordered
             words side by side need no dot between them. -->
        {#if d.errors}<span class="sev err">{d.errors} to fix</span>{/if}
        {#if d.warns}<span class="sev wrn">{d.warns} worth a look</span>{/if}
        <!-- "nothing flagged" in the positive colour (Stage 5): a clean deck
             wore the same blue a note does. -->
        {#if !d.errors && !d.warns}<span class="sev good">nothing flagged</span>{/if}
      {:else}<span class="sev">not checked yet</span>{/if}
    </span>
  </span>
  <!-- The deck's colours, one stripe each, closing EVERY tile (2026-11-05,
       Chris). It was a 3px gradient rule under the art on a Commander tile
       and a stripe band ON TOP of a constructed one -- two devices for one
       fact, in two places. A Commander tile's top is its art, so the one
       band goes to the foot, and the constructed tiles moved with it: the
       device is only learnable if it is always in the same place meaning
       the same thing (5a finding 23). Decoration: the pips carry the
       letters. -->
  <span class="idband" aria-hidden="true">{#each d.identity.length ? d.identity : ['C'] as c (c)}<span
    class="idc" style="background:{COLOR[c] ?? 'var(--ink-4)'}"></span>{/each}</span>
{/snippet}

{#if to}
  <a class="tile" href={to} use:link {style}>{@render body()}</a>
{:else}
  <div class="tile" {style}>{@render body()}</div>
{/if}
