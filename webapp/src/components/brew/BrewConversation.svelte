<!--
  BrewConversation -- the left pane: what was said, and the box to say more.

  An instrument, not a chat app: no bubbles, no avatars, no alignment by
  speaker. A column of prose, each turn headed by who spoke in tiny mono caps,
  the AI's words rendered by `Prose` like every other answer in the app.

  What it shows besides words, each as ONE quiet line:
    - a lookup the AI made ("looking up reach for The Theorist"), because a
      turn at high effort can run a minute and the lookups are the only
      honest sign of what it is doing;
    - "retrying with <provider>" when a provider failed partway and the whole
      turn restarted on the next one (D10) -- the half-written answer it
      replaces is DISCARDED by the parent, never left on screen to be
      mistaken for part of the real one;
    - the batch a turn pencilled in, with a way to go and look at it;
    - "Nothing was pencilled" under an answer that describes changes the turn
      never made, even after the engine asked it again (D30) -- brew 218's
      turns 3 and 4 said "I took the Ornithopters" and wrote nothing.
  Card names in a saved answer are links (D35): a tap opens the card viewer
  over every card that answer names, in the order it names them, with why
  each is in the draft. A live answer gains its links when the turn is saved
  and the page reloads the transcript.
  Reasoning never joins the answer: it sits in the feed above it while the
  answer is still empty, exactly as on the Ask tab.

  Props
    messages   the saved transcript (BrewMessage[])
    local      turns sent from this page that the saved transcript does not
               hold yet -- the live one, and any that failed or were stopped
    busy       a turn is streaming
    waited     seconds since it started, for the clock
    batches    to say what a turn's batch was
    draft      the box's text (bindable)
    pencilled  an open batch is waiting on the person
    why        (oracle_id) => the draft's why for that card, or null
    onsend / onstop / onseebatch
-->
<script lang="ts">
  import Prose from '../Prose.svelte'
  import CardModal from '../CardModal.svelte'
  import BrewPastedList from './BrewPastedList.svelte'
  import BrewListHint from './BrewListHint.svelte'
  import BrewFieldEdits from './BrewFieldEdits.svelte'
  import { when } from '../../lib/util'
  import { matcher } from '../../lib/cardrefs'
  import type { LocalTurn } from '../../lib/brew'
  import type { BrewBatch, BrewCardRef, BrewMessage, BrewPastedList as Pasted } from '../../lib/types'

  let { messages, local, busy, waited, batches, draft = $bindable(), pencilled, why,
        format, onsend, onstop, onseebatch }: {
    messages: BrewMessage[]
    local: LocalTurn[]
    busy: boolean
    waited: number
    batches: BrewBatch[]
    draft: string
    pencilled: boolean
    why: (oracle_id: string) => string | null
    /** The build's format, for the box's "reads as a decklist" line. */
    format?: string
    onsend: () => void
    onstop: () => void
    onseebatch: () => void
  } = $props()

  // A person's message in order: their words, and each pasted list where its
  // marker sits (D45). A marker whose list is missing stays as text.
  const MARK = /⟦list ([A-Z]{1,2})⟧/g
  function said(m: BrewMessage): (string | Pasted)[] {
    const out: (string | Pasted)[] = []
    let at = 0
    for (const hit of m.text.matchAll(MARK)) {
      const l = (m.lists ?? []).find(x => x.label === hit[1])
      if (!l) continue
      const before = m.text.slice(at, hit.index).trim()
      if (before) out.push(before)
      out.push(l)
      at = (hit.index ?? 0) + hit[0].length
    }
    const rest = m.text.slice(at).trim()
    if (rest || !out.length) out.push(rest)
    return out
  }

  // The batch a saved turn pencilled in, by its place in this build.
  const order = $derived(new Map([...batches].sort((a, b) => a.id - b.id).map((b, i) => [b.id, i + 1])))
  const qty = (cs: { qty: number }[]) => cs.reduce((s, c) => s + c.qty, 0)
  function batchLine(id: number): string {
    const b = batches.find(x => x.id === id)
    if (!b) return 'pencilled in a batch'
    const parts = [b.add.length ? `+${qty(b.add)}` : '', b.remove.length ? `−${qty(b.remove)}` : '']
      .filter(Boolean).join(' ')
    return `batch ${order.get(id) ?? ''}${parts ? ` · ${parts}` : ''}`
      + (b.refused.length ? ` · ${b.refused.length} refused` : '')
  }

  // The card viewer, over ONE answer's linked cards: flipping through it is
  // reading down what that answer talked about, not the whole transcript.
  type Ref = BrewCardRef & { mana_cost: null }
  let viewing = $state<{ cards: Ref[]; i: number; from: HTMLElement | null } | null>(null)
  function openCard(m: BrewMessage, oid: string) {
    const refs = matcher(m.cards)?.order(m.text) ?? []
    const i = refs.findIndex(c => c.oracle_id === oid)
    if (i < 0) return
    viewing = { cards: refs.map(c => ({ ...c, mana_cost: null })), i,
                from: document.activeElement as HTMLElement | null }
  }
  function closeCard() {
    // Focus back to the name that was tapped, so a keyboard reader carries on
    // down the answer from where they were.
    const from = viewing?.from
    viewing = null
    from?.focus?.()
  }

  function key(e: KeyboardEvent) {
    // Enter sends, Shift+Enter breaks the line. Not while a turn is running:
    // the box stays open so the next message can be written during the wait,
    // but it can only be SENT once this one is answered.
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      if (!busy) onsend()
    }
  }
</script>

