<!--
  BrewStripBar -- the one line pinned over the conversation (brew-merge M8):
  the numbers that matter for this frame, then what can be done.

    63 of 100 · 22 lands · ✎ 5 waiting · $68 of $100 · bracket 2   [Draft ▸] [Build the rest]

  The numbers are `BrewState.strip`, picked and ordered by the ENGINE per
  frame -- Commander: count, lands, waiting, bill, bracket; 60-card: count,
  lands, win cons, side or wishboard, wildcards or bill -- and drawn as they
  come. This file never decides which numbers a frame shows; it only sets a
  label before or after its number (`stripWords`) and colours a tone.

  The actions, by what the build needs next:
    Draft ▸          always: the drawer with the plan, packages and bill
    Build the rest   while slots are empty (`empty` > 0): one turn fills them
                     all as one pencilled batch (M2)
    Apply to your deck  when full, for a brew of one of the member's decks
                     (brew-apply D38; today's rule, moved here)
    Stop             while a turn runs; a turn stopped partway pencils nothing
                     (D10), so it is always safe
  While a Build-the-rest turn runs, the numbers give way to "filling 37
  slots… 0:41" after the count: the one thing worth reading for that minute.

  Props
    st        BrewState
    busy      a turn is streaming
    filling   slots a Build-the-rest turn is filling, or null
    waited    seconds since the turn started
    drawer    'closed' | 'open' | 'pinned'
    locked    a turn or an edit is running (Apply waits too)
    ondraft / onfill / onstop
    onstate   the BrewState an Apply answers with
-->
<script lang="ts">
  import BrewApply from './BrewApply.svelte'
  import { clock, stripWords } from '../../lib/brew'
  import { titleCase } from '../../lib/util'
  import type { BrewState } from '../../lib/types'

  let { st, busy, filling = null, waited = 0, drawer, locked = false, ondraft, onfill, onstop,
        onstate, draftBtn = $bindable(null) }: {
    st: BrewState
    busy: boolean
    filling?: number | null
    waited?: number
    drawer: 'closed' | 'open' | 'pinned'
    locked?: boolean
    ondraft: () => void
    onfill: () => void
    onstop: () => void
    onstate: (s: BrewState) => void
    /** The Draft button, so closing the drawer can hand focus back to it. */
    draftBtn?: HTMLButtonElement | null
  } = $props()

  const items = $derived(st.strip)
  const empty = $derived(st.empty)
  const shown = $derived(filling !== null ? items.filter(i => i.key === 'count') : items)

  let applying = $state(false)
  let bar = $state<HTMLElement | null>(null)
  $effect(() => {
    if (!applying) return
    const down = (e: PointerEvent) => { if (bar && !bar.contains(e.target as Node)) applying = false }
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') applying = false }
    document.addEventListener('pointerdown', down)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('pointerdown', down)
      document.removeEventListener('keydown', key)
    }
  })
</script>

<div class="bwstrip" bind:this={bar} role="group" aria-label="Where the build is">
  <p class="bwnums">
    {#each shown as it, i (it.key)}
      {#if i}<span class="bwdot" aria-hidden="true">·</span>{/if}<span
        class="bwc {it.tone ?? ''}">{#each stripWords(it) as w, j (j)}{#if w.n}<b>{w.t}</b>{:else}{w.t}{/if}{/each}</span>
    {/each}
    {#if filling !== null}
      {#if shown.length}<span class="bwdot" aria-hidden="true">·</span>{/if}<span class="bwrun"
        role="status">filling {filling} {filling === 1 ? 'slot' : 'slots'}… <b>{clock(waited)}</b></span>
    {/if}
  </p>
  <span class="bwacts">
    <button class="btn bwdraft" class:on={drawer !== 'closed'} type="button" bind:this={draftBtn}
            aria-expanded={drawer !== 'closed'} aria-controls="brew-drawer"
            onclick={ondraft}>Draft ▸</button>
    {#if busy}
      <!-- Stop is SAFE: write tools are applied at the END of a turn (D10), so
           a turn stopped partway has pencilled nothing in. -->
      <button class="btn" type="button" onclick={onstop}>Stop</button>
    {:else if empty > 0}
      <button class="btn primary" type="button" disabled={locked} onclick={onfill}
              title="One turn that fills the {empty} empty {empty === 1 ? 'slot' : 'slots'} around the plan"
        >Build the rest</button>
    {:else if st.original}
      <button class="btn primary" class:on={applying} type="button" disabled={locked}
              aria-expanded={applying} title="Make {titleCase(st.original.name)} this draft"
              onclick={() => (applying = !applying)}>Apply to your deck</button>
    {/if}
  </span>
  {#if applying && st.original}
    <div class="bwpanel" role="region" aria-label="Apply to your deck">
      <BrewApply id={st.deck.id} {onstate} onclose={() => (applying = false)} />
    </div>
  {/if}
</div>
