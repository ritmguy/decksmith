<script lang="ts">
  import { get, post, formats, type Format } from '../lib/api'
  import { link, withUser } from '../lib/router.svelte'
  import { populationNote } from '../lib/util'
  import BuildDeck from '../components/BuildDeck.svelte'
  import Scanner from '../components/Scanner.svelte'
  import State from '../components/State.svelte'

  let name = $state('')
  let fmt = $state('commander')
  let decklist = $state('')
  let result = $state<any | null>(null)
  let error = $state('')
  let busy = $state(false)
  let llm = $state(false)
  // Decision B's server half: the OCR assets either exist on this host or they
  // do not, and when they do not the UI renders no scan affordance at all.
  let scan = $state(false)
  let scanning = $state(false)

  // Every format the engine registers, split by whether it can be MEASURED.
  // Hardcoding was the bug: this page offered two of eight and BuildDeck three,
  // 650px below it (5a finding 20). Empty until the fetch lands, and empty
  // forever if the engine is down -- the select falls back to Commander, which
  // is the default anyway, so the form still works.
  let fmts = $state<Format[]>([])
  $effect(() => { formats().then(f => (fmts = f)).catch(() => (fmts = [])) })
  const measured = $derived(fmts.filter(f => f.measured))
  const unmeasured = $derived(fmts.filter(f => !f.measured))
  const chosen = $derived(fmts.find(f => f.key === fmt) ?? null)

  $effect(() => { document.title = 'import · Whetstone' })
  // This page has no bundle of its own, so it asks whether the builder exists.
  $effect(() => {
    get('/api/meta').then(m => { llm = m.llm; scan = m.scan })
                    .catch(() => { llm = false; scan = false })
  })

  // D2: the scanner does not know where its names go. Here they go through the
  // SAME import the paste box uses, so a misread card is reported as an
  // unresolved line exactly like a typo -- nothing new to handle.
  async function land(names: string[], cmdr: string | null) {
    busy = true; error = ''; result = null
    try {
      result = await post('/api/scan/land',
                          { names, commander: cmdr, name, format: fmt })
      scanning = false
      window.scrollTo({ top: 0 })
    } catch (err: any) {
      error = String(err.message ?? err)
      scanning = false
    } finally { busy = false }
  }

  async function submit(e: SubmitEvent) {
    e.preventDefault()
    busy = true; error = ''; result = null
    try {
      result = await post('/api/import', { name, format: fmt, decklist })
      decklist = ''
    } catch (err: any) {
      error = String(err.message ?? err)
    } finally { busy = false }
  }
</script>

<header class="pagehead">
  <p class="eyebrow"><span>import</span></p>
  <!-- A category word, not a name: Cinzel is reserved for deck and role names
       (5a finding 23). -->
  <h1 class="title plain">Import a deck</h1>
  <p class="meta">Paste a decklist from Moxfield, Archidekt, Arena, ManaBox or
    anywhere else. Lines like <span style="font-family:'IBM Plex Mono',monospace">1 Sol Ring</span> are all it needs.</p>
</header>

{#if result}
  <div class="result">
    <!-- A scan lands one card at a time, so "1 cards" is now the common case
         rather than a rare one. -->
    <h2>{result.name} is in — {result.cards} card{result.cards === 1 ? '' : 's'}.</h2>
    {#if result.commander}<p class="note">Commander: {result.commander}</p>{/if}
    {#if result.unresolved.length}
      <p class="note" style="color:var(--warn)">
        {result.unresolved.length} line{result.unresolved.length === 1 ? ' was' : 's were'}
        not recognised as a card and left out — a typo, or a name we don't know:</p>
      <ul>{#each result.unresolved as n}<li>{n}</li>{/each}</ul>
    {/if}
    <p style="margin:.8rem 0 0"><a class="btn primary"
        href={withUser(`/deck/${result.deck_id}`)} use:link>Open {result.name}</a></p>
  </div>
{/if}
<!-- A failed import wore `.result.problem`, the same panel shape as the
     success above it. It now wears the one failed state (C7/D10): the rail,
     the `!` and a sentence that cannot be mistaken for a pass. No [ Try again ]
     button -- the retry is the form itself, still filled in, directly below. -->
{#if error}
  <State kind="failed" text="That import didn't work.">
    <p class="note">{error}</p>
  </State>
{/if}

<form class="importform" onsubmit={submit}>
  <div class="frow">
    <label class="grow">Deck name
      <input bind:value={name} placeholder="leave blank to name it after the commander" />
    </label>
    <label>Format
      <select bind:value={fmt} disabled={busy}>
        {#if fmts.length}
          <!-- Grouped by whether the engine can MEASURE the format, so the
               choice is informed BEFORE the paste rather than explained after
               the numbers come back wrong (D3). -->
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
  <label>Decklist
    <textarea bind:value={decklist} required placeholder={'Commander\n1 Aurelia, Exemplar of Justice\n\nDeck\n1 Sol Ring\n1 Arcane Signet\n35 Mountain\n…'}></textarea>
  </label>
  <div class="actions">
    <button class="btn primary" type="submit" disabled={busy}>
      {busy ? 'Importing…' : 'Import deck'}</button>
    {#if scan}
      <!-- The other way in. Same name and format above it, same import
           underneath it; only the way the names are gathered differs (D2). -->
      <button class="btn scanbtn" type="button" disabled={busy}
              onclick={() => (scanning = true)}>
        <span class="lens" aria-hidden="true"></span>Scan with the camera</button>
    {/if}
    <span class="note">The deck is checked automatically as soon as it lands.</span>
  </div>
  <!-- A big list resolves card by card and then audits, so the button going
       grey is not enough on its own: the wait needs a line saying what the
       wait is for (D12). -->
  {#if busy}
    <State kind="loading" text="Reading the decklist and checking every card…" />
  {/if}
</form>

{#if scanning}
  <Scanner commander={chosen?.has_commander ?? true}
           onDone={land} onClose={() => (scanning = false)} />
{/if}

{#if llm}
  <BuildDeck onresult={(r) => { result = r; error = ''; window.scrollTo({ top: 0 }) }} />
{/if}
