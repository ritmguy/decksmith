<!--
  BrewPastedList -- a decklist inside a message, shown as what it read as
  (plans/brew-import.md D45/D46).

  The message keeps `⟦list A⟧` where the list was; this stands in its place.
  Folded, it is one line: which list, its name, how many cards, and where it
  went -- saved as your deck (a link to it), in your field, or not placed yet.
  Open, it is the list itself, main deck then sideboard, as the engine read it,
  with any names it could not read called out, because a pasted list that lost
  a card silently would surface turns later as a deck one card short.

  An instrument line, like the batch line under an answer -- not a bubble.

  Props
    list   BrewPastedList
-->
<script lang="ts">
  import type { BrewPastedList } from '../../lib/types'

  let { list }: { list: BrewPastedList } = $props()

  const main = $derived(list.cards.filter(c => c.zone === 'main'))
  const side = $derived(list.cards.filter(c => c.zone === 'side'))
</script>

<details class="brewpasted">
  <summary>
    <span class="brewlisttag">list {list.label}</span>
    <span class="brewpastedname">{list.name || 'Pasted list'}</span>
    <span class="brewlistcount">{list.main} main{list.side ? ` · ${list.side} sideboard` : ''}</span>
    {#if list.saved}
      <span class="brewpastedwhere">saved as your deck
        <a href={`/deck/${list.saved.deck_id}`} onclick={e => e.stopPropagation()}>{list.saved.name}</a></span>
    {:else if list.field}
      <span class="brewpastedwhere">in your field as {list.field.name}</span>
    {/if}
  </summary>
  {#if list.unresolved.length}
    <p class="brewlisthintbad">Not read: {list.unresolved.join(', ')}</p>
  {/if}
  <div class="brewpastedcols">
    {#each [['Main', main], ['Sideboard', side]] as [label, cards] (label)}
      {#if (cards as typeof main).length}
        <div>
          <p class="brewlabel">{label}</p>
          <ul>
            {#each cards as typeof main as c (c.name + c.zone)}
              <li><span class="brewpastedqty">{c.qty}</span> {c.name}</li>
            {/each}
          </ul>
        </div>
      {/if}
    {/each}
  </div>
</details>
