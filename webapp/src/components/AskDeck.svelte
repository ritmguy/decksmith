<script lang="ts">
  import { route } from '../lib/router.svelte'
  import { askbus, focus } from '../lib/askbus.svelte'
  import Prose from './Prose.svelte'

  let { deckId }: { deckId: number } = $props()

  // At init, not in an $effect: the conversation must be scoped to this deck
  // before the pending question below is consumed.
  focus(deckId)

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
    const mine = deckId
    const history = askbus.messages.map(m => ({ role: m.role, content: m.content }))
    askbus.messages.push({ role: 'user', content: text })
    // Take the PROXY back out of the array — mutating the object we pushed
    // would write to the raw copy and nothing would render.
    const reply = askbus.messages[askbus.messages.push({ role: 'assistant', content: '' }) - 1]
    askbus.busy = true
    try {
      const user = route.params.get('user')
      const url = `/api/deck/${deckId}/ask${user ? `?user=${encodeURIComponent(user)}` : ''}`
      const r = await fetch(url, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ question: text, history }),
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
          if (d.delta) reply.content += d.delta
          if (d.error) throw new Error(d.error)
        }
      }
      if (!reply.content) reply.content = '(no answer)'
    } catch (e: any) {
      // The reader outlives the page: say nothing if the deck moved on.
      if (askbus.deckId !== mine) return
      askbus.error = String(e.message ?? e)
      if (!reply.content) askbus.messages.pop()
    } finally {
      if (askbus.deckId === mine) askbus.busy = false
    }
  }

  // A question parked by "Explain this" on the Findings tab. Consume it once:
  // copy, clear, then ask — clearing first so a re-render cannot re-send it.
  $effect(() => {
    if (!askbus.pending) return
    const q = askbus.pending
    askbus.pending = ''
    send(q)
  })
</script>

<div class="chat">
  {#if askbus.messages.length === 0}
    <div class="chatstart">
      <p class="note">Ask anything about this deck — the answer is grounded in
        the audit above, not vibes. Each question costs a few cents of API use.</p>
      <div class="starters">
        {#each STARTERS as s (s)}
          <button class="btn" onclick={() => send(s)}>{s}</button>
        {/each}
      </div>
    </div>
  {/if}
  <div class="chatlog">
    {#each askbus.messages as m, i (i)}
      <div class="msg {m.role}">
        {#if m.role === 'assistant'}
          <Prose text={m.content} cursor={askbus.busy && i === askbus.messages.length - 1} />
        {:else}{m.content}{/if}
      </div>
    {/each}
  </div>
  {#if askbus.error}<p class="note" style="color:var(--error)">{askbus.error}</p>{/if}
  <form class="chatinput" onsubmit={e => { e.preventDefault(); send() }}>
    <input bind:value={askbus.draft} placeholder="ask about this deck…"
           disabled={askbus.busy} autocomplete="off" />
    <button class="btn primary" type="submit" disabled={askbus.busy || !askbus.draft.trim()}>
      {askbus.busy ? 'Thinking…' : 'Ask'}</button>
  </form>
</div>
