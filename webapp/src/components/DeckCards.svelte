<script lang="ts">
  import { get, post } from '../lib/api'
  import Mana from './Mana.svelte'
  import Curve from './Curve.svelte'
  import CardRow from './CardRow.svelte'

  let { bundle, onBundle }: { bundle: any; onBundle: (b: any) => void } = $props()

  const total = $derived(bundle.groups.reduce((n: number, g: any) => n + g.n, 0))
  const distinct = $derived(bundle.groups.reduce((n: number, g: any) => n + g.cards.length, 0))

  // Search-to-add, debounced like the htmx version was.
  let q = $state('')
  let results = $state<any[]>([])
  let timer: ReturnType<typeof setTimeout>
  let busy = $state(false)
  function typed() {
    clearTimeout(timer)
    timer = setTimeout(async () => {
      results = q.trim().length >= 2
        ? (await get(`/api/deck/${bundle.deck.id}/search?q=${encodeURIComponent(q)}`)).results
        : []
    }, 250)
  }
  async function add(c: any) {
    busy = true
    try {
      onBundle(await post(`/api/deck/${bundle.deck.id}/cards?oracle_id=${c.oracle_id}`))
      c.in_deck = true
    } finally { busy = false }
  }
  async function remove(c: any) {
    busy = true
    try {
      onBundle(await post(
        `/api/deck/${bundle.deck.id}/cards/remove?oracle_id=${c.oracle_id}&zone=${c.zone}`))
    } finally { busy = false }
  }
</script>

<form class="controls" onsubmit={e => e.preventDefault()}>
  <label>Add a card
    <input type="search" placeholder="start typing a name…" autocomplete="off"
           style="width:14rem" bind:value={q} oninput={typed} />
  </label>
  <span class="summary"><b>{total}</b> cards · {distinct} different</span>
</form>

{#if q.trim().length >= 2}
  {#if results.length}
    <ul class="cards results">
      {#each results as c (c.oracle_id)}
        <li>
          <span class="cname">{c.name}
            <span class="detail">{c.type_line}</span></span>
          <span class="price"><Mana cost={c.mana_cost} /></span>
          <button class="btn add" onclick={() => add(c)}>
            {c.in_deck ? 'Add another' : 'Add'}</button>
        </li>
      {/each}
    </ul>
  {:else}
    <p class="note">No card called “{q}” — check the spelling?</p>
  {/if}
{/if}

<div class:busy>
  <Curve curve={bundle.curve} />
  <div class="cardcols">
    {#each bundle.groups as g (g.label)}
      <div class="cardgroup">
        <div class="ghead"><h3>{g.label}</h3><span class="n">{g.n}</span></div>
        <ul class="cards">
          {#each g.cards as c (c.oracle_id + c.zone)}
            <CardRow card={c} deckId={bundle.deck.id} onRemove={remove} />
          {/each}
        </ul>
      </div>
    {/each}
  </div>
</div>
<p class="note">Card images and prices come from Scryfall.</p>
