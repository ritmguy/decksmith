<!--
  BrewWorkspace -- `/brew/<id>`: one build in progress (D20), as ONE column
  and a drawer (brew-merge M8, mockup section 2).

  Chris, 2026-11-05: "The Brew page is good, but dense. I'd prefer to trim it
  down a lot, looking more like the Build page itself." So the conversation
  is the page: a header, the strip, the talk, the box. Each batch arrives IN
  the talk as its cards, with strike on each, so the two panes and the
  phone's Conversation | Draft tabs are gone. The draft -- plan, commander,
  packages, bands, bill, and the folded rest -- is a drawer: closed by
  default, open over the chat, or pinned beside it on a wide screen, and a
  pinned drawer stays pinned for that browser (`localStorage['brew.drawer']`).

  The page is the server's `BrewState`, and the server is its truth: every
  strike, reopen and setting answers with the whole new state, and a
  finished turn reloads it. While a turn streams, `batch`, `thesis` and
  `risk` events update the page in place so the person sees the cards land;
  the reload at the end of the turn replaces those guesses with the record.

  Build the rest (M2) is a turn like any other, sent as `{fill: true}` with
  no words through the same stream; the member's line reads "Build the
  rest", and the strip says "filling N slots… 0:41" until it lands.

  Draft edits wait while a turn is running. The turn marks the open batches
  kept when it starts (sending a message is what keeps them, D11) and applies
  its own writes when it ends, so a strike in between would land on a batch
  that is no longer open, or under one that is about to be.

  The drawer's bands and each batch row's price or rarity come in the state
  itself (`BrewState.bands`, `BrewBatchCard.price`/`rarity`, brew-merge E2).
  Until E2 landed they came from a second, background read of the brew's deck
  page (`GET /api/deck/{id}`: 0.19s for brew 218, 0.7s for a 100-card deck),
  re-fetched after every turn and edit; Stage B dropped it.
