<script lang="ts">
  import { route } from '../lib/router.svelte'
  import { formats, type Format } from '../lib/api'
  import { populationNote } from '../lib/util'

  /** The finished deck goes back to the import page, which owns the one
      result panel both paths share. */
  let { onresult }: { onresult: (r: any) => void } = $props()

  let commander = $state('')
  let theme = $state('')
  let fmt = $state('commander')

  // The SAME list Import's select reads, from the same cached fetch (C5).
  // These two selects sit 650px apart on one page and used to disagree about
  // how many formats exist -- three here, two there, eight in the engine.
  let fmts = $state<Format[]>([])
  $effect(() => { formats().then(f => (fmts = f)).catch(() => (fmts = [])) })
  const measured = $derived(fmts.filter(f => f.measured))
  const unmeasured = $derived(fmts.filter(f => !f.measured))
  const chosen = $derived(fmts.find(f => f.key === fmt) ?? null)

  let budget = $state('')
  let bracket = $state('')
  let preferOwned = $state(true)
  let stage = $state('')
  let problems = $state<string[]>([])
  let error = $state('')
  let busy = $state(false)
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
    verifying: 'Checking every card against the corpus…',
    revising: 'Found problems — sending them back for one revision…',
    landing: 'Landing the deck and auditing it…',
  }

  const needsBrief = $derived(!commander.trim() && !theme.trim())

  async function build(e: SubmitEvent) {
    e.preventDefault()
    if (busy || needsBrief) return
    busy = true; error = ''; problems = []; stage = 'drafting'
    draft = ''; thinking = ''
    stageSince = Date.now(); now = Date.now()
    // Cleared in the `finally` below, without exception: an interval that
    // outlives its request keeps a dead clock ticking on the page.
    const tick = setInterval(() => (now = Date.now()), 1000)
    try {
      const user = route.params.get('user')
      const r = await fetch(`/api/build${user ? `?user=${encodeURIComponent(user)}` : ''}`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          commander: commander.trim(), theme: theme.trim(), format: fmt,
          budget: budget ? Number(budget) : null,
          bracket: bracket ? Number(bracket) : null,
          prefer_owned: preferOwned,
        }),
      })
      if (!r.ok || !r.body) throw new Error((await r.json().catch(() => null))?.detail ?? r.statusText)
      const reader = r.body.getReader()
      const dec = new TextDecoder()
      let buf = ''
      for (;;) {
        const { done, value } = await reader.read()
        if (done) break
        buf += dec.decode(value, { stream: true })
        let i
        while ((i = buf.indexOf('\n\n')) >= 0) {
          const chunk = buf.slice(0, i)
          buf = buf.slice(i + 2)
          if (!chunk.startsWith('data: ')) continue
          const d = JSON.parse(chunk.slice(6))
          if (d.error) throw new Error(d.error)
          if (d.thinking) thinking += d.thinking
          if (d.delta) draft += d.delta
          // A revision restarts the list from scratch, so the panel must too
          // or the two drafts concatenate into a 200-card deck on screen.
          if (d.stage === 'revising') { draft = ''; thinking = '' }
          if (d.stage && d.stage !== stage) { stage = d.stage; stageSince = Date.now() }
          if (d.problems) problems = d.problems
          if (d.stage === 'done') { onresult(d); commander = ''; theme = '' }
        }
      }
    } catch (err: any) {
      error = String(err.message ?? err)
    } finally {
      clearInterval(tick)
      busy = false; stage = ''; stageSince = 0
    }
  }
</script>

<div class="layerhead" style="margin-top:var(--s4)">
  <h2>Or have Claude draft one</h2><span class="line"></span>
  <span class="n">the engine checks every card</span>
</div>

<form class="importform" onsubmit={build}>
  <div class="frow">
    <label class="grow">Commander
      <input bind:value={commander} disabled={busy}
             placeholder="a legendary creature — or leave blank and describe a theme" />
    </label>
    <label>Format
      <select bind:value={fmt} disabled={busy}>
        {#if fmts.length}
          {#if measured.length}
            <optgroup class="fmtgroup" label="measured against a population">
              {#each measured as f (f.key)}<option value={f.key}>{f.name}</option>{/each}
            </optgroup>
          {/if}
          {#if unmeasured.length}
            <optgroup class="fmtgroup" label="checks only — no measured population yet">
              {#each unmeasured as f (f.key)}<option value={f.key}>{f.name}</option>{/each}
            </optgroup>
          {/if}
        {:else}
          <option value="commander">Commander</option>
        {/if}
      </select>
    </label>
  </div>
  <!-- One slot, one line, whichever format is chosen: what this deck will be
       measured against, or plainly that nothing measures it yet (D3/D15). The
       optgroup labels say it too, but a collapsed select shows neither. -->
  {#if chosen}
    <p class="note popnote" class:unmeasured={!chosen.measured}>{populationNote(chosen)}</p>
  {/if}
  <label>Theme
    <input bind:value={theme} disabled={busy}
           placeholder="what the deck should do — “lifegain aggro”, “Burn”, “blink value”" />
  </label>
  <div class="frow">
    <label>Budget
      <input bind:value={budget} disabled={busy} type="number" min="0" step="10"
             placeholder="$ for the whole deck" />
    </label>
    <label>Bracket
      <select bind:value={bracket} disabled={busy}>
        <option value="">any</option>
        <option value="1">1 — just for fun</option>
        <option value="2">2 — precon strength</option>
        <option value="3">3 — upgraded</option>
        <option value="4">4 — optimised</option>
        <option value="5">5 — cEDH</option>
      </select>
    </label>
    <label class="check">
      <input type="checkbox" bind:checked={preferOwned} disabled={busy} />
      Prefer cards I own
    </label>
  </div>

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
  {/if}
  {#if error}<p class="note" style="color:var(--error)">{error}</p>{/if}

  <div class="actions">
    <button class="btn primary" type="submit" disabled={busy || needsBrief}
            aria-describedby={needsBrief ? 'buildwhy' : undefined}>
      {busy ? 'Building…' : 'Build me a deck'}</button>
    <!-- A grey button that says nothing is a dead end (5a finding 23): the
         form has five inputs and only two of them unlock it, so the reason
         has to sit beside the button rather than be deduced from it. -->
    {#if needsBrief}
      <span class="note why" id="buildwhy">Add a commander or a theme first.</span>
    {/if}
    <span class="note">One build costs a few tens of cents of API use, and takes
      a minute or two. The deck is audited the moment it lands.</span>
  </div>
</form>
