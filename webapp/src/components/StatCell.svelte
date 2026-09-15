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
</script>

<div class="stat">
  <dt>{s.label}</dt>
  <dd>{s.value}{#if s.verdict}<span class="verdict {s.verdict}"
    >{ARROW[s.verdict]} {s.verdict}</span>{/if}<span class="base"
    >{s.base !== null ? `${s.who} ${s.base}` : ' '}</span></dd>
</div>
