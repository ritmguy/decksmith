<!--
  BrewBatchBlock -- a batch, in the conversation, where it arrives
  (brew-merge M8). It replaced the one line "✎ batch 4 · +5 −1 · see it in
  the draft": the cards a turn pencilled are the thing the member answers,
  and sending them off to another pane to read them was the density Chris
  asked to lose ("The Brew page is good, but dense").

  Grouped by package, the way the AI filed them, then an "Out" group for what
  it takes out, then anything the engine refused and why -- a card that
  silently failed to arrive is a card the member goes on believing is in.

  Each row: the count, the name (a tap opens the card viewer over this
  batch's cards, with why each is in), its price or wildcard rarity, and one
  button. On a pencilled or reopened batch the button strikes the proposal
  (–) or puts it back (↺), through today's strike route; striking a removal
  keeps the card. A kept batch has no buttons -- reopen it first (D5), from
  its header or the drawer -- so a stray tap on history can't edit a deck the
  member settled. The member's next message keeps the rest, as before (D11),
  and so does Keep all on the newest open batch's header (M11): after Build
  the rest, a member who just leaves never sent that message, and the ~37
  cards it pencilled stayed pencilled. One button, on the newest only,
  because it keeps every open batch, as a message does.

  Over FOLD_ROWS rows (Build the rest lands ~37 cards) the batch folds to one
  line per package, each opened on its own.

  Props
    batch     BrewBatch
    n         its number in this build (1, 2, 3), not its database id
    cost      (card) => "$1.20" | "4M" | null
    disabled  a turn or an edit is running
    pending   the draft edit in flight (`strike:<row key>`, `reopen:<id>`, `keep`)
    newest    the newest open batch: its header carries Keep all
    onstrike  (batch, card, row key)
    onreopen  (batch id)
    onkeep    () -- Keep all
-->
<script lang="ts">
  import CardModal from '../CardModal.svelte'
  import { batchGroups, FOLD_ROWS, isOpen, type BatchGroup, type BatchRow } from '../../lib/brew'
  import type { BrewBatch, BrewBatchCard } from '../../lib/types'
  import { market, money } from '../../lib/money.svelte'

  let { batch, n, cost, disabled, pending = '', newest = false, onstrike, onreopen, onkeep }: {
    batch: BrewBatch
    n: number
    cost: (c: BrewBatchCard) => string | null
    disabled: boolean
    pending?: string
    newest?: boolean
    onstrike: (b: BrewBatch, c: BrewBatchCard, key: string) => void
    onreopen: (id: number) => void
    onkeep?: () => void
  } = $props()

  const groups = $derived(batchGroups(batch))
  const rows = $derived(groups.reduce((s, g) => s + g.rows.length, 0))
  const folded = $derived(rows > FOLD_ROWS)
  const open = $derived(isOpen(batch))
  const sum = (cs: { qty: number }[]) => cs.reduce((s, c) => s + c.qty, 0)
  // Opened packages of a folded batch, by name; a normal batch ignores it.
  let opened = $state<Record<string, boolean>>({})

  // A package's money, when every row in it has a price: a sum over half the
  // cards would read as the package's cost.
  function groupCost(g: BatchGroup): string | null {
    let total = 0
    const sign = market().symbol
    for (const r of g.rows) {
      const c = cost(r.card)
      if (!c?.startsWith(sign)) return null
      if (!r.struck) total += Number(c.slice(sign.length).replace(/,/g, ''))
    }
    return money(total)
  }
  const sample = (g: BatchGroup) =>
    g.rows.map(r => (r.card.qty > 1 ? `${r.card.qty} ${r.card.name}` : r.card.name)).join(', ')

  function says(r: BatchRow): string {
    const name = r.card.name
    if (r.out) return r.struck ? `Take ${name} out after all` : `Keep ${name} in the deck`
    return r.struck ? `Put ${name} back` : `Strike ${name}`
  }

  // The viewer flips through this batch's cards, adds then removals.
  type Ref = { oracle_id: string; name: string; mana_cost: null }
  const refs = $derived<Ref[]>(groups.flatMap(g => g.rows).map(r =>
    ({ oracle_id: r.card.oracle_id, name: r.card.name, mana_cost: null })))
  let viewing = $state<{ i: number; from: HTMLElement | null } | null>(null)
  function view(r: BatchRow, e: MouseEvent) {
    const i = refs.findIndex(x => x.oracle_id === r.card.oracle_id)
    if (i >= 0) viewing = { i, from: e.currentTarget as HTMLElement }
  }
  function close() {
    const from = viewing?.from
    viewing = null
    from?.focus?.()
  }
  const why = (oid: string) =>
    [...batch.add, ...batch.remove].find(c => c.oracle_id === oid)?.why || null
</script>

{#snippet row(r: BatchRow)}
  {@const waiting = pending === `strike:${r.key}`}
  {@const c = cost(r.card)}
  <li class="bwrow" class:out={r.out} class:struck={r.struck} class:kept={!open}>
    <span class="bwq">{r.card.qty}</span>
    <span class="bwnm">
      {#if open}<span class="bwmark" aria-hidden="true">{r.out ? 'out' : r.struck ? '−' : '✎'}</span>{:else if r.out}<span
        class="bwmark" aria-hidden="true">out</span>{/if}<button class="bwcn" type="button"
        aria-haspopup="dialog" onclick={e => view(r, e)}>{r.card.name}</button>{#if r.card.zone === 'side'}<span
        class="tag">side</span>{:else if r.card.zone === 'commander'}<span class="tag">commander</span>{/if}{#if r.out && r.struck}<span
        class="bwkept">stays in</span>{/if}
    </span>
    <span class="bwpr">{c ?? ''}</span>
    {#if open}
      <button class="bwx" class:waiting type="button" {disabled} aria-busy={waiting}
              aria-label={says(r)} title={says(r)}
              onclick={() => onstrike(batch, r.card, r.key)}><span
        class:bwback={r.struck && !waiting}>{waiting ? '…' : r.struck ? '↺' : '–'}</span></button>
    {:else}<span class="bwx ro" aria-hidden="true"></span>{/if}
  </li>
{/snippet}

<div class="bwbatch" class:kept={!open} role="group" aria-label="Batch {n}">
  <div class="bwbh">
    <!-- Spaces spelled out: Svelte trims the whitespace at the edges of an
         {#if}, and "+5−1· 1 struck" ran together (screenshot-caught). -->
    <span><span aria-hidden="true">✎</span> batch <span class="n">{n}</span>{#if batch.add.length}{' · '}<b
      >+{sum(batch.add)}</b>{/if}{#if batch.remove.length}{batch.add.length ? ' ' : ' · '}<b
      >−{sum(batch.remove)}</b>{/if}{#if batch.struck.length}{' · '}<span
      class="n">{batch.struck.length}</span> struck{/if}{#if batch.refused.length}{' · '}<span
      class="bwrefn"><span class="n">{batch.refused.length}</span> refused</span>{/if}</span>
    <span class="sp"></span>
    {#if open && newest && onkeep}
      <span class="bwnote bwkeepnote">struck cards stay out; Keep all or your next message keeps the rest</span>
      <button class="btn bwkeep" type="button" {disabled} aria-busy={pending === 'keep'}
              title="Keep the cards you didn't strike, without sending a message"
              onclick={() => onkeep?.()}>{pending === 'keep' ? 'keeping…' : 'Keep all'}</button>
    {:else if open}
      <span class="bwnote">struck cards stay out; your next message keeps the rest</span>
    {:else}
      <span class="bwnote">kept</span>
      <button class="btn sm" type="button" {disabled} aria-busy={pending === `reopen:${batch.id}`}
              onclick={() => onreopen(batch.id)}
        >{pending === `reopen:${batch.id}` ? 'reopening…' : 'reopen'}</button>
    {/if}
  </div>

  {#if folded}
    <!-- One line per package: what is in it, what it costs, and open. -->
    <ul class="bwfold">
      {#each groups as g (g.kind + g.name)}
        {@const gc = groupCost(g)}
        <li class="bwfoldrow" class:out={g.kind === 'out'}>
          <span class="bwsum"><span class="bwsumk">{g.name}</span> <span class="n">{g.copies}</span>: {sample(g)}</span>
          <span class="bwpr">{gc ?? ''}</span>
          <button class="btn sm" type="button" aria-expanded={!!opened[g.name]}
                  onclick={() => (opened[g.name] = !opened[g.name])}
            >{opened[g.name] ? 'close' : 'open'}</button>
        </li>
        {#if opened[g.name]}
          <li class="bwfoldopen"><ul class="bwrows">{#each g.rows as r (r.key)}{@render row(r)}{/each}</ul></li>
        {/if}
      {/each}
    </ul>
  {:else}
    {#each groups as g (g.kind + g.name)}
      <div class="bwpk">
        <h5>{g.name} <span class="n">{g.copies}</span></h5>
        <ul class="bwrows">{#each g.rows as r (r.key)}{@render row(r)}{/each}</ul>
      </div>
    {/each}
  {/if}

  {#if batch.refused.length}
    <div class="bwpk bwrefused">
      <h5>Refused <span class="n">{batch.refused.length}</span></h5>
      <ul class="bwrows">
        {#each batch.refused as r, i (i)}
          <li class="bwref"><span class="bwrefname">{r.card}</span> <span class="bwrefwhy">{r.reason}</span></li>
        {/each}
      </ul>
    </div>
  {/if}
</div>

{#if viewing}
  <CardModal cards={refs} index={viewing.i} group="card" {why}
             onIndex={i => viewing && (viewing = { ...viewing, i })} onClose={close} />
{/if}
