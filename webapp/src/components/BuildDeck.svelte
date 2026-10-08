<!--
  BuildDeck — the RUNNER. It takes a settled brief and shows the build.

  It used to own a six-field form as well, which is the thing Chris called
  "not great": commander, theme, format, budget, bracket and prefer-owned in
  one shot, then 43-70 seconds of building whatever it was handed, with no
  turn in which anything could ask what "jeskai control - spicy" meant. The
  asking moved to `pages/Build.svelte`; what stayed is the part that was
  always right — making a long wait legible.

  Props
    spec       the brief, exactly the dict `/api/build` and `verify_draft`
               already read (plan D2: the spec survives, the chat fills it)
    onresult   (event) => void, given the `done` event
    onbrew     (handoff) => void, optional — the server refused to build
               because the brief is a 60-card deck (D22: those are brewed),
               and its 400 carried the ready-made `POST /api/brew` body. The
               page normally never gets here (it offers "Open in Brew" for a
               60-card brief), so this is the backstop, not the path.
    oncancel   () => void — the run was abandoned. SAFE by construction:
               `build_deck` creates no deck, mutates nothing and deletes
               nothing until the landing stage, so a build stopped before
               then leaves no wreckage. Two minutes of watching a brief you
               already know is wrong is the thing this exists to end.
-->
<script lang="ts">
  import { readSse } from '../lib/stream'
  import { ApiError, type BrewHandoff } from '../lib/api'
  import type { LandingResult } from '../lib/types'

  let { spec, onresult, oncancel, onbrew }:
    { spec: Record<string, unknown>; onresult: (r: LandingResult) => void
      oncancel: () => void; onbrew?: (h: BrewHandoff) => void } = $props()

  let stage = $state('drafting')
  let problems = $state<string[]>([])
  let error = $state('')
  let busy = $state(true)
  // The model's list as it arrives. The wait is real -- two full-length calls
  // -- so the honest fix is to make the work visible rather than to name a
  // stage and go quiet for minutes.
  let draft = $state('')
  // Reasoning, not the answer. At effort=high the model thinks for about a
  // minute before the first card appears, so this is what fills the wait --
  // and it must never join `draft`, which is parsed as a decklist.
  let thinking = $state('')

  // A clock, because the wait is real and nothing else moves during it.
  // MEASURED: a build spends ~61s of its 65s thinking, and opus-5 returns its
  // reasoning signed but empty, so there is genuinely nothing to show but the
  // time. Ticked in the BROWSER rather than sent from the server: during that
  // minute the server generator is blocked inside provider.stream() and cannot
  // yield anything, so a server heartbeat would need a thread pumping a queue
  // to tell the page something it already knows.
  let stageSince = $state(0)
  let now = $state(0)
  const waited = $derived(stageSince ? Math.floor((now - stageSince) / 1000) : 0)
  // Only for the stages that WAIT on the model. "Checking every card" is
  // measured in milliseconds; a clock beside it would imply a problem.
  const SLOW = new Set(['drafting', 'revising'])
  const lines = $derived(
    draft.split('\n').map(l => l.trim())
         .filter(l => /^\d+\s+\S/.test(l)))
  const drafted = $derived(
    lines.reduce((n, l) => n + (parseInt(l, 10) || 0), 0))

  // The engine's own words for what it is doing. A build takes a minute or
  // two, so saying nothing is not an option.
  const SAYS: Record<string, string> = {
    drafting: 'Drafting a list…',
    // "the corpus" and "landing / auditing" were the engine's words, and in a
    // Magic app "lands" is a card type (first-look E2).
    verifying: 'Checking every card is real and legal…',
    revising: 'Found problems — sending them back for one revision…',
    landing: 'Saving the deck and checking it…',
  }

  // Starts on mount: this component only exists once the brief is settled and
  // the person has pressed the button, so there is nothing left to wait for.
  const ctl = new AbortController()
  let stopped = $state(false)
  $effect(() => {
    void run()
    // Unmounting IS abandoning: navigating away must not leave a fetch
    // reading a stream into a component that no longer exists.
    return () => ctl.abort()
  })

  function stop() {
    stopped = true
    ctl.abort()
    oncancel()
  }

  async function run() {
    stageSince = Date.now(); now = Date.now()
    // Cleared in the `finally` below, without exception: an interval that
    // outlives its request keeps a dead clock ticking on the page.
    const tick = setInterval(() => (now = Date.now()), 1000)
    try {
      await readSse('/api/build', spec, d => {
        if (d.thinking) thinking += d.thinking
        if (d.delta) draft += d.delta
        // A revision restarts the list from scratch, so the panel must too
        // or the two drafts concatenate into a 200-card deck on screen.
        if (d.stage === 'revising') { draft = ''; thinking = '' }
        if (d.stage && d.stage !== stage) { stage = d.stage; stageSince = Date.now() }
        if (d.problems) problems = d.problems as string[]
        if (d.stage === 'done') onresult(d as unknown as LandingResult)
      }, ctl.signal)
    } catch (err: any) {
      const handoff = err instanceof ApiError && err.status === 400 ? err.body?.brew : null
      if (handoff && onbrew) onbrew(handoff as BrewHandoff)
      // An abort is not a failure; it is the button working.
      else if (!stopped && err?.name !== 'AbortError') error = String(err.message ?? err)
    } finally {
      clearInterval(tick)
      busy = false; stage = ''; stageSince = 0
    }
  }
</script>

<div class="buildrun">
  {#if busy}
    <p class="note stageline"><span class="cursor">▋</span> {SAYS[stage] ?? 'Working…'}
      <!-- `.stageline` is a <p>, not a flex row, so the gap that separates
           `.dot` elsewhere does not apply here: without explicit spaces this
           renders as "…list…·12 cards so far". -->
      {#if SLOW.has(stage) && waited >= 2}{' '}<span class="dot">·</span>{' '}<span
        class="waited">{waited}s</span>{/if}
      {#if drafted}{' '}<span class="dot">·</span>{' '}<span>{drafted} cards so far</span>{/if}</p>
    <!-- Reasoning while it lasts; the card list replaces it the moment real
         output starts, because by then the thinking is finished and the cards
         are what the reader wants. -->
    {#if thinking && !lines.length}
      <p class="thinkfeed">{thinking.slice(-420)}</p>
    {/if}
    {#if lines.length}
      <!-- The tail, not the whole list: 100 lines would push the controls off
           the screen, and the interesting part is always what just arrived. -->
      <ul class="draftfeed">
        {#each lines.slice(-8) as l, i (i + l)}<li>{l}</li>{/each}
      </ul>
    {/if}
    {#if problems.length}
      <ul class="bullets">{#each problems as p}<li>{p}</li>{/each}</ul>
    {/if}
    <p class="actions">
      <button class="btn" type="button" onclick={stop}>Stop</button>
      <span class="note">Nothing is saved until the deck is finished, so stopping
        now leaves nothing behind.</span>
    </p>
  {/if}
  {#if error}<p class="note" style="color:var(--error)">{error}</p>{/if}
</div>
