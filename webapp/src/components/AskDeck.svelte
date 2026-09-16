<script lang="ts">
  import { askbus, focus } from '../lib/askbus.svelte'
  import Prose from './Prose.svelte'
  import { readSse } from '../lib/stream'

  // `scope` is the deck's identity, not its id -- ids are recycled, and a
  // recycled one let a deleted deck's conversation surface under its
  // replacement. See askbus.svelte.ts.
  let { deckId, scope }: { deckId: number; scope: string } = $props()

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
          <Prose text={m.content} cursor={askbus.busy && i === askbus.messages.length - 1} />
        {:else}{m.content}{/if}
      </div>
    {/each}
  </div>
  {#if askbus.error}<p class="note" style="color:var(--error)">{askbus.error}</p>{/if}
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
