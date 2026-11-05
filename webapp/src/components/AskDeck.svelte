<script lang="ts">
  // Renamed: `send` has its own `tick`, the one-second clock interval.
  import { tick as settled } from 'svelte'
  import { askbus, focus } from '../lib/askbus.svelte'
  import Prose from './Prose.svelte'
  import CardModal from './CardModal.svelte'
  import { readSse } from '../lib/stream'
  import { matcher } from '../lib/cardrefs'
  import { deckmarks } from '../lib/deckmarks.svelte'
  import type { BrewCardRef } from '../lib/types'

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
  let { deckId, scope, cards = [] }:
    { deckId: number; scope: string; cards?: BrewCardRef[] } = $props()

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
        // Reasoning, kept apart from the answer. Svelte 5: after
        // `arr.push(obj)` the reactive object is the one taken BACK OUT, so
        // this writes to `reply`, not to a detached literal.
        if (d.thinking) reply.thinking = (reply.thinking ?? '') + d.thinking
        if (d.delta) reply.content += d.delta
      })
      if (!reply.content) reply.content = '(no answer)'
    } catch (e: any) {
      // The reader outlives the page: say nothing if the deck moved on.
      if (askbus.scope !== mine) return
      askbus.error = String(e.message ?? e)
      if (!reply.content) askbus.messages.pop()
    } finally {
      // Unconditional, unlike the busy flag: the interval belongs to THIS
      // request, so it must stop even when the answer arrived for a deck the
      // reader has since navigated away from.
      clearInterval(tick)
      askSince = 0
      if (askbus.scope === mine) askbus.busy = false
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
