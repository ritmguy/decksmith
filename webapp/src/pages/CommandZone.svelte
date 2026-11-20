<script lang="ts">
  import { get } from '../lib/api'
  import { link } from '../lib/router.svelte'
  import { COLOR, plural, titleCase } from '../lib/util'
  import { roleName } from '../lib/roles'
  import { tip } from '../lib/tip'
  import { zoneHeadline } from '../lib/headlines'
  import BandsShape from '../components/BandsShape.svelte'
  import Info from '../components/Info.svelte'
  import State from '../components/State.svelte'

  // The Commander yardstick, made inspectable. Deliberately NOT a metagame
  // page: Commander has no tournament field, and the numbers the audit judges
  // decks by come from 190 WotC precons — a designed product line. The page
  // says so, at the foot, rather than presenting six numbers as equally solid.
  let data = $state<any | null>(null)
  let failed = $state(false)
  let tries = $state(0)
  $effect(() => {
    document.title = 'command zone · Whetstone'
    tries                        // read, so `retry()` re-runs the fetch
    failed = false       // `data` is KEPT across a refetch: nulling it unmounted
                         // the role page's search input mid-keystroke and took
                         // the caret with it. The catch nulls it instead, so a
                         // failure still reaches the failed state.
    get('/api/command-zone').then(d => (data = d)).catch(() => { data = null; failed = true })
  })
  const retry = () => tries++

  const trim = (v: number) => String(Math.round(v * 10) / 10)
  const STRIP = $derived(!data ? [] : [
    ['lands', trim(data.baseline.lands)],
    ['ramp', trim(data.baseline.ramp)],
    ['mana sources', trim(data.baseline.sources)],
    ['avg cost', data.baseline.avg_mv.toFixed(2)],
    ['tutors', trim(data.baseline.tutors)],
    ['salt', data.baseline.salt.toFixed(1)],
  ] as [string, string][])

  // The footnote below is written from `comparison` and nothing else (D6). The
  // paragraph it replaces was a hardcoded reading of 56 Archidekt lists that
  // had gone wrong in every particular — it named a tutor band of 0-5 against
  // a live 0-4, and told the reader to distrust the one row that is actually
  // player-derived (5a finding 5). A footnote whose whole job is telling a
  // sceptic what not to trust cannot be the thing on the page that is stale,
  // so every number in it is read at request time.
  const C = $derived(data?.comparison ?? null)
  const d1 = (n: number) => Math.abs(Math.round(n * 10) / 10).toFixed(1)
  const MANA = ['lands', 'ramp', 'sources']
  const mvGap = $derived(C ? C.precon.avg_mv - C.player.avg_mv : 0)
  const saltGap = $derived(C ? C.player.salt - C.precon.salt : 0)
  // The widest disagreement across the three mana axes, so "within N cards"
  // is a ceiling rather than an average that could hide one bad row.
  const manaGap = $derived(!C ? 0
    : Math.max(...MANA.map(k => Math.abs(C.precon[k] - C.player[k]))))
  const tutorPhrase = $derived.by(() => {
    if (!C) return ''
    const n = Math.round(C.player.tutors)
    if (C.precon.tutors === 0 && n > 0) {
      return `runs ${n === 1 ? 'a tutor' : plural(n, 'tutor')} where precons run none`
    }
    return `runs ${trim(C.player.tutors)} against the precons' ${trim(C.precon.tutors)} on tutors`
  })

  // ---- The decks x roles table (UI revamp Stage 3, M2 b). Six decks x eight
  // roles were 48 band rows in six blocks, grey on grey, 2.8 screens; to
  // compare two decks you scrolled between them. Now one table, a count per
  // cell, the colour saying which side of the band it falls -- and each deck's
  // bars one click away underneath, in its `<details>`.
  const ROLES = $derived<string[]>((data?.bands ?? []).map((b: any) => b.role))
  // Two decks are both "Aurelia" (193, 195): same commander, same 37 lands.
  // A labelled version tells them apart; failing that, avg cost does.
  const twins = $derived.by(() => {
    const seen = new Map<string, number>()
    for (const d of data?.decks ?? []) seen.set(d.name.toLowerCase(), (seen.get(d.name.toLowerCase()) ?? 0) + 1)
    return seen
  })
  const twin = (d: any) => (twins.get(d.name.toLowerCase()) ?? 0) > 1
  const label = (d: any) => twin(d)
    ? `${titleCase(d.name)} (${d.label ?? `avg cost ${d.stats.avg_mv.toFixed(2)}`})` : titleCase(d.name)
  const sub = (d: any) => `${twin(d) && d.label ? `${d.label} · ` : ''}${d.stats.lands} lands · avg cost ${d.stats.avg_mv.toFixed(2)}`
  const WHERE: Record<string, string> = { high: 'above the band', low: 'below the band', ok: 'in the band' }
  function cell(d: any, role: string) {
    const r = d.rows.find((x: any) => x.role === role)
    if (!r) return null
    return { value: r.value, status: r.status as string,
             tip: `${label(d)}: ${roleName(role)} ${r.value}, band ${r.low}–${r.high}, ${WHERE[r.status] ?? 'in the band'}` }
  }
  const head = $derived(data ? zoneHeadline(data.decks, ROLES, label) : { lead: '', more: '' })
  // A deck's name in the table opens its bars below and scrolls to them.
  let opened = $state<Record<number, boolean>>({})
  function openBars(e: MouseEvent, id: number) {
    e.preventDefault()
    opened[id] = true
    requestAnimationFrame(() => document.getElementById(`bars-${id}`)?.scrollIntoView({
      behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' }))
  }

  // The page's two explanations, each behind the ⓘ of the section it explains
  // (R3 b): whose numbers the strip is, and what a band is (on the table's head
  // since 2026-11-05). They were 140 words of 13px grey under 48 band rows.
  let stripWhy = $state(false)
  let bandsWhy = $state(false)

  // A deck block's edge in the deck's own colours (R1 c): first and last of
  // its identity, the pair the deck tile's rule already uses. Decoration only;
  // the name beside it stays in ink.
  const edge = (d: any) => {
    const id: string[] = d.identity ?? []
    return id.length
      ? `--accent:${COLOR[id[0]]};--accent-2:${COLOR[id[id.length - 1]]}`
      : '--accent:var(--ink-4);--accent-2:var(--ink-4)'
  }
</script>

{#if data}
  <header class="pagehead">
    <p class="eyebrow"><span>commander</span></p>
    <h1 class="title plain">Command Zone</h1>
    <p class="meta">what your Commander decks are compared with</p>
  </header>

  {#if data.baseline.n}
    <!-- Whose numbers these are. Six cells straight under the title read as
         "my decks? my average?", and SALT 27.4 as a score out of 100 -- the
         strip is the MIDDLE deck of the populations the caption names, in the
         guide's own words (first-look L8). -->
    <div class="layerhead kind-field"><h2>The middle Commander deck runs</h2><Info
      bind:open={stripWhy} controls="cz-strip-why" /><span class="line"></span></div>
    <!-- Whose middle deck, and why three of its numbers are the players' and
         not the precons': the strip's caption and the page's footnote, once,
         under the head they explain. -->
    <div class="infonote" id="cz-strip-why" hidden={!stripWhy}>
      <p>Measured against {data.baseline.label}.</p>
      {#if C}
        <!-- "The middle deck", not "the median": every figure in `comparison` is
             a median over its population, and the reader is a Magic player, not
             someone who writes predicates (audit.py:361-368). -->
        <p>Precons are a designed product line, not a field, and they
          do not run like a pod's decks. Against the {C.precon_n.toLocaleString()}
          Commander precons, the middle deck of the {C.player_n.toLocaleString()}
          player decks measured here comes in {d1(mvGap)}
          {mvGap >= 0 ? 'cheaper' : 'dearer'} in avg cost, {d1(saltGap)} points
          {saltGap >= 0 ? 'saltier' : 'less salty'}, and {tutorPhrase} — so avg
          cost, salt and tutors above are the player figure, and describe a pod
          rather than the product line. The mana axes — lands, ramp and mana
          sources — landed within {d1(manaGap)} cards of each other, so those three
          read the same whichever population you had in mind. The role bands come
          from the {C.annotated_n.toLocaleString()} of those player decks with every
          card's roles tagged: a deck with cards still untagged cannot place a role,
          so it sits out.</p>
      {/if}
    </div>
    <dl class="stats">
      {#each STRIP as [label, val] (label)}
        <div class="stat"><dt>{label}</dt><dd>{val}</dd></div>
      {/each}
    </dl>
    <!-- One caption, not six (D1). The same twelve-word label used to be
         written into every tile, wrapped to four lines of 11px mono and taller
         than the number it annotated — six identical paragraphs read as a
         rendering bug, so the provenance got discounted as filler (5a
         finding 7). -->
  {/if}

  <!-- "What a Commander deck runs" -- eight bare band bars -- stood here until
       2026-11-05. Once the table below carried each band under its role's
       name (Stage 3), the bars said the same eight ranges a second time, a
       third of a screen above the table. Chris agreed to drop them. Their ⓘ
       moved to this head, and their role links to the table's column heads. -->
  <section class="layer">
    <div class="layerhead"><h2>Your decks against it</h2><Info
      bind:open={bandsWhy} controls="cz-bands-why" /><span class="line"></span>
      <span class="n">{plural(data.decks.length, 'deck')}</span></div>
    <div class="infonote" id="cz-bands-why" hidden={!bandsWhy}>
      <p>The range under each role's name is its band: {data.bands[0]?.source ?? 'the middle of the population'}.
        A deck outside one is unusual, not wrong. Press a role's name to see what counts
        as that role, and every card that carries it.</p></div>
    {#if data.decks.length}
      <!-- What the table adds up to, before the table: computed from the rows
           below, never written in (lib/headlines.ts). -->
      {#if head.lead}<p class="headline">{head.lead}{#if head.more}<span
        class="headsub">{head.more}</span>{/if}</p>{/if}
      <!-- Colour is direction, not a grade: outside is unusual, not wrong,
           so blue and amber, never red; the arrow repeats the colour. -->
      <p class="mxkey"><span class="sw"><i class="lo">6<b aria-hidden="true">▼</b></i> below the band</span>
        <span class="sw"><i>12</i> in the band</span>
        <span class="sw"><i class="hi">11<b aria-hidden="true">▲</b></i> above the band</span>
        <span>Outside the band is unusual, not wrong.</span></p>
      <div class="tblwrap mxwrap">
        <table class="mx">
          <caption class="vh">Your Commander decks against {data.bands[0]?.source ?? 'the middle of the population'}, by role</caption>
          <thead><tr><th scope="col" class="dk">deck<span class="bd">band</span></th>
            {#each data.bands as b (b.role)}
              <th scope="col"><a class="lbl" href="/corpus/{b.role}" use:link>{roleName(b.role)}</a><span
                class="bd">{b.low}–{b.high}</span></th>
            {/each}</tr></thead>
          <tbody>
            {#each data.decks as d (d.id)}
              <tr style={edge(d)}>
                <th scope="row" class="dk"><a href="#bars-{d.id}" onclick={e => openBars(e, d.id)}
                  >{titleCase(d.name)}</a><span class="sub">{sub(d)}</span></th>
                {#if d.usable}
                  {#each ROLES as role (role)}
                    {@const c = cell(d, role)}
                    {#if c}
                      <td class="mxc" class:lo={c.status === 'low'} class:hi={c.status === 'high'}
                          use:tip={c.tip}>{c.value}{#if c.status === 'high'}<b class="g"
                          aria-hidden="true">▲</b><span class="vh">{' '}above the band</span>{:else if c.status === 'low'}<b
                          class="g" aria-hidden="true">▼</b><span class="vh">{' '}below the band</span>{/if}</td>
                    {:else}
                      <td class="mxc none">—</td>
                    {/if}
                  {/each}
                {:else}
                  <td class="mxnone" colspan={ROLES.length}>No roles tagged on this deck's cards yet.</td>
                {/if}
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
      <!-- The bars, one click away (M2 b): each deck's band rows, with how
           MUCH under each count, in a block that opens from the table. -->
      <div class="deckbars">
        {#each data.decks as d (d.id)}
          <details class="upblock deckblock" id="bars-{d.id}" style={edge(d)} bind:open={opened[d.id]}>
            <!-- "avg 2.95 · 63/63 annotated" asked "avg of what?" and
                 "annotated how?" -- the strip calls it avg cost, and the count
                 is how many nonland cards have roles Whetstone can place
                 (first-look L7). -->
            <summary><span class="dbname">{titleCase(d.name)}</span>
              <span class="dbstats">{sub(d)} · roles known for {d.coverage}
                of {d.nonland} nonland cards</span></summary>
            <p class="dbopen"><a href="/deck/{d.id}" use:link>Open {titleCase(d.name)}</a></p>
            {#if d.usable}
              <BandsShape p={{ rows: d.rows }} />
            {:else}
              <p class="note">None of this deck's cards have their roles tagged yet,
                so there is nothing to place against the bands.</p>
            {/if}
          </details>
        {/each}
      </div>
    {:else}
      <State kind="empty" text="No Commander decks yet."
             action={{ label: 'Import a deck', href: '/brew?import' }}>
        <p class="note">Constructed decks are measured against the tournament
          field instead — that reading lives on the metagame page.</p>
      </State>
    {/if}
  </section>

{:else if failed}
  <State kind="failed" text="Couldn't reach Whetstone."
         action={{ label: 'Try again', onclick: retry }} />
{:else}
  <State kind="loading" text="Reading the precons…" />
{/if}
