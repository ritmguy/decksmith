<!--
  ExportModal -- the deck as text you can paste somewhere else.

  A dialog and not the inline panel it started as, for the reason CardModal is
  one: the deck page is four screens of measurement on a phone, and a panel
  that pushes the tab row down loses the reader's place to show them something
  they are about to leave the page with anyway. In the top layer it moves
  nothing behind it, `showModal()` traps Tab and handles Esc, and the copy
  button is the first thing under the list rather than something above the
  fold of a box.

  The list is FETCHED, never assembled here. `edit.format_decklist` is
  `parse_decklist`'s inverse and is tested as one; a second copy of the dialect
  written in TypeScript is exactly how the two would drift apart.

  Props
    deckId   the deck to export
    cards    how many cards that is, for the line under the title
    onClose  () => void -- the parent owns whether this is mounted
-->
<script lang="ts">
  import { text } from '../lib/api'

  let { deckId, cards, onClose }: {
    deckId: number; cards: number; onClose: () => void
  } = $props()

  let list = $state('')
  let err = $state('')
  let copied = $state(false)
  let box = $state<HTMLTextAreaElement | null>(null)

  $effect(() => {
    let live = true
    text(`/api/deck/${deckId}/export`)
      .then(t => { if (live) list = t })
      .catch(e => { if (live) err = String(e.message ?? e) })
    return () => { live = false }
  })

  // `navigator.clipboard` DOES NOT EXIST here. This app is served over http on
  // a tailnet address, which is not a secure context -- the same fact the
  // scanner's camera gate turns on -- so the modern API is the path that is
  // usually MISSING and `execCommand` is the one that works. Both are tried,
  // and if both refuse the list is already on screen and selected, which is
  // the real fallback: a phone can copy from a selection.
  async function copy() {
    if (!list) return
    let ok = false
    try {
      if (window.isSecureContext && navigator.clipboard) {
        await navigator.clipboard.writeText(list)
        ok = true
      }
    } catch { /* fall through to the selection */ }
    if (!ok && box) {
      box.focus()
      box.setSelectionRange(0, list.length)
      try { ok = document.execCommand('copy') } catch { ok = false }
    }
    copied = ok
    if (!ok) err = 'This browser would not take it — the list is selected, copy it by hand.'
  }

  let dlg = $state<HTMLDialogElement | null>(null)
  let panel = $state<HTMLElement | null>(null)

  $effect(() => {
    if (dlg && !dlg.open) { dlg.showModal(); panel?.focus() }
  })
  // `showModal` makes the page inert but does not lock its scroll, so a phone
  // flick still moves the deck sheet underneath.
  $effect(() => {
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prev }
  })

  function shut() { dlg?.close() }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<dialog class="cmodal" bind:this={dlg} aria-labelledby="ex-title"
        onclose={onClose} onclick={e => { if (e.target === dlg) shut() }}>
  <div class="cmpanel expanel" bind:this={panel} tabindex="-1">
    <header class="cmhead">
      <h2 class="exname" id="ex-title">Export</h2>
      <button class="btn cmx" type="button" onclick={shut} aria-label="Close">×</button>
    </header>

    <div class="exbody">
      <p class="exnote">{cards} cards, in the format Moxfield, Archidekt, Arena
        and this app’s own import box all read.</p>

      {#if err}<p class="exerr">{err}</p>{/if}

      <!-- Focus selects the whole list: there is no cheap way to select 100
           lines by hand on a phone, and this box exists to be copied out of
           wholesale. `readonly`, not `disabled` -- a disabled field cannot be
           selected at all, which would break the fallback above. -->
      <textarea class="exlist" readonly bind:this={box} rows="14"
        aria-label="This deck as a decklist" placeholder="Writing the list…"
        onfocus={e => e.currentTarget.select()} value={list}></textarea>
    </div>

    <footer class="cmfoot">
      <button class="btn primary" type="button" onclick={copy} disabled={!list}>
        {copied ? 'Copied ✓' : 'Copy to clipboard'}</button>
      <p class="cmwhere">esc to close</p>
    </footer>
  </div>
</dialog>
