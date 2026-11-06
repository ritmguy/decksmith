<!--
  BrewDrawer -- the draft, one press away (brew-merge M8). It replaced the
  right-hand pane: the conversation is the page now, and the draft is what
  the member checks, not what they read.

  On top, what a returning player needs at a glance: the plan in a line or
  two with its turn odds, the commander, the packages (one line each,
  opening to their cards with strike), the band chips, and the bill. Folded
  under it, what is opened on purpose: the seed card's job readings (D14),
  the plan in full to edit, every batch with reopen (D5), the overruled risks
  (D13), the settings, and the deck page.

  Three states, chosen by the workspace: closed (the default), open (over
  the chat; a full-width sheet on a phone) and pinned (beside the chat, at
  72rem and wider, remembered per browser). Pin is offered only where it can
  hold.

  The band chips are `BrewState.bands` (brew-merge E2), the deck page's own
  numbers: Commander, lands, ramp and avg cost against their bands, any other
  strip number off its band (mana sources, tutors, salt), and the roles the
  role budget finds outside theirs; 60-card, the same against the draft's own
  archetype once the matcher places it. `bands_source` says what they were
  measured against, under them. Blue below, amber above (M1: direction, not
  judgement); typical stays plain. Until E2 they came from a second read of
  the deck page, which also offered a "nearest archetype" chip for a 60-card
  draft the matcher had not placed; that one went with it (Stage B).

  Props
    st, fmtName
    mode        'open' | 'pinned'
    wide        the screen can hold a pinned drawer
    busy        a turn is streaming: edits wait
    locked      a turn or an edit is running
    pending     the draft edit in flight
    fresh       risks raised in the turn just streamed
    onstrike / onreopen / onsettings / onthesis / onpin / onclose
-->
<script lang="ts">
  import { tick } from 'svelte'
  import CardModal from '../CardModal.svelte'
  import Pips from '../Pips.svelte'
  import BrewPackages from './BrewPackages.svelte'
  import BrewBill from './BrewBill.svelte'
  import BrewJob from './BrewJob.svelte'
  import BrewThesis from './BrewThesis.svelte'
  import BrewBatches from './BrewBatches.svelte'
  import BrewRisks from './BrewRisks.svelte'
  import BrewSettings from './BrewSettings.svelte'
  import { link } from '../../lib/router.svelte'
  import { winOdds, type Row } from '../../lib/brew'
  import type { BrewPatch, ThesisPatch } from '../../lib/api'
  import type { BrewBand, BrewState } from '../../lib/types'

  let { st, fmtName = '', mode, wide, busy, locked, pending = '', fresh = [],
        onstrike, onreopen, onsettings, onthesis, onpin, onclose }: {
    st: BrewState
    fmtName?: string
    mode: 'open' | 'pinned'
    wide: boolean
    busy: boolean
    locked: boolean
    pending?: string
    fresh?: number[]
    onstrike: (r: Row) => void
    onreopen: (batch: number) => void
    onsettings: (p: BrewPatch) => void
    onthesis: (p: ThesisPatch) => Promise<boolean>
    onpin: () => void
    onclose: () => void
  } = $props()

  const commander = $derived(st.frame === 'commander')
  const count = $derived(st.strip.find(i => i.key === 'count') ?? null)

  // The plan in one line: the cards it wins with, as "Kappa Cannoneer (4)",
  // one that has left the deck flagged -- the thesis pane's own words.
  const winCards = $derived.by(() => {
    const seen = new Map<string, { name: string; copies: number; lost: string | null }>()
    for (const w of st.thesis.win_cons)
      for (const c of w.cards) if (!seen.has(c.oracle_id)) seen.set(c.oracle_id, c)
    for (const c of st.wincons.filed)
      if (!seen.has(c.oracle_id)) seen.set(c.oracle_id, { ...c, lost: null })
    return [...seen.values()]
  })
  const odds = $derived(st.wincons.cards ? winOdds(st.wincons.p_by_turn) : '')

  // ------------------------------------------------------------ the bands
  // Lands and avg cost always show, and ramp on Commander (a 60-card deck
  // rarely runs any); anything else only when it is off its band, so the
  // drawer names what to look at rather than every number.
  type Chip = BrewBand & { dir: 'lo' | 'hi' | null }
  const always = $derived(commander ? ['lands', 'ramp', 'avg_mv'] : ['lands', 'avg_mv'])
  // An average reads to one place, as the deck page's strip prints it; a
  // count is whole.
  const num = (key: string, v: number) => key === 'avg_mv' ? v.toFixed(1) : String(Math.round(v))
  const range = (c: Chip) => `${num(c.key, c.low)}–${num(c.key, c.high)}`
  const chips = $derived((st.bands ?? [])
    .map((b): Chip => ({ ...b, dir: b.status === 'low' ? 'lo' : b.status === 'high' ? 'hi' : null }))
    .filter(c => c.dir || always.includes(c.key)))
  const against = $derived(commander ? 'Against other Commander decks'
    : `Against ${fmtName || 'the field'}`)

  // The job readings belong to a CARD (D14): the seed card, or a reading begun.
  const jobCard = $derived(st.thesis.job?.card ?? st.seed?.card ?? null)
  const raised = $derived(st.risks.some(r => !!r.reraised_at || fresh.includes(r.id)))

  // The commander opens in the card viewer, like every name in a brew.
  let viewing = $state<{ i: number; from: HTMLElement | null } | null>(null)
  const cmdRefs = $derived(st.commander.map(c => ({ oracle_id: c.oracle_id, name: c.name, mana_cost: null })))

  // Open over the chat: focus moves in, so a keyboard reader lands on it.
  let closeBtn = $state<HTMLButtonElement | null>(null)
  $effect(() => {
    if (mode === 'open') tick().then(() => closeBtn?.focus())
  })
