<!--
  HelpLink -- "how to read this", beside the one thing on a page whose meaning
  needs more than a label (first-look H3, 2026-09-16).

  Labels come first: the mana curve's first outside bug report was a missing
  title, and a link beside an untitled chart would still have taken two looks
  and then taken the reader away from the chart. This is for what needs a
  paragraph -- a band, a middle deck, a bracket ceiling -- and it opens the
  SAME drawer the `?` does, scrolled to that heading, without leaving the page:
  on a phone, `/guide` would lose the reader's place in a 100-card deck.

  A button, not an `<a>`: it opens a dialog and goes nowhere. It renders
  nothing inside a guide example (`IN_EXAMPLE`), where the example is the
  reading.

  Props
    at     a guide heading id (as `/guide` renders it) or a section slug.
           A string literal, always -- `tests/test_help_links.py` reads every
           one out of the source and fails when the guide no longer has it.
    text   the visible words; "how to read this" unless the spot wants other.
    sep    printed before the link, and only when the link is: a caller's own
           " · " was left hanging in the guide's bands example, where the
           link renders nothing (first-look G4, 2026-09-16).
-->
<script lang="ts">
  import { getContext } from 'svelte'
  import { IN_EXAMPLE, titleOf } from '../lib/guide'
  import HelpDrawer from './HelpDrawer.svelte'

  let { at, text = 'how to read this', sep = '' }:
    { at: string; text?: string; sep?: string } = $props()

  const inExample = getContext<boolean>(IN_EXAMPLE) === true
  // The visible words first, so a voice-control user can say what they see
  // (WCAG 2.5.3), then the heading: three of these on one page are three
  // different names to a screen reader, not "how to read this" three times.
  const name = $derived(titleOf(at) ? `${text}: ${titleOf(at)}` : text)

  let open = $state(false)
  let btn = $state<HTMLButtonElement | null>(null)
  function close() {
    open = false
    btn?.focus({ preventScroll: true })
  }
</script>

{#if !inExample}{sep}<button class="helplink" type="button" bind:this={btn} aria-label={name}
          aria-haspopup="dialog" aria-expanded={open}
          aria-controls={open ? 'help-drawer' : undefined}
          onclick={() => (open = true)}>{text}</button>
  {#if open}<HelpDrawer {at} onClose={close} />{/if}
{/if}
