<script lang="ts">
  import { get, post, del } from '../lib/api'
  import { link, withUser, route, setParams, navigate } from '../lib/router.svelte'
  import { COLOR, ago, plural, nice, titleCase } from '../lib/util'
  import Pips from '../components/Pips.svelte'
  import DeckCards from '../components/DeckCards.svelte'
  import Findings from '../components/Findings.svelte'
  import Upgrade from '../components/Upgrade.svelte'
  import AskDeck from '../components/AskDeck.svelte'
  import { askbus } from '../lib/askbus.svelte'

  let { id }: { id: number } = $props()
  let bundle = $state<any | null>(null)
  let tab = $state('cards')
  let stamp = $state(0)
  let error = $state('')

  const run = $derived(route.params.get('run'))
  $effect(() => {
    get(`/api/deck/${id}${run ? `?run=${run}` : ''}`)
      .then(b => { bundle = b; document.title = `${b.deck.name} · Whetstone` })
      .catch(e => (error = String(e.message ?? e)))
  })

  // "Explain this" fires from a finding; the chat lives in another tab. The
  // question waits on the bus, AskDeck consumes it when it mounts here.
  $effect(() => { if (askbus.pending) tab = 'ask' })

  function fresh(b: any) { bundle = b; stamp += 1 }
  async function recheck() { fresh(await post(`/api/deck/${id}/audit`)) }

  // Deleting is two clicks, never one: the confirm state is the guard, since
  // there is no undo and a deck is somebody's evening.
  let confirming = $state(false)
  async function remove() {
    try {
      await del(`/api/deck/${id}`)
      navigate(withUser('/'))
    } catch (e: any) {
      error = String(e.message ?? e)
    }
  }

  // Renaming is reversible, so it takes no confirm step -- unlike deleting,
  // which is two clicks because a deck is somebody's evening. Enter commits,
  // Escape abandons, blur commits: all three because a text field that only
  // responds to a button is a field people lose work in.
  let renaming = $state(false)
  let nameDraft = $state('')
  let renameBusy = $state(false)
  let nameEl = $state<HTMLInputElement | null>(null)

  function openRename() {
    nameDraft = bundle.deck.name
    renaming = true
  }
  async function commitRename() {
    if (!renaming || renameBusy) return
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
    : arch.kind === 'unavailable' ? `no ${bundle.deck.format} field ingested`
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
  const nErr = $derived(bundle?.findings.filter((f: any) => f.severity === 'error').length ?? 0)
  const nWarn = $derived(bundle?.findings.filter((f: any) => f.severity === 'warn').length ?? 0)
  const viewingOld = $derived(bundle && bundle.runs.length && bundle.current !== bundle.runs[0].run_id)
</script>

{#if error}
  <div class="empty"><p>{error}</p></div>
{:else if bundle}
  <div style="--accent:{a1};--accent-2:{a2}">
    {#if bundle.cmdr?.print}
      <header class="banner">
        <span class="artcrop">
          <img src={bundle.cmdr.print.image_normal} alt={bundle.cmdr.name} decoding="async" />
        </span>
        <span class="wash"></span>
        <div class="btext">
          <p class="eyebrow"><a href={withUser('/')} use:link>{bundle.user}</a>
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
        </div>
      </header>
    {:else}
      <header class="pagehead">
        <p class="eyebrow"><a href={withUser('/')} use:link>{bundle.user}</a>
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
        <div class="identity-rule"></div>
      </header>
    {/if}

    <p class="meta" style="margin:0 0 var(--s3)">
      <Pips identity={bundle.identity} />
      {#if bundle.cmdr}<span>{bundle.cmdr.name}</span><span class="dot">·</span>{/if}
      {#if bundle.deck.detected_bracket}<span>bracket {bundle.deck.detected_bracket}</span><span class="dot">·</span>{/if}
      <span>{bundle.stats.size} cards</span>
      {#if arch && arch.kind !== 'unavailable'}
        <span class="dot">·</span>
        <span class="arch">
          <span class:unmatched={arch.kind !== 'archetype' && arch.kind !== 'declared'}
            >{archLabel}</span>
          {#if arch.kind === 'declared'}<span class="said">you said</span>{/if}
          <button class="archbtn" onclick={openArch}
            >{arch.kind === 'archetype' || arch.kind === 'declared' ? 'change' : 'set it'}</button>
        </span>
      {/if}
    </p>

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
      <!-- The population comes with each ROW. A Commander deck's mana is
           measured against 190 precons and its curve, salt and tutors against
           812 player decks; one word for the whole strip would be wrong for
           four of the six. -->
      {#each bundle.strip as [label, val, base, who]}
        <div class="stat">
          <dt>{label}</dt>
          <dd>{val}<span class="base" title={bundle.baseline?.label ?? ''}
            >{base !== null ? `${who || 'precon'} ${base}` : ' '}</span></dd>
        </div>
      {/each}
    </dl>

    <nav class="tabs">
      <button class="tab" class:active={tab === 'cards'} onclick={() => (tab = 'cards')}>
        Cards <span class="tn">{bundle.stats.size}</span></button>
      <button class="tab" class:active={tab === 'findings'} onclick={() => (tab = 'findings')}>
        Findings <span class="tn">{bundle.findings.length}</span>
        {#if nErr}<span class="tdot err" title={plural(nErr, 'problem')}></span>
        {:else if nWarn}<span class="tdot wrn" title={plural(nWarn, 'warning')}></span>{/if}
      </button>
      <button class="tab" class:active={tab === 'upgrades'} onclick={() => (tab = 'upgrades')}>
        Upgrades</button>
      {#if bundle.llm}
        <button class="tab" class:active={tab === 'ask'} onclick={() => (tab = 'ask')}>
          Ask</button>
      {/if}
    </nav>

    {#if tab === 'cards'}
      <DeckCards {bundle} onBundle={fresh} />
    {:else if tab === 'findings'}
      {#if bundle.runs.length}
        <div class="runs">
          {#if !viewingOld}
            <span class="tlabel">Last checked {ago(bundle.runs[0].created_at)}</span>
          {:else}
            <span class="tlabel">Viewing an older check
              ({ago(bundle.runs.find((r: any) => r.run_id === bundle.current)?.created_at ?? '')})</span>
            <a href={withUser(`/deck/${id}`)} use:link
               onclick={() => setParams({ run: null })}>back to the latest</a>
          {/if}
          {#if bundle.runs.length > 1}
            <details class="history">
              <summary class="listtoggle">older checks</summary>
              <span class="hlist">
                {#each bundle.runs.slice(1, 6) as r (r.run_id)}
                  <a href="#top" title={r.created_at}
                     onclick={e => { e.preventDefault(); setParams({ run: r.run_id }, true) }}>
                    {ago(r.created_at)} · {r.run_id.slice(0, 6)}</a>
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
        <Findings findings={bundle.findings} changes={bundle.changes} llm={bundle.llm} />
      {:else if bundle.runs.length}
        <!-- No findings and a run that produced them: the deck is CLEAN.
             Saying "hasn't been checked yet" under a bar reading "last checked
             2m ago" is the page contradicting itself, and it told the one deck
             that passed everything that nothing had happened. -->
        <div class="empty">
          <p class="clean">Nothing to flag.</p>
          <p>Every check this deck's format has to offer came back inside the
            band it is measured against.</p>
        </div>
      {:else}
        <div class="empty">
          <p>This deck hasn't been checked yet.</p>
          <button class="btn primary" onclick={recheck}>Check this deck</button>
        </div>
      {/if}
    {:else if tab === 'upgrades'}
      <div class="layerhead" style="margin-top:.2rem">
        <h2>Upgrades</h2><span class="line"></span>
        <span class="n">the best use of a budget</span>
      </div>
      <Upgrade deckId={id} {stamp} />
    {:else}
      <AskDeck deckId={id} />
    {/if}

    <footer class="deckfoot">
      {#if confirming}
        <span class="note">Delete <b>{bundle.deck.name}</b> and its
          {bundle.stats.size} cards? This cannot be undone.</span>
        <button class="btn rm" onclick={remove}>Yes, delete it</button>
        <button class="listtoggle explain" style="font-style:normal"
                onclick={() => (confirming = false)}>Keep it</button>
      {:else}
        <button class="listtoggle explain" style="font-style:normal"
                onclick={() => (confirming = true)}>Delete this deck</button>
      {/if}
    </footer>
  </div>
{/if}
