<!--
  BrewWorkspace -- `/brew/<id>`: one build in progress (D20).

  The conversation on the left, the draft on the right; on a phone they are
  two tabs, local `$state` like the deck page's, not routes. A status bar
  pinned above both says where the build is (D5, D32) -- pinned on every
  screen size, with the tabs, because brew 218's numbers were at the top of a
  page Chris had scrolled a long way down -- and a link opens the deck page
  for the full audit -- a brew IS a real deck from its first turn, so
  everything the app can say about a deck it can already say about this one.

  The draft pane is the server's `BrewState`, and the server is its truth:
  every strike, reopen and setting answers with the whole new state, and a
  finished turn reloads it. While a turn streams, `batch`, `thesis` and
  `risk` events update the pane in place so the person sees the cards land;
  the reload at the end of the turn replaces those guesses with the record.

  Draft edits wait while a turn is running. The turn marks the open batches
  kept when it starts (sending a message is what keeps them, D11) and applies
  its own writes when it ends, so a strike in between would land on a batch
  that is no longer open, or under one that is about to be.
-->
<script lang="ts">
  import { tick, untrack } from 'svelte'
  import { ApiError, brewState, brewTurnUrl, formats, reopenBatch, strikeCard,
           updateBrew, type BrewPatch, type ThesisPatch } from '../../lib/api'
  import { readSse, type SseEvent } from '../../lib/stream'
  import { link } from '../../lib/router.svelte'
  import { titleCase } from '../../lib/util'
  import { firstTurn, isOpen, offTarget, type LocalTurn, type Row } from '../../lib/brew'
  import State from '../State.svelte'
  import BrewConversation from './BrewConversation.svelte'
  import BrewGuideStrip from './BrewGuideStrip.svelte'
  import BrewThesis from './BrewThesis.svelte'
  import BrewJob from './BrewJob.svelte'
  import BrewPackages from './BrewPackages.svelte'
  import BrewBatches from './BrewBatches.svelte'
  import BrewRisks from './BrewRisks.svelte'
  import BrewSettings from './BrewSettings.svelte'
  import type { BrewBatch, BrewRisk, BrewState } from '../../lib/types'

  let { id }: { id: number } = $props()

  let st = $state<BrewState | null>(null)
  let error = $state('')
  let missing = $state(false)
  let noAi = $state(false)

  let local = $state<LocalTurn[]>([])
  let draft = $state('')
  let busy = $state(false)
  // What draft edit is in flight -- `strike:<row>`, `reopen:<batch>`, or a
  // setting's name -- so the one control pressed can say so. A strike and a
  // status change re-audit the deck on the server: ~28ms end to end on warm
  // caches since brew-polish 4b (2026-10-08), but ~2.5s cold before it -- and
  // a cold cache after a corpus change still costs seconds, long enough that
  // a button which looks idle gets pressed twice.
  let pending = $state('')
  const working = $derived(pending !== '')
  let draftError = $state('')
  let tab = $state<'chat' | 'draft'>('chat')
  // Risks raised in the turn just streamed, highlighted until the next one.
  let fresh = $state<number[]>([])

  let since = $state(0)
  let now = $state(0)
  const waited = $derived(since ? Math.floor((now - since) / 1000) : 0)

  // Not `$state`: the effect's cleanup reads it, and a tracked read there
  // would re-run the load every time a turn started.
  let ctl: AbortController | null = null
  let stopping = false

  let fmtName = $state('')

  async function load() {
    error = ''
    missing = false
    noAi = false
    try {
      st = await brewState(id)
      document.title = `${st.deck.name} · brew · Whetstone`
      return true
    } catch (e: any) {
      if (e instanceof ApiError && e.status === 404) missing = true
      else if (e instanceof ApiError && e.status === 503) noAi = true
      else error = String(e.message ?? e)
      return false
    }
  }

  let logEnd = $state<HTMLElement | null>(null)

  $effect(() => {
    void id
    untrack(async () => {
      if (!(await load()) || !st) return
      // A brew just created: its first turn was parked on the way here.
      const q = firstTurn.get(id)
      if (q) {
        firstTurn.delete(id)
        send(q)
        return
      }
      // ...and a brew that never got one (the page was reloaded between the
      // create and the send) offers its seed back, unsent: a reload must
      // never spend a turn by itself.
      if (!st.messages.length && st.seed?.text) draft = st.seed.text
      // A build runs over days (D21); open where it was left, at the latest
      // exchange and the box, not at its first message.
      else if (st.messages.length) {
        await tick()
        logEnd?.scrollIntoView({ block: 'end' })
      }
    })
    // Leaving the page is abandoning the stream, as on the build page.
    return () => ctl?.abort()
  })

  $effect(() => {
    const key = st?.deck.format
    if (!key) return
    formats().then(fs => (fmtName = fs.find(f => f.key === key)?.name ?? titleCase(key)))
             .catch(() => (fmtName = titleCase(key)))
  })

  // ---------------------------------------------------------- the turn

  /** A batch, arriving mid-stream, drawn into the packages straight away. The
   *  reload at the end of the turn replaces this with the server's packages;
   *  this only has to be right for the seconds in between. */
  function landBatch(b: BrewBatch) {
    if (!st) return
    const i = st.batches.findIndex(x => x.id === b.id)
    if (i >= 0) st.batches[i] = b
    else st.batches.push(b)
    for (const a of b.add) {
      if (b.struck.some(s => s.oracle_id === a.oracle_id && s.zone === a.zone)) continue
      const name = a.package ?? 'New this turn'
      let p = st.packages.find(x => x.name === name)
      if (!p) {
        st.packages.push({ name, kind: a.kind ?? null, n: 0, cards: [] })
        p = st.packages[st.packages.length - 1]
      }
      // A batch card carries no land flag; until the reload, a pencilled
      // land shows among the spells rather than every add among the lands.
      p.cards.push({ oracle_id: a.oracle_id, name: a.name, mana_cost: null, qty: a.qty,
                     zone: a.zone, is_land: false, package: a.package ?? null, kind: a.kind ?? null,
                     why: a.why, pencilled: true, batch_id: b.id, wincon: a.kind === 'wincon' })
      p.n += a.qty
    }
    for (const r of b.remove) {
      for (const p of st.packages) {
        const k = p.cards.findIndex(c => c.oracle_id === r.oracle_id && c.zone === r.zone)
        if (k < 0) continue
        p.cards[k].qty -= r.qty
        p.n -= r.qty
        if (p.cards[k].qty <= 0) p.cards.splice(k, 1)
      }
    }
  }

  function landRisk(r: BrewRisk) {
    if (!st) return
    const i = st.risks.findIndex(x => x.id === r.id)
    if (i >= 0) st.risks[i] = r
    else st.risks.push(r)
    fresh.push(r.id)
  }

  // Follow the stream, but only for a reader who is already at the end. The
  // box is pinned to the bottom of the screen, so every line a turn adds --
  // a lookup, the reasoning feed, the answer -- arrives UNDER it unless the
  // page moves; a reader who has scrolled up to re-read is left alone.
  // Screenshot-caught: mid-turn, the retry line showed and everything after
  // it was behind the box. Not on a phone's draft tab, which is elsewhere.
  function follow(): () => void {
    const el = document.scrollingElement ?? document.documentElement
    const atEnd = el.scrollTop + window.innerHeight >= el.scrollHeight - 160
    const shown = tab === 'chat' || matchMedia('(min-width: 56rem)').matches
    return () => { if (atEnd && shown) tick().then(() => window.scrollTo({ top: el.scrollHeight })) }
  }

  async function send(q?: string) {
    const text = (q ?? draft).trim()
    if (!text || busy || !st) return
    if (q === undefined) draft = ''
    draftError = ''
    fresh = []
    local.push({ user: text, text: '', thinking: '', tools: [], retries: [],
                 error: '', stopped: false, applied: false, field_edits: [] })
    // The proxy, taken back out: writes to the pushed literal would not render.
    const turn = local[local.length - 1]
    busy = true
    stopping = false
    since = Date.now(); now = Date.now()
    const clock = setInterval(() => (now = Date.now()), 1000)
    ctl = new AbortController()
    let ok = false

    const take = (e: SseEvent) => {
      // The whole turn restarts on the next provider (D10). What the failed
      // one wrote is not part of the answer, so it goes -- text, reasoning
      // and lookups alike, since the retry runs its lookups again.
      if (e.stage === 'retry') {
        turn.text = ''
        turn.thinking = ''
        turn.tools = []
        turn.retries.push(String(e.provider ?? 'the next provider'))
        return
      }
      if (e.thinking) turn.thinking += e.thinking
      if (e.delta) turn.text += e.delta
      if (e.tool) turn.tools.push({ name: e.tool, summary: e.summary ?? '' })
      if (e.batch) { landBatch(e.batch); turn.applied = true }
      if (e.thesis && st) { st.thesis = e.thesis; turn.applied = true }
      if (e.risk) { landRisk(e.risk); turn.applied = true }
      if (e.field_edit) { turn.field_edits.push(e.field_edit); turn.applied = true }
    }

    // The message just sent, in view -- instantly, so `follow` measures from
    // the end rather than from somewhere along a smooth scroll.
    await tick()
    if (tab === 'chat' || matchMedia('(min-width: 56rem)').matches)
      window.scrollTo({ top: (document.scrollingElement ?? document.documentElement).scrollHeight })
    try {
      await readSse(brewTurnUrl(id), { message: text }, e => {
        const after = follow()
        try { take(e) } finally { after() }
      }, ctl.signal)
      ok = true
    } catch (err: any) {
      // An abort is the Stop button working, not a failure.
      if (stopping || err?.name === 'AbortError') turn.stopped = true
      else turn.error = String(err?.message ?? err)
    } finally {
      clearInterval(clock)
      since = 0
      busy = false
      ctl = null
    }

    if (ok) {
      // The record replaces everything this page guessed while streaming.
      try {
        st = await brewState(id)
        local = []
      } catch (e: any) {
        draftError = `The turn finished, but the draft didn't reload: ${e.message ?? e}`
      }
    } else {
      // Keep the conversation exactly as the person saw it -- the failed turn
      // stays on screen -- but pick up whatever the server did keep.
      try {
        const s = await brewState(id)
        st = { ...s, messages: st?.messages ?? s.messages }
      } catch { /* the error line on the turn already says what went wrong */ }
    }
  }

  function stop() {
    stopping = true
    ctl?.abort()
  }

  // ------------------------------------------------------- draft edits

  /** Every edit answers with the whole new state; a failure is one line in the
   *  pane and `false`, so an in-place editor keeps the person's words. */
  async function mutate(what: string, p: () => Promise<BrewState>): Promise<boolean> {
    if (busy || working) return false
    pending = what
    draftError = ''
    try {
      const s = await p()
      st = { ...s, messages: local.length ? (st?.messages ?? s.messages) : s.messages }
      return true
    } catch (e: any) {
      draftError = String(e.message ?? e)
      return false
    } finally {
      pending = ''
    }
  }

  const saveThesis = (t: ThesisPatch) => mutate('thesis', () => updateBrew(id, { thesis: t }))
  const settings = (p: BrewPatch) => {
    mutate(Object.keys(p)[0] ?? 'settings', () => updateBrew(id, p))
  }
  const strike = (r: Row) => {
    const batch_id = r.batch
    if (batch_id !== null)
      mutate(`strike:${r.key}`, () => strikeCard(id, { batch_id, oracle_id: r.oracle_id, zone: r.zone }))
  }
  const reopen = (b: number) => { mutate(`reopen:${b}`, () => reopenBatch(id, b)) }
  // Apply answers with the whole new state too (its batches kept, its drift
  // now read from what it applied), taken in as `mutate` takes one.
  const applied = (s: BrewState) => {
    st = { ...s, messages: local.length ? (st?.messages ?? s.messages) : s.messages }
  }

  const pencilled = $derived(!!st?.batches.some(isOpen))
  const off = $derived(st ? offTarget(st.guide, st.bo) : false)
  // The bar's height, so the draft pane's own sticky top and the scroll
  // targets sit under it rather than behind it. Measured, not a constant: on
  // a desktop it is one row, and with a chip's panel shut it never changes,
  // but a long Bo3 size chip can wrap it to two at 56rem.
  let barH = $state(0)
  // Why a card is in the draft, for the card viewer the conversation opens.
  const why = (oid: string) =>
    st?.packages.flatMap(p => p.cards).find(c => c.oracle_id === oid)?.why ?? null
  const locked = $derived(busy || working)

  // The job readings belong to a CARD: shown once there is one to read --
  // the seed card (from the form's old card start, or named by the AI out of
  // the one start box since brew-polish item 1), or a reading it began.
  const jobCard = $derived(st?.thesis.job?.card ?? st?.seed?.card ?? null)

  const seedLabel = $derived.by(() => {
    const s = st?.seed
    if (!s) return ''
    if (s.card) return s.card
    if (s.kind === 'archetype' && s.archetype) return s.archetype
    if (s.kind === 'list') return s.deck ? `your deck ${titleCase(s.deck)}` : 'one of your decks'
    return 'an idea'
  })

  async function seeBatch() {
    tab = 'draft'
    await tick()
    document.getElementById('brew-packages')?.scrollIntoView({ block: 'start', behavior: 'smooth' })
  }
