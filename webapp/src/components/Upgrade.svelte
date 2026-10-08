<script lang="ts">
  import { get } from '../lib/api'
  import CardListShape from './CardListShape.svelte'
  import State from './State.svelte'
  import HelpLink from './HelpLink.svelte'
  import type { Bracket } from '../lib/types'

  // stamp changes whenever the deck changed; budget/bracket are this block's
  // own. `bracket` is the deck's own, carried down so the picks can be checked
  // against it (D2) -- the server's label and effective number, never the raw
  // detection (S9). `ceiling` is false for a format with no commander, which
  // has no bracket to cap (S11).
  let { deckId, stamp, bracket: own = null, ceiling = true }:
    { deckId: number; stamp: number; bracket?: Bracket | null; ceiling?: boolean } = $props()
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
  // A ceiling left set on a Commander deck must not ride along silently onto a
  // page that no longer shows the select.
  $effect(() => { if (!ceiling && bracket) bracket = '' })

  const limited = $derived(!!budget || !!bracket)
  function clearLimits() { budget = ''; bracket = '' }

  // The bracket a pick takes the deck TO is already on every row (C8). What
  // the row cannot say is that the deck is somewhere else entirely: deck 196
  // reads as bracket 1 and every pick at the `any` default is a combo
  // completion, three of them landing it in bracket 4. Grouped by the bracket
  // reached, highest first, so the count always matches the number named --
  // "3 of these picks take the deck to bracket 4" is a different sentence
  // from "5 of these picks are above bracket 1", and both are true.
  //
  // Against `effective`, not the detected number (S9): a deck detected at 1
  // reads "1-2", and a pick with a bracket-2 floor does not raise it. Counting
  // it did, and told a pod its 1-2 deck was being pushed to bracket 2.
  const effective = $derived(own?.effective ?? null)
  const overs = $derived(
    effective == null || !data ? []
    : Object.entries(
        (data.plan.picks as any[])
          .filter(p => typeof p.bracket === 'number' && p.bracket > effective)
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
      + ` — this deck reads as bracket ${own?.label}.`
      + (ceiling ? ' Set a ceiling to hide them.' : ''))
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
    <!-- The `$` names the unit (first-look L4): a bare box reading "any"
         did not say whether it wanted dollars, cards or a count. -->
    <label>Budget <span class="unit" aria-hidden="true">$</span>
      <input type="number" min="0" step="5" placeholder="any" bind:value={budget}
             aria-label="Budget in dollars" />
    </label>
    {#if ceiling}
      <label>Bracket ceiling
        <!-- `1-2 / 3 / 4` (S9). A combo's bracket floor is never below 2, so a
             ceiling of 1 hid every combo and read as "nothing to add"; `1-2`
             sends 2, which is what a 1-2 deck can actually hold. 5 went with
             it: no floor reaches 5, so it was `any` under another name. The
             default stays `any` (D2): defaulting to the deck's own bracket
             would hide good upgrades from a player who does not yet know the
             ceiling exists. -->
        <select bind:value={bracket}>
          <option value="">any</option>
          <option value="2">1-2</option>
          <option value="3">3</option>
          <option value="4">4</option>
        </select>
      </label>
    {/if}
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
        your deck is full — for each card you add, take one out
      {:else}
        <b>{data.plan.picks.length}</b> of {data.plan.slots} slots filled
      {/if}
      <!-- What the picks COST, not money left (first-look L4). "$7.81 to
           spend" on deck 196 read as a balance -- "I didn't set a budget" --
           when it is the five picks' prices added up. -->
      {#if data.plan.picks.length}
        · <b>${data.plan.spend.toFixed(2)}</b>
        {data.plan.picks.length === 1 ? 'for the one pick' : `for all ${data.plan.picks.length}`} ·
        <!-- `impact` is a 1-10 score per card, summed. Printed bare it was a
             number with no scale: "impact 30" says nothing unless you know how
             many cards it covers and what one card can score -- and "of 50"
             still left the reader to work out that 50 is five tens. -->
        impact <b>{data.plan.total_impact}</b> of {data.plan.picks.length * 10}
        (up to 10 a pick)
      {/if}
      {#if data.plan.free_upgrades} · {data.plan.free_upgrades} you already own{/if}
    </span>
  </form>
  {#if brwarn}
    <!-- Where the ceiling stops being a setting and starts costing the pod
         something, and why a combo sets a floor, is a paragraph (H3). -->
    <p class="brwarn"><span class="bang wrn" aria-hidden="true">!</span>{brwarn}{' '}<HelpLink
      at="upgrades-bracket-ceiling" /></p>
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
  {#if data.fits?.length}
    <!-- What FITS, under what FIXES (2026-09-18). The picks above mend the mana
         and finish combos; these are cards for what the deck is already doing,
         read off its own cards -- Consider over Ponder in a graveyard deck.
         Below the picks on purpose: a colour the deck cannot cast its spells
         without outranks a ninth death trigger. -->
    <div class="fitshead">
      <h3>Cards that fit what this deck is doing</h3>
      <span class="what">from the themes on the deck page, most played first</span>
      <HelpLink at="upgrades-cards-that-fit-what-the-deck-is-doing" />
    </div>
    {#each data.fits as b (b.title)}
      <div class="upblock">
        <h3>{b.title}{#if b.light}<span class="fitlight">your deck is light on these</span>{/if}</h3>
        <CardListShape p={b} />
        {#if b.note}<p class="note blocknote">{b.note}</p>{/if}
      </div>
    {/each}
  {/if}
{/if}
