<!--
  Login -- signing in and joining, on one page.

  One page and not two because the person arriving here is often someone a
  friend just sent a deck link to: they have no account yet, and a sign-in form
  with a small "register" link under it makes joining look like the exception.
  So joining gets a panel of equal weight beside the sign-in form, stacked under
  it on a phone. Since 2026-11-18 sign-up is CLOSED unless the operator opens
  it (`auth.signup_open`; multi-user D3 amended). Then the panel still answers
  "how do I join?" with a sentence instead of a form: the newcomer's question
  doesn't change when the answer does.

  Arrived at by a full page load and left by one (D20). `?next=` is where the
  401 came from; it is honoured only when it resolves to THIS origin, or a
  crafted link could use the sign-in as a redirect to somewhere else.

  No client-side rule for names beyond the hint: the server owns `USER_NAME`
  and says what is wrong in `detail`, and a copy of the regex here is how the
  two would drift. The two checks that ARE here are ones the server cannot
  make -- whether the confirm box matches -- or that save a round trip on the
  one rule a person is most likely to trip (8 characters).
-->
<script lang="ts">
  import { get, post, ApiError } from '../lib/api'
  import { link, route } from '../lib/router.svelte'
  import type { Me, SignupState } from '../lib/types'

  $effect(() => { document.title = 'sign in · Whetstone' })

  /** Where to go after signing in. Same-origin paths only, and never back to
      this page. Parsed with `URL` rather than prefix-checked alone: browsers
      read `/\evil.example`, and `/<TAB>/evil.example` with the tab stripped,
      as `//` -- which a `startsWith('//')` test alone would wave through. */
  function safeNext(raw: string | null): string {
    if (!raw || !raw.startsWith('/') || raw.startsWith('//')) return '/'
    try {
      const u = new URL(raw, location.origin)
      if (u.origin !== location.origin || u.pathname === '/login') return '/'
      return u.pathname + u.search + u.hash
    } catch { return '/' }
  }
  const next = safeNext(route.params.get('next'))

  /** The server speaks in lowercase fragments ("wrong name or password"); the
      page speaks in sentences. */
  const sentence = (s: string) => {
    const t = s.trim()
    if (!t) return t
    return t[0].toUpperCase() + t.slice(1) + (/[.!?]$/.test(t) ? '' : '.')
  }

  // Already signed in (a shared laptop, or a bookmark to /login): say so, so
  // that signing in again reads as switching person, not as "did it forget
  // me?". A 401 here is the normal case and says nothing.
  let already = $state<string | null>(null)
  $effect(() => {
    get('/api/auth/me').then((m: Me) => (already = m.user)).catch(() => {})
  })

  // ------------------------------------------------------------- sign in
  let inName = $state('')
  let inPass = $state('')
  let inErr = $state('')
  let inBusy = $state(false)
  // D12's lockout, counted down on the button rather than left for the person
  // to discover by pressing it again and doubling it.
  let lockedUntil = $state(0)
  let now = $state(Date.now())
  const wait = $derived(Math.max(0, Math.ceil((lockedUntil - now) / 1000)))
  $effect(() => {
    if (!lockedUntil) return
    const t = setInterval(() => {
      now = Date.now()
      if (now >= lockedUntil) { lockedUntil = 0; inErr = '' }
    }, 250)
    return () => clearInterval(t)
  })

  async function signIn(e: SubmitEvent) {
    e.preventDefault()
    if (inBusy || wait) return
    inErr = ''
    if (!inName.trim() || !inPass) { inErr = 'Enter your name and your password.'; return }
    inBusy = true
    try {
      await post('/api/auth/login', { name: inName.trim(), password: inPass })
      location.assign(next)
    } catch (err) {
      inBusy = false
      if (err instanceof ApiError && err.status === 429) {
        const secs = Number(err.body?.retry_after) || 30
        lockedUntil = Date.now() + secs * 1000
        now = Date.now()
      }
      inErr = sentence(err instanceof Error ? err.message : String(err))
    }
  }

  // ------------------------------------------------------ create account
  // null until the server says. Neither the form nor the "ask" line renders
  // before then, so a closed page never flashes a form it would take back.
  // A failed check reads as closed, the server's own default.
  let signupOpen = $state<boolean | null>(null)
  $effect(() => {
    get('/api/auth/signup').then((s: SignupState) => (signupOpen = !!s.open))
      .catch(() => (signupOpen = false))
  })
  let upName = $state('')
  let upPass = $state('')
  let upConfirm = $state('')
  let upErr = $state('')
  let upBusy = $state(false)

  async function signUp(e: SubmitEvent) {
    e.preventDefault()
    if (upBusy) return
    upErr = ''
    if (!upName.trim()) { upErr = 'Pick a name.'; return }
    if (upPass.length < 8) { upErr = 'Your password needs at least 8 characters.'; return }
    if (upPass !== upConfirm) { upErr = "The two passwords don't match."; return }
    upBusy = true
    try {
      await post('/api/auth/signup', { name: upName.trim(), password: upPass })
      location.assign(next)
    } catch (err) {
      upBusy = false
      if (err instanceof ApiError && err.status === 409) {
        upErr = `“${upName.trim().toLowerCase()}” is already taken — pick another name, or sign in if it's you.`
      } else {
        upErr = sentence(err instanceof Error ? err.message : String(err))
      }
    }
  }
