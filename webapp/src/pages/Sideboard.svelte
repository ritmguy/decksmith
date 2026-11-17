<script lang="ts">
  import { get } from '../lib/api'
  import { link, route, setParams } from '../lib/router.svelte'
  import { COLOR, arch, nice, plural, titleCase } from '../lib/util'
  import { roleName } from '../lib/roles'
  import Shares from '../components/Shares.svelte'
  import State from '../components/State.svelte'
  import HelpLink from '../components/HelpLink.svelte'
  import Info from '../components/Info.svelte'
  import { tip } from '../lib/tip'
  import { demandHeadline, fieldHeadline, monthName, planHeadline, staplesHeadline,
           trendHeadline } from '../lib/headlines'
  import CardModal from '../components/CardModal.svelte'
  import FieldList from '../components/FieldList.svelte'
  import { fieldRecord } from '../lib/api'
  import type { FieldRecord, FieldRow, ShareRow, SideboardPayload, TrendMonth, TrendRow } from '../lib/types'

  // The constructed metagame. Commander is NOT here and must not arrive: it
  // has no sideboard and no tournament field, and it has its own page.
  let data = $state<SideboardPayload | null>(null)
  let failed = $state(false)
  let tries = $state(0)
  let showAll = $state(false)
  // Each section's footnote, behind the ⓘ in its head (R3 b). They were four
  // paragraphs of 13px grey, 42% of the page's text under 4.5:1.
  let fieldWhy = $state(false)
  let trendWhy = $state(false)
  let staplesWhy = $state(false)
  let demandWhy = $state(false)
  // `format`, matching the API and the POST bodies -- but `fmt` is still READ,
  // because a bookmark saved before 2026-09-12 carries it and silently showing
  // Modern instead is the exact failure the rename exists to remove. Only
  // `format` is ever written.
  const fmt = $derived(route.params.get('format')
                       ?? route.params.get('fmt') ?? 'modern')
  const colors = $derived(route.params.get('colors') ?? 'WUBRG')

  $effect(() => {
    document.title = `${fmt} metagame · Whetstone`
    tries                        // read, so `retry()` re-runs the fetch
    failed = false               // `data` is kept across a refetch; the catch
                                 // nulls it, so a failure still reaches the
                                 // failed state without flashing the page.
    get(`/api/sideboard?format=${fmt}&colors=${colors}`)
      .then(d => (data = d)).catch(() => { data = null; failed = true })
  })
  const retry = () => tries++

  // ---- Your field (brew-merge M7). The decks the member faced on MTGA and
  // how they did against each, from their own log: the only Bo1 field there
  // is (CLAUDE.md, Known state), so it sits above the tournament one, on the
  // one tab the log feeds. Chris, 5 November: "On the sideboard page, for
  // sure." Arena Standard maps to `standard` too, but M7 drew it for
  // Historic alone, and every match in his log so far is Historic.
  const MTGA_TABS = ['historic']
  let record = $state<FieldRecord | null>(null)
  let yoursWhy = $state(false)
  async function loadRecord() {
    const f = fmt
    // A record that does not load costs the table, never the upload: adding
    // a log is what fixes most reasons it would fail.
    try { const r = await fieldRecord(f); if (f === fmt) record = r }
    catch { if (f === fmt) record = null }
  }
  $effect(() => {
    record = null
    if (MTGA_TABS.includes(fmt)) loadRecord()
  })
  // "7 matches on Nov 4", "12 matches from Nov 4 to Nov 9": the dates in the
  // member's own clock, with the year only when it is not this one.
  function played(r: FieldRecord): string {
    if (!r.first_at || !r.last_at) return ''
    const a = new Date(r.first_at), b = new Date(r.last_at)
    const year = a.getFullYear() !== b.getFullYear() || b.getFullYear() !== new Date().getFullYear()
    const d = (t: Date) => t.toLocaleDateString(undefined,
      { month: 'short', day: 'numeric', ...(year ? { year: 'numeric' } : {}) })
    return a.toDateString() === b.toDateString() ? ` on ${d(a)}` : ` from ${d(a)} to ${d(b)}`
  }
  // "won" / "lost" for one match; "won 2, lost 1" for more. A result the log
  // never saw is counted in Faced and said as unknown, not guessed.
  type Tally = { faced: number; won: number; lost: number }
  function outcome(t: Tally) {
    const unknown = t.faced - t.won - t.lost
    if (t.faced === 1) return [{ word: t.won ? 'won' : t.lost ? 'lost' : 'unknown', n: null,
                                 cls: t.won ? 'won' : 'lost' }]
    return [{ word: 'won', n: t.won, cls: 'won' }, { word: 'lost', n: t.lost, cls: 'lost' },
            { word: 'unknown', n: unknown, cls: 'lost' }].filter(p => p.n)
  }
  const toTop = () => window.scrollTo({ top: 0 })

  // ---- A real list behind a field bar (plans/field-lists.md). The engine
  // picks the archetype's most typical recent list; FieldList shows it.
  let picked = $state<{ archetype: string; share: number } | null>(null)
  const pick = (r: ShareRow) => (picked = { archetype: String(r.archetype), share: Number(r.share ?? 0) })

  // ---- Card names open the card viewer (field-lists D7): the 20 staples are
  // one group, and each role in "Cards you could run" is its own, so the
  // arrows flip through what the player was reading. A name that never
  // resolved has no `oracle_id` and stays text.
  type Viewable = { oracle_id: string; name: string; mana_cost: null }
  let viewing = $state<{ cards: Viewable[]; i: number } | null>(null)
  let opener: HTMLElement | null = null
  function openCard(rows: { oracle_id: string | null; name: string }[], name: string, e: MouseEvent) {
    const cards = rows.filter((c): c is { oracle_id: string; name: string } => !!c.oracle_id)
                      .map(c => ({ oracle_id: c.oracle_id, name: c.name, mana_cost: null }))
    opener = e.currentTarget as HTMLElement
    viewing = { cards, i: Math.max(0, cards.findIndex(c => c.name === name)) }
  }
  function closedCard() { viewing = null; opener?.focus() }

  function toggle(c: string) {
    const next = 'WUBRG'.split('').filter(x =>
      x === c ? !colors.includes(x) : colors.includes(x)).join('')
    setParams({ colors: next || 'WUBRG' })
  }

  const pct = (n: number) => (n * 100).toFixed(1)

  // A month is partial while it is the current calendar month -- the ingest
  // runs daily, so 2026-09 was 257 decks against ~3,100 for a full month and
  // its CHANGE column read "-9.3" in the same weight as a real trend (5a
  // finding 23). The engine marks the month; the table greys it and names the
  // last complete one, so the reader can see which column the change is from.
  const partialMonth = $derived(data?.trend.months.find((m: TrendMonth) => m.partial)?.month ?? '')
  const lastComplete = $derived([...(data?.trend.months ?? [])]
    .reverse().find((m: TrendMonth) => !m.partial)?.month ?? '')
  // What CHANGE is measured FROM. `sideboard.trend` subtracts the first month
  // from the last complete one, and the header said only "change" -- so on a
  // phone, where only the last two months fit, Eldrazi read 13.2% -> 16.7%
  // beside a change of +5.6 that was really 2026-05 -> 2026-08 (first-look
  // B7). The column names both ends and its values say what unit they are in.
  const firstMonth = $derived(data?.trend.months[0]?.month ?? '')

  // ---- The heat table (UI revamp Stage 3; the agreed bar, "superb"). Eight
  // columns of uncoloured percentages made the reader compare cell by cell;
  // now the share shades ONE hue on ONE scale for the whole table, a line per
  // row draws the months on one y-scale, and CHANGE is blue falling / amber
  // rising, stronger as the move grows. The month still filling is dashed,
  // "to date", and left out of the change, as the engine leaves it out.
  const months = $derived(data?.trend.months ?? [])
  const years = $derived(new Set(months.map((m: TrendMonth) => m.month.slice(0, 4))).size > 1)
  const short = (ym: string) => monthName(ym).slice(0, 3) + (years ? ` ’${ym.slice(2, 4)}` : '')
  const lastIdx = $derived(months.reduce((k: number, m: TrendMonth, i: number) => (m.partial ? k : i), 0))
  const shareTop = $derived(Math.max(1e-9, ...(data?.trend.rows ?? []).flatMap((r: TrendRow) => r.shares)))
  const shade = (x: number) => Math.round(x / shareTop * 48)
  const moveTop = $derived(Math.max(1e-9, ...(data?.trend.rows ?? []).map((r: TrendRow) => Math.abs(r.change ?? 0))))
  const strength = (x: number) => Math.max(4, Math.round(Math.abs(x) / moveTop * 40))
  // Under half a point either way prints as 0.0, so it is level: no colour.
  const dir = (x: number) => (Math.abs(x) < 0.0005 ? 0 : Math.sign(x))
  const WAY: Record<number, string> = { 1: 'up', 0: 'level', [-1]: 'down' }
  const GLYPH: Record<number, string> = { 1: '▲', 0: '·', [-1]: '▼' }
  // The line: every month on one y-scale for every row, so the rows compare.
  // The month still filling is a hollow dot on a dotted tail.
  const SW = 96, SH = 28
  function spark(r: TrendRow) {
    const n = months.length
    const x = (i: number) => +(4 + i * (SW - 8) / Math.max(1, n - 1)).toFixed(1)
    const y = (v: number) => +(SH - 4 - v / shareTop * (SH - 8)).toFixed(1)
    const pts = r.shares.slice(0, lastIdx + 1).map((v, i) => `${x(i)},${y(v)}`).join(' ')
    const part = months.findIndex((m: TrendMonth) => m.partial)
    return { pts, end: { x: x(lastIdx), y: y(r.shares[lastIdx] ?? 0) },
             part: part > lastIdx ? { x: x(part), y: y(r.shares[part] ?? 0) } : null }
  }
  const nm = (a: string) => nice(arch(a))

  // A field with no published results says nothing about who is winning.
  // Historic is one magic.gg event (AC12, 109 decks): decklists, no records
  // and one month, so WINNING RECORDS read 0% and SINCE MAY 0.0 pts on every
  // archetype and MATCHES "0 / 0 pairings" -- "no data" printed as a
  // measurement. The engine sends null rates and moves there (refuse to
  // report noise; brew-merge Stage B), and a column or stat of nothing is
  // left out rather than drawn as dashes.
  const rated = $derived((data?.field ?? []).some((r: FieldRow) => r.win_rate != null))
  const moved = $derived((data?.field ?? []).some((r: FieldRow) => r.change != null))
  const trendHead = $derived(data ? trendHeadline(data.trend.rows, data.trend.months, data.field[0]?.archetype ?? '') : '')

  // The engine's note ends in a shell command (`sideboard.py`), which is right
  // for the CLI and wrong in a browser for a pod of Magic players (5a finding
  // 11). Any sentence carrying a backtick is dropped and the same fact is said
  // in English below it -- the data arrives on its own, nobody has to type
  // anything.
  const matchnote = $derived(String(data?.matchups?.note ?? '')
    .split(/(?<=\.)\s+/).filter(s => !s.includes('`')).join(' ')
    .replace(/^./, c => c.toUpperCase()))
