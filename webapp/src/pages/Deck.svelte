<script lang="ts">
  import { ApiError, get, post, del, formats, createBrew } from '../lib/api'
  import { link, route, setParams, navigate } from '../lib/router.svelte'
  import { COLOR, ago, nice, plural, severityLine, titleCase, when, whens } from '../lib/util'
  import { roleName } from '../lib/roles'
  import Pips from '../components/Pips.svelte'
  import DeckCards from '../components/DeckCards.svelte'
  import Findings from '../components/Findings.svelte'
  import Upgrade from '../components/Upgrade.svelte'
  import AskDeck from '../components/AskDeck.svelte'
  import State from '../components/State.svelte'
  import StatCell from '../components/StatCell.svelte'
  import Themes from '../components/Themes.svelte'
  import ExportModal from '../components/ExportModal.svelte'
  import PasteModal from '../components/PasteModal.svelte'
  import HelpDrawer from '../components/HelpDrawer.svelte'
  import HelpLink from '../components/HelpLink.svelte'
  import Info from '../components/Info.svelte'
  import DeckVersions from '../components/DeckVersions.svelte'
  import DeckMtga from '../components/DeckMtga.svelte'
  import DeckPanel from '../components/DeckPanel.svelte'
  import BrewApply from '../components/brew/BrewApply.svelte'
  import { DECK_TAB_SECTIONS } from '../lib/guide'
  import { chipText } from '../lib/brew'
  import { askbus, brewing, scopeOf } from '../lib/askbus.svelte'
  import { clearMarks } from '../lib/deckmarks.svelte'
  import type { BrewCardRef, Card, DeckBundle, Finding, Run } from '../lib/types'

  let { id }: { id: number } = $props()
  let bundle = $state<DeckBundle | null>(null)
  let tab = $state('cards')

  // ---- The panel (plans/deck-panel.md F7): Ask and Upgrades beside the deck,
  // in the width that sat empty. 75rem is where it fits next to a card list
  // still worth reading -- two columns of it; three need ~61rem of their own
  // (`.cardcols`, 19rem each). Narrower, the two stay tabs, as on a phone.
  const WIDE = '(min-width: 75rem)'
  let wide = $state(matchMedia(WIDE).matches)
  $effect(() => {
    const mq = matchMedia(WIDE)
    const on = () => (wide = mq.matches)
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  })
  // Hidden or shown is a per-viewer convenience, so localStorage -- and it can
  // throw or come back empty (a private window), which reads as "shown".
  const PANEL_KEY = 'ws_deck_panel'
  function readPanel(): boolean {
    try { return localStorage.getItem(PANEL_KEY) !== 'hidden' } catch { return true }
  }
  let panelOpen = $state(readPanel())
  function setPanel(open: boolean) {
    panelOpen = open
    try { localStorage.setItem(PANEL_KEY, open ? 'shown' : 'hidden') } catch { /* stays for this page */ }
  }
  const panel = $derived(wide && panelOpen && !!bundle)
  let pview = $state<'ask' | 'upgrades'>('ask')
  // Graceful absence: with no AI provider the panel is Upgrades alone.
  $effect(() => { if (bundle && !bundle.llm) pview = 'upgrades' })
  // A tab the panel now holds hands its view over to it.
  $effect(() => {
    if (panel && (tab === 'ask' || tab === 'upgrades')) { pview = tab; tab = 'cards' }
  })
  // The page makes room on the right while the panel is fixed there.
  $effect(() => {
    document.body.classList.toggle('withpanel', panel)
    return () => document.body.classList.remove('withpanel')
  })
  // Marks are oracle ids, and ids are global: one must not follow the reader.
  $effect(() => { void id; clearMarks() })
  let stamp = $state(0)
  // Upgrades, kept for the page's life (deck-panel polish, UI revamp 2.6):
  // every Ask <-> Upgrades switch remounted Upgrade and re-ran the server's
  // knapsack. Keyed by deck, stamp, budget and ceiling inside Upgrade, so an
  // edit (a new stamp) still reads fresh. Plain, not $state: nothing renders it.
  const upCache = new Map<string, unknown>()
  let error = $state('')
  // A 404 on LOAD is "not yours", not "the engine is down". Decks are private
  // since 2026-09-15 and ids are per member, so a deck link one member sends
  // another opens as a 404 -- which rendered "Couldn't reach the engine" with
  // a [ Try again ] that could never work (caught by screenshot, 2026-09-15).
  let missing = $state(false)

  // A named function, not an inline `.then` in the effect, so the failed
  // state's [ Try again ] has something to call. Before this, loading and a
  // dead engine rendered the identical bare nav over white (5a finding 15).
  const run = $derived(route.params.get('run'))
  async function load() {
    error = ''
    missing = false
    try {
      const b = await get(`/api/deck/${id}${run ? `?run=${run}` : ''}`)
      bundle = b
      document.title = `${b.deck.name} · Whetstone`
    } catch (e: any) {
      if (e instanceof ApiError && e.status === 404) missing = true
      else error = String(e.message ?? e)
    }
  }
  $effect(() => { void id; void run; load() })

  // "Explain this" fires from a finding; the chat lives in another tab. The
  // question waits on the bus, and AskDeck puts it in its box when it mounts
  // here -- in the box, not sent: only Ask spends a turn (first-look D2).
  // With the panel showing, Ask is there instead, beside the finding.
  $effect(() => {
    if (!askbus.pending) return
    if (panel) pview = 'ask'
    else tab = 'ask'
  })

  function fresh(b: DeckBundle) { bundle = b; stamp += 1 }

  // The deck's own cards, for the panel: an Add's cut is chosen from the main
  // deck, and Ask links any card the deck holds -- the commander included.
  const allCards = $derived<Card[]>(bundle?.groups.flatMap(g => g.cards) ?? [])
  const mainCards = $derived(allCards.filter(c => c.zone === 'main'))
  const refs = $derived.by<BrewCardRef[]>(() => {
    const seen = new Set<string>()
    return allCards.filter(c => !seen.has(c.oracle_id) && !!seen.add(c.oracle_id))
                   .map(c => ({ oracle_id: c.oracle_id, name: c.name }))
  })

  // A lone `b` opens the picker with this deck already on that side.
  const compareHref = $derived.by(() => {
    const c = bundle?.compare
    if (!c) return `/compare?b=deck:${id}`
    return `/compare?${c.a ? `a=${c.a}&` : ''}b=${c.b}`
  })
  async function recheck() { fresh(await post(`/api/deck/${id}/audit`)) }

  // Deleting is two clicks, never one: the confirm state is the guard, since
  // there is no undo and a deck is somebody's evening. The confirm stays on
  // the page rather than becoming a second dialog -- it is one sentence and
  // two buttons, and a modal for it would be heavier than the thing it guards.
  let confirming = $state(false)
  async function remove() {
    try {
      await del(`/api/deck/${id}`)
      navigate('/')
    } catch (e: any) {
      error = String(e.message ?? e)
    }
  }

  // The export lives in a dialog (ExportModal): it fetches the list on mount,
  // so there is nothing here to keep fresh and no second copy of the dialect.
  let exporting = $state(false)
  let pasting = $state(false)

  // The help, from the tab row (S6). The nav's `?` scrolls away with the nav,
  // and this page is the long one: 100 cards is four phone screens, and the
  // reader who wants to know what "worth a look" means is at the Findings tab,
  // not at the top. The tab row is sticky, so the `?` in it never leaves. The
  // SAME drawer the nav opens -- one help, two doors.
  let helping = $state(false)
  let helpBtn = $state<HTMLButtonElement | null>(null)
  function closeHelp() {
    helping = false
    helpBtn?.focus({ preventScroll: true })
  }

  // Whether this deck's format has a commander -- read from the server's
  // format table, not guessed from the deck (S11). A Modern deck has no
  // bracket and nothing judges its salt, so its upgrades get no bracket
  // ceiling. `null` until the table arrives: the select waits rather than
  // flashing onto a Modern page and off again.
  let hasCommander = $state<boolean | null>(null)
  $effect(() => {
    const key = bundle?.deck.format
    if (!key) return
    formats().then(fs => (hasCommander = fs.find(f => f.key === key)?.has_commander ?? null))
             .catch(() => (hasCommander = null))
  })

  // Renaming is reversible, so it takes no confirm step -- unlike deleting,
  // which is two clicks because a deck is somebody's evening. Enter commits,
  // Escape abandons, blur commits: all three because a text field that only
  // responds to a button is a field people lose work in.
  let renaming = $state(false)
  let nameDraft = $state('')
  let renameBusy = $state(false)
  let nameEl = $state<HTMLInputElement | null>(null)

  function openRename() {
    // Guarded, not asserted: these are only reachable from markup inside
    // `{#if bundle}`, which the checker cannot see, and a guard is honest
    // where a `!` is a promise nothing enforces.
    if (!bundle) return
    nameDraft = bundle.deck.name
    renaming = true
  }
  async function commitRename() {
    if (!renaming || renameBusy || !bundle) return
    const next = nameDraft.trim()
    if (!next || next === bundle.deck.name) { renaming = false; return }
    renameBusy = true
    try {
      fresh(await post(`/api/deck/${id}/rename?name=${encodeURIComponent(next)}`))
      document.title = `${next} · Whetstone`
      renaming = false
    } catch (e: any) {
      error = String(e.message ?? e)
    } finally {
      renameBusy = false
    }
  }
  function renameKey(e: KeyboardEvent) {
    if (e.key === 'Enter') { e.preventDefault(); commitRename() }
    else if (e.key === 'Escape') { e.preventDefault(); renaming = false }
  }
  // Focus on open. `nameEl` is bound after the {#if} renders, so this runs
  // once the node exists rather than racing it.
  $effect(() => { if (renaming && nameEl) nameEl.select() })

  // The archetype a constructed deck's role bands are read from. The matcher
  // is right about most decks and quietly wrong about some, and a wrong
  // archetype is worse than none -- the roles get compared against a real
  // population that is not this deck's. So it is always visible and always
  // overridable, not a control that only appears when the match fails.
  let pickingArch = $state(false)
  let archPick = $state('')
  let archBusy = $state(false)
  const arch = $derived(bundle?.archetype ?? null)
  const archLabel = $derived(
    !arch ? ''
    : arch.kind === 'declared' || arch.kind === 'archetype' ? arch.archetype
    : arch.kind === 'unavailable' ? `no ${bundle?.deck.format} field ingested`
    : 'archetype not matched')

  function openArch() {
    archPick = arch?.declared ?? ''
    pickingArch = true
  }
  async function saveArch() {
    archBusy = true
    try {
      fresh(await post(`/api/deck/${id}/archetype?archetype=${encodeURIComponent(archPick)}`))
      pickingArch = false
    } catch (e: any) {
      error = String(e.message ?? e)
    } finally {
      archBusy = false
    }
  }

  const a1 = $derived(bundle?.identity[0] ? COLOR[bundle.identity[0]] : 'var(--ink-3)')
  const a2 = $derived(bundle?.identity.length ? COLOR[bundle.identity[bundle.identity.length - 1]] : 'var(--rule)')
  const nErr = $derived(bundle?.findings.filter((f: Finding) => f.severity === 'error').length ?? 0)
  const nWarn = $derived(bundle?.findings.filter((f: Finding) => f.severity === 'warn').length ?? 0)
  const viewingOld = $derived(bundle && bundle.runs.length && bundle.current !== bundle.runs[0].run_id)

  // `deck_stats` measures the MAINDECK now, so `stats.size` is 60 on a
  // 60+15 Modern deck. The card list and the delete confirm are about every
  // card in the deck, not the measured ones.
  const nCards = $derived((bundle?.stats.size ?? 0) + (bundle?.sideboard?.size ?? 0))

  // D5's words, in Chris's voice. "Nothing broken" is a real statement about
  // a deck with warnings, so it leads whenever there is no error -- the old
  // page said nothing at all and left the reader to count the rails. The
  // sentence moved to `util` when the build page started needing it too.
  const sevline = $derived(severityLine(nErr, nWarn))

  // The verdict above the strip (UI revamp 2.1): what is to fix, then what is
  // worth a look, one line each. Notes stay on the tab. Four lines at most --
  // deck 219 has six, and a verdict that is a list is the tab again.
  const flagged = $derived((bundle?.findings ?? [])
    .filter((f: Finding) => f.severity === 'error' || f.severity === 'warn')
    .sort((a: Finding, b: Finding) => (a.severity === 'error' ? 0 : 1) - (b.severity === 'error' ? 0 : 1)))
  const VSHOW = 4
  let tabsEl = $state<HTMLElement | null>(null)
  function openFindings() {
    tab = 'findings'
    tabsEl?.scrollIntoView({ block: 'start', behavior: 'smooth' })
  }

  // Hoisted out of the markup: TypeScript's narrowing of `bundle` does not
  // survive into a nested callback, so `.find(r => ... bundle.current)` read
  // as possibly-null even inside `{#if bundle}`.
  const runShown = $derived(bundle?.runs.find((r: Run) => r.run_id === bundle?.current))
  const olderLabels = $derived(whens((bundle?.runs ?? []).slice(1, 6).map((r: Run) => r.created_at)))

  // Deck history (plans/brew.md D25). A small button on the meta line opens
  // it, the same weight as the archetype's `change`: the deck page is the pod's
  // primary face, and history is something a few will look for, not
  // something everyone should have to scroll past.
  let showVersions = $state(false)
  // The strip's caption, behind its ⓘ (R3 b). Collapsed on every load.
  let stripWhy = $state(false)

  // A brew updates the deck it came from (plans/brew-apply.md). On the
  // ORIGINAL, the meta line says how many brews it has (D43: they left the
  // Decks list, so this is where they are found) and offers to brew it --
  // or, with one already open, to continue that one rather than make another
  // copy (D42). On a BREW of a deck, it offers to apply it back (D38).
  // "Brew this deck" is for a deck that is not itself a brew, with the AI on;
  // a brew is continued from its own chip. Commander decks too since
  // brew-merge E1 (M1: one engine, the format decides the rules) -- it waits
  // for the format table, so it never flashes on before the frame is known.
  let showBrews = $state(false)
  let applying = $state(false)
  let starting = $state(false)
  let brewError = $state('')
  const openBrew = $derived(bundle?.brews.find(b => b.status === 'draft') ?? null)
  const canBrew = $derived(!!bundle?.llm && hasCommander !== null && !bundle?.brew)
  async function startBrew() {
    if (!bundle || starting) return
    starting = true
    brewError = ''
    try {
      // 60-card: Bo1 when the deck has no sideboard -- there is none to build
      // on, and a Bo1 brew leaves the original's sideboard alone when it is
      // applied (D40). Commander has no best-of; the server picks the effort
      // by frame (M10).
      const { deck_id } = await createBrew({
        seed: { kind: 'list', text: '', deck_id: id }, format: bundle.deck.format,
        ...(hasCommander ? {} : { bo: bundle.sideboard?.size ? 3 : 1 }) })
      navigate(`/brew/${deck_id}`)
    } catch (e: any) {
      brewError = String(e.message ?? e)
    } finally {
      starting = false
    }
  }

  // A clean archetype pass is a payload field, not a finding (D7/D13): the
  // work still gets credited without teaching every count to exclude it.
  const pass = $derived(bundle?.archetype?.pass ?? null)
  const passLine = $derived(!pass ? ''
    : `Compared against ${pass.n.toLocaleString()} ${pass.archetype} tournament `
      + `decks — every role inside the band: `
      + `${pass.roles.map((r: string) => roleName(r)).join(', ')}.`)
