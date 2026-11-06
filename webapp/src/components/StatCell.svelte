<!--
  StatCell -- one cell of the deck page's strip: label, value, verdict, base.

  Lifted out of `Deck.svelte` so the guide's `:::example strip` renders THIS
  component rather than a drawing of it. An example that is a copy drifts the
  first time the strip changes, and a guide that shows a strip the app no
  longer draws teaches the wrong page. The markup is the strip's own, moved
  unchanged (screenshotted before and after on deck 196, both themes).

  It is a `<div>` holding a `<dt>`/`<dd>` pair, so it only makes sense inside
  the `<dl class="stats">` its parent owns.
-->
<script lang="ts">
  import type { StripCell } from '../lib/types'

  let { cell: s }: { cell: StripCell } = $props()

  // The strip's verdict (D1). The word is the signal and the arrow only
  // repeats it, so nothing here rides on colour alone; `typical` gets no
  // arrow because there is no direction to point in.
  const ARROW: Record<string, string> = { above: '▲', below: '▼', typical: '' }

  // The number under the verdict is the MIDDLE deck's, and it used to be
  // printed as the bare population word: "player 1" under TUTORS read as
  // Player 1, the seat at the table, and "precon 38" asked "which precon?"
  // (first-look D1, 2026-09-16). "Middle" is the guide's word for the median.
  // A constructed deck's rows all share one population, which the caption
  // under the strip names ("426 Modern Boros Energy decks"), so the cell says
  // `middle deck` -- "middle Boros Energy 2.00" wrapped a 160px phone cell.
  const WHO: Record<string, string> = {
    precon: 'precon', player: 'player', archetype: 'deck', field: 'deck',
  }
  const who = $derived(WHO[s.who] ?? s.who)
</script>

<!-- Four lines, one job each (UI revamp 1.4): label, number, verdict word,
     middle deck -- and one row on a phone (Stage 5). "middle" stays on the
     phone too (Chris, 2026-11-05): Stage 5 dropped it to fit, and TUTORS
     read "typical · player 1" -- seat 1 at the table again, the misreading
     the word was brought in to end. "▲ above · middle player 3.09" is wider
     than the ~136px a 390px row leaves beside the number, so the middle deck
     wraps to a second line inside the row rather than losing its word
     (app.css 5.4). A cell with no band (combos) has only the first two. Off the
     band, the whole cell takes its direction's colour (2.4) -- blue below,
     amber above, never red, because outside is unusual, not wrong -- and the
     arrow and the word stay, so the meaning never rests on colour alone. -->
<div class="stat {s.verdict ?? ''}">
  <dt>{s.label}</dt>
  <dd><span class="v">{s.value}</span>{#if s.verdict}<span class="verdict {s.verdict}"
    >{ARROW[s.verdict]} {s.verdict}</span>{/if}{#if s.base !== null}<span class="base"
    >middle {who} <span class="n">{s.base}</span></span>{/if}</dd>
</div>
