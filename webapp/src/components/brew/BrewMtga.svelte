<!--
  BrewMtga -- "Add your MTGA log", at the top of the Brew page
  (plans/brew-import.md D59; moved up from the foot 2026-11-04, see BrewHome).

  Not a page of its own. Chris, 2026-10-16: "I'm not sold on this being a new
  page that needs to surface." The log's readers are Brew, Ask and the deck
  page, so the only thing that needs a place on screen is the upload, plus the
  two small jobs an upload leaves behind: decks MTGA played that are not in
  Decks (D51: offered, never assumed) and opponents no list could place (D56:
  named once). It is one line and a button until it is used.

  The file is read HERE and its text sent as JSON (no multipart, so no new
  dependency); the server keeps the matches and throws the file away (D50).
  No AI turn: adding a log costs nothing.
-->
<script lang="ts">
  import { get, post } from '../../lib/api'
  import { link } from '../../lib/router.svelte'
  import { day, plural, titleCase } from '../../lib/util'
  import { wildcardParts } from '../../lib/brew'
  import type { MtgaInventory, MtgaNamed, MtgaStatus, MtgaUnplaced, MtgaUpload } from '../../lib/types'

  // Where a Mac keeps them. A Mac file window's ⌘⇧G ("Go to Folder") takes
  // this as typed.
  const WHERE = '~/Library/Logs/Wizards Of The Coast/MTGA/'
  const MAC = typeof navigator !== 'undefined'
    && (/Mac/.test(navigator.platform) || /Macintosh/.test(navigator.userAgent))

  // Finder hides ~/Library, so the folder can't be clicked to. Chris, the
  // first time he looked (2026-11-05): "The path was correct. Finder was
  // hiding them." A page can't open the file window in a folder: <input
  // type=file> has no start folder, and showOpenFilePicker's `startIn` takes
  // only Desktop, Documents and the like, and needs HTTPS. The tailnet's
  // http://100.x address isn't HTTPS, and neither is navigator.clipboard. So
  // the press copies the path the old way, inside the click (execCommand
  // works over plain http), and the line under the button says how to paste
  // it: ⌘⇧G, ⌘V, Return.
  let copied = $state(false)
  function copyPath(text: string): boolean {
    try {
      const t = document.createElement('textarea')
      t.value = text
      t.setAttribute('readonly', '')
      t.style.position = 'fixed'
      t.style.opacity = '0'
      document.body.appendChild(t)
      t.select()
      const ok = document.execCommand('copy')
      t.remove()
      return ok
    } catch { return false }
  }
  function choose() {
    if (MAC) copied = copyPath(WHERE)
    picker?.click()
  }

  let status = $state<MtgaStatus | null>(null)
  let busy = $state(false)
  let error = $state('')
  let result = $state<MtgaUpload | null>(null)
  let picker = $state<HTMLInputElement>()
  let naming = $state(false)

  async function refresh() {
    // A status that does not load costs the line under the heading, never
    // the button: adding a log is what fixes most reasons it would fail.
    try { status = await get('/api/mtga') } catch { status = null }
  }
  $effect(() => { refresh() })

  async function add(e: Event) {
    const files = [...((e.currentTarget as HTMLInputElement).files ?? [])]
    if (!files.length) return
    busy = true
    error = ''
    result = null
    try {
      const body = { files: await Promise.all(
        files.map(async f => ({ name: f.name, text: await f.text() }))) }
      result = await post('/api/mtga/log', body)
      naming = true
      await refresh()
    } catch (err: any) {
      error = String(err?.message ?? err)
    } finally {
      busy = false
      // Choosing the same file again is a new choice, and must fire `change`.
      if (picker) picker.value = ''
    }
  }

  // D51: one press per deck, and the press is the yes. Through the same
  // `/api/import` every pasted deck takes, so a card that does not read is
  // reported the way a typo is.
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

  // D56: an opponent no list placed is named once; the server then places
  // later matches whose cards fit the name.
  type Named = MtgaNamed | 'busy' | { error: string }
  let drafts = $state<Record<number, string>>({})
  let named = $state<Record<number, Named>>({})
  async function nameIt(u: MtgaUnplaced, e: SubmitEvent) {
    e.preventDefault()
    const name = (drafts[u.field_id] ?? '').trim()
    if (!name) return
    named[u.field_id] = 'busy'
    try {
      named[u.field_id] = await post(`/api/mtga/opponent/${u.field_id}`, { name })
    } catch (err: any) {
      named[u.field_id] = { error: String(err?.message ?? err) }
    }
  }

  // The refreshed status holds every opponent still unnamed, this upload's
  // included; the upload's own list is the fallback when the status failed.
  const unplaced = $derived(status?.unplaced ?? result?.unplaced ?? [])
  const inventory = $derived<MtgaInventory | null>(result?.inventory ?? status?.inventory ?? null)
  const hand = $derived(inventory ? wildcardParts({ ...inventory, unknown: 0 }) : [])
  const isDone = (n: Named | undefined): n is MtgaNamed => !!n && typeof n === 'object' && 'placed' in n
  const isErr = (x: unknown): x is { error: string } => !!x && typeof x === 'object' && 'error' in x
  const SHOWN = 8
  // "Unplaced" is the engine's name for an opponent no list placed (D56); as
  // "vs Unplaced" it read like a deck called that.
  const vs = (o: string) => (o === 'Unplaced' ? 'a deck not named yet' : o)
  // `plural` adds an s, and "matchs" is not a word.
  const matches = (n: number) => `${n} ${n === 1 ? 'match' : 'matches'}`
