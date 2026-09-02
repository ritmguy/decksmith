<script lang="ts">
  import { get } from '../lib/api'
  import CardListShape from './CardListShape.svelte'

  // stamp changes whenever the deck changed; budget/bracket are this block's own.
  let { deckId, stamp }: { deckId: number; stamp: number } = $props()
  let budget = $state<string>('')
  let bracket = $state<string>('')
  let data = $state<any | null>(null)

  $effect(() => {
    void stamp
    const p = new URLSearchParams()
    if (budget) p.set('budget', budget)
    if (bracket) p.set('bracket', bracket)
    get(`/api/deck/${deckId}/upgrade?${p}`).then(d => (data = d))
  })
</script>

{#if data}
  <form class="controls" onsubmit={e => e.preventDefault()}>
    <label>Budget
      <input type="number" min="0" step="5" placeholder="any" bind:value={budget} />
    </label>
    <label>Bracket ceiling
      <select bind:value={bracket}>
        <option value="">any</option>
        {#each ['2', '3', '4', '5'] as b}<option value={b}>{b}</option>{/each}
      </select>
    </label>
    <!-- Its own line, not flung to the far right by `margin-left:auto`. At
         1100px the summary sat ~900px from the controls it describes, so
         "any budget" and "5 of 5 slots filled" never read as cause and
         effect. `.brk` is the same deterministic wrap the deck tiles use. -->
    <span class="brk"></span>
    <span class="summary upsummary">
      <b>{data.plan.picks.length}</b> of {data.plan.slots} slots filled ·
      <b>${data.plan.spend.toFixed(2)}</b> to spend ·
      <!-- `impact` is a 1-10 score per card, summed. Printed bare it was a
           number with no scale: "impact 30" says nothing unless you know how
           many cards it covers and what one card can score. -->
      impact <b>{data.plan.total_impact}</b> of {data.plan.picks.length * 10}
      {#if data.plan.free_upgrades} · {data.plan.free_upgrades} you already own{/if}
    </span>
  </form>
  {#each data.blocks as b (b.title)}
    <div class="upblock">
      <h3>{b.title}</h3>
      <CardListShape p={b} />
      <!-- A note about the block, which without a rule above it read as one
           more row of the list it follows. -->
      {#if b.note}<p class="note blocknote">{b.note}</p>{/if}
    </div>
  {:else}
    <div class="empty"><p>Nothing to add within these limits.</p></div>
  {/each}
{/if}
