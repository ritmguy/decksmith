<!--
  Sheet -- a section of a page opened whole, in a dialog: the Match log's
  cards (layout A) open into one. The `<dialog>`/`showModal()` of CardModal,
  ExportModal and MtgaModal: Tab is trapped, Esc closes, the page behind is
  inert and does not scroll. On a phone it is a full-screen sheet, as
  MtgaModal is (plans/opponents.md D8).

  Props
    title     the head, as the section's head would say it
    sub       a quiet line after the title (the deck it's for)
    kind      'field' gives it the teal head of field data
    info      after the title: the section's ⓘ, whose note the body opens with
    onClose   it closed
    children  the section's body
-->
<script lang="ts">
  import type { Snippet } from 'svelte'

  let { title, sub = '', kind = '', info, onClose, children }: {
    title: string
    sub?: string
    kind?: '' | 'field'
    info?: Snippet
    onClose: () => void
    children: Snippet
  } = $props()

  let dlg = $state<HTMLDialogElement | null>(null)
  let panel = $state<HTMLElement | null>(null)
  $effect(() => {
    if (dlg && !dlg.open) { dlg.showModal(); panel?.focus() }
  })
  $effect(() => {
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prev }
  })
  export function shut() { dlg?.close() }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<dialog class="cmodal sheet" bind:this={dlg} aria-labelledby="sheet-title"
        onclose={onClose} onclick={e => { if (e.target === dlg) shut() }}>
  <div class="cmpanel" bind:this={panel} tabindex="-1">
    <header class="cmhead sheethead" class:kind-field={kind === 'field'}>
      <h2 class="exname" id="sheet-title">{title}{@render info?.()}{#if sub}<span class="sheetsub">{sub}</span>{/if}</h2>
      <button class="btn cmx" type="button" onclick={shut} aria-label="Close">×</button>
    </header>
    <div class="exbody sheetbody mllayer">
      {@render children()}
    </div>
  </div>
</dialog>
