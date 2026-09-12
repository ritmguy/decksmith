<script lang="ts">
  import type { CardsPayload } from '../lib/types'
  let { p }: { p: CardsPayload } = $props()
</script>

<ul class="cards">
  {#each p.cards as it}
    <li>
      <span class="cname">{it.name}</span>
      {#if it.tag}<span class="tag">{it.tag}</span>{/if}
      {#if it.owned}<span class="price owned">owned</span>
      {:else if it.price}<span class="price">${it.price.toFixed(2)}</span>{/if}
      <!-- A sibling, not a child of the name: it takes the whole row beneath,
           so on a phone it is not squeezed into the third the tag and price
           leave over (5b phone review). -->
      {#if it.detail}<span class="detail">{it.detail}</span>{/if}
    </li>
  {/each}
</ul>
