<script lang="ts">
  import { get } from '../lib/api'
  import { link, withUser, route, setParams } from '../lib/router.svelte'
  import Mana from '../components/Mana.svelte'

  let { role }: { role: string } = $props()
  let data = $state<any | null>(null)

  const view = $derived(route.params.get('view') ?? 'all')
  const q = $derived(route.params.get('q') ?? '')
  const offset = $derived(Number(route.params.get('offset') ?? 0))

  let timer: ReturnType<typeof setTimeout>
  function typed(e: Event) {
    clearTimeout(timer)
    const v = (e.target as HTMLInputElement).value
    timer = setTimeout(() => setParams({ q: v, offset: null }), 350)
  }

  $effect(() => {
    document.title = `${role} · corpus · Whetstone`
    const p = new URLSearchParams({ view, offset: String(offset) })
    if (q) p.set('q', q)
    get(`/api/corpus/${encodeURIComponent(role)}?${p}`).then(d => (data = d))
  })

  const VIEWS = [['all', 'tagged'], ['fp', 'disputed'], ['fn', 'missed']]
  const HINTS: Record<string, string> = {
    fp: 'run says yes, the hand pass judged the card and said no',
    fn: 'the hand pass says yes, the run does not',
    all: 'every card carrying the role',
  }
</script>

{#if data}
  <header class="pagehead">
    <p class="eyebrow"><a href={withUser('/corpus')} use:link>corpus</a></p>
    <h1 class="title">{role}</h1>
  </header>

  <p class="defn">{data.definition}</p>

  {#if data.summary}
    <dl class="stats">
      <div class="stat"><dt>tagged</dt><dd>{data.summary.count.toLocaleString()}</dd></div>
      <div class="stat"><dt>baseline</dt>
        <dd>{data.summary.baseline}<span class="base">hand-annotated</span></dd></div>
      <div class="stat"><dt>precision</dt>
        <dd>{data.summary.scored ? data.summary.precision.toFixed(2) : 'n/a'}
          <span class="base">{data.summary.fp} disputed</span></dd></div>
      <div class="stat"><dt>recall</dt>
        <dd>{data.summary.scored ? data.summary.recall.toFixed(2) : 'n/a'}
          <span class="base">{data.summary.fn} missed</span></dd></div>
    </dl>
  {/if}

  <section class="layer">
    <div class="layerhead"><h2>Cards</h2><span class="line"></span>
      <span class="n">{data.total.toLocaleString()} matching</span></div>

    <form class="controls" onsubmit={e => e.preventDefault()}>
      <span class="views">
        {#each VIEWS as [v, label] (v)}
          <a href="#top" aria-current={view === v ? 'true' : 'false'}
             onclick={e => { e.preventDefault(); setParams({ view: v, offset: null }) }}>{label}</a>
        {/each}
      </span>
      <label>text contains
        <input type="search" value={q} placeholder="e.g. sacrifice this"
               style="width:13rem" oninput={typed} />
      </label>
      <span class="summary">{HINTS[view]}</span>
    </form>

    {#if data.cards.length}
      <div class="upblock">
        {#each data.cards as c (c.name)}
          <div class="cardrow">
            <div class="cardhead">
              <span class="cname">{c.name}</span>
              <span class="price"><Mana cost={c.mana_cost} /></span>
              <span class="tag">{c.type_line}</span>
            </div>
            {#if c.roles?.length}<p class="note">{c.roles.join(' · ')}</p>{/if}
            <p class="oracle">{c.oracle_text || '(no rules text)'}</p>
          </div>
        {/each}
      </div>
      {#if data.total > data.limit}
        <div class="runs">
          {#if offset > 0}
            <a href="#top" onclick={e => { e.preventDefault(); setParams({ offset: String(Math.max(0, offset - data.limit)) }) }}>← previous</a>
          {/if}
          <span class="tlabel">{offset + 1}–{Math.min(offset + data.limit, data.total)} of {data.total.toLocaleString()}</span>
          {#if offset + data.limit < data.total}
            <a href="#top" onclick={e => { e.preventDefault(); setParams({ offset: String(offset + data.limit) }) }}>next →</a>
          {/if}
        </div>
      {/if}
    {:else}
      <div class="empty"><p>Nothing matches.</p></div>
    {/if}
  </section>
{/if}
