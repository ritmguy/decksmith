<!--
  Opponents -- the decks you faced on MTGA, each with its record and its
  builds (plans/opponents.md O1, O3). The Match log's section between Notes
  and Your games (D1, D9), and the MTGA dialog's "Opponents" tab (D12): one
  list in both places, so they can't disagree.

  Chris, 2026-11-19: "I don't have any way to know what I have named. There's
  no display of named decks, that I can readily see." The names lived behind a
  link called "rename or merge", on the dialog's third tab, and on another page.

  A row opens to the cards that deck showed, its builds, and what can be done
  to it. A BUILD is one list of a deck that comes in several (Chris met a
  Heliod Weenie White and a Thune one, "just like weenie white but spicier"):
  - "make it a build of…" puts every build of this name under another name;
  - "make it its own deck" takes one build back out -- the exact undo, since
    a build keeps its old name as its label (D6);
  - a build with no name of its own is shown by the cards only it has (D4).
  Rename and forget act on the whole name. Merge (two spellings of one deck)
  and forget can't be undone, so the first press arms and the second does it.

  Counts only, never a rate: one or two matches against a deck is not a
  matchup number, and the lead line says so. Plain words for the pod: no ids,
  no "build_of". iPhone (D8): rows stack into two lines with their labels.

  Props
    refresh    bump to read the list again (the page's upload or naming)
    onchanged  something here was renamed, moved or forgotten
    compact    the dialog's tab: no record line above the list
-->
<script lang="ts">
  import { get, post } from '../lib/api'
  import { day } from '../lib/util'
  import type { MtgaOpponents, OpponentBuild, OpponentDeck, OpponentsFormat, OpponentTally,
                ShownCard } from '../lib/types'

  let { refresh = 0, onchanged, compact = false, limit = 0, face = false }: {
    refresh?: number
    onchanged?: () => void | Promise<void>
    compact?: boolean
    /** Show the most-faced `limit` decks, then "show all" (0: all of them). */
    limit?: number
    /** A card's face (layout A): the record line and the top decks, no actions. */
    face?: boolean
  } = $props()
  let all = $state(false)
  const cap = (n: number) => (limit && !all ? Math.min(limit, n) : n)

  let data = $state<MtgaOpponents | null>(null)
  let failed = $state(false)
  async function load() {
    try { data = await get('/api/mtga/opponents'); failed = false } catch { failed = true }
  }
  $effect(() => { void refresh; load() })

  let open = $state<string | null>(null)
  const keyOf = (f: OpponentsFormat, d: OpponentDeck) => `${f.format}:${d.name.toLowerCase()}`
  const toggle = (k: string) => { open = open === k ? null : k; doing = null }

  const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`
  /** "won 1, lost 2"; one match reads "won" or "lost". */
  function result(t: OpponentTally): { w: string; l: string } {
    const many = t.faced > 1
    return { w: t.won ? (many ? `won ${t.won}` : 'won') : '',
             l: t.lost ? (many ? `lost ${t.lost}` : 'lost') : '' }
  }
  const SHOW = 10
  function cardsText(cs: ShownCard[]): string {
    const names = cs.map(c => c.name)
    return names.length > SHOW
      ? `${names.slice(0, SHOW).join(', ')}, and ${names.length - SHOW} more`
      : names.join(', ')
  }
  /** A build's name: its label, else the cards only it has shown (D4). */
  const buildName = (b: OpponentBuild) =>
    b.label ?? (b.own.length ? `${b.own.join(', ')}…` : 'a build with no cards of its own')

  // ---------------------------------------------------------------- actions
  type Kind = 'rename' | 'merge' | 'buildof' | 'forget' | 'label' | 'own'
  type Doing = { kind: Kind; id: number; name: string; other: number | null
                 armed: boolean; busy: boolean; err: string }
  let doing = $state<Doing | null>(null)
  let said = $state('')
  function begin(kind: Kind, id: number, name = '') {
    said = ''
    doing = { kind, id, name, other: null, armed: false, busy: false, err: '' }
  }
  const mergeable = (f: OpponentsFormat, d: OpponentDeck) =>
    f.decks.filter(x => x !== d && x.by === 'you' && x.builds.length === 1)
  const homes = (f: OpponentsFormat, d: OpponentDeck) =>
    f.decks.filter(x => x !== d && x.by === 'you')

  async function act(ev?: SubmitEvent) {
    ev?.preventDefault()
    const d = doing
    if (!d || d.busy) return
    if ((d.kind === 'merge' || d.kind === 'forget') && !d.armed) { d.armed = true; return }
    d.busy = true; d.err = ''
    try {
      if (d.kind === 'rename') {
        const r = await post(`/api/field/${d.id}/rename`, { name: d.name })
        said = `Renamed to ${r.name}.`
      } else if (d.kind === 'merge') {
        if (d.other === null) { d.err = 'Pick the deck it is the same as.'; d.busy = false; d.armed = false; return }
        const r = await post(`/api/field/${d.id}/merge`, { other: d.other, name: d.name })
        said = `Merged as ${r.name}.`
      } else if (d.kind === 'buildof') {
        if (!d.name) { d.err = 'Pick the deck it is a build of.'; d.busy = false; return }
        const r = await post(`/api/field/${d.id}/build-of`, { name: d.name })
        said = `Now a build of ${r.name}, which has ${r.builds} builds.`
        open = `${data?.formats.find(f => f.decks.some(x => x.ids.includes(d.id)))?.format}:${r.name.toLowerCase()}`
      } else if (d.kind === 'own') {
        const r = await post(`/api/field/${d.id}/own-deck`, { name: d.name })
        said = `${r.name} is a deck of its own.`
      } else if (d.kind === 'label') {
        const r = await post(`/api/field/${d.id}/label`, { label: d.name })
        said = r.build ? `The build is called “${r.build}”.` : 'The build has no name now: its cards stand in.'
      } else {
        const r = await post(`/api/field/${d.id}/forget`)
        said = `Forgot ${r.name}.${r.unplaced ? ` ${plural(r.unplaced, 'match', 'matches')} went back to “to name”.` : ''}`
      }
      doing = null
      await load()
      await onchanged?.()
    } catch (x: any) {
      d.err = String(x?.message ?? x); d.busy = false; d.armed = false
    }
  }
</script>

<!-- The form an action opens, under the row or the build it acts on. -->
{#snippet form(f: OpponentsFormat, d: OpponentDeck)}
  {#if doing}
    <form class="mmedit oppedit" onsubmit={act}>
      {#if doing.kind === 'merge'}
        <label class="brewlabel" for="opp-other">the same deck as</label>
        <select id="opp-other" bind:value={doing.other}>
          <option value={null}>choose a deck</option>
          {#each mergeable(f, d) as o (o.ids[0])}<option value={o.ids[0]}>{o.name}</option>{/each}
        </select>
        <label class="brewlabel" for="opp-name">keep the name</label>
        <input id="opp-name" type="text" maxlength="80" bind:value={doing.name} />
      {:else if doing.kind === 'buildof'}
        <label class="brewlabel" for="opp-home">a build of</label>
        <select id="opp-home" bind:value={doing.name}>
          <option value="">choose a deck</option>
          {#each homes(f, d) as o (o.ids[0])}<option value={o.name}>{o.name}</option>{/each}
        </select>
        <p class="mtgaquiet">Same plan, different cards. Its matches and cards go with it, it keeps
          “{d.name}” as its build's name, and “make it its own deck” undoes it.</p>
      {:else if doing.kind === 'forget'}
        <p class="mtgaquiet">Forget {d.name}{d.builds.length > 1 ? ` and its ${d.builds.length} builds` : ''}?
          Its MTGA matches go back to “to name”. This can't be undone.</p>
      {:else}
        <label class="brewlabel" for="opp-name">{doing.kind === 'label' ? 'name this build' : doing.kind === 'own' ? 'its own name' : 'new name'}</label>
        <input id="opp-name" type="text" maxlength="80" bind:value={doing.name}
               placeholder={doing.kind === 'label' ? 'e.g. the aggressive one' : ''} />
        {#if doing.kind === 'label'}<p class="mtgaquiet">Left empty, the cards only this build has shown stand in for a name.</p>{/if}
      {/if}
      <div class="mmacts">
        <button class="btn" class:danger={doing.kind === 'merge' || doing.kind === 'forget'}
                class:armed={doing.armed} type="submit"
                disabled={doing.busy || ((doing.kind === 'rename' || doing.kind === 'own') && !doing.name.trim())}
          >{doing.busy ? 'Saving…' : doing.armed ? (doing.kind === 'merge' ? 'Yes, merge them' : 'Yes, forget it')
            : { rename: 'Rename', merge: 'Merge', buildof: 'Make it a build', forget: 'Forget', label: 'Save', own: 'Make it its own deck' }[doing.kind]}</button>
        <button class="btn" type="button" onclick={() => (doing = null)}>Cancel</button>
      </div>
      {#if doing.kind === 'merge'}<p class="mtgaquiet">For two spellings of one deck. Their cards
        and matches join; this can't be undone. A different list of the same deck is a build.</p>{/if}
      {#if doing.err}<p class="formmsg err mtgamsg">{doing.err}</p>{/if}
    </form>
  {/if}
{/snippet}

{#if face}
  {#if data}
    {#each data.formats as f (f.format)}
      <p class="yfrec opplead"><span class="num">{f.decks.length}</span> {f.decks.length === 1 ? 'deck' : 'decks'}
        · <span class="num">{f.matches}</span> {f.matches === 1 ? 'match' : 'matches'} · you won <span class="num">{f.won}</span></p>
      <ul class="oppface">
        {#each f.decks.slice(0, limit || 4) as d (keyOf(f, d))}
          {@const r = result(d)}
          <li><span><span class="oppnm">{d.name}</span>{#if d.builds.length > 1}<span class="oppbuilds">{d.builds.length} builds</span>{/if}</span>
            <span class="oppfacen"><span class="num">{d.faced}</span>×</span>
            <span class="oppfacer"><span class="mlwon">{r.w}</span>{r.w && r.l ? ', ' : ''}{r.l}</span></li>
        {/each}
      </ul>
      {#if f.unnamed.faced}<p class="mtgaquiet oppfoot"><span class="num">{f.unnamed.faced}</span>
        {f.unnamed.faced === 1 ? 'match' : 'matches'} against a deck not named yet</p>{/if}
    {:else}
      <p class="yfwhat">No opponents yet.</p>
    {/each}
  {:else if failed}
    <p class="formmsg err mtgamsg">Couldn't read your opponents.</p>
  {:else}
    <p class="mtgaquiet">Reading your opponents…</p>
  {/if}
{:else}
{#if said}<p class="formmsg ok mtgamsg" role="status">{said}</p>{/if}
{#if data}
  {#each data.formats as f (f.format)}
    {#if data.formats.length > 1}<p class="brewlabel oppfmt">{f.format}</p>{/if}
    {#if !compact && f.matches}
      <p class="yfrec opplead"><span class="num">{f.matches}</span> {f.matches === 1 ? 'match' : 'matches'}
        {#if f.first_at}from {day(f.first_at)} to {day(f.last_at)}{/if} · you won <span class="num">{f.won}</span></p>
    {/if}
    {#if f.decks.length}
      {#if !compact}
        <p class="yfwhat">{plural(f.decks.length, 'deck', 'decks')}. Open one for the cards it showed, its
          builds, and to rename, merge or move it. These are counts: one or two matches against a deck
          is not a matchup number.</p>
      {/if}
      <div class="opptbl">
        <div class="opphead" aria-hidden="true">
          <span>Deck you faced</span><span class="oppn">Faced</span><span class="oppn">You</span><span>Named by</span>
        </div>
        <ul class="opplist">
          {#each f.decks.slice(0, cap(f.decks.length)) as d (keyOf(f, d))}
            {@const k = keyOf(f, d)}
            {@const r = result(d)}
            <li class="opprow" class:open={open === k}>
              <button type="button" class="oppline" aria-expanded={open === k} onclick={() => toggle(k)}>
                <span class="oppname"><span class="oppcaret" aria-hidden="true">{open === k ? '▾' : '▸'}</span>
                  <span class="oppnm">{d.name}</span>{#if d.builds.length > 1}<span class="oppbuilds">{d.builds.length} builds</span>{/if}</span>
                <span class="oppn oppfaced"><span class="oppph">{'faced '}</span><span class="num">{d.faced}</span></span>
                <span class="oppn oppyou">{#if d.faced}<span class="mlwon">{r.w}</span>{r.w && r.l ? ', ' : ''}<span>{r.l}</span>{:else}<span class="mtgaquiet">not met on MTGA</span>{/if}</span>
                <span class="oppby"><span class="oppph">{'named by '}</span>{d.by === 'you' ? 'you' : 'Whetstone'}</span>
              </button>
              {#if open === k}
                <div class="oppdetail">
                  {#if d.builds.length > 1}
                    <ul class="oppblist">
                      {#each d.builds as b (b.id)}
                        {@const br = result(b)}
                        <li class="oppbuild">
                          <p class="oppbhead"><span class="oppbname" class:untyped={!b.label}>{buildName(b)}</span>
                            {#if !b.label}<span class="mtgaquiet">no name yet: its own cards stand in</span>{/if}
                            <span class="oppbrec">{#if b.faced}faced <span class="num">{b.faced}</span> · <span class="mlwon">{br.w}</span>{br.w && br.l ? ', ' : ''}{br.l}{:else}not met on MTGA{/if}</span></p>
                          {#if b.cards.length}<p class="oppcards"><span class="brewlabel">{b.source === 'paste' ? 'Its list' : 'They showed'}</span> {cardsText(b.cards)}</p>{/if}
                          <p class="oppacts">
                            <button class="archbtn" type="button" onclick={() => begin('label', b.id, b.label ?? '')}>{b.label ? 'rename this build' : 'name this build'}</button>
                            <button class="archbtn" type="button" onclick={() => begin('own', b.id, b.label ?? '')}>make it its own deck</button>
                          </p>
                          {#if doing && doing.id === b.id && (doing.kind === 'label' || doing.kind === 'own')}{@render form(f, d)}{/if}
                        </li>
                      {/each}
                    </ul>
                    {#if d.unsettled}
                      {@const ur = result(d.unsettled)}
                      <p class="mtgaquiet">{plural(d.unsettled.faced, 'match', 'matches')} where the build wasn't clear:
                        <span class="mlwon">{ur.w}</span>{ur.w && ur.l ? ', ' : ''}{ur.l}. Counted under {d.name}.</p>
                    {/if}
                  {:else if d.builds.length === 1 && d.builds[0].cards.length}
                    <p class="oppcards"><span class="brewlabel">{d.builds[0].source === 'paste' ? 'Its list' : 'They showed'}</span>
                      {cardsText(d.builds[0].cards)}</p>
                  {:else if d.seen.length}
                    <p class="oppcards"><span class="brewlabel">They showed</span> {cardsText(d.seen)}</p>
                  {/if}
                  {#if d.by === 'you'}
                    <p class="mtgaquiet">{d.faced > 1 ? 'You named it; later matches with its cards were placed under it.'
                      : d.faced ? 'You named it from your log.' : 'You named or pasted it; it hasn’t come up on MTGA yet.'}</p>
                    <p class="oppacts">
                      <button class="archbtn" type="button" onclick={() => begin('rename', d.ids[0], d.name)}>rename</button>
                      {#if mergeable(f, d).length && d.builds.length === 1}<button class="archbtn" type="button" onclick={() => begin('merge', d.ids[0], d.name)}>merge</button>{/if}
                      {#if homes(f, d).length}<button class="archbtn" type="button" onclick={() => begin('buildof', d.ids[0])}>make it a build of…</button>{/if}
                      <button class="archbtn" type="button" onclick={() => begin('forget', d.ids[0], d.name)}>forget</button>
                    </p>
                    {#if doing && doing.id === d.ids[0] && ['rename', 'merge', 'buildof', 'forget'].includes(doing.kind)}{@render form(f, d)}{/if}
                  {:else}
                    <p class="mtgaquiet">Whetstone placed it: what they showed matched the tournament lists
                      for {d.name}. Nobody named it, so there's nothing here to rename.</p>
                  {/if}
                </div>
              {/if}
            </li>
          {/each}
        </ul>
        {#if cap(f.decks.length) < f.decks.length}
          <p class="oppmore"><button class="archbtn" type="button" onclick={() => (all = true)}>show all
            {f.decks.length} decks</button></p>
        {/if}
      </div>
    {/if}
    {#if f.unnamed.faced}
      {@const ur = result(f.unnamed)}
      <p class="mtgaquiet oppfoot"><span class="num">{f.unnamed.faced}</span>
        {f.unnamed.faced === 1 ? 'match' : 'matches'} against a deck not named yet:
        <span class="mlwon">{ur.w}</span>{ur.w && ur.l ? ', ' : ''}{ur.l}.</p>
    {/if}
    {#if f.dropped}
      <p class="mtgaquiet oppfoot"><span class="num">{f.dropped}</span>
        {f.dropped === 1 ? 'opponent' : 'opponents'} you marked “Don't know” {f.dropped === 1 ? "isn't" : "aren't"}
        listed. {f.dropped === 1 ? 'Its match still counts' : 'Their matches still count'} in the record above.</p>
    {/if}
  {:else}
    <p class="yfwhat">No opponents yet. Add your MTGA log, and the decks you faced show here.</p>
  {/each}
{:else if failed}
  <p class="formmsg err mtgamsg">Couldn't read your opponents. <button class="archbtn" type="button" onclick={load}>Try again</button></p>
{:else}
  <p class="mtgaquiet">Reading your opponents…</p>
{/if}
{/if}
