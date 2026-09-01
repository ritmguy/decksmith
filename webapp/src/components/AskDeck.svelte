<script lang="ts">
  import { route } from '../lib/router.svelte'

  let { deckId }: { deckId: number } = $props()

  type Msg = { role: 'user' | 'assistant'; content: string }
  let messages = $state<Msg[]>([])
  let question = $state('')
  let busy = $state(false)
  let error = $state('')

  const STARTERS = [
    "What's this deck's game plan?",
    'What should I cut?',
    'Why is my mana struggling?',
  ]

  async function send(q?: string) {
    const text = (q ?? question).trim()
    if (!text || busy) return
    question = ''
    error = ''
    const history = messages.map(m => ({ role: m.role, content: m.content }))
    messages.push({ role: 'user', content: text })
    const reply: Msg = $state({ role: 'assistant', content: '' })
    messages.push(reply)
    busy = true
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
      error = String(e.message ?? e)
      if (!reply.content) messages.pop()
    } finally {
      busy = false
    }
  }
</script>

<div class="chat">
  {#if messages.length === 0}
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
    {#each messages as m, i (i)}
      <div class="msg {m.role}">
        {m.content}{#if busy && i === messages.length - 1 && m.role === 'assistant'}<span class="cursor">▋</span>{/if}
      </div>
    {/each}
  </div>
  {#if error}<p class="note" style="color:var(--error)">{error}</p>{/if}
  <form class="chatinput" onsubmit={e => { e.preventDefault(); send() }}>
    <input bind:value={question} placeholder="ask about this deck…"
           disabled={busy} autocomplete="off" />
    <button class="btn primary" type="submit" disabled={busy || !question.trim()}>
      {busy ? 'Thinking…' : 'Ask'}</button>
  </form>
</div>
