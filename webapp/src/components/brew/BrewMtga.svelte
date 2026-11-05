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

  UI revamp U6 (2026-11-05): what an upload brings in, the opponents to name
  and the member's field moved into a dialog (MtgaModal). Chris: "All that
  info is not going to work on the brew page above the actual body/form".
  The page keeps the MTGA line, the button with its ⌘⇧G hint, and an "N to
  name" link; after an upload, one sentence and "See what came in". The
  dialog never opens by itself. The explanation for a first-timer is behind
  an ⓘ (R3).
-->
<script lang="ts">
  import { get, post } from '../../lib/api'
  import { day, plural } from '../../lib/util'
  import Info from '../Info.svelte'
  import MtgaModal from './MtgaModal.svelte'
  import type { MtgaStatus, MtgaUpload } from '../../lib/types'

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
      await refresh()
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
  let why = $state(false)
  const toName = $derived(status?.to_name ?? status?.unplaced.length ?? 0)
  // `plural` adds an s, and "matchs" is not a word.
  const matches = (n: number) => `${n} ${n === 1 ? 'match' : 'matches'}`
</script>

<section class="mtga" aria-labelledby="mtga-head">
  <div class="layerhead kind-field">
    <h2 id="mtga-head">MTGA</h2><Info bind:open={why} controls="mtga-why" /><span class="line"></span>
    {#if status?.last}
      <span class="n">last added {day(status.last.at)} · {matches(status.matches)}
        · you won {status.record.won}</span>
    {/if}
  </div>
  <!-- What the log is for, and the one setting it needs: an explanation,
       so behind the ⓘ (R3), where it used to sit above the button. -->
  <div class="infonote" id="mtga-why" hidden={!why}>
    <p>Add your MTGA logs after you play, and Brew and your deck pages learn what you
      faced and how your decks did. Turn on <b>Detailed Logs</b> in MTGA first: Options,
      then Account. Adding a log costs nothing: no AI is called.</p></div>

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

  {#if result || toName || status?.last}
    <p class="mtgaline" role="status">
      {#if result}
        <span class="mtgahead">{#if result.added}Added {matches(result.added)}: you won
          {result.record.won}.{:else}No new matches.{/if}</span>
        <button class="btn" type="button" onclick={() => (modal = 'in')}>See what came in</button>
      {/if}
      {#if toName}
        <button class="archbtn" type="button" onclick={() => (modal = 'name')}
          >{toName} to name</button>
      {/if}
      {#if status?.last && !result}
        <button class="archbtn" type="button" onclick={() => (modal = 'field')}>your field</button>
      {/if}
    </p>
  {/if}
</section>

{#if modal}
  <MtgaModal {result} {status} start={modal} onClose={() => (modal = null)} onchanged={refresh} />
{/if}
