<!--
  BrewGuideStrip -- the status bar: where the build is, read off the deck's
  own state, pinned above both panes (D32):

    64 of 60 cards · 19 lands · 4 win cons · 8 cards · 45 spells in 9 packages
    · thesis set · 15 changed since start · ✎ 4 waiting

  A guidestone, never a gate (D5: "The phases are great and should be
  guidestones, but not containers"). So it is data in plain words with no
  next-step button, and only ONE number ever takes a colour: the size, when
  the main deck is not its target or a Bo3 sideboard is not 15 (D33). Over
  60 is legal in constructed; the colour says "not what you aimed for".

  Each part is a chip that opens what lies behind its number, in one panel
  under the bar -- brew 218's numbers did not explain themselves, and reading
  the lands behind "19 lands" meant scrolling the draft to find them. One
  panel at a time; Esc or a tap outside closes it. It overlays the page
  rather than pushing it down, so opening one moves nothing under the reader.

  Apply sits at the bar's end, outside the chips (brew-apply D38): the one
  thing on it that DOES something, so it is a button and not a chip, and on
  a phone it stays put while the chips scroll under it. It shows only for a
  brew of one of the person's decks, and opens in the same panel.

  Props
    st          the BrewState (guide, packages, batches, thesis, wincons)
    onseebatch  the conversation's "see it in the draft"
    onstate     the BrewState an Apply answers with
    locked      a turn or an edit is running: Apply waits too
-->
<script lang="ts">
  import { guideParts, isLand, isOpen, isStruck, waiting, type GuideKey } from '../../lib/brew'
  import { plural, titleCase } from '../../lib/util'
  import BrewApply from './BrewApply.svelte'
  import type { BrewBatch, BrewState } from '../../lib/types'

  let { st, onseebatch, onstate, locked = false }: {
    st: BrewState
    onseebatch: () => void
    onstate: (s: BrewState) => void
    locked?: boolean
  } = $props()

  const g = $derived(st.guide)
  const pencil = $derived(waiting(st.batches))
  const parts = $derived(guideParts(g, st.bo, !!st.thesis.intent?.trim(),
                                    st.thesis.win_cons.length > 0, pencil))

  // One sentence, numbers in the data face (UI revamp Stage 4): "60 of 60
  // cards · 19 lands · 4 win cons · 8 cards · …". It was six bordered mono
  // chips of one weight; each part is still a button that opens its panel.
  const segs = (t: string) => t.split(/(\d+)/).filter(Boolean).map(x => ({ t: x, n: /^\d+$/.test(x) }))

  let open = $state<GuideKey | 'apply' | null>(null)
  let bar = $state<HTMLElement | null>(null)
  // The panel sits under the chip that opened it where it fits, and against
  // the bar's right edge where it does not; full width on a phone (CSS).
  let left = $state(0)

  function toggle(k: GuideKey | 'apply', e: MouseEvent) {
    if (open === k) { open = null; return }
    open = k
    const chip = e.currentTarget as HTMLElement
    const host = bar?.getBoundingClientRect()
    const r = chip.getBoundingClientRect()
    left = host ? Math.max(0, Math.min(r.left - host.left, host.width - 448)) : 0
  }

  // Esc, or a tap anywhere outside the bar and its panel, closes it.
  $effect(() => {
    if (!open) return
    const down = (e: PointerEvent) => { if (bar && !bar.contains(e.target as Node)) open = null }
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') open = null }
    document.addEventListener('pointerdown', down)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('pointerdown', down)
      document.removeEventListener('keydown', key)
    }
  })

  // ------------------------------------------------- what each panel says

  // The batches, numbered as the conversation numbers them: 1, 2, 3 in the
  // order the build made them, not their database ids.
  const order = $derived(new Map([...st.batches].sort((a, b) => a.id - b.id).map((b, i) => [b.id, i + 1])))
  const lines = (b: BrewBatch) => [
    ...b.add.filter(c => !isStruck(b, c)).map(c => ({ sign: '+', ...c })),
    ...b.remove.filter(c => !isStruck(b, c)).map(c => ({ sign: '−', ...c })),
  ]
  const openBatches = $derived(st.batches.filter(isOpen).sort((a, b) => a.id - b.id))

  const sizeLine = (have: number, aim: number) =>
    have === aim ? 'On target.' : have > aim ? `${have - aim} over ${aim}.` : `${aim - have} short of ${aim}.`

  const main = $derived(st.packages.flatMap(p => p.cards).filter(c => c.zone === 'main'))
  const lands = $derived(main.filter(isLand).sort((a, b) => b.qty - a.qty || a.name.localeCompare(b.name)))
  const spells = $derived(st.packages
    .map(p => ({ name: p.name, n: p.cards.filter(c => c.zone === 'main' && !isLand(c))
                                    .reduce((s, c) => s + c.qty, 0) }))
    .filter(p => p.n > 0))
  const pct = (p: number | undefined) => `${Math.round((p ?? 0) * 100)}%`

  const thesisRows = $derived([
    ['intent', !!st.thesis.intent?.trim()],
    ['how it wins', st.thesis.win_cons.length > 0],
    ['colours', !!st.thesis.colours?.trim()],
    ['its place in the field', !!st.thesis.field?.trim()],
    ['notes', !!st.thesis.notes?.trim()],
  ] as const)