</script>

<section class="mtga" aria-labelledby="mtga-head">
  <div class="layerhead">
    <h2 id="mtga-head">MTGA</h2><span class="line"></span>
    {#if status?.last}
      <span class="n">last added {day(status.last.at)} · {matches(status.matches)}
        · you won {status.record.won}</span>
    {/if}
  </div>

  {#if !status?.last && !result}
    <p class="mtgawhy">Add your MTGA logs after you play, and Brew and your deck pages
      learn what you faced and how your decks did. Turn on <b>Detailed Logs</b> in
      MTGA first: Options, then Account.</p>
  {/if}

  <div class="mtgarow">
    <input class="mtgafile" type="file" multiple accept=".log,text/plain"
           bind:this={picker} onchange={add} disabled={busy} id="mtga-files"
           aria-describedby="mtga-where" />
    <button class="btn" class:primary={!status?.last} type="button" disabled={busy}
            onclick={choose}>{busy ? 'Reading your log…' : 'Add your MTGA log'}</button>
    <span class="mtgawhere" id="mtga-where" aria-live="polite">
      {#if copied}The folder is copied. In the window, press <b>⌘⇧G</b>, then <b>⌘V</b>
        and <b>Return</b>, and pick Player.log and Player-prev.log.
      {:else if MAC}Player.log and Player-prev.log, in
        <span class="mtgapath">{WHERE}</span>. Finder hides that folder: in the window,
        press <b>⌘⇧G</b> and paste it. The button copies it for you.
      {:else}Player.log and Player-prev.log, on a Mac in
        <span class="mtgapath">{WHERE}</span>{/if}</span>
  </div>

  {#if error}
    <p class="formmsg err mtgamsg">That log didn't go in: {error}</p>
  {/if}

  {#if result}
    <div class="archpick mtgaresult" role="status">
      <p class="mtgahead">
        {#if result.added}
          Added {matches(result.added)}: you won {result.record.won},
          lost {result.record.lost}{#if result.record.unknown}, {result.record.unknown} unknown{/if}.
        {:else}
          No new matches.
        {/if}
        {#if result.already}<span class="mtgaquiet">{matches(result.already)} already here.</span>{/if}
      </p>
      {#if result.unfinished}
        <p class="mtgaquiet">{result.unfinished === 1 ? 'One match was' : `${result.unfinished} matches were`}
          still going when the log ended. It comes in with your next log.</p>
      {/if}
      {#each result.warnings as w}<p class="formmsg mtgamsg">{w}</p>{/each}
      {#if result.account_changed}
        <p class="formmsg mtgamsg">This log is from a different MTGA account than the ones
          you added before.</p>
      {/if}

      {#if result.matches.length}
        <ul class="mtgalist">
          {#each result.matches.slice(0, SHOWN) as m (m.match_id)}
            <li>
              <span class="mtgawhen">{day(m.played_at)}{m.bo === 3 ? ' · Bo3' : ''}</span>
              <span class="mtgadeck">
                {#if m.deck}
                  <a href="/deck/{m.deck.deck_id}" use:link>{titleCase(m.deck.name)}</a>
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
        {#if result.matches.length > SHOWN}
          <p class="mtgaquiet">and {result.matches.length - SHOWN} more.</p>
        {/if}
      {/if}

      {#if hand.length}
        <p class="mtgahand"><span class="brewlabel">wildcards on hand</span>
          {#each hand as p (p.letter)}<span class="brewwc" title={p.word}
            aria-label={`${p.n} ${p.word}`}>{p.n.toLocaleString()}{p.letter}</span>{/each}
          <span class="mtgaquiet">{day(inventory?.at)}</span></p>
      {/if}
      {#if result.unread}
        <p class="mtgaquiet">{plural(result.unread, 'card')} MTGA named that Whetstone can't
          read yet. They fill in on their own when the card data next updates.</p>
      {/if}

      {#if result.bring_in.length}
        <div class="mtgasub">
          <p class="brewlabel">on MTGA, not in your decks</p>
          <ul class="mtgalist">
            {#each result.bring_in as b (b.arena_id)}
              {@const s = brought[b.arena_id]}
              <li>
                <span class="mtgadeck">{b.name}
                  <span class="mtgaquiet">{b.main} main{b.closest ? ` · closest: ${titleCase(b.closest.name)}, ${b.closest.common} in common` : ''}</span></span>
                {#if s && s !== 'busy' && !isErr(s)}
                  <a class="archbtn" href="/deck/{s.deck_id}" use:link>open {titleCase(s.name)}</a>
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
    </div>
  {/if}

  {#if unplaced.length}
    <div class="mtgasub">
      {#if !naming}
        <p class="mtgaquiet">{unplaced.length === 1 ? 'One opponent' : `${unplaced.length} opponents`}
          no list could place.
          <button class="archbtn" type="button" onclick={() => (naming = true)}>name them</button></p>
      {:else}
        <p class="brewlabel">opponents no list could place</p>
        <p class="mtgaquiet">Say what deck it was, once. Later matches with the same cards
          get the name too.</p>
        <ul class="mtgalist">
          {#each unplaced as u (u.field_id)}
            {@const n = named[u.field_id]}
            <li class="mtganame">
              <span class="mtgawhen">{day(u.played_at)}</span>
              <span class="mtgacards">{u.cards.join(', ')}</span>
              {#if isDone(n)}
                <span class="mtgaquiet">named {n.name}{n.placed ? `, and ${n.placed} more ${n.placed === 1 ? 'match' : 'matches'} with it` : ''}</span>
              {:else}
                <form class="mtganameform" onsubmit={e => nameIt(u, e)}>
                  <input type="text" maxlength="60" placeholder="e.g. Goblins"
                         aria-label={`What deck was it? They showed ${u.cards.slice(0, 3).join(', ')}`}
                         bind:value={drafts[u.field_id]} disabled={n === 'busy'} />
                  <button class="btn" type="submit"
                          disabled={n === 'busy' || !(drafts[u.field_id] ?? '').trim()}
                    >{n === 'busy' ? 'Saving…' : 'Name it'}</button>
                </form>
                {#if isErr(n)}<span class="formmsg err mtgamsg">{n.error}</span>{/if}
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
    </div>
  {/if}
</section>
