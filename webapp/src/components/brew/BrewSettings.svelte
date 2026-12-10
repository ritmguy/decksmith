<!--
  BrewSettings -- the three things a build carries that are not cards: Bo1 or
  Bo3 (D8), how hard the AI thinks (D12, default high), and whether the deck
  is finished.

  "Finished" is not a lock (D5 says nothing is). It is the switch the deck
  page's audit reads: while a brew is a draft and its main deck is short of
  the format's size, the size and land-count findings are held back, so a
  16-card core does not read "44 cards short, no lands".

  Bo3 -> Bo1 with a sideboard built is a QUESTION, not a switch (brew-polish
  4d). Bo1 keeps at most a 7-card wishboard (plans/brew-import.md D53), so a
  board that fits simply stays; a bigger one is work, and there is no undo in
  this app, so the switch asks "clear the 15?" in place, and either answer
  goes to Bo1. Clearing saves a version first (server side), so even a yes
  can be walked back from the deck page's history.

  Frame-aware since brew-merge (M1, M9): a Commander brew has no games
  setting -- the server refuses `bo` there -- and sets its budget, its target
  bracket and whether to prefer cards the member owns instead. Budget and
  bracket are HARD limits on Build the rest and soft on cards the member
  asks for (M9), which is what the notes under them say. Effort starts at
  medium for Commander and high for 60-card (M10), changeable here.
-->
<script lang="ts">
  import type { BrewPatch, Effort } from '../../lib/api'
  import { plural } from '../../lib/util'
  import { BRACKETS, WISHBOARD } from '../../lib/brew'
  import type { BrewFrame } from '../../lib/types'
  import { market } from '../../lib/money.svelte'

  let { frame = 'constructed', bo, effort, status, side = 0, budget = null, bracket = null,
        prefer_owned = false, disabled, pending = '', onchange }: {
    frame?: BrewFrame
    /** Commander only: the pod's budget in dollars, null for none. */
    budget?: number | null
    /** Commander only: the target, and the bracket the draft reads as now. */
    bracket?: { target: number | null; detected: string | null } | null
    prefer_owned?: boolean
    bo: 1 | 3
    effort: Effort
    status: 'draft' | 'done'
    /** Sideboard cards in the draft now. */
    side?: number
    disabled: boolean
    /** The setting being saved, by its field name. */
    pending?: string
    onchange: (p: BrewPatch) => void
  } = $props()

  const EFFORTS: Effort[] = ['low', 'medium', 'high']

  // Open while the person decides what Bo1 does to the sideboard. Bo1 keeps up
  // to WISHBOARD cards for wishes (D53), so only a bigger board is a question.
  let asking = $state(false)
  function toBo1() {
    if (bo === 1) return
    if (side > WISHBOARD) asking = true
    else onchange({ bo: 1 })
  }
  function answer(clear: boolean) {
    asking = false
    onchange(clear ? { bo: 1, clear_side: true } : { bo: 1 })
  }

  // The budget box commits on Enter or leaving it, like every field edited
  // in place here (EditField's rules); an empty box is "no budget", not $0.
  // svelte binds a number input's value as a number, or null when empty.
  let money = $state<number | null>(null)
  $effect(() => { money = budget })
  function saveBudget() {
    const v = money === null || Number.isNaN(money) ? null : Math.max(0, Math.round(money))
    if (v !== budget) onchange({ budget: v })
  }
  const TARGETS = [null, 1, 2, 3, 4, 5] as const
</script>

