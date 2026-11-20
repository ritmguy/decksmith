<!--
  MatchStats -- "How you're playing", the top of the Match log
  (plans/game-memory.md B2b, D16-D21, Chris 2026-11-17, settled on a mock built
  from his 27 real matches). Everything here is the engine's count
  (`arenagame.stats`); nothing is a model's word.

  - Per deck (D18), starting on the deck played last. A deck gets a button
    from `min_deck_matches` matches (3, D6's hunch floor); fewer, and it counts
    under "All decks" only. On 11/17 that was two decks and three one-offs.
  - A win % beside every W-L (D16, Chris: "add a w/l %"). The rest of the app
    gives a rate only from 25 games (D57); here the n is always beside it and
    the line under the strip says what a pattern needs.
  - The trend (D21) is win % since the deck's first match, one point a match,
    with a dashed "new list" wherever the 60 changed: Affinity's changed twice
    by 11/17, and a dip after a change is the thing worth seeing. Chris asked
    for it "off the deck, not uploads".
  - "When games end" (D20) is kept FOR NOW: Chris is "not sold on the dots".
  - Three counts from the records (D17), each with "show these games" (D19).
    Mana use per turn is left out: the record files mana spent on THEIR turn
    under their turn, so instant-heavy Discard would look wasteful.

  A point in either chart opens its game when it has a record, and otherwise
  finds its row in the list (`onopen`).
-->
<script lang="ts">
  import { day } from '../lib/util'
  import type { ArenaDeckStats, ArenaStats, ArenaWL } from '../lib/types'

  let { stats, selected, onshow, onopen, mode = 'full' }: {
    stats: ArenaStats
    /** The deck shown: a key of `stats.decks`, or '*'. The page draws the deck
     *  buttons, above everything they pick (match-log-layout, 2026-11-20). */
    selected: string
    /** full: everything. brief: the strip and the trend, the rest folded.
     *  face: the strip alone (a phone's card, layout A). */
    mode?: 'full' | 'brief' | 'face'
    /** "Show these games": the games behind a count, and what they have in common. */
    onshow: (games: string[], text: string) => void
    onopen: (game: string) => void
  } = $props()

  const d = $derived<ArenaDeckStats | null>(
    (selected === '*' ? stats.all : stats.decks.find(x => x.key === selected)) ?? stats.all)

  const plural = (n: number, one: string, many = one + 's') => `${n} ${n === 1 ? one : many}`
  const wl = (x: ArenaWL) => `${x.won}–${x.lost}`
  const small = $derived(d ? Math.min(d.play.games, d.draw.games) : 0)

  // ---- one tooltip for both charts: words only, never markup.
  let tip = $state<{ x: number; y: number; head: string; lines: string[]; box: 'trend' | 'ends' } | null>(null)
  function point(e: Event, box: 'trend' | 'ends', head: string, lines: string[]) {
    const el = e.currentTarget as SVGElement
    const wrap = el.closest('.mlchart') as HTMLElement
    const a = wrap.getBoundingClientRect(), r = el.getBoundingClientRect()
    tip = { x: Math.max(0, Math.min(r.left - a.left - 40, a.width - 260)), y: r.top - a.top, head, lines, box }
  }
  const unpoint = () => (tip = null)
  const key = (e: KeyboardEvent, game: string) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onopen(game) } }

  // ---- the trend (D21)
  let tw = $state(0)
  const T = { L: 46, R: 18, T: 30, B: 32, H: 200 }
  const trend = $derived.by(() => {
    if (!d || d.trend.length < 2 || tw < 200) return null
    const n = d.trend.length
    const x = (i: number) => T.L + (tw - T.L - T.R) * (i / (n - 1))
    const y = (p: number) => T.T + (T.H - T.T - T.B) * (1 - p / 100)
    const pts = d.trend.map((t, i) => ({ t, i, x: x(i), y: y(t.pct ?? 0) }))
    const days: { x: number; s: string; first: boolean }[] = []
    let lastDay = '', lastX = -1e9
    pts.forEach(p => {
      const s = day(p.t.at)
      if (s === lastDay) return
      lastDay = s
      if (p.x - lastX < 84) return
      lastX = p.x
      days.push({ x: p.x, s, first: p.i === 0 })
    })
    const changes = d.key === '*' ? [] : pts.filter(p => p.t.change && p.i > 0)
      .map(p => ({ x: (pts[p.i - 1].x + p.x) / 2, at: p.t.at, cards: p.t.change! }))
    const end = pts[pts.length - 1]
    return { pts, days, changes, end, y, line: pts.map(p => `${p.x},${p.y}`).join(' ') }
  })

  // ---- when games end (D20)
  let ew = $state(0)
  const E = { L: 52, R: 14, won: 30, lost: 82, H: 132 }
  const ends = $derived.by(() => {
    if (!d || !d.ends.length || ew < 200) return null
    const max = Math.max(25, ...d.ends.map(g => g.turns))
    const x = (t: number) => E.L + (ew - E.L - E.R) * (t / max)
    const seen: Record<string, number> = {}
    const dots = d.ends.map(g => {
      const k = `${g.won}:${g.turns}`
      const i = (seen[k] = (seen[k] ?? 0) + 1) - 1
      const base = g.won ? E.won : E.lost
      return { g, cx: x(g.turns), cy: base + (i % 2 ? 1 : -1) * Math.ceil(i / 2) * 12 }
    })
    const ticks = []
    for (let t = 0; t <= max; t += 5) ticks.push({ t, x: x(t) })
    return { dots, ticks }
  })
  const ended = (g: ArenaDeckStats['ends'][number]) =>
    `${g.won ? 'Won' : 'Lost'} on turn ${g.turns}` +
    (g.conceded ? `, ${g.conceded === 'you' ? 'you' : 'they'} conceded` : '')
  const against = (o: string | null) => `against ${o ?? 'a deck not named yet'}`
