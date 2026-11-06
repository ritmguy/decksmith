<!--
  BrewHome -- `/brew`: the way to start a brew, the way in for a deck you
  already have, and the brews in progress (plans/brew-merge.md M5).

  Build's shape (mockup section 1): a heading, "Already have a deck?", an
  invite with three suggestions, one box, and the line saying what the box
  reads as. Brew and Build merged (M1-M3), so this one page starts Commander
  and 60-card decks alike, and the format form, the toggles, the name field
  and the MTGA section left it. MTGA went to Sideboard's "Your field" (M7).

  Import moved here from Build (brief section 8): `ImportModal`, with the
  camera behind its "Scan instead", as they are. Bringing a deck IN is a
  transaction, not a conversation, so it is a dialog over this page, and the
  result says what the audit found the moment the deck lands. `/brew?import`
  (or the `openImport` prop) opens the page with the dialog up, so `/import`
  and the Decks page's "Import a deck" tile can land here.

  "Your brews" sits under the box, as drawn. A row opens the DECK, not the
  build (brew-polish item 2): Chris, "Clicking a previous created deck should
  deep link to the deck page, not an explanation of the build." The build is
  one quiet `continue →` at the row's right edge.

  Graceful absence: with no AI provider every Brew route answers 503, so the
  box goes and the import doorway stays. Pasting and scanning need no model.
-->
<script lang="ts">
  import { untrack } from 'svelte'
  import { ApiError, brews, formats, get, post, type Format } from '../../lib/api'
  import { link, route, setParams } from '../../lib/router.svelte'
  import { ago, plural, severityLine, titleCase } from '../../lib/util'
  import State from '../State.svelte'
  import ImportModal from '../ImportModal.svelte'
  import Scanner from '../Scanner.svelte'
  import BrewStart from './BrewStart.svelte'
  import type { BrewSummary, LandingResult } from '../../lib/types'

  let { openImport = false }: { openImport?: boolean } = $props()

  let llm = $state<boolean | null>(null)
  // The OCR assets exist on this host or they don't; without them the import
  // dialog offers no "Scan instead" at all.
  let scan = $state(false)
  let list = $state<BrewSummary[] | null>(null)
  let error = $state('')
  let fmts = $state<Format[]>([])

  let importing = $state(untrack(() => openImport) || route.params.has('import'))
  // What the scanner lands INTO, collected by the import dialog.
  let scanning = $state<{ name: string; fmt: string; cmdr: boolean } | null>(null)
  let landed = $state<LandingResult | null>(null)
  let landError = $state('')

  async function load() {
    error = ''
    try {
      const m = await get('/api/meta')
      llm = !!m.llm
      scan = !!m.scan
      if (!llm) return
      list = (await brews()).brews
    } catch (e: any) {
      // 503 is the server's "no provider can use tools" -- the same absence
      // as `llm: false`, said by the route instead of by `/api/meta`.
      if (e instanceof ApiError && e.status === 503) llm = false
      else error = String(e.message ?? e)
    }
  }

  $effect(() => {
    document.title = 'brew · Whetstone'
    load()
    formats().then(fs => (fmts = fs)).catch(() => (fmts = []))
  })

  const fmtOf = (key: string) => fmts.find(f => f.key === key)
  const isCommander = (b: BrewSummary) => b.frame === 'commander' || !!fmtOf(b.format)?.has_commander

  function closeImport() {
    importing = false
    if (route.params.has('import')) setParams({ import: null })
  }

  function land(r: LandingResult) {
    landed = r
    landError = ''
    closeImport()
    window.scrollTo({ top: 0 })
  }

  // The scanner does not know where its names go (card-scanner D2): here they
  // go through the same import the paste box uses, so a misread card is
  // reported as an unresolved line exactly like a typo.
  async function scanned(names: string[], cmdr: string | null) {
    landError = ''
    try {
      land(await post('/api/scan/land', {
        names, commander: cmdr,
        name: scanning?.name ?? '', format: scanning?.fmt ?? 'commander' }))
    } catch (err: any) {
      landError = String(err.message ?? err)
    } finally {
      scanning = null
    }
  }
</script>

