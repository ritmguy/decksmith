<script lang="ts">
  import { ApiError, get } from '../lib/api'
  import { link, route, setParams } from '../lib/router.svelte'
  import { nice } from '../lib/util'
  import Mana from '../components/Mana.svelte'
  import State from '../components/State.svelte'

  let { role }: { role: string } = $props()
  let data = $state<any | null>(null)
  let failed = $state(false)
  // A 404 is "no role by that name", not "the engine is down". The server
  // answers an unknown role with 404, and the page used to put that behind
  // "Couldn't reach the engine" with a [ Try again ] that could never work --
  // reached by any band label that was not a role (sweep E9), and by any
  // hand-typed or stale address.
  let missing = $state(false)
  let tries = $state(0)

  const view = $derived(route.params.get('view') ?? 'all')
  const q = $derived(route.params.get('q') ?? '')
  const offset = $derived(Number(route.params.get('offset') ?? 0))

  let timer: ReturnType<typeof setTimeout>
  function typed(e: Event) {
    clearTimeout(timer)
    const v = (e.target as HTMLInputElement).value
    timer = setTimeout(() => setParams({ q: v, offset: null }), 350)
  }

  // `href="#top"` pointed at an id that exists nowhere in the frontend, so the
  // one control that moves you through a 530-card role was inert: measured
  // before and after a click, scrollY stayed at 6611 while 60 cards were
  // swapped underneath the viewport (5a finding 19). The handlers already
  // preventDefault; they just never scrolled.
  const toTop = () => window.scrollTo({ top: 0 })

  $effect(() => {
    document.title = `${nice(role)} · corpus · Whetstone`
    tries                        // read, so `retry()` re-runs the fetch
    const p = new URLSearchParams({ view, offset: String(offset) })
    if (q) p.set('q', q)
    failed = false       // `data` is KEPT across a refetch: nulling it unmounted
                         // the role page's search input mid-keystroke and took
                         // the caret with it. The catch nulls it instead, so a
                         // failure still reaches the failed state.
    missing = false
    get(`/api/corpus/${encodeURIComponent(role)}?${p}`)
      .then(d => (data = d))
      .catch(e => {
        data = null
        if (e instanceof ApiError && e.status === 404) missing = true
        else failed = true
      })
  })
  const retry = () => tries++

  // The role page has always been given precision and recall; F1 is their
  // balance and is computed the same way everywhere else in the codebase, so
  // it is derived here rather than required -- if a future `summary` stops
  // carrying `f1`, the page still shows all three (2pr / (p+r)).
  const f1 = $derived.by(() => {
    const s = data?.summary
    if (!s?.scored) return null
    if (s.f1 != null) return s.f1
    return s.precision && s.recall
      ? 2 * s.precision * s.recall / (s.precision + s.recall) : null
  })
  const pc = (n: number) => Math.round(n * 100) + '%'

  const VIEWS = [['all', 'tagged'], ['fp', 'disputed'], ['fn', 'missed']]
  const HINTS: Record<string, string> = {
    fp: 'run says yes, the hand pass judged the card and said no',
    fn: 'the hand pass says yes, the run does not',
    all: 'every card carrying the role',
  }
</script>

{#if data}
  <header class="pagehead">
    <p class="eyebrow"><a href="/corpus" use:link>corpus</a></p>
    <h1 class="title plain">{nice(role)}</h1>
  </header>

  <!-- Verbatim, and framed. Rendered bare, the annotator's instruction reads
       as rules text that is inexplicably shouting; named as the instruction it
       is, the CAPS are emphasis in a prompt and the reader is being handed the
       thing to judge (5a finding 13). -->
  <figure class="instruction">
    <figcaption>The exact instruction the annotator was given — judge whether it
      was fair:</figcaption>
    <blockquote class="defn quote">{data.definition}</blockquote>
  </figure>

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
      <div class="stat"><dt>F1</dt>
        <dd>{f1 == null ? 'n/a' : f1.toFixed(2)}
          <span class="base">the two, balanced</span></dd></div>
    </dl>

    <!-- Corpus ranks roles by F1 and this page showed precision and recall and
         no F1, and nothing in the app defined any of the three (5a finding 12).
         Same three numbers, same sentence, both pages. -->
    {#if data.summary.scored}
      <p class="gloss">When the run tags a card <b>{nice(role)}</b>, the hand
        pass agrees {pc(data.summary.precision)} of the time — that is
        <b>precision</b>. It catches {pc(data.summary.recall)} of the cards the
        hand pass tagged {nice(role)} — that is <b>recall</b>. <b>F1</b> is the
        balance of the two. The disputed and missed counts are those same
        disagreements card by card, and the tabs below list them.</p>
    {:else}
      <p class="gloss">This role was added after the hand baseline was drawn, so
        there is nothing to score it against: the baseline never ruled on it,
        and every card the run tags would count as a mistake by construction.</p>
    {/if}
  {/if}

  <section class="layer">
    <div class="layerhead"><h2>Cards</h2><span class="line"></span>
      <span class="n">{data.total.toLocaleString()} matching</span></div>

    <form class="controls" onsubmit={e => e.preventDefault()}>
      <span class="views">
        {#each VIEWS as [v, label] (v)}
          <a href="#top" aria-current={view === v ? 'true' : 'false'}
             onclick={e => { e.preventDefault(); setParams({ view: v, offset: null }); toTop() }}>{label}</a>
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
            <!-- The other roles a card carries are the shortest path to the
                 next definition, and were plain text: the reference pages had
                 no links between them at all (5a finding 23). -->
            {#if c.roles?.length}<p class="note roles">{#each c.roles as rk, i (rk)}{#if i}<span aria-hidden="true">&nbsp;·&nbsp;</span>{/if}<a href="/corpus/{rk}" use:link>{nice(rk)}</a>{/each}</p>{/if}
            <p class="oracle">{c.oracle_text || '(no rules text)'}</p>
          </div>
        {/each}
      </div>
      {#if data.total > data.limit}
        <div class="runs">
          {#if offset > 0}
            <a href="#top" onclick={e => { e.preventDefault(); setParams({ offset: String(Math.max(0, offset - data.limit)) }); toTop() }}>← previous</a>
          {/if}
          <span class="tlabel">{offset + 1}–{Math.min(offset + data.limit, data.total)} of {data.total.toLocaleString()}</span>
          {#if offset + data.limit < data.total}
            <a href="#top" onclick={e => { e.preventDefault(); setParams({ offset: String(offset + data.limit) }); toTop() }}>next →</a>
          {/if}
        </div>
      {/if}
      <!-- A 530-card role is 7,500px a page and there was no way out of the
           bottom of it (5a finding 23). -->
      <div class="runs backto">
        <button type="button" onclick={toTop}>↑ top</button>
        <a href="/corpus" use:link>← corpus</a>
      </div>
    {:else}
      <State kind="empty" text="Nothing matches."
             action={{ label: 'Clear the filter',
                       onclick: () => setParams({ q: null, view: null, offset: null }) }} />
    {/if}
  </section>
{:else if missing}
  <State kind="empty" text="There's no role called “{nice(role)}”."
         action={{ label: 'Every role', href: '/corpus' }}>
    <p class="note">Roles are the jobs a card can do in a deck — ramp, removal,
      card draw. The corpus page lists every one.</p>
  </State>
{:else if failed}
  <State kind="failed" text="Couldn't reach the engine."
         action={{ label: 'Try again', onclick: retry }} />
{:else}
  <State kind="loading" text="Reading the role…" />
{/if}
