<script lang="ts">
  import { route, withUser } from './lib/router.svelte'
  import Nav from './components/Nav.svelte'
  import State from './components/State.svelte'
  import Decks from './pages/Decks.svelte'
  import Deck from './pages/Deck.svelte'
  import Import from './pages/Import.svelte'
  import Sideboard from './pages/Sideboard.svelte'
  import CommandZone from './pages/CommandZone.svelte'
  import Corpus from './pages/Corpus.svelte'
  import CorpusRole from './pages/CorpusRole.svelte'

  const deckMatch = $derived(route.path.match(/^\/deck\/(\d+)$/))
  const roleMatch = $derived(route.path.match(/^\/corpus\/([^/]+)$/))
</script>

<div class="wrap">
  <Nav />
  {#if route.path === '/'}
    <Decks />
  {:else if deckMatch}
    {#key deckMatch[1]}<Deck id={Number(deckMatch[1])} />{/key}
  {:else if route.path === '/import'}
    <Import />
  {:else if route.path === '/sideboard'}
    <Sideboard />
  {:else if route.path === '/command-zone'}
    <CommandZone />
  {:else if route.path === '/corpus'}
    <Corpus />
  {:else if roleMatch}
    {#key roleMatch[1]}<CorpusRole role={decodeURIComponent(roleMatch[1])} />{/key}
  {:else}
    <!-- A 404 is "no data here", not a failure of the engine, so it takes the
         empty state and carries the one action that always works (C7). -->
    <State kind="empty" text="There's nothing at this address."
           action={{ label: 'Your decks', href: withUser('/') }}>
      <p class="note"><span class="badpath">{route.path}</span></p>
    </State>
  {/if}
</div>
