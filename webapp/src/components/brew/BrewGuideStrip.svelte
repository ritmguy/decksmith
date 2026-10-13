<!--
  BrewGuideStrip -- where the build is, read off the deck's own state:
  "thesis ✓ · 2 win cons (4 cards) · core 14 in 3 packages · main 16/60 · no lands".

  A guidestone, never a gate (D5: "The phases are great and should be
  guidestones, but not containers"). So it is one quiet line of data with no
  verdict colours and no next-step button: nothing on it is wrong, it is only
  where the deck is today.
-->
<script lang="ts">
  import { guideParts } from '../../lib/brew'
  import type { BrewGuide } from '../../lib/types'

  let { guide, bo }: { guide: BrewGuide; bo: 1 | 3 } = $props()
  const parts = $derived(guideParts(guide, bo))
</script>

<p class="brewguide" aria-label="Where the build is">
  {#each parts as p, i (i)}{#if i}<span class="dot" aria-hidden="true">·</span>{/if}<span
    class="brewgpart">{p}</span>{/each}
</p>
