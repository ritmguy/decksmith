<script lang="ts">
  import { get } from '../lib/api'
  import { link } from '../lib/router.svelte'
  import { roleName } from '../lib/roles'
  import State from '../components/State.svelte'
  import Info from '../components/Info.svelte'
  import type { RoleScore } from '../lib/types'

  let data = $state<any | null>(null)
  let failed = $state(false)
  let tries = $state(0)
  // The two sections' footnotes, behind the ⓘ in their heads (R3 b).
  let srcWhy = $state(false)
  let rolesWhy = $state(false)
  $effect(() => {
    document.title = 'card data · Whetstone'
    tries                        // read, so `retry()` re-runs the fetch
    failed = false       // `data` is KEPT across a refetch: nulling it unmounted
                         // the role page's search input mid-keystroke and took
                         // the caret with it. The catch nulls it instead, so a
                         // failure still reaches the failed state.
    get('/api/corpus').then(d => (data = d)).catch(() => { data = null; failed = true })
  })
  const retry = () => tries++

  // Weakest first, so the roles to trust least lead -- and the UNSCORED ones
  // last. `?? 2` meant to sink them, but an unscored role still carries an
  // f1 (theft 0.31, lockdown 0.65 on v18, both meaningless: the hand check
  // never looked for either), so the two rows reading `n/a` sorted to the TOP
  // of a weakest-first list and read as the two worst roles in the corpus.
  const WEAK = 0.85
  const score = (r: RoleScore) => (r.scored && r.f1 != null ? r.f1 : 2)
  const sorted = $derived(data
    ? [...data.roles].sort((a: RoleScore, b: RoleScore) => score(a) - score(b)) : [])
  // Named, not counted: the note under the list says which striped bars are
  // which. Two reasons a role goes unscored (`corpus.role_summary`), and the
  // note says whichever applies rather than one sentence for both.
  const late = $derived(data
    ? data.roles.filter((r: RoleScore) => !r.scored && r.post_baseline)
        .map((r: RoleScore) => roleName(r.role)) : [])
  const thin = $derived(data
    ? data.roles.filter((r: RoleScore) => !r.scored && !r.post_baseline)
        .map((r: RoleScore) => roleName(r.role)) : [])
  const and = (xs: string[]) =>
    xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`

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

  // What each source's count IS. `ingest_log.row_count` holds whatever that
  // source's update wrote, so the unit changes by row -- and printed bare,
  // `metagame:modern 186` read as "Whetstone has 186 Modern decks" when it
  // holds 14,758 (2026-09-16): 186 is what the LAST nightly update added
  // (`metagame.ingest` counts only events it had not seen). The keys are the
  // engine's (`corpus.freshness`); an unknown one prints as itself.
  const SOURCES: Record<string, [string, string]> = {
    oracle: ['Card text', 'cards'],
    printings: ['Prices and printings', 'printings'],
    precons: ['Commander precons', 'decks'],
    combos: ['Combos', 'combos'],
    magnitude: ['Card quantities', 'cards'],
    // MTGA's own card numbers, so an uploaded log names its cards (brew-import
    // D55): Scryfall's, then 17Lands' list for the ones Scryfall lacks.
    'arena-ids': ['MTGA card ids', 'ids'],
  }
  const fmtName = (f: string) => f.charAt(0).toUpperCase() + f.slice(1)
  function source(key: string): { name: string; unit: string } {
    const [kind, fmt] = key.split(':')
    if (fmt && kind === 'metagame') return { name: `${fmtName(fmt)} tournament decks`, unit: 'added last update' }
    if (fmt && kind === 'archetypes') return { name: `${fmtName(fmt)} archetypes`, unit: 'decks sorted' }
    const hit = SOURCES[key]
    return hit ? { name: hit[0], unit: hit[1] } : { name: key, unit: '' }
  }

  // Whole days. `3.3d ago` was the engine's float with a letter on it; a
  // player reads days, and the tenths never changed what anyone should do.
  const ago = (days: number) =>
    days < 1 ? 'today' : days < 2 ? 'yesterday' : `${Math.floor(days)} days ago`

  // A day, not "3d ago": stale already means more than 36 hours, and "since
  // 3d ago" is not a sentence. The server's timestamp is UTC ISO.
  const day = (iso: string) => {
    const t = new Date(iso.includes('Z') || iso.includes('+') ? iso : iso + 'Z')
    return isNaN(t.getTime()) ? 'a while'
      : t.toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' })
  }
</script>

{#if data}
  <header class="pagehead">
    <p class="eyebrow"><span>role tags</span><span class="sep">/</span><span>version {data.version}</span></p>
    <h1 class="title plain">Card data</h1>
    <!-- What the page IS (first-look C1). It opened on "annotations / v18",
         a title and six numbers, and never said why anyone would come here.
         The words are the guide's own (12-the-corpus.md); the count is the
         payload's, so it cannot go stale the way a typed 5,843 would. -->
    <p class="meta corpuslede">Every card Whetstone knows, tagged with the jobs it does in
      a deck. The AI tagged them all and a person checked {data.overlap.toLocaleString()}
      by hand; this page shows how often the two agree, and how fresh the card
      data is. You never need it to use Whetstone.</p>
  </header>

  <dl class="stats">
    <!-- The captions use the guide's two names, "the AI" and "the hand check"
         (first-look C2). The page said "the run", "the hand pass", "the hand
         baseline" and "the scoring overlap" while the `?` drawer opened on it
         said neither, so the help could not be matched to the thing it helped
         with. `F1`, not `micro F1`: it IS the balance of the two numbers beside
         it (micro precision and recall, computed below), which is all a player
         needs from the word. -->
    <div class="stat"><dt>cards</dt>
      <dd>{data.cards.toLocaleString()}<span class="base">with role tags</span></dd></div>
    <div class="stat"><dt>judged by hand</dt>
      <dd>{data.overlap.toLocaleString()}<span class="base">tagged by a person too</span></dd></div>
    <div class="stat"><dt>precision</dt>
      <dd>{micro.p.toFixed(3)}<span class="base">when the AI says yes</span></dd></div>
    <div class="stat"><dt>recall</dt>
      <dd>{micro.r.toFixed(3)}<span class="base">of what the hand check found</span></dd></div>
    <div class="stat"><dt>F1</dt>
      <dd>{data.micro_f1.toFixed(3)}<span class="base">the two, balanced</span></dd></div>
    <div class="stat"><dt>exact match</dt>
      <dd>{Math.round(data.exact * 100)}%<span class="base">every role on the card right</span></dd></div>
  </dl>

  <!-- Four statistics with no definition anywhere in the app, shown to a pod
       of Magic players (5a finding 12). The plain reading is the reassuring
       one and the page never said it. -->
  <p class="gloss">When the AI says a card has a role, the hand check agrees
    {pc(micro.p)} of the time — that is <b>precision</b>. The AI finds {pc(micro.r)}
    of the roles the hand check found — that is <b>recall</b>. <b>F1</b> is the
    balance of those two, and <b>exact match</b> is stricter than any of them: the
    share of cards where the AI got every role exactly right, none missing and
    none extra.</p>

  <!-- Nothing refreshes itself unless the cron service is running, and the
       failure mode is silent: numbers keep rendering, they are just older than
       they look. `printings` carries PRICES, so a stale row here is why an
       upgrade costs what it says it costs. -->
  {#if data.freshness?.length}
    <section class="layer">
      <div class="layerhead kind-ref"><h2>Sources</h2><Info bind:open={srcWhy}
        controls="cd-src-why" /><span class="line"></span>
        <span class="n">when each last refreshed</span></div>
      <div class="infonote" id="cd-src-why" hidden={!srcWhy}>
        <p>These update on their own every night (New York time). An
          age in amber is older than that source should be. “never recorded” means
          it hasn't updated since tracking began — the data is still there.</p></div>
      <!-- The server's call, printed (S17): no scheduled job has succeeded in
           36 hours. A stopped `cron` service is otherwise silent -- it was
           down 2026-09-04..12, 37 jobs missed, while every row below went on
           rendering a number. One sentence, and it names who can fix it:
           nobody in the pod can restart a container from this page. -->
      {#if data.cron?.stale}
        <p class="brwarn cronwarn" role="status"><span class="bang wrn" aria-hidden="true">!</span>
          <span>{data.cron.last_ok_at
            ? `Nothing has updated on its own since ${day(data.cron.last_ok_at)} — the nightly updates have stopped, so let whoever runs Whetstone know.`
            : 'The nightly updates are not running, so nothing here updates on its own — let whoever runs Whetstone know.'}</span></p>
      {/if}
      <div class="upblock">
        {#each data.freshness as f (f.source)}
          {@const src = source(f.source)}
          <div class="rolerow freshrow" class:stale={f.stale}>
            <span class="rname">{src.name}</span>
            <!-- `.frows`, not `.rn`: the phone rule at app.css:280 hides
                 `.freshrow .rn`, which dropped the row COUNT — the only
                 measurement in the row — and kept the age (5a finding 22).
                 Outside that selector the count survives, and the row folds
                 to two lines on a phone rather than losing a column. -->
            <span class="frows">{#if f.rows}{f.rows.toLocaleString()}{#if src.unit}<span
              class="funit"> {src.unit}</span>{/if}{/if}</span>
            <span class="fage">
              {#if f.last}
                {ago(f.age_days)}
              {:else}
                never recorded
              {/if}
            </span>
            <span class="flimit">{f.limit_days ? `no older than ${f.limit_days} days` : ''}</span>
          </div>
          <!-- The latest attempt failed, and the row above is still the older
               good run -- which otherwise reads as "fresh as of then" with no
               hint that a newer one was tried. Plain words only: `failure` is
               the engine's reason, and a traceback is not for the pod. -->
          {#if f.status === 'failed'}
            <p class="note freshfail">{f.last
              ? `The last update didn't finish — the data shown is from ${f.age_days != null ? ago(f.age_days) : 'a while ago'}.`
              : "The last update didn't finish, and this source hasn't updated successfully yet."}</p>
          {/if}
        {/each}
      </div>
      <!-- CC BY 4.0 asks for credit where the data is used (brew-import D52,
           D55; licence read 2026-10-16). This is the page that names sources. -->
      <p class="note">MTGA card ids from <a href="https://www.17lands.com/public_datasets"
        target="_blank" rel="noreferrer">17Lands</a> (17lands.com), under
        <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank"
        rel="noreferrer">CC BY 4.0</a>.</p>
    </section>
  {/if}

  <section class="layer">
    <!-- Every row is a link to its role, and looked exactly like the Sources
         rows above, which are not: the only cue was the name darkening on
         hover, which a phone does not have (first-look C3). -->
    <div class="layerhead kind-ref"><h2>Roles</h2><Info bind:open={rolesWhy}
      controls="cd-roles-why" /><span class="line"></span>
      <span class="n">tap a role to see its cards</span></div>
    <!-- The amber threshold and the striped bar were explained only in the
         guide and in a `title="not measurable"` no phone can show (C4). -->
    <div class="infonote" id="cd-roles-why" hidden={!rolesWhy}>
      <p>How often the AI agrees with the hand check — not proof
      it's right. Amber is under {WEAK.toFixed(2)}, the roles to trust least.
      {#if late.length}A striped bar reads <b>n/a</b>: {and(late)}
        {late.length === 1 ? 'was' : 'were'} added after the hand check was done,
        so there's nothing to score {late.length === 1 ? 'it' : 'them'} against.{/if}
      {#if thin.length}{and(thin)} {thin.length === 1 ? 'has' : 'have'} too few
        cards checked by hand to score fairly.{/if}</p></div>
    <div class="upblock">
      <!-- Two numbers per row and the heading used to name one (C4). Column
           heads on the row's own grid, so each number sits under its name at
           every width. Hidden from screen readers, which get the same words
           on each link instead. -->
      <div class="rolerow rolehead" aria-hidden="true">
        <span>role</span><span class="r">cards tagged</span>
        <span>agreement<span class="wide">{' '}with the hand check</span></span><span class="r">of 1.00</span>
      </div>
      {#each sorted as r (r.role)}
        <a class="rolerow" href="/corpus/{r.role}" use:link
           aria-label="{roleName(r.role)}: {r.count.toLocaleString()} cards tagged, {r.scored
             ? `agreement ${r.f1.toFixed(2)} of 1`
             : 'agreement not scored'}">
          <!-- The player's name (D4), the same one Command Zone and Sideboard
               print, so one role never carries two names a click apart (5a
               finding 11). The KEY still travels in the href. -->
          <span class="rname">{roleName(r.role)}</span>
          <span class="rn">{r.count.toLocaleString()}</span>
          {#if r.scored}
            <span class="f1bar" class:weak={r.f1 < WEAK}>
              <span class="f1fill" style="width:{Math.round(r.f1 * 1000) / 10}%"></span></span>
            <span class="f1n" class:weak={r.f1 < WEAK}>{r.f1.toFixed(2)}</span>
          {:else}
            <span class="f1bar none"></span>
            <span class="f1n unscored">n/a</span>
          {/if}
        </a>
      {/each}
    </div>
  </section>
{:else if failed}
  <State kind="failed" text="Couldn't reach Whetstone."
         action={{ label: 'Try again', onclick: retry }} />
{:else}
  <State kind="loading" text="Reading the card data…" />
{/if}
