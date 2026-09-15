<!--
  PasteModal -- make the deck be a list, after showing what that would change.

  The `U` this page was missing at the bulk level. `POST /api/import` only ever
  CREATES, so the natural move after editing a physical deck -- "here is the
  new list" -- produced a SECOND deck; this user already has two called
  "Aurelia" from a different instance of that same root cause.

  **Two steps, and the separation is the feature.** There is no undo anywhere
  in this application, so a paste that replaced the deck outright would destroy
  an evening's work with nothing to restore it from. The preview writes
  nothing; only the second press does, and it says how many changes it is
  about to make rather than "are you sure".

  The box OPENS FULL, holding the deck's own export. A player who changed one
  card edits one line, which is the case this was built for; a player replacing
  the whole list selects all and pastes over it, and the diff catches the
  half-pasted middle case that would otherwise merge two decklists silently.

  Props
    deckId   the deck to update
    name     its name, for the confirm line
    onDone   (bundle) => void -- the re-audited deck, applied
    onClose  () => void
-->
<script lang="ts">
  import { get, post, text } from '../lib/api'
  import State from './State.svelte'

  let { deckId, name, onDone, onClose }: {
    deckId: number; name: string
    onDone: (b: any) => void; onClose: () => void
  } = $props()

  type Row = { oracle_id: string; name: string; zone: string; was: number; now: number }
  type Diff = {
    add: Row[]; cut: Row[]; change: Row[]
    unchanged: number; unresolved: string[]
    cards: number; was_cards: number; changes: number
  }

  let list = $state('')
  let diff = $state<Diff | null>(null)
  let err = $state('')
  let busy = $state(false)
  let loaded = $state(false)

  $effect(() => {
    let live = true
    text(`/api/deck/${deckId}/export`)
      .then(t => { if (live) { list = t; loaded = true } })
      .catch(e => { if (live) { err = String(e.message ?? e); loaded = true } })
    return () => { live = false }
  })

  // Any keystroke invalidates a diff already on screen: applying one computed
  // from text the box no longer holds is the one way this could do something
  // the player did not see. The server resolves again on apply for the same
  // reason, so this is the second of two guards, not the only one.
  function edited() { diff = null; err = '' }

  async function preview() {
    busy = true
    try {
      diff = await post(`/api/deck/${deckId}/paste/preview`, { decklist: list })
      err = ''
    } catch (e: any) {
      diff = null
      err = String(e.message ?? e)
    } finally { busy = false }
  }

  async function apply() {
    busy = true
    try {
      const r = await post(`/api/deck/${deckId}/paste`, { decklist: list })
      onDone(r.deck)
      shut()
    } catch (e: any) {
      err = String(e.message ?? e)
    } finally { busy = false }
  }

  let dlg = $state<HTMLDialogElement | null>(null)
  let panel = $state<HTMLElement | null>(null)

  $effect(() => { if (dlg && !dlg.open) { dlg.showModal(); panel?.focus() } })
  $effect(() => {
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prev }
  })

  function shut() { dlg?.close() }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<dialog class="cmodal" bind:this={dlg} aria-labelledby="pa-title"
        onclose={onClose} onclick={e => { if (e.target === dlg) shut() }}>
  <div class="cmpanel papanel" bind:this={panel} tabindex="-1">
    <header class="cmhead">
      <h2 class="swtitle" id="pa-title">Update from list</h2>
      <button class="btn cmx" type="button" onclick={shut} aria-label="Close">×</button>
    </header>

    <div class="pabody">
      <p class="exnote">Edit a line, or paste a whole list over it. Nothing
        changes until you’ve seen what it would change.</p>

      {#if err}<p class="exerr">{err}</p>{/if}

      <textarea class="exlist palist" rows="12" bind:value={list} oninput={edited}
        aria-label="This deck as a decklist"
        placeholder={loaded ? '' : 'Reading the list…'}></textarea>

      {#if diff}
        {#if diff.changes === 0}
          <p class="note">No change — that list is what this deck already is.</p>
        {:else}
          <!-- Counted in the heading and named in the body: the number is what
               a player checks, the names are what they check it against. -->
          <p class="padiff-head">
            <b>{diff.changes}</b> change{diff.changes === 1 ? '' : 's'} ·
            {diff.was_cards} → <b>{diff.cards}</b> cards ·
            {diff.unchanged} untouched
          </p>
          <ul class="padiff">
            {#each diff.cut as r (r.oracle_id + r.zone)}
              <li class="d-cut"><span class="dmark">−</span>
                <span class="dq">{r.was}</span>
                <span class="cname">{r.name}</span>
                {#if r.zone !== 'main'}<span class="swzone">{r.zone}</span>{/if}</li>
            {/each}
            {#each diff.add as r (r.oracle_id + r.zone)}
              <li class="d-add"><span class="dmark">+</span>
                <span class="dq">{r.now}</span>
                <span class="cname">{r.name}</span>
                {#if r.zone !== 'main'}<span class="swzone">{r.zone}</span>{/if}</li>
            {/each}
            {#each diff.change as r (r.oracle_id + r.zone)}
              <li class="d-chg"><span class="dmark">±</span>
                <span class="dq">{r.was}→{r.now}</span>
                <span class="cname">{r.name}</span>
                {#if r.zone !== 'main'}<span class="swzone">{r.zone}</span>{/if}</li>
            {/each}
          </ul>
        {/if}

        <!-- An unresolved line on a REPLACE is worse than on an import: left
             unsaid it reads as a cut nobody asked for. -->
        {#if diff.unresolved.length}
          <State kind="failed"
                 text={`${diff.unresolved.length} line${diff.unresolved.length === 1
                   ? ' matched no card' : 's matched no card'} and would be dropped.`}>
            <p class="note">{diff.unresolved.join(', ')}</p>
          </State>
        {/if}
      {/if}
    </div>

    <footer class="cmfoot">
      {#if diff && diff.changes > 0}
        <button class="btn primary" type="button" onclick={apply} disabled={busy}>
          Apply {diff.changes} change{diff.changes === 1 ? '' : 's'} to {name}</button>
        <button class="btn" type="button" onclick={() => (diff = null)}>Back</button>
      {:else}
        <button class="btn primary" type="button" onclick={preview}
                disabled={busy || !list.trim()}>
          {busy ? 'Checking…' : 'Preview changes'}</button>
      {/if}
      <p class="cmwhere">esc to close</p>
    </footer>
  </div>
</dialog>
