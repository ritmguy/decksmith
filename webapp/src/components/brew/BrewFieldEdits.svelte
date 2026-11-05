<!--
  BrewFieldEdits -- a tidy-up of the member's field that a Brew turn PROPOSED
  (UI revamp U6, 2026-11-05): rename a deck, merge two spellings of one deck,
  or forget one. Brew never edits the field itself; this button is the yes,
  and the press goes to the same `/api/field` the MTGA dialog's Your field tab
  uses.

  Merge and forget cannot be taken back, so each asks once -- the press arms
  it and a second press within a few seconds does it, the way deleting a deck
  and taking a card's last copy out already work. A rename is one press.

  A proposal the field no longer matches (`stale`: pressed already, or tidied
  by hand since) says so instead of offering a button that can only fail.
-->
<script lang="ts">
  import { post } from '../../lib/api'
  import type { FieldEdit } from '../../lib/types'

  let { edits }: { edits: FieldEdit[] } = $props()

  type St = 'busy' | 'armed' | { done: string } | { error: string }
  let st = $state<Record<number, St>>({})
  let timer: ReturnType<typeof setTimeout>

  const VERB: Record<FieldEdit['action'], string> = {
    rename: 'Rename it', merge: 'Merge them', forget: 'Forget it',
  }
  const CONFIRM: Record<FieldEdit['action'], string> = {
    rename: 'Rename it', merge: 'Yes, merge them', forget: 'Yes, forget it',
  }

  async function press(i: number, e: FieldEdit) {
    if (e.action !== 'rename' && st[i] !== 'armed') {
      st[i] = 'armed'
      clearTimeout(timer)
      timer = setTimeout(() => { if (st[i] === 'armed') delete st[i] }, 4000)
      return
    }
    st[i] = 'busy'
    try {
      const [id, other] = e.ids
      if (e.action === 'rename') {
        const r = await post(`/api/field/${id}/rename`, { name: e.name })
        st[i] = { done: `Renamed to ${r.name}${r.matches ? `, with ${r.matches} MTGA ${r.matches === 1 ? 'match' : 'matches'}` : ''}.` }
      } else if (e.action === 'merge') {
        const r = await post(`/api/field/${id}/merge`, { other, name: e.name })
        st[i] = { done: `Merged as ${r.name}: seen ${r.mentions} times.` }
      } else {
        const r = await post(`/api/field/${id}/forget`)
        st[i] = { done: `Forgotten.${r.unplaced ? ` ${r.unplaced} MTGA ${r.unplaced === 1 ? 'match goes' : 'matches go'} back to be named.` : ''}` }
      }
    } catch (err: any) {
      st[i] = { error: String(err?.message ?? err) }
    }
  }
  const isDone = (s: St | undefined): s is { done: string } => !!s && typeof s === 'object' && 'done' in s
  const isErr = (s: St | undefined): s is { error: string } => !!s && typeof s === 'object' && 'error' in s
</script>

<div class="brewedits">
  {#each edits as e, i (i)}
    {@const s = st[i]}
    <p class="brewedit-line">
      <span class="brewlabel">proposed</span>
      <span class="brewedit-what">{e.text}</span>
      {#if isDone(s)}
        <span class="brewedit-done">{s.done}</span>
      {:else if e.stale}
        <span class="brewquiet">Already done, or your field has changed since.</span>
      {:else}
        <button class="btn" class:danger={e.action !== 'rename'} class:armed={s === 'armed'}
                type="button" disabled={s === 'busy'}
                onclick={() => press(i, e)}>{s === 'busy' ? 'Saving…'
                  : s === 'armed' ? CONFIRM[e.action] : VERB[e.action]}</button>
      {/if}
      {#if isErr(s)}<span class="formmsg err">{s.error}</span>{/if}
    </p>
  {/each}
</div>
