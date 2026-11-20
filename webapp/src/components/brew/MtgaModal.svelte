<!--
  MtgaModal -- what an MTGA log brought in, the opponents to name, and the
  member's own field, in one dialog off the Brew page (UI revamp U6, settled
  with Chris 2026-11-05).

  Chris, after his first upload: "All that info is not going to work on the
  brew page above the actual body/form that's needed ... It feels like this
  will almost need its own modal." So the page keeps one line and a button,
  and this holds the rest, in three tabs:

  - What came in: the matches, wildcards on hand, and decks on MTGA that are
    not in Decks, with bring-in (D51: offered, never assumed). It ends by
    leading on to naming.
  - To name (N): ONE opponent at a time -- the date, your deck, the result and
    what they showed, because an opponent is named by remembering the game.
    The box offers the member's earlier names and the format's archetype
    names, and keeps EXACTLY what is typed (Chris: "Should stand with what
    the user types though, even if it's wrong"). Skip leaves it for later, in
    memory only; Don't know drops it for good (never asked again, listed
    nowhere, the match kept).
  - Your field: rename, merge, forget -- the same three Brew may propose.
    Merge and forget confirm once; neither can be taken back.

  plans/opponents.md (2026-11-19, Chris: "I don't have any way to know what I
  have named"; "Display of the cards helps since I can recognize by art or
  text before just a card name"):
  - To name shows the cards they showed as CARDS (D2), each opening the card
    viewer, and your names as a visible list, most faced first -- not a
    <datalist> that shows only once you type. Pick one of yours and it asks
    which BUILD of it this was (O3): it pre-picks the build that shares the
    most of what they showed, or "a new build" when none shares a card (D11).
  - The third tab is "Opponents" (D12): the Match log's own list (Opponents),
    with its rename, merge, forget and the build moves.
  - On a phone it's a full-screen sheet with Name it / Skip / Don't know
    pinned to the bottom (D8).

  The `<dialog>`/`showModal()` of CardModal and ExportModal: Tab is trapped,
  Esc closes, the page behind is inert and does not scroll. It never opens by
  itself; the page's "See what came in" and "N to name" open it.

  Props
    result    the upload just made, or null (the tab then reads the status)
    status    GET /api/mtga
    start     the tab to open on
    onClose   it closed
    onchanged something was named, dropped or tidied: the page refreshes
-->
<script lang="ts">
  import { untrack } from 'svelte'
  import { get, post } from '../../lib/api'
  import { link } from '../../lib/router.svelte'
  import { arch, day, nice, plural, titleCase } from '../../lib/util'
  import { wildcardParts } from '../../lib/brew'
  import CardModal from '../CardModal.svelte'
  import Opponents from '../Opponents.svelte'
  import type { MtgaInventory, MtgaNameBody, MtgaNamed, MtgaOpponents, MtgaStatus,
                MtgaUnplaced, MtgaUpload, OpponentBuild, OpponentDeck } from '../../lib/types'

  type Tab = 'in' | 'name' | 'field'
  let { result, status, start = 'in', onClose, onchanged }: {
    result: MtgaUpload | null
    status: MtgaStatus | null
    start?: Tab
    onClose: () => void
    onchanged: () => Promise<void> | void
  } = $props()

  // The tab it OPENS on; after that the member's presses move it.
  let tab = $state<Tab>(untrack(() => start))
  let dlg = $state<HTMLDialogElement | null>(null)
  let panel = $state<HTMLElement | null>(null)
  $effect(() => {
    if (dlg && !dlg.open) { dlg.showModal(); panel?.focus() }
  })
  $effect(() => {
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prev }
  })
  function shut() { dlg?.close() }

  const matches = (n: number) => `${n} ${n === 1 ? 'match' : 'matches'}`
  const vs = (o: string) => (o === 'Unplaced' ? 'a deck not named yet' : o)
  const isErr = (x: unknown): x is { error: string } => !!x && typeof x === 'object' && 'error' in x
  const SHOWN = 12

  // ------------------------------------------------------------ what came in
  const inventory = $derived<MtgaInventory | null>(result?.inventory ?? status?.inventory ?? null)
  const hand = $derived(inventory ? wildcardParts({ ...inventory, unknown: 0 }) : [])
  type Brought = { deck_id: number; name: string } | 'busy' | { error: string }
  let brought = $state<Record<string, Brought>>({})
  async function bringIn(b: MtgaUpload['bring_in'][number]) {
    if (!b.format) return
    brought[b.arena_id] = 'busy'
    try {
      const r = await post('/api/import', { name: b.name, format: b.format, decklist: b.text })
      brought[b.arena_id] = { deck_id: r.deck_id, name: r.name }
    } catch (err: any) {
      brought[b.arena_id] = { error: String(err?.message ?? err) }
    }
  }

  // ----------------------------------------------------------------- to name
  // The queue is the status's newest opponents still to name. Skip moves one
  // to the back for this sitting only; it comes back next time.
  let skipped = $state<number[]>([])
  const queue = $derived((status?.unplaced ?? []).filter(u => !skipped.includes(u.field_id)))
  const toName = $derived(status?.to_name ?? status?.unplaced.length ?? 0)
  const cur = $derived<MtgaUnplaced | null>(queue[0] ?? null)
  let draft = $state('')
  let busy = $state(false)
  let said = $state<string>('')          // what the last press did, in words
  let err = $state('')

  // Your names (D2): the decks you named in this format, most faced first,
  // each with its builds so the step can ask which (O3). The tournament
  // field's archetype names come up as you type, as the box offered them (U6).
  let opp = $state<MtgaOpponents | null>(null)
  let known = $state<string[]>([])
  const fmt = $derived(cur?.format ?? 'historic')
  async function loadNames(f: string) {
    try { opp = await get(`/api/mtga/opponents?format=${encodeURIComponent(f)}`) } catch { opp = null }
    try { known = (await get(`/api/field?format=${encodeURIComponent(f)}`)).archetypes } catch { known = [] }
  }
  $effect(() => { if (tab === 'name') loadNames(fmt) })
  const mine = $derived((opp?.formats.find(x => x.format === fmt)?.decks ?? []).filter(d => d.by === 'you'))
  const TOP = 6
  let showAll = $state(false)
  const q = $derived(draft.trim().toLowerCase())
  const matching = $derived(mine.filter(d => !q || d.name.toLowerCase().includes(q)))
  const listed = $derived(q || showAll ? matching : matching.slice(0, TOP))
  const exact = $derived(mine.find(d => d.name.toLowerCase() === q) ?? null)
  const fromField = $derived(q ? [...new Set(known.map(k => nice(arch(k))))]
    .filter(n => n.toLowerCase().includes(q) && !mine.some(d => d.name.toLowerCase() === n.toLowerCase()))
    .slice(0, 4) : [])

  // The pick: one of your names, whose build is then asked about, or a new one.
  let picked = $state<{ name: string; deck: OpponentDeck | null } | null>(null)
  let build = $state<'new' | number>('new')
  let label = $state('')
  const theirs = $derived(new Set((cur?.shown ?? []).map(c => c.oracle_id)))
  const shares = (b: OpponentBuild) => b.cards.filter(c => theirs.has(c.oracle_id)).length
  const short = (n: string) => n.split(' // ')[0]
  const buildName = (b: OpponentBuild) =>
    b.label ?? (b.own.length ? `${b.own.map(short).join(', ')}…` : 'its first build')
  function pick(name: string, deck: OpponentDeck | null) {
    picked = { name, deck }
    draft = name
    label = ''
    if (deck) {
      // D11: the build sharing the most of what they showed, if it shares a card.
      const best = [...deck.builds].sort((a, b) => shares(b) - shares(a))[0]
      build = best && shares(best) > 0 ? best.id : 'new'
    } else build = 'new'
  }
  // A name you already use, typed in full, asks about its builds at once.
  $effect(() => { if (!picked && exact) pick(exact.name, exact) })
  const preview = (d: OpponentDeck) =>
    (d.builds[0]?.cards ?? []).slice(0, 3).map(c => short(c.name)).join(', ')
  const nameText = $derived(!picked ? (draft.trim() ? `Name it “${draft.trim()}”` : 'Name it')
    : picked.deck ? (build === 'new' ? `Name it: ${picked.name}, a new build` : `Name it: ${picked.name}`)
    : `Name it “${picked.name}”`)

  // The card viewer, over the dialog, for the cards they showed.
  let viewing = $state<number | null>(null)
  const viewCards = $derived((cur?.shown ?? []).map(c => ({ oracle_id: c.oracle_id, name: c.name, mana_cost: null })))

  function reset() { draft = ''; picked = null; build = 'new'; label = ''; showAll = false }
  async function nameIt(e?: SubmitEvent) {
    e?.preventDefault()
    if (!cur || busy || !draft.trim()) return
    const deck = picked?.deck ?? null
    busy = true; err = ''
    try {
      const body: MtgaNameBody = { name: picked?.name ?? draft }
      if (deck) {
        body.build = build
        if (build === 'new' && label.trim()) body.label = label.trim()
      }
      const r: MtgaNamed = await post(`/api/mtga/opponent/${cur.field_id}`, body)
      said = `Named ${r.name}${r.new_build ? ', a new build' : ''}${r.placed ? `, and ${r.placed} more ${r.placed === 1 ? 'match' : 'matches'} with it` : ''}.`
      reset()
      await onchanged()
      await loadNames(fmt)
    } catch (x: any) { err = String(x?.message ?? x) } finally { busy = false }
  }
  function skip() {
    if (!cur) return
    skipped = [...skipped, cur.field_id]
    said = 'Skipped: it comes back next time.'
    reset()
  }
  async function dontKnow() {
    if (!cur || busy) return
    busy = true; err = ''
    try {
      await post(`/api/mtga/opponent/${cur.field_id}/drop`)
      said = "Left out: it won't be asked about again. The match still counts."
      reset()
      await onchanged()
    } catch (x: any) { err = String(x?.message ?? x) } finally { busy = false }
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<dialog class="cmodal mtgamodal" bind:this={dlg} aria-labelledby="mm-title"
        onclose={onClose} onclick={e => { if (e.target === dlg) shut() }}>
  <div class="cmpanel" bind:this={panel} tabindex="-1">
    <header class="cmhead">
      <h2 class="exname" id="mm-title">Your MTGA log</h2>
      <button class="btn cmx" type="button" onclick={shut} aria-label="Close">×</button>
    </header>
    <div class="mmtabs" role="tablist" aria-label="MTGA">
      <button class="tab" role="tab" class:active={tab === 'in'} aria-selected={tab === 'in'}
              onclick={() => (tab = 'in')}>What came in</button>
      <button class="tab" role="tab" class:active={tab === 'name'} aria-selected={tab === 'name'}
              onclick={() => (tab = 'name')}>To name <span class="tn">{toName}</span></button>
      <button class="tab" role="tab" class:active={tab === 'field'} aria-selected={tab === 'field'}
              onclick={() => (tab = 'field')}>Opponents</button>
    </div>

    <div class="exbody mmbody">
      {#if tab === 'in'}
        {#if result}
          <p class="mtgahead">
            {#if result.added}Added {matches(result.added)}: you won {result.record.won},
              lost {result.record.lost}{#if result.record.unknown}, {result.record.unknown} unknown{/if}.
            {:else}No new matches.{/if}
            {#if result.already}<span class="mtgaquiet">{matches(result.already)} already here.</span>{/if}
          </p>
          {#if result.unfinished}
            <p class="mtgaquiet">{result.unfinished === 1 ? 'One match was' : `${result.unfinished} matches were`}
              still going when the log ended. It comes in with your next log.</p>
          {/if}
          {#each result.warnings as w}<p class="formmsg mtgamsg">{w}</p>{/each}
          {#if result.matches.length}
            <ul class="mtgalist">
              {#each result.matches.slice(0, SHOWN) as m (m.match_id)}
                <li>
                  <span class="mtgawhen">{day(m.played_at)}{m.bo === 3 ? ' · Bo3' : ''}</span>
                  <span class="mtgadeck">
                    {#if m.deck}
                      <a href="/deck/{m.deck.deck_id}" use:link onclick={shut}>{titleCase(m.deck.name)}</a>
                      {#if m.deck.version_label}<span class="mtgaquiet">played as “{m.deck.version_label}”</span>{/if}
                    {:else}
                      {m.deck_name ?? 'a deck'} <span class="mtgaquiet">not in your decks</span>
                    {/if}
                  </span>
                  <span class="mtgaopp">{m.opponent ? `vs ${vs(m.opponent)}` : 'they showed nothing'}</span>
                  <span class="mtgares">{m.won === null ? '?' : m.won ? 'won' : 'lost'}</span>
                </li>
              {/each}
            </ul>
            {#if result.matches.length > SHOWN}<p class="mtgaquiet">and {result.matches.length - SHOWN} more.</p>{/if}
          {/if}
          {#if result.unread}
            <p class="mtgaquiet">{plural(result.unread, 'card')} MTGA named that Whetstone can't
              read yet. They fill in on their own when the card data next updates.</p>
          {/if}
        {:else if status?.last}
          <p class="mtgahead">Your last log came in {day(status.last.at)}: {matches(status.matches)}
            in all, and you won {status.record.won}.</p>
        {:else}
          <p class="mtgahead">No log yet.</p>
        {/if}

        {#if hand.length}
          <p class="mtgahand"><span class="brewlabel">wildcards on hand</span>
            {#each hand as p (p.letter)}<span class="brewwc" title={p.word}
              aria-label={`${p.n} ${p.word}`}>{p.n.toLocaleString()}{p.letter}</span>{/each}
            <span class="mtgaquiet">{day(inventory?.at)}</span></p>
        {/if}

        {#if result?.bring_in.length}
          <div class="mtgasub">
            <p class="brewlabel">on MTGA, not in your decks</p>
            <ul class="mtgalist">
              {#each result.bring_in as b (b.arena_id)}
                {@const s = brought[b.arena_id]}
                <li>
                  <span class="mtgadeck">{b.name}
                    <span class="mtgaquiet">{b.main} main{b.closest ? ` · closest: ${titleCase(b.closest.name)}, ${b.closest.common} in common` : ''}</span></span>
                  {#if s && s !== 'busy' && !isErr(s)}
                    <a class="archbtn" href="/deck/{s.deck_id}" use:link onclick={shut}>open {titleCase(s.name)}</a>
                  {:else if !b.format}
                    <span class="mtgaquiet">its MTGA format isn't one Whetstone reads</span>
                  {:else}
                    <button class="archbtn" type="button" disabled={s === 'busy'}
                            onclick={() => bringIn(b)}>{s === 'busy' ? 'bringing it in…' : 'bring it in'}</button>
                  {/if}
                  {#if isErr(s)}<span class="formmsg err mtgamsg">{s.error}</span>{/if}
                </li>
              {/each}
            </ul>
          </div>
        {/if}

        {#if toName}
          <p class="mmnext"><button class="btn primary" type="button" onclick={() => (tab = 'name')}
            >Next: name {plural(toName, 'opponent')} →</button></p>
        {/if}

      {:else if tab === 'name'}
        {#if said}<p class="formmsg ok mtgamsg" role="status">{said}</p>{/if}
        {#if cur}
          <div class="mmcard">
            <p class="mmwhen"><span class="mtgawhen">{day(cur.played_at)}{cur.bo === 3 ? ' · Bo3' : ''}</span>
              <span>{#if cur.deck}your <a href="/deck/{cur.deck.deck_id}" use:link onclick={shut}
                >{titleCase(cur.deck.name)}</a>{:else}your {cur.deck_name ?? 'deck'}{/if}</span>
              <span class="mtgares">{cur.won === null ? 'result unknown' : cur.won ? 'you won' : 'you lost'}</span></p>
            {#if cur.shown.length}
              <p class="brewlabel mmshowhead">they showed <span class="num">{cur.shown.length}</span>
                {cur.shown.length === 1 ? 'card' : 'cards'} <span class="mmtap">· tap one to read it</span></p>
              <div class="mmshots">
                {#each cur.shown as c, i (c.oracle_id)}
                  <button type="button" class="mmshot" onclick={() => (viewing = i)} aria-label="{c.name}: open the card">
                    {#if c.image}<img src={c.image} alt="" loading="lazy" decoding="async" />{:else}<span class="mmnoimg">{c.name}</span>{/if}
                  </button>
                {/each}
              </div>
            {:else}
              <p class="mmshowed"><span class="brewlabel">they showed</span>
                {cur.cards.length ? cur.cards.join(', ') : 'nothing Whetstone can read yet'}</p>
            {/if}
            <form class="mmform" onsubmit={nameIt}>
              <label class="brewlabel" for="mm-name">what deck was it?</label>
              <input id="mm-name" type="text" maxlength="80" autocomplete="off"
                     placeholder="Type a name, or pick one of yours below" bind:value={draft}
                     oninput={() => (picked = null)} disabled={busy} />
              {#if !picked}
                <div class="mmnames">
                  <p class="brewlabel">{q ? 'your names that match' : 'your names · most faced first'}</p>
                  {#if listed.length || fromField.length || draft.trim()}
                    <ul class="mmnamelist">
                      {#if draft.trim() && !exact}
                        <li><button type="button" class="mmnamebtn" onclick={() => pick(draft.trim(), null)}>
                          <span class="mmnm">A new deck: <b>“{draft.trim()}”</b></span>
                          <span class="mmfaced">kept as you type it</span></button></li>
                      {/if}
                      {#each listed as d (d.name)}
                        {@const sh = d.builds.reduce((m, b) => Math.max(m, shares(b)), 0)}
                        <li><button type="button" class="mmnamebtn" onclick={() => pick(d.name, d)}>
                          <span class="mmnm">{d.name}</span>
                          <span class="mmfaced">faced <span class="num">{d.faced}</span>{d.builds.length > 1 ? ` · ${d.builds.length} builds` : ''}</span>
                          <span class="mmpre">{preview(d)}{#if sh}<span class="mmshare">{` · shares ${sh} of the cards they showed`}</span>{/if}</span>
                        </button></li>
                      {/each}
                      {#each fromField as n (n)}
                        <li><button type="button" class="mmnamebtn" onclick={() => pick(n, null)}>
                          <span class="mmnm">{n}</span><span class="mmfaced">in the tournament field</span></button></li>
                      {/each}
                    </ul>
                  {:else}
                    <p class="mtgaquiet">You haven't named a deck yet: type the first.</p>
                  {/if}
                  {#if !q && !showAll && matching.length > TOP}
                    <button class="btn mmall" type="button" onclick={() => (showAll = true)}>Show all {matching.length} of your names</button>
                  {/if}
                </div>
              {:else if picked.deck}
                <fieldset class="mmbuilds">
                  <legend class="brewlabel">which build of {picked.name}?</legend>
                  {#each picked.deck.builds as b (b.id)}
                    <label class="mmbuild" class:on={build === b.id}>
                      <input type="radio" name="mm-build" checked={build === b.id} onchange={() => (build = b.id)} />
                      <span class="mmbtext">
                        <span class="mmbname">{picked.deck.builds.length > 1 || b.label ? buildName(b) : 'The same deck as before'}</span>
                        <span class="mmbmeta">faced <span class="num">{b.faced}</span> · shares <span class="num">{shares(b)}</span>
                          of the <span class="num">{cur.shown.length}</span> cards they showed</span>
                        {#if b.cards.some(c => c.image)}
                          <span class="mmthumbs">{#each b.cards.filter(c => c.image).slice(0, 8) as c (c.oracle_id)}<img src={c.image} alt={c.name} loading="lazy" decoding="async" />{/each}</span>
                        {/if}
                      </span>
                    </label>
                  {/each}
                  <label class="mmbuild" class:on={build === 'new'}>
                    <input type="radio" name="mm-build" checked={build === 'new'} onchange={() => (build = 'new')} />
                    <span class="mmbtext"><span class="mmbname">A new build of {picked.name}</span>
                      <span class="mmbmeta">Same plan, different cards. It's counted under {picked.name} and kept
                        apart, and you can make it a deck of its own later.</span></span>
                  </label>
                  {#if build === 'new'}
                    <div class="mmlabel">
                      <label class="mmbmeta" for="mm-build-name">a name for this build, if you like</label>
                      <input id="mm-build-name" type="text" maxlength="60" autocomplete="off"
                             placeholder="e.g. the aggressive one" bind:value={label} />
                      <p class="mtgaquiet">Left blank, it's shown by the cards it showed{cur.shown.length ? `: ${cur.shown.slice(0, 3).map(c => short(c.name)).join(', ')}` : ''}.</p>
                    </div>
                  {/if}
                  <p><button class="archbtn" type="button" onclick={() => { picked = null }}>pick another name</button></p>
                </fieldset>
              {:else}
                <p class="mtgaquiet">A new deck in your Opponents, kept exactly as you typed it.
                  <button class="archbtn" type="button" onclick={() => { picked = null }}>pick another name</button></p>
              {/if}
              <div class="mmbar">
                <div class="mmacts">
                  <button class="btn primary" type="submit" disabled={busy || !draft.trim()}
                    >{busy ? 'Saving…' : nameText}</button>
                  <button class="btn" type="button" disabled={busy} onclick={skip}>Skip</button>
                  <button class="btn" type="button" disabled={busy} onclick={dontKnow}>Don't know</button>
                </div>
                <p class="mtgaquiet mmhelp">Later matches with the same cards get the name too. <b>Skip</b>
                  asks again next time; <b>Don't know</b> never asks again, and the match still counts.</p>
              </div>
            </form>
            {#if err}<p class="formmsg err mtgamsg">{err}</p>{/if}
            {#if queue.length > 1}<p class="mtgaquiet">{queue.length - 1} more after this one.</p>{/if}
          </div>
        {:else if skipped.length}
          <p class="mtgahead">You skipped {plural(skipped.length, 'opponent')}. They come back next time.</p>
          <p><button class="btn" type="button" onclick={() => { skipped = []; said = '' }}
            >Go through them again</button></p>
        {:else}
          <p class="mtgahead">Nothing to name.</p>
          <p class="mtgaquiet">Every opponent from your logs is named, placed, or left out.</p>
        {/if}

      {:else}
        <Opponents compact {onchanged} />
      {/if}
    </div>
  </div>
</dialog>

{#if viewing !== null && viewCards.length}
  <CardModal cards={viewCards} index={viewing} group="card" rolesLabel="What it does"
             onIndex={i => (viewing = i)} onClose={() => (viewing = null)} />
{/if}