{#snippet who(label: string, at: string | null)}
  <p class="brewwho">{label}{#if at}<span class="brewat">{when(at)}</span>{/if}</p>
{/snippet}

{#snippet lookups(tools: { name: string; summary: string }[], live: boolean)}
  {#if tools.length > 3 && !live}
    <!-- Twelve lookups are twelve lines between a question and its answer;
         saved, they fold to one. Live, every one shows: they are the progress. -->
    <details class="brewtools">
      <summary class="brewquiet">looked up {tools.length} things</summary>
      {#each tools as t, i (i)}<p class="brewquiet">{t.summary || t.name}</p>{/each}
    </details>
  {:else}
    {#each tools as t, i (i)}<p class="brewquiet">{t.summary || t.name}</p>{/each}
  {/if}
{/snippet}

<div class="brewlog">
  {#if !messages.length && !local.length}
    <div class="brewopen">
      <p class="invite">Say what you're building, or why.</p>
      <p class="grounding">The AI looks up cards and the field as it goes, and
        pencils cards into the draft beside this. Strike what you don't want;
        whatever your next message leaves alone is kept.</p>
    </div>
  {/if}

  {#each messages as m (m.id)}
    <div class="brewmsg {m.role}">
      {@render who(m.role === 'user' ? 'you' : 'AI', m.at)}
      {#if m.role === 'assistant'}
        {@render lookups(m.tools, false)}
        <div class="brewprose"><Prose text={m.text} cards={m.cards}
                                      oncard={oid => openCard(m, oid)} /></div>
        {#if m.batch_id !== null}
          <p class="brewbatchline">✎ {batchLine(m.batch_id)}
            <button class="archbtn" type="button" onclick={onseebatch}>see it in the draft</button></p>
        {/if}
        {#if m.field_edits?.length}<BrewFieldEdits edits={m.field_edits} />{/if}
        {#if m.unwritten}
          <p class="brewquiet brewunwritten"><span aria-hidden="true">✎</span> Nothing was
            pencilled. The answer above describes changes the AI didn't make; ask it to
            pencil them.</p>
        {/if}
      {:else}
        <!-- A pasted decklist stands in its marker's place (D45). -->
        {#each said(m) as part, j (j)}
          {#if typeof part === 'string'}
            {#if part}<p class="brewsaid">{part}</p>{/if}
          {:else}
            <BrewPastedList list={part} />
          {/if}
        {/each}
      {/if}
    </div>
  {/each}

  {#each local as t, i (i)}
    {@const last = i === local.length - 1}
    {@const lines = t.user.split('\n')}
    <div class="brewmsg user">
      {@render who('you', null)}
      {#if lines.length > 14}
        <!-- Not saved yet, so not read yet: a pasted list shows as sent,
             folded, until the turn lands and the transcript reloads with it
             read (D45). -->
        <p class="brewsaid">{lines.slice(0, 4).join('\n')}</p>
        <details class="brewtools">
          <summary class="brewquiet">{lines.length - 4} more lines</summary>
          <p class="brewsaid">{lines.slice(4).join('\n')}</p>
        </details>
      {:else}
        <p class="brewsaid">{t.user}</p>
      {/if}
    </div>
    <div class="brewmsg assistant">
      {@render who('AI', null)}
      {#each t.retries as p, j (j)}<p class="brewquiet brewretry">retrying with {p}</p>{/each}
      {@render lookups(t.tools, true)}
      {#if t.thinking && !t.text}<p class="thinkfeed">{t.thinking.slice(-420)}</p>{/if}
      {#if busy && last && !t.text && waited >= 2}
        <p class="thinkfeed waitonly">thinking… <span class="waited">{waited}s</span></p>
      {/if}
      <div class="brewprose"><Prose text={t.text} cursor={busy && last} /></div>
      {#if t.field_edits.length}<BrewFieldEdits edits={t.field_edits} />{/if}
      {#if t.stopped}<p class="brewquiet">stopped{t.applied ? ''
        : ' before the end of the turn, so nothing was pencilled in'}</p>{/if}
      <!-- After any partial text, not instead of it: what arrived is still
           worth reading, and the error says why it ends there. -->
      {#if t.error}<p class="formmsg err brewerr">{t.error}</p>{/if}
    </div>
  {/each}
</div>

{#if viewing}
  <CardModal cards={viewing.cards} index={viewing.i} group="card" {why}
             onIndex={i => viewing && (viewing = { ...viewing, i })}
             onClose={closeCard} />
{/if}

<form class="brewcomposer" onsubmit={e => { e.preventDefault(); if (!busy) onsend() }}>
  {#if pencilled}
    <p class="brewpencil"><span aria-hidden="true">✎</span> Pencilled cards are waiting
      in the draft. Strike what you don't want — your next message keeps the rest.</p>
  {/if}
  <div class="brewcomprow">
    <textarea bind:value={draft} onkeydown={key} rows="2" aria-label="Your message"
              placeholder={messages.length || local.length
                ? 'answer, push back, or ask for the next batch…'
                : 'a card, an idea, a deck you want to change…'}></textarea>
    {#if busy}
      <!-- Stop is SAFE: write tools are applied at the END of a turn (D10), so
           a turn stopped partway has pencilled nothing in. -->
      <button class="btn" type="button" onclick={onstop}>Stop</button>
    {:else}
      <button class="btn primary" type="submit" disabled={!draft.trim()}>Send</button>
    {/if}
  </div>
  <BrewListHint text={draft} {format} />
  <p class="sendhint"><span class="keyhint">Enter to send, Shift+Enter for a new
    line.</span> Each turn is a paid AI call.</p>
</form>
