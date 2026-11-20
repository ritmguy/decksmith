<!--
  Admin -- every member's LLM usage, for whoever runs the app.

  The one page that crosses accounts (plan multi-user D5), and it crosses them
  for usage rows only: the server reads each member's `llm_usage`, never their
  decks, and answers 403 to anyone who is not an admin however they got here
  (D17). The nav only decides whether to offer the link.

  No cap is enforced (D4): this page exists so a cap, if one is ever wanted, is
  decided with the numbers rather than guessed. TOKENS, never dollars -- there
  is no price table in the repo (D16), and a dollar column would be a confident
  wrong number the day a price changes.

  Every member is a row, including one with no calls: zero is a measurement,
  and a member missing from the table would read as "not counted".
-->
<script lang="ts">
  import { get, ApiError } from '../lib/api'
  import { ago } from '../lib/util'
  import State from '../components/State.svelte'
  import type { UsageMember, UsagePayload } from '../lib/types'

  let data = $state<UsagePayload | null>(null)
  let error = $state('')
  let forbidden = $state(false)

  function load() {
    error = ''
    forbidden = false
    data = null
    get('/api/admin/usage')
      .then((d: UsagePayload) => (data = d))
      .catch(e => {
        if (e instanceof ApiError && e.status === 403) forbidden = true
        else error = String(e.message ?? e)
      })
  }
  $effect(() => {
    document.title = 'usage · Whetstone'
    load()
  })

  const TOKENS = ['input_tokens', 'output_tokens', 'cache_read', 'cache_write'] as const

  // Heaviest user first, so the row a cap decision would be about is on top;
  // ties (most often everyone at zero) fall back to the name.
  const rows = $derived(
    [...(data?.members ?? [])].sort((a, b) => b.calls - a.calls || a.user.localeCompare(b.user)),
  )
  // One column per route that has a call, read from the rows rather than
  // listed here. The list was ['ask', 'brief', 'build', 'brew'], so a route
  // added later never got a column: on 2026-11-20 chris's 15 review,
  // note-write and note-check calls showed only in "All" (102 of 117 calls
  // had a column). Retired routes (brief, build) keep theirs while old calls
  // exist. Alphabetical, so a column stays put while the counts move, and the
  // two note routes sit side by side.
  const ROUTES = $derived(
    [...new Set(rows.flatMap(m => Object.keys(m.routes ?? {})))].sort(),
  )
  const total = $derived.by(() => {
    const t = { calls: 0, input_tokens: 0, output_tokens: 0, cache_read: 0, cache_write: 0,
                routes: {} as Record<string, number> }
    for (const m of rows) {
      t.calls += m.calls
      for (const k of TOKENS) t[k] += m[k]
      for (const [r, c] of Object.entries(m.routes ?? {})) t.routes[r] = (t.routes[r] ?? 0) + c
    }
    return t
  })

  // Whether the table is wider than its wrapper, which is when the page says
  // to scroll sideways. Measured, because the route columns come from the data.
  let wrap = $state<HTMLDivElement | null>(null)
  let overflows = $state(false)
  $effect(() => {
    const el = wrap
    if (!el) return
    const check = () => (overflows = el.scrollWidth > el.clientWidth + 1)
    const ro = new ResizeObserver(check)
    ro.observe(el)
    if (el.firstElementChild) ro.observe(el.firstElementChild)
    check()
    return () => ro.disconnect()
  })

  const n = (v: number | undefined) => (v ?? 0).toLocaleString()
  const when = (m: UsageMember) => (m.last_at ? ago(m.last_at) : 'never')
  const full = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : '')
</script>

{#if data}
  <header class="pagehead">
    <p class="eyebrow"><span>admin</span></p>
    <h1 class="title plain">LLM usage</h1>
    <p class="meta">Every member's calls to the language model, counted in tokens.
      Read from each member's usage log — never from their decks.</p>
  </header>

  {#if rows.length}
    <p class="note usagescroll" class:on={overflows}>Tokens and last used are further right — scroll
      the table sideways.</p>
    <div class="tblwrap usagewrap" bind:this={wrap}>
      <table class="usage">
        <thead>
          <tr class="grouphead">
            <th></th>
            <th colspan={ROUTES.length + 1} class="grp"><span>calls</span></th>
            <th colspan="4" class="grp"><span>tokens</span></th>
            <th></th>
          </tr>
          <tr>
            <th>Member</th>
            <th class="num">All</th>
            {#each ROUTES as r (r)}<th class="num">{r}</th>{/each}
            <th class="num">Input</th>
            <th class="num">Output</th>
            <th class="num">Cache read</th>
            <th class="num">Cache write</th>
            <th class="num">Last used</th>
          </tr>
        </thead>
        <tbody>
          {#each rows as m (m.user)}
            <tr class:idle={!m.calls}>
              <td class="member">{m.user}</td>
              <td class="num strong">{n(m.calls)}</td>
              {#each ROUTES as r (r)}
                <td class="num" class:zero={!m.routes?.[r]}>{n(m.routes?.[r])}</td>
              {/each}
              {#each TOKENS as k (k)}
                <td class="num" class:zero={!m[k]}>{n(m[k])}</td>
              {/each}
              <td class="num when" class:zero={!m.last_at} title={full(m.last_at)}>{when(m)}</td>
            </tr>
          {/each}
        </tbody>
        {#if rows.length > 1}
          <tfoot>
            <tr>
              <td class="member">All members</td>
              <td class="num strong">{n(total.calls)}</td>
              {#each ROUTES as r (r)}<td class="num">{n(total.routes[r])}</td>{/each}
              {#each TOKENS as k (k)}<td class="num">{n(total[k])}</td>{/each}
              <td></td>
            </tr>
          </tfoot>
        {/if}
      </table>
    </div>
    <p class="note usagenote">Ask is the deck page's questions; brew is every
      model call in a Brew turn, several per turn when it looks things up;
      review is a Match log game review, and note-write and note-check write
      that review's notes and check each one. Brief and build were the
      Commander builder, retired 2026-11-05, and show only where old calls were
      counted. No cap is applied.</p>
  {:else}
    <State kind="empty" text="No members yet." />
  {/if}
{:else if forbidden}
  <State kind="empty" text="Admins only."
         action={{ label: 'Your decks', href: '/' }}>
    <p class="note">This page lists every member's LLM usage, so only an admin
      account can open it.</p>
  </State>
{:else if error}
  <State kind="failed" text="Couldn't reach Whetstone."
         action={{ label: 'Try again', onclick: load }}>
    <p class="note">{error}</p>
  </State>
{:else}
  <State kind="loading" text="Reading usage…" />
{/if}
