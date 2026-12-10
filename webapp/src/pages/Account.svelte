<!--
  Account -- who you are signed in as, and changing your password.

  Kept small on purpose. There is no email, no avatar and no profile: an
  account is a name, a password and a file of decks (plan multi-user D7). A
  forgotten password is reset from the CLI by whoever runs the app (D6), so the
  only self-serve act left is changing a password you still know.

  Changing it bumps the session epoch server-side (D9): this device gets a
  fresh cookie with the 200, and every other device is signed out on its next
  request. The success line says so, because "why am I signed out on my phone"
  is otherwise a mystery.

  Prices (plans/regional-settings.md): which market every price is read in,
  TCGplayer dollars or Cardmarket euros, kept in this member's own file. A
  choice saves as it is made, with no button: two options and a Save beside
  them is a form for one click. The server re-checks the decks whose stored
  findings carry money before it answers, so the next deck page agrees.

  Sign out and, for an admin, the usage page live HERE at every width (sweep
  S4). On a phone the nav keeps only `?` and the name pill pinned right -- the
  pill is the way to this page -- because four things pinned there left the
  page links about 130px to scroll in. The desktop nav still carries both.
-->
<script lang="ts">
  import { get, post, ApiError, signedOut } from '../lib/api'
  import { link } from '../lib/router.svelte'
  import State from '../components/State.svelte'
  import type { Base, Me, Money } from '../lib/types'

  let me = $state<Base | Me | null>(null)
  let error = $state('')

  // `/api/meta`, not `/api/auth/me`: the same identity, but a 401 on it goes
  // to sign-in by itself, where `/api/auth/*` deliberately does not.
  function load() {
    error = ''
    get('/api/meta').then(m => (me = m)).catch(e => (error = String(e.message ?? e)))
  }
  $effect(() => {
    document.title = 'account · Whetstone'
    load()
  })

  let current = $state('')
  let fresh = $state('')
  let confirm = $state('')
  let busy = $state(false)
  let err = $state('')
  let done = $state(false)

  const sentence = (s: string) => {
    const t = s.trim()
    return t ? t[0].toUpperCase() + t.slice(1) + (/[.!?]$/.test(t) ? '' : '.') : t
  }

  async function change(e: SubmitEvent) {
    e.preventDefault()
    if (busy) return
    err = ''
    done = false
    if (!current) { err = 'Enter your current password.'; return }
    if (fresh.length < 8) { err = 'Your new password needs at least 8 characters.'; return }
    if (fresh !== confirm) { err = "The two new passwords don't match."; return }
    busy = true
    try {
      const r: Me = await post('/api/auth/password', { current, new: fresh })
      if (me) me.user = r.user
      current = ''; fresh = ''; confirm = ''
      done = true
    } catch (x) {
      // A 401 from this route is USUALLY "current password is wrong", which
      // is a sentence for the form. But the session can also have lapsed
      // under the page, and the server answers that with the same status and
      // `detail: "signed out"` -- that one is a trip to sign-in, not a message
      // telling someone their password is "signed out".
      if (x instanceof ApiError && x.status === 401 && x.message === 'signed out'
          && signedOut('/api/meta', 401)) return
      err = sentence(x instanceof Error ? x.message : String(x))
    } finally {
      busy = false
    }
  }

  // The two markets, as a player would pick between them. Each is that
  // market's OWN price, not the other converted -- said under the choice,
  // because "euros" alone reads as "the dollar price in euros".
  const MARKETS: { key: Money['market']; name: string; source: string; where: string }[] = [
    { key: 'usd', name: 'US dollars', source: 'TCGplayer', where: 'the usual prices in North America' },
    { key: 'eur', name: 'Euros', source: 'Cardmarket', where: 'the usual prices in Europe' },
  ]
  const chosen = $derived(me && 'money' in me ? me.money.market : null)
  let saving = $state<Money['market'] | null>(null)
  let marketErr = $state('')
  let marketDone = $state('')

  async function chooseMarket(key: Money['market']) {
    if (!me || saving || key === chosen) return
    saving = key
    marketErr = ''
    marketDone = ''
    try {
      const r: Base & { rechecked: number; left: number } =
        await post('/api/account/market', { market: key })
      me = { ...me, money: r.money }
      const m = MARKETS.find(x => x.key === r.money.market)!
      marketDone = `Saved: every price is now ${m.source}'s, in ${m.name.toLowerCase()}.`
        + (r.rechecked ? ` ${r.rechecked === 1 ? 'One deck was' : `${r.rechecked} decks were`}`
           + ' re-checked to match.' : '')
        + (r.left ? ` ${r.left === 1 ? 'One more deck' : `${r.left} more decks`}`
           + ' will be re-checked within the hour.' : '')
    } catch (x) {
      marketErr = sentence(x instanceof Error ? x.message : String(x))
    } finally {
      saving = null
    }
  }

  let leaving = $state(false)
  async function signOut() {
    leaving = true
    try { await post('/api/auth/logout') } catch { /* the sign-in page will say */ }
    location.assign('/login')
  }
