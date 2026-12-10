<script lang="ts">
  import { get, post } from '../lib/api'
  import CardListShape from './CardListShape.svelte'
  import CardModal from './CardModal.svelte'
  import State from './State.svelte'
  import HelpLink from './HelpLink.svelte'
  import Info from './Info.svelte'
  import { deckmarks } from '../lib/deckmarks.svelte'
  import { market, money } from '../lib/money.svelte'
  import type { Bracket, Card, DeckBundle, PayloadCard } from '../lib/types'

  // stamp changes whenever the deck changed; budget/bracket are this block's
  // own. `bracket` is the deck's own, carried down so the picks can be checked
  // against it (D2) -- the server's label and effective number, never the raw
  // detection (S9). `ceiling` is false for a format with no commander, which
  // has no bracket to cap (S11).
  //
  // The rest is for ACTING on a row (plans/deck-panel.md F3), which until
  // 2026-10-16 no row could do. `cards` is the deck's own list, for choosing a
  // cut; `onBundle` takes the re-audited deck the edit answers with, exactly
  // as the card list's edits do; `beside` says the card list is on screen next
  // to this (the panel), so a chosen cut can say it is marked there; `brewHref`
  // is where a brew's "see why" goes.
  let { deckId, stamp, bracket: own = null, ceiling = true, cards = [], onBundle,
        beside = false, brewHref, cache }: {
    deckId: number; stamp: number; bracket?: Bracket | null; ceiling?: boolean
    cards?: Card[]; onBundle?: (b: DeckBundle) => void; beside?: boolean; brewHref?: string
    /** The deck page's, so a remount (the panel's Ask <-> Upgrades switch, a tab
        change) reads the answer it already had instead of asking again. */
    cache?: Map<string, unknown>
  } = $props()
  // The fits list's note, behind an ⓘ (R3 b); the id is per instance, since
  // the panel and the tab can each hold one.
  const uid = $props.id()
  let fitsWhy = $state(false)
  let budget = $state<string>('')
  let bracket = $state<string>('')
  let data = $state<any | null>(null)
  let error = $state('')

  // A sequence number, because changing the budget fires a second request
  // while the first is in flight and the slower answer must not win.
  let seq = 0
  async function load() {
    const p = new URLSearchParams()
    if (budget) p.set('budget', budget)
    if (bracket) p.set('bracket', bracket)
    const mine = ++seq
    // The rows are about to be replaced, and an open Add's cut may not even be
    // in the deck any more.
    closeAdd()
    error = ''
    const key = `${deckId}|${stamp}|${p}`
    if (cache?.has(key)) { data = cache.get(key); return }
    data = null
    try {
      const d = await get(`/api/deck/${deckId}/upgrade?${p}`)
      cache?.set(key, d)
      if (mine === seq) data = d
    } catch (e: any) {
      if (mine === seq) error = String(e.message ?? e)
    }
  }
  $effect(() => { void stamp; void budget; void bracket; load() })
  // A ceiling left set on a Commander deck must not ride along silently onto a
  // page that no longer shows the select.
  $effect(() => { if (!ceiling && bracket) bracket = '' })

  const limited = $derived(!!budget || !!bracket)
  function clearLimits() { budget = ''; bracket = '' }

  // ---- Add (F3). A deck with room takes the card in one press. A FULL deck --
  // every finished Commander deck -- asks what comes out, because the server
  // only names a cut for a spell that's hard to cast and a 101-card deck is
  // the alternative. The chosen cut is marked in the card list (deckmarks)
  // before anything is written; Swap in is one `cards/swap`, one copy each way.
  let adding = $state<PayloadCard | null>(null)
  let cutQ = $state('')
  let cut = $state<Card | null>(null)
  let busy = $state(false)
  let addErr = $state('')
  const full = $derived(!!data?.plan?.needs_cut)
  const mains = $derived(cards.filter(c => c.zone === 'main'))
  const matches = $derived.by(() => {
    const q = cutQ.trim().toLowerCase()
    if (!q || (cut && cut.name === cutQ)) return []
    return mains.filter(c => c.name.toLowerCase().includes(q)).slice(0, 6)
  })

  function closeAdd() {
    adding = null; cut = null; cutQ = ''; addErr = ''
    deckmarks.out = ''; deckmarks.lit = ''
  }
  function choose(c: Card) {
    cut = c; cutQ = c.name
    deckmarks.out = c.oracle_id; deckmarks.lit = ''
  }
  // Marks belong to this view; leaving it must not strand one on the list.
  $effect(() => () => { deckmarks.out = ''; deckmarks.lit = '' })

  async function mutate(path: string) {
    busy = true
    addErr = ''
    try {
      const b = await post(`/api/deck/${deckId}/${path}`)
      closeAdd()
      onBundle?.(b)
    } catch (e: any) {
      addErr = String(e.message ?? e)
    } finally {
      busy = false
    }
  }
  function add(it: PayloadCard) {
    if (!it.oracle_id || busy) return
    if (adding?.oracle_id === it.oracle_id) { closeAdd(); return }
    if (!full) { mutate(`cards?oracle_id=${it.oracle_id}`); return }
    closeAdd()
    adding = it
    // The engine's own cut, when it named one (B2), starts chosen.
    const pre = it.cut_oracle_id ? mains.find(c => c.oracle_id === it.cut_oracle_id) : undefined
    if (pre) choose(pre)
  }
  function swapIn() {
    if (!adding?.oracle_id || !cut || busy) return
    mutate(`cards/swap?out=${cut.oracle_id}&into=${adding.oracle_id}&zone=main&qty=1`)
  }
  function cutKey(e: KeyboardEvent) {
    if (e.key === 'Escape') { e.preventDefault(); closeAdd() }
    else if (e.key === 'Enter') {
      e.preventDefault()
      if (cut) swapIn()
      else if (matches.length) choose(matches[0])
    }
  }
  // The caret goes in the box -- except on a touch screen, where focusing a
  // field raises the keyboard over the very rows being chosen from (AskDeck's
  // rule, same reason).
  function focusIn(node: HTMLInputElement) {
    if (!matchMedia('(pointer: coarse)').matches) node.focus()
  }

  // ---- Opening a card: the block's own rows, so ‹ › stays among them, as the
  // deck sheet's viewer stays within a group (5b D9).
  let open = $state<{ cards: { oracle_id: string; name: string; mana_cost: null }[];
                      i: number; label: string } | null>(null)
  function openCard(block: { title: string; cards: PayloadCard[] }, it: PayloadCard) {
    const list = block.cards.filter(c => c.oracle_id)
      .map(c => ({ oracle_id: c.oracle_id as string, name: c.name, mana_cost: null }))
    open = { cards: list, label: block.title,
             i: Math.max(0, list.findIndex(c => c.oracle_id === it.oracle_id)) }
  }

  // The bracket a pick takes the deck TO is already on every row (C8). What
  // the row cannot say is that the deck is somewhere else entirely: deck 196
  // reads as bracket 1 and every pick at the `any` default is a combo
  // completion, three of them landing it in bracket 4. Grouped by the bracket
  // reached, highest first, so the count always matches the number named --
  // "3 of these picks take the deck to bracket 4" is a different sentence
  // from "5 of these picks are above bracket 1", and both are true.
  //
  // Against `effective`, not the detected number (S9): a deck detected at 1
  // reads "1-2", and a pick with a bracket-2 floor does not raise it. Counting
  // it did, and told a pod its 1-2 deck was being pushed to bracket 2.
  const effective = $derived(own?.effective ?? null)
  const overs = $derived(
    effective == null || !data ? []
    : Object.entries(
        (data.plan.picks as any[])
          .filter(p => typeof p.bracket === 'number' && p.bracket > effective)
          .reduce((m: Record<string, number>, p) => {
            m[p.bracket] = (m[p.bracket] ?? 0) + 1
            return m
          }, {}))
      .map(([b, n]) => ({ bracket: Number(b), n }))
      .sort((a, b) => b.bracket - a.bracket))
  const brwarn = $derived(!overs.length ? ''
    : overs.map((o, i) => i === 0
        ? `${o.n} of these picks take${o.n === 1 ? 's' : ''} the deck to bracket ${o.bracket}`
        : `${o.n} to bracket ${o.bracket}`).join(', ')
      + ` — this deck reads as bracket ${own?.label}.`
      + (ceiling ? ' Set a ceiling to hide them.' : ''))
