<!--
  BrewBatches -- every batch the AI has pencilled in, newest first, and the
  way back into any of them.

  D5: "Nothing committed is locked. I like the last batch, committed to it,
  but in the next run, maybe something switches out and I need to go back to
  the first batch and edit." So a kept batch can be REOPENED: its surviving
  cards go back under the pencil, can be struck again, and the next turn is
  told which batch is open. A batch the engine refused cards from says which
  and why, because a card that silently failed to arrive is a card the person
  goes on believing is in the deck.

  Numbered by position in THIS build (batch 1, 2, 3) rather than by database
  id, which counts every brew the member has ever made.
-->
<script lang="ts">
  import { when } from '../../lib/util'
  import type { BrewBatch } from '../../lib/types'

  let { batches, disabled, pending = '', onreopen }: {
    batches: BrewBatch[]
    disabled: boolean
    /** The draft edit in flight; `reopen:<id>` is one of these. */
    pending?: string
    onreopen: (id: number) => void
  } = $props()

  const numbered = $derived(
    [...batches].sort((a, b) => a.id - b.id).map((b, i) => ({ b, n: i + 1 })).reverse())
  const qty = (cs: { qty: number }[]) => cs.reduce((s, c) => s + c.qty, 0)
  const STATUS = { pencilled: 'pencilled ✎', kept: 'kept', reopened: 'reopened ✎' } as const
</script>

<section class="brewsec" aria-labelledby="bb-head">
  <div class="brewhead"><h3 id="bb-head">Batches</h3><span class="line"></span>
    <span class="n">{batches.length}</span></div>
  <ol class="brewbatches">
    {#each numbered as { b, n } (b.id)}
      <li class="brewbatch {b.status}">
        <details>
          <summary>
            <span class="brewbn">batch {n}</span>
            <span class="brewbat">{when(b.at)}</span>
            <span class="brewbdelta">{#if b.add.length}+{qty(b.add)}{/if}{#if b.add.length && b.remove.length}{' '}{/if}{#if b.remove.length}−{qty(b.remove)}{/if}</span>
            {#if b.struck.length}<span class="brewbx">{b.struck.length} struck</span>{/if}
            {#if b.refused.length}<span class="brewbx refused">{b.refused.length} refused</span>{/if}
            <span class="brewbstatus">{STATUS[b.status]}</span>
          </summary>
          <ul class="brewbcards">
            {#each b.add as c (c.oracle_id + c.zone)}
              <li><span class="brewbsign">+</span><span class="qty">{c.qty}</span>
                <span class="brewbname">{c.name}</span>{#if c.zone === 'side'}<span class="tag">side</span>{/if}
                {#if c.why}<span class="brewbwhy">{c.why}</span>{/if}</li>
            {/each}
            {#each b.remove as c (c.oracle_id + c.zone)}
              <li><span class="brewbsign out">−</span><span class="qty">{c.qty}</span>
                <span class="brewbname">{c.name}</span>{#if c.zone === 'side'}<span class="tag">side</span>{/if}
                {#if c.why}<span class="brewbwhy">{c.why}</span>{/if}</li>
            {/each}
            {#each b.refused as r, i (i)}
              <li class="refused"><span class="brewbsign">×</span><span class="qty"></span>
                <span class="brewbname">{r.card}</span>
                <span class="brewbwhy">{r.reason}</span></li>
            {/each}
          </ul>
        </details>
        {#if b.status === 'kept'}
          <button class="btn brewreopen" class:waiting={pending === `reopen:${b.id}`} type="button"
                  {disabled} aria-busy={pending === `reopen:${b.id}`}
                  onclick={() => onreopen(b.id)}
            >{pending === `reopen:${b.id}` ? 'reopening…' : 'reopen'}</button>
        {/if}
      </li>
    {/each}
  </ol>
</section>
