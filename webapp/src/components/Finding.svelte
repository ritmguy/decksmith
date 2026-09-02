<script lang="ts">
  import { nice } from '../lib/util'
  import { askbus } from '../lib/askbus.svelte'
  import CardListShape from './CardListShape.svelte'
  import TableShape from './TableShape.svelte'
  import BandsShape from './BandsShape.svelte'

  let { f, isNew = false, llm = false }:
    { f: any; isNew?: boolean; llm?: boolean } = $props()
  const p = $derived(f.payload ?? {})
  const hasBody = $derived(
    (p.cards?.length ?? 0) + (p.rows?.length ?? 0) + (p.bullets?.length ?? 0) > 0)
  let open = $state(f.severity === 'error')
</script>

<details class="finding" data-sev={f.severity} bind:open>
  <summary class="f-top">
    <span class="code">{nice(f.code).toLowerCase()}</span>
    <span class="claim">{f.claim}
      {#if p.note && !hasBody}<span class="note">{p.note}</span>{/if}
    </span>
    {#if isNew}<span class="new">new</span>{/if}
    {#if hasBody}<span class="chev">▶</span>{/if}
  </summary>
  {#if hasBody}
    <div class="f-body">
      {#if f.kind === 'card_list'}<CardListShape {p} />
      {:else if f.kind === 'table'}<TableShape {p} />
      {:else if f.kind === 'bands'}<BandsShape {p} />
      {:else if p.bullets}
        <ul class="bullets">{#each p.bullets as b}<li>{b}</li>{/each}</ul>
      {/if}
      {#if p.note}<p class="note">{p.note}</p>{/if}
      {#if llm}
        <button class="listtoggle explain"
                onclick={() => (askbus.pending =
                  `Explain the "${nice(f.code)}" finding — ${f.claim} — and what I should do about it.`)}>
          Explain this →</button>
      {/if}
    </div>
  {/if}
</details>
