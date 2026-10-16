<!--
  BrewStart -- one box for where a brew starts, and the three settings a build
  carries from its first turn: the format, Bo1 or Bo3 (D8), and how hard the
  AI thinks (D12).

  ONE BOX, not four tabs (brew-polish item 1). Chris: "I see why you
  separated out each 'start' into tabs ... but it's clonky for UX. That really
  should be a chat box, an obvious determination by the LLM from a prompt."
  D6's four ways in -- a card, an idea, one of your decks, a known archetype --
  still exist; the AI reads which one is meant out of the words (BREW_PREAMBLE,
  "Reading the start") and reaches for the tool each needs. So the page always
  sends `seed: {kind: "idea", text}`, and the text is the first message.

  A fifth since 2026-10-16 (plans/brew-import.md D45): a pasted decklist, with
  words saying whose it is -- "beef this up" or "how do I beat this?". The
  server reads it; the line under the box (`BrewListHint`) says what it read
  as before Start is pressed, so a half-copied list is caught for free.

  Finding the four ways without a row of buttons: the empty box names them,
  with one example, until a word is typed; and the ⓘ beside the label lists
  them with an example each. It opens on a TAP as well as a hover -- a
  hover-only tooltip never shows on the phone this is read on at a table.

  Everything below the box is unchanged, on Chris's word: "Format was not in
  the circle. I def did not want that line to change."

  Only 60-card formats are offered: Commander is the Build page's (D1, D22).
  The list comes from `/api/formats`, so Historic appears because the server
  registered it, not because this file names it -- except as the DEFAULT,
  which is D2's choice: Historic is where Chris builds.
-->
<script lang="ts">
  import { createBrew, formats, type Effort, type Format } from '../../lib/api'
  import { navigate } from '../../lib/router.svelte'
  import { firstTurn } from '../../lib/brew'
  import { titleCase } from '../../lib/util'
  import BrewListHint from './BrewListHint.svelte'

  let what = $state('')
  let name = $state('')
  let fmt = $state('')
  let bo = $state<1 | 3>(3)
  let effort = $state<Effort>('high')
  let busy = $state(false)
  let error = $state('')

  let fmts = $state<Format[]>([])
  $effect(() => {
    formats().then(fs => {
      fmts = fs.filter(f => !f.has_commander)
      if (!fmt) fmt = (fmts.find(f => f.key === 'historic') ?? fmts[0])?.key ?? ''
    }).catch(() => (fmts = []))
  })
  const fmtName = $derived(fmts.find(f => f.key === fmt)?.name ?? titleCase(fmt))

  /** The four ways in (D6), each with the kind of thing a player types. */
  const WAYS: { way: string; eg: string; after?: string }[] = [
    { way: 'A card', eg: 'The Theorist, Jace Beleren' },
    { way: 'An idea', eg: 'Punish people for drawing cards' },
    { way: 'One of your decks', eg: 'My Dimir deck, but faster' },
    { way: 'A known archetype', eg: 'Izzet Prowess, made mine' },
    { way: 'A pasted decklist', eg: 'Beef this up', after: 'with your list pasted below, or “How do I beat this?” with one you keep facing' },
  ]

  let tip = $state(false)
  let tipEl = $state<HTMLElement | null>(null)
  // A tapped-open tip closes on a tap anywhere else, or Escape -- the way a
  // phone's own popovers behave.
  $effect(() => {
    if (!tip) return
    const away = (e: PointerEvent) => { if (!tipEl?.contains(e.target as Node)) tip = false }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') tip = false }
    document.addEventListener('pointerdown', away)
    document.addEventListener('keydown', esc)
    return () => {
      document.removeEventListener('pointerdown', away)
      document.removeEventListener('keydown', esc)
    }
  })

  const ready = $derived(!!fmt && !busy && !!what.trim())

  async function start(e: SubmitEvent) {
    e.preventDefault()
    const text = what.trim()
    if (!text || !fmt || busy) return
    busy = true
    error = ''
    try {
      const r = await createBrew({ seed: { kind: 'idea', text }, format: fmt, bo, effort,
                                   name: name.trim() || undefined })
      firstTurn.set(r.deck_id, text)
      navigate(`/brew/${r.deck_id}`)
    } catch (err: any) {
      error = String(err.message ?? err)
    } finally {
      busy = false
    }
  }

  // Ctrl/Cmd+Enter starts it, as it sends a message in the workspace's box.
  function key(e: KeyboardEvent) {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
      e.preventDefault()
      ;(e.currentTarget as HTMLTextAreaElement).form?.requestSubmit()
    }
  }

  const EFFORTS: Effort[] = ['low', 'medium', 'high']
