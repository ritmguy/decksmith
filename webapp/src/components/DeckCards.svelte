<script lang="ts">
  import { get, post } from '../lib/api'
  import Mana from './Mana.svelte'
  import Curve from './Curve.svelte'
  import CardRow from './CardRow.svelte'
  import CardModal from './CardModal.svelte'
  import SwapModal from './SwapModal.svelte'
  import Scanner from './Scanner.svelte'
  import State from './State.svelte'
  import type { Card, DeckBundle, Group } from '../lib/types'

  let { bundle, onBundle }: { bundle: DeckBundle; onBundle: (b: DeckBundle) => void } = $props()

  const total = $derived(bundle.groups.reduce((n: number, g: Group) => n + g.n, 0))
  const distinct = $derived(bundle.groups.reduce((n: number, g: Group) => n + g.cards.length, 0))

  // Search-to-add, debounced like the htmx version was.
  let q = $state('')
  let results = $state<any[]>([])
  // Three fetches on this tab used to be unguarded, so a dead engine looked
  // exactly like "no card by that name" (5a finding 15, contract C7). Each
  // now has somewhere to say what broke.
  let searchErr = $state('')
  let editErr = $state('')

  // The scanner's other entry point (D2). `scan` rides in the deck bundle for
  // the same reason `llm` does: the server knows whether the OCR assets exist,
  // and with them missing the UI shows no camera affordance at all.
  let scanning = $state(false)
  // A scan that lands 11 of 12 is not a failed edit, so it does not wear the
  // failed state -- it says what arrived and names what did not, the same way
  // a pasted list reports its unresolved lines.
  let scanNote = $state('')

  // R4 (Chris, 2026-11-04), the phone half. Every − and + saves at once with
  // no undo (only dropping to 0 asks), and a hover cannot hide anything on a
  // touch screen -- so there the stepper and swap wait for this toggle. Page
  // state, not remembered: a list opens to be read. On a computer they come
  // with the pointer instead (app.css, "card rows"), and this toggle is hidden.
  let editing = $state(false)

  /** Names in, cards on this deck out. The scanner does not know it is doing
      this -- it emits names and the caller decides where they go (D2). */
  async function landScan(names: string[]) {
    scanning = false
    scanNote = ''
    try {
      const r = await post('/api/scan/land', { names, deck_id: bundle.deck.id })
      onBundle(r.deck)
      scanNote = `${r.cards} card${r.cards === 1 ? '' : 's'} added`
        + (r.unresolved.length ? ` · not added: ${r.unresolved.join(', ')}` : '')
    } catch (e: any) {
      editErr = String(e.message ?? e)
    }
  }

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
  async function search() {
    if (q.trim().length < 2) { results = []; searchErr = ''; return }
    try {
      results = (await get(
        `/api/deck/${bundle.deck.id}/search?q=${encodeURIComponent(q)}`)).results
      searchErr = ''
    } catch (e: any) {
      results = []
      searchErr = String(e.message ?? e)
    }
  }
  function typed() {
    clearTimeout(timer)
    timer = setTimeout(search, 250)
  }
  // One wrapper for every mutation: each returns the whole re-audited bundle,
  // so the client swaps state rather than patching a field it happens to know
  // about -- the same contract `rename` set.
  async function edit(path: string, after?: () => void) {
    busy = true
    try {
      onBundle(await post(`/api/deck/${bundle.deck.id}/${path}`))
      after?.()
      editErr = ''
    } catch (e: any) {
      editErr = String(e.message ?? e)
    } finally { busy = false }
  }

  // `zone` on every one of these. Its absence was the whole bug: the add path
  // defaulted to `main`, so the command zone could be emptied and never
  // refilled and a sideboard could not be added to at all.
  const add = (c: Card) =>
    edit(`cards?oracle_id=${c.oracle_id}&zone=${c.zone ?? 'main'}`,
         () => (c.in_deck = true))

  const remove = (c: Card) =>
    edit(`cards/remove?oracle_id=${c.oracle_id}&zone=${c.zone}`)

  // The search results are not in the deck yet, so they carry no zone -- a
  // card added from the Add box goes to the main deck by definition.
  const addNew = (c: Card) =>
    edit(`cards?oracle_id=${c.oracle_id}`, () => (c.in_deck = true))

  // What the row's `⇄` opens, and what the dialog's pick then performs. One
  // request, so the audit never runs against a deck one card short.
  //
  // EVERY copy on the row (sweep D4). The route always took `qty` and the page
  // never sent it, so swapping a 4-of Lightning Bolt left three Bolts and one
  // of the new card -- a swap that did a quarter of what the row said. The
  // `−` stepper is still the way to change how many.
  let swapping = $state<Card | null>(null)
  function swapFor(into: Card) {
    const out = swapping
    swapping = null
    if (!out) return
    edit(`cards/swap?out=${out.oracle_id}&into=${into.oracle_id}`
         + `&zone=${out.zone ?? 'main'}&qty=${Math.max(1, out.quantity ?? 1)}`)
  }

  // The open card, and the GROUP it belongs to -- `CardModal` flips through
  // that group and no further, so creatures stay among creatures (D9).
  let open = $state<{ cards: Card[]; i: number; label: string } | null>(null)

  // Focus returns to the row of the card that was ON SCREEN when the modal
  // closed, not the row it was opened from: after flipping twenty cards, the
  // opening row is nowhere near where the player is now looking.
  function closed(c: Card) {
    open = null
    queueMicrotask(() => {
      const sel = `[data-open="${CSS.escape(`${c.oracle_id}:${c.zone}`)}"]`
      ;(document.querySelector(sel) as HTMLElement | null)?.focus()
    })
  }