</script>

{#if missing}
  <State kind="empty" text="There's no brew {id} in your account."
         action={{ label: 'Your brews', href: '/brew' }}>
    <p class="note">A brew is private to the member building it.</p>
  </State>
{:else if noAi}
  <State kind="empty" text="Brewing needs the AI, and it isn't switched on for this Whetstone."
         action={{ label: 'Open the deck', href: `/deck/${id}` }}>
    <p class="note">The deck itself is still yours: its page checks and measures
      it without the AI.</p>
  </State>
{:else if error}
  <State kind="failed" text="Couldn't reach Whetstone." action={{ label: 'Try again', onclick: load }}>
    <p class="note">{error}</p>
  </State>
{:else if !st}
  <State kind="loading" text="Opening this brew…" />
{:else}
  <header class="pagehead brewtop">
    <p class="eyebrow"><a href="/brew" use:link>brew</a><span class="sep">/</span>
      <span>{fmtName || st.deck.format}</span></p>
    <h1 class="title">{titleCase(st.deck.name)}</h1>
    <p class="meta">
      <span>{fmtName || st.deck.format}</span><span class="dot">·</span>
      <span>Bo{st.bo}</span><span class="dot">·</span>
      <span>effort {st.effort}</span><span class="dot">·</span>
      <span>{st.status === 'done' ? 'finished' : 'draft'}</span>
      {#if st.deck.archetype}<span class="dot">·</span><span>{st.deck.archetype}</span>{/if}
      {#if seedLabel}<span class="dot seeddot">·</span><span class="brewseed">from {seedLabel}</span>{/if}
    </p>
    <p class="brewaudit"><a href="/deck/{id}" use:link>Open the deck page</a>
      <span class="note">for the full audit, the export and the card list</span></p>
  </header>

  <div class="brewws" style:--brewbar-h="{barH}px">
  <div class="brewbar" bind:clientHeight={barH}>
    <BrewGuideStrip {st} onseebatch={seeBatch} {locked} onstate={applied} />

    <nav class="tabs brewtabs" aria-label="Brew panes">
      <button class="tab" class:active={tab === 'chat'} aria-pressed={tab === 'chat'}
              onclick={() => (tab = 'chat')}>Conversation</button>
      <button class="tab" class:active={tab === 'draft'} aria-pressed={tab === 'draft'}
              onclick={() => (tab = 'draft')}>Draft <span class="tn" class:off
          aria-label={`${st.guide.main} of ${st.guide.size} cards`}>{st.guide.main}/{st.guide.size}</span>
        {#if pencilled}<span class="brewtabpen" role="img" aria-label="pencilled cards waiting">✎</span>{/if}</button>
    </nav>
  </div>

  <div class="brewpanes">
    <section class="brewpane brewchat" class:off={tab !== 'chat'} aria-label="Conversation">
      <BrewConversation messages={st.messages} {local} {busy} {waited} batches={st.batches}
                        bind:draft {pencilled} {why} format={st.deck.format}
                        onsend={() => send()} onstop={stop} onseebatch={seeBatch} />
      <span bind:this={logEnd} class="brewend" aria-hidden="true"></span>
    </section>

    <section class="brewpane brewdraft" class:off={tab !== 'draft'} aria-label="Draft">
      {#if draftError}<p class="formmsg err brewdrafterr">{draftError}</p>{/if}
      {#if busy}<p class="brewquiet brewwait">Edits wait until the AI has answered.</p>
      {:else if pending.startsWith('strike:') || pending.startsWith('reopen:') || pending === 'status'}
        <p class="brewquiet brewwait" role="status">Re-checking the draft…</p>{/if}
      <BrewThesis thesis={st.thesis} wincons={st.wincons} disabled={locked} onsave={saveThesis} />
      {#if jobCard || st.thesis.job}
        <BrewJob job={st.thesis.job} card={jobCard} disabled={locked}
                 onsave={job => saveThesis({ job })} />
      {/if}
      <BrewPackages packages={st.packages} batches={st.batches} wildcards={st.wildcards}
                    bill={st.bill}
                    price={st.price} disabled={locked} {pending} onstrike={strike} />
      {#if st.risks.length}<BrewRisks risks={st.risks} {fresh} />{/if}
      {#if st.batches.length}<BrewBatches batches={st.batches} disabled={locked} {pending}
                                          onreopen={reopen} />{/if}
      <BrewSettings bo={st.bo} effort={st.effort} status={st.status} side={st.guide.side}
                    disabled={locked} {pending} onchange={settings} />
    </section>
  </div>
  </div>
{/if}
