<!--
  CardListShape -- a `card_list` payload: a finding's cards, or an Upgrades block.

  A finding passes only `p` and gets text, as it always has. Upgrades passes
  the rest (plans/deck-panel.md F2), because until 2026-10-16 its rows were
  text too: a row said "Basking Broodscale" and the player typed the name into
  the Cards tab by hand. Each optional prop needs the row's `oracle_id`, which
  only the Upgrades payload carries (B1).

  Props
    p         the payload
    onopen    (row) => void   the name becomes a button that opens the card
    onadd     (row) => void   an Add button at the row's end
    addLabel  "Add…" when Add asks a question first (a full deck), else "Add"
    adding    oracle id of the row whose Add is open, for `aria-pressed`
    after     a snippet drawn as the next <li> under the open row (the cut box)
    brewHref  where "see why" goes for a row the brew cut (B3)
-->
<script lang="ts">
  import type { Snippet } from 'svelte'
  import { link } from '../lib/router.svelte'
  import type { CardsPayload, PayloadCard } from '../lib/types'
  import { money } from '../lib/money.svelte'

  let { p, onopen, onadd, addLabel = 'Add', adding = '', after, brewHref }: {
    p: CardsPayload
    onopen?: (c: PayloadCard) => void
    onadd?: (c: PayloadCard) => void
    addLabel?: string
    adding?: string
    after?: Snippet<[PayloadCard]>
    brewHref?: string
  } = $props()

  // "Oct 13": the day is what a player remembers a build session by. In the
  // reader's own locale ("13 Oct" in Britain), like every other date in the
  // app; this one alone said 'en-US' until 2026-12-10 (regional-settings R2).
  function day(at: string) {
    const d = new Date(at)
    return isNaN(+d) ? at.slice(0, 10)
      : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
  }
</script>

<ul class="cards">
  {#each p.cards as it}
    <li class:acts={!!onadd}>
      {#if onopen && it.oracle_id}
        <button class="cname cardname" type="button" onclick={() => onopen(it)}>{it.name}</button>
      {:else}
        <span class="cname">{it.name}</span>
      {/if}
      {#if it.tag}<span class="tag">{it.tag}</span>{/if}
      {#if it.owned}<span class="price owned">owned</span>
      {:else if it.price}<span class="price">{money(it.price)}</span>{/if}
      {#if onadd && it.oracle_id}
        <button class="btn addbtn" type="button" aria-pressed={adding === it.oracle_id}
                aria-label="{addLabel === 'Add' ? 'Add' : 'Add, choosing a card to take out:'} {it.name}"
                onclick={() => onadd(it)}>{addLabel}</button>
      {/if}
      <!-- A sibling, not a child of the name: it takes the whole row beneath,
           so on a phone it is not squeezed into the third the tag and price
           leave over (5b phone review). -->
      {#if it.detail}<span class="detail">{it.detail}</span>{/if}
      {#if it.brew_cut}
        <!-- The build took this out on purpose; say so rather than offer it
             back blind (B3). A reading, so the advisor's blue, not a warning. -->
        <span class="detail brewcut">the brew cut {it.brew_cut.qty} on {day(it.brew_cut.at)}{#if brewHref}{' · '}<a
          href={brewHref} use:link>see why</a>{/if}</span>
      {/if}
    </li>
    {#if after && adding && it.oracle_id === adding}{@render after(it)}{/if}
  {/each}
</ul>
