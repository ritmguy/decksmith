<script lang="ts">
  import { get } from '../lib/api'
  import { link, withUser, route, setParams } from '../lib/router.svelte'
  import { COLOR, arch, nice, plural, titleCase } from '../lib/util'
  import Shares from '../components/Shares.svelte'
  import State from '../components/State.svelte'
  import type { SideboardPayload, TrendMonth } from '../lib/types'

  // The constructed metagame. Commander is NOT here and must not arrive: it
  // has no sideboard and no tournament field, and it has its own page.
  let data = $state<SideboardPayload | null>(null)
  let failed = $state(false)
  let tries = $state(0)
  let showAll = $state(false)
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
    <div class="stat"><dt>annotated</dt>
      <dd>{Math.round(data.demand.coverage * 100)}%<span class="base">of those slots</span></dd></div>
    <div class="stat"><dt>archetypes</dt>
      <dd>{data.field.length}<span class="base">shown</span></dd></div>
    <div class="stat"><dt>matches</dt>
      <dd>{data.matchups.matches}<span class="base">{data.matchups.pairings} pairings</span></dd></div>
  </dl>

  <section class="layer">
    <div class="layerhead"><h2>The field</h2><span class="line"></span>
      <span class="n">who you'll sit across from</span></div>
    <!-- "WIN RATE" was never a win rate, and every player read 45% as "loses
         more than half" when the truth is closer to the opposite (5a finding
         23). The column counts DECKS with a winning record. -->
    <div class="sharehead" aria-hidden="true">
      <span>archetype</span><span></span><span>share</span><span>winning records</span>
    </div>
    <Shares rows={data.field} valueKey="decks" labelKey="archetype"
            unit="decks" rateKey="win_rate" />
    <p class="note">Shares are of every deck in the format. Piles that matched no
      archetype definition are bucketed as “&lt;Colour&gt; Unknown”, marked ?, and
      ranked in rather than dropped — which is why these sum to less than 100%.
      Winning records is the share of that archetype's decks that finished with a
      winning record — decks, not games.</p>
  </section>

  {#if data.trend.months.length > 1}
    <section class="layer">
      <div class="layerhead"><h2>How it is moving</h2><span class="line"></span>
        <span class="n">share by month</span></div>
      <div class="tblwrap">
        <table class="trend">
          <thead>
            <tr><th>archetype</th>
              {#each data.trend.months as m, i (m.month)}
                <th class="num" class:partial={m.partial} class:oldmo={i < data.trend.months.length - 2}>{m.month}{#if m.partial}<span class="todate">to date</span>{/if}</th>
              {/each}
              <th class="num">change</th></tr>
            <!-- The denominator travels with the shares: 16% of 1,235 decks is
                 not the same claim as 16% of 3,710. -->
            <tr class="subhead"><td></td>
              {#each data.trend.months as m, i (m.month)}
                <td class="num" class:partial={m.partial} class:oldmo={i < data.trend.months.length - 2}>{m.decks.toLocaleString()} decks</td>{/each}
              <td></td></tr>
          </thead>
          <tbody>
            {#each data.trend.rows as r (r.archetype)}
              <tr><td>{nice(arch(r.archetype))}</td>
                {#each r.shares as s, i (i)}
                  <td class="num" class:partial={data.trend.months[i]?.partial} class:oldmo={i < data.trend.months.length - 2}>{pct(s)}%</td>{/each}
                <td class="num delta">{r.change == null ? '—'
                  : (r.change >= 0 ? '+' : '−') + Math.abs(r.change * 100).toFixed(1)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
      <p class="note">The biggest {plural(data.trend.rows.length, 'archetype')} overall,
        by share of the decks that matched a definition in each month — so a column
        sums to 100% across the whole field, not across these rows.
        <span class="phoneonly">Only the last two months and the change fit on a phone; earlier months show on a wider screen.</span>
        {#if partialMonth}{partialMonth} is greyed because it is still filling:
          the change is measured to {lastComplete}, the last complete month.
        {/if}</p>
    </section>
  {/if}

  {#if data.staples.length}
    <section class="layer">
      <div class="layerhead"><h2>What the field plays</h2><span class="line"></span>
        <span class="n">maindeck, lands excluded</span></div>
      <div class="tblwrap">
        <table>
          <thead><tr><th>card</th><th class="num">copies</th>
            <th class="num">share</th><th class="num">winners</th></tr></thead>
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
      <p class="note">Every deck runs lands, so lands are excluded — otherwise this
        is a basic-land census. “Winners” is the {data.winner_pool.toLocaleString()}
        decks with a <em>strictly</em> winning record, so a 3-3 finish is not counted
        and decks whose result never parsed are left out entirely.</p>
    </section>
  {/if}

  <section class="layer">
    <div class="layerhead"><h2>What sideboards want</h2><span class="line"></span>
      <span class="n">share of annotated slots</span></div>
    <Shares rows={data.demand.roles} valueKey="slots" labelKey="role" unit="slots" />
    <p class="note">Weighted by copies, so four Leylines count four times. A card with
      several roles counts under each, so the column does not sum to 100%.</p>
  </section>

  <section class="layer">
    <div class="layerhead"><h2>Cards you could run</h2><span class="line"></span>
      <span class="n">castable in your colours</span></div>
    <form class="controls" onsubmit={e => e.preventDefault()}>
      <span class="colorpick">
        {#each 'WUBRG'.split('') as c (c)}
          <label class="cbox" data-c={c} style="--c:{COLOR[c]}">
            <input type="checkbox" checked={colors.includes(c)} onchange={() => toggle(c)} />
            <span>{c}</span>
          </label>
        {/each}
      </span>
      <span class="summary">{plural(data.plan.groups.length, 'role')} ·
        {Math.round(data.plan.coverage * 100)}% of slots annotated</span>
    </form>
    {#each showAll ? data.plan.groups : data.plan.groups.slice(0, 8) as g (g.role)}
      <div class="upblock">
        <!-- The role name links to its own definition: this page and /corpus
             carry the same taxonomy and nothing joined them (5a finding 23). -->
        <h3><a href={withUser(`/corpus/${g.role}`)} use:link>{nice(g.role)}</a>
          <span style="color:var(--ink-3)">{(g.share * 100).toFixed(1)}% of the field</span></h3>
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
  <State kind="failed" text="Couldn't reach the engine."
         action={{ label: 'Try again', onclick: retry }} />
{:else}
  <State kind="loading" text="Reading the field…" />
{/if}