</script>

<form class="brewstart" onsubmit={start}>
  <div class="brewfield">
    <span class="brewwhathead">
      <label class="brewlabel" for="bs-what">what do you want to build?</label>
      <span class="brewtipwrap" bind:this={tipEl}>
        <button type="button" class="brewtipbtn" aria-label="Ways to start a brew"
                aria-expanded={tip} aria-controls="bs-tip" onclick={() => (tip = !tip)}>ⓘ</button>
        <span class="brewtip" class:open={tip} id="bs-tip" role="tooltip">
          <span class="brewtiphead">Start from any of these, in your own words:</span>
          {#each WAYS as w (w.way)}
            <span class="brewtipway"><span class="brewtipname">{w.way}</span>
              <span class="brewtipeg">“{w.eg}”{#if w.after}{' '}{w.after}{/if}</span></span>
          {/each}
          <span class="brewtipfoot">The AI works out which one you mean.</span>
        </span>
      </span>
    </span>
    <textarea id="bs-what" bind:value={what} disabled={busy} rows="3" onkeydown={key}
              placeholder={'A card, an idea, one of your decks, an archetype people play, or a pasted decklist.\nFor example: Build around The Theorist, Jace Beleren'}
    ></textarea>
    <BrewListHint text={what} format={fmt} />
  </div>

  <div class="brewsetrow">
    <label class="brewfield">
      <span class="brewlabel">format</span>
      <select bind:value={fmt} disabled={busy || !fmts.length}>
        {#each fmts as f (f.key)}<option value={f.key}>{f.name}</option>{/each}
      </select>
    </label>
    <div class="brewfield">
      <span class="brewlabel" id="bs-bo">games</span>
      <div class="segctl" role="group" aria-labelledby="bs-bo">
        <button type="button" aria-pressed={bo === 1} disabled={busy} onclick={() => (bo = 1)}>Bo1</button>
        <button type="button" aria-pressed={bo === 3} disabled={busy} onclick={() => (bo = 3)}>Bo3</button>
      </div>
    </div>
    <div class="brewfield">
      <span class="brewlabel" id="bs-effort">effort</span>
      <div class="segctl" role="group" aria-labelledby="bs-effort">
        {#each EFFORTS as e (e)}
          <button type="button" aria-pressed={effort === e} disabled={busy}
                  onclick={() => (effort = e)}>{e}</button>
        {/each}
      </div>
    </div>
  </div>
  <!-- One line for all three, under them: what each setting changes, so the
       choice is informed without a paragraph per control. -->
  <p class="note brewsetnote">{bo === 1
    ? 'Bo1: no sideboarding, so the main deck answers the field on its own (up to 7 sideboard cards for wishes, like Karn\'s).'
    : 'Bo3: a 15-card sideboard, built last, against the field.'}
    {effort === 'high' ? 'High effort thinks longest before it answers.'
      : effort === 'low' ? 'Low effort answers fastest, and thinks least.'
      : 'Medium effort is in between.'}</p>

  <label class="brewfield">
    <span class="brewlabel">name <span class="brewopt">(optional)</span></span>
    <input bind:value={name} disabled={busy} maxlength="120" autocomplete="off"
           placeholder="named after where it started, if left blank" />
  </label>

  {#if error}<p class="formmsg err">{error}</p>{/if}

  <div class="brewgo">
    <button class="btn primary" type="submit" disabled={!ready}
      >{busy ? 'Starting…' : `Start a ${fmtName} brew`}</button>
    <span class="note">Opens the build and sends your first message. Every turn
      is a paid AI call; high effort costs the most.</span>
  </div>
</form>
