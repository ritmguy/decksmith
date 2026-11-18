<!--
  GameReview -- "Review this game" on the Match log's turn-by-turn view
  (plans/game-memory.md B3). Settled on the 2026-11-17 mock:
  - on a press (D4), above the turns, and turn numbers in it go to the turn (D12);
  - kept with the game; "review again" runs a new one and replaces it (D13);
  - one review per press, no follow-up questions yet (D14);
  - fixed sections (D23), which `gamereview.py`'s preamble asks for and the
    page renders as Prose headings;
  - no cost on screen (D24): every review is metered in `llm_usage`.

  The words are the model's, rendered by `Prose` (no `{@html}`: model output
  carrying card names is never markup). Card names in it open the card, the
  same cards the record names. While it writes, its lookups show as one line
  each, like Ask's, and its reasoning shows only until the first word lands.

  Nothing is drawn when no AI is configured (`llm: false`, graceful absence).
  A failed or cut-off review keeps nothing on the server, so the kept one, if
  any, comes back.
-->
<script lang="ts">
  import type { Snippet } from 'svelte'
  import Prose from './Prose.svelte'
  import { readSse } from '../lib/stream'
  import { day } from '../lib/util'
  import type { ArenaGame, BrewCardRef } from '../lib/types'

  let { game, cards, onturn, oncard, onkept, after }: {
    game: ArenaGame
    cards: BrewCardRef[]
    onturn: (turn: number) => void
    oncard: (oracle_id: string) => void
    /** A review finished and was kept: the page reads the game again. */
    onkept: () => void
    /** Drawn under a kept review, above the rule: the notes made from it (B4). */
    after?: Snippet
  } = $props()

  let busy = $state(false)
  let text = $state('')
  let thinking = $state('')
  let tools = $state<string[]>([])
  let failed = $state('')
  let ctl: AbortController | null = null

  // Another game opened: whatever was streaming belongs to the old one.
  $effect(() => {
    void game.match_id; void game.n
    return () => { ctl?.abort(); busy = false; text = ''; thinking = ''; tools = []; failed = '' }
  })

  async function review() {
    busy = true; text = ''; thinking = ''; tools = []; failed = ''
    ctl = new AbortController()
    try {
      await readSse(`/api/arena/game/${encodeURIComponent(game.match_id)}/${game.n}/review`, {}, e => {
        if (e.stage === 'retry') { text = ''; thinking = ''; tools = [] }
        if (e.thinking) thinking += e.thinking
        if (e.tool) tools = [...tools, e.summary || e.tool]
        if (e.delta) text += e.delta
      }, ctl.signal)
      busy = false
      onkept()
    } catch (err: any) {
      busy = false
      if (err?.name === 'AbortError') return
      failed = String(err?.message ?? err)
    }
  }

  const when = (iso: string) => {
    const t = new Date(iso)
    return isNaN(t.getTime()) ? day(iso)
      : `${day(iso)}, ${t.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}`
  }
</script>

{#if game.llm}
  {#if busy}
    <div class="mlrev" aria-live="polite" aria-busy="true">
      <p class="mlrevhead"><span class="k">Review</span><span class="mlquiet">writing…</span></p>
      {#if tools.length}
        <div class="asklooks">{#each tools as t, i (i)}<div class="brewquiet">{t}</div>{/each}</div>
      {/if}
      {#if thinking && !text}<p class="thinkfeed">{thinking.slice(-420)}</p>{/if}
      <div class="mlrevbody"><Prose {text} cursor={true} {cards} {oncard} {onturn} /></div>
    </div>
  {:else if game.review}
    <div class="mlrev">
      <p class="mlrevhead"><span class="k">Review</span>
        <span class="mlquiet">{when(game.review.at)}</span>
        <button class="archbtn" type="button" onclick={review}
                title="Writes a new review and replaces this one">review again</button></p>
      {#if failed}
        <p class="formmsg err">{failed} The review below is the one you had.</p>
      {/if}
      <div class="mlrevbody"><Prose text={game.review.text} {cards} {oncard} {onturn} /></div>
      {@render after?.()}
    </div>
  {:else}
    <div class="mlrevbar">
      <button class="btn primary" type="button" onclick={review}>Review this game</button>
      <span class="mlquiet">The AI reads this game's record and explains what happened. It takes
        about a minute.</span>
    </div>
    {#if failed}
      <p class="formmsg err mlreverr">{failed}{#if text}{' '}What it had written is below; nothing was kept.{/if}</p>
      {#if text}<div class="mlrev"><div class="mlrevbody"><Prose {text} {cards} {oncard} {onturn} /></div></div>{/if}
    {/if}
  {/if}
  <!-- Where the AI's words end and the log's record begins. Without it a kept
       review ran straight into "you kept" and Turn 1, and read as part of the
       record (Chris, on the first preview review, 2026-11-17). Only when there
       are words above it: under the bare button it would be a rule for nothing. -->
  {#if busy || game.review || (failed && text)}
    <p class="mlrevsep" role="separator"><span>What happened, turn by turn</span></p>
  {/if}
{/if}
