<!--
  MatchLog -- your MTGA games, and each one turn by turn (plans/game-memory.md
  B2). A page of its own since D3 (Chris, 2026-11-16): Sideboard's Historic
  tab already held six sections, and the games and their reviews would have
  doubled it. Before that, Chris on 2026-10-16: "I'm not sold on this being a
  new page that needs to surface" -- true while the log's only job was the
  field; a game record is something to sit and read.

  The upload moved here from Sideboard's "Your field" (BrewMtga, unchanged in
  what it does). Sideboard keeps the table of who you faced, because that is
  field data, and links here. The nav shows "Match log" only once a log has
  come in (D3): the pod members who don't play Arena never see it.

  `?deck=<id>` keeps one deck's games (the deck page's "turn by turn" link);
  `?game=<match>:<n>` opens one game. Both are in the address so Back works
  and a game can be linked to.

  What a turn says is the RECORD, never a judgement: "could have cast" means
  sorcery speed, payable, and the lands still up as you passed (arenagame's
  three corrections); "held" is an instant or flash card kept in hand with
  the mana for it, which is usually a choice. The review that says whether a
  line was right is B3, on a press.
-->
<script lang="ts">
  import { get } from '../lib/api'
  import { link, route, setParams } from '../lib/router.svelte'
  import { day } from '../lib/util'
  import BrewMtga from '../components/brew/BrewMtga.svelte'
  import CardModal from '../components/CardModal.svelte'
  import HelpLink from '../components/HelpLink.svelte'
  import Info from '../components/Info.svelte'
  import State from '../components/State.svelte'
  import type { ArenaCard, ArenaEvent, ArenaGame, ArenaGameHead, ArenaGames, ArenaTurn } from '../lib/types'

  const deck = $derived(route.params.get('deck'))
  const opened = $derived(route.params.get('game'))

  let data = $state<ArenaGames | null>(null)
  let failed = $state(false)
  async function load() {
    failed = false
    try {
      data = await get(`/api/arena/games${deck ? `?deck=${encodeURIComponent(deck)}` : ''}`)
    } catch { failed = true }
  }
  $effect(() => { void deck; load() })

  let rec = $state<ArenaGame | null>(null)
  let recFailed = $state('')
  $effect(() => {
    const key = opened
    rec = null
    recFailed = ''
    if (!key) return
    const at = key.lastIndexOf(':')
    const mid = key.slice(0, at), n = key.slice(at + 1)
    get(`/api/arena/game/${encodeURIComponent(mid)}/${encodeURIComponent(n)}`)
      .then((r: ArenaGame) => { if (opened === key) rec = r })
      .catch((e: any) => { if (opened === key) recFailed = String(e?.message ?? e) })
  })

  const open = (g: ArenaGameHead) => { setParams({ game: `${g.match_id}:${g.n}` }, true); window.scrollTo(0, 0) }
  const back = () => setParams({ game: null }, true)

  let whyGames = $state(false)
  let whyTurns = $state(false)

  // ---- words
  const result = (g: ArenaGameHead) => g.won === null ? 'unknown' : g.won ? 'won' : 'lost'
  const seat = (g: ArenaGameHead) => g.on_play === null ? '' : g.on_play ? 'on the play' : 'on the draw'
  const quit = (g: ArenaGameHead) =>
    g.conceded === 'you' ? 'you conceded' : g.conceded === 'them' ? 'they conceded' : ''
  const turnsOf = (n: number | null) => (n ? `${n} ${n === 1 ? 'turn' : 'turns'}` : '')
  const facing = (g: ArenaGameHead) => g.opponent ?? 'a deck not named yet'
  const yours = (g: ArenaGameHead) => g.deck?.name ?? g.deck_name ?? 'your deck'

  /** One card per name with a count: four Swamps read "Swamp ×4". */
  function grouped(cards: ArenaCard[]): { card: ArenaCard; n: number }[] {
    const out: { card: ArenaCard; n: number }[] = []
    for (const c of cards) {
      const had = out.find(o => o.card.name === c.name)
      if (had) had.n++
      else out.push({ card: c, n: 1 })
    }
    return out
  }

  // What each kind of event says. ACTS follow "You" / "They" ("cast X");
  // the others have the CARD as their subject and are sentences of their own
  // ("Their Ugin's Labyrinth was destroyed."): after "You" they read as
  // "You Leyline of the Void went to the battlefield" (screenshot, 11/16).
  const ACT: Record<string, string> = {
    draw: 'drew', land: 'played', cast: 'cast', discard: 'discarded', took: 'took',
    sacrifice: 'sacrificed', mill: 'milled', seek: 'sought', put: 'put', return: 'returned',
  }
  const PASSIVE: Record<string, string> = {
    died: 'died', destroy: 'was destroyed', exile: 'was exiled', countered: 'was countered',
  }
  const INTO: Record<string, string> = {
    battlefield: ' onto the battlefield', graveyard: ' into the graveyard', exile: ' into exile',
    library: ' into the library',
  }
  type Part = { pre: string; card: ArenaCard | null; post: string; hidden?: number }
  type Line = { who: 'you' | 'them'; parts: Part[]; after: Part[] }

  function where(kind: string, zone: string | null, who: 'you' | 'them') {
    // Only a put, a return or a seek says where: a draw is always "into your
    // hand", which read "drew Sheoldred into your hand" on every turn.
    if (!['put', 'return', 'seek'].includes(kind)) return ''
    if (zone === 'hand') return kind === 'return' ? ` to ${who === 'you' ? 'your' : 'their'} hand`
      : ` into ${who === 'you' ? 'your' : 'their'} hand`
    if (kind === 'put') return INTO[zone ?? ''] ?? ''
    if (kind === 'return') return zone ? ` to the ${zone}` : ''
    return ''
  }

  /** A turn's events, one line per player, the player whose turn it was
   *  first, in the order things happened. Their hidden draws merge where they
   *  fell ("drew 2 cards" after Nulldrifter, not all at the front); their
   *  shown hand, and what you could have cast or held, get lines of their own. */
  function lines(t: ArenaTurn) {
    const by: Record<string, Line> = {}
    const seen: ArenaCard[] = []
    const stuck: ArenaCard[] = [], held: ArenaCard[] = [], unused: ArenaCard[] = []
    for (const e of t.events as ArenaEvent[]) {
      if (e.kind === 'seen') { if (e.card) seen.push(e.card); continue }
      if (e.kind === 'stuck' && e.card) { stuck.push(e.card); continue }
      if (e.kind === 'held' && e.card) { held.push(e.card); continue }
      if (e.kind === 'unused' && e.card) { unused.push(e.card); continue }
      const who = e.who === 'them' ? 'them' : 'you'
      const l = (by[who] ??= { who, parts: [], after: [] })
      if (e.kind === 'draw' && !e.card) {
        const last = l.parts[l.parts.length - 1]
        if (last?.hidden) last.hidden++
        else l.parts.push({ pre: '', card: null, post: '', hidden: 1 })
        continue
      }
      if (ACT[e.kind]) {
        l.parts.push({ pre: ACT[e.kind] + (e.card ? ' ' : ' a card'), card: e.card,
                       post: where(e.kind, e.zone, who) })
        continue
      }
      const verb = PASSIVE[e.kind] ?? (e.zone ? `went to the ${e.zone}` : 'moved')
      l.after.push(e.card
        ? { pre: who === 'you' ? 'Your ' : 'Their ', card: e.card, post: ` ${verb}.` }
        : { pre: `One of ${who === 'you' ? 'your' : 'their'} cards ${verb}.`, card: null, post: '' })
    }
    for (const l of Object.values(by))
      for (const p of l.parts)
        if (p.hidden) p.pre = p.hidden === 1 ? 'drew a card' : `drew ${p.hidden} cards`
    const order = t.whose === 'them' ? [by.them, by.you] : [by.you, by.them]
    return { lines: order.filter(Boolean), seen, stuck, held, unused }
  }

  /** Lands by the end of your turn: the record counts them as your main
   *  phase began, before the land drop, which read "0 lands, spent 1". */
  const landsBy = (t: ArenaTurn) =>
    (t.lands ?? 0) + t.events.filter(e => e.who === 'you' && e.kind === 'land').length

  // ---- the card viewer: names with an oracle id open it.
  let viewing = $state<{ cards: { oracle_id: string; name: string; mana_cost: null }[]; i: number } | null>(null)
  let opener: HTMLElement | null = null
  function view(c: ArenaCard, e: MouseEvent) {
    if (!c.oracle_id) return
    opener = e.currentTarget as HTMLElement
    viewing = { cards: [{ oracle_id: c.oracle_id, name: c.name, mana_cost: null }], i: 0 }
  }
