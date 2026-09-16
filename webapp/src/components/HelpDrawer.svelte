<!--
  HelpDrawer -- the `?` in the nav, opened: the guide's sections about THIS page.

  A side sheet (full height on a phone) in a `<dialog>`, for the reasons
  `CardModal` gives: `showModal()` puts it in the top layer so the page behind
  does not move a pixel, traps Tab, handles Esc, and makes the page inert --
  the reader asked what they are looking at, and the answer must not scroll
  it away. No navigation happens on open; the address stays where it was.

  Which sections: every guide file whose `pages` pattern matches the current
  route, narrowest first, the first one open. None matching falls back to the
  welcome section, so the button never opens onto an empty panel. `section`
  and `at` put named sections AHEAD of that list (first-look H1/H2, 2026-09-16):
  the route cannot tell a deck page's four tabs apart, and a "how to read this"
  link beside one number is asking about one heading, not six sections.

  Props
    onClose   the parent unmounts this and puts focus back on what opened it.
    section   optional: a section slug, or several, listed first in that order
              with the first one open. The deck page passes
              `DECK_TAB_SECTIONS[tab]` from `lib/guide.ts`.
    at        optional: a heading id (the same id `/guide` gives the heading)
              or a section slug. Its section goes first and open -- even on a
              page that section is not written for -- and the panel scrolls
              the heading to its top and marks it. `HelpLink` is the door.
    Both are read once, at open; with neither, the drawer is what it was.
    An unknown slug or id is ignored rather than opening onto nothing, and
    `tests/test_help_links.py` fails the build's tests before one ships.
-->
<script lang="ts">
  import { tick, untrack } from 'svelte'
  import { link, route } from '../lib/router.svelte'
  import { sectionOf, sectionsFor, welcome, type Section } from '../lib/guide'
  import GuideProse from './GuideProse.svelte'

  let { onClose, section, at }: {
    onClose: () => void
    section?: string | string[]
    at?: string
  } = $props()

  // Read ONCE, at open: the drawer is about the page it was opened on, and it
  // closes the moment the route changes (below), so it never needs to follow.
  // `untrack` says so to the compiler, which would otherwise warn that a prop
  // read here only captures its first value -- that is the point.
  const target = untrack(() => at ?? '')
  const atSec = target ? sectionOf(target) : null
  const pinned = untrack(() => [section ?? []].flat())
    .map(sectionOf).filter((s): s is Section => s !== null)
  const here = sectionsFor(route.path)
  const first = [...(atSec ? [atSec] : []), ...pinned, ...here]
    .filter((s, i, all) => all.findIndex(x => x.slug === s.slug) === i)
  const shown = first.length ? first : welcome ? [welcome] : []
  const matched = first.length > 0
  let open = $state(shown.map((_, i) => i === 0))

  let dlg = $state<HTMLDialogElement | null>(null)
  let panel = $state<HTMLElement | null>(null)
  let body = $state<HTMLElement | null>(null)

  $effect(() => {
    if (dlg && !dlg.open) {
      dlg.showModal()
      // The panel, not the close button: a screen reader hears "Help" and the
      // first section's title before it hears "close".
      panel?.focus()
      if (atSec) tick().then(toTarget)
    }
  })

  // The panel's own scroll, set by hand rather than `scrollIntoView`, which
  // also scrolls every scrollable ancestor -- and the page under a modal is
  // only `overflow: hidden`, which script can still scroll. Twice: the
  // examples and the webfonts both land after first layout and push a heading
  // in the second half of a section down by a few lines.
  function toTarget() {
    const place = () => {
      const el = body?.querySelector<HTMLElement>(`[data-help-at="${CSS.escape(target)}"]`)
      if (!body || !el) return
      const gap = parseFloat(getComputedStyle(body).paddingTop) || 0
      body.scrollTop += el.getBoundingClientRect().top - body.getBoundingClientRect().top - gap
    }
    requestAnimationFrame(place)
    document.fonts?.ready.then(() => requestAnimationFrame(place))
  }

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

  // The full guide at the same place: the heading the drawer was opened at,
  // while its section is the one open; otherwise the open section.
  const full = $derived.by(() => {
    const s = shown[Math.max(0, open.indexOf(true))]
    if (!s) return ''
    return atSec && s.slug === atSec.slug ? target : s.slug
  })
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

    <div class="helpbody" bind:this={body}>
      <p class="eyebrow">{matched ? 'About this page' : 'Start here'}</p>
      {#each shown as s, i (s.slug)}
        <details class="helpsec" bind:open={open[i]} data-help-at={s.slug}>
          <!-- One heading and phrasing content: all a <summary> may hold. -->
          <summary class="helpsum">
            <h3 class="helpsectitle">{s.title}</h3>
            {#if s.summary}<span class="helpsummary">{s.summary}</span>{/if}
            <span class="chev" aria-hidden="true">▶</span>
          </summary>
          <div class="helpsecbody">
            <GuideProse blocks={s.blocks} level={4} ids={false}
                        mark={atSec?.slug === s.slug ? target : undefined} />
          </div>
        </details>
      {:else}
        <p class="note">The guide has no sections yet.</p>
      {/each}
    </div>

    <footer class="helpfoot">
      <a href={full ? `/guide#${full}` : '/guide'} use:link>Open the full guide →</a>
    </footer>
  </div>
</dialog>
