<!--
  One row of the deck sheet: quantity, name, mana, and a remove control.

  The row USED to be a `<details>` that expanded in place. It no longer is:
  opening one card moved seven of eight groups in the newspaper-column sheet,
  one by 1,049px (5a finding 14), so the card now opens in `CardModal` and the
  page behind it does not move a pixel.

  Two targets, not one. Before, the `−` sat INSIDE the row's tap target with
  only `title="Remove one"` -- a label that does not exist on touch -- and it
  posted immediately: no confirm, no undo, and the row simply vanished from an
  80-row list (5a finding 16). `Deck.svelte` already holds that a deck is
  somebody's evening and deletes in two clicks; a card is somebody's evening
  too. So removal is armed first, then confirmed, and it is a sibling of the
  open target rather than a 20px trap inside it.
-->
<script lang="ts">
  import Mana from './Mana.svelte'
  import type { Card } from '../lib/types'

  let { card, onOpen, onRemove }: {
    card: Card; onOpen: () => void; onRemove: (c: Card) => void
  } = $props()

  // Armed, not modal: a confirm that never disarms itself becomes a second
  // permanent button. Four seconds is long enough to read "remove?" and short
  // enough that a mis-tap cannot lie in wait.
  let armed = $state(false)
  let timer: ReturnType<typeof setTimeout>

  function rm(e: MouseEvent) {
    // Belt and braces: the button is a sibling of the open target, not a
    // child, but nothing about this row may ever open the card.
    e.stopPropagation()
    e.preventDefault()
    if (!armed) {
      armed = true
      clearTimeout(timer)
      timer = setTimeout(() => (armed = false), 4000)
      return
    }
    clearTimeout(timer)
    armed = false
    onRemove(card)
  }
</script>

<li class="crow">
  <button class="cardopen" type="button" onclick={onOpen}
          data-open="{card.oracle_id}:{card.zone}">
    <span class="qty">{card.quantity}</span>
    <span class="cname">{card.name}</span>
    <span class="price">{#if card.mana_cost}<Mana cost={card.mana_cost} />{/if}</span>
  </button>
  <button class="btn rm" class:armed type="button" onclick={rm}
          onblur={() => { clearTimeout(timer); armed = false }}
          aria-label={armed
            ? `Confirm: remove one ${card.name}`
            : `Remove one ${card.name}`}>{armed ? 'remove?' : '−'}</button>
</li>
