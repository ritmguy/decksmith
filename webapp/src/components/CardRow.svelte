<!--
  One row of the deck sheet: quantity, name, mana, and the edits that act on it.

  The row USED to be a `<details>` that expanded in place. It no longer is:
  opening one card moved seven of eight groups in the newspaper-column sheet,
  one by 1,049px (5a finding 14), so the card now opens in `CardModal` and the
  page behind it does not move a pixel. The swap picker is a dialog for the
  same reason, and not a panel under the row.

  Two targets became four, and the grouping is the design. `− n +` is ONE
  thing, the quantity, with the number it changes sitting between the controls
  that change it; `⇄` is a separate thing at the row's end, where the old lone
  `−` was. Before this the row could say `one copy, out` and nothing else --
  cutting a 4-of was arm-confirm four times, **8 clicks and 4 full re-audits**,
  and 56 Forest was 112.

  **The confirm now guards the last copy, not every copy.** `Deck.svelte` holds
  that a deck is somebody's evening and deletes in two clicks; a card is
  somebody's evening too (5a finding 16). But going 4 -> 3 does not remove a
  card from the deck, and making it ask twice taught the hand to double-tap,
  which is how a guard on the one press that matters gets worn away. So a
  decrement with copies left is immediate, and only the press that would take
  the card OUT of the deck arms first.

  **When they show is CSS, not markup** (UI revamp R4, 2026-11-05; app.css
  "2.5"): on a computer the stepper and swap come with hover or Tab focus, on
  a phone with `DeckCards`' "Edit cards" toggle. The count, name and pips
  always show, and an armed `remove?` never hides.
-->
<script lang="ts">
  import Mana from './Mana.svelte'
  import { deckmarks } from '../lib/deckmarks.svelte'
  import type { Card } from '../lib/types'

  let { card, onOpen, onRemove, onAdd, onSwap }: {
    card: Card
    onOpen: () => void
    onRemove: (c: Card) => void
    onAdd: (c: Card) => void
    onSwap: (c: Card) => void
  } = $props()

  const last = $derived((card.quantity ?? 1) <= 1)

  // Armed, not modal: a confirm that never disarms itself becomes a second
  // permanent button. Four seconds is long enough to read "remove?" and short
  // enough that a mis-tap cannot lie in wait.
  let armed = $state(false)
  let timer: ReturnType<typeof setTimeout>

  function disarm() { clearTimeout(timer); armed = false }

  function rm(e: MouseEvent) {
    // Belt and braces: the buttons are siblings of the open target, not
    // children, but nothing about this row may ever open the card.
    e.stopPropagation()
    e.preventDefault()
    if (!last) { disarm(); onRemove(card); return }
    if (!armed) {
      armed = true
      clearTimeout(timer)
      timer = setTimeout(() => (armed = false), 4000)
      return
    }
    disarm()
    onRemove(card)
  }

  function act(e: MouseEvent, fn: (c: Card) => void) {
    e.stopPropagation()
    e.preventDefault()
    disarm()
    fn(card)
  }
</script>

<!-- `lit` / `out`: pointed at, or about to come out, from the panel beside
     the list (deckmarks). Shown on the row, never moving it. -->
<li class="crow" class:lit={!!deckmarks.lit && deckmarks.lit === card.oracle_id}
    class:out={!!deckmarks.out && deckmarks.out === card.oracle_id}>
  <span class="qstep" class:armed>
    <button class="btn rm" class:armed type="button" onclick={rm}
            onblur={disarm}
            aria-label={last
              ? (armed ? `Confirm: remove ${card.name}` : `Remove ${card.name}`)
              : `Remove one ${card.name}`}>{armed ? 'remove?' : '−'}</button>
    {#if !armed}
      <span class="qty">{card.quantity}</span>
      <button class="btn qplus" type="button" onclick={e => act(e, onAdd)}
              aria-label="Add another {card.name}">+</button>
    {/if}
  </span>

  <button class="cardopen" type="button" onclick={onOpen}
          data-open="{card.oracle_id}:{card.zone}">
    <span class="cname">{card.name}</span>
    <span class="price">{#if card.mana_cost}<Mana cost={card.mana_cost} />{/if}</span>
  </button>

  <!-- A word beside the glyph (first-look). `⇄` alone had an aria-label and
       not even a `title`, and on deck 194 -- Blood Moon in the maindeck AND
       the sideboard -- two arrows read as "move this to the other zone". It
       replaces every copy with another card; the word says which. -->
  <button class="btn swapbtn" type="button" onclick={e => act(e, onSwap)}
          aria-label="Swap {card.name} for another card"><span class="swapglyph"
          aria-hidden="true">⇄</span> swap</button>
</li>
