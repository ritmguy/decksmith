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
  import type { FieldEntry, MtgaInventory, MtgaNamed, MtgaStatus, MtgaUnplaced,
                MtgaUpload } from '../../lib/types'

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

  // What the box offers: the member's own names for this format first, then
  // the archetypes the format's field knows. A suggestion, never a correction.
  let field = $state<FieldEntry[]>([])
  let known = $state<string[]>([])
  const fmt = $derived(cur?.format ?? 'historic')
  async function loadField(f?: string) {
    try {
      const r = await get(`/api/field${f ? `?format=${encodeURIComponent(f)}` : ''}`)
      field = r.entries
      if (f) known = r.archetypes
    } catch { /* the box still takes what is typed */ }
  }
  $effect(() => { if (tab === 'name') loadField(fmt) })
  $effect(() => { if (tab === 'field') loadField() })
  const offers = $derived([...new Set([
    ...field.filter(e => e.format === fmt).map(e => e.name),
    ...known.map(k => nice(arch(k))),
  ])])

  async function nameIt(e: SubmitEvent) {
    e.preventDefault()
    if (!cur || !draft.trim() || busy) return
    busy = true; err = ''
    try {
      const r: MtgaNamed = await post(`/api/mtga/opponent/${cur.field_id}`, { name: draft })
      said = `Named ${r.name}${r.placed ? `, and ${r.placed} more ${r.placed === 1 ? 'match' : 'matches'} with it` : ''}.`
      draft = ''
      await onchanged()
    } catch (x: any) { err = String(x?.message ?? x) } finally { busy = false }
  }
  function skip() {
    if (!cur) return
    skipped = [...skipped, cur.field_id]
    said = 'Skipped: it comes back next time.'
    draft = ''
  }
  async function dontKnow() {
    if (!cur || busy) return
    busy = true; err = ''
    try {
      await post(`/api/mtga/opponent/${cur.field_id}/drop`)
      said = "Left out: it won't be asked about again. The match still counts."
      draft = ''
      await onchanged()
    } catch (x: any) { err = String(x?.message ?? x) } finally { busy = false }
  }

  // --------------------------------------------------------------- your field
  const formats = $derived([...new Set(field.map(e => e.format))])
  type Doing = { id: number; kind: 'rename' | 'merge' | 'forget'; name: string; other: number | null;
                 armed: boolean; busy: boolean; err: string }
  let doing = $state<Doing | null>(null)
  let fieldSaid = $state('')
  function begin(e: FieldEntry, kind: Doing['kind']) {
    fieldSaid = ''
    doing = { id: e.id, kind, name: e.name, other: null, armed: false, busy: false, err: '' }
  }
  const others = (e: FieldEntry) => field.filter(x => x.format === e.format && x.id !== e.id)
  async function act(e: FieldEntry, ev?: SubmitEvent) {
    ev?.preventDefault()
    const d = doing
    if (!d || d.busy) return
    // Merge and forget cannot be taken back: the first press arms, the
    // second does it, as deleting a deck does.
    if (d.kind !== 'rename' && !d.armed) { d.armed = true; return }
    d.busy = true; d.err = ''
    try {
      if (d.kind === 'rename') {
        const r = await post(`/api/field/${e.id}/rename`, { name: d.name })
        fieldSaid = `Renamed to ${r.name}.`
      } else if (d.kind === 'merge') {
        if (d.other === null) { d.err = 'Pick the deck to merge it with.'; d.busy = false; d.armed = false; return }
        const r = await post(`/api/field/${e.id}/merge`, { other: d.other, name: d.name })
        fieldSaid = `Merged as ${r.name}: seen ${r.mentions} times.`
      } else {
        const r = await post(`/api/field/${e.id}/forget`)
        fieldSaid = `Forgot ${r.name}.${r.unplaced ? ` ${matches(r.unplaced)} went back to To name.` : ''}`
      }
      doing = null
      await loadField()
      await onchanged()
    } catch (x: any) {
      d.err = String(x?.message ?? x); d.busy = false; d.armed = false
    }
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
              onclick={() => (tab = 'field')}>Your field</button>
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
            <p class="mmshowed"><span class="brewlabel">they showed</span>
              {cur.cards.length ? cur.cards.join(', ') : 'nothing Whetstone can read yet'}</p>
            <form class="mmform" onsubmit={nameIt}>
              <label class="brewlabel" for="mm-name">what deck was it?</label>
              <input id="mm-name" type="text" maxlength="80" list="mm-offers" autocomplete="off"
                     placeholder="e.g. Azorius Control" bind:value={draft} disabled={busy} />
              <datalist id="mm-offers">{#each offers as o (o)}<option value={o}></option>{/each}</datalist>
              <div class="mmacts">
                <button class="btn primary" type="submit" disabled={busy || !draft.trim()}
                  >{busy ? 'Saving…' : 'Name it'}</button>
                <button class="btn" type="button" disabled={busy} onclick={skip}>Skip</button>
                <button class="btn" type="button" disabled={busy} onclick={dontKnow}>Don't know</button>
              </div>
              <p class="mtgaquiet">Kept exactly as you type it. Later matches with the same
                cards get the name too. <b>Skip</b> asks again next time; <b>Don't know</b>
                never asks again, and the match still counts.</p>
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
        {#if fieldSaid}<p class="formmsg ok mtgamsg" role="status">{fieldSaid}</p>{/if}
        {#if !field.length}
          <p class="mtgahead">No decks in your field yet.</p>
          <p class="mtgaquiet">Name an opponent, or paste a deck you face into Brew, and it
            shows here.</p>
        {/if}
        {#each formats as f (f)}
          <p class="brewlabel mmfmt">{f}</p>
          <ul class="mmfield">
            {#each field.filter(e => e.format === f) as e (e.id)}
              <li>
                <div class="mmrow">
                  <span class="mmname">{e.name}</span>
                  <span class="mtgaquiet">{e.source === 'paste' ? 'pasted list' : 'named'}
                    · seen {e.mentions === 1 ? 'once' : `${e.mentions} times`}{e.matches ? ` · ${matches(e.matches)} on MTGA` : ''}</span>
                  <span class="mmrowacts">
                    <button class="archbtn" type="button" onclick={() => begin(e, 'rename')}>rename</button>
                    {#if others(e).length}<button class="archbtn" type="button" onclick={() => begin(e, 'merge')}>merge</button>{/if}
                    <button class="archbtn" type="button" onclick={() => begin(e, 'forget')}>forget</button>
                  </span>
                </div>
                {#if e.key_cards.length}<p class="mtgaquiet mmkeys">{e.key_cards.join(', ')}</p>{/if}
                {#if doing && doing.id === e.id}
                  <form class="mmedit" onsubmit={ev => act(e, ev)}>
                    {#if doing.kind === 'merge'}
                      <label class="brewlabel" for="mm-other">merge with</label>
                      <select id="mm-other" bind:value={doing.other}>
                        <option value={null}>choose a deck</option>
                        {#each others(e) as o (o.id)}<option value={o.id}>{o.name}</option>{/each}
                      </select>
                    {/if}
                    {#if doing.kind !== 'forget'}
                      <label class="brewlabel" for="mm-newname">{doing.kind === 'merge' ? 'keep the name' : 'new name'}</label>
                      <input id="mm-newname" type="text" maxlength="80" bind:value={doing.name} list="mm-keep" />
                      {#if doing.kind === 'merge' && doing.other !== null}
                        <datalist id="mm-keep"><option value={e.name}></option>{#each others(e).filter(o => o.id === doing?.other) as o (o.id)}<option value={o.name}></option>{/each}</datalist>
                      {/if}
                    {:else}
                      <p class="mtgaquiet">Forget {e.name}? Its MTGA matches go back to To name.
                        This can't be undone.</p>
                    {/if}
                    <div class="mmacts">
                      <button class="btn" class:danger={doing.kind !== 'rename'} class:armed={doing.armed}
                              type="submit" disabled={doing.busy || (doing.kind !== 'forget' && !doing.name.trim())}
                        >{doing.busy ? 'Saving…' : doing.armed ? (doing.kind === 'merge' ? 'Yes, merge them' : 'Yes, forget it')
                          : doing.kind === 'rename' ? 'Rename' : doing.kind === 'merge' ? 'Merge' : 'Forget'}</button>
                      <button class="btn" type="button" onclick={() => (doing = null)}>Cancel</button>
                    </div>
                    {#if doing.kind === 'merge'}<p class="mtgaquiet">Their sightings add up and their
                      key cards join; can't be undone.</p>{/if}
                    {#if doing.err}<p class="formmsg err mtgamsg">{doing.err}</p>{/if}
                  </form>
                {/if}
              </li>
            {/each}
          </ul>
        {/each}
      {/if}
    </div>
  </div>
</dialog>
