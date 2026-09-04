<script lang="ts">
  import { get } from '../lib/api'
  import CardListShape from './CardListShape.svelte'
  import State from './State.svelte'

  // stamp changes whenever the deck changed; budget/bracket are this block's
  // own. `detected` is the deck's own bracket, carried down so the picks can
  // be checked against it (D2).
  let { deckId, stamp, detected = null }:
    { deckId: number; stamp: number; detected?: number | null } = $props()
  let budget = $state<string>('')
  let bracket = $state<string>('')
  let data = $state<any | null>(null)
  let error = $state('')

  // A sequence number, because changing the budget fires a second request
  // while the first is in flight and the slower answer must not win.
  let seq = 0
  async function load() {
    const p = new URLSearchParams()
    if (budget) p.set('budget', budget)
    if (bracket) p.set('bracket', bracket)
    const mine = ++seq
    data = null
    error = ''
    try {
      const d = await get(`/api/deck/${deckId}/upgrade?${p}`)
      if (mine === seq) data = d
    } catch (e: any) {
      if (mine === seq) error = String(e.message ?? e)
    }
  }
  $effect(() => { void stamp; void budget; void bracket; load() })

  const limited = $derived(!!budget || !!bracket)
  function clearLimits() { budget = ''; bracket = '' }

  // The bracket a pick takes the deck TO is already on every row (C8). What
  // the row cannot say is that the deck is somewhere else entirely: deck 196
  // reads as bracket 1 and every pick at the `any` default is a combo
  // completion, three of them landing it in bracket 4. Grouped by the bracket
  // reached, highest first, so the count always matches the number named --
  // "3 of these picks take the deck to bracket 4" is a different sentence
  // from "5 of these picks are above bracket 1", and both are true.
  const overs = $derived(
    detected == null || !data ? []
    : Object.entries(
        (data.plan.picks as any[])
          .filter(p => typeof p.bracket === 'number' && p.bracket > detected)
          .reduce((m: Record<string, number>, p) => {
            m[p.bracket] = (m[p.bracket] ?? 0) + 1
            return m
          }, {}))
      .map(([b, n]) => ({ bracket: Number(b), n }))
      .sort((a, b) => b.bracket - a.bracket))
  const brwarn = $derived(!overs.length ? ''
    : overs.map((o, i) => i === 0
        ? `${o.n} of these picks take${o.n === 1 ? 's' : ''} the deck to bracket ${o.bracket}`
        : `${o.n} to bracket ${o.bracket}`).join(', ')
      + ` — this deck reads as bracket ${detected}. Set a ceiling to hide them.`)
</script>

{#if error}
  <State kind="failed" text="Couldn't price the upgrades."
         action={{ label: 'Try again', onclick: load }}>
    <p class="note">{error}</p>
  </State>
{:else if !data}
  <State kind="loading" text="Pricing the upgrades…" />
{:else}
  <form class="controls" onsubmit={e => e.preventDefault()}>
    <label>Budget
      <input type="number" min="0" step="5" placeholder="any" bind:value={budget} />
    </label>
    <label>Bracket ceiling
      <!-- Bracket 1 IS a deck people play, and leaving it out meant deck 196
           could not filter to what it already is. The default stays `any`
           (D2): defaulting to the deck's own bracket would hide good upgrades
           from a player who does not yet know the ceiling exists. -->
      <select bind:value={bracket}>
        <option value="">any</option>
        {#each ['1', '2', '3', '4', '5'] as b}<option value={b}>{b}</option>{/each}
      </select>
    </label>
    <!-- Its own line, not flung to the far right by `margin-left:auto`. At
         1100px the summary sat ~900px from the controls it describes, so
         "any budget" and "5 of 5 slots filled" never read as cause and
         effect. `.brk` is the same deterministic wrap the deck tiles use. -->
    <span class="brk"></span>
    <span class="summary upsummary">
      <!-- `slots` means swap OPPORTUNITIES once the deck is full, and the
           page printed it as "5 of 5 slots filled" to a 100-card Commander
           deck with no room at all. The payload has said `needs_cut` all
           along; a player who buys five cards on that reading ends up with a
           105-card deck. -->
      {#if data.plan.needs_cut}
        your deck is full — each of these replaces a card ·
      {:else}
        <b>{data.plan.picks.length}</b> of {data.plan.slots} slots filled ·
      {/if}
      <b>${data.plan.spend.toFixed(2)}</b> to spend ·
      <!-- `impact` is a 1-10 score per card, summed. Printed bare it was a
           number with no scale: "impact 30" says nothing unless you know how
           many cards it covers and what one card can score. -->
      impact <b>{data.plan.total_impact}</b> of {data.plan.picks.length * 10}
      {#if data.plan.free_upgrades} · {data.plan.free_upgrades} you already own{/if}
    </span>
  </form>
  {#if brwarn}
    <p class="brwarn"><span class="bang wrn" aria-hidden="true">!</span>{brwarn}</p>
  {/if}
  {#each data.blocks as b (b.title)}
    <div class="upblock">
      <h3>{b.title}</h3>
      <CardListShape p={b} />
      <!-- A note about the block, which without a rule above it read as one
           more row of the list it follows. -->
      {#if b.note}<p class="note blocknote">{b.note}</p>{/if}
    </div>
  {:else}
    <State kind="empty"
           text={limited ? 'Nothing to add within these limits.'
                         : 'Nothing to add to this deck.'}
           action={limited ? { label: 'Clear the limits', onclick: clearLimits }
                           : undefined} />
  {/each}
{/if}
