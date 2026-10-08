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

  **Commander only, since Brew (plans/brew.md D22).** A 60-card deck "needs to
  be more thoughtful and understand what the user is trying to do" (D1), so
  it is built WITH the person in Brew rather than here in one shot. The brief
  offers only Commander-type formats; a brief that still settles on a 60-card
  format offers "Open in Brew" where "Build it" was, and carries the brief
  across as the brew's seed. Import is unchanged and takes every format --
  bringing a deck in is a transaction, not a conversation.
-->
<script lang="ts">
  import { get, post, formats, createBrew, type BrewHandoff, type Format } from '../lib/api'
  import { link, navigate } from '../lib/router.svelte'
  import { firstTurn } from '../lib/brew'
  import { severityLine } from '../lib/util'
  import { readSse } from '../lib/stream'
  import BuildDeck from '../components/BuildDeck.svelte'
  import ImportModal from '../components/ImportModal.svelte'
  import Prose from '../components/Prose.svelte'
  import Scanner from '../components/Scanner.svelte'
  import State from '../components/State.svelte'
  import { route } from '../lib/router.svelte'
  import type { LandingResult } from '../lib/types'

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
  // What the scanner is landing INTO, collected by the import dialog. Null
  // when the camera is closed.
  let scanning = $state<{ name: string; fmt: string; cmdr: boolean } | null>(null)
  // The settled brief. Arrives as its own SSE event, never dug out of prose.
  let spec = $state<Record<string, any> | null>(null)
  // The brief the RUN is using, frozen when the button is pressed: editing on
  // afterwards must not change the deck being built underneath it.
  let running = $state<Record<string, any> | null>(null)
  let result = $state<any | null>(null)
  // Which door the deck came in by, so the result offers the SAME door again
  // (D7). A pasted deck's result said "Build another", which cleared the page
  // back to the chat -- the one thing someone importing their pod's six decks
  // did not want to do next.
  let resultFrom = $state<'import' | 'build'>('build')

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
      landed(await post('/api/scan/land', {
        names, commander: cmdr,
        name: scanning?.name ?? '', format: scanning?.fmt ?? 'commander' }))
    } catch (err: any) {
      error = String(err.message ?? err)
    } finally {
      scanning = null
    }
  }

  function landed(r: LandingResult) {
    result = r
    resultFrom = 'import'
    importing = false
    window.scrollTo({ top: 0 })
  }

  // The empty state used to CLAIM the engine knows the field and then offer
  // three hardcoded sentences. These are the archetypes people are actually
  // registering, with their share, so the first thing on the page is a
  // measurement rather than an assertion about one.
  let openers = $state<any[]>([])
  $effect(() => {
    get('/api/build/openers').then(r => (openers = r.openers ?? []))
                             .catch(() => (openers = []))
  })
  // The fallback is not "nothing": a corpus with no ingested field still
  // builds decks, it just cannot say what the field is doing.
  const FALLBACK = [
    'A Meren graveyard deck for about $50',
    'Something aggressive I can build from cards I own',
  ]

  // Editing the brief needs the format list the import dialog also reads --
  // one cached fetch, one source of formats (C5).
  let fmts = $state<Format[]>([])
  $effect(() => { formats().then(f => (fmts = f)).catch(() => (fmts = [])) })
  const specFmt = $derived(fmts.find(f => f.key === spec?.format) ?? null)
  // D22: what this page builds. The engine's own `has_commander`, never a
  // list of keys typed in here.
  const cmdrFmts = $derived(fmts.filter(f => f.has_commander))
  // A brief that settled on a 60-card format goes to Brew instead of being
  // built here. Unknown until the format table arrives, and then "Build it"
  // stays: the server is the one that refuses a constructed build.
  const toBrew = $derived(!!specFmt && !specFmt.has_commander)
  let editing = $state(false)

  // The starters are the openers the server measured, Commander ones only:
  // a page that builds Commander advertising "Izzet Prowess in Modern" would
  // be offering the one kind of deck it hands elsewhere. The fallback fills
  // the row out to two.
  const starters = $derived.by(() => {
    // Before the format table arrives, the server's own sign: a Commander
    // opener is the one with no field share.
    const own = openers.filter(o => fmts.find(f => f.key === o.format)?.has_commander ?? o.share == null)
    return { openers: own, fill: FALLBACK.slice(own.length) }
  })

  // "Open in Brew": the brief becomes the brew's seed -- an idea, in the words
  // the conversation settled on, with the named card along if there was one
  // -- and the brew opens with that as its first turn. Bo3 and high effort,
  // Brew's own defaults (D8, D12); both are one tap to change there.
  //
  // `made` is the server's own handoff, when there is one: `/api/build`
  // answers a 60-card spec with a 400 carrying a ready seed (D22), which only
  // happens if "Build it" was pressed before the format table could say the
  // brief was a 60-card one. Either way the same POST, the same page.
  let handing = $state(false)
  async function openInBrew(made?: BrewHandoff) {
    if ((!spec && !made) || handing) return
    const h: BrewHandoff = made ?? {
      format: String(spec?.format),
      seed: { kind: 'idea',
              text: String(spec?.theme || spec?.name || '').trim()
                    || `A ${specFmt?.name ?? spec?.format} deck`,
              ...(String(spec?.commander ?? '').trim()
                  ? { card: String(spec?.commander).trim() } : {}) },
      name: String(spec?.name ?? ''),
    }
    handing = true
    error = ''
    try {
      const r = await createBrew({ seed: h.seed, format: h.format, bo: 3, effort: 'high',
                                   name: h.name?.trim() || undefined })
      firstTurn.set(r.deck_id, h.seed.text)
      navigate(`/brew/${r.deck_id}`)
    } catch (e: any) {
      error = String(e.message ?? e)
    } finally {
      handing = false
    }
  }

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
      await readSse('/api/build/brief',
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

  // A starter FILLS the box; it does not send (first-look D2). Tapping one
  // used to spend a model turn on what looked like browsing the suggestions,
  // and the cost note sat only under the box it bypassed. Now the words land
  // where they can be read, changed or sent -- one more tap, nothing spent by
  // looking. The caret goes to the end so "…for about $50" is a keystroke away.
  let composer = $state<HTMLTextAreaElement | null>(null)
  function start(text: string) {
    draft = text
    queueMicrotask(() => {
      composer?.focus()
      composer?.setSelectionRange(text.length, text.length)
    })
  }

  function key(e: KeyboardEvent) {
    // Enter sends, Shift+Enter breaks the line: the box is one sentence more
    // often than it is a paragraph.
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
  }

  const money = (v: string | number | null | undefined) =>
    (v === null || v === undefined || v === '' ? null : `$${v}`)
</script>

<header class="pagehead">
  <p class="eyebrow"><span>build</span></p>
  <h1 class="title plain">Build a Commander deck</h1>
  <p class="meta">Say what you want and the AI answers from what decks like it
    play while you decide. It asks at most twice, and it will build the moment
    you tell it to.</p>
  <!-- The other intent, kept as the transaction it is. A deck you ALREADY
       have does not need a conversation; it needs a box to paste into. -->
  <p class="doorways">
    <span class="note">Already have a deck?</span>
    <button class="btn" onclick={() => (importing = true)}
      >{scan ? 'Paste or scan it' : 'Paste a decklist'}</button>
  </p>
  <!-- The third doorway (D22): 60-card decks are brewed, not built. Only
       with the AI, like Brew's nav link. -->
  {#if llm}
    <p class="doorways">
      <span class="note">Building a 60-card deck?</span>
      <a class="btn" href="/brew" use:link>Brew it with the AI</a>
    </p>
  {/if}
</header>

{#if llm === false && !result}
  <!-- Graceful absence, and NOT a dead end: this is the only doorway now, so
       with no provider the page still has to make a deck. Pasting and
       scanning need no model at all. -->
  <State kind="empty" text="The AI isn't switched on for this Whetstone."
         action={{ label: 'Paste a decklist', onclick: () => (importing = true) }}>
    <p class="note">Building a deck needs the AI. Pasting one in, or
      scanning it with the camera, does not — both are above.</p>
  </State>
{:else if result}
  <div class="result">
    <h2>{result.name} is in — {result.cards} card{result.cards === 1 ? '' : 's'}.</h2>
    <!-- The audit ran the moment it landed, so the one thing this app is FOR
         is already known here. Saying "100 cards" and stopping was the
         creation flow going quiet about the measurement it had just taken. -->
    {#if result.findings}
      <p class="sevline" class:err={result.findings.errors}
         class:wrn={!result.findings.errors && result.findings.warns}>
        {severityLine(result.findings.errors, result.findings.warns)}</p>
    {/if}
    {#if result.commander}<p class="note">Commander: {result.commander}</p>{/if}
    {#if result.unresolved?.length}
      <p class="note" style="color:var(--warn)">
        {result.unresolved.length} line{result.unresolved.length === 1 ? ' was' : 's were'}
        not recognised as a card and left out:</p>
      <ul>{#each result.unresolved as n}<li>{n}</li>{/each}</ul>
    {/if}
    <p style="margin:.8rem 0 0">
      <a class="btn primary" href="/deck/{result.deck_id}" use:link
        >Open {result.name}</a>
      {#if resultFrom === 'import'}
        <button class="btn" onclick={() => { result = null; importing = true }}
          >Add another deck</button>
      {:else}
        <button class="btn" onclick={() => { result = null; spec = null; running = null; messages = [] }}
          >Build another</button>
      {/if}</p>
  </div>
{:else}
  <div class="chat brief">
    {#if messages.length === 0}
      <div class="chatstart">
        <p class="invite">What should this deck do?</p>
        <!-- Commander words since D22: "an archetype" and "what the format is
             playing" described the constructed field this page no longer
             builds for. -->
        <p class="grounding">Name a commander, a theme, a budget — or just a
          feeling. It knows what decks like it actually play. Tap a suggestion
          to start from it.</p>
        <div class="starters">
          {#each starters.openers as o (o.text)}
            <button class="btn opener" onclick={() => start(o.text)} disabled={busy}>
              <span>{o.text}</span>
              <!-- A Commander starter has no field to be a share of. -->
              {#if o.share != null}
                <span class="oshare">{(o.share * 100).toFixed(0)}% of the field</span>
              {/if}
            </button>
          {/each}
          {#each starters.fill as s}
            <button class="btn" onclick={() => start(s)} disabled={busy}>{s}</button>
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
      <!-- EDITABLE, and that is the point. The model set `prefer_owned` here
           without being asked and picked no budget; changing either used to
           mean typing a sentence and waiting another 10-20s for a model turn.
           A brief is six known values, so direct manipulation beats a
           conversation for adjusting it — this is the one virtue the deleted
           form had, kept as the RESULT of the conversation rather than as a
           parallel way in. -->
      <div class="briefcard">
        <p class="brieflead"><span class="exlabel">the brief</span>
          {#if editing}
            <input class="briefname" bind:value={spec.name} aria-label="Deck name"
                   maxlength="120" />
          {:else}
            <b>{spec.name}</b>
          {/if}
          <span class="sp" style="flex:1"></span>
          <button class="listtoggle" style="font-style:normal"
                  onclick={() => (editing = !editing)}
            >{editing ? 'done' : 'adjust'}</button>
        </p>

        {#if editing}
          <div class="briefedit">
            {#if toBrew}
              <!-- Not a select: this page builds none of the formats a 60-card
                   brief could be moved to, so the format is stated, and the
                   way forward is the button below. -->
              <label>Format
                <input value="{specFmt?.name} — built in Brew" readonly />
              </label>
            {:else}
              <label>Format
                <select bind:value={spec.format}>
                  {#each cmdrFmts as f (f.key)}<option value={f.key}>{f.name}</option>{/each}
                </select>
              </label>
            {/if}
            {#if !toBrew}
              <!-- A bracket, a budget and owned cards are the Commander
                   builder's; Brew has none of them (D16), so a brief on its
                   way there does not offer to set them. -->
              {#if specFmt?.has_commander}
                <label class="grow">Commander
                  <input bind:value={spec.commander}
                         placeholder="a legendary creature" />
                </label>
              {/if}
              <label>Budget
                <input type="number" min="0" step="10" bind:value={spec.budget}
                       placeholder="$ whole deck" />
              </label>
              <label>Bracket
                <select bind:value={spec.bracket}>
                  <option value={null}>any</option>
                  <option value={1}>1 — just for fun</option>
                  <option value={2}>2 — precon strength</option>
                  <option value={3}>3 — upgraded</option>
                  <option value={4}>4 — optimised</option>
                  <option value={5}>5 — cEDH</option>
                </select>
              </label>
              <label class="check">
                <input type="checkbox" bind:checked={spec.prefer_owned} />
                Prefer cards I own
              </label>
            {/if}
            <label class="grow theme">Theme
              <textarea bind:value={spec.theme} rows="3"
                        placeholder="what the deck should do"></textarea>
            </label>
          </div>
          {#if specFmt && !specFmt.measured}
            <p class="note popnote unmeasured">Nothing measures {specFmt.name} yet —
              the deck will be built and checked, but not compared.</p>
          {/if}
        {:else}
          <p class="briefline">
            <span>{spec.format}</span>
            {#if spec.commander}<span class="dot">·</span><span>{spec.commander}</span>{/if}
            {#if money(spec.budget)}<span class="dot">·</span><span>{money(spec.budget)}</span>{/if}
            {#if spec.bracket}<span class="dot">·</span><span>bracket {spec.bracket}</span>{/if}
            {#if spec.prefer_owned}<span class="dot">·</span><span>prefers cards you own</span>{/if}
          </p>
          {#if spec.theme}<p class="note brieftheme">{spec.theme}</p>{/if}
        {/if}

        <div class="actions">
          {#if toBrew}
            <button class="btn primary" onclick={() => openInBrew()} disabled={busy || handing}
              >{handing ? 'Opening…' : 'Open in Brew'}</button>
            <span class="note">{specFmt?.name} is a 60-card format, and those are
              built in Brew: together, a few cards at a time, with you deciding
              what stays. This brief becomes its first message.</span>
          {:else}
            <button class="btn primary" onclick={() => (running = { ...spec })} disabled={busy}
              >Build it</button>
            <span class="note">Takes a minute or two, and costs a few tens of
              cents. Adjust it here, or say anything below to change it.</span>
          {/if}
        </div>
      </div>
    {/if}

    {#if running}
      <BuildDeck spec={running}
                 onresult={(r) => { result = r; resultFrom = 'build'; window.scrollTo({ top: 0 }) }}
                 onbrew={(h) => { running = null; openInBrew(h) }}
                 oncancel={() => (running = null)} />
    {:else}
      <form class="composer" onsubmit={e => { e.preventDefault(); send() }}>
        <textarea bind:this={composer} bind:value={draft} onkeydown={key} disabled={busy} rows="2"
          placeholder={messages.length ? 'change something, or say “build it”'
                                       : 'a commander, a theme, a budget…'}
          aria-label="What should this deck do?"></textarea>
        <button class="btn primary" type="submit" disabled={busy || !draft.trim()}
          >{busy ? 'Thinking…' : 'Send'}</button>
      </form>
    {/if}
  </div>
{/if}

{#if importing}
  <ImportModal {scan} onresult={landed}
               onScan={(name, fmt, cmdr) => { importing = false
                                              scanning = { name, fmt, cmdr } }}
               onClose={() => (importing = false)} />
{/if}
{#if scanning}
  <!-- `commander` only controls whether a scanned card can be MARKED as the
       commander, so it follows the format the dialog chose. -->
  <Scanner commander={scanning.cmdr} onDone={land}
           onClose={() => (scanning = null)} />
{/if}
