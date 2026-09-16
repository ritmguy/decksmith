<script lang="ts">
  import { nice } from '../lib/util'
  import { askbus } from '../lib/askbus.svelte'
  import CardListShape from './CardListShape.svelte'
  import TableShape from './TableShape.svelte'
  import BandsShape from './BandsShape.svelte'
  import type { BandsPayload, CardsPayload, Finding, TablePayload } from '../lib/types'

  let { f, isNew = false, llm = false }:
    { f: Finding; isNew?: boolean; llm?: boolean } = $props()
  const p = $derived(f.payload ?? {})
  const hasBody = $derived(
    (p.cards?.length ?? 0) + (p.rows?.length ?? 0) + (p.bullets?.length ?? 0) > 0)
  // D5: the chip is the word a player acts on, in Chris's voice. The engine's
  // own code (`PLAN_UNSUPPORTED`) used to sit in this slot, in mono, as the
  // most emphasised thing on the row; it is provenance, so it moves into the
  // body as one. The 3px rail keeps the hue, the word carries the signal.
  const CHIP: Record<string, { cls: string; word: string }> = {
    error: { cls: 'fix', word: 'fix this' },
    warn: { cls: 'look', word: 'worth a look' },
    info: { cls: 'note', word: 'note' },
  }
  const chip = $derived(CHIP[f.severity] ?? CHIP.info)
  let open = $state(f.severity === 'error')
</script>

<!-- Every finding opens now, not only those carrying evidence: the body always
     holds the provenance line, and with the advisor present the Explain
     affordance -- which "plan unsupported", the deck's biggest problem, used
     to lack because it had no cards to show (5a finding 17). -->
<details class="finding" data-sev={f.severity} bind:open>
  <summary class="f-top">
    <span class="chip {chip.cls}">{chip.word}</span>
    <span class="claim">{f.claim}
      {#if p.note && !hasBody}<span class="note">{p.note}</span>{/if}
    </span>
    {#if isNew}<span class="new">new</span>{/if}
    <span class="chev">▶</span>
  </summary>
  <div class="f-body">
    {#if hasBody}
      <!-- The cast sits ON the `kind` check because that check is the only
           thing that proves the shape. `payload` is polymorphic by design and
           the compiler cannot follow a runtime switch; putting the assertion
           anywhere else would be asserting something nothing had tested. -->
      {#if f.kind === 'card_list'}<CardListShape p={p as CardsPayload} />
      {:else if f.kind === 'table'}<TableShape p={p as unknown as TablePayload} />
      {:else if f.kind === 'bands'}<BandsShape p={p as unknown as BandsPayload} />
      {:else if p.bullets}
        <ul class="bullets">{#each p.bullets as b}<li>{b}</li>{/each}</ul>
      {/if}
      {#if p.note}<p class="note">{p.note}</p>{/if}
    {/if}
    <div class="f-foot">
      <!-- `check:`, not `engine:` (first-look). D5 put the code here as
           provenance and that stands; the word changed because to a Magic
           player an engine is a card engine, and "engine: combo one away"
           read as a remark about the deck. The guide calls it the check. -->
      <span class="prov">check: {nice(f.code).toLowerCase()}</span>
      {#if llm}
        <!-- Parks the question for the Ask tab, which FILLS its box with it
             and waits for Ask (D2). It lands in front of the reader now, so it
             is written in their words: the code in lower case, as above. -->
        <button class="listtoggle explain"
                onclick={() => (askbus.pending =
                  `Explain the "${nice(f.code).toLowerCase()}" finding — ${f.claim} — and what I should do about it.`)}>
          Explain this →</button>
      {/if}
    </div>
  </div>
</details>
