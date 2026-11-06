<!--
  ImportModal — pasting a list you already have.

  This was a whole page, sharing one with the builder: two format selects 650px
  apart, both reading "Commander", each repeating the same population note, and
  the LLM path a footnote below the fold. Bringing a deck IN and making one UP
  are different intents, and only one of them is a conversation. This one is a
  transaction — you have the list, you paste it, you are done — which is what a
  dialog is for.

  `/brew?import` opens the Brew start page with this dialog up, so the modal
  has a URL; an old `/import` bookmark is rewritten to it (Build, whose page
  this dialog lived on, retired into Brew in brew-merge Stage B).

  Props
    onresult  (payload) => void — the import result, owned by the page so both
              doorways report a landed deck the same way
    onScan    (name, fmt, hasCommander) => void — hands over to the camera,
              CARRYING what this dialog collected. NOT nested inside it: two
              stacked modals is worse than a handover (D2 already says the
              scanner does not know where its names go).
    onClose   () => void
-->
<script lang="ts">
  import { post, formats, type Format } from '../lib/api'
  import { populationNote } from '../lib/util'
  import State from './State.svelte'
  import type { LandingResult } from '../lib/types'

  let { onresult, onScan, scan = false, onClose }:
    { onresult: (r: LandingResult) => void
      // The scan carries the name and format THIS dialog collected. It used
      // to carry neither: the build page's own scan button sent `{names,
      // commander}` alone, so a scanned 60-card Modern deck landed as a
      // Commander deck and was measured against 190 precons. A format that
      // is silently wrong is exactly the wrong answer this engine refuses to
      // give, so there is now one place a format is chosen and both doorways
      // read it.
      onScan: (name: string, fmt: string, hasCommander: boolean) => void
      scan?: boolean
      onClose: () => void } = $props()

  let name = $state('')
  let fmt = $state('commander')
  let decklist = $state('')
  let error = $state('')
  let busy = $state(false)

  // The ONE format list, from the one cached fetch (C5). There is no second
  // select on this page any more to disagree with it.
  let fmts = $state<Format[]>([])
  $effect(() => { formats().then(f => (fmts = f)).catch(() => (fmts = [])) })
  const measured = $derived(fmts.filter(f => f.measured))
  const unmeasured = $derived(fmts.filter(f => !f.measured))
  const chosen = $derived(fmts.find(f => f.key === fmt) ?? null)

  async function submit(e: SubmitEvent) {
    e.preventDefault()
    busy = true; error = ''
    try {
      onresult(await post('/api/import', { name, format: fmt, decklist }))
    } catch (err: any) {
      error = String(err.message ?? err)
    } finally { busy = false }
  }

  let dlg = $state<HTMLDialogElement | null>(null)
  let panel = $state<HTMLElement | null>(null)
  $effect(() => { if (dlg && !dlg.open) { dlg.showModal(); panel?.focus() } })
  // `showModal` makes the page inert but does not lock its scroll.
  $effect(() => {
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prev }
  })
  function shut() { dlg?.close() }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<dialog class="cmodal" bind:this={dlg} aria-labelledby="im-title"
        onclose={onClose} onclick={e => { if (e.target === dlg) shut() }}>
  <div class="cmpanel" bind:this={panel} tabindex="-1">
    <header class="cmhead">
      <h2 class="exname" id="im-title">Add a deck you have</h2>
      <button class="btn cmx" type="button" onclick={shut} aria-label="Close">×</button>
    </header>

    <div class="exbody">
      <p class="exnote">Paste it from Moxfield, Archidekt, Arena, ManaBox or
        anywhere else — lines like <span class="mono">1 Sol Ring</span> are all
        it needs. The name and format below apply to a scan too.</p>

      {#if error}
        <State kind="failed" text="That import didn't work.">
          <p class="note">{error}</p>
        </State>
      {/if}

      <form class="importform" id="im-form" onsubmit={submit}>
        <div class="frow">
          <label class="grow">Deck name
            <input bind:value={name} disabled={busy}
                   placeholder="leave blank to name it after the commander" />
          </label>
          <label>Format
            <select bind:value={fmt} disabled={busy}>
              {#if fmts.length}
                <!-- Grouped by whether the engine can MEASURE the format, so
                     the choice is informed BEFORE the paste rather than
                     explained after the numbers come back wrong (D3). -->
                {#if measured.length}
                  <optgroup class="fmtgroup" label="measured against a population">
                    {#each measured as f (f.key)}<option value={f.key}>{f.name}</option>{/each}
                  </optgroup>
                {/if}
                {#if unmeasured.length}
                  <optgroup class="fmtgroup" label="checks only — no measured population yet">
                    {#each unmeasured as f (f.key)}<option value={f.key}>{f.name}</option>{/each}
                  </optgroup>
                {/if}
              {:else}
                <option value="commander">Commander</option>
              {/if}
            </select>
          </label>
        </div>
        {#if chosen}
          <p class="note popnote" class:unmeasured={!chosen.measured}>{populationNote(chosen)}</p>
        {/if}
        <label>Decklist
          <textarea bind:value={decklist} required disabled={busy}
            placeholder={'Commander\n1 Aurelia, Exemplar of Justice\n\nDeck\n1 Sol Ring\n1 Arcane Signet\n35 Mountain\n…'}></textarea>
        </label>
        {#if busy}
          <State kind="loading" text="Reading the decklist and checking every card…" />
        {/if}
      </form>
    </div>

    <footer class="cmfoot">
      <button class="btn primary" type="submit" form="im-form" disabled={busy}>
        {busy ? 'Importing…' : 'Import deck'}</button>
      {#if scan}
        <!-- A handover, not a second dialog on top of this one. Same import
             underneath either way; only the way the names are gathered
             differs (D2). -->
        <button class="btn scanbtn" type="button" disabled={busy}
                onclick={() => onScan(name, fmt, chosen?.has_commander ?? true)}>
          <span class="lens" aria-hidden="true"></span>Scan instead</button>
      {/if}
      <!-- Not "as soon as it lands": in a Magic app, lands are cards
           (first-look E2). -->
      <p class="cmwhere">checked as soon as you import it</p>
    </footer>
  </div>
</dialog>
