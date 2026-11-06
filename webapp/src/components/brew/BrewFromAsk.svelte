<!--
  BrewFromAsk -- what Ask handed over when its talk became a change (M4):
  the `'ask'` row of a brew's transcript, drawn where the brew begins.

  Ask never writes. When the member and Ask agree a swap, Ask hands off and
  this brew opens with it, so nobody explains the deck twice: the summary,
  what was agreed (it becomes batch 1), what the member said, and how Ask
  read the problem. A dashed box, because it is a record of ANOTHER
  conversation, not a turn of this one; its words are one toggle away.

  The words are Ask's own card's (AskDeck), so the handoff reads the same on
  both sides of the press: "Ask's reading", and a count on a basic land --
  "1 Swamp", since "Swamp" alone could be all fifty -- while a singleton deck
  names its other cards bare. A 60-card list counts every card.

  Props
    m          BrewMessage with role 'ask' (`handoff`, `ask_transcript`)
    singleton  a Commander-frame brew: one of each card
-->
<script lang="ts">
  import Prose from '../Prose.svelte'
  import { when } from '../../lib/util'
  import type { BrewMessage, CardQty } from '../../lib/types'

  let { m, singleton = false }: { m: BrewMessage; singleton?: boolean } = $props()

  const h = $derived(m.handoff ?? null)
  const turns = $derived(m.ask_transcript ?? [])
  const BASIC = /^(snow-covered )?(plains|island|swamp|mountain|forest|wastes)$/i
  const counted = (c: CardQty) =>
    c.qty > 1 || !singleton || BASIC.test(c.name) ? `${c.qty} ${c.name}` : c.name
  const cards = (cs: CardQty[]) => cs.map(counted).join(', ')
  const agreed = $derived.by(() => {
    if (!h) return ''
    const parts = []
    if (h.agreed.remove.length) parts.push(`out ${cards(h.agreed.remove)}`)
    if (h.agreed.add.length) parts.push(`in ${cards(h.agreed.add)}`)
    return parts.join('; ')
  })
  let reading = $state(false)
</script>

<div class="bwask" role="group" aria-label="From Ask">
  <p class="bwaskk">From Ask{#if m.at}<span class="bwaskat">{when(m.at)}</span>{/if}</p>
  {#if h?.summary || m.text}<p class="bwasksum">{h?.summary || m.text}</p>{/if}
  {#if h}
    <dl class="bwaskdl">
      {#if agreed}<dt>Agreed</dt><dd>{agreed}</dd>{/if}
      {#if h.said.length}<dt>You said</dt><dd>{h.said.join('; ')}</dd>{/if}
      {#if h.readings.length}<dt>Ask's reading</dt><dd>{h.readings.join('; ')}</dd>{/if}
    </dl>
  {/if}
  {#if turns.length}
    <button class="archbtn bwasktoggle" type="button" aria-expanded={reading}
            onclick={() => (reading = !reading)}
      >{reading ? 'hide the Ask conversation' : 'read the Ask conversation'}</button>
    {#if reading}
      <div class="bwasklog">
        {#each turns as t, i (i)}
          <div class="bwaskturn {t.role}">
            <p class="brewwho">{t.role === 'user' ? 'you' : 'Ask'}</p>
            {#if t.role === 'user'}<p class="brewsaid">{t.content}</p>
            {:else}<div class="brewprose"><Prose text={t.content} /></div>{/if}
          </div>
        {/each}
      </div>
    {/if}
  {/if}
</div>
