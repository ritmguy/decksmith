<script lang="ts">
  import { get } from '../lib/api'
  import { link, withUser } from '../lib/router.svelte'
  import { nice } from '../lib/util'
  import State from '../components/State.svelte'
  import type { RoleScore } from '../lib/types'

  let data = $state<any | null>(null)
  let failed = $state(false)
  let tries = $state(0)
  $effect(() => {
    document.title = 'corpus · Whetstone'
    tries                        // read, so `retry()` re-runs the fetch
    failed = false       // `data` is KEPT across a refetch: nulling it unmounted
                         // the role page's search input mid-keystroke and took
                         // the caret with it. The catch nulls it instead, so a
                         // failure still reaches the failed state.
    get('/api/corpus').then(d => (data = d)).catch(() => { data = null; failed = true })
  })
  const retry = () => tries++

  const sorted = $derived(data
    ? [...data.roles].sort((a: RoleScore, b: RoleScore) => (a.f1 ?? 2) - (b.f1 ?? 2)) : [])
  const unscorable = $derived(data
    ? data.roles.filter((r: RoleScore) => r.post_baseline)
        .map((r: RoleScore) => nice(r.role)).join(', ') : '')

  // The payload carries `micro_f1` but not the precision and recall it was
  // computed from -- `evaluate.score` returns all three and `role_summary`
  // keeps one. Summing the per-role cells reproduces the server's own micro
  // arithmetic exactly (tp = support - fn): 0.908161308877101 both ways on
  // v18, checked against the live payload. Precision and recall are the two
  // numbers a reader can actually be told the meaning of; F1 is only their
  // balance, so showing the balance alone explained nothing (5a finding 12).
  const micro = $derived.by(() => {
    if (!data) return { p: 0, r: 0 }
    let tp = 0, fp = 0, fn = 0
    for (const r of data.roles) { tp += r.support - r.fn; fp += r.fp; fn += r.fn }
    return { p: tp + fp ? tp / (tp + fp) : 0, r: tp + fn ? tp / (tp + fn) : 0 }
  })
  const pc = (n: number) => Math.round(n * 100) + '%'
</script>

{#if data}
  <header class="pagehead">
    <p class="eyebrow"><span>annotations</span><span class="sep">/</span><span>v{data.version}</span></p>
    <h1 class="title plain">Corpus</h1>
  </header>

  <dl class="stats">
    <div class="stat"><dt>cards</dt><dd>{data.cards.toLocaleString()}</dd></div>
    <div class="stat"><dt>judged by hand</dt>
      <dd>{data.overlap.toLocaleString()}<span class="base">the scoring overlap</span></dd></div>
    <div class="stat"><dt>precision</dt>
      <dd>{micro.p.toFixed(3)}<span class="base">when the run says yes</span></dd></div>
    <div class="stat"><dt>recall</dt>
      <dd>{micro.r.toFixed(3)}<span class="base">of what a human tagged</span></dd></div>
    <div class="stat"><dt>micro F1</dt>
      <dd>{data.micro_f1.toFixed(3)}<span class="base">vs the hand baseline</span></dd></div>
    <div class="stat"><dt>exact match</dt>
      <dd>{Math.round(data.exact * 100)}%<span class="base">whole-card role sets</span></dd></div>
  </dl>

  <!-- Four statistics with no definition anywhere in the app, shown to a pod
       of Magic players (5a finding 12). The plain reading is the reassuring
       one and the page never said it. -->
  <p class="gloss">When the run says a card has a role, the hand pass agrees
    {pc(micro.p)} of the time — that is <b>precision</b>. It catches {pc(micro.r)}
    of what the hand pass tagged — that is <b>recall</b>. <b>F1</b> is the balance
    of those two, and <b>exact match</b> is stricter than any of them: the share
    of cards where the run's whole set of roles matched the hand pass, not just
    one role on the card.</p>

  <!-- Nothing refreshes itself unless the cron service is running, and the
       failure mode is silent: numbers keep rendering, they are just older than
       they look. `printings` carries PRICES, so a stale row here is why an
       upgrade costs what it says it costs. -->
  {#if data.freshness?.length}
    <section class="layer">
      <div class="layerhead"><h2>Sources</h2><span class="line"></span>
        <span class="n">when each last refreshed</span></div>
      <div class="upblock">
        {#each data.freshness as f (f.source)}
          <div class="rolerow freshrow" class:stale={f.stale}>
            <span class="rname">{f.source}</span>
            <!-- `.frows`, not `.rn`: the phone rule at app.css:280 hides
                 `.freshrow .rn`, which dropped the row COUNT — the only
                 measurement in the row — and kept the age (5a finding 22).
                 Outside that selector the count survives, and the row folds
                 to two lines on a phone rather than losing a column. -->
            <span class="frows">{f.rows ? f.rows.toLocaleString() : ''}</span>
            <span class="fage">
              {#if f.last}
                {f.age_days < 1 ? 'today' : `${f.age_days}d ago`}
              {:else}
                never recorded
              {/if}
            </span>
            <span class="flimit">{f.limit_days ? `want ≤ ${f.limit_days}d` : ''}</span>
          </div>
        {/each}
      </div>
      <p class="note">Refreshed by the <code>cron</code> service in the
        container (America/New_York). “never recorded” means the source has not
        run since it began logging — not that it has no data.</p>
    </section>
  {/if}

  <section class="layer">
    <div class="layerhead"><h2>Roles</h2><span class="line"></span>
      <span class="n">agreement with the hand pass</span></div>
    <div class="upblock">
      {#each sorted as r (r.role)}
        <a class="rolerow" href={withUser(`/corpus/${r.role}`)} use:link>
          <!-- `nice()`, because Command Zone humanises this same taxonomy one
               click away and the two pages were calling one role two names
               (5a finding 11). The KEY still travels in the href. -->
          <span class="rname">{nice(r.role)}</span>
          <span class="rn">{r.count.toLocaleString()}</span>
          {#if r.scored}
            <span class="f1bar" class:weak={r.f1 < 0.85}>
              <span class="f1fill" style="width:{Math.round(r.f1 * 1000) / 10}%"></span></span>
            <span class="f1n" class:weak={r.f1 < 0.85}>{r.f1.toFixed(2)}</span>
          {:else}
            <span class="f1bar none" title="not measurable"></span>
            <span class="f1n unscored">n/a</span>
          {/if}
        </a>
      {/each}
    </div>
    <p class="note">Agreement with the hand pass, not correctness. A role the
      baseline predates — {unscorable} — cannot be scored at all: the baseline
      never ruled on it, so every card a run tags counts as a false positive by
      construction.</p>
  </section>
{:else if failed}
  <State kind="failed" text="Couldn't reach the engine."
         action={{ label: 'Try again', onclick: retry }} />
{:else}
  <State kind="loading" text="Reading the corpus…" />
{/if}