</script>

{#if me}
  <header class="pagehead">
    <p class="eyebrow"><span>account</span></p>
    <h1 class="title">{me.user}</h1>
    <p class="meta">{me.admin ? 'Admin' : 'Member'}
      <span class="dot">·</span> your decks are private to this account</p>
  </header>

  {#if 'money' in me}
    <section class="layer">
      <div class="layerhead kind-ref"><h2>Prices</h2><span class="line"></span></div>
      <p class="acctnote">Every price in Whetstone comes from one card market: deck bills,
        budgets, upgrades and the AI's picks. Each market's own prices, not converted.</p>
      <fieldset class="acctchoices" disabled={saving !== null}>
        <legend class="vh">Read prices in</legend>
        {#each MARKETS as m (m.key)}
          <label class="acctchoice" class:on={chosen === m.key}>
            <input type="radio" name="price-market" value={m.key} checked={chosen === m.key}
                   onchange={() => chooseMarket(m.key)} />
            <span class="acctchoicetext">
              <span class="acctchoicename">{m.name} <span class="acctchoicesign">({m.key === 'usd' ? '$' : '€'})</span></span>
              <span class="acctchoicemeta">{m.source}: {m.where}{saving === m.key ? ' · saving…' : ''}</span>
            </span>
          </label>
        {/each}
      </fieldset>
      {#if marketErr}<p class="formmsg err" role="alert">{marketErr}</p>{/if}
      {#if marketDone}<p class="formmsg ok" role="status">{marketDone}</p>{/if}
    </section>
  {/if}

  <section class="layer">
    <div class="layerhead kind-ref"><h2>Change password</h2><span class="line"></span></div>
    <form class="authform acctform" onsubmit={change} novalidate>
      <!-- Password managers file a changed password under a username; with no
           username field on the form they guess, or offer to save a new
           login with no name at all. Hidden, read-only, and the real name. -->
      <input type="text" name="username" autocomplete="username" value={me.user}
             readonly hidden />
      <label>Current password
        <input name="current-password" type="password" autocomplete="current-password"
               bind:value={current} disabled={busy} oninput={() => (done = false)} />
      </label>
      <label>New password
        <input name="new-password" type="password" autocomplete="new-password"
               aria-describedby="acct-new-hint"
               bind:value={fresh} disabled={busy} oninput={() => (done = false)} />
        <span class="hint" id="acct-new-hint">At least 8 characters.</span>
      </label>
      <label>New password again
        <input name="confirm-password" type="password" autocomplete="new-password"
               bind:value={confirm} disabled={busy} oninput={() => (done = false)} />
      </label>
      {#if err}<p class="formmsg err" role="alert">{err}</p>{/if}
      {#if done}
        <p class="formmsg ok" role="status">Password changed — your other devices
          are signed out.</p>
      {/if}
      <div class="actions">
        <button class="btn primary" type="submit" disabled={busy}>
          {busy ? 'Changing…' : 'Change password'}</button>
      </div>
    </form>
  </section>

  {#if me.admin}
    <section class="layer">
      <div class="layerhead kind-ref"><h2>Admin</h2><span class="line"></span></div>
      <p class="acctnote">Who has an account, and how much of the model each
        member has used.</p>
      <a class="btn" href="/admin" use:link>Members and usage</a>
    </section>
  {/if}

  <section class="layer">
    <div class="layerhead kind-ref"><h2>Sign out</h2><span class="line"></span></div>
    <p class="acctnote">Signs out this device only. Changing your password, above,
      signs out all the others.</p>
    <button class="btn" type="button" onclick={signOut} disabled={leaving}>Sign out</button>
  </section>
{:else if error}
  <State kind="failed" text="Couldn't reach Whetstone."
         action={{ label: 'Try again', onclick: load }}>
    <p class="note">{error}</p>
  </State>
{:else}
  <State kind="loading" text="Reading your account…" />
{/if}
