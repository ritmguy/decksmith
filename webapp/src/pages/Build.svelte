<!--
  Build — a deck by talking, not by filling in six fields.

  The form this replaces asked for commander, theme, format, budget, bracket
  and prefer-owned in one shot and then spent 43-70 seconds building whatever
  it was handed. Nothing could ask what "jeskai control - spicy" meant, so
  nothing did: the brief became the deck AND its name.

  **What the conversation is for (plan D1): settling a brief, with the engine
  talking back.** Not collecting the six fields — six turns to fill six fields
  is worse than a form. The value is that the engine can answer while you are
  still deciding ("Jeskai Control is 8% of the Standard field and runs Tablet
  of Discovery in 96% of its decks"), which only became possible when the
  advisor learned to read the corpus at all.

  So the model is held to two rules that matter here: at most two questions in
  the whole conversation, and an offer to build on every turn. Someone who
  wants to type six words and get a deck must never be made to have a
  conversation to get one — the first message can settle the brief outright,
  and usually does.

  Import keeps the other intent. Bringing a deck IN (paste, scan) and making
  one UP are different jobs; they shared a page, two format selects and one
  repeated population note until this split them.
-->
<script lang="ts">
  import { get, post } from '../lib/api'
  import { link, withUser } from '../lib/router.svelte'
  import { readSse } from '../lib/stream'
  import BuildDeck from '../components/BuildDeck.svelte'
  import ImportModal from '../components/ImportModal.svelte'
  import Prose from '../components/Prose.svelte'
  import Scanner from '../components/Scanner.svelte'
  import State from '../components/State.svelte'
  import { route } from '../lib/router.svelte'

  type Msg = { role: 'user' | 'assistant'; content: string; thinking?: string }

  let messages = $state<Msg[]>([])
  let draft = $state('')
  let busy = $state(false)
  let error = $state('')
  let llm = $state<boolean | null>(null)
  // Decision B's server half: the OCR assets either exist on this host or they
  // do not, and when they do not the UI renders no scan affordance at all.
  let scan = $state(false)
  // `/import` is still a URL. It opens this page with the dialog up, so a
  // bookmark keeps working and the modal is linkable.
  let importing = $state(route.path === '/import')
  let scanning = $state(false)
  // The settled brief. Arrives as its own SSE event, never dug out of prose.
  let spec = $state<Record<string, any> | null>(null)
  // The brief the RUN is using, frozen when the button is pressed: editing on
  // afterwards must not change the deck being built underneath it.
  let running = $state<Record<string, any> | null>(null)
  let result = $state<any | null>(null)

  let since = $state(0)
  let now = $state(0)
  const waited = $derived(since ? Math.floor((now - since) / 1000) : 0)

  $effect(() => { document.title = 'build · Whetstone' })
  $effect(() => {
    get('/api/meta').then(m => { llm = m.llm; scan = m.scan })
                    .catch(() => { llm = false; scan = false })
  })

  // D2: the scanner does not know where its names go. Here they go through the
  // SAME import the paste box uses, so a misread card is reported as an
  // unresolved line exactly like a typo -- nothing new to handle.
  async function land(names: string[], cmdr: string | null) {
    error = ''
    try {
      landed(await post('/api/scan/land', { names, commander: cmdr }))
      scanning = false
    } catch (err: any) {
      error = String(err.message ?? err)
      scanning = false
    }
  }

  function landed(r: any) {
    result = r
    importing = false
    window.scrollTo({ top: 0 })
  }

  const STARTERS = [
    'Jeskai control in Standard, something spicy',
    'A Meren graveyard deck for about $50',
    'Modern, mostly cards I already own',
  ]

  async function send(q?: string) {
    const text = (q ?? draft).trim()
    if (!text || busy) return
    draft = ''
    error = ''
    messages.push({ role: 'user', content: text })
    // Take the PROXY back out of the array — mutating the object we pushed
    // would write to the raw copy and nothing would render.
    const reply = messages[messages.push({ role: 'assistant', content: '' }) - 1]
    busy = true
    since = Date.now(); now = Date.now()
    const tick = setInterval(() => (now = Date.now()), 1000)
    try {
      await readSse(withUser('/api/build/brief'),
                    { messages: messages.slice(0, -1).map(m => ({ role: m.role, content: m.content })) },
                    d => {
        if (d.thinking) reply.thinking = (reply.thinking ?? '') + d.thinking
        if (d.delta) reply.content += d.delta
        // The brief, typed. The page never parses prose for it.
        if (d.spec) spec = d.spec as Record<string, any>
      })
      if (!reply.content) reply.content = '(no answer)'
    } catch (e: any) {
      error = String(e.message ?? e)
      if (!reply.content) messages.pop()
    } finally {
      clearInterval(tick)
      since = 0
      busy = false
    }
  }

  function key(e: KeyboardEvent) {
    // Enter sends, Shift+Enter breaks the line: the box is one sentence more
    // often than it is a paragraph.
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
  }

  const money = (v: any) => (v === null || v === undefined || v === '' ? null : `$${v}`)
</script>

<header class="pagehead">
  <p class="eyebrow"><span>build</span></p>
  <h1 class="title plain">Build a deck</h1>
  <p class="meta">Say what you want and the engine answers from the real field
    while you decide. It asks at most twice, and it will build the moment you
    tell it to.</p>
  <!-- The other intent, kept as the transaction it is. A deck you ALREADY
       have does not need a conversation; it needs a box to paste into. -->
  <p class="doorways">
    <span class="note">Already have a deck?</span>
    <button class="btn" onclick={() => (importing = true)}>Paste a decklist</button>
    {#if scan}
      <button class="btn scanbtn" onclick={() => (scanning = true)}>
        <span class="lens" aria-hidden="true"></span>Scan cards</button>
    {/if}
  </p>
</header>

{#if llm === false && !result}
  <!-- Graceful absence, and NOT a dead end: this is the only doorway now, so
       with no provider the page still has to make a deck. Pasting and
       scanning need no model at all. -->
  <State kind="empty" text="No model is configured, so there is nothing to talk to."
         action={{ label: 'Paste a decklist', onclick: () => (importing = true) }}>
    <p class="note">Building a deck needs an LLM provider. Pasting one in, or
      scanning it with the camera, does not — both are above.</p>
  </State>
{:else if result}
  <div class="result">
    <h2>{result.name} is in — {result.cards} card{result.cards === 1 ? '' : 's'}.</h2>
    {#if result.commander}<p class="note">Commander: {result.commander}</p>{/if}
    {#if result.unresolved?.length}
      <p class="note" style="color:var(--warn)">
        {result.unresolved.length} line{result.unresolved.length === 1 ? ' was' : 's were'}
        not recognised as a card and left out:</p>
      <ul>{#each result.unresolved as n}<li>{n}</li>{/each}</ul>
    {/if}
    <p style="margin:.8rem 0 0">
      <a class="btn primary" href={withUser(`/deck/${result.deck_id}`)} use:link
        >Open {result.name}</a>
      <button class="btn" onclick={() => { result = null; spec = null; running = null; messages = [] }}
        >Build another</button></p>
  </div>
{:else}
  <div class="chat brief">
    {#if messages.length === 0}
      <div class="chatstart">
        <p class="invite">What should this deck do?</p>
        <p class="grounding">Name a commander, an archetype, a budget — or just
          a feeling. The engine knows what the format is actually playing.</p>
        <div class="starters">
          {#each STARTERS as s}
            <button class="btn" onclick={() => send(s)} disabled={busy}>{s}</button>
          {/each}
        </div>
      </div>
    {/if}

    {#each messages as m, i (i)}
      <div class="msg {m.role}">
        {#if m.role === 'user'}
          <p class="said">{m.content}</p>
        {:else}
          {#if m.thinking && !m.content}
            <p class="thinkfeed">{m.thinking.slice(-420)}</p>
          {/if}
          <Prose text={m.content} />
          {#if busy && !m.content && i === messages.length - 1 && waited >= 2}
            <p class="note"><span class="cursor">▋</span> thinking… {waited}s</p>
          {/if}
        {/if}
      </div>
    {/each}

    {#if error}<p class="note" style="color:var(--error)">{error}</p>{/if}

    <!-- The brief, once it is settled. Shown as what it IS -- the six values
         the builder and the verifier both read -- so the thing about to eat a
         minute of API time is legible before it starts. -->
    {#if spec && !running}
      <div class="briefcard">
        <p class="brieflead"><span class="exlabel">the brief</span>
          <b>{spec.name}</b></p>
        <p class="briefline">
          <span>{spec.format}</span>
          {#if spec.commander}<span class="dot">·</span><span>{spec.commander}</span>{/if}
          {#if money(spec.budget)}<span class="dot">·</span><span>{money(spec.budget)}</span>{/if}
          {#if spec.bracket}<span class="dot">·</span><span>bracket {spec.bracket}</span>{/if}
          {#if spec.prefer_owned}<span class="dot">·</span><span>prefers cards you own</span>{/if}
        </p>
        {#if spec.theme}<p class="note brieftheme">{spec.theme}</p>{/if}
        <div class="actions">
          <button class="btn primary" onclick={() => (running = spec)} disabled={busy}
            >Build it</button>
          <span class="note">A minute or two, and a few tens of cents of API
            use. Say anything below to change it first.</span>
        </div>
      </div>
    {/if}

    {#if running}
      <BuildDeck spec={running}
                 onresult={(r) => { result = r; window.scrollTo({ top: 0 }) }} />
    {:else}
      <form class="composer" onsubmit={e => { e.preventDefault(); send() }}>
        <textarea bind:value={draft} onkeydown={key} disabled={busy} rows="2"
          placeholder={messages.length ? 'change something, or say “build it”'
                                       : 'a commander, an archetype, a budget…'}
          aria-label="What should this deck do?"></textarea>
        <button class="btn primary" type="submit" disabled={busy || !draft.trim()}
          >{busy ? 'Thinking…' : 'Send'}</button>
      </form>
    {/if}
  </div>
{/if}

{#if importing}
  <ImportModal {scan} onresult={landed}
               onScan={() => { importing = false; scanning = true }}
               onClose={() => (importing = false)} />
{/if}
{#if scanning}
  <Scanner commander={true} onDone={land} onClose={() => (scanning = false)} />
{/if}
