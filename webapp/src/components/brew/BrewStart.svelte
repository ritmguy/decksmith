<!--
  BrewStart -- where a brew starts: an invite, three suggestions and one box,
  with the line under it saying what the words read as (plans/brew-merge.md
  M5, M6).

  Build's shape, on Chris's word: "The Brew page is good, but dense. I'd
  prefer to trim it down a lot, looking more like the Build page itself."
  The format select, the Bo1/Bo3 and effort toggles and the name field are
  gone (mockup section 7 says where each went):
  - the format, Bo1/Bo3, a commander and a budget are READ from the words
    (`BrewReads`), and "change" sets any of them. When the words name no
    format, the line asks, and Start waits for a tap (M6, amended
    2026-11-05): nothing picks a format the person didn't see;
  - effort starts by frame on the server (M10: medium for Commander, high for
    60-card) and is the drawer's to change;
  - the name comes from the first reply, as Build's did.

  Commander is a format like any other now (M1): this file used to offer only
  formats without `has_commander`, because Commander was Build's (D22). The
  merge reverses that, so nothing here filters the format table.

  ONE call per pause, for both lines under the box: `/api/brew/read` answers
  the decklist reading (`BrewListHint`, D45) and the words' reading (`reads`)
  together, so this file asks and hands the answer to both.

  A suggestion FILLS the box; it does not send (Build's first-look D2):
  tapping one used to spend a paid turn on what looked like browsing.
-->
<script lang="ts">
  import { brewOpeners, createBrew, formats, readBrewText,
           type BrewStart as StartBody, type Format } from '../../lib/api'
  import { navigate } from '../../lib/router.svelte'
  import { firstTurn } from '../../lib/brew'
  import { market } from '../../lib/money.svelte'
  import BrewListHint from './BrewListHint.svelte'
  import BrewReads, { known, settle, type Choice } from './BrewReads.svelte'
  import type { BrewListRead } from '../../lib/types'

  /** Why Start waits (M6 as amended 2026-11-05). Nothing picks a format
   *  silently any more: an unsure Start used to fall back to Historic, and a
   *  brew can't change format once it starts. */
  const WAIT = 'Pick a format first: a brew can’t change format once it starts.'

  /** The suggestions when the server has none to offer -- one Commander, one
   *  60-card with Bo1 in it, one around a card, so the three show what the
   *  line under the box can read. */
  // The sign is the member's (`lib/money.svelte`): a euro member offered
  // "about $100" would be shown a budget in money they never see elsewhere.
  const FALLBACK = $derived([
    `A Meren graveyard deck for the pod, about ${market().symbol}100`,
    'Izzet prowess for Historic, best of one',
    'Something around The Theorist for Historic',
  ])

  let what = $state('')
  let busy = $state(false)
  let error = $state('')
  let choice = $state<Choice>({})

  let fmts = $state<Format[]>([])
  $effect(() => { formats().then(fs => (fmts = fs)).catch(() => (fmts = [])) })

  // ------------------------------------------------------------ the reading
  let read = $state<BrewListRead | null>(null)
  // A reading that failed still has to ASK: with no line, an unsure Start
  // would have nothing to tap and could never start.
  let failed = $state(false)
  // The text `read` answers, so Start can tell a stale reading from a fresh one.
  let readFor = ''
  let seq = 0

  $effect(() => {
    const t = what
    const f = choice.format
    if (!t.trim()) {
      seq++
      read = null
      failed = false
      readFor = ''
      return
    }
    const mine = ++seq
    // ~400ms (brief section 8): long enough to wait out a typed word, short
    // enough that the line has changed by the time the eye drops to it.
    const timer = setTimeout(() => {
      readBrewText(t, f || undefined)
        .then(r => { if (mine === seq) { read = r; failed = false; readFor = t } })
        .catch(() => { if (mine === seq) { read = null; failed = true; readFor = '' } })
    }, 400)
    return () => clearTimeout(timer)
  })

  const settled = $derived(settle(read?.reads, choice, fmts))
  const anyChoice = $derived(Object.values(choice).some(v => v !== undefined))
  const ready = $derived(known(settled))
  // Set when Start is pressed while the format is unknown; the note says why
  // on a phone, where the button's tooltip never shows.
  let nudge = $state(false)
  let under = $state<HTMLElement | null>(null)

  // ------------------------------------------------------------ suggestions
  let starters = $state<string[]>([])
  $effect(() => { openers().then(s => (starters = s)) })

  /** `/api/brew/openers` answers three strings (Build's `{text, share, ...}`
   *  openers retired with it, Stage B). The fallbacks fill any gap, so the
   *  page always offers three. */
  async function openers(): Promise<string[]> {
    let got: string[] = []
    try {
      got = (await brewOpeners()).openers.filter(t => typeof t === 'string' && !!t.trim())
    } catch { /* the fallbacks stand in */ }
    return [...got, ...FALLBACK.filter(f => !got.includes(f))].slice(0, 3)
  }

  let box = $state<HTMLTextAreaElement | null>(null)
  function use(text: string) {
    what = text
    queueMicrotask(() => {
      box?.focus()
      box?.setSelectionRange(text.length, text.length)
    })
  }

  // ------------------------------------------------------------ start
  async function start(e?: SubmitEvent) {
    e?.preventDefault()
    const text = what.trim()
    if (!text || busy) return
    busy = true
    error = ''
    try {
      // Start pressed inside the pause: read what the box holds NOW, so the
      // format sent is the one these words say, not the last ones'.
      let r = read
      if (readFor !== what) {
        try {
          r = await readBrewText(what, choice.format || undefined)
          read = r
          readFor = what
        } catch { /* start on what we have */ }
      }
      const s = settle(r?.reads, choice, fmts)
      // Start waits for a format the person can see. Enter lands here too.
      if (!known(s) || !s.format) {
        if (!r) failed = true
        nudge = true
        queueMicrotask(() => under?.querySelector<HTMLElement>('.brewpick button')?.focus())
        return
      }
      const body: StartBody = { seed: { kind: 'idea', text }, format: s.format }
      if (s.frame === 'constructed' && s.bo) body.bo = s.bo
      if (s.frame === 'commander') {
        if (s.commander) body.commander = s.commander.name
        if (s.budget != null) body.budget = s.budget
        if (s.bracket != null) body.bracket = s.bracket
      }
      const made = await createBrew(body)
      firstTurn.set(made.deck_id, text)
      navigate(`/brew/${made.deck_id}`)
    } catch (err: any) {
      error = String(err.message ?? err)
    } finally {
      busy = false
    }
  }

  // Enter starts, Shift+Enter breaks the line: the workspace's box does the
  // same, and a pasted list arrives by paste, not by Enter.
  function key(e: KeyboardEvent) {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault()
      ;(e.currentTarget as HTMLTextAreaElement).form?.requestSubmit()
    }
  }
