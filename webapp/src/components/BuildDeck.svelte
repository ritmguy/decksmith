<script lang="ts">
  import { route } from '../lib/router.svelte'

  /** The finished deck goes back to the import page, which owns the one
      result panel both paths share. */
  let { onresult }: { onresult: (r: any) => void } = $props()

  let commander = $state('')
  let theme = $state('')
  let fmt = $state('commander')
  let budget = $state('')
  let bracket = $state('')
  let preferOwned = $state(true)
  let stage = $state('')
  let problems = $state<string[]>([])
  let error = $state('')
  let busy = $state(false)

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
          if (d.stage) stage = d.stage
          if (d.problems) problems = d.problems
          if (d.stage === 'done') { onresult(d); commander = ''; theme = '' }
        }
      }
    } catch (err: any) {
      error = String(err.message ?? err)
    } finally {
      busy = false; stage = ''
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
        <option value="commander">Commander</option>
        <option value="modern">Modern</option>
        <option value="standard">Standard</option>
      </select>
    </label>
  </div>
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
    <p class="note stageline"><span class="cursor">▋</span> {SAYS[stage] ?? 'Working…'}</p>
    {#if problems.length}
      <ul class="bullets">{#each problems as p}<li>{p}</li>{/each}</ul>
    {/if}
  {/if}
  {#if error}<p class="note" style="color:var(--error)">{error}</p>{/if}

  <div class="actions">
    <button class="btn primary" type="submit" disabled={busy || needsBrief}>
      {busy ? 'Building…' : 'Build me a deck'}</button>
    <span class="note">One build costs a few tens of cents of API use, and takes
      a minute or two. The deck is audited the moment it lands.</span>
  </div>
</form>