</script>

{#if missing}
  <State kind="empty" text="There's no deck {id} in your account."
         action={{ label: 'Your decks', href: '/' }}>
    <p class="note">Decks are private. A deck link opens only for the member
      who owns it — ask them to export the list and paste it into yours.</p>
  </State>
{:else if error}
  <State kind="failed" text="Couldn't reach Whetstone."
         action={{ label: 'Try again', onclick: load }}>
    <p class="note">{error}</p>
  </State>
{:else if !bundle}
  <State kind="loading" text="Measuring this deck…" />
{:else}
  <div class="deckpage" style="--accent:{a1};--accent-2:{a2}">
    <!-- The commander's art is a strip now (UI revamp 2.2): it was ~318px of a
         1000px screen at 1600px, with the name painted on it, and the answer
         to "is this deck OK?" was a tab away. At most ~150px, decoration only,
         and the name moves under it in Cinzel where it reads in either theme.
         A deck with no commander has no strip and is otherwise unchanged. -->
    {#if bundle.cmdr?.print}
      <div class="banner">
        <span class="artcrop">
          <img src={bundle.cmdr.print.image_normal} alt="" decoding="async" />
        </span>
        <span class="wash"></span>
      </div>
    {/if}
    <!-- Name on the left, the verdict beside it on a wide screen (2.1), so the
         answer joins the first screen without pushing the cards lower. -->
    <div class="decktopwrap"><div class="decktop">
      <header class="pagehead deckhead">
        <p class="eyebrow"><a href="/" use:link>{bundle.user}</a>
          <span class="sep">/</span><span>{bundle.deck.format}</span></p>
        {#if renaming}
          <input class="title titleedit" bind:this={nameEl} bind:value={nameDraft}
            onkeydown={renameKey} onblur={commitRename} disabled={renameBusy}
            maxlength="120" aria-label="Deck name" />
        {:else}
          <h1 class="title">{titleCase(bundle.deck.name)}<button
            class="renamebtn" onclick={openRename} title="Rename this deck"
            aria-label="Rename this deck">rename</button></h1>
        {/if}
        {#if !bundle.cmdr?.print}<div class="identity-rule"></div>{/if}
        <p class="meta deckmeta">
          <Pips identity={bundle.identity} />
          {#if bundle.cmdr}<span>{bundle.cmdr.name}</span><span class="dot">·</span>{/if}
          <!-- The server's label (S9): a deck detected at 1 reads "1-2", the same
               words the upgrade warning and the advisor use. -->
          {#if bundle.bracket?.label}<span>bracket {bundle.bracket.label}</span><span class="dot">·</span>{/if}
          <!-- The split, not arithmetic the player has to do (D11). `stats.size`
               is the maindeck now, so "75 cards" beside "avg cost 1.83" was two
               numbers counting different things. -->
          {#if bundle.sideboard}
            <span>{bundle.stats.size} maindeck</span><span class="dot">·</span>
            <span>{bundle.sideboard.size} sideboard</span>
          {:else}
            <span>{bundle.stats.size} cards</span>
          {/if}
          {#if arch && arch.kind !== 'unavailable'}
            <span class="dot archdot">·</span>
            <!-- `archetype:` names what the name IS (first-look L1). Bare, deck
                 194 read "Boros Energy change" -- a deck itself NAMED Boros
                 Energy, one line under `rename` -- and `change` read as a second
                 rename rather than as the population every number above is
                 compared with. The unmatched label already says "archetype". -->
            <span class="arch">
              {#if arch.kind === 'archetype' || arch.kind === 'declared'}<span
                class="archword">archetype:</span>{/if}
              <span class:unmatched={arch.kind !== 'archetype' && arch.kind !== 'declared'}
                >{archLabel}</span>
              {#if arch.kind === 'declared'}<span class="said">you said</span>{/if}
              <!-- No `·` before it: a button marks its own edge, and it
                   belongs to the archetype it changes (2026-11-20). -->
              <button class="btn sm" type="button" onclick={openArch}
                >{arch.kind === 'archetype' || arch.kind === 'declared' ? 'change' : 'set it'}</button>
            </span>
          {/if}
          <span class="dot verdot">·</span>
          <button class="btn sm" type="button" aria-expanded={showVersions}
                  onclick={() => (showVersions = !showVersions)}>versions</button>
          <!-- Back into the build (brew-polish item 2): "Your brews" opens the
               deck now, so the build is one tap from here, and the chip says
               where it stands. Absent with no AI -- the workspace would be a 503. -->
          {#if bundle.brew && bundle.llm}
            {@const c = chipText(bundle.brew)}
            <a class="brewchip {c.tone}" href="/brew/{id}" use:link
               title="Open the build this deck came from">{c.text}</a>
            {#if bundle.brew.original}
              <button class="btn sm" type="button" aria-expanded={applying}
                      onclick={() => (applying = !applying)}
                >apply to {titleCase(bundle.brew.original.name)}</button>
            {/if}
          {/if}
          {#if bundle.brews.length}
            <!-- No `·` between two buttons: each marks its own edge, and a
                 dot between `versions` and `1 brew` read as a stray mark. -->
            <button class="btn sm" type="button" aria-expanded={showBrews}
                    onclick={() => (showBrews = !showBrews)}>{plural(bundle.brews.length, 'brew')}</button>
          {/if}
          {#if canBrew}
            {#if openBrew}
              <a class="brewchip" href="/brew/{openBrew.deck_id}" use:link
                 title="Open {titleCase(openBrew.name)}">Continue brew</a>
              <button class="btn sm" type="button" onclick={startBrew} disabled={starting}
                >{starting ? 'starting…' : 'start a separate one'}</button>
            {:else}
              <button class="brewchip" onclick={startBrew} disabled={starting}
                >{starting ? 'Starting…' : 'Brew this deck'}</button>
            {/if}
          {/if}
        </p>
      </header>

      <!-- Verdict first (2.1): the Findings tab's own sentence and chips, so
           the page answers before it measures. The tab keeps the full rows;
           this lists only what is to fix or worth a look, one line each. -->
      <section class="deckverdict" class:err={!!nErr} class:wrn={!nErr && !!nWarn}
               class:ok={!nErr && !nWarn && !!bundle.runs.length} aria-label="What the check found">
        <p class="vline"><b>{bundle.runs.length ? sevline : 'Not checked yet.'}</b>
          <button class="btn sm" type="button" onclick={openFindings}
            >{flagged.length > VSHOW ? `all ${flagged.length} in Findings` : 'Open Findings'}</button></p>
        {#if flagged.length}
          <ul class="vlist">
            {#each flagged.slice(0, VSHOW) as f (f.code + f.claim)}
              <li><span class="chip {f.severity === 'error' ? 'fix' : 'look'}"
                >{f.severity === 'error' ? 'fix this' : 'worth a look'}</span><span
                class="vclaim" title={f.claim}>{f.claim}</span></li>
            {/each}
          </ul>
        {/if}
      </section>
    </div></div>

    {#if brewError}<p class="formmsg err">{brewError}</p>{/if}

    {#if applying && bundle.brew?.original}
      <div class="archpick"><BrewApply {id} onstate={() => load()}
                                       onclose={() => (applying = false)} /></div>
    {/if}

    {#if showBrews}
      <div class="archpick versions">
        <div class="verhead">
          <p class="archwhy">Brews started from this deck. They are kept here and on
            the Brew page rather than in your deck list.</p>
          <button class="btn sm" type="button" onclick={() => (showBrews = false)}>close</button>
        </div>
        <ul class="verlist">
          {#each bundle.brews as b (b.deck_id)}
            <li>
              <span class="verwhen">{when(b.updated_at)}</span>
              <span class="verwhy">{titleCase(b.name)}</span>
              <span class="verreason">{b.status === 'draft' ? 'open' : 'finished'}</span>
              <!-- With the AI off a brew is still a deck, and this list is the
                   one way back to it now that it is off the Decks page. -->
              <a class="archbtn" href={bundle.llm ? `/brew/${b.deck_id}` : `/deck/${b.deck_id}`}
                 use:link>{bundle.llm ? 'open the brew' : 'open the deck'}</a>
            </li>
          {/each}
        </ul>
      </div>
    {/if}

    {#if showVersions}
      <DeckVersions deckId={id} {stamp} onClose={() => (showVersions = false)} />
    {/if}

    {#if pickingArch}
      <div class="archpick">
        <p class="archwhy">Role bands come from the decks people took to
          tournaments, so they are read <em>per archetype</em> — format-wide
          they span a third of a deck and say nothing about any of them.</p>
        <div class="archrow">
          <select bind:value={archPick} disabled={archBusy}>
            <option value="">Use the automatic match</option>
            {#each arch?.candidates ?? [] as c}
              <option value={c.archetype}>{c.archetype} — {c.decks} decks</option>
            {/each}
          </select>
          <button class="btn primary" onclick={saveArch} disabled={archBusy}
            >{archBusy ? 'Saving…' : 'Save'}</button>
          <button class="btn" onclick={() => (pickingArch = false)} disabled={archBusy}
            >Cancel</button>
        </div>
      </div>
    {/if}

    <dl class="stats">
      <!-- The strip finally MEASURES (D1). `verdict` is computed server-side
           against the population's own band (D8/D14) and printed as a word
           plus a direction -- never a meter, which at seven cells over four
           tabs and three other pages was too tall to be legible on a phone.
           The population comes with each ROW: a Commander deck's mana is
           measured against 190 precons and its curve, salt and tutors against
           814 player decks, so one word for the whole strip would be wrong
           for four of the six. It used to hide in a hover `title`, which does
           not exist on the phone this app is read on at a table. -->
      {#each bundle.strip as s (s.key)}<StatCell cell={s} />{/each}
    </dl>

    <!-- The sideboard DESCRIBES, it does not judge (D11): `_field_baselines`
         is maindeck-only by design, so there is no sideboard population and
         inventing one would be exactly the noise the house rule refuses. It
         exists because these 15 cards vanished from every number above. -->
    <!-- The strip's link (first-look H3): "typical" and "middle precon 38" are
         positions in a population, which a label names but cannot explain.
         Behind an ⓘ since R3 (b): the caption is the explanation, so the
         strip's foot holds the ⓘ -- at the end of the sideboard line when
         there is one -- and the sentence opens under it. -->
    {#if bundle.sideboard || bundle.baseline?.n}
      <div class="stripfoot">
        <div class="striprow">
          {#if bundle.sideboard}
            <p class="sbstats"><span class="sblabel">sideboard</span>
              <span class="seg"><span class="dot">·</span> {bundle.sideboard.size} cards</span>
              <span class="seg"><span class="dot">·</span> avg cost {bundle.sideboard.avg_mv.toFixed(2)}</span>
              <!-- No salt (S11). A sideboard only exists in a format with no
                   commander, and nothing judges salt there. -->
            </p>
          {/if}
          {#if bundle.baseline?.n}<Info bind:open={stripWhy} controls="strip-why" />{/if}
        </div>
        {#if bundle.baseline?.n}
          <div class="infonote" id="strip-why" hidden={!stripWhy}>
            <p>Measured against {bundle.baseline.label}.{' '}{#if bundle.sideboard}The
              sideboard row has no population to be measured against.{' '}{/if}<HelpLink
              at="reading-a-deck-the-stat-strip" /></p></div>
        {/if}
      </div>
    {/if}

    <!-- The deck's results on MTGA (brew-import D57, D59), from the player's
         own logs. After the caption, which belongs to the strip. -->
    {#if bundle.mtga}<DeckMtga m={bundle.mtga} deckId={id} />{/if}

    <!-- Above the tabs with the strip, not inside one: like the strip it is about
         the whole deck, and it is the Commander counterpart of the archetype
         line a constructed deck carries in its header. Collapsed it is one
         line per theme; a deck has one or two (median 1, 90th percentile 3). -->
    <Themes t={bundle.themes} />

    <nav class="tabs" bind:this={tabsEl}>
      <!-- The tabs are a tablist, so a screen reader hears which one is open
           (they said so only by an underline until 2026-10-16). The action
           buttons stay outside it: they do things, they are not views. -->
      <span class="tabset" role="tablist" aria-label="Deck views">
      <button class="tab" role="tab" aria-selected={tab === 'cards'}
              class:active={tab === 'cards'} onclick={() => (tab = 'cards')}>
        Cards <span class="tn">{nCards}</span></button>
      <button class="tab" role="tab" aria-selected={tab === 'findings'}
              class:active={tab === 'findings'} onclick={() => (tab = 'findings')}>
        Findings <span class="tn">{bundle.findings.length}</span>
        <!-- A glyph, not a 7px dot (D5): severity was carried by hue alone in
             the one place that decides what a player does next, and the dot's
             only label was a `title` no phone can reach. -->
        {#if nErr}<span class="bang err" role="img" aria-label={`${nErr} to fix`}>!</span>
        {:else if nWarn}<span class="bang wrn" role="img"
          aria-label={`${nWarn} worth a look`}>!</span>{/if}
      </button>
      <!-- Beside the deck while the panel shows, so not tabs as well. -->
      {#if !panel}
        <button class="tab" role="tab" aria-selected={tab === 'upgrades'}
                class:active={tab === 'upgrades'} onclick={() => (tab = 'upgrades')}>
          Upgrades</button>
        {#if bundle.llm}
          <button class="tab" role="tab" aria-selected={tab === 'ask'}
                  class:active={tab === 'ask'} onclick={() => (tab = 'ask')}>
            Ask</button>
        {/if}
      {/if}
      </span>
      <!-- What you DO with the deck, right of what you LOOK at. They live in
           the tab row because it is the one strip on this page that is always
           in reach -- it is sticky -- and the delete they replace sat under a
           100-card list, four phone screens down. `.btn`, not more text in a
           row of text: a tab changes the view, these two do something. -->
      <!-- One group for one job -- the list going out and coming back (2.3):
           Export, Compare and Update from list were four identical boxes with
           Delete. Delete is quiet red text set apart at the end, and its
           confirm is unchanged: there is no undo, and a deck is somebody's
           evening. -->
      <span class="tabacts">
        <span class="btngroup" role="group" aria-label="The list">
        <button class="btn" onclick={() => (exporting = true)}>Export</button>
        <!-- D36: Compare, preset to the pair this deck means -- a brew against
             its start, a deck against the brew made from it -- so it opens
             straight to the answer. Live test 2 never found Compare: it was
             only a link on a version row under `versions`. -->
        <button class="btn" onclick={() => navigate(compareHref)}>Compare</button>
        <!-- Export's opposite number, and it sits next to it because they are
             the same thought in two directions. The list goes OUT here and
             comes back IN here; before this it could only come back as a
             second deck. -->
        <button class="btn" onclick={() => (pasting = true)}>Update from list</button>
        </span>
        <span class="actsep" aria-hidden="true"></span>
        <button class="btn danger quiet" onclick={() => (confirming = true)}
          >Delete deck…</button>
        <button class="helpbtn" type="button" bind:this={helpBtn}
                aria-label="Help" aria-haspopup="dialog" aria-expanded={helping}
                aria-controls={helping ? 'help-drawer' : undefined}
                onclick={() => (helping = true)}><span class="q" aria-hidden="true">?</span></button>
      </span>
    </nav>

    <!-- The tab's own section first (first-look H1). By route alone, `/deck/*`
         matched six sections and always opened "Reading your deck page", so a
         player at Upgrades asking what a bracket ceiling is got the stat strip. -->
    {#if helping}<HelpDrawer onClose={closeHelp} section={DECK_TAB_SECTIONS[tab]} />{/if}

    {#if exporting}
      <ExportModal deckId={id} cards={nCards} onClose={() => (exporting = false)} />
    {/if}

    {#if pasting}
      <PasteModal deckId={id} name={titleCase(bundle.deck.name)}
                  onDone={fresh} onClose={() => (pasting = false)} />
    {/if}

    {#if confirming}
      <div class="confirmbox">
        <p class="note">Delete <b>{titleCase(bundle.deck.name)}</b> and its
          {nCards} cards? This cannot be undone.{#if bundle.brews.length}{' '}Its
          {plural(bundle.brews.length, 'brew')} {bundle.brews.length === 1 ? 'stays' : 'stay'},
          as {bundle.brews.length === 1 ? 'a deck' : 'decks'} of {bundle.brews.length === 1
          ? 'its' : 'their'} own.{/if}</p>
        <span class="sp" style="flex:1"></span>
        <button class="btn danger armed" onclick={remove}>Yes, delete it</button>
        <button class="btn" onclick={() => (confirming = false)}>Keep it</button>
      </div>
    {/if}

    {#if tab === 'cards'}
      <DeckCards {bundle} onBundle={fresh} />
    {:else if tab === 'findings'}
      {#if bundle.runs.length}
        <div class="runs">
          {#if !viewingOld}
            <span class="tlabel">Last checked {ago(bundle.runs[0].checked_at)}</span>
          {:else}
            <span class="tlabel">Viewing an older check
              ({when(runShown?.created_at ?? '')})</span>
            <a href="/deck/{id}" use:link
               onclick={() => setParams({ run: null })}>back to the latest</a>
          {/if}
          {#if bundle.runs.length > 1}
            <details class="history">
              <summary class="listtoggle">older checks</summary>
              <span class="hlist">
                <!-- When, not which: the chips read "3d ago · b2d2e1" five
                     times over on deck 211, told apart only by a hex id
                     (first-look L5). -->
                {#each bundle.runs.slice(1, 6) as r, k (r.run_id)}
                  <a href="#top"
                     onclick={e => { e.preventDefault(); setParams({ run: r.run_id }, true) }}>
                    {olderLabels[k]}</a>
                {/each}
              </span>
            </details>
          {/if}
          <span class="sp" style="flex:1"></span>
          <button class="btn" onclick={recheck}>Check deck again</button>
        </div>
      {/if}
      {#if bundle.changes && (bundle.changes.appeared.length || bundle.changes.resolved.length)}
        <p class="changes">
          Since the check before this one:
          {#if bundle.changes.appeared.length}<b>{bundle.changes.appeared.length} new</b>
            ({bundle.changes.appeared.map((c: string) => nice(c).toLowerCase()).join(', ')}){/if}
          {#if bundle.changes.appeared.length && bundle.changes.resolved.length} · {/if}
          {#if bundle.changes.resolved.length}<b>{bundle.changes.resolved.length} fixed</b>
            ({bundle.changes.resolved.map((c: string) => nice(c).toLowerCase()).join(', ')}){/if}
        </p>
      {/if}
      {#if bundle.findings.length}
        <!-- What the list ADDS UP TO, before the list. Not one finding row
             contained the word "problem" or "warning" (5a finding 9); this is
             D5's vocabulary, and it is the sentence the tab's `!` stands for. -->
        <p class="sevline" class:err={nErr} class:wrn={!nErr && nWarn}>{sevline}</p>
        <Findings findings={bundle.findings} changes={bundle.changes} llm={bundle.llm} />
        {#if passLine}<p class="pass">{passLine}</p>{/if}
      {:else if bundle.runs.length}
        <!-- No findings and a run that produced them: the deck is CLEAN.
             Saying "hasn't been checked yet" under a bar reading "last checked
             2m ago" is the page contradicting itself, and it told the one deck
             that passed everything that nothing had happened. -->
        <State kind="clean" text="Nothing broken.">
          <p>Every check this deck's format has to offer came back inside the
            band it is measured against.</p>
          {#if passLine}<p class="pass">{passLine}</p>{/if}
        </State>
      {:else}
        <State kind="empty" text="This deck hasn't been checked yet."
               action={{ label: 'Check this deck', onclick: recheck }} />
      {/if}
    {:else if tab === 'upgrades'}
      <div class="layerhead" style="margin-top:.2rem">
        <h2>Upgrades</h2><span class="line"></span>
        <span class="n">the best use of a budget</span>
      </div>
      <!-- The deck's own bracket travels with the picks (D2/C8): the selector
           keeps its `any` default so a player still DISCOVERS the upgrades
           that would raise it, and the consequence is made impossible to
           miss instead. A format with no commander gets no ceiling (S11). -->
      <Upgrade deckId={id} {stamp} bracket={bundle.bracket ?? null}
               ceiling={hasCommander === true} cards={mainCards} onBundle={fresh}
               brewHref={bundle.brew ? `/brew/${id}` : undefined} cache={upCache} />
    {:else}
      <AskDeck deckId={id} scope={scopeOf(id, bundle.deck.created_at)} cards={refs}
               brewing={brewing(bundle, hasCommander)} />
    {/if}

    {#if panel}
      <DeckPanel {bundle} bind:view={pview} {stamp} ceiling={hasCommander === true}
                 cards={mainCards} {refs} onBundle={fresh} onHide={() => setPanel(false)}
                 {upCache} />
    {:else if wide}
      <!-- Hidden, the panel leaves a handle at the edge it went to: the tabs are
           back in the row, but this is how the panel itself comes back. -->
      <button class="dpshow" type="button" onclick={() => setPanel(true)}
              aria-label="Show the {bundle.llm ? 'Ask and Upgrades' : 'Upgrades'} panel"><span
        class="dpchev" aria-hidden="true">‹</span> {bundle.llm ? 'Ask · Upgrades' : 'Upgrades'}</button>
    {/if}
  </div>
{/if}
