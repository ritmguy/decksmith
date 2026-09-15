<!--
  HelpDrawer -- the `?` in the nav, opened: the guide's sections about THIS page.

  A side sheet (full height on a phone) in a `<dialog>`, for the reasons
  `CardModal` gives: `showModal()` puts it in the top layer so the page behind
  does not move a pixel, traps Tab, handles Esc, and makes the page inert --
  the reader asked what they are looking at, and the answer must not scroll
  it away. No navigation happens on open; the address stays where it was.

  Which sections: every guide file whose `pages` pattern matches the current
  route, in file order, the first one open. None matching falls back to the
  welcome section, so the button never opens onto an empty panel.

  Props
    onClose   the parent unmounts this and puts focus back on the `?` button.
-->
<script lang="ts">
  import { link, route } from '../lib/router.svelte'
  import { sectionsFor, welcome } from '../lib/guide'
  import GuideProse from './GuideProse.svelte'

  let { onClose }: { onClose: () => void } = $props()

  // Read ONCE, at open: the drawer is about the page it was opened on, and it
  // closes the moment the route changes (below), so it never needs to follow.
  const here = sectionsFor(route.path)
  const shown = here.length ? here : welcome ? [welcome] : []
  const matched = here.length > 0
  let open = $state(shown.map((_, i) => i === 0))

  let dlg = $state<HTMLDialogElement | null>(null)
  let panel = $state<HTMLElement | null>(null)

  $effect(() => {
    if (dlg && !dlg.open) {
      dlg.showModal()
      // The panel, not the close button: a screen reader hears "Help" and the
      // first section's title before it hears "close".
      panel?.focus()
    }
  })

  // `showModal` makes the page inert but does not stop a phone flick from
  // scrolling it underneath -- the same lock the card viewer takes.
  $effect(() => {
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prev }
  })

  // A link inside the drawer went somewhere: the drawer's page is gone.
  const where = () => `${route.path}?${route.params}${route.hash}`
  const opened = where()
  $effect(() => { if (where() !== opened) dlg?.close() })

  const target = $derived(shown[Math.max(0, open.indexOf(true))]?.slug ?? '')
  const shut = () => dlg?.close()
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<dialog class="helpdlg" id="help-drawer" bind:this={dlg} aria-labelledby="help-h"
        onclose={onClose}
        onclick={e => { if (e.target === dlg) shut() }}>
  <div class="helppanel" bind:this={panel} tabindex="-1">
    <header class="helphead">
      <h2 class="helptitle" id="help-h">Help</h2>
      <button class="btn cmx" type="button" onclick={shut} aria-label="Close help">×</button>
    </header>

    <div class="helpbody">
      <p class="eyebrow">{matched ? 'About this page' : 'Start here'}</p>
      {#each shown as s, i (s.slug)}
        <details class="helpsec" bind:open={open[i]}>
          <!-- One heading and phrasing content: all a <summary> may hold. -->
          <summary class="helpsum">
            <h3 class="helpsectitle">{s.title}</h3>
            {#if s.summary}<span class="helpsummary">{s.summary}</span>{/if}
            <span class="chev" aria-hidden="true">▶</span>
          </summary>
          <div class="helpsecbody">
            <GuideProse blocks={s.blocks} level={4} ids={false} />
          </div>
        </details>
      {:else}
        <p class="note">The guide has no sections yet.</p>
      {/each}
    </div>

    <footer class="helpfoot">
      <a href={target ? `/guide#${target}` : '/guide'} use:link>Open the full guide →</a>
    </footer>
  </div>
</dialog>
