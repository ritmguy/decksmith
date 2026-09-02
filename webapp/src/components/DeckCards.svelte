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

  // `Sideboard` and `Artifacts & Enchantments` both have to become a usable id.
  const slug = (label: string) =>
    label.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')

  // scrollIntoView rather than letting the anchor navigate: the router owns
  // the URL, and a bare #hash would push a history entry that Back then has
  // to unwind before it leaves the deck.
  function jump(id: string) {
    document.getElementById(`g-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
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

<!-- A jump index, and only where it earns its place. Measured: the Cards tab
     is 2.6 screens at 1100px, where the groups sit side by side in columns and
     everything is already in view -- but 5.5 screens at 390px, where they
     stack. So it is mobile-only, and it doubles as the group summary the
     stacked layout otherwise makes you scroll to assemble. Hidden below three
     groups, where scrolling past two headings is not a navigation problem. -->
{#if bundle.groups.length >= 3}
  <nav class="groupjump" aria-label="Jump to a card group">
    {#each bundle.groups as g (g.label)}
      <a href="#g-{slug(g.label)}"
         onclick={e => { e.preventDefault(); jump(slug(g.label)) }}
        >{g.label}<span class="n">{g.n}</span></a>
    {/each}
  </nav>
{/if}

<div class:busy>
  <Curve curve={bundle.curve} />
  <div class="cardcols">
    {#each bundle.groups as g (g.label)}
      <div class="cardgroup" id="g-{slug(g.label)}">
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
