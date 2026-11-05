<!--
  BrewHome -- `/brew`: the brews in progress, and the way to start another.

  The list comes first when there is one. A brew runs over days (D21), so
  "pick up where I left off" is the visit this page gets most; starting a new
  one is the second thing on it, never hidden.

  A row opens the DECK, not the build (brew-polish item 2). Chris: "Clicking a
  previous created deck should deep link to the deck page, not an explanation
  of the build." The build is one quiet `continue →` at the row's right edge,
  and the deck page carries a chip back to it.

  Graceful absence: with no AI provider every Brew route answers 503 and the
  nav carries no Brew link, so arriving here at all means a typed address or
  an old bookmark. It says so in a sentence and points at what still works.
-->
<script lang="ts">
  import { ApiError, brews, formats, get } from '../../lib/api'
  import { link } from '../../lib/router.svelte'
  import { ago, plural, titleCase } from '../../lib/util'
  import State from '../State.svelte'
  import BrewStart from './BrewStart.svelte'
  import BrewMtga from './BrewMtga.svelte'
  import type { BrewSummary } from '../../lib/types'

  let llm = $state<boolean | null>(null)
  let list = $state<BrewSummary[] | null>(null)
  let error = $state('')
  let names = $state<Record<string, string>>({})

  async function load() {
    error = ''
    try {
      const m = await get('/api/meta')
      llm = !!m.llm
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
    formats().then(fs => (names = Object.fromEntries(fs.map(f => [f.key, f.name]))))
             .catch(() => (names = {}))
  })
</script>

<header class="pagehead">
  <p class="eyebrow"><span>brew</span></p>
  <h1 class="title plain">Brew a deck</h1>
  <p class="meta">Build a 60-card deck together with the AI. It suggests cards and
    measures them against the format; you decide what stays. Start from a card,
    an idea, one of your decks, a deck people already play, or a decklist you paste in.</p>
</header>

{#if llm === false}
  <State kind="empty" text="Brewing needs the AI, and it isn't switched on for this Whetstone."
         action={{ label: 'Your decks', href: '/' }}>
    <p class="note">Everything else still works: pasting a deck in, checking it,
      upgrades and the sideboard guide.</p>
  </State>
{:else if error}
  <State kind="failed" text="Couldn't reach Whetstone." action={{ label: 'Try again', onclick: load }}>
    <p class="note">{error}</p>
  </State>
{:else if llm === null}
  <State kind="loading" text="Opening your brews…" />
{:else}
  <!-- First on the page, above the brews (D59 revised 2026-11-04). It sat at
       the foot as "a chore after a session"; Chris, the first time he came to
       use it: "I don't like it hidden on the bottom of the page." Idle it is
       one heading and one row, so it costs the list below almost nothing. -->
  <BrewMtga />

  {#if list?.length}
    <div class="layerhead">
      <h2>Your brews</h2><span class="line"></span>
      <span class="n">{plural(list.length, 'brew')}</span>
    </div>
    <ul class="brewlist">
      {#each list as b (b.deck_id)}
        <li class="brewitem">
          <a class="brewrow" href="/deck/{b.deck_id}" use:link>
            <span class="brewrname">{titleCase(b.name)}</span>
            <span class="brewrmeta">
              <span>{names[b.format] ?? titleCase(b.format)}</span><span class="dot">·</span>
              <span>main <span class="n">{b.main}</span></span><span class="dot">·</span>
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

  <div class="layerhead" class:brewstarthead={!!list?.length}>
    <h2>Start a brew</h2><span class="line"></span>
  </div>
  <BrewStart />
{/if}
