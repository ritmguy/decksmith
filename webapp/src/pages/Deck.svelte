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
          <h1 class="title">{titleCase(bundle.deck.name)}</h1>
        </div>
      </header>
    {:else}
      <header class="pagehead">
        <p class="eyebrow"><a href={withUser('/')} use:link>{bundle.user}</a>
          <span class="sep">/</span><span>{bundle.deck.format}</span></p>
        <h1 class="title">{titleCase(bundle.deck.name)}</h1>
        <div class="identity-rule"></div>
      </header>
    {/if}

    <p class="meta" style="margin:0 0 var(--s3)">
      <Pips identity={bundle.identity} />
      {#if bundle.cmdr}<span>{bundle.cmdr.name}</span><span class="dot">·</span>{/if}
      {#if bundle.deck.detected_bracket}<span>bracket {bundle.deck.detected_bracket}</span><span class="dot">·</span>{/if}
      <span>{bundle.stats.size} cards</span>
    </p>

    <dl class="stats">
      {#each bundle.strip as [label, val, base]}
        <div class="stat">
          <dt>{label}</dt>
          <dd>{val}<span class="base" title={bundle.baseline?.label ?? ''}
            >{base !== null ? `${bundle.baseline?.word ?? 'precon'} ${base}` : ' '}</span></dd>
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
