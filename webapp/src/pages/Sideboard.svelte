<script lang="ts">
  import { get } from '../lib/api'
  import { route, setParams } from '../lib/router.svelte'
  import { COLOR, nice, plural } from '../lib/util'
  import Shares from '../components/Shares.svelte'

  let data = $state<any | null>(null)
  let showAll = $state(false)
  const fmt = $derived(route.params.get('fmt') ?? 'modern')
  const colors = $derived(route.params.get('colors') ?? 'WUBRG')

  $effect(() => {
    document.title = `${fmt} sideboard · Whetstone`
    get(`/api/sideboard?fmt=${fmt}&colors=${colors}`).then(d => (data = d))
  })

  function toggle(c: string) {
    const next = 'WUBRG'.split('').filter(x =>
      x === c ? !colors.includes(x) : colors.includes(x)).join('')
    setParams({ colors: next || 'WUBRG' })
  }
</script>

{#if data}
  <header class="pagehead">
    <p class="eyebrow"><span>metagame</span></p>
    <h1 class="title">{fmt[0].toUpperCase() + fmt.slice(1)}</h1>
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
    <Shares rows={data.field} valueKey="decks" labelKey="archetype" unit="decks" />
    <p class="note">Shares are of every deck in the format. Piles that matched no
      archetype definition are bucketed as “&lt;Colour&gt; Unknown”, marked ?, and
      ranked in rather than dropped — which is why these sum to less than 100%.</p>
  </section>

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
