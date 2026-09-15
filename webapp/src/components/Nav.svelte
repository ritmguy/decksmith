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
-->
<script lang="ts">
  import { get, post } from '../lib/api'
  import { link, route } from '../lib/router.svelte'
  import type { Base } from '../lib/types'

  let { bare = false }: { bare?: boolean } = $props()

  let meta = $state<Base | null>(null)
  $effect(() => {
    if (bare) return
    get('/api/meta').then(m => (meta = m)).catch(() => {})
  })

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

<nav class="bar" class:bare>
  {#if bare}
    <span class="mark">Whetstone</span>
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
        <a class="who" href="/account" use:link title="Your account"
           aria-current={here('/account') ? 'page' : undefined}>{meta.user}</a>
        <button class="navlink signout" type="button" onclick={signOut}
                disabled={leaving}>Sign out</button>
      </span>
    {/if}
  {/if}
</nav>