</script>

<aside class="bwdrawer {mode}" id="brew-drawer" aria-label="The draft">
  <div class="bdh">
    <h2>The draft</h2>
    {#if count}<span class="bdcount"><span class="n">{count.value}</span>{#if count.of}/<span
      class="n">{count.of}</span>{/if}</span>{/if}
    <span class="sp"></span>
    {#if wide}
      <button class="btn bdbtn" type="button" aria-pressed={mode === 'pinned'} onclick={onpin}
              title={mode === 'pinned' ? 'Let it close over the chat again' : 'Keep it beside the chat on this screen'}
        >{mode === 'pinned' ? 'Unpin' : 'Pin'}</button>
    {/if}
    <button class="btn bdbtn" type="button" bind:this={closeBtn} aria-label="Close the draft"
            onclick={onclose}>✕</button>
  </div>
  {#if busy}<p class="brewquiet">Edits wait until the AI has answered.</p>{/if}

  <section class="bdsec" aria-labelledby="bd-plan">
    <h3 class="bdk" id="bd-plan">Plan</h3>
    {#if st.thesis.intent}<p class="bdplan">{st.thesis.intent}</p>
    {:else}<p class="brewunset">No plan yet. The AI writes it as you talk; you can
      write it yourself under "The plan in full".</p>{/if}
    {#if winCards.length}
      <p class="bdwins">Wins with {#each winCards as c, i (c.name)}{i ? ', ' : ''}{#if c.lost}<span
        class="bdlost">⚠&#xFE0E; {c.name} ({c.lost})</span>{:else}{c.name} (<span
        class="n">{c.copies}</span>){/if}{/each}.{#if odds}{' '}A win con seen by {odds}.{/if}</p>
    {:else if st.thesis.win_cons.length}
      <p class="bdwins">{st.thesis.win_cons.map(w => w.text).join(' ')}</p>
    {/if}
  </section>

  {#if st.commander.length}
    <section class="bdsec" aria-labelledby="bd-cmd">
      <h3 class="bdk" id="bd-cmd">Commander</h3>
      {#each st.commander as c, i (c.oracle_id)}
        <div class="bdcmd">
          <button class="brewcname" type="button" aria-haspopup="dialog"
                  onclick={e => (viewing = { i, from: e.currentTarget as HTMLElement })}>{c.name}</button>
          <Pips identity={c.identity} />
        </div>
      {/each}
    </section>
  {/if}

  <section class="bdsec" aria-labelledby="bd-pk">
    <h3 class="bdk" id="bd-pk">By package</h3>
    <BrewPackages packages={st.packages} batches={st.batches} disabled={locked} {pending} {onstrike} />
  </section>

  {#if chips.length}
    <section class="bdsec" aria-labelledby="bd-band">
      <h3 class="bdk" id="bd-band">{against}</h3>
      <p class="bdchips">
        {#each chips as c (c.key)}
          <span class="bdchip {c.dir ?? ''}">{c.label} <b>{num(c.key, c.value)}</b>{#if c.dir}{' '}<span
            aria-hidden="true">{c.dir === 'lo' ? '▼' : '▲'}</span><span class="vh">{c.dir === 'lo'
            ? 'below' : 'above'}</span> <span class="n">{range(c)}</span>{/if}</span>
        {/each}
      </p>
      {#if st.bands_source}<p class="note bdpop">{st.bands_source}</p>{/if}
    </section>
  {/if}

  <section class="bdsec" aria-labelledby="bd-bill">
    <h3 class="bdk" id="bd-bill">{st.wildcards ? 'Wildcards' : 'Bill'}</h3>
    <BrewBill wildcards={st.wildcards} bill={st.bill} price={st.price} budget={st.budget}
              owned={st.owned} />
  </section>

  <div class="bdmore">
    {#if jobCard || st.thesis.job}
      <details><summary>What {jobCard ?? 'the seed card'} does here</summary>
        <BrewJob job={st.thesis.job} card={jobCard} disabled={locked} onsave={job => onthesis({ job })} />
      </details>
    {/if}
    <details><summary>The plan in full</summary>
      <BrewThesis thesis={st.thesis} wincons={st.wincons} disabled={locked} onsave={onthesis}
                  {commander} />
    </details>
    {#if st.batches.length}
      <details><summary>Batches <span class="n">{st.batches.length}</span></summary>
        <BrewBatches batches={st.batches} disabled={locked} {pending} {onreopen} />
      </details>
    {/if}
    {#if st.risks.length}
      <!-- Open by itself when one came back: it came back because the deck
           moved, and that is the one thing in here that shouldn't wait. -->
      <details open={raised}><summary>Risks you overruled <span class="n">{st.risks.length}</span></summary>
        <BrewRisks risks={st.risks} {fresh} />
      </details>
    {/if}
    <details><summary>Settings</summary>
      <BrewSettings frame={st.frame} bo={st.bo} effort={st.effort} status={st.status} side={st.side}
                    budget={st.budget} bracket={st.bracket}
                    prefer_owned={st.prefer_owned}
                    disabled={locked} {pending} onchange={onsettings} />
    </details>
    <p class="bddeck"><a href="/deck/{st.deck.id}" use:link>Open the deck page</a>
      <span class="note">the full audit, the export and the card list</span></p>
  </div>
</aside>

{#if viewing}
  <CardModal cards={cmdRefs} index={viewing.i} group="commander"
             onIndex={i => viewing && (viewing = { ...viewing, i })}
             onClose={() => { const f = viewing?.from; viewing = null; f?.focus?.() }} />
{/if}
