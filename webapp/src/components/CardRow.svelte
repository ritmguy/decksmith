<script lang="ts">
  import { get } from '../lib/api'
  import Mana from './Mana.svelte'
  import { nice } from '../lib/util'

  let { card, deckId, onRemove }: {
    card: any; deckId: number; onRemove: (c: any) => void
  } = $props()

  // The body is fetched on FIRST open: 89 scans is ~7 MB, and only the row
  // someone opens deserves its image. Cached in state after that.
  let body = $state<any | null>(null)
  // Read openness off the element, not bound state: the toggle event can run
  // before the binding updates, and racing it meant the fetch never fired.
  async function toggled(e: Event) {
    const d = e.currentTarget as HTMLDetailsElement
    if (d.open && !body) body = await get(`/api/card/${card.oracle_id}`)
  }
</script>

<li>
  <details class="cardart" ontoggle={toggled}>
    <summary>
      <span class="qty">{card.quantity}</span>
      <span class="cname">{card.name}</span>
      <span class="price">{#if card.mana_cost}<Mana cost={card.mana_cost} />{/if}</span>
      <button class="btn rm" title="Remove one"
              onclick={e => { e.preventDefault(); onRemove(card) }}>−</button>
    </summary>
    <div class="cardbody">
      {#if body}
        {#if body.print}
          <img class="scan" src={body.print.image_normal} alt={body.c.name}
               decoding="async" width="244" height="340" />
        {/if}
        <div class="cardtext">
          <p class="ctype">{body.c.type_line}</p>
          <p class="oracle">{body.c.oracle_text || '(no rules text)'}</p>
          {#if body.roles.length}
            <p class="note">In this deck for: {body.roles.map(nice).join(' · ')}</p>
          {/if}
          {#if body.print}
            <p class="note">
              {body.print.set_name} · #{body.print.collector_number} · {body.print.rarity}
              {#if body.print.owned}· <b>your copy</b>{/if}
              {#if body.print.price_usd}· ${body.print.price_usd.toFixed(2)}{/if}
            </p>
          {/if}
        </div>
      {:else}
        <span class="note">loading…</span>
      {/if}
    </div>
  </details>
</li>
