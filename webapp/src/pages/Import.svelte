<script lang="ts">
  import { get, post } from '../lib/api'
  import { link, withUser } from '../lib/router.svelte'
  import BuildDeck from '../components/BuildDeck.svelte'

  let name = $state('')
  let fmt = $state('commander')
  let decklist = $state('')
  let result = $state<any | null>(null)
  let error = $state('')
  let busy = $state(false)
  let llm = $state(false)

  $effect(() => { document.title = 'import · Whetstone' })
  // This page has no bundle of its own, so it asks whether the builder exists.
  $effect(() => { get('/api/meta').then(m => (llm = m.llm)).catch(() => (llm = false)) })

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
  <h1 class="title">Import a deck</h1>
  <p class="meta">Paste a decklist from Moxfield, Archidekt, Arena, ManaBox or
    anywhere else. Lines like <span style="font-family:'IBM Plex Mono',monospace">1 Sol Ring</span> are all it needs.</p>
</header>

{#if result}
  <div class="result">
    <h2>{result.name} is in — {result.cards} cards.</h2>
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
{#if error}
  <div class="result problem">
    <h2>That didn't work</h2>
    <p class="note">{error}</p>
  </div>
{/if}

<form class="importform" onsubmit={submit}>
  <div class="frow">
    <label class="grow">Deck name
      <input bind:value={name} placeholder="leave blank to name it after the commander" />
    </label>
    <label>Format
      <select bind:value={fmt}>
        <option value="commander">Commander</option>
        <option value="modern">Modern</option>
      </select>
    </label>
  </div>
  <label>Decklist
    <textarea bind:value={decklist} required placeholder={'Commander\n1 Aurelia, Exemplar of Justice\n\nDeck\n1 Sol Ring\n1 Arcane Signet\n35 Mountain\n…'}></textarea>
  </label>
  <div class="actions">
    <button class="btn primary" type="submit" disabled={busy}>
      {busy ? 'Importing…' : 'Import deck'}</button>
    <span class="note">The deck is checked automatically as soon as it lands.</span>
  </div>
</form>

{#if llm}
  <BuildDeck onresult={(r) => { result = r; error = ''; window.scrollTo({ top: 0 }) }} />
{/if}
