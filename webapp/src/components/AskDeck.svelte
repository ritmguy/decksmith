<script lang="ts">
  // Renamed: `send` has its own `tick`, the one-second clock interval.
  import { tick as settled } from 'svelte'
  import { askbus, focus, type Brewing, type Msg } from '../lib/askbus.svelte'
  import Prose from './Prose.svelte'
  import CardModal from './CardModal.svelte'
  import { readSse } from '../lib/stream'
  import { createBrew } from '../lib/api'
  import { firstTurn } from '../lib/brew'
  import { link, navigate } from '../lib/router.svelte'
  import { matcher } from '../lib/cardrefs'
  import { deckmarks } from '../lib/deckmarks.svelte'
  import type { AskTurn, BrewCardRef, CardQty, Handoff } from '../lib/types'

  // `scope` is the deck's identity, not its id -- ids are recycled, and a
  // recycled one let a deleted deck's conversation surface under its
  // replacement. See askbus.svelte.ts.
  //
  // `cards` is the deck's own list (plans/deck-panel.md F5). Ask's answers had
  // no card links (brew-polish D37: "Brew-only for now"); given the deck's
  // cards, every exact mention of one is a link that opens it, and pointing at
  // it lights its row in the list beside the panel. Only the deck's own cards:
  // the exact-match rules of `cardrefs.ts` are unchanged, and a card the
  // answer suggests from outside the deck stays plain text.
  //
  // `brewing` is what a handoff needs to start a brew (brew-merge M4): Ask
  // never writes, so when the talk becomes a change it offers "Brew these
  // changes", and the press makes the brew. Without it no card shows a button.
  let { deckId, scope, cards = [], brewing }:
    { deckId: number; scope: string; cards?: BrewCardRef[]; brewing?: Brewing } = $props()

  // At init, so the conversation is scoped before the first render can show
  // another deck's log even for a frame...
  focus(deckId, scope)
  // ...AND reactively, because init alone is not enough. `App.svelte` keys the
  // deck page on the id STRING, so when a recycled id points at a different
  // deck row the page reloads its bundle without remounting this component --
  // and an init-only `focus` never re-runs. That is the shape the bug had:
  // the id matched, so nothing reset, and a deleted deck's conversation was
  // still on screen. Declared BEFORE the `pending` effect below, because
  // effects run in creation order and the scope must settle before a parked
  // question is consumed into it.
  $effect(() => focus(deckId, scope))

  let askSince = $state(0)
  let now = $state(0)
  const waited = $derived(askSince ? Math.floor((now - askSince) / 1000) : 0)

  // The card viewer over the cards ONE answer names, in the order it names
  // them -- the Brew conversation's rule (D35), so ‹ › reads the answer.
  let viewing = $state<{ cards: (BrewCardRef & { mana_cost: null })[]; i: number } | null>(null)
  function openCard(text: string, oid: string) {
    const refs = matcher(cards)?.order(text) ?? []
    const i = refs.findIndex(c => c.oracle_id === oid)
    if (i >= 0) viewing = { cards: refs.map(c => ({ ...c, mana_cost: null })), i }
  }
  const lit = (oid: string | null) => (deckmarks.lit = oid ?? '')
  $effect(() => () => { deckmarks.lit = '' })

  // In the panel the log is its own scroller, and it opens at the newest
  // QUESTION rather than the end of the answer (the mockup's choice, 2026-10-16):
  // a long answer is read from its top. A no-op on the tab, where the page
  // scrolls and the log never overflows itself.
  let logEl = $state<HTMLElement | null>(null)
  function toQuestion() {
    const log = logEl
    if (!log || log.scrollHeight <= log.clientHeight) return
    const qs = log.querySelectorAll<HTMLElement>('.msg.user')
    const q = qs[qs.length - 1]
    if (q) log.scrollTop += q.getBoundingClientRect().top - log.getBoundingClientRect().top - 8
  }
  $effect(() => { if (logEl) settled().then(toQuestion) })

  const STARTERS = [
    "What's this deck's game plan?",
    'What should I cut?',
    'Why is my mana struggling?',
  ]

  async function send(q?: string) {
    const text = (q ?? askbus.draft).trim()
    if (!text || askbus.busy) return
    askbus.draft = ''
    askbus.error = ''
    const mine = scope
    const history = askbus.messages.map(m => ({ role: m.role, content: m.content }))
    askbus.messages.push({ role: 'user', content: text })
    // Take the PROXY back out of the array — mutating the object we pushed
    // would write to the raw copy and nothing would render.
    const reply = askbus.messages[askbus.messages.push({ role: 'assistant', content: '' }) - 1]
    askbus.busy = true
    settled().then(toQuestion)
    // Same clock as the builder, same reason: opus-5 thinks before it writes
    // and returns its reasoning signed but empty, so until the first word
    // arrives the elapsed time is the only true thing to show.
    askSince = Date.now(); now = Date.now()
    const tick = setInterval(() => (now = Date.now()), 1000)
    try {
      await readSse(`/api/deck/${deckId}/ask`, { question: text, history }, d => {
        // A provider chain ran the whole answer again on its next provider
        // (brew-merge: Ask is retried like a Brew turn). What the failed one
        // showed goes, or two answers would splice mid-sentence.
        if (d.stage === 'retry') {
          reply.content = ''
          reply.thinking = ''
          reply.tools = []
          reply.handoff = undefined
        }
        // Reasoning, kept apart from the answer. Svelte 5: after
        // `arr.push(obj)` the reactive object is the one taken BACK OUT, so
        // this writes to `reply`, not to a detached literal.
        if (d.thinking) reply.thinking = (reply.thinking ?? '') + d.thinking
        if (d.delta) reply.content += d.delta
        // A lookup, as one line: until the first word lands it is the only
        // sign the answer is getting somewhere.
        if (d.tool) reply.tools = [...(reply.tools ?? []), { name: d.tool, summary: d.summary ?? '' }]
        // What Ask settled, typed, never on `delta`. Stamped with the deck's
        // version, so the button knows if the deck moves on under it.
        if (d.handoff) {
          reply.handoff = d.handoff
          reply.at = brewing?.version ?? null
        }
      })
      if (!reply.content && !reply.handoff) reply.content = NO_ANSWER
    } catch (e: any) {
      // The reader outlives the page: say nothing if the deck moved on.
      if (askbus.scope !== mine) return
      askbus.error = String(e.message ?? e)
      if (!reply.content && !reply.handoff) askbus.messages.pop()
    } finally {
      // Unconditional, unlike the busy flag: the interval belongs to THIS
      // request, so it must stop even when the answer arrived for a deck the
      // reader has since navigated away from.
      clearInterval(tick)
      askSince = 0
      if (askbus.scope === mine) askbus.busy = false
    }
  }

  // ------------------------------------------------- the handoff (M4)
  // Ask never writes. When the person wants a change, the answer carries a
  // `handoff` and this draws it as "Take this to Brew": what was agreed, what
  // they said, how Ask read the deck, and one button. The press starts a brew
  // of this deck -- or continues the open one, the deck page's "Continue
  // brew" -- holding this conversation (`from_ask`), and the brew's first
  // turn pencils the agreed cards in.
  const NO_ANSWER = '(no answer)'
  const FIRST_TURN = 'Brew these changes'
  const BASIC = /^(snow-covered )?(plains|island|swamp|mountain|forest|wastes)$/i
  // A singleton deck holds one of each, so "out Gift of Paradise" is exact
  // and a count is noise -- except on a basic, where "Swamp" could be all
  // fifty. A 60-card list counts every card, as decklists do.
  const counted = (c: CardQty) =>
    c.qty > 1 || !brewing?.singleton || BASIC.test(c.name) ? `${c.qty} ${c.name}` : c.name
  function agreed(h: Handoff): string {
    const parts: string[] = []
    if (h.agreed.remove.length) parts.push(`out ${h.agreed.remove.map(counted).join(', ')}`)
    if (h.agreed.add.length) parts.push(`in ${h.agreed.add.map(counted).join(', ')}`)
    return parts.join('; ') || h.summary
  }
  // Pressable while the deck reads as it did when Ask said it: an edit since
  // (by hand, or a brew applied back) leaves the agreed cut pointing at a
  // deck that is not there any more.
  const fresh = (m: Msg) => !!brewing && (m.at ?? null) === brewing.version
  let pressing = $state(-1)
  let pressed = $state(-1)
  let pressError = $state('')
  async function brewIt(i: number) {
    const m = askbus.messages[i]
    if (!m?.handoff || !brewing || pressing >= 0 || !fresh(m)) return
    pressing = pressed = i
    pressError = ''
    const mine = scope
    try {
      // The talk up to the handoff: what was settled there, not what was
      // asked after it. The brew keeps its last eight turns.
      const transcript: AskTurn[] = askbus.messages.slice(0, i + 1)
        .filter(t => t.content.trim() && t.content !== NO_ANSWER)
        .map(t => ({ role: t.role, content: t.content }))
      const { deck_id } = await createBrew({
        seed: { kind: 'list', text: '', deck_id: deckId }, format: brewing.format,
        ...(brewing.bo ? { bo: brewing.bo } : {}),
        from_ask: { transcript, handoff: m.handoff } })
      if (askbus.scope === mine) m.brewed = deck_id
      // Parked for the workspace, which sends it on arrival as it does a
      // start from the box: a reload of the brew never sends it twice.
      firstTurn.set(deck_id, FIRST_TURN)
      navigate(`/brew/${deck_id}`)
    } catch (e: any) {
      pressError = String(e.message ?? e)
    } finally {
      pressing = -1
    }
  }

  // A tap FILLS the box; only Ask sends (first-look D2, 2026-09-16). The
  // starter chips and "Explain this" on every finding -- even "Commander:
  // Meren" -- used to send on the tap, spending a paid turn on what looked
  // like exploring, with the cost note sitting under a box the tap never
  // touched. Now the question lands where it can be read, edited or dropped,
  // and the one press that spends is the one labelled Ask.
  let box = $state<HTMLTextAreaElement | null>(null)
  let askBtn = $state<HTMLButtonElement | null>(null)
  function fill(q: string) {
    if (askbus.busy) return
    askbus.draft = q
    // Anything but a touch screen gets the caret at the end, so Enter sends. A
    // phone gets the Ask button scrolled into reach and NO focus in the box:
    // focusing a textarea raises the keyboard over the very button the reader
    // needs. Tested as NOT coarse rather than fine: a pointerless desktop
    // browser (and headless Chrome) matches neither, and should get the caret.
    queueMicrotask(() => {
      if (!matchMedia('(pointer: coarse)').matches && box) {
        box.focus()
        box.setSelectionRange(q.length, q.length)
      } else {
        askBtn?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
      }
    })
  }

  // A question parked by "Explain this" on the Findings tab. Consume it once:
  // copy, clear, then fill -- clearing first so a re-render cannot re-fill
  // over whatever the reader has since typed.
  $effect(() => {
    if (!askbus.pending) return
    const q = askbus.pending
    askbus.pending = ''
    fill(q)
  })