</script>

<div class="brewinviteblock">
  <h2 class="brewinvite" id="bs-invite">What do you want to build?</h2>
  <p class="brewground">A commander, a card you opened, an idea, one of your decks, or a pasted list.</p>
  {#if starters.length}
    <div class="brewstarters">
      {#each starters as s (s)}
        <button type="button" class="btn" onclick={() => use(s)} disabled={busy}>{s}</button>
      {/each}
    </div>
  {/if}
</div>

<form class="brewbox" onsubmit={start}>
  <textarea id="bs-what" bind:this={box} bind:value={what} rows="3" disabled={busy}
            onkeydown={key} aria-labelledby="bs-invite"
            placeholder={`For example: Meren for the pod, about ${market().symbol}100`}></textarea>
  <!-- `aria-disabled`, not `disabled`, while the format is unknown: it looks
       and reads as disabled, but a press still lands in `start`, which says
       why and moves to the choices instead of doing nothing. -->
  <button class="btn primary" type="submit" disabled={busy || !what.trim()}
          aria-disabled={!!what.trim() && !ready} title={what.trim() && !ready ? WAIT : undefined}
    >{busy ? 'Starting…' : 'Start'}</button>
</form>

<div class="brewunder" bind:this={under}>
  {#if read || anyChoice || failed}
    <BrewReads {settled} reads={read?.reads} bind:choice {fmts} />
  {/if}
  {#if nudge && !ready && what.trim()}<p class="note brewnudge">{WAIT}</p>{/if}
  <BrewListHint text={what} {read} />
  {#if error}<p class="formmsg err">{error}</p>{/if}
</div>
