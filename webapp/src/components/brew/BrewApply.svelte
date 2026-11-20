<!--
  BrewApply -- "Apply to <the deck it came from>" (brew-apply D38-D41).

  Every start from a deck was a copy and nothing went back; Chris foresaw
  "1 imported Main list deck and Brew making 10 copies". This makes the
  original's list the brew's list. It asks first, because it writes over
  somebody's main deck: on open it reads what Apply WOULD do (changing
  nothing), and only the button writes.

    normal     what the original's list becomes (+N −N), what a Bo1 build
               leaves alone, what is pencilled and goes with it, and that the
               old list is saved first
    matches    the original already holds this list: nothing to apply
    conflict   the original moved since the brew last matched it: what moved
               THERE, which Apply would undo, with "Overwrite anyway"
    applied    done, with a link to the original

  Pencilled cards go with it and are kept (D39, changed 2026-10-14): nothing
  keeps a batch except a message, so refusing would cost a model turn.

  The same panel in the workspace's status bar and on the brew's deck page.

  Props
    id        the brew's deck id
    onstate   the BrewState the POST answers with (the workspace swaps it in)
    onclose   the parent hides the panel
-->
<script lang="ts">
  import { applyBrew, applyPreview } from '../../lib/api'
  import { link } from '../../lib/router.svelte'
  import { plural, titleCase } from '../../lib/util'
  import type { BrewApply, BrewState } from '../../lib/types'

  let { id, onstate, onclose }: {
    id: number
    onstate?: (s: BrewState) => void
    onclose: () => void
  } = $props()

  let a = $state<BrewApply | null>(null)
  let error = $state('')
  let busy = $state(false)

  // Read the preview when the brew CHANGES, not whenever this effect re-runs.
  // In the status bar `id` is `st.deck.id`, so the BrewState the POST answers
  // with re-ran it: the panel wiped "Applied." and re-read a preview that
  // now said "already matches", with Apply on offer again (Chris, 2026-10-14:
  // "after hitting apply, the dialog never goes away").
  let read: number | null = null
  $effect(() => {
    if (id === read) return
    read = id
    a = null
    error = ''
    applyPreview(id).then(p => (a = p)).catch(e => (error = String(e.message ?? e)))
  })

  async function go(force: boolean) {
    if (busy) return
    busy = true
    error = ''
    try {
      const s = await applyBrew(id, force)
      a = s.apply
      onstate?.(s)
    } catch (e: any) {
      error = String(e.message ?? e)
    } finally {
      busy = false
    }
  }

  const name = $derived(a ? titleCase(a.original.name) : '')
  const sum = (cs: { qty: number }[]) => cs.reduce((n, c) => n + c.qty, 0)
  const line = (w: BrewApply['waiting'][number]) =>
    `${w.sign === '+' ? '+' : '−'}${w.qty} ${w.name}${w.zone === 'side' ? ' (side)' : ''}`
</script>

{#snippet moves(ins: BrewApply['changes']['in'], outs: BrewApply['changes']['out'],
                inLabel: string, outLabel: string)}
  <div class="brewgdrift">
    <div>
      <p class="brewlabel">{inLabel}</p>
      {#if ins.length}
        <ul class="brewglist">{#each ins as c (c.name + c.zone)}<li><span class="qty">+{c.qty}</span>
          {c.name}{#if c.zone === 'side'}{' '}<span class="tag">side</span>{/if}</li>{/each}</ul>
      {:else}<p class="brewgsub">nothing</p>{/if}
    </div>
    <div>
      <p class="brewlabel">{outLabel}</p>
      {#if outs.length}
        <ul class="brewglist">{#each outs as c (c.name + c.zone)}<li><span class="qty">−{c.qty}</span>
          {c.name}{#if c.zone === 'side'}{' '}<span class="tag">side</span>{/if}</li>{/each}</ul>
      {:else}<p class="brewgsub">nothing</p>{/if}
    </div>
  </div>
{/snippet}

<div class="brewapply" role="region" aria-label="Apply to the deck this brew came from">
  {#if error}<p class="formmsg err">{error}</p>{/if}
  {#if !a}
    {#if !error}<p class="brewgsub">Reading the deck this brew came from…</p>{/if}
    <div class="brewapplyrow"><button class="btn" type="button" onclick={onclose}>Close</button></div>
  {:else if a.applied}
    <p><b>Applied.</b> {name} now holds this list. Its old list is kept in its versions.</p>
    <div class="brewapplyrow">
      <a class="btn" href="/deck/{a.original.id}" use:link>Open {name}</a>
      <button class="btn" type="button" onclick={onclose}>Close</button>
    </div>
  {:else if a.conflict}
    <p class="brewapplywarn"><b>{name} has changed</b> since this brew last matched
      it{a.conflict.from ? ` — ${a.conflict.from}` : ''}.</p>
    {#if a.conflict.from}
      <p class="brewgsub">Applying would undo what changed there:</p>
      {@render moves(a.conflict.in, a.conflict.out, `came in there`, `went out there`)}
    {:else}
      <p class="brewgsub">This brew has no record of the list it started from, so
        there's no telling what changed there.</p>
    {/if}
    <p class="brewgsub"><a href="/compare?a=deck:{a.original.id}&b=deck:{id}" use:link
      >Compare {name} with this brew</a></p>
    <div class="brewapplyrow">
      <button class="btn danger armed" type="button" disabled={busy} onclick={() => go(true)}
        >{busy ? 'Applying…' : 'Overwrite anyway'}</button>
      <button class="btn" type="button" disabled={busy} onclick={onclose}>Cancel</button>
    </div>
  {:else if !a.changed}
    <!-- Nothing to write, so nothing to press: an Apply here would change
         no card and save no version. -->
    <p>{name}'s list already matches this draft.</p>
    <div class="brewapplyrow">
      <a class="btn" href="/deck/{a.original.id}" use:link>Open {name}</a>
      <button class="btn" type="button" onclick={onclose}>Close</button>
    </div>
  {:else}
    <p><b>Apply to {name}.</b> It becomes this draft: {plural(a.changed, 'card')} change
      (+{sum(a.changes.in)} −{sum(a.changes.out)}).</p>
    {@render moves(a.changes.in, a.changes.out, 'comes in', 'goes out')}
    {#if a.bo === 1}<p class="brewgsub">{#if a.side}This best-of-one build's wishboard
      becomes {name}'s sideboard.{:else}This best-of-one build holds no wishboard, so
      {name}'s sideboard stays as it is.{/if}</p>{/if}
    {#if a.waiting.length}
      <p class="brewgsub">Still pencilled, and kept by this:
        {#each a.waiting as w, i (w.sign + w.name + w.zone)}{i ? ' · ' : ''}<span
          class="brewgline">{line(w)}</span>{/each}</p>
    {/if}
    <p class="brewgsub">{name}'s list now is saved in its versions first, so nothing is lost.</p>
    <div class="brewapplyrow">
      <button class="btn primary" type="button" disabled={busy} onclick={() => go(false)}
        >{busy ? 'Applying…' : 'Apply'}</button>
      <button class="btn" type="button" disabled={busy} onclick={onclose}>Cancel</button>
    </div>
  {/if}
</div>
