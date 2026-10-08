<!--
  BrewRisks -- the concerns the person overruled, each with the number behind
  it (D13).

  The AI makes its case once, with numbers. Overruled, the concern is saved
  WITH its measurement -- `blue sources = 15` -- and raised again only if a
  later change makes that number worse. So each risk shows its number then
  and now, side by side in the data face, and a re-raised one is marked: it
  came back because the deck moved, not because the AI changed its mind.
-->
<script lang="ts">
  import { nice } from '../../lib/util'
  import { num, riskWorse } from '../../lib/brew'
  import type { BrewRisk } from '../../lib/types'

  let { risks, fresh }: {
    risks: BrewRisk[]
    /** Risks the AI raised or re-raised in the turn just streamed. */
    fresh: number[]
  } = $props()
</script>

<section class="brewsec" aria-labelledby="br-head">
  <div class="brewhead"><h3 id="br-head">Risks you overruled</h3><span class="line"></span>
    <span class="n">{risks.length}</span></div>
  <p class="note brewsecnote">Raised again only if a later change makes its number worse.</p>
  <ul class="brewrisks">
    {#each risks as r (r.id)}
      {@const raised = !!r.reraised_at || fresh.includes(r.id)}
      {@const worse = riskWorse(r)}
      <li class="brewrisk" class:raised>
        <p class="brewrnote">{r.note}</p>
        {#if r.metric}
          <p class="brewrnum">
            <span class="brewrmetric">{nice(r.metric)}</span>
            <span>{num(r.value)} <span class="brewrwhen">then</span></span>
            <span class="brewrarrow" aria-hidden="true">→</span>
            <span class:worse>{num(r.now)} <span class="brewrwhen">now</span></span>
            {#if worse}<span class="brewrflag">worse</span>{/if}
            {#if raised}<span class="brewrflag">raised again</span>{/if}
          </p>
        {/if}
      </li>
    {/each}
  </ul>
</section>