</script>

{#if d}
  <dl class="stats mlstrip">
    <div class="stat"><dt>Record</dt><dd><span class="wlp">{wl(d.record)}{#if d.record.pct !== null}<span
      class="pct">{d.record.pct}%</span>{/if}</span><span class="base">{plural(d.matches, 'match', 'matches')}</span></dd></div>
    <div class="stat"><dt>On the play</dt><dd><span class="wlp">{wl(d.play)}{#if d.play.pct !== null}<span
      class="pct">{d.play.pct}%</span>{/if}</span><span class="base">{plural(d.play.games, 'game')}</span></dd></div>
    <div class="stat"><dt>On the draw</dt><dd><span class="wlp">{wl(d.draw)}{#if d.draw.pct !== null}<span
      class="pct">{d.draw.pct}%</span>{/if}</span><span class="base">{plural(d.draw.games, 'game')}</span></dd></div>
    <div class="stat"><dt>Mulligans</dt><dd>{d.mulligans.games}<span class="base">in {plural(d.games, 'game')}{#if d.mulligans.games}{' · '}{wl(d.mulligans)}
      after one{/if}</span></dd></div>
    <div class="stat"><dt>Last {d.last10.length}</dt><dd><span class="mlform" role="img"
      aria-label="Last {d.last10.length} results, oldest first: {d.last10.map(g => g.won ? 'won' : 'lost').join(', ')}">
      {#each d.last10 as g (g.game)}<i class={g.won ? 'w' : g.won === false ? 'l' : 'u'}
        title="{day(g.at)}: {g.won ? 'won' : 'lost'} {against(g.opponent)}"></i>{/each}</span>
      <span class="base">{wl({ won: d.last10.filter(g => g.won).length, lost: d.last10.filter(g => g.won === false).length, pct: null })}, oldest on the left</span></dd></div>
  </dl>
  {#if mode !== 'face'}
  <p class="mlcount">These are counts. Whetstone calls a difference a pattern, like play against
    draw, only at <span class="num">{stats.min_games}</span> games on each side{#if small < stats.min_games}{' '}(the
    smaller side here has <span class="num">{small}</span>){/if}.</p>

  <p class="mlsub">How this deck is trending <span class="mlquiet">win % after each match ·
    oldest on the left</span></p>
  <div class="mlchart mltrend" bind:clientWidth={tw}>
    {#if trend}
      <svg width={tw} height={T.H} role="img"
           aria-label="Win percentage after each of {d.trend.length} matches, ending at {trend.end.t.pct}%">
        {#each [0, 50, 100] as p (p)}
          <line class={p === 50 ? 'ref' : 'gr'} x1={T.L} x2={tw - T.R} y1={trend.y(p)} y2={trend.y(p)} />
          <text class="tk" x={T.L - 8} y={trend.y(p) + 5} text-anchor="end">{p}%</text>
        {/each}
        {#each trend.days as s (s.x)}
          <text class="tk" x={s.x} y={T.H - 6} text-anchor={s.first ? 'start' : 'middle'}>{s.s}</text>
        {/each}
        {#each trend.changes as c (c.x)}
          <!-- A button so a phone can TAP it: there is no hover on glass. -->
          <g class="chg" role="button" tabindex="0" aria-label="The 60 changed before {day(c.at)}: {c.cards.join(', ')}"
             onmouseenter={e => point(e, 'trend', `The 60 changed before ${day(c.at)}`, c.cards)}
             onfocus={e => point(e, 'trend', `The 60 changed before ${day(c.at)}`, c.cards)}
             onclick={e => tip ? unpoint() : point(e, 'trend', `The 60 changed before ${day(c.at)}`, c.cards)}
             onkeydown={e => { if (e.key === 'Escape') unpoint() }}
             onmouseleave={unpoint} onblur={unpoint}>
            <rect x={c.x - 36} y={T.T - 28} width="72" height={T.H - T.B - T.T + 28} fill="transparent" />
            <line x1={c.x} x2={c.x} y1={T.T - 8} y2={T.H - T.B} />
            <text x={c.x} y={T.T - 13} text-anchor="middle">new list</text>
          </g>
        {/each}
        <polyline class="ln" points={trend.line} />
        {#each trend.pts as p (p.t.game)}
          {@const head = `${day(p.t.at)}: ${p.t.won ? 'won' : 'lost'} ${against(p.t.opponent)}`}
          {@const sub = `${p.t.won_so_far}–${p.t.lost_so_far} so far · ${p.t.pct}%`}
          <circle class={p.t.won ? 'tw' : 'tl'} r="5.5" cx={p.x} cy={p.y} role="button" tabindex="0"
                  aria-label="{head}, {sub}"
                  onmouseenter={e => point(e, 'trend', head, [sub])} onfocus={e => point(e, 'trend', head, [sub])}
                  onmouseleave={unpoint} onblur={unpoint}
                  onclick={() => onopen(p.t.game)} onkeydown={e => key(e, p.t.game)} />
        {/each}
        <text class="endl" x={trend.end.x + 2} y={trend.end.y + ((trend.end.t.pct ?? 0) > 85 ? 22 : -12)}
              text-anchor="end">{trend.end.t.pct}%</text>
      </svg>
      {#if tip?.box === 'trend'}
        <div class="mltip" style="left:{tip.x}px;top:{tip.y}px">{tip.head}{#each tip.lines as l, i (i)}<span
          class="mlquiet">{l}</span>{/each}</div>
      {/if}
    {:else}
      <p class="mlnone">A trend starts at two matches with this deck.</p>
    {/if}
  </div>

  {#snippet more(d: ArenaDeckStats)}
  <p class="mlsub">When games end <span class="mlquiet">{plural(d.ends.length, 'game')} · turns
    count both players'</span></p>
  <div class="mlchart mlends" bind:clientWidth={ew}>
    {#if ends}
      <svg width={ew} height={E.H} role="img" aria-label="The turn each game ended, wins and losses">
        <line class="ax" x1={E.L} x2={ew - E.R} y1={E.H - 26} y2={E.H - 26} />
        {#each ends.ticks as t (t.t)}<text class="tk" x={t.x} y={E.H - 6} text-anchor="middle">{t.t}</text>{/each}
        <text class="rl" x="0" y={E.won + 5}>won</text><text class="rl" x="0" y={E.lost + 5}>lost</text>
        {#each ends.dots as o (o.g.game)}
          {@const head = ended(o.g)}
          {@const sub = `${day(o.g.at)} · ${against(o.g.opponent)}`}
          <circle class={o.g.won ? 'dw' : 'dl'} r="6" cx={o.cx} cy={o.cy} role="button" tabindex="0"
                  aria-label="{head}, {sub}"
                  onmouseenter={e => point(e, 'ends', head, [sub])} onfocus={e => point(e, 'ends', head, [sub])}
                  onmouseleave={unpoint} onblur={unpoint}
                  onclick={() => onopen(o.g.game)} onkeydown={e => key(e, o.g.game)} />
        {/each}
      </svg>
      {#if tip?.box === 'ends'}
        <div class="mltip" style="left:{tip.x}px;top:{tip.y}px">{tip.head}{#each tip.lines as l, i (i)}<span
          class="mlquiet">{l}</span>{/each}</div>
      {/if}
    {:else}
      <p class="mlnone">No finished games with this deck yet.</p>
    {/if}
  </div>

  <p class="mlsub">From the turn-by-turn records <span class="mlquiet">{d.recorded} of
    {plural(d.games, 'game')} {d.recorded === 1 ? 'has' : 'have'} one</span></p>
  {#if d.recorded}
    <ul class="mlmeasures">
      <li><span class="mlmk stuck">Could have cast</span>
        <span class="mlmn">{d.counts.stuck.count} <small>in {plural(d.counts.stuck.games.length, 'game')}</small></span>
        <span class="mlmw">A sorcery-speed card you could still pay for when you passed. Some are right
          to hold: a spare copy, a card with no target.</span>
        <span class="mlmgo">{#if d.counts.stuck.games.length}<button class="btn sm" type="button"
          onclick={() => onshow(d.counts.stuck.games, "where you could have cast a card and didn't")}>show these games</button>{/if}</span></li>
      <li><span class="mlmk">Held</span>
        <span class="mlmn">{d.counts.held.count} <small>in {plural(d.counts.held.games.length, 'game')}</small></span>
        <span class="mlmw">An instant or flash card kept with the mana up for it. Usually a choice.</span>
        <span class="mlmgo">{#if d.counts.held.games.length}<button class="btn sm" type="button"
          onclick={() => onshow(d.counts.held.games, 'where you held an instant with the mana up')}>show these games</button>{/if}</span></li>
      <li><span class="mlmk">Discard picks</span>
        <span class="mlmn">{d.counts.took.count} <small>in {plural(d.counts.took.games.length, 'game')}</small></span>
        <span class="mlmw">What you took after seeing their hand{d.counts.took.picks.length ? ', newest first:' : '.'}</span>
        <span class="mlmgo">{#if d.counts.took.games.length}<button class="btn sm" type="button"
          onclick={() => onshow(d.counts.took.games, 'where you took a card from their hand')}>show these games</button>{/if}</span>
        {#if d.counts.took.picks.length}
          <ul class="mltook">
            {#each d.counts.took.picks.slice(0, 10) as p, i (i)}
              <li>{day(p.at)} · turn <span class="num">{p.turn}</span> · took <b>{p.card.name}</b>
                from {p.opponent ?? 'a deck not named yet'}</li>
            {/each}
            {#if d.counts.took.picks.length > 10}
              <li class="mlquiet">and {d.counts.took.picks.length - 10} more</li>
            {/if}
          </ul>
        {/if}</li>
    </ul>
  {:else}
    <p class="mlnone">No games with this deck have a turn-by-turn record yet. Games played with
      MTGA's Detailed Logs on get one.</p>
  {/if}
  {/snippet}
  {#if mode === 'brief'}
    <details class="mlmore"><summary class="btn sm">When games end, and the counts from the turn-by-turn
      records</summary>{@render more(d)}</details>
  {:else}
    {@render more(d)}
  {/if}
  {/if}
{/if}