</script>

{#snippet name(c: ArenaCard | null)}
  {#if !c}a card{:else if c.oracle_id}<button type="button" class="cardlink" onclick={e => view(c, e)}>{c.name}</button>{:else}{c.name}{/if}
{/snippet}

{#snippet list(cards: ArenaCard[])}
  {#each grouped(cards) as g, i (g.card.name)}{#if i}{', '}{/if}{@render name(g.card)}{#if g.n > 1}<span class="num mlx"> ×{g.n}</span>{/if}{/each}
{/snippet}

<header class="pagehead">
  <p class="eyebrow"><span>MTGA</span></p>
  <h1 class="title plain">Match log</h1>
  <p class="meta">Your MTG Arena games, read from your own log: what you played, who you
    faced, and each game turn by turn. <HelpLink at="match-log" /></p>
</header>

<section class="layer mllayer" aria-labelledby="ml-add">
  <div class="layerhead"><h2 id="ml-add">Add your log</h2><span class="line"></span>
    <span class="n">after every session or two</span></div>
  <BrewMtga onchanged={load}>
    {#snippet lead()}
      {#if data?.games.length}
        <span class="yfrec"><span class="num">{data.games.length}</span>
          {data.games.length === 1 ? 'game' : 'games'} · <span class="num">{data.recorded}</span>
          turn by turn</span>
      {/if}
    {/snippet}
  </BrewMtga>
</section>

{#if opened}
  <section class="layer mllayer" aria-labelledby="ml-game">
    <div class="layerhead"><h2 id="ml-game">Turn by turn</h2><Info bind:open={whyTurns}
      controls="ml-game-why" /><span class="line"></span>
      <a class="archbtn" href="#top" onclick={e => { e.preventDefault(); back() }}>all games</a></div>
    <div class="infonote" id="ml-game-why" hidden={!whyTurns}>
      <p>What happened, read from your log: your hand at the start of each of your turns,
        what each of you drew, played and cast, and life at the end of the turn. Their draws
        are hidden from you, so they're counted, not named. <b>Could have cast</b> means a
        card you could still pay for, with the lands you had untapped, when you passed the
        turn. <b>Held</b> is an instant or flash card you kept with the mana up for it, which
        is usually a choice. Mana from something other than a land isn't counted, so a card
        can be missing from these lines, but never wrongly in them.</p></div>
    {#if rec}
      <p class="headline sm mlhead"><span class={rec.won ? 'mlwon' : 'mllost'}>{result(rec)}</span>
        {seat(rec)}{rec.turns ? `, ${turnsOf(rec.turns)}` : ''}{quit(rec) ? `, ${quit(rec)}` : ''}</p>
      <p class="mlwho"><span class="mldeck">{yours(rec)}</span> against
        {#if rec.opponent}<span class="mldeck">{rec.opponent}</span>{:else}a deck not named yet{/if}
        <span class="mlquiet">· {day(rec.played_at)}{rec.bo === 3 ? ` · game ${rec.n} of a best-of-three` : ''}</span></p>
      {#if rec.gaps.length}
        <p class="formmsg mlgap">Whetstone couldn't follow every turn of this game, so some of
          what's below may be missing.</p>
      {/if}
      {#if rec.opening}
        <p class="mlopen"><span class="sblabel">you kept</span> {@render list(rec.opening)}</p>
      {/if}
      <ol class="mlturns">
        {#each rec.turn_rows as t (t.turn)}
          {@const r = lines(t)}
          <li class="mlturn" class:mine={t.whose === 'you'}>
            <p class="mlthead"><span class="mltn">Turn <span class="num">{t.turn}</span></span>
              <span class="mltwho">{t.whose === 'you' ? 'yours' : 'theirs'}</span>
              <span class="mltlife">life: you <span class="num">{t.life_you ?? '?'}</span>,
                them <span class="num">{t.life_them ?? '?'}</span></span>
              {#if t.whose === 'you' && t.lands !== null}
                <span class="mltmana"><span class="num">{landsBy(t)}</span> {landsBy(t) === 1 ? 'land' : 'lands'},
                  spent <span class="num">{t.spent_you}</span></span>
              {/if}</p>
            {#if t.hand}
              <p class="mlhand"><span class="sblabel">hand</span> {#if t.hand.length}{@render list(t.hand)}{:else}empty{/if}</p>
            {/if}
            {#each r.lines as l (l.who)}
              <p class="mlline">{#if l.parts.length}<span class="mlactor">{l.who === 'you' ? 'You' : 'They'}</span>
                {#each l.parts as p, i}{#if i}{', '}{/if}{p.pre}{#if p.card}{@render name(p.card)}{/if}{p.post}{/each}.{/if}
                {#each l.after as p}{' '}{p.pre}{#if p.card}{@render name(p.card)}{/if}{p.post}{/each}</p>
            {/each}
            {#if r.seen.length}
              <p class="mlline mlshown"><span class="mlactor">Their hand</span> showed {@render list(r.seen)}.</p>
            {/if}
            {#if r.stuck.length}
              <p class="mlline mlstuck"><span class="mlactor">Could have cast</span> {@render list(r.stuck)}</p>
            {/if}
            {#if r.held.length}
              <p class="mlline mlheld"><span class="mlactor">Held</span> {@render list(r.held)}</p>
            {/if}
            {#if r.unused.length}
              <p class="mlline mlheld"><span class="mlactor">Could still cast</span> {@render list(r.unused)}</p>
            {/if}
          </li>
        {/each}
      </ol>
      <p class="mlquiet mlend">Life is at the end of each turn.
        {#if rec.life_you !== null}The game ended with you on <span class="num">{rec.life_you}</span>
          and them on <span class="num">{rec.life_them}</span>{quit(rec) ? `, when ${quit(rec)}` : ''}.{/if}</p>
    {:else if recFailed}
      <State kind="failed" text={recFailed} action={{ label: 'All games', onclick: back }} />
    {:else}
      <State kind="loading" text="Reading the game…" />
    {/if}
  </section>
{/if}

<section class="layer mllayer" aria-labelledby="ml-games" hidden={!!opened}>
  <div class="layerhead"><h2 id="ml-games">Your games</h2><Info bind:open={whyGames}
    controls="ml-games-why" /><span class="line"></span>
    {#if data?.deck}<span class="n">with {data.deck.name} · <a href="/match-log" use:link>all decks</a></span>{/if}</div>
  <div class="infonote" id="ml-games-why" hidden={!whyGames}>
    <p>Every game in the logs you've added, newest first. A game added before Whetstone kept
      games turn by turn, or played with MTGA's Detailed Logs off, has its result but can't
      be opened.</p></div>
  {#if data}
    {#if data.games.length}
      <div class="tblwrap">
        <table class="mltable">
          <caption class="vh">Your MTGA games, newest first</caption>
          <thead><tr><th scope="col">Day</th><th scope="col">Your deck</th>
            <th scope="col">Against</th><th scope="col">Result</th><th scope="col"><span class="vh">Open</span></th></tr></thead>
          <tbody>
            {#each data.games as g (g.match_id + ':' + g.n)}
              <tr>
                <td class="mlday">{day(g.played_at)}{#if g.bo === 3}<small> · game {g.n}</small>{/if}</td>
                <td class="mldeck">{yours(g)}</td>
                <td class="mlvs" class:mlquiet={!g.opponent}><span class="mlphone">{'against '}</span>{facing(g)}</td>
                <td class="mlres"><span class={g.won === null ? 'mlquiet' : g.won ? 'mlwon' : 'mllost'}>{result(g)}</span>
                  <small class="mlquiet">{[seat(g), turnsOf(g.turns), quit(g)].filter(Boolean).join(' · ')}</small></td>
                <td class="mlgo">{#if g.recorded}<button class="archbtn" type="button" onclick={() => open(g)}>turn by turn</button>{:else}<span class="mlquiet">no record</span>{/if}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {:else}
      <p class="yfwhat">No games yet. Add your MTGA log after you play, and each game shows
        here, turn by turn.</p>
    {/if}
  {:else if failed}
    <State kind="failed" text="Couldn't read your games." action={{ label: 'Try again', onclick: load }} />
  {:else}
    <State kind="loading" text="Reading your games…" />
  {/if}
</section>

{#if viewing}
  <CardModal cards={viewing.cards} index={viewing.i} group="card" rolesLabel="What it does"
             onIndex={i => viewing && (viewing = { ...viewing, i })}
             onClose={() => { viewing = null; opener?.focus() }} />
{/if}
