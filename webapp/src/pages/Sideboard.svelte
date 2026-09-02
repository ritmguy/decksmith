<script lang="ts">
  import { get } from '../lib/api'
  import { route, setParams } from '../lib/router.svelte'
  import { COLOR, arch, nice, plural, titleCase } from '../lib/util'
  import Shares from '../components/Shares.svelte'

  // The constructed metagame. Commander is NOT here and must not arrive: it
  // has no sideboard and no tournament field, and it has its own page.
  let data = $state<any | null>(null)
  let showAll = $state(false)
  const fmt = $derived(route.params.get('fmt') ?? 'modern')
  const colors = $derived(route.params.get('colors') ?? 'WUBRG')

  $effect(() => {
    document.title = `${fmt} metagame · Whetstone`
    get(`/api/sideboard?fmt=${fmt}&colors=${colors}`).then(d => (data = d))
  })

  function toggle(c: string) {
    const next = 'WUBRG'.split('').filter(x =>
      x === c ? !colors.includes(x) : colors.includes(x)).join('')
    setParams({ colors: next || 'WUBRG' })
  }

  const pct = (n: number) => (n * 100).toFixed(1)
</script>

{#if data}
  <header class="pagehead">
    <p class="eyebrow"><span>metagame</span></p>
    <h1 class="title">{titleCase(fmt)}</h1>
    <!-- Bare, not wrapped in `.controls`: that panel is sized for a row of
         inputs and draws a mostly-empty box around two links. -->
    <span class="views">
      {#each data.formats as f (f)}
        <a href="#top" aria-current={f === fmt ? 'true' : 'false'}
           onclick={e => { e.preventDefault(); setParams({ fmt: f }) }}>{f}</a>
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
    <div class="sharehead" aria-hidden="true">
      <span>archetype</span><span></span><span>share</span><span>win rate</span>
    </div>
    <Shares rows={data.field} valueKey="decks" labelKey="archetype"
            unit="decks" rateKey="win_rate" />
    <p class="note">Shares are of every deck in the format. Piles that matched no
      archetype definition are bucketed as “&lt;Colour&gt; Unknown”, marked ?, and
      ranked in rather than dropped — which is why these sum to less than 100%.
      Win rate is the share of that archetype's decks with a winning record.</p>
  </section>

  {#if data.trend.months.length > 1}
    <section class="layer">
      <div class="layerhead"><h2>How it is moving</h2><span class="line"></span>
        <span class="n">share by month</span></div>
      <div class="tblwrap">
        <table class="trend">
          <thead>
            <tr><th>archetype</th>
              {#each data.trend.months as m (m.month)}<th class="num">{m.month}</th>{/each}
              <th class="num">change</th></tr>
            <!-- The denominator travels with the shares: 16% of 1,235 decks is
                 not the same claim as 16% of 3,710. -->
            <tr class="subhead"><td></td>
              {#each data.trend.months as m (m.month)}
                <td class="num">n={m.decks.toLocaleString()}</td>{/each}
              <td></td></tr>
          </thead>
          <tbody>
            {#each data.trend.rows as r (r.archetype)}
              <tr><td>{nice(arch(r.archetype))}</td>
                {#each r.shares as s, i (i)}<td class="num">{pct(s)}%</td>{/each}
                <td class="num delta">{r.change >= 0 ? '+' : '−'}{Math.abs(r.change * 100).toFixed(1)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
      <p class="note">The biggest {plural(data.trend.rows.length, 'archetype')} overall,
        by share of the decks that matched a definition in each month — so a column
        sums to 100% across the whole field, not across these rows.</p>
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
        <h3>{nice(g.role)} <span style="color:var(--ink-3)">{(g.share * 100).toFixed(1)}% of the field</span></h3>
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
    <p class="changes"><b>No matchup win rates.</b> {data.matchups.note}</p>
  {/if}
{/if}