</script>

<!-- The question a full deck's Add asks, drawn as the next row under the pick.
     In place rather than a dialog: the answer is a card in the list beside it,
     and a dialog would cover the list it points into. -->
{#snippet cutbox(it: PayloadCard)}
  <li class="cutbox">
    <p class="cutq">Your deck is full, so {it.name} needs a card to take out.</p>
    <div class="cutrow">
      <input type="text" bind:value={cutQ} use:focusIn autocomplete="off"
             placeholder="a card in this deck…" aria-label="Card to take out for {it.name}"
             oninput={() => { if (cut && cut.name !== cutQ) { cut = null; deckmarks.out = '' } }}
             onkeydown={cutKey} />
      <button class="btn primary" type="button" disabled={!cut || busy}
              onclick={swapIn}>{busy ? 'Swapping…' : 'Swap in'}</button>
      <button class="btn" type="button" onclick={closeAdd}>Cancel</button>
    </div>
    {#if matches.length}
      <ul class="cutpicks" aria-label="Cards in this deck">
        {#each matches as c (c.oracle_id)}
          <li><button type="button" class="cutpick" onclick={() => choose(c)}
                onmouseenter={() => (deckmarks.lit = c.oracle_id)}
                onmouseleave={() => (deckmarks.lit = '')}
                onfocus={() => (deckmarks.lit = c.oracle_id)}
                onblur={() => (deckmarks.lit = '')}>{c.name}</button></li>
        {/each}
      </ul>
    {:else if cutQ.trim() && !cut}
      <p class="cutnote">No card in this deck is called that.</p>
    {/if}
    {#if cut && beside}<p class="cutnote">{cut.name} is marked in your list.</p>{/if}
    {#if addErr}<p class="formmsg err">{addErr}</p>{/if}
  </li>
{/snippet}

{#if open}
  <CardModal cards={open.cards} index={open.i} group={open.label}
             onIndex={i => open && (open = { ...open, i })} onClose={() => (open = null)} />
{/if}

{#if error}
  <State kind="failed" text="Couldn't price the upgrades."
         action={{ label: 'Try again', onclick: load }}>
    <p class="note">{error}</p>
  </State>
{:else if !data}
  <State kind="loading" text="Pricing the upgrades…" />
{:else}
  <form class="controls" onsubmit={e => e.preventDefault()}>
    <!-- The sign names the unit (first-look L4): a bare box reading "any"
         did not say whether it wanted money, cards or a count. -->
    <label>Budget <span class="unit" aria-hidden="true">{market().symbol}</span>
      <input type="number" min="0" step="5" placeholder="any" bind:value={budget}
             aria-label={`Budget in ${market().name}`} />
    </label>
    {#if ceiling}
      <label>Bracket ceiling
        <!-- `1-2 / 3 / 4` (S9). A combo's bracket floor is never below 2, so a
             ceiling of 1 hid every combo and read as "nothing to add"; `1-2`
             sends 2, which is what a 1-2 deck can actually hold. 5 went with
             it: no floor reaches 5, so it was `any` under another name. The
             default stays `any` (D2): defaulting to the deck's own bracket
             would hide good upgrades from a player who does not yet know the
             ceiling exists. -->
        <select bind:value={bracket}>
          <option value="">any</option>
          <option value="2">1-2</option>
          <option value="3">3</option>
          <option value="4">4</option>
        </select>
      </label>
    {/if}
    <!-- Its own line, not flung to the far right by `margin-left:auto`. At
         1100px the summary sat ~900px from the controls it describes, so
         "any budget" and "5 of 5 slots filled" never read as cause and
         effect. `.brk` is the same deterministic wrap the deck tiles use. -->
    <span class="brk"></span>
    <span class="summary upsummary">
      <!-- `slots` means swap OPPORTUNITIES once the deck is full, and the
           page printed it as "5 of 5 slots filled" to a 100-card Commander
           deck with no room at all. The payload has said `needs_cut` all
           along; a player who buys five cards on that reading ends up with a
           105-card deck. -->
      {#if data.plan.needs_cut}
        your deck is full — for each card you add, take one out
      {:else}
        <b>{data.plan.picks.length}</b> of {data.plan.slots} slots filled
      {/if}
      <!-- What the picks COST, not money left (first-look L4). "$7.81 to
           spend" on deck 196 read as a balance -- "I didn't set a budget" --
           when it is the five picks' prices added up. -->
      {#if data.plan.picks.length}
        · <b>{money(data.plan.spend)}</b>
        {data.plan.picks.length === 1 ? 'for the one pick' : `for all ${data.plan.picks.length}`} ·
        <!-- `impact` is a 1-10 score per card, summed. Printed bare it was a
             number with no scale: "impact 30" says nothing unless you know how
             many cards it covers and what one card can score -- and "of 50"
             still left the reader to work out that 50 is five tens. -->
        impact <b>{data.plan.total_impact}</b> of {data.plan.picks.length * 10}
        (up to 10 a pick)
      {/if}
      {#if data.plan.free_upgrades} · {data.plan.free_upgrades} you already own{/if}
    </span>
  </form>
  {#if brwarn}
    <!-- Where the ceiling stops being a setting and starts costing the pod
         something, and why a combo sets a floor, is a paragraph (H3). -->
    <p class="brwarn"><span class="bang wrn" aria-hidden="true">!</span>{brwarn}{' '}<HelpLink
      at="upgrades-bracket-ceiling" /></p>
  {/if}
  {#if addErr && !adding}<p class="formmsg err">{addErr}</p>{/if}
  {#each data.blocks as b (b.title)}
    <div class="upblock">
      <h3>{b.title}</h3>
      <CardListShape p={b} onopen={it => openCard(b, it)} onadd={onBundle ? add : undefined}
                     addLabel={full ? 'Add…' : 'Add'} adding={adding?.oracle_id ?? ''}
                     after={cutbox} {brewHref} />
      <!-- A note about the block, which without a rule above it read as one
           more row of the list it follows. -->
      {#if b.note}<p class="note blocknote">{b.note}</p>{/if}
    </div>
  {:else}
    <State kind="empty"
           text={limited ? 'Nothing to add within these limits.'
                         : 'Nothing to add to this deck.'}
           action={limited ? { label: 'Clear the limits', onclick: clearLimits }
                           : undefined} />
  {/each}
  {#if data.fits?.length}
    <!-- What FITS, under what FIXES (2026-09-18). The picks above mend the mana
         and finish combos; these are cards for what the deck is already doing,
         read off its own cards -- Consider over Ponder in a graveyard deck.
         Below the picks on purpose: a colour the deck cannot cast its spells
         without outranks a ninth death trigger. -->
    <div class="fitshead">
      <h3>Cards that fit what this deck is doing</h3><Info bind:open={fitsWhy}
        controls="{uid}-fits-why" />
    </div>
    <!-- Where the list comes from, behind an ⓘ (R3 b). -->
    <div class="infonote" id="{uid}-fits-why" hidden={!fitsWhy}>
      <p>From the themes on the deck page, most played first.{' '}<HelpLink
        at="upgrades-cards-that-fit-what-the-deck-is-doing" /></p></div>
    {#each data.fits as b (b.title)}
      <div class="upblock">
        <h3>{b.title}{#if b.light}<span class="fitlight">your deck is light on these</span>{/if}</h3>
        <CardListShape p={b} onopen={it => openCard(b, it)} onadd={onBundle ? add : undefined}
                       addLabel={full ? 'Add…' : 'Add'} adding={adding?.oracle_id ?? ''}
                       after={cutbox} {brewHref} />
        {#if b.note}<p class="note blocknote">{b.note}</p>{/if}
      </div>
    {/each}
  {/if}
{/if}
