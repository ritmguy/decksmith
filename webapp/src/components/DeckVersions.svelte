<!--
  DeckVersions -- a deck's saved versions, opened from the small `versions`
  button on the deck page's meta line (plans/brew.md D25; a word link until
  2026-11-20).

  Decks had no history: an edit overwrote the list. Now a version is saved
  when a list is replaced (a re-import), at each Brew checkpoint, and by hand
  here -- not on every single-card edit, which would bury the three that
  matter under forty that do not. Each one can be compared with the deck as
  it is now (D26), which is the question a version exists to answer.

  Kept small on purpose: the deck page is the pod's primary face, and this is
  a drawer under one line of it, not a new tab.

  Props
    deckId   the deck
    stamp    bumps whenever the page's bundle changes (an edit, a paste), so
             a version the server saved on a replace appears without a reload
    onClose  the parent hides it
-->
<script lang="ts">
  import { deckVersions, saveVersion } from '../lib/api'
  import { link } from '../lib/router.svelte'
  import { when } from '../lib/util'
  import type { DeckVersion } from '../lib/types'

  let { deckId, stamp = 0, onClose }: { deckId: number; stamp?: number; onClose: () => void } = $props()

  let list = $state<DeckVersion[] | null>(null)
  let error = $state('')
  let label = $state('')
  let saving = $state(false)

  async function load() {
    error = ''
    try { list = (await deckVersions(deckId)).versions }
    catch (e: any) { error = String(e.message ?? e); list = list ?? [] }
  }
  $effect(() => { void deckId; void stamp; load() })

  async function save(e: SubmitEvent) {
    e.preventDefault()
    if (saving) return
    saving = true
    error = ''
    try {
      const v = await saveVersion(deckId, label.trim() || undefined)
      list = [v, ...(list ?? []).filter(x => x.id !== v.id)]
      label = ''
    } catch (err: any) {
      error = String(err.message ?? err)
    } finally {
      saving = false
    }
  }

  // Why a version exists, as a player would say it.
  const WHY: Record<DeckVersion['reason'], string> = {
    replace: 'before the list was replaced',
    checkpoint: 'Brew checkpoint',
    manual: 'saved by hand',
    // D31: what Brew started from, kept so drift has something to read against.
    start: 'what the brew started from',
    // brew-apply D41: the brew's list as Apply sent it, its new base. The
    // original keeps what Apply overwrote as a labelled `replace`.
    applied: 'the list Apply sent',
  }
</script>

<div class="archpick versions">
  <div class="verhead">
    <p class="archwhy">Saved versions of this deck. One is kept whenever the list
      is replaced (a brew applied to it included), at each Brew checkpoint, and
      whenever you save one here.</p>
    <button class="btn sm" type="button" onclick={onClose}>close</button>
  </div>
  <form class="archrow" onsubmit={save}>
    <input class="verlabel" bind:value={label} disabled={saving} maxlength="80"
           placeholder="a label, if you want one" aria-label="Version label" />
    <button class="btn" type="submit" disabled={saving}
      >{saving ? 'Saving…' : 'Save this version'}</button>
  </form>
  {#if error}<p class="formmsg err verr">{error}</p>{/if}
  {#if list === null}
    <p class="note">Reading the versions…</p>
  {:else if !list.length}
    <p class="note">No versions yet.</p>
  {:else}
    <ul class="verlist">
      {#each list as v (v.id)}
        <li>
          <span class="verwhen">{when(v.at)}</span>
          <span class="verwhy">{v.label ?? WHY[v.reason]}</span>
          {#if v.label}<span class="verreason">{WHY[v.reason]}</span>{/if}
          <span class="vercards">{v.cards} cards</span>
          <a class="archbtn" href="/compare?a=version:{v.id}&b=deck:{deckId}" use:link
            >compare with now</a>
        </li>
      {/each}
    </ul>
  {/if}
</div>
