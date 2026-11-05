<script lang="ts">
  import { get } from '../lib/api'
  import { link, route, setParams } from '../lib/router.svelte'
  import { COLOR, arch, nice, plural, titleCase } from '../lib/util'
  import { roleName } from '../lib/roles'
  import Shares from '../components/Shares.svelte'
  import State from '../components/State.svelte'
  import HelpLink from '../components/HelpLink.svelte'
  import Info from '../components/Info.svelte'
  import type { SideboardPayload, TrendMonth } from '../lib/types'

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
  const toTop = () => window.scrollTo({ top: 0 })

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

  // The engine's note ends in a shell command (`sideboard.py`), which is right
  // for the CLI and wrong in a browser for a pod of Magic players (5a finding
  // 11). Any sentence carrying a backtick is dropped and the same fact is said
  // in English below it -- the data arrives on its own, nobody has to type
  // anything.
  const matchnote = $derived(String(data?.matchups?.note ?? '')
    .split(/(?<=\.)\s+/).filter(s => !s.includes('`')).join(' ')
    .replace(/^./, c => c.toUpperCase()))
</script>

{#if data}
  <header class="pagehead">
    <p class="eyebrow"><span>metagame</span></p>
    <h1 class="title plain">{titleCase(fmt)}</h1>
    <!-- What the page is FOR, where Command Zone says it. The nav says
         "Sideboard", the eyebrow "metagame" and the title "Modern", and not one
         of the three said this page never looks at your deck (first-look L13). -->
    <p class="meta">The Modern and Standard tournament field: who you'll face,
      what's winning, and what sideboards bring in.</p>
    <!-- Bare, not wrapped in `.controls`: that panel is sized for a row of
         inputs and draws a mostly-empty box around two links. -->
    <span class="views">
      {#each data.formats as f (f)}
        <a href="#top" aria-current={f === fmt ? 'true' : 'false'}
           onclick={e => { e.preventDefault()
                             // Clear the old spelling, or a bookmarked `fmt`
                             // would sit in the URL contradicting `format`.
                             setParams({ format: f, fmt: null }); toTop() }}>{f}</a>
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
    <div class="stat"><dt>matches</dt>
      <dd>{data.matchups.matches}<span class="base">{data.matchups.pairings} pairings</span></dd></div>
  </dl>

  <section class="layer">
    <div class="layerhead"><h2>The field</h2><Info bind:open={fieldWhy}
      controls="sb-field-why" /><span class="line"></span>
      <span class="n">who you'll sit across from</span></div>
    <div class="infonote" id="sb-field-why" hidden={!fieldWhy}>
      <p>Shares are of every deck in the format. Piles that matched no
        archetype definition are bucketed as “&lt;Colour&gt; Unknown”, marked ?, and
        ranked in rather than dropped — which is why these sum to less than 100%.
        Winning records is the share of that archetype's decks that finished with a
        winning record — decks, not games.</p></div>
    <!-- "WIN RATE" was never a win rate, and every player read 45% as "loses
         more than half" when the truth is closer to the opposite (5a finding
         23). The column counts DECKS with a winning record. -->
    <div class="sharehead" aria-hidden="true">
      <span>archetype</span><span></span><span>share</span><span>winning records</span>
    </div>
    <Shares rows={data.field} valueKey="decks" labelKey="archetype"
            unit="decks" rateKey="win_rate" />
  </section>

  {#if data.trend.months.length > 1}
    <section class="layer">
      <div class="layerhead"><h2>How it is moving</h2><Info bind:open={trendWhy}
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
          <span class="phoneonly">Only the last two months and the change fit on a phone, so the
            change starts from a month you can't see here; earlier months show on a wider screen.</span>
          {#if partialMonth}{partialMonth} is greyed because it is still filling,
            which is why the change stops at {lastComplete}, the last complete month.
          {/if}{' '}<HelpLink at="sideboard-how-it-is-moving" /></p></div>
      <div class="tblwrap">
        <table class="trend">
          <thead>
            <tr><th>archetype</th>
              {#each data.trend.months as m, i (m.month)}
                <th class="num" class:partial={m.partial} class:oldmo={i < data.trend.months.length - 2}>{m.month}{#if m.partial}<span class="todate">to date</span>{/if}</th>
              {/each}
              <th class="num">change<span class="todate">since {firstMonth}</span></th></tr>
            <!-- The denominator travels with the shares: 16% of 1,235 decks is
                 not the same claim as 16% of 3,710. -->
            <tr class="subhead"><td></td>
              {#each data.trend.months as m, i (m.month)}
                <td class="num" class:partial={m.partial} class:oldmo={i < data.trend.months.length - 2}>{m.decks.toLocaleString()} decks</td>{/each}
              <td class="num">to {lastComplete}</td></tr>
          </thead>
          <tbody>
            {#each data.trend.rows as r (r.archetype)}
              <tr><td>{nice(arch(r.archetype))}</td>
                {#each r.shares as s, i (i)}
                  <td class="num" class:partial={data.trend.months[i]?.partial} class:oldmo={i < data.trend.months.length - 2}>{pct(s)}%</td>{/each}
                <td class="num delta">{r.change == null ? '—'
                  : (r.change >= 0 ? '+' : '−') + Math.abs(r.change * 100).toFixed(1) + ' pts'}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </section>
  {/if}

  {#if data.staples.length}
    <section class="layer">
      <div class="layerhead"><h2>What the field plays</h2><Info bind:open={staplesWhy}
        controls="sb-staples-why" /><span class="line"></span>
        <span class="n">maindeck, lands excluded</span></div>
      <div class="infonote" id="sb-staples-why" hidden={!staplesWhy}>
        <p>Every deck runs lands, so lands are excluded — otherwise this
          is a basic-land census. “In winning decks” is the share of the
          {data.winner_pool.toLocaleString()} decks with a <em>strictly</em> winning record
          that run the card — compare it with the share beside it. A 3-3 finish is not
          counted, and decks whose result never parsed are left out entirely.</p></div>
      <div class="tblwrap">
        <table>
          <thead><tr><th>card</th><th class="num">copies</th>
            <th class="num">share</th><th class="num">in winning decks</th></tr></thead>
          <tbody>
            {#each data.staples as c (c.name)}
              <tr><td>{c.name}</td>
                <td class="num">{c.avg_copies.toFixed(1)}</td>
                <td class="num">{pct(c.share)}%</td>
                <td class="num">{c.win_share == null ? '—' : pct(c.win_share) + '%'}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </section>
  {/if}

  <section class="layer">
    <div class="layerhead"><h2>What sideboards want</h2><Info bind:open={demandWhy}
      controls="sb-demand-why" /><span class="line"></span>
      <span class="n">share of role-tagged slots</span></div>
    <div class="infonote" id="sb-demand-why" hidden={!demandWhy}>
      <p>Weighted by copies, so four Leylines count four times. A card with
        several roles counts under each, so the column does not sum to 100%.</p></div>
    <Shares rows={data.demand.roles} valueKey="slots" labelKey="role" unit="slots" />
  </section>

  <section class="layer">
    <div class="layerhead"><h2>Cards you could run</h2><span class="line"></span>
      <span class="n">tap the colours your deck plays</span></div>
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
          <span style="color:var(--ink-3)">{(g.share * 100).toFixed(1)}% of sideboard slots</span></h3>
        <ul class="cards">
          {#each g.cards as c (c.name)}
            <li><span class="cname">{c.name}</span>
              <span class="price">{c.slots.toLocaleString()} slots</span></li>
          {/each}
        </ul>
      </div>
    {/each}
    {#if data.plan.groups.length > 8 && !showAll}
      <button class="listtoggle btn" style="border:0"
              onclick={() => (showAll = true)}>Show all {data.plan.groups.length} roles</button>
    {/if}
  </section>

  {#if !data.matchups.usable}
    <p class="changes"><b>No matchup win rates.</b> {matchnote} These are
      tournament results from the public decklist archive, ingested every
      morning, so the pairings fill in as more events are played.</p>
  {/if}
{:else if failed}
  <State kind="failed" text="Couldn't reach Whetstone."
         action={{ label: 'Try again', onclick: retry }} />
{:else}
  <State kind="loading" text="Reading the field…" />
{/if}
