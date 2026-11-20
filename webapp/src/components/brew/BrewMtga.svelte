<!--
  BrewMtga -- "Add your MTGA log". Since brew-merge M7 (2026-11-05) the body
  of Sideboard's "Your field" section, Historic tab; before that at the top of
  the Brew page (plans/brew-import.md D59; moved up from the foot 2026-11-04).

  Not a page of its own. Chris, 2026-10-16: "I'm not sold on this being a new
  page that needs to surface." The log's readers are Brew, Ask and the deck
  page, so the only thing that needs a place on screen is the upload, plus the
  two small jobs an upload leaves behind: decks MTGA played that are not in
  Decks (D51: offered, never assumed) and opponents no list could place (D56:
  named once). It is one line and a button until it is used.

  The file is read HERE and its text sent as JSON (no multipart, so no new
  dependency); the server keeps the matches and throws the file away (D50).
  No AI turn: adding a log costs nothing.

  UI revamp U6 (2026-11-05): what an upload brings in, the opponents to name
  and the member's field moved into a dialog (MtgaModal). Chris: "All that
  info is not going to work on the brew page above the actual body/form".
  The page keeps the MTGA line, the button with its ⌘⇧G hint, and an "N to
  name" link; after an upload, one sentence and "See what came in". The
  dialog never opens by itself. The explanation for a first-timer is behind
  an ⓘ (R3).

  brew-merge M7 (2026-11-05): the upload moved to the Sideboard page, as the
  body of its "Your field" section on the Historic tab; Brew's start page no
  longer carries it. So there is no "MTGA" heading or ⓘ here (the section's
  own head says what it is): the `lead` snippet -- the section's record line
  -- comes first in the row, then the button and "N to name", as mockup v2
  section 6 draws it. The path and the ⌘⇧G hint keep their own line under the
  row, and `onchanged` tells the page to read its record again after an
  upload, a name or a tidy. The old placement, with its own heading (the
  `head` prop), went in Stage B once nothing asked for it.

  plans/game-memory.md D3 (2026-11-16): the upload moved again, to the Match
  log page, with each game kept turn by turn. Sideboard's "Your field" keeps
  its table and links there. And an upload's warnings now show HERE, under
  the result line, not only inside the dialog: on 2026-11-15 Chris's new
  MacBook had Detailed Logs off, the server said so, and the sentence sat in
  "See what came in", unread, while the page said only "No new matches."

  plans/opponents.md D3, D10 (2026-11-19): "rename or merge" and "N to name"
  became ONE filled teal button, "Opponents" ("· N to name" while there are
  any): Chris couldn't find what he had named behind a link that sounded like
  an edit. Teal is the field heads' colour, so the button and the Opponents
  section read as one thing. With nothing to name it opens the list -- the
  page's own section when the page has one (`onopponents`), else the
  dialog's Opponents tab.

  Props
    lead         placed first in the button's row
    onchanged    an upload landed, or the dialog named or tidied something
    onopponents  the page shows Opponents itself: go there instead
-->
<script lang="ts">
  import { get, post } from '../../lib/api'
  import MtgaModal from './MtgaModal.svelte'
  import type { Snippet } from 'svelte'
  import type { MtgaStatus, MtgaUpload } from '../../lib/types'

  let { lead, onchanged, onopponents }: {
    lead?: Snippet
    onchanged?: () => void
    onopponents?: () => void
  } = $props()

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

  async function refresh() {
    // A status that does not load costs the line under the heading, never
    // the button: adding a log is what fixes most reasons it would fail.
    try { status = await get('/api/mtga') } catch { status = null }
  }
  // After something changed, not on the first read: the page loads its own.
  async function changed() {
    await refresh()
    onchanged?.()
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
      await changed()
    } catch (err: any) {
      error = String(err?.message ?? err)
    } finally {
      busy = false
      // Choosing the same file again is a new choice, and must fire `change`.
      if (picker) picker.value = ''
    }
  }

  // The dialog (U6): opened by a press, never by itself.
  let modal = $state<null | 'in' | 'name' | 'field'>(null)
  /** Open the dialog from the page: the Match log's Opponents card opens its
   *  Opponents tab (2026-11-20, layout A). */
  export function show(tab: 'in' | 'name' | 'field') { modal = tab }
  const toName = $derived(status?.to_name ?? status?.unplaced.length ?? 0)
  // `plural` adds an s, and "matchs" is not a word.
  const matches = (n: number) => `${n} ${n === 1 ? 'match' : 'matches'}`
</script>

<!-- The body of Sideboard's "Your field" (M7). The record, the button and
     "N to name" share one row; "rename or merge" is the dialog's Your field
     tab, the one way left to put two spellings of a deck right without a
     Brew turn now that the Brew page's "your field" link is gone. -->
<div class="mtga mtgabare">
  <div class="mtgarow">
    {@render lead?.()}
    <input class="mtgafile" type="file" multiple accept=".log,text/plain"
           bind:this={picker} onchange={add} disabled={busy} id="mtga-files"
           aria-describedby="mtga-where" />
    <button class="btn" class:primary={!status?.last} type="button" disabled={busy}
            onclick={choose}>{busy ? 'Reading your log…' : 'Add your MTGA log'}</button>
    {#if status?.last || toName}
      <button class="btn oppbtn" type="button"
              onclick={() => (toName ? (modal = 'name') : onopponents ? onopponents() : (modal = 'field'))}
        >Opponents{#if toName}<span class="oppto">{` · ${toName} to name`}</span>{/if}</button>
    {/if}
  </div>
  <p class="mtgawhere mtgawhereline" id="mtga-where" aria-live="polite">
    {#if copied}The folder is copied. In the window, press <b>⌘⇧G</b>, then <b>⌘V</b>
      and <b>Return</b>, and pick Player.log and Player-prev.log.
    {:else if MAC}Player.log and Player-prev.log, in
      <span class="mtgapath">{WHERE}</span>. Finder hides that folder: in the window,
      press <b>⌘⇧G</b> and paste it. The button copies it for you.
    {:else}Player.log and Player-prev.log, on a Mac in
      <span class="mtgapath">{WHERE}</span>{/if}</p>
  {#if error}
    <p class="formmsg err mtgamsg">That log didn't go in: {error}</p>
  {/if}
  {#if result}
    <p class="mtgaline" role="status">
      <span class="mtgahead">{#if result.added}Added {matches(result.added)}: you won
        {result.record.won}.{:else if result.recorded}No new matches, and
        {result.recorded === 1 ? 'one game' : `${result.recorded} games`} can now be read turn
        by turn.{:else}No new matches.{/if}</span>
      <button class="btn" type="button" onclick={() => (modal = 'in')}>See what came in</button>
    </p>
    {#each result.warnings as w}<p class="formmsg mtgamsg">{w}</p>{/each}
  {/if}
</div>

{#if modal}
  <MtgaModal {result} {status} start={modal} onClose={() => (modal = null)} onchanged={changed} />
{/if}
