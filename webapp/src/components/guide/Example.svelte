<!--
  Example -- one `:::example <name>` line in a guide file, drawn with the app's
  own components and sample data.

  Every example sits in the same frame with the same visible word, "Example",
  and a line saying the numbers are made up. The reader of this guide is at a
  kitchen table with their own deck open in another tab; a strip that looks
  exactly like theirs and says "11 above" has to say, where they can see it,
  that it is not theirs.

  An unknown name renders nothing (the content contract), and says so in the
  console during development, where the person who typed it will see it.

  It also tells what it draws that it is inside an example (`IN_EXAMPLE`):
  a "how to read this" link on the real component would, here, open the help
  drawer over the very guide text explaining it.
-->
<script lang="ts">
  import { setContext, type Component } from 'svelte'
  import { IN_EXAMPLE } from '../../lib/guide'
  import StripExample from './StripExample.svelte'
  import TilesExample from './TilesExample.svelte'
  import FindingExample from './FindingExample.svelte'
  import BandsExample from './BandsExample.svelte'
  import CurveExample from './CurveExample.svelte'

  let { name }: { name: string } = $props()
  setContext(IN_EXAMPLE, true)

  const KNOWN: Record<string, Component> = {
    strip: StripExample,
    tiles: TilesExample,
    finding: FindingExample,
    bands: BandsExample,
    curve: CurveExample,
  }
  const Shown = $derived(KNOWN[name] ?? null)

  $effect(() => {
    if (import.meta.env.DEV && !Shown) console.warn(`guide: unknown example "${name}"`)
  })
</script>

{#if Shown}
  <figure class="gex" data-example={name}>
    <figcaption class="gexlabel"><span class="gexword">Example</span>
      <span class="gexwhy">sample numbers, not your deck</span></figcaption>
    <Shown />
  </figure>
{/if}
