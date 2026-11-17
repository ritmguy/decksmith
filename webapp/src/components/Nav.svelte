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

  `?` sits with the person, inside the `.me` cluster, so on a 390px phone it
  stays in reach while the page links scroll. It opens `HelpDrawer` over the
  page rather than going anywhere.

  **The phone (≤40rem, sweep S4).** Only `?` and the name pill stay pinned
  right. Admin and Sign out used to be pinned there too, and on a 390px phone
  the four of them left the page links about 130px to scroll in -- so four
  destinations sat off-screen with nothing saying they were there. Both now
  live on the Account page at every width (the pill is the way there), and
  the desktop nav keeps them. The links scroll in their own strip, which fades
  at an edge where more links continue and carries a `›` on the right, and
  the current page's link is scrolled into view on every navigation: arriving
  at Corpus used to leave its underline off the right edge.
-->
<script lang="ts">
  import { tick } from 'svelte'
  import { get, post } from '../lib/api'
  import { link, route } from '../lib/router.svelte'
  import type { NavMe } from '../lib/types'
  import HelpDrawer from './HelpDrawer.svelte'

  let { bare = false }: { bare?: boolean } = $props()

  // `user` and `admin` are exactly `Me` -- so the guide's `/api/auth/me` and
  // every other page's `/api/meta` fill one slot. `llm` used to ride along to
  // decide whether Brew was offered; Brew always shows since Build retired
  // into it (brew-merge Stage B), and its own page handles no provider.
  let meta = $state<NavMe | null>(null)
  let out = $state(false)
  const guide = $derived(route.path === '/guide')
  $effect(() => {
    if (bare || meta) return
    if (guide) {
      // Signed in is established by the one route that answers a stranger
      // with a plain 401, rather than `/api/meta`, whose 401 would bounce a
      // signed-out reader away from the guide.
      get('/api/auth/me').then((m: NavMe) => {
        meta = m
        out = false
        // Signed in, so `/api/meta` can't bounce anyone now: it carries
        // `arena`, without which Match log vanished from the nav on this one
        // page (screenshot, 2026-11-16).
        get('/api/meta').then((x: NavMe) => (meta = x)).catch(() => {})
      }).catch(() => (out = true))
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

  // The phone strip. `more` / `less`: links continue past the right / left
  // edge. Measured, never assumed -- at 1100px nothing scrolls and neither
  // cue may show.
  let strip = $state<HTMLElement | null>(null)
  let more = $state(false)
  let less = $state(false)
  function measure() {
    const s = strip
    if (!s) return
    // 2px of slack: a subpixel scrollWidth would otherwise leave a `›`
    // pointing at nothing.
    more = s.scrollLeft + s.clientWidth < s.scrollWidth - 2
    less = s.scrollLeft > 2
  }
  $effect(() => {
    const s = strip
    if (!s) return
    const ro = new ResizeObserver(measure)
    ro.observe(s)
    measure()
    return () => ro.disconnect()
  })
  // On every navigation, bring the current link fully into view -- only the
  // strip scrolls, never the page (`scrollIntoView` would move the window
  // too). Waits a tick so `aria-current` has moved first.
  $effect(() => {
    void route.path
    void meta
    const s = strip
    if (!s) return
    tick().then(() => {
      const a = s.querySelector<HTMLElement>('[aria-current=page]')
      if (a) {
        const sr = s.getBoundingClientRect(), ar = a.getBoundingClientRect()
        // Room for the fade and the `›` on the side the link sits against.
        const pad = 40
        if (ar.right > sr.right - pad) s.scrollLeft += ar.right - sr.right + pad
        else if (ar.left < sr.left + pad) s.scrollLeft -= sr.left + pad - ar.left
      }
      measure()
    })
  })
  // The `›` is a pointer, not a page: it nudges the strip on by most of its
  // width, for a reader who does not think to swipe a nav bar.
  function onward() {
    strip?.scrollBy({ left: strip.clientWidth * 0.7, behavior: 'smooth' })
  }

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
    <!-- `display: contents` on a wide screen, so the bar lays out exactly as
         it did; a scrolling strip of its own on a phone. -->
    <span class="navstrip" class:more class:less>
      <span class="navlinks" bind:this={strip} onscroll={measure}>
        <a class="mark" href="/" use:link>Whetstone</a>
        <a class="navlink" href="/" use:link aria-current={here('/') ? 'page' : undefined}>Decks</a>
        <!-- The one way to make a deck since Build retired into it (brew-merge
             M3): Commander and 60-card. Shown without an AI provider too --
             the start page then offers only the import doorway and says why,
             and a member with no key still needs a way to bring a deck in. -->
        <a class="navlink" href="/brew" use:link aria-current={here('/brew') ? 'page' : undefined}>Brew</a>
        <a class="navlink" href="/command-zone" use:link aria-current={here('/command-zone') ? 'page' : undefined}>Command Zone</a>
        <a class="navlink" href="/sideboard" use:link aria-current={here('/sideboard') ? 'page' : undefined}>Sideboard</a>
        <!-- Only once a log has come in (plans/game-memory.md D3): pod members
             who don't play Arena never see it. Sideboard links here for a
             first upload. -->
        {#if meta?.arena || here('/match-log')}
          <a class="navlink" href="/match-log" use:link aria-current={here('/match-log') ? 'page' : undefined}>Match log</a>
        {/if}
        <!-- `Card data`, not `Corpus` (first-look D3): a software word on every
             page. It names both halves of what is there -- every card's role
             tags, and how fresh the sources are. The route stays `/corpus`. -->
        <a class="navlink" href="/corpus" use:link aria-current={here('/corpus') ? 'page' : undefined}>Card data</a>
      </span>
      {#if more}
        <!-- Out of the tab order and hidden from a screen reader: every link
             it points at is already in both, it only scrolls. -->
        <button class="navmore" type="button" tabindex="-1" aria-hidden="true"
                onclick={onward}>›</button>
      {/if}
    </span>
    <span class="sp"></span>
    {#if meta}
      <span class="me">
        {#if meta.admin}
          <a class="navlink deskonly" href="/admin" use:link aria-current={here('/admin') ? 'page' : undefined}>Admin</a>
        {/if}
        <button class="helpbtn" type="button" bind:this={helpBtn}
                aria-label="Help" aria-haspopup="dialog" aria-expanded={helping}
                aria-controls={helping ? 'help-drawer' : undefined}
                onclick={() => (helping = true)}><span class="q" aria-hidden="true">?</span></button>
        <a class="who" href="/account" use:link title="Your account"
           aria-current={here('/account') ? 'page' : undefined}>{meta.user}</a>
        <button class="navlink signout deskonly" type="button" onclick={signOut}
                disabled={leaving}>Sign out</button>
      </span>
    {/if}
  {/if}
</nav>

{#if helping}<HelpDrawer onClose={closeHelp} />{/if}
