<script lang="ts">
  import { route } from './lib/router.svelte'
  import Nav from './components/Nav.svelte'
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
    <div class="empty"><p>Nothing lives at {route.path}.</p></div>
  {/if}
</div>
