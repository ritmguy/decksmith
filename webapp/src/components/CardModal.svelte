<!--
  CardModal -- the deck sheet's card viewer (5b task 4.1, decision D9).

  Why a dialog and not the old `<details>` row: opening ONE card in the
  three-column sheet moved seven of eight groups, one of them by 1,049px --
  more than a full 950px viewport (5a finding 14). The player lost their place
  every single time. A dialog lives in the top layer, so opening a card moves
  nothing on the page behind it, and the 244px scan finally gets to sit BESIDE
  the rules text instead of being crushed into a 19rem column.

  Props
    cards    the CURRENT GROUP's card list -- creatures flip through creatures.
             D9: all 26 creatures reviewable without closing and reopening.
    index    0-based position in `cards`
    group    the group's label ("Creatures"); the footer lowercases and
             singularises it, so "creature 4 of 26"
    onIndex  (i) => void   -- the parent owns the index
    onClose  (card) => void -- carries the card ON SCREEN when it closed, so
             the parent can return focus to THAT row rather than the row the
             player opened twenty cards ago
    why      optional (oracle_id) => string | null -- why the card is in the
             deck, shown first, above the scan (D35). Brew passes its draft's
             whys, so tapping a name in the draft or the conversation is the
             same viewer the deck sheet uses, with the reason inside.
    rolesLabel  optional words before the card's roles. "In this deck for" by
             default; the Sideboard page has no deck of the member's on screen,
             so it passes "What it does" (field-lists D7).

  A card needs only `{oracle_id, name, mana_cost}` to open: the scan, text and
  roles are fetched. Brew's answers link names with no cost on hand, so the
  header takes the cost from what was fetched when the row carries none.

  `<dialog>`.showModal() is doing real work here, not decoration: it traps Tab,
  it handles Esc, and it makes the rest of the page inert -- three behaviours
  that are easy to hand-roll wrongly and impossible to get wrong this way.
