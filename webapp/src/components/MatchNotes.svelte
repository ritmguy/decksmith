<!--
  MatchNotes -- the Match log's notes for one deck (plans/game-memory.md B4,
  D35). A note is a sentence the AI proposed from a review, and the ENGINE's
  count of it: "held in 5 of 9 games". The sentence is the model's; every
  number here is the engine's, re-counted at each upload and nightly.

  Settled with Chris 2026-11-18 ("agree for now. I will drive it and make
  suggestions after"):
  - checked notes show, strongest first: held up, finding, hunch, then the
    ones that apply in too few games to say anything yet;
  - proposed, rejected, retired and dismissed are folded away under one line;
  - every note can be dismissed, which keeps it (set aside), never deletes it;
  - "show these games" filters the games list below, as the counts above do (D19).

  Plain words for the pod (pod-is-not-technical): no SQL on screen, no
  "standing", no model names.

  B5 (K3 a, Chris 2026-11-19): each note says whether Brew and Ask use it,
  or what it waits on -- the engine's sentence (`gamenotes.recalled`), so the
  page and the prompt can't disagree about which notes the AI sees.
-->
<script lang="ts">
  import type { ArenaNote, ArenaNoteStanding } from '../lib/types'

  let { notes, llm, busy, onshow, onopen, ondismiss, oncheck }: {
    notes: ArenaNote[]
    /** An AI is configured: "check again" can work. */
    llm: boolean
    /** The note an action is running on, if any. */
    busy: number | null
    onshow: (games: string[], text: string) => void
    /** Open the game whose review a note came from (`match:n`). */
    onopen: (key: string) => void
    ondismiss: (id: number) => void
    oncheck: (id: number) => void
  } = $props()

  const WORD: Record<ArenaNoteStanding, string> = {
    'held up': 'held up', finding: 'finding', hunch: 'hunch', waiting: 'too few games yet',
    broken: "count stopped working", proposed: 'waiting for the check',
    rejected: "didn't pass the check", retired: 'retired', dismissed: 'dismissed',
  }
  const RANK: Partial<Record<ArenaNoteStanding, number>> =
    { 'held up': 0, finding: 1, hunch: 2, waiting: 3, broken: 4 }

  const live = $derived(notes.filter(n => n.standing in RANK)
    .sort((a, b) => (RANK[a.standing]! - RANK[b.standing]!) || b.at.localeCompare(a.at)))
  const aside = $derived(notes.filter(n => !(n.standing in RANK)))

  const counted = (n: ArenaNote) => !!n.count && !n.count.error
  const plural = (k: number, one: string, many: string) => (k === 1 ? one : many)
  /** The deck's games too old to count this note: no combat or no board in them. */
  function older(n: ArenaNote): string {
    const k = n.count?.older ?? 0
    if (!k || n.count?.error) return ''
    const what = (n.count?.needs ?? 1) >= 3 ? 'the board' : 'combat'
    return `${k} older ${k === 1 ? 'game has' : 'games have'} no record of ${what}, so ${k === 1 ? "it isn't" : "they aren't"} counted.`
  }
  const keys = (n: ArenaNote) => (n.count?.applies_in ?? []).map(k => k.replace(/\/(\d+)$/, ':$1'))
</script>

<!-- "held in 5 of 9 games", or for a turn note "held on 12 of 86 turns, in 13 games". -->
{#snippet tally(n: ArenaNote)}
  {@const c = n.count!}
  {#if c.unit === 'turn'}held on <span class="num">{c.held}</span> of <span class="num">{c.units}</span>
    {plural(c.units, 'turn', 'turns')}, in <span class="num">{c.games}</span> {plural(c.games, 'game', 'games')}
  {:else}held in <span class="num">{c.held}</span> of <span class="num">{c.units}</span>
    {plural(c.units, 'game', 'games')}{/if}
{/snippet}

{#snippet row(n: ArenaNote, set: boolean)}
  <li class="mlnote" data-st={n.standing}>
    <p class="mlnoteclaim">{n.claim}</p>
    <p class="mlnotemeta">
      <span class="mlnotest">{WORD[n.standing]}</span>
      {#if counted(n)}<span class="mlnotecount">{@render tally(n)}</span>{/if}
    </p>
    <p class="mlnotewhy">{n.why}{#if older(n)}{' '}{older(n)}{/if}
      {#if set && n.verdict && n.status !== 'proposed'}
        <br /><span class="mlquiet">The check said: {n.verdict}</span>
      {/if}</p>
    <p class="mlnoteuse" class:on={n.recalled}>{n.recall}</p>
    <p class="mlnoteacts">
      {#if n.from}
        <button class="btn sm" type="button" onclick={() => onopen(`${n.from!.match_id}:${n.from!.n}`)}>the game it came from</button>
      {/if}
      {#if !set && keys(n).length}
        <button class="btn sm" type="button" onclick={() => onshow(keys(n), `this note applies in`)}>show these games</button>
      {/if}
      {#if n.status === 'proposed' && llm}
        <button class="btn sm" type="button" disabled={busy === n.id} onclick={() => oncheck(n.id)}>
          {busy === n.id ? 'checking…' : 'check again'}</button>
      {/if}
      {#if n.status !== 'dismissed'}
        <button class="btn sm" type="button" disabled={busy === n.id} onclick={() => ondismiss(n.id)}
                title="Set it aside. It's kept, not deleted.">dismiss</button>
      {/if}
    </p>
  </li>
{/snippet}

{#if live.length}
  <ol class="mlnotes">
    {#each live as n (n.id)}{@render row(n, false)}{/each}
  </ol>
{:else}
  <p class="yfwhat">No notes for this deck yet. {#if llm}When you review a game, the AI suggests
    up to two from its “What to try”, and a second AI checks each one before Whetstone counts
    it.{/if}</p>
{/if}
{#if aside.length}
  <details class="mlnoteaside">
    <summary class="btn sm">Set aside <span class="num">{aside.length}</span></summary>
    <p class="mlquiet mlasidewhy">{aside.length === 1 ? 'A note' : 'Notes'} waiting for the check, or
      rejected, retired or dismissed. Kept, never deleted.</p>
    <ol class="mlnotes">
      {#each aside as n (n.id)}{@render row(n, true)}{/each}
    </ol>
  </details>
{/if}