</script>

{#snippet lookups(all: { name: string; summary: string }[], live: boolean)}
  <!-- Brew's rule (BrewConversation): live, every lookup shows, as the
       progress; once answered, more than three fold to one line. The handoff
       is not a lookup and its card below says it, so it has no line. -->
  {@const tools = all.filter(t => t.name !== 'handoff')}
  {#if tools.length}
    <div class="asklooks">
      {#if tools.length > 3 && !live}
        <details class="brewtools">
          <summary class="brewquiet">looked up {tools.length} things</summary>
          {#each tools as t, j (j)}<div class="brewquiet">{t.summary || t.name}</div>{/each}
        </details>
      {:else}
        {#each tools as t, j (j)}<div class="brewquiet">{t.summary || t.name}</div>{/each}
      {/if}
    </div>
  {/if}
{/snippet}

{#snippet handoff(m: Msg, i: number)}
  {@const h = m.handoff as Handoff}
  <div class="askhand" role="group" aria-label="Take this to Brew">
    <div class="askhandk">Take this to Brew</div>
    <ul class="askhandl">
      <li><b>Agreed:</b> {agreed(h)}</li>
      {#if h.said.length}<li><b>You said:</b> {h.said.join('; ')}</li>{/if}
      {#if h.readings.length}<li><b>Ask's reading:</b> {h.readings.join('; ')}</li>{/if}
    </ul>
    {#if m.brewed}
      <a class="askhandgo" href="/brew/{m.brewed}" use:link>Open the brew</a>
    {:else if fresh(m)}
      <button class="btn primary askhandbtn" type="button" disabled={pressing >= 0}
              onclick={() => brewIt(i)}>{pressing === i ? 'Starting…' : 'Brew these changes'}</button>
    {:else if brewing}
      <div class="askhandold">The deck has changed since Ask said this. Ask again to hand
        over a change.</div>
    {/if}
    {#if pressError && pressed === i && pressing < 0}<div class="formmsg err">{pressError}</div>{/if}
  </div>
{/snippet}

<div class="chat">
  <!-- `chatscroll` has no style on the tab. In the deck page's panel it is the
       one region that scrolls, so the box stays pinned under it. -->
  <div class="chatscroll" bind:this={logEl}>
  {#if askbus.messages.length === 0}
    <div class="chatstart">
      <p class="invite">What do you want to know about this deck?</p>
      <!-- Not "the audit above" (first-look L6): nothing in the app is called
           an audit, and the findings are on another tab, not above. -->
      <p class="grounding">It has already read this deck's numbers and
        findings, and answers from them rather than vibes. Tap a question to
        put it in the box.</p>
      <div class="starters">
        {#each STARTERS as s (s)}
          <button class="starter" onclick={() => fill(s)}>{s}</button>
        {/each}
      </div>
    </div>
  {/if}
  <div class="chatlog">
    {#each askbus.messages as m, i (i)}
      <div class="msg {m.role}">
        {#if m.role === 'assistant'}
          {@render lookups(m.tools ?? [], askbus.busy && i === askbus.messages.length - 1)}
          <!-- Only while the answer is still empty. opus-5 is adaptive, so a
               question that makes it think shows a bare cursor until the first
               word lands; once words arrive the reasoning has served its
               purpose and the answer is what the reader wants. -->
          {#if m.thinking && !m.content}
            <p class="thinkfeed">{m.thinking.slice(-420)}</p>
          {/if}
          <!-- The clock stops being useful the instant real words arrive. -->
          {#if askbus.busy && !m.content && i === askbus.messages.length - 1 && waited >= 2}
            <p class="thinkfeed waitonly">thinking… <span class="waited">{waited}s</span></p>
          {/if}
          <Prose text={m.content} cursor={askbus.busy && i === askbus.messages.length - 1}
                 {cards} oncard={oid => openCard(m.content, oid)} onlit={lit} />
          {#if m.handoff}{@render handoff(m, i)}{/if}
        {:else}{m.content}{/if}
      </div>
    {/each}
  </div>
  {#if askbus.error}<p class="note" style="color:var(--error)">{askbus.error}</p>{/if}
  </div>
  <form class="chatinput" onsubmit={e => { e.preventDefault(); send() }}>
    <!-- A textarea, so a question can be as long as it needs to be. Enter
         still sends, because this reads as a chat box and a reader who wants a
         newline reaches for Shift+Enter; without the keydown a textarea would
         swallow Enter and the form would never submit. -->
    <textarea bind:this={box} bind:value={askbus.draft} placeholder="Ask about this deck…"
              disabled={askbus.busy} rows="3" autocomplete="off"
              onkeydown={e => {
                if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
              }}></textarea>
    <div class="chatsend">
      <!-- The cost caveat the stylesheet has promised since the tab was
           written ("the cost caveat drops to a footnote below the box"), in
           Import's register -- it is the one page that already tells a reader
           what a call costs before they make it. Since D2 it is also true:
           nothing reaches the model until this button is pressed. -->
      <p class="sendhint">Enter to send. Shift+Enter for a new line.
        Each question costs a few cents to answer.</p>
      <button class="btn primary" type="submit" bind:this={askBtn}
              disabled={askbus.busy || !askbus.draft.trim()}>
        {askbus.busy ? 'Thinking…' : 'Ask'}</button>
    </div>
  </form>
</div>

{#if viewing}
  <CardModal cards={viewing.cards} index={viewing.i} group="card"
             onIndex={i => viewing && (viewing = { ...viewing, i })}
             onClose={() => (viewing = null)} />
{/if}