<section class="brewsec" aria-labelledby="bs2-head">
  <div class="brewhead"><h3 id="bs2-head">Settings</h3><span class="line"></span></div>
  <div class="brewsettings">
    {#if frame === 'commander'}
    <label class="brewlabel" for="bs2-budget">budget</label>
    <div class="brewsetval">
      <span class="bsmoney">{market().symbol}<input id="bs2-budget" type="number" min="0" step="10" inputmode="numeric"
             bind:value={money} {disabled} placeholder="none"
             onkeydown={e => { if (e.key === 'Enter') { e.preventDefault(); saveBudget() } }}
             onblur={saveBudget} /></span>
      {#if pending === 'budget'}<span class="note">Saving…</span>{/if}
      <span class="note">For the whole deck. Build the rest stays inside it; a card you
        ask for can go over, and the AI says so once.</span>
    </div>

    <span class="brewlabel" id="bs2-bracket">bracket</span>
    <div class="brewsetval">
      <div class="segctl" role="group" aria-labelledby="bs2-bracket">
        {#each TARGETS as t (t)}
          <button type="button" aria-pressed={(bracket?.target ?? null) === t} {disabled}
                  title={t === null ? 'no target' : BRACKETS[t]}
                  onclick={() => (bracket?.target ?? null) !== t && onchange({ bracket: t })}
            >{t === null ? 'none' : t}</button>
        {/each}
      </div>
      <span class="note">{bracket?.target ? `${bracket.target}: ${BRACKETS[bracket.target]}. ` : ''}{bracket?.detected
        ? `The draft reads as ${bracket.detected} now.` : ''} Build the rest adds no Game
        Changer or two-card combo above the target.</span>
    </div>

    <span class="brewlabel">cards</span>
    <div class="brewsetval">
      <label class="bsowned"><input type="checkbox" checked={prefer_owned} {disabled}
             onchange={e => onchange({ prefer_owned: (e.currentTarget as HTMLInputElement).checked })} />
        Prefer cards I own</label>
    </div>
    {:else}
    <span class="brewlabel" id="bs2-bo">games</span>
    <div class="brewsetval">
      <div class="segctl" role="group" aria-labelledby="bs2-bo">
        <button type="button" aria-pressed={bo === 1} disabled={disabled || asking}
                onclick={toBo1}>Bo1</button>
        <button type="button" aria-pressed={bo === 3} disabled={disabled || asking}
                onclick={() => bo !== 3 && onchange({ bo: 3 })}>Bo3</button>
      </div>
      {#if asking}
        <div class="brewask" role="group" aria-label="What happens to the sideboard">
          <p>Bo1 keeps up to {WISHBOARD} sideboard cards, for cards that fetch from
            outside the game. Clear the {plural(side, 'sideboard card')}?</p>
          <div class="brewaskrow">
            <button class="btn" type="button" {disabled} onclick={() => answer(true)}
              >Clear {side === 1 ? 'it' : `the ${side}`}</button>
            <button class="btn" type="button" {disabled} onclick={() => answer(false)}
              >Keep {side === 1 ? 'it' : 'them'}</button>
            <button class="btn sm" type="button" onclick={() => (asking = false)}>Cancel</button>
          </div>
          <span class="note">Cleared cards are saved in the deck's history first. Kept
            ones stay in the list; past {WISHBOARD}, the bar marks it.</span>
        </div>
      {:else}
        <span class="note">{bo === 1
          ? `No sideboarding: the main deck answers the field alone. Up to ${WISHBOARD} cards on the side for wishes, like Karn's.`
          : 'A 15-card sideboard, built last.'}</span>
      {/if}
    </div>
    {/if}

    <span class="brewlabel" id="bs2-effort">effort</span>
    <div class="brewsetval">
      <div class="segctl" role="group" aria-labelledby="bs2-effort">
        {#each EFFORTS as e (e)}
          <button type="button" aria-pressed={effort === e} {disabled}
                  onclick={() => effort !== e && onchange({ effort: e })}>{e}</button>
        {/each}
      </div>
      <span class="note">How long the AI thinks before it answers.</span>
    </div>

    <span class="brewlabel">status</span>
    <div class="brewsetval">
      <span class="brewstatus">{status === 'done' ? 'finished' : 'draft'}</span>
      <!-- Changing status re-audits the deck (seconds on a cold cache), so
           the button says so. -->
      <button class="btn" class:waiting={pending === 'status'} type="button" {disabled}
              aria-busy={pending === 'status'}
              onclick={() => onchange({ status: status === 'done' ? 'draft' : 'done' })}
        >{pending === 'status' ? 'Checking the deck…'
          : status === 'done' ? 'Back to a draft' : 'Mark finished'}</button>
      <span class="note">{status === 'done'
        ? 'Every check runs on it now, size and lands included.'
        : 'While it is a draft, the deck page holds back the size and land-count checks.'}</span>
    </div>
  </div>
</section>