</script>

<header class="pagehead">
  <h1 class="title plain">{signupOpen ? 'Sign in or join' : 'Sign in'}</h1>
  <p class="meta">Whetstone measures your decks against what the format really
    plays. Your decks are private to your account.</p>
  <!-- For the person a friend just sent here, deciding whether to join: the
       guide needs no account, so they can read what this is first. -->
  <p class="meta authguide"><a href="/guide" use:link>How Whetstone works</a></p>
</header>

{#if already}
  <p class="formmsg ok authalready">You're signed in as <b>{already}</b>.
    <a href={next}>Carry on</a>, or sign in as someone else below.</p>
{/if}

<div class="authgrid">
  <section class="authpanel" aria-labelledby="in-h">
    <h2 id="in-h">Sign in</h2>
    <p class="authlede">Already a member? Use your name and password.</p>
    <form class="authform" onsubmit={signIn} novalidate>
      <label>Name
        <input name="username" autocomplete="username" autocapitalize="none"
               autocorrect="off" spellcheck="false" maxlength="32"
               bind:value={inName} disabled={inBusy} />
      </label>
      <label>Password
        <input name="password" type="password" autocomplete="current-password"
               bind:value={inPass} disabled={inBusy} />
      </label>
      {#if inErr}
        <p class="formmsg err" role="alert">{inErr}{#if wait}{' '}Try again in
          <span class="waited">{wait}s</span>.{/if}</p>
      {/if}
      <div class="actions">
        <button class="btn primary" type="submit" disabled={inBusy || wait > 0}>
          {inBusy ? 'Signing in…' : wait ? `Wait ${wait}s` : 'Sign in'}</button>
      </div>
    </form>
    <p class="note authforgot">Forgot your password? There's no email reset —
      ask whoever runs this Whetstone to set a new one for you.</p>
  </section>

  {#if signupOpen === false}
  <section class="authpanel" aria-labelledby="up-h">
    <h2 id="up-h">New here?</h2>
    <p class="authlede">Accounts are made by whoever runs this Whetstone. Ask
      them for one: they'll give you a name and a password to sign in with.</p>
  </section>
  {:else if signupOpen}
  <section class="authpanel" aria-labelledby="up-h">
    <h2 id="up-h">New here? Create an account</h2>
    <p class="authlede">A name and a password is all it takes. No email.</p>
    <form class="authform" onsubmit={signUp} novalidate>
      <label>Name
        <input name="new-username" autocomplete="username" autocapitalize="none"
               autocorrect="off" spellcheck="false" maxlength="32"
               aria-describedby="up-name-hint"
               bind:value={upName} disabled={upBusy} />
        <span class="hint" id="up-name-hint">Letters, numbers, - and _, up to
          32. Capitals are saved as lowercase.</span>
      </label>
      <label>Password
        <input name="new-password" type="password" autocomplete="new-password"
               aria-describedby="up-pass-hint"
               bind:value={upPass} disabled={upBusy} />
        <span class="hint" id="up-pass-hint">At least 8 characters.</span>
      </label>
      <label>Password again
        <input name="confirm-password" type="password" autocomplete="new-password"
               bind:value={upConfirm} disabled={upBusy} />
      </label>
      {#if upErr}<p class="formmsg err" role="alert">{upErr}</p>{/if}
      <div class="actions">
        <button class="btn primary" type="submit" disabled={upBusy}>
          {upBusy ? 'Creating…' : 'Create account'}</button>
      </div>
    </form>
  </section>
  {/if}
</div>