-->
<script lang="ts">
  import { tick, untrack } from 'svelte'
  import { ApiError, brewState, brewTurnUrl, formats, keepBatches, reopenBatch, strikeCard,
           updateBrew, type BrewPatch, type ThesisPatch } from '../../lib/api'
  import { readSse, type SseEvent } from '../../lib/stream'
  import { link } from '../../lib/router.svelte'
  import { titleCase } from '../../lib/util'
  import { amount } from '../../lib/money.svelte'
  import { drawerPinned, firstTurn, FILL_LINE, isOpen, rememberDrawer,
           type LocalTurn, type Row } from '../../lib/brew'
  import State from '../State.svelte'
  import BrewConversation from './BrewConversation.svelte'
  import BrewStripBar from './BrewStripBar.svelte'
  import BrewBatchBlock from './BrewBatchBlock.svelte'
  import BrewDrawer from './BrewDrawer.svelte'
  import type { BrewBatch, BrewBatchCard, BrewRisk, BrewState } from '../../lib/types'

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
  // Risks raised in the turn just streamed, highlighted until the next one.
  let fresh = $state<number[]>([])
  // Slots a Build-the-rest turn is filling, for the strip, while it runs.
  let filling = $state<number | null>(null)

  let since = $state(0)
  let now = $state(0)
  const waited = $derived(since ? Math.floor((now - since) / 1000) : 0)

  // Not `$state`: the effect's cleanup reads it, and a tracked read there
  // would re-run the load every time a turn started.
  let ctl: AbortController | null = null
  let stopping = false

  let fmtName = $state('')

  // ----------------------------------------------------------- the drawer
  // Closed by default; pinned is remembered per browser and holds only where
  // there is room for it beside a 41rem conversation (72rem: the brief's
  // implementer default). Narrower, a pinned preference opens nothing by
  // itself -- Draft opens it over the chat, as for everyone.
  let pinned = $state(drawerPinned())
  let open = $state(false)
  const WIDE = '(min-width: 72rem)'
  let wide = $state(typeof matchMedia === 'function' && matchMedia(WIDE).matches)
  $effect(() => {
    const mq = matchMedia(WIDE)
    const on = () => (wide = mq.matches)
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  })
  const mode = $derived<'closed' | 'open' | 'pinned'>(pinned && wide ? 'pinned' : open ? 'open' : 'closed')
  let draftBtn = $state<HTMLButtonElement | null>(null)

  function closeDrawer() {
    if (pinned) { pinned = false; rememberDrawer(false) }
    open = false
    tick().then(() => draftBtn?.focus())
  }
  function toggleDrawer() {
    if (mode === 'closed') open = true
    else closeDrawer()
  }
  function togglePin() {
    pinned = !pinned
    rememberDrawer(pinned)
    // Unpinned, it stays where the person is looking: open, over the chat.
    open = !pinned
  }
  // Esc closes the drawer when it is over the chat -- but not while the card
  // viewer is up inside it: that dialog takes its own Esc first.
  $effect(() => {
    if (mode !== 'open') return
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !document.querySelector('dialog[open]')) closeDrawer()
    }
    document.addEventListener('keydown', key)
    return () => document.removeEventListener('keydown', key)
  })

  // ------------------------------------------------------- loading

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
  // a lookup, the reasoning feed, the answer, a batch -- arrives UNDER it
  // unless the page moves; a reader who has scrolled up to re-read is left
  // alone. Screenshot-caught: mid-turn, the retry line showed and everything
  // after it was behind the box.
  function follow(): () => void {
    const el = document.scrollingElement ?? document.documentElement
    const atEnd = el.scrollTop + window.innerHeight >= el.scrollHeight - 160
    return () => { if (atEnd) tick().then(() => window.scrollTo({ top: el.scrollHeight })) }
  }

  /** One turn: the member's words, or Build the rest (`fill`), which sends
   *  no words -- the engine works out the empty slots itself (M2). */
  async function send(q?: string, fill = false) {
    const text = fill ? FILL_LINE : (q ?? draft).trim()
    if (!text || busy || !st) return
    if (!fill && q === undefined) draft = ''
    draftError = ''
    fresh = []
    local.push({ user: text, text: '', thinking: '', tools: [], retries: [],
                 error: '', stopped: false, applied: false, field_edits: [], fill, batch: null })
    // The proxy, taken back out: writes to the pushed literal would not render.
    const turn = local[local.length - 1]
    busy = true
    stopping = false
    // The strip counts the slots from the state at once; the engine's own
    // `{stage: 'filling', slots}` replaces it when the turn opens.
    filling = fill ? st.empty : null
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
      if (e.stage === 'filling' && typeof e.slots === 'number') filling = e.slots
      if (e.thinking) turn.thinking += e.thinking
      if (e.delta) turn.text += e.delta
      if (e.tool) turn.tools.push({ name: e.tool, summary: e.summary ?? '' })
      if (e.batch) { landBatch(e.batch); turn.batch = e.batch.id; turn.applied = true }
      if (e.thesis && st) { st.thesis = e.thesis; turn.applied = true }
      if (e.risk) { landRisk(e.risk); turn.applied = true }
      if (e.field_edit) { turn.field_edits.push(e.field_edit); turn.applied = true }
    }

    // The message just sent, in view -- instantly, so `follow` measures from
    // the end rather than from somewhere along a smooth scroll.
    await tick()
    window.scrollTo({ top: (document.scrollingElement ?? document.documentElement).scrollHeight })
    try {
      await readSse(brewTurnUrl(id), fill ? { fill: true } : { message: text }, e => {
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
      filling = null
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

  /** Every edit answers with the whole new state; a failure is one line under
   *  the strip and `false`, so an in-place editor keeps the person's words. */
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
  // A drawer row (BrewPackages) and a chat row (BrewBatchBlock) strike
  // through the same route; their pending keys differ, so only the button
  // pressed says "checking".
  const strike = (r: Row) => {
    const batch_id = r.batch
    if (batch_id !== null)
      mutate(`strike:${r.key}`, () => strikeCard(id, { batch_id, oracle_id: r.oracle_id, zone: r.zone }))
  }
  const strikeRow = (b: BrewBatch, c: BrewBatchCard, key: string) => {
    mutate(`strike:${key}`, () => strikeCard(id, { batch_id: b.id, oracle_id: c.oracle_id, zone: c.zone }))
  }
  const reopen = (b: number) => { mutate(`reopen:${b}`, () => reopenBatch(id, b)) }
  // Keep all (M11) keeps every open batch, as the next message would, so it
  // sits on the newest one's header only.
  const keepAll = () => { mutate('keep', () => keepBatches(id)) }
  const newestOpen = $derived(Math.max(-1, ...(st?.batches ?? [])
    .filter(isOpen).map(b => b.id)))
  // Apply answers with the whole new state too (its batches kept, its drift
  // now read from what it applied), taken in as `mutate` takes one.
  const applied = (s: BrewState) => {
    st = { ...s, messages: local.length ? (st?.messages ?? s.messages) : s.messages }
  }

  // Why a card is in the draft, for the card viewer the conversation opens.
  const why = (oid: string) =>
    st?.packages.flatMap(p => p.cards).find(c => c.oracle_id === oid)?.why ?? null
  const locked = $derived(busy || working)

  // Batches numbered by their place in THIS build (1, 2, 3), not by id.
  const order = $derived(new Map([...(st?.batches ?? [])].sort((a, b) => a.id - b.id)
    .map((b, i) => [b.id, i + 1])))

  // A row's cost, from the row itself (E2): paper is the cheapest printing's
  // price per copy times the copies; Arena is the copies and the card's Arena
  // rarity letter ("4M"), which the engine leaves null for a basic land --
  // basics cost nothing to play there. A null is a row with no cost shown.
  const LETTER: Record<string, string> = { mythic: 'M', rare: 'R', uncommon: 'U', common: 'C' }
  function cost(c: BrewBatchCard): string | null {
    if (st?.wildcards) return c.rarity && LETTER[c.rarity] ? `${c.qty}${LETTER[c.rarity]}` : null
    return c.price != null ? amount(c.price * c.qty) : null
  }

  const bo1 = $derived(st?.frame !== 'commander' && st?.bo === 1)
</script>

{#snippet batchOf(bid: number)}
  {@const b = st?.batches.find(x => x.id === bid)}
  {#if b}
    <BrewBatchBlock batch={b} n={order.get(bid) ?? 0} {cost} disabled={locked} {pending}
                    newest={bid === newestOpen} onstrike={strikeRow} onreopen={reopen}
                    onkeep={keepAll} />
  {/if}
{/snippet}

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
  <div class="bws" class:pinned={mode === 'pinned'}>
    <div class="bwmain">
      <header class="pagehead bwtop">
        <p class="eyebrow"><a href="/brew" use:link>Brew</a><span class="sep">/</span>
          <span>{fmtName || st.deck.format}{bo1 ? ' · Bo1' : ''}</span></p>
        <h1 class="title bwname">{titleCase(st.deck.name)}</h1>
      </header>

      <div class="bwbar">
        <BrewStripBar {st} {busy} {filling} {waited} drawer={mode} {locked} bind:draftBtn
                      ondraft={toggleDrawer} onfill={() => send(undefined, true)} onstop={stop}
                      onstate={applied} />
        {#if draftError}<p class="formmsg err bwerr">{draftError}</p>{/if}
        {#if pending.startsWith('strike:') || pending.startsWith('reopen:') || pending === 'status'}
          <p class="brewquiet bwwait" role="status">Re-checking the draft…</p>{/if}
      </div>

      <div class="bwconvo">
        <BrewConversation messages={st.messages} {local} {busy} {waited} batch={batchOf}
                          bind:draft {why} format={st.deck.format} singleton={st.frame === 'commander'}
                          onsend={() => send()} />
        <span bind:this={logEnd} class="brewend" aria-hidden="true"></span>
      </div>
    </div>

    {#if mode !== 'closed'}
      <BrewDrawer {st} {fmtName} {mode} {wide} {busy} {locked} {pending} {fresh}
                  onstrike={strike} onreopen={reopen} onsettings={settings} onthesis={saveThesis}
                  onpin={togglePin} onclose={closeDrawer} />
    {/if}
  </div>
{/if}