</script>

<form class="controls" onsubmit={e => e.preventDefault()}>
  <label>Add a card
    <input type="search" placeholder="start typing a name…" autocomplete="off"
           style="width:14rem" bind:value={q} oninput={typed} />
  </label>
  {#if bundle.scan}
    <button class="btn scanbtn" type="button" onclick={() => (scanning = true)}>
      <span class="lens" aria-hidden="true"></span>Scan a card</button>
  {/if}
  <span class="summary"><b>{total}</b> cards · {distinct} different</span>
  <button class="btn editcards" type="button" aria-pressed={editing}
          onclick={() => (editing = !editing)}>Edit cards</button>
</form>

{#if scanning}
  <!-- No commander marking here: this deck already has its command zone, and
       a scan into an open deck is topping it up. -->
  <Scanner commander={false} onDone={landScan}
           onClose={() => (scanning = false)} />
{/if}
{#if scanNote}
  <p class="note scannote">{scanNote}
    <button class="btn rm" type="button" aria-label="Dismiss"
            onclick={() => (scanNote = '')}>×</button></p>
{/if}

{#if searchErr}
  <State kind="failed" text="Couldn’t search the corpus."
         action={{ label: 'Try again', onclick: search }}>
    <p class="note">{searchErr}</p>
  </State>
{:else if q.trim().length >= 2}
  {#if results.length}
    <ul class="cards results">
      {#each results as c (c.oracle_id)}
        <li>
          <span class="cname">{c.name}
            <span class="detail">{c.type_line}</span></span>
          <span class="price"><Mana cost={c.mana_cost} /></span>
          <button class="btn add" onclick={() => addNew(c)}>
            {c.in_deck ? 'Add another' : 'Add'}</button>
        </li>
      {/each}
    </ul>
  {:else}
    <p class="note">No card called “{q}” — check the spelling?</p>
  {/if}
{/if}

{#if editErr}
  <State kind="failed" text="Couldn’t change the deck."
         action={{ label: 'Dismiss', onclick: () => (editErr = '') }}>
    <p class="note">{editErr}</p>
  </State>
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

<div class="sheet" class:busy class:editing>
  <Curve curve={bundle.curve} maindeck={!!bundle.sideboard} />
  <div class="cardcols">
    {#each bundle.groups as g (g.label)}
      <div class="cardgroup" id="g-{slug(g.label)}">
        <div class="ghead"><h3>{g.label}</h3><span class="n">{g.n}</span></div>
        <ul class="cards">
          {#each g.cards as c, i (c.oracle_id + c.zone)}
            <CardRow card={c} onRemove={remove} onAdd={add}
                     onSwap={() => (swapping = c)}
                     onOpen={() => (open = { cards: g.cards, i, label: g.label })} />
          {/each}
        </ul>
      </div>
    {/each}
  </div>
</div>
<p class="note">Card images and prices come from Scryfall.</p>

{#if swapping}
  <SwapModal deckId={bundle.deck.id} card={swapping}
             onSwap={swapFor} onClose={() => (swapping = null)} />
{/if}

{#if open}
  <CardModal cards={open.cards} index={open.i} group={open.label}
             onIndex={i => open && (open = { ...open, i })}
             onClose={closed} />
{/if}
