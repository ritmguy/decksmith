<!--
  Nav -- the app's links on the left, the person on the right.

  The right side used to be a row of every user's name, each a link to
  `/?user=<name>`: a switcher, because the web had no idea who was looking.
  Since accounts (plan multi-user D2) it is ONE name, the signed-in one, in the
  100px pill the design system keeps for things standing in for a person, and
  it opens that person's account page. `Admin` appears only for an admin (D17
  -- the server re-checks, this only decides whether to offer the link).

  Props
    bare   the sign-in page: the wordmark and nothing else. Every other link
           would 401 straight back to the page it is already on, and there is
           no person yet to show.

  The guide is the one page open to someone signed OUT -- the sign-in page
  links to it, and it needs no API call. So on `/guide` the nav asks
  `/api/auth/me`, which answers a stranger with a plain 401 instead of the
  redirect every other route's 401 triggers (`api.signedOut`), and draws the
  bare bar with a way back to signing in. `/api/meta` would have bounced the
  reader to the sign-in page they had just come from.

  `?` sits with the person, inside the sticky `.me` cluster, so on a 390px
  phone it stays in reach while the page links scroll under it. It opens
  `HelpDrawer` over the page rather than going anywhere.
-->
<script lang="ts">
  import { get, post } from '../lib/api'
  import { link, route } from '../lib/router.svelte'
  import type { Me } from '../lib/types'
  import HelpDrawer from './HelpDrawer.svelte'

  let { bare = false }: { bare?: boolean } = $props()

  // Only `user` and `admin` are read here, which is exactly `Me` -- so the
  // guide's `/api/auth/me` and every other page's `/api/meta` fill one slot.
  let meta = $state<Me | null>(null)
  let out = $state(false)
  const guide = $derived(route.path === '/guide')
  $effect(() => {
    if (bare || meta) return
    if (guide) {
      get('/api/auth/me').then((m: Me) => { meta = m; out = false }).catch(() => (out = true))
    } else {
      get('/api/meta').then(m => (meta = m)).catch(() => {})
    }
  })

  let helping = $state(false)
  let helpBtn = $state<HTMLButtonElement | null>(null)
  // `preventScroll`: the page behind the drawer stays where the reader left
  // it. Focus alone scrolls the nav back into view, which on a phone that had
  // been scrolled a screen down moved the page the help was about.
  function closeHelp() {
    helping = false
    helpBtn?.focus({ preventScroll: true })
  }

  const here = (p: string) =>
    p === '/' ? route.path === '/' : route.path.startsWith(p)

  let leaving = $state(false)
  // A full page load (D20), and unconditionally: if the POST failed the
  // cookie may still be set, and the sign-in page says so ("You're signed in
  // as ...") rather than this button silently doing nothing.
  async function signOut() {
    leaving = true
    try { await post('/api/auth/logout') } catch { /* see above */ }
    location.assign('/login')
  }
</script>

<nav class="bar" class:bare={bare || (guide && !meta)}>
  {#if bare}
    <span class="mark">Whetstone</span>
  {:else if guide && !meta}
    <!-- Until `/api/auth/me` answers, the wordmark alone: drawing the app's
         links first would flash five links at a signed-out reader and then
         take them away again. -->
    <span class="mark">Whetstone</span>
    {#if out}
      <span class="sp"></span>
      <!-- A full page load, as signing in always is (D20), carrying the guide
           as where to come back to. -->
      <a class="navlink" href="/login?next=%2Fguide">Sign in</a>
    {/if}
  {:else}
    <a class="mark" href="/" use:link>Whetstone</a>
    <a class="navlink" href="/" use:link aria-current={here('/') ? 'page' : undefined}>Decks</a>
    <a class="navlink" href="/build" use:link aria-current={here('/build') || here('/import') ? 'page' : undefined}>Build</a>
    <a class="navlink" href="/command-zone" use:link aria-current={here('/command-zone') ? 'page' : undefined}>Command Zone</a>
    <a class="navlink" href="/sideboard" use:link aria-current={here('/sideboard') ? 'page' : undefined}>Sideboard</a>
    <a class="navlink" href="/corpus" use:link aria-current={here('/corpus') ? 'page' : undefined}>Corpus</a>
    <span class="sp"></span>
    {#if meta}
      {#if meta.admin}
        <a class="navlink" href="/admin" use:link aria-current={here('/admin') ? 'page' : undefined}>Admin</a>
      {/if}
      <span class="me">
        <button class="helpbtn" type="button" bind:this={helpBtn}
                aria-label="Help" aria-haspopup="dialog" aria-expanded={helping}
                aria-controls={helping ? 'help-drawer' : undefined}
                onclick={() => (helping = true)}><span class="q" aria-hidden="true">?</span></button>
        <a class="who" href="/account" use:link title="Your account"
           aria-current={here('/account') ? 'page' : undefined}>{meta.user}</a>
        <button class="navlink signout" type="button" onclick={signOut}
                disabled={leaving}>Sign out</button>
      </span>
    {/if}
  {/if}
</nav>

{#if helping}<HelpDrawer onClose={closeHelp} />{/if}
