<script lang="ts">
  import { get } from '../lib/api'
  import { link, withUser } from '../lib/router.svelte'

  let data = $state<any | null>(null)
  $effect(() => {
    document.title = 'corpus · Whetstone'
    get('/api/corpus').then(d => (data = d))
  })
  const sorted = $derived(data
    ? [...data.roles].sort((a: any, b: any) => (a.f1 ?? 2) - (b.f1 ?? 2)) : [])
  const unscorable = $derived(data
    ? data.roles.filter((r: any) => r.post_baseline).map((r: any) => r.role).join(', ') : '')
</script>

{#if data}
  <header class="pagehead">
    <p class="eyebrow"><span>annotations</span><span class="sep">/</span><span>v{data.version}</span></p>
    <h1 class="title">Corpus</h1>
  </header>

  <dl class="stats">
    <div class="stat"><dt>cards</dt><dd>{data.cards.toLocaleString()}</dd></div>
    <div class="stat"><dt>judged by hand</dt>
      <dd>{data.overlap.toLocaleString()}<span class="base">the scoring overlap</span></dd></div>
    <div class="stat"><dt>micro F1</dt>
      <dd>{data.micro_f1.toFixed(3)}<span class="base">vs the hand baseline</span></dd></div>
    <div class="stat"><dt>exact match</dt>
      <dd>{Math.round(data.exact * 100)}%<span class="base">whole-card role sets</span></dd></div>
  </dl>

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
            <span class="rn">{f.rows ? f.rows.toLocaleString() : ''}</span>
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
          <span class="rname">{r.role}</span>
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
{/if}
