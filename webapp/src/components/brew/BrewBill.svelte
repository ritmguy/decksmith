<!--
  BrewBill -- what the draft costs, in the drawer (M8). Moved out of
  BrewPackages unchanged for Arena: wildcards to craft after what the player
  owns (D58), the wildcards on hand, and which cards. New for Commander: the
  paper price against the pod's budget (M9), amber once it is over -- a card
  the member asked for may take it over, and the AI says so once.

  Props
    wildcards  the whole draft's wildcards (Arena), or null
    bill       the bill after what is owned (Arena, D58), or null
    price      the paper price, or null on Arena
    budget     the Commander budget, or null for none
    owned      Commander with "prefer cards I own": distinct cards in the
               draft the collection holds, basics left out (E2); else null
-->
<script lang="ts">
  import { wildcardParts } from '../../lib/brew'
  import { amount as dollars } from '../../lib/money.svelte'
  import { day } from '../../lib/util'
  import type { CraftBill, Wildcards } from '../../lib/types'

  let { wildcards, bill = null, price, budget = null, owned = null }: {
    wildcards: Wildcards | null
    bill?: CraftBill | null
    price: number | null
    budget?: number | null
    owned?: number | null
  } = $props()

  const wc = $derived(wildcards ? wildcardParts(wildcards) : [])
  // D58. "at most": a card owned but never in one of the player's decks or a
  // list MTGA played is not known to be owned, so the true bill can only be
  // smaller than this. Nothing is dropped from the draft for costing.
  const craft = $derived(bill ? wildcardParts(bill.to_craft) : [])
  const hand = $derived(bill?.on_hand ? wildcardParts({ ...bill.on_hand, unknown: 0 }) : [])
  let showCraft = $state(false)
  const RARITY = { mythic: 'M', rare: 'R', uncommon: 'U', common: 'C' } as const
  const over = $derived(budget !== null && price !== null && price > budget)
</script>

{#if bill}
  <p class="brewbill bwbill">
    <span class="brewlabel">to craft</span>
    {#if craft.length}
      <span class="brewwcnote">at most</span>
      {#each craft as p (p.letter)}<span class="brewwc" title={p.word}
        aria-label={`${p.n} ${p.word}`}>{p.n}{p.letter}</span>{/each}
    {:else}<span class="brewwc">nothing</span>{/if}
    <span class="brewwcnote">· {bill.owned_copies} of {bill.draft_copies} owned</span>
    {#if bill.to_craft.unknown}<span class="brewwcnote">· {bill.to_craft.unknown} with no Arena rarity on file</span>{/if}
    {#if bill.cards.length}
      <button class="btn sm" type="button" aria-expanded={showCraft}
              onclick={() => (showCraft = !showCraft)}>which cards</button>
    {/if}
  </p>
  {#if bill.on_hand}
    <p class="brewbill bwbill brewhand">
      <span class="brewlabel">on hand</span>
      {#each hand as p (p.letter)}<span class="brewwc" title={p.word}
        aria-label={`${p.n} ${p.word}`}>{p.n.toLocaleString()}{p.letter}</span>{/each}
      <span class="brewwcnote">from your MTGA log, {day(bill.on_hand.at)}</span>
    </p>
  {/if}
  {#if showCraft && bill.cards.length}
    <ul class="brewcraft">
      {#each bill.cards as c (c.name)}
        <li>
          <span class="qty">{c.need}</span>
          <span class="brewcraftname">{c.name}</span>
          <span class="brewwc" title={c.rarity ?? 'no Arena rarity on file'}>{c.rarity ? RARITY[c.rarity] : '?'}</span>
          <span class="brewwcnote">{c.owned ? `you own ${c.owned} of ${c.in_draft}` : `${c.in_draft} in the draft`}</span>
        </li>
      {/each}
    </ul>
    <p class="note brewcraftnote">Owned means in another of your Historic, Pioneer or
      Modern decks, or in a list MTGA played. Cards you own but haven't put in a deck
      here can't be seen, so this is the most it could take.</p>
  {/if}
{:else if wildcards}
  <p class="brewbill bwbill">
    <span class="brewlabel">wildcards</span>
    {#each wc as p (p.letter)}<span class="brewwc" title={p.word}
      aria-label={`${p.n} ${p.word}`}>{p.n}{p.letter}</span>{/each}
    {#if !wc.length}<span class="brewwc">none</span>{/if}
    {#if wildcards.unknown}<span class="brewwcnote">· {wildcards.unknown} with no Arena rarity on file</span>{/if}
  </p>
{:else if price !== null}
  <p class="brewbill bwbill" class:bwover={over}>
    <span class="brewwc">{dollars(price)}</span>
    {#if budget !== null}<span class="brewwcnote">of</span><span class="brewwc">{dollars(budget)}</span>
      <span class="brewwcnote">{over ? `· ${dollars(price - budget)} over your budget` : '· your budget'}</span>
    {:else}<span class="brewwcnote">paper price, no budget set</span>{/if}
    <!-- One item of the row's wrap, so the count never parts from its words
         (screenshot-caught: "· 3" ending a line, "cards you own" the next). -->
    {#if owned !== null}<span><span class="brewwc">{owned}</span>
      <span class="brewwcnote">{owned === 1 ? 'card' : 'cards'} you own</span></span>{/if}
  </p>
{:else}
  <p class="brewunset">No price yet.</p>
{/if}