<header class="pagehead">
  <p class="eyebrow"><span>brew</span></p>
  <h1 class="title plain">Brew a deck</h1>
  <p class="meta">Commander or 60-card. Say what you want; it suggests cards and
    measures them, and you decide what stays.</p>
  <p class="brewdoor">
    <span>Already have a deck?</span>
    <button type="button" class="btn" onclick={() => (importing = true)}>Import a decklist</button>
  </p>
</header>

{#if landError}<p class="formmsg err brewlanderr">{landError}</p>{/if}
{#if landed}
  <div class="result brewlanded" role="status">
    <h2>{landed.name} is in — {plural(landed.cards, 'card')}.</h2>
    {#if landed.findings}
      <p class="sevline" class:err={landed.findings.errors}
         class:wrn={!landed.findings.errors && landed.findings.warns}>
        {severityLine(landed.findings.errors, landed.findings.warns)}</p>
    {/if}
    {#if landed.commander}<p class="note">Commander: {landed.commander}</p>{/if}
    {#if landed.unresolved?.length}
      <p class="note brewlandbad">{landed.unresolved.length === 1 ? 'One line was' : `${landed.unresolved.length} lines were`}
        not recognised as a card and left out:</p>
      <ul>{#each landed.unresolved as n}<li>{n}</li>{/each}</ul>
    {/if}
    <p class="brewlandgo">
      <a class="btn primary" href="/deck/{landed.deck_id}" use:link>Open {landed.name}</a>
      <button type="button" class="btn" onclick={() => { landed = null; importing = true }}
        >Add another deck</button>
    </p>
  </div>
{/if}

{#if llm === false}
  <State kind="empty" text="Brewing needs the AI, and it isn't switched on for this Whetstone."
         action={{ label: 'Your decks', href: '/' }}>
    <p class="note">Bringing a deck in still works: Import a decklist, above, to
      paste or scan one. So do checking it, upgrades and the sideboard guide.</p>
  </State>
{:else if error}
  <State kind="failed" text="Couldn't reach Whetstone." action={{ label: 'Try again', onclick: load }}>
    <p class="note">{error}</p>
  </State>
{:else if llm === null}
  <State kind="loading" text="Opening your brews…" />
{:else}
  <BrewStart />

  {#if list?.length}
    <div class="layerhead brewlisthead">
      <h2>Your brews</h2><span class="line"></span>
      <span class="n">{plural(list.length, 'brew')}</span>
    </div>
    <ul class="brewlist">
      {#each list as b (b.deck_id)}
        <li class="brewitem">
          <a class="brewrow" href="/deck/{b.deck_id}" use:link>
            <span class="brewrname">{titleCase(b.name)}</span>
            <span class="brewrmeta">
              <span>{fmtOf(b.format)?.name ?? titleCase(b.format)}</span>
              {#if b.bo && !isCommander(b)}<span class="dot">·</span><span>Bo{b.bo}</span>{/if}
              <span class="dot">·</span>
              <!-- "63 of 100", main and commander against the deck's size,
                   once the engine sends both; before that, the main deck. -->
              {#if b.count != null && b.size}
                <span><span class="n">{b.count}</span> of <span class="n">{b.size}</span></span>
              {:else}
                <span>main <span class="n">{b.main}</span></span>
              {/if}
              <span class="dot">·</span>
              <span class:brewdone={b.status === 'done'}>{b.status === 'done' ? 'finished' : 'draft'}</span>
              <span class="dot">·</span><span>{ago(b.updated_at)}</span>
            </span>
          </a>
          <a class="brewcont" href="/brew/{b.deck_id}" use:link
             aria-label={`Continue brewing ${titleCase(b.name)}`}>continue →</a>
        </li>
      {/each}
    </ul>
  {/if}
{/if}

{#if importing}
  <ImportModal {scan} onresult={land}
               onScan={(name, fmt, cmdr) => { closeImport(); scanning = { name, fmt, cmdr } }}
               onClose={closeImport} />
{/if}
{#if scanning}
  <!-- `commander` only controls whether a scanned card can be MARKED as the
       commander, so it follows the format the dialog chose. -->
  <Scanner commander={scanning.cmdr} onDone={scanned} onClose={() => (scanning = null)} />
{/if}
