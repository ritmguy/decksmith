<script lang="ts">
  let { p }: { p: any } = $props()
</script>

<ul class="cards">
  {#each p.cards as it}
    <li>
      <span class="cname">{it.name}
        {#if it.detail}<span class="detail">{it.detail}</span>{/if}
      </span>
      {#if it.tag}<span class="tag">{it.tag}</span>{/if}
      {#if it.owned}<span class="price owned">owned</span>
      {:else if it.price}<span class="price">${it.price.toFixed(2)}</span>{/if}
    </li>
  {/each}
</ul>
