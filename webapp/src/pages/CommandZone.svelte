<script lang="ts">
  import { get } from '../lib/api'
  import { link, withUser } from '../lib/router.svelte'
  import { plural, titleCase } from '../lib/util'
  import BandsShape from '../components/BandsShape.svelte'

  // The Commander yardstick, made inspectable. Deliberately NOT a metagame
  // page: Commander has no tournament field, and the numbers the audit judges
  // decks by come from 190 WotC precons — a designed product line. The page
  // says so, at the foot, rather than presenting six numbers as equally solid.
  let data = $state<any | null>(null)
  $effect(() => {
    document.title = 'command zone · Whetstone'
    get('/api/command-zone').then(d => (data = d))
  })

  const trim = (v: number) => String(Math.round(v * 10) / 10)
  const STRIP = $derived(!data ? [] : [
    ['lands', trim(data.baseline.lands)],
    ['ramp', trim(data.baseline.ramp)],
    ['mana sources', trim(data.baseline.sources)],
    ['avg cost', data.baseline.avg_mv.toFixed(2)],
    ['tutors', trim(data.baseline.tutors)],
    ['salt', data.baseline.salt.toFixed(1)],
  ] as [string, string][])
</script>

{#if data}
  <header class="pagehead">
    <p class="eyebrow"><span>commander</span></p>
    <h1 class="title">Command Zone</h1>
    <p class="meta">what the audit measures your decks against</p>
  </header>

  {#if data.baseline.n}
    <dl class="stats">
      {#each STRIP as [label, val] (label)}
        <div class="stat"><dt>{label}</dt>
          <dd>{val}<span class="base">{data.baseline.label}</span></dd></div>
      {/each}
    </dl>
  {/if}

  <section class="layer">
    <div class="layerhead"><h2>What a Commander deck runs</h2><span class="line"></span>
      <span class="n">{data.bands.length} roles</span></div>
    <BandsShape p={{ rows: data.bands }} bare={true} />
    <p class="note">{data.bands[0]?.source ?? ''} — the middle 60% of the
      population, so a deck outside a band is unusual, not wrong.</p>
  </section>

  <section class="layer">
    <div class="layerhead"><h2>Your decks against it</h2><span class="line"></span>
      <span class="n">{plural(data.decks.length, 'deck')}</span></div>
    {#if data.decks.length}
      {#each data.decks as d (d.id)}
        <div class="upblock">
          <h3><a href={withUser(`/deck/${d.id}`)} use:link>{titleCase(d.name)}</a>
            <span style="color:var(--ink-3)">{d.stats.lands} lands ·
              avg {d.stats.avg_mv.toFixed(2)} ·
              {d.coverage}/{d.nonland} annotated</span></h3>
          {#if d.usable}
            <BandsShape p={{ rows: d.rows }} />
          {:else}
            <p class="note">No cards in this deck are annotated yet, so there is
              nothing to place against the bands.</p>
          {/if}
        </div>
      {/each}
    {:else}
      <div class="empty">
        <p>No Commander decks yet.</p>
        <p class="note">Constructed decks are measured against the tournament
          field instead — that reading lives on the metagame page.</p>
      </div>
    {/if}
  </section>

  <p class="note">Precons are a designed product line, not a field, and they do
    not run like a pod's decks. Measured against 56 Archidekt Commander lists,
    player decks came in about half a mana value cheaper, saltier by 8, and
    running a tutor where precons run none — <b>tutors banded 0–5 against the
    precon 0–1</b>, so read that row as a description of precons rather than of
    Commander. The mana axes — lands, ramp, sources — landed within 1.5 cards
    of each other and are the ones to trust.</p>
{/if}
