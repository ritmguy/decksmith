<script lang="ts">
  import { route } from './lib/router.svelte'
  import Nav from './components/Nav.svelte'
  import State from './components/State.svelte'
  import Decks from './pages/Decks.svelte'
  import Deck from './pages/Deck.svelte'
  import Build from './pages/Build.svelte'
  import Sideboard from './pages/Sideboard.svelte'
  import CommandZone from './pages/CommandZone.svelte'
  import Corpus from './pages/Corpus.svelte'
  import CorpusRole from './pages/CorpusRole.svelte'
  import Login from './pages/Login.svelte'
  import Account from './pages/Account.svelte'
  import Admin from './pages/Admin.svelte'
  import Guide from './pages/Guide.svelte'
  import Brew from './pages/Brew.svelte'
  import Compare from './pages/Compare.svelte'

  const deckMatch = $derived(route.path.match(/^\/deck\/(\d+)$/))
  const roleMatch = $derived(route.path.match(/^\/corpus\/([^/]+)$/))
  // `/brew` is the list and the start form; `/brew/<id>` one build.
  const brewMatch = $derived(route.path.match(/^\/brew(?:\/(\d+))?$/))
</script>

<div class="wrap">
  <!-- Sign-in is reached by a full page load and left by one (plan D20), so
       this is a plain branch on the path rather than anything stateful. -->
  <Nav bare={route.path === '/login'} />
  {#if route.path === '/login'}
    <Login />
  {:else if route.path === '/guide'}
    <!-- Open to a signed-out reader: it calls no API, and the nav asks who is
         looking without the redirect a 401 normally triggers. -->
    <Guide />
  {:else if route.path === '/account'}
    <Account />
  {:else if route.path === '/admin'}
    <Admin />
  {:else if route.path === '/'}
    <Decks />
  {:else if deckMatch}
    {#key deckMatch[1]}<Deck id={Number(deckMatch[1])} />{/key}
  {:else if route.path === '/build' || route.path === '/import'}
    <!-- One doorway. `/import` is kept as a URL rather than a page: it opens
         this one with the paste dialog up, so a bookmark still works and the
         modal is linkable. Keyed so arriving at one from the other remounts
         and the dialog state matches the address. -->
    {#key route.path}<Build />{/key}
  {:else if brewMatch}
    <!-- Keyed, like the deck page: one brew's stream and draft must not carry
         over into the next one opened from the list. -->
    {#key brewMatch[1] ?? ''}<Brew id={brewMatch[1] ? Number(brewMatch[1]) : null} />{/key}
  {:else if route.path === '/compare'}
    <!-- Not keyed: `?a=&b=` changing is the same page reading new refs. -->
    <Compare />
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
           action={{ label: 'Your decks', href: '/' }}>
      <p class="note"><span class="badpath">{route.path}</span></p>
    </State>
  {/if}
</div>
