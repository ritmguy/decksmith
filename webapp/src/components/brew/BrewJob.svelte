<!--
  BrewJob -- the three readings of the seed card's job, side by side (D14).

  The engine's is measured (cards like it, and the decks that play them); the
  AI's is a reading of the text; the person's is experience. Chris: "Both but
  balanced. Knowing that the user/human may have a differing opinion for an
  unseen reason." So YOURS comes first and is the only one you write, the
  other two stand beside it as evidence, and when they differ the page says
  that is worth knowing -- it never marks one of them wrong. Pushback is the
  AI's job, once and with numbers (D13), not this panel's.

  The roles were written for Commander, which is where a disagreement is
  likeliest to show: Theorist's -2 reads `removal_mass` because it bounces a
  creature per opponent, a sweep at a four-player table and one bounce in a
  1v1 game (plans/brew.md, Found along the way). That is exactly the kind of
  difference this panel exists to put in plain view.
-->
<script lang="ts">
  import EditField from './EditField.svelte'
  import type { JobReading } from '../../lib/types'

  let { job, card, disabled, onsave }: {
    job: JobReading | null
    /** The seed card, when the reading has not been started yet. */
    card: string | null
    disabled: boolean
    onsave: (job: JobReading) => Promise<boolean>
  } = $props()

  const name = $derived(job?.card ?? card)
  const said = $derived([job?.mine, job?.engine, job?.model].filter(Boolean).length)

  // The whole reading goes back, with only `mine` changed: correct whether
  // the server merges a partial thesis shallowly or deeply.
  const save = (mine: string | null) =>
    onsave({ card: job?.card ?? card, engine: job?.engine ?? null,
             model: job?.model ?? null, mine })
</script>

<section class="brewsec" aria-labelledby="bj-head">
  <div class="brewhead">
    <h3 id="bj-head">What {name ?? 'the seed card'} does here</h3><span class="line"></span>
  </div>
  <div class="brewreads">
    <div class="brewread mine">
      <p class="brewlabel">your read <span class="brewleads">leads</span></p>
      <EditField value={job?.mine ?? null} label="Your read of the card's job" multiline
                 {disabled} empty="What do you see it doing? Your experience counts here."
                 onsave={save} />
    </div>
    <div class="brewread">
      <p class="brewlabel">the engine's read</p>
      {#if job?.engine}<p class="brewreadtext">{job.engine}</p>
      {:else}<p class="brewunset">not measured yet</p>{/if}
      <p class="brewsrc">cards like it, and the decks that play them</p>
    </div>
    <div class="brewread">
      <p class="brewlabel">the AI's read</p>
      {#if job?.model}<p class="brewreadtext">{job.model}</p>
      {:else}<p class="brewunset">not read yet</p>{/if}
      <p class="brewsrc">from the card's own text</p>
    </div>
  </div>
  {#if said >= 2}
    <p class="note brewreadnote">Three readings, not a vote. Where they differ,
      that is worth knowing — yours leads, and the AI argues only with numbers.</p>
  {/if}
</section>