</script>

<!-- Your result against one deck: the words in the reading face, the counts
     in mono. -->
{#snippet res(t: Tally)}
  {#each outcome(t) as p, i (p.word)}{#if i}{', '}{/if}<span class={p.cls}>{#if p.n === null}{p.word}{:else if p.word === 'unknown'}<span
    class="num">{p.n}</span> unknown{:else}{p.word} <span class="num">{p.n}</span>{/if}</span>{/each}
{/snippet}

{#if data}
  <header class="pagehead">
    <p class="eyebrow"><span>metagame</span></p>
    <h1 class="title plain">{titleCase(fmt)}</h1>
    <!-- What the page is FOR, where Command Zone says it. The nav says
         "Sideboard", the eyebrow "metagame" and the title "Modern", and not one
         of the three said this page never looks at your deck (first-look L13). -->
    <!-- Per tab: it said "The Modern and Standard tournament field" on every
         one, Historic included, right above Historic's Your field. -->
    <p class="meta">The {titleCase(fmt)} tournament field: who you'll
      face{rated ? ", what's winning," : ''} and what sideboards bring in.</p>
    <!-- Bare, not wrapped in `.controls`: that panel is sized for a row of
         inputs and draws a mostly-empty box around two links. -->
    <span class="views">
      {#each data.formats as f (f)}
        <a href="#top" aria-current={f === fmt ? 'true' : 'false'}
           class="fmtpill" style:--fmt="var(--fmt-{f}, var(--ink-2))"
           onclick={e => { e.preventDefault()
                             // Clear the old spelling, or a bookmarked `fmt`
                             // would sit in the URL contradicting `format`.
                             setParams({ format: f, fmt: null }); toTop() }}>{titleCase(f)}</a>
      {/each}
    </span>
  </header>

  <dl class="stats">
    <div class="stat"><dt>sideboard slots</dt>
      <dd>{data.demand.slots.toLocaleString()}</dd></div>
    <div class="stat"><dt>role-tagged</dt>
      <dd>{Math.round(data.demand.coverage * 100)}%<span class="base">of those slots</span></dd></div>
    <div class="stat"><dt>archetypes</dt>
      <dd>{data.field.length}<span class="base">shown</span></dd></div>
    {#if data.matchups.matches}
      <div class="stat"><dt>matches</dt>
        <dd>{data.matchups.matches.toLocaleString()}<span class="base">{data.matchups.pairings.toLocaleString()} pairings</span></dd></div>
    {/if}
  </dl>

  {#if MTGA_TABS.includes(fmt)}
    <section class="layer yourfield" aria-labelledby="sb-yours">
      <div class="layerhead kind-field"><h2 id="sb-yours">Your field</h2><Info bind:open={yoursWhy}
        controls="sb-yours-why" /><span class="line"></span>
        <span class="n">from your MTGA log · Bo1</span></div>
      <div class="infonote" id="sb-yours-why" hidden={!yoursWhy}>
        <p>The decks you meet on MTGA, read from your own log, and how you did against
          each: the only Best-of-one field there is, so it sits above the tournament
          one. Turn on <b>Detailed Logs</b> in MTGA first: Options, then Account. Name
          an opponent once and later matches against the same cards take the name.
          Brew reads your field when it builds a Historic deck. Adding a log costs
          nothing: no AI is called.</p></div>
      {#if record && !record.matches}
        <p class="yfwhat">Add your MTGA log after you play, and this shows the decks you
          faced and how you did against each.</p>
      {/if}
      <!-- The upload moved to the Match log (plans/game-memory.md D3); naming
           the decks you faced went with it, since an upload is what brings
           them in. This section keeps the table: it is field data. -->
      <p class="mtgaline yfline">
        {#if record?.matches}
          <span class="yfrec"><span class="num">{record.matches}</span>
            {record.matches === 1 ? 'match' : 'matches'}{played(record)} · you won
            <span class="num">{record.won}</span></span>
        {/if}
        <a class="btn" class:primary={!record?.matches} href="/match-log" use:link>{record?.matches
          ? 'Match log' : 'Add your MTGA log'}</a>
        {#if record?.unnamed.faced}<span class="mtgaquiet">Name the decks you faced on the
          Match log.</span>{/if}
      </p>
      {#if record && (record.decks.length || record.unnamed.faced)}
        <div class="tblwrap yfwrap">
          <table class="yftable">
            <caption class="vh">The decks you faced on MTGA in {titleCase(fmt)}, and your result against each</caption>
            <thead><tr><th scope="col">Deck you faced</th><th scope="col" class="num">Faced</th>
              <th scope="col" class="num">You</th></tr></thead>
            <tbody>
              {#each record.decks as d (d.name)}
                <tr><td class="yfname">{d.name}</td><td class="num">{d.faced}</td>
                  <td class="yfres">{@render res(d)}</td></tr>
              {/each}
              {#if record.unnamed.faced}
                <tr class="yfnone"><td class="yfname">Not named yet</td>
                  <td class="num">{record.unnamed.faced}</td>
                  <td class="yfres">{@render res(record.unnamed)}</td></tr>
              {/if}
            </tbody>
          </table>
        </div>
      {/if}
    </section>
  {/if}

  <section class="layer">
    <div class="layerhead kind-field"><h2>The field</h2><Info bind:open={fieldWhy}
      controls="sb-field-why" /><span class="line"></span>
      <span class="n">who you'll sit across from</span></div>
    <div class="infonote" id="sb-field-why" hidden={!fieldWhy}>
      <p>Tap an archetype to see one real list of it, the most typical of its
        recent lists, and to import it. Shares are of every deck in the format. Piles that matched no
        archetype definition are bucketed as “&lt;Colour&gt; Unknown”, marked ?, and
        ranked in rather than dropped — which is why these sum to less than 100%.
        {#if rated}Winning records is the share of that archetype's decks that finished
        with a winning record — decks, not games.{:else}This field's results aren't
        published, only its decklists, so it shows who you'll face but not who is
        winning.{/if}</p></div>
    <!-- "WIN RATE" was never a win rate, and every player read 45% as "loses
         more than half" when the truth is closer to the opposite (5a finding
         23). The column counts DECKS with a winning record. -->
    <p class="headline sm">{fieldHeadline(data.field)}</p>
    {#if rated}
      <div class="sharehead" class:moved aria-hidden="true">
        <span>archetype</span><span></span><span>share</span><span>winning records</span>
        {#if moved}<span>since {monthName(firstMonth)}</span>{/if}
      </div>
    {/if}
    <!-- Without a rate the bars carry one number, which labels itself
         ("11.8% 12 decks"), so the head row goes too. A field with a trend
         and no results is not one we hold; `moved` waits on `rated`. -->
    <Shares rows={data.field} valueKey="decks" labelKey="archetype"
            unit="decks" rateKey={rated ? 'win_rate' : ''} moveKey={rated && moved ? 'change' : ''}
            since={monthName(firstMonth)} onpick={pick} />
  </section>

  {#if data.trend.months.length > 1}
    <section class="layer">
      <div class="layerhead kind-field"><h2>How it is moving</h2><Info bind:open={trendWhy}
        controls="sb-trend-why" /><span class="line"></span>
        <span class="n">share by month</span></div>
      <!-- What a share is, why the month still filling is greyed, and what
           "pts" are measured from: more than a column head holds (H3). The
           "how to read this" link moved in here with the note it extends. -->
      <div class="infonote" id="sb-trend-why" hidden={!trendWhy}>
        <p>The biggest {plural(data.trend.rows.length, 'archetype')} overall,
          by share of the decks that matched a definition in each month — so a column
          sums to 100% across the whole field, not across these rows.
          The change is in percentage points, from {firstMonth} to {lastComplete}.
          <span class="phoneonly">On a phone only the last complete month, the line and the
            change fit, so the change starts from a month you can't see as a number here; the line
            draws every month, and a wider screen shows them all.</span>
          {#if partialMonth}{monthName(partialMonth)} is dashed and marked “to date” because it is
            still filling, which is why the change stops at {monthName(lastComplete)}, the last
            complete month. Shading is one scale for the whole table: darker is a bigger
            share.
          {/if}{' '}<HelpLink at="sideboard-how-it-is-moving" /></p></div>
      {#if trendHead}<p class="headline">{trendHead}</p>{/if}
      <p class="mxkey" aria-hidden="true"><span class="sw">share <span class="ramp">{#each [0, 12, 24, 36, 48] as m (m)}<i
        style="--m:{m}%"></i>{/each}</span> 0% to {(shareTop * 100).toFixed(1)}%</span>
        <span class="sw"><i class="hi">▲</i> rising</span>
        <span class="sw"><i class="lo">▼</i> falling</span>
        <span>A stronger change cell is a bigger move.</span></p>
      <div class="tblwrap heatwrap">
        <table class="trend heat">
          <caption class="vh">Share of the {fmt} field by month, the {data.trend.rows.length} biggest archetypes</caption>
          <thead>
            <tr><th scope="col" class="ar">archetype</th>
              <th scope="col" class="spk">{short(firstMonth)}–{short(lastComplete)}</th>
              {#each months as m, i (m.month)}
                <th scope="col" class="num" class:pt={m.partial} class:oldmo={i < lastIdx}>{short(m.month)}{#if m.partial}<span
                  class="todate">to date</span>{/if}<span class="bd">{m.decks.toLocaleString()} decks</span></th>
              {/each}
              <!-- What CHANGE is measured FROM, on both ends (first-look B7):
                   on a phone only the last month shows beside it. -->
              <th scope="col" class="num">change<span class="bd">{short(firstMonth)} to {short(lastComplete)}</span></th></tr>
          </thead>
          <tbody>
            {#each data.trend.rows as r (r.archetype)}
              {@const sp = spark(r)}
              <tr><th scope="row" class="ar">{nm(r.archetype)}</th>
                <td class="sp" use:tip={`${nm(r.archetype)}: ${pct(r.shares[0] ?? 0)}% in ${monthName(firstMonth)}, ${pct(r.shares[lastIdx] ?? 0)}% in ${monthName(lastComplete)}`}><svg
                  class="spark" viewBox="0 0 {SW} {SH}" width={SW} height={SH} role="img"
                  aria-label="{nm(r.archetype)}: {pct(r.shares[0] ?? 0)}% in {monthName(firstMonth)}, {pct(r.shares[lastIdx] ?? 0)}% in {monthName(lastComplete)}"><line
                  class="sb" x1="0" y1={SH - 4} x2={SW} y2={SH - 4} /><polyline class="sl" points={sp.pts} />{#if sp.part}<line
                  class="pl" x1={sp.end.x} y1={sp.end.y} x2={sp.part.x} y2={sp.part.y} /><circle class="pd"
                  cx={sp.part.x} cy={sp.part.y} r="2.5" />{/if}<circle class="se" cx={sp.end.x} cy={sp.end.y} r="3" /></svg></td>
                {#each r.shares as v, i (i)}
                  {#if months[i]?.partial}
                    <td class="num pt" use:tip={`${nm(r.archetype)}, ${monthName(months[i].month, true)} so far: ${pct(v)}% of ${months[i].decks.toLocaleString()} decks`}>{pct(v)}%</td>
                  {:else}
                    <td class="num sh" class:oldmo={i < lastIdx} style="--m:{shade(v)}%"
                        use:tip={`${nm(r.archetype)}, ${monthName(months[i]?.month ?? '', true)}: ${pct(v)}% of ${(months[i]?.decks ?? 0).toLocaleString()} decks`}>{pct(v)}%</td>
                  {/if}
                {/each}
                {#if r.change == null}
                  <td class="num ch">—</td>
                {:else}
                  {@const d = dir(r.change)}
                  <td class="num ch" class:ri={d > 0} class:fa={d < 0} style="--m:{strength(r.change)}%"
                      use:tip={`${nm(r.archetype)}: ${WAY[d]} ${Math.abs(r.change * 100).toFixed(1)} points from ${monthName(firstMonth)} to ${monthName(lastComplete)}`}
                    ><span aria-hidden="true">{GLYPH[d]}</span><span class="vh">{WAY[d]}</span>
                    {Math.abs(r.change * 100).toFixed(1)}<span class="u">&nbsp;pts</span></td>
                {/if}
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </section>
  {/if}

  {#if data.staples.length}
    <section class="layer">
      <div class="layerhead kind-field"><h2>What the field plays</h2><Info bind:open={staplesWhy}
        controls="sb-staples-why" /><span class="line"></span>
        <span class="n">maindeck, lands excluded</span></div>
      <div class="infonote" id="sb-staples-why" hidden={!staplesWhy}>
        <p>Every deck runs lands, so lands are excluded — otherwise this
          is a basic-land census.{#if rated}{' '}“In winning decks” is the share of the
          {data.winner_pool.toLocaleString()} decks with a <em>strictly</em> winning record
          that run the card — compare it with the share beside it. A 3-3 finish is not
          counted, and decks whose result never parsed are left out entirely.{/if}</p></div>
      <p class="headline sm">{staplesHeadline(data.staples)}</p>
      <div class="tblwrap">
        <table>
          <!-- No "in winning decks" where no result was published: a column
               of dashes on every row (Historic), the same noise as above. -->
          <thead><tr><th>card</th><th class="num">copies</th>
            <th class="num">share</th>{#if rated}<th class="num">in winning decks</th>{/if}</tr></thead>
          <tbody>
            {#each data.staples as c (c.name)}
              <tr><td>{#if c.oracle_id}<button type="button" class="cardlink" aria-haspopup="dialog"
                    onclick={e => openCard(data?.staples ?? [], c.name, e)}>{c.name}</button>{:else}{c.name}{/if}</td>
                <td class="num">{c.avg_copies.toFixed(1)}</td>
                <td class="num">{pct(c.share)}%</td>
                {#if rated}<td class="num">{c.win_share == null ? '—' : pct(c.win_share) + '%'}</td>{/if}
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </section>
  {/if}

  <section class="layer">
    <div class="layerhead kind-field"><h2>What sideboards want</h2><Info bind:open={demandWhy}
      controls="sb-demand-why" /><span class="line"></span>
      <span class="n">share of role-tagged slots</span></div>
    <div class="infonote" id="sb-demand-why" hidden={!demandWhy}>
      <p>Weighted by copies, so four Leylines count four times. A card with
        several roles counts under each, so the column does not sum to 100%.</p></div>
    <p class="headline sm">{demandHeadline(data.demand.roles)}</p>
    <Shares rows={data.demand.roles} valueKey="slots" labelKey="role" unit="slots" />
  </section>

  <section class="layer">
    <div class="layerhead"><h2>Cards you could run</h2><span class="line"></span>
      <span class="n">tap the colours your deck plays</span></div>
    {#if data.plan.groups.length}<p class="headline sm">{planHeadline(data.plan.groups)}</p>{/if}
    <!-- The pips are TOGGLES. Unlabelled, five filled circles looked exactly
         like the static colour pips on every deck tile, and the aside --
         "castable in your colours" -- read as if the page already knew your
         deck, so nothing suggested pressing them (first-look L12). -->
    <form class="controls" onsubmit={e => e.preventDefault()}>
      <span class="pickword" id="pick-label">Show cards castable in:</span>
      <span class="colorpick" role="group" aria-labelledby="pick-label">
        {#each 'WUBRG'.split('') as c (c)}
          <label class="cbox" data-c={c} style="--c:{COLOR[c]}">
            <input type="checkbox" checked={colors.includes(c)} onchange={() => toggle(c)} />
            <span>{c}</span>
          </label>
        {/each}
      </span>
      <span class="summary">{plural(data.plan.groups.length, 'role')} ·
        {Math.round(data.plan.coverage * 100)}% of slots role-tagged</span>
    </form>
    {#each showAll ? data.plan.groups : data.plan.groups.slice(0, 8) as g (g.role)}
      <div class="upblock">
        <!-- The role name links to its own definition: this page and /corpus
             carry the same taxonomy and nothing joined them (5a finding 23). -->
        <!-- "of sideboard slots", not "of the field": the figure is
             `sideboard.role_demand`'s slots / role-tagged slots, so 26.7%
             counterspell read as "27% of decks bring counterspells" (first-look
             B3). It is the same number "What sideboards want" draws above. -->
        <h3><a href="/corpus/{g.role}" use:link>{roleName(g.role)}</a>
          <span class="dbstats">{(g.share * 100).toFixed(1)}% of sideboard slots</span></h3>
        <ul class="cards">
          {#each g.cards as c (c.name)}
            <li class="crow"><button type="button" class="cardopen" aria-haspopup="dialog"
                onclick={e => openCard(g.cards, c.name, e)}><span class="cname">{c.name}</span>
              <span class="price">{c.slots.toLocaleString()} slots</span></button></li>
          {/each}
        </ul>
      </div>
    {/each}
    {#if data.plan.groups.length > 8 && !showAll}
      <button class="listtoggle btn" style="border:0"
              onclick={() => (showAll = true)}>Show all {data.plan.groups.length} roles</button>
    {/if}
  </section>

  {#if !data.matchups.usable && data.matchups.matches}
    <p class="changes"><b>No matchup win rates.</b> {matchnote} These are
      tournament results from the public decklist archive, ingested every
      morning, so the pairings fill in as more events are played.</p>
  {:else if !data.matchups.usable}
    <!-- No match was ever recorded (Historic's lists carry no results), so
         "the pairings fill in as more events are played" was not true. -->
    <p class="changes"><b>No matchup win rates.</b> This field's results aren't
      published, only its decklists, so there are no matches to count.</p>
  {/if}
  {#if picked}
    <FieldList format={fmt} archetype={picked.archetype} share={picked.share}
               onClose={() => (picked = null)} />
  {/if}
  {#if viewing}
    <CardModal cards={viewing.cards} index={viewing.i} group="card" rolesLabel="What it does"
               onIndex={i => viewing && (viewing = { ...viewing, i })}
               onClose={closedCard} />
  {/if}
{:else if failed}
  <State kind="failed" text="Couldn't reach Whetstone."
         action={{ label: 'Try again', onclick: retry }} />
{:else}
  <State kind="loading" text="Reading the field…" />
{/if}