-->
<script lang="ts" generics="C extends Pick<Card, 'oracle_id' | 'name' | 'mana_cost'>">
  import { get } from '../lib/api'
  import Mana from './Mana.svelte'
  import State from './State.svelte'
  import { roleName } from '../lib/roles'
  import type { Card } from '../lib/types'
  import { money } from '../lib/money.svelte'

  let { cards, index, group, onIndex, onClose, why, rolesLabel = 'In this deck for' }: {
    cards: C[]; index: number; group: string
    onIndex: (i: number) => void; onClose: (card: C) => void
    why?: (oracle_id: string) => string | null
    rolesLabel?: string
  } = $props()

  const card = $derived(cards[index])
  const reason = $derived(why?.(card.oracle_id) ?? null)

  // Module-scoped, so flipping back to a card already seen is instant and
  // costs no request. 89 scans is ~7 MB; the cache is the reason arrow-key
  // navigation through a 26-card group does not re-download the group.
  // Deliberately never evicted: a deck sheet is a bounded set.
  const CACHE = new Map<string, any>()

  let body = $state<any | null>(null)
  let err = $state('')
  let loading = $state(false)

  async function load(oid: string) {
    if (CACHE.has(oid)) { body = CACHE.get(oid); err = ''; loading = false; return }
    body = null; err = ''; loading = true
    try {
      const b = await get(`/api/card/${oid}`)
      CACHE.set(oid, b)
      // The player may have flipped on while this was in flight; only the
      // card actually on screen may write to the panel.
      if (card?.oracle_id === oid) { body = b; loading = false }
    } catch (e: any) {
      if (card?.oracle_id === oid) { err = String(e.message ?? e); loading = false }
    }
  }
  $effect(() => { void load(card.oracle_id) })

  let dlg = $state<HTMLDialogElement | null>(null)
  let panel = $state<HTMLElement | null>(null)

  $effect(() => {
    if (dlg && !dlg.open) {
      dlg.showModal()
      // Focus the panel, not the first button: a screen reader should hear
      // the card's name before it hears "close".
      panel?.focus()
    }
  })

  // The page behind a modal must not scroll -- `showModal` makes it inert but
  // does not lock the scroll, so a phone flick still moves the sheet underneath.
  $effect(() => {
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prev }
  })

  const first = $derived(index <= 0)
  const last = $derived(index >= cards.length - 1)
  function go(d: number) {
    const i = index + d
    if (i >= 0 && i < cards.length) onIndex(i)
  }
  function shut() { dlg?.close() }

  function key(e: KeyboardEvent) {
    if (e.key === 'ArrowLeft') { e.preventDefault(); go(-1) }
    else if (e.key === 'ArrowRight') { e.preventDefault(); go(1) }
  }

  /** "Sorceries" -> "sorcery", "Lands" -> "land", "Commander" -> "commander".
   *  The footer counts ONE card, so the group word is singular; a naive
   *  lowercase left "sorceries 4 of 12", which reads as a group count. */
  const one = (g: string) => {
    const s = String(g).toLowerCase()
    if (s.endsWith('ies')) return s.slice(0, -3) + 'y'
    if (s.endsWith('s') && !s.endsWith('ss')) return s.slice(0, -1)
    return s
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<dialog class="cmodal" bind:this={dlg} aria-labelledby="cm-name"
        onclose={() => onClose(card)}
        onkeydown={key}
        onclick={e => { if (e.target === dlg) shut() }}>
  <div class="cmpanel" bind:this={panel} tabindex="-1">
    <header class="cmhead">
      <h2 class="cmname" id="cm-name">{card.name}</h2>
      {#if card.mana_cost ?? body?.c?.mana_cost}<span class="price"><Mana
        cost={card.mana_cost ?? body.c.mana_cost} /></span>{/if}
      <button class="btn cmx" type="button" onclick={shut} aria-label="Close">×</button>
    </header>

    <div class="cmbody">
      <!-- First, above the scan: it is what a tap from Brew's draft is
           asking. Under the rules text (the plan's place, above the set line)
           it sat a phone screen below the scan, and on a desktop one line of
           it showed above the fold (screenshot-caught). -->
      {#if reason}
        <div class="cmwhy">
          <p class="brewlabel">Why it's in this deck</p>
          <p>{reason}</p>
        </div>
      {/if}
      {#if body}
        {#if body.print?.image_normal}
          <img class="cmscan" src={body.print.image_normal} alt="Card scan of {body.c.name}"
               decoding="async" width="244" height="340" />
        {:else}
          <p class="cmnoscan note">No scan on file for this printing.</p>
        {/if}
        <div class="cardtext">
          <p class="ctype">{body.c.type_line}</p>
          <p class="oracle">{body.c.oracle_text || '(no rules text)'}</p>
          {#if body.roles.length}
            <p class="note">{rolesLabel}: {body.roles.map(roleName).join(' · ')}</p>
          {/if}

          {#if body.print}
            <p class="note">
              {body.print.set_name} · #{body.print.collector_number} · {body.print.rarity}
              {#if body.print.owned}· <b>your copy</b>{/if}
              {#if body.print.price}· {money(body.print.price)}{/if}
            </p>
          {/if}
        </div>
      {:else if err}
        <State kind="failed" text="Couldn’t fetch this card."
               action={{ label: 'Try again', onclick: () => load(card.oracle_id) }}>
          <p class="note">{err}</p>
        </State>
      {:else if loading}
        <State kind="loading" text="Fetching the scan…" />
      {/if}
    </div>

    <footer class="cmfoot">
      <button class="btn cmnav" type="button" onclick={() => go(-1)} disabled={first}
              aria-label="Previous {one(group)}">‹</button>
      <p class="cmwhere">{one(group)} {index + 1} of {cards.length} · esc to close</p>
      <button class="btn cmnav" type="button" onclick={() => go(1)} disabled={last}
              aria-label="Next {one(group)}">›</button>
    </footer>
  </div>
</dialog>