</script>

<div class="brewguide" bind:this={bar} aria-label="Where the build is" role="group">
  <div class="brewgrow">
  <div class="brewgchips">
    {#each parts as p, i (p.key)}
      {#if i}<span class="brewgsep" aria-hidden="true">·</span>{/if}<button
              class="brewgchip" class:off={p.off} class:on={open === p.key} type="button"
              aria-expanded={open === p.key} aria-controls={open === p.key ? 'brew-gpanel' : undefined}
              onclick={e => toggle(p.key, e)}>{#each segs(p.text) as s}{#if s.n}<span
                class="n">{s.t}</span>{:else}{s.t}{/if}{/each}</button>
    {/each}
  </div>
  {#if st.original}
    <!-- The one accent button on the bar (Stage 4): the thing on it that
         DOES something. -->
    <button class="btn primary brewapplybtn" class:on={open === 'apply'} type="button" disabled={locked}
            aria-expanded={open === 'apply'} aria-controls={open === 'apply' ? 'brew-gpanel' : undefined}
            title="Make {titleCase(st.original.name)} this draft"
            aria-label="Apply to {titleCase(st.original.name)}"
            onclick={e => toggle('apply', e)}>Apply<span class="brewapplyto">{' '}to your deck</span></button>
  {/if}
  </div>

  {#if open}
    <div class="brewgpanel" id="brew-gpanel" role="region" aria-label="About this number"
         style:--gp-left="{left}px">
      {#if open === 'apply'}
        <BrewApply id={st.deck.id} {onstate} onclose={() => (open = null)} />
      {:else if open === 'size'}
        <p>{sizeLine(g.main, g.size)}{#if st.bo === 3}{' '}Sideboard {g.side} of {g.sideboard}:
          {sizeLine(g.side, g.sideboard).toLowerCase()}{:else if g.side}{' '}Wishboard {g.side}
          of up to {g.sideboard}, for cards fetched from outside the
          game{g.side > g.sideboard ? `: ${g.side - g.sideboard} over what Arena allows` : ''}.{/if}</p>
        {#each openBatches as b (b.id)}
          {@const ls = lines(b)}
          {#if ls.length}
            <p class="brewgsub">Batch {order.get(b.id)}, pencilled:
              {#each ls as c, i (c.sign + c.oracle_id + c.zone)}{i ? ' · ' : ''}<span
                class="brewgline">{c.sign}{c.qty} {c.name}{c.zone === 'side' ? ' (side)' : ''}</span>{/each}</p>
          {/if}
        {/each}
      {:else if open === 'lands'}
        {#if lands.length}
          <ul class="brewglist">
            {#each lands as c (c.oracle_id)}<li><span class="qty">{c.qty}</span> {c.name}</li>{/each}
          </ul>
        {:else}<p>No lands in the main deck yet.</p>{/if}
      {:else if open === 'wincons'}
        {#if st.thesis.win_cons.length}
          <ul class="brewglist wins">
            {#each st.thesis.win_cons as w, i (i)}
              <!-- One card a line: a name can hold a comma ("Mendicant Core,
                   Guidelight"), so a comma-separated run of them is ambiguous. -->
              <li>{w.text}{#each w.cards as c (c.oracle_id)}<span class="brewgcards" class:lost={!!c.lost}
                >{c.lost ? `⚠︎ ${c.name} — ${c.lost}` : `${c.copies} ${c.name}`}</span>{/each}</li>
            {/each}
          </ul>
        {:else}<p>The thesis doesn't say how the deck wins yet.</p>{/if}
        {#if st.wincons.filed.length}
          <p class="brewgsub">Also filed as a win condition: {st.wincons.filed.map(c => `${c.copies} ${c.name}`).join(' · ')}</p>
        {/if}
        {#if st.wincons.cards}
          <p class="brewgsub">At least one seen by turn 4: {pct(st.wincons.p_by_turn['4'])} ·
            turn 6: {pct(st.wincons.p_by_turn['6'])} · turn 8: {pct(st.wincons.p_by_turn['8'])}</p>
        {/if}
      {:else if open === 'spells'}
        {#if spells.length}
          <ul class="brewglist">
            {#each spells as p (p.name)}<li><span class="qty">{p.n}</span> {p.name}</li>{/each}
          </ul>
        {:else}<p>No spells in the main deck yet.</p>{/if}
      {:else if open === 'thesis'}
        <ul class="brewglist">
          {#each thesisRows as [label, set] (label)}
            <li><span class="qty">{set ? '✓' : '—'}</span> {label}{set ? '' : ': not written yet'}</li>
          {/each}
        </ul>
      {:else if open === 'drift' && g.drift}
        {@const ins = g.drift.in.reduce((s, c) => s + c.qty, 0)}
        {@const outs = g.drift.out.reduce((s, c) => s + c.qty, 0)}
        <!-- `from` is the engine's own words for the baseline (D31): "start:
             <deck> (13 Oct)" or "checkpoint: <label>". -->
        <p class="brewgfrom">Measured from the {g.drift.from}</p>
        <p class="brewgsub">{plural(g.drift.changed, 'card')} changed · +{ins} in · −{outs} out</p>
        <div class="brewgdrift">
          <div>
            <p class="brewlabel">came in</p>
            {#if g.drift.in.length}
              <ul class="brewglist">{#each g.drift.in as c (c.name + c.zone)}<li><span class="qty">+{c.qty}</span>
                {c.name}{#if c.zone === 'side'} <span class="tag">side</span>{/if}</li>{/each}</ul>
            {:else}<p class="brewgsub">nothing</p>{/if}
          </div>
          <div>
            <p class="brewlabel">went out</p>
            {#if g.drift.out.length}
              <ul class="brewglist">{#each g.drift.out as c (c.name + c.zone)}<li><span class="qty">−{c.qty}</span>
                {c.name}{#if c.zone === 'side'} <span class="tag">side</span>{/if}</li>{/each}</ul>
            {:else}<p class="brewgsub">nothing</p>{/if}
          </div>
        </div>
      {:else if open === 'waiting'}
        {#each openBatches as b (b.id)}
          {@const ls = lines(b)}
          {#if ls.length}
            <p class="brewgsub">Batch {order.get(b.id)}</p>
            <ul class="brewglist">
              {#each ls as c (c.sign + c.oracle_id + c.zone)}<li><span class="qty">{c.sign}{c.qty}</span>
                {c.name}{#if c.zone === 'side'} <span class="tag">side</span>{/if}</li>{/each}
            </ul>
          {/if}
        {/each}
        <p><button class="archbtn" type="button" onclick={() => { open = null; onseebatch() }}
          >see it in the draft</button></p>
      {/if}
    </div>
  {/if}
</div>
