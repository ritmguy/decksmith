<!--
  SwapModal -- cut one card for another without leaving the deck sheet.

  A dialog for the reason CardModal and ExportModal are dialogs, and here the
  reason is sharper than either: the picker has to appear NEXT TO a row, and a
  panel that expands in place inside the three-column sheet is exactly the bug
  CardModal was built to kill -- opening one card used to move seven of eight
  groups, one by 1,049px. A swap is a two-part thought ("this out, that in"),
  so the player is mid-decision with a place in the list to lose.

  It performs no request itself. The parent owns the mutation, because the
  parent owns the deck bundle the server answers with and this dialog would
  otherwise hold a second, staler copy of the deck.

  Props
    deckId  the deck to search within, so results carry `in_deck`
    card    the card being cut -- name, oracle_id and ZONE, which is the whole
            reason a commander can now be changed: the swap stays in its zone
    onSwap  (card) => void   -- the chosen replacement
    onClose () => void
-->
<script lang="ts">
  import { get } from '../lib/api'
  import Mana from './Mana.svelte'
  import State from './State.svelte'
  import type { Card } from '../lib/types'

  let { deckId, card, onSwap, onClose }: {
    deckId: number; card: Card
    onSwap: (c: Card) => void; onClose: () => void
  } = $props()

  let q = $state('')
  let results = $state<Card[]>([])
  let err = $state('')
  let searching = $state(false)
  let timer: ReturnType<typeof setTimeout>

  // The same 250ms the Add box uses. Two debounce constants for one corpus
  // search is how they drift apart.
  async function search() {
    if (q.trim().length < 2) { results = []; err = ''; return }
    searching = true
    try {
      results = (await get(
        `/api/deck/${deckId}/search?q=${encodeURIComponent(q)}`)).results
      err = ''
    } catch (e: any) {
      results = []
      err = String(e.message ?? e)
    } finally { searching = false }
  }
  function typed() { clearTimeout(timer); timer = setTimeout(search, 250) }

  // The card being cut must never be offered as its own replacement -- the
  // engine refuses it ("that is already the card in this slot") and a result
  // that can only produce an error should not be a button.
  const offered = $derived(results.filter(r => r.oracle_id !== card.oracle_id))

  let dlg = $state<HTMLDialogElement | null>(null)
  let box = $state<HTMLInputElement | null>(null)

  $effect(() => { if (dlg && !dlg.open) { dlg.showModal(); box?.focus() } })
  // `showModal` makes the page inert but does not lock its scroll.
  $effect(() => {
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prev }
  })

  function shut() { dlg?.close() }
  function pick(c: Card) { onSwap(c); shut() }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<dialog class="cmodal" bind:this={dlg} aria-labelledby="sw-title"
        onclose={onClose} onclick={e => { if (e.target === dlg) shut() }}>
  <div class="cmpanel swpanel" tabindex="-1">
    <header class="cmhead">
      <h2 class="swtitle" id="sw-title">Swap</h2>
      <button class="btn cmx" type="button" onclick={shut} aria-label="Close">×</button>
    </header>

    <div class="swbody">
      <!-- What leaves the deck, stated before what enters it. The zone is
           shown only when it is not the main deck, where it would be noise --
           but on a commander it is the point. -->
      <p class="swout">
        <span class="swlabel">out</span>
        <span class="cname">{card.quantity > 1 ? `${card.quantity} × ` : ''}{card.name}</span>
        {#if card.zone && card.zone !== 'main'}<span class="swzone">{card.zone}</span>{/if}
      </p>

      <label class="swfind">
        <span class="swlabel">in</span>
        <input type="search" placeholder="start typing a name…" autocomplete="off"
               bind:this={box} bind:value={q} oninput={typed} />
      </label>

      {#if err}
        <State kind="failed" text="Couldn’t search the corpus."
               action={{ label: 'Try again', onclick: search }}>
          <p class="note">{err}</p>
        </State>
      {:else if q.trim().length >= 2}
        {#if offered.length}
          <ul class="cards results swresults">
            {#each offered as c (c.oracle_id)}
              <li>
                <span class="cname">{c.name}
                  <span class="detail">{c.type_line}</span></span>
                <span class="price"><Mana cost={c.mana_cost} /></span>
                <button class="btn add" type="button" onclick={() => pick(c)}>
                  {c.in_deck ? 'Swap in another' : 'Swap in'}</button>
              </li>
            {/each}
          </ul>
        {:else if !searching}
          <p class="note">No card called “{q}” — check the spelling?</p>
        {/if}
      {:else}
        <p class="note swhint">{card.quantity > 1
          ? `The deck stays the same size: all ${card.quantity} out, ${card.quantity} of the new card in, measured once.`
          : 'The deck stays the same size: one out, one in, measured once.'}</p>
      {/if}
    </div>

    <footer class="cmfoot">
      <p class="cmwhere">esc to close</p>
    </footer>
  </div>
</dialog>
