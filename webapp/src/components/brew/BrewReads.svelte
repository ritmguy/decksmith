<!--
  BrewReads -- the line under Brew's start box: what the engine reads the
  words as, before Start is pressed (plans/brew-merge.md M6).

  The start page used to ask for the format with a select, Bo1/Bo3 and effort
  with two toggles, and a name with a field, all before a word was typed. The
  merge trims the page to Build's shape (M5), so the words carry the format
  instead. Chris, 2026-11-05: "I like the 'Read as you type' for starters".
  The reading is the SERVER's (`/api/brew/read` -> `reads`), with no AI call,
  so it is free and instant, and a pod member sees "Reads as Commander ·
  commander Meren of Clan Nel Toth" -- or "not sure yet" -- before a paid turn
  starts, not one answer later.

  "change" opens a small popover. What is set there wins over the reading,
  FIELD BY FIELD: a field left alone keeps following the words as they are
  typed, so changing the budget doesn't freeze the format.

  When the reading isn't sure, the line ASKS, at no cost: Commander,
  Historic, Modern, and "other ▾" for the rest (M6 as amended 2026-11-05).
  It used to say "Brew will ask", and Start fell back to Historic; but a brew
  can't change format once it starts, so an answer in the first reply came
  too late, and the fallback picked a format nobody chose. A tap here is the
  same as choosing in the popover. Start waits for it (BrewStart).

  A short commander name that fits more than one legal commander ("Krenko":
  Mob Boss, Tin Street Kingpin) is not guessed either: the engine sends the
  fits as `commander_options` (E2) and the line asks "Krenko — which one?"
  with a button each, in the format ask's style. A tap is the popover's
  Commander field filled in. Start does not wait for this one: a brew with
  no commander yet is allowed, and Brew asks.

  Bold is what was read or chosen. A value the person never said is the
  default and is drawn plain: "Bo3" with nothing said is what Start gets, but
  it was not read from anything.

  Props
    settled  what Start will send: the reading and the choices merged (`settle`)
    reads    the engine's reading, for the words it read (the tooltip)
    choice   bindable; the popover's values, each `undefined` until set
    fmts     every format, Commander included
-->
<script module lang="ts">
  import type { BrewFrame, BrewReads } from '../../lib/types'
  import type { Format } from '../../lib/api'
  import { market, money } from '../../lib/money.svelte'

  /** What the popover set. A field left `undefined` follows the reading. */
  export type Choice = {
    format?: string
    bo?: 1 | 3
    commander?: string
    budget?: number | null
    bracket?: number | null
  }

  export type Settled = {
    format: string | null
    frame: BrewFrame | null
    /** Read or chosen; null means the server's default (Bo3). */
    bo: 1 | 3 | null
    commander: { name: string; identity: string[] } | null
    budget: number | null
    bracket: number | null
    /** The format is known: read with confidence, or chosen. */
    sure: boolean
    /** The format came from the popover, not from the words. */
    chosen: boolean
  }

  const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase()

  /** The reading with the popover's choices laid over it. `reads` is
   *  undefined until the engine sends it (lane E1); that reads as "not sure",
   *  which is the truth: nothing has read the words yet. */
  export function settle(reads: BrewReads | null | undefined, choice: Choice, fmts: Format[]): Settled {
    const chosen = !!choice.format
    const format = choice.format || reads?.format || null
    const f = fmts.find(x => x.key === format)
    // The format table decides the frame (M1); before it arrives, the
    // engine's own word for it.
    const frame: BrewFrame | null = f ? (f.has_commander ? 'commander' : 'constructed')
      : chosen ? null : (reads?.frame ?? null)
    let commander: Settled['commander'] = null
    if (frame === 'commander') {
      if (choice.commander !== undefined) {
        const name = choice.commander.trim()
        const known = reads?.commander && same(reads.commander.name, name) ? reads.commander
          : (reads?.commander_options ?? []).find(o => same(o.name, name)) ?? null
        commander = name ? { name, identity: known?.identity ?? [] } : null
      } else commander = reads?.commander ?? null
    }
    return {
      format,
      frame,
      bo: frame === 'constructed' ? (choice.bo ?? reads?.bo ?? null) : null,
      commander,
      budget: frame === 'commander'
        ? (choice.budget !== undefined ? choice.budget : (reads?.budget ?? null)) : null,
      bracket: frame === 'commander' ? (choice.bracket ?? null) : null,
      sure: chosen || (!!reads?.sure && !!format),
      chosen,
    }
  }

  // The budget as it was read: "$100", "€72.50" -- cents only when typed.
  export const readBudget = (v: number) => money(v, Number.isInteger(v) ? 0 : 2)

  /** The quick answers when the words name no format: the pod's format and
   *  the two Chris builds in (D2). Everything else is under "other ▾". */
  export const QUICK = ['commander', 'historic', 'modern']

  /** Start needs a format the person can see: read with confidence, or chosen. */
  export const known = (s: Settled) => s.sure && !!s.format
</script>

<script lang="ts">
  import Pips from '../Pips.svelte'
  import { titleCase } from '../../lib/util'

  let { settled, reads, choice = $bindable(), fmts }:
    { settled: Settled; reads: BrewReads | null | undefined; choice: Choice; fmts: Format[] } = $props()

  /** Commander brackets in the words Build's brief used for them. */
  const BRACKETS: [number, string][] = [
    [1, '1 — just for fun'], [2, '2 — precon strength'], [3, '3 — upgraded'],
    [4, '4 — optimised'], [5, '5 — cEDH'],
  ]

  const fmtName = $derived(fmts.find(f => f.key === settled.format)?.name
                           ?? (settled.format ? titleCase(settled.format) : ''))
  const said = $derived(reads?.said?.length
    ? `Read from your words: ${reads.said.map(s => `“${s}”`).join(', ')}` : undefined)
  const anyChoice = $derived(Object.values(choice).some(v => v !== undefined))

  let open = $state(false)
  let wrap = $state<HTMLElement | null>(null)
  let opener = $state<HTMLButtonElement | null>(null)
  let first = $state<HTMLSelectElement | null>(null)
  // The two typed fields are the popover's own text while it is open, so a
  // half-typed "1." or a cleared box is never rewritten under the caret by
  // the value it parses to.
  let cmdrText = $state('')
  let budgetText = $state('')

  function fill(s: Settled) {
    cmdrText = s.commander?.name ?? ''
    budgetText = s.budget != null ? String(s.budget) : ''
  }

  function show() {
    fill(settled)
    open = true
    queueMicrotask(() => first?.focus())
  }
  function shut(refocus = true) {
    open = false
    if (refocus) opener?.focus()
  }

  function set(p: Choice) { choice = { ...choice, ...p } }

  // A new format can change the frame under the open popover; its typed
  // fields then start from what the words say for THAT frame.
  function setFormat(key: string) {
    if (!key) return
    const next = { ...choice, format: key }
    choice = next
    fill(settle(reads, next, fmts))
  }

  function setBudget() {
    const v = budgetText.replace(/[$€,\s]/g, '')
    if (v === '') return set({ budget: null })
    const n = Number(v)
    if (Number.isFinite(n) && n >= 0) set({ budget: n })
  }

  function reset() {
    choice = {}
    shut(false)
    // The line it lands on may be the asking one, whose "change" is gone.
    queueMicrotask(() => wrap?.querySelector<HTMLElement>('button')?.focus())
  }

  // The commanders a short name fits, while the person hasn't picked or typed
  // one; and what they share ("Krenko"), for the question.
  const options = $derived(settled.frame === 'commander' && !settled.commander
    && choice.commander === undefined ? (reads?.commander_options ?? []) : [])
  const stem = $derived.by(() => {
    const heads = [...new Set(options.map(o => o.name.split(',')[0].trim()))]
    return heads.length === 1 ? heads[0] : 'Which commander'
  })
  function pickCommander(name: string) {
    choice = { ...choice, commander: name }
    queueMicrotask(() => opener?.focus())
  }

  /** A quick answer, or "other ▾": the same as choosing it in the popover. */
  function pick(key: string) {
    if (!key) return
    choice = { ...choice, format: key }
    queueMicrotask(() => opener?.focus())
  }
  const nameOf = (key: string) => fmts.find(f => f.key === key)?.name ?? titleCase(key)

  // Closes on a tap anywhere else, or Escape, the way a phone's own popovers
  // behave. The "change" button is inside `wrap`, so it toggles rather than
  // closing and reopening.
  $effect(() => {
    if (!open) return
    const away = (e: PointerEvent) => { if (!wrap?.contains(e.target as Node)) shut(false) }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.preventDefault(); shut() } }
    document.addEventListener('pointerdown', away)
    document.addEventListener('keydown', esc)
    return () => {
      document.removeEventListener('pointerdown', away)
      document.removeEventListener('keydown', esc)
    }
  })
</script>

<div class="brewreadsas" bind:this={wrap}>
  <p class="brewreadsline" aria-live="polite">
    {#if settled.sure && settled.format}
      <span title={settled.chosen ? undefined : said}>{settled.chosen ? 'Set to' : 'Reads as'}
        <b>{fmtName}</b></span>
      {#if settled.frame === 'commander'}
        {#if settled.commander}
          <span class="dot">·</span>
          <span>commander <b>{settled.commander.name}</b>{#if settled.commander.identity.length}
            {' '}<Pips identity={settled.commander.identity} />{/if}</span>
        {:else if options.length}
          <span class="dot">·</span>
          <span id="br-which">{stem}{stem === 'Which commander' ? '?' : ' — which one?'}</span>
          <span class="brewpick" role="group" aria-labelledby="br-which">
            {#each options as o (o.name)}
              <button type="button" class="btn" onclick={() => pickCommander(o.name)}>{o.name}</button>
            {/each}
          </span>
        {/if}
        {#if settled.budget != null}
          <span class="dot">·</span><span>budget <b class="n">{readBudget(settled.budget)}</b></span>
        {/if}
        {#if settled.bracket != null}
          <span class="dot">·</span><span>bracket <b class="n">{settled.bracket}</b></span>
        {/if}
      {:else if settled.frame === 'constructed'}
        <span class="dot">·</span>
        {#if settled.bo}<b>Bo{settled.bo}</b>{:else}<span>Bo3</span>{/if}
      {/if}
      <!-- After the "which one?" buttons, no `·`: on a phone they wrap, and a
           dot left at the start of the "change" line reads as a stray mark. -->
      {#if !options.length}<span class="dot">·</span>{/if}
      <button type="button" class="btn sm" bind:this={opener} aria-expanded={open}
              aria-controls="br-pop" onclick={() => (open ? shut() : show())}>change</button>
    {:else}
      <span title={said} id="br-ask">Format: not sure yet —</span>
      <span class="brewpick" role="group" aria-labelledby="br-ask">
        {#each QUICK as k (k)}
          <button type="button" class="btn" onclick={() => pick(k)}>{nameOf(k)}</button>
        {/each}
        <!-- A select dressed as the fourth button: the full list, in the
             phone's own picker. Its first option is only the label. -->
        <select class="btn brewpickother" aria-label="Another format" value=""
                onchange={e => pick(e.currentTarget.value)}>
          <option value="" disabled hidden>other ▾</option>
          {#each fmts as f (f.key)}<option value={f.key}>{f.name}</option>{/each}
        </select>
      </span>
    {/if}
  </p>

  {#if open}
    <div class="brewreadspop" id="br-pop" role="dialog" aria-label="What to brew">
      <label class="brewpopfield">
        <span class="brewlabel">Format</span>
        <select bind:this={first} value={settled.format ?? ''}
                onchange={e => setFormat(e.currentTarget.value)}>
          {#if !settled.format}<option value="" disabled>not sure yet</option>{/if}
          {#each fmts as f (f.key)}<option value={f.key}>{f.name}</option>{/each}
        </select>
      </label>

      {#if settled.frame === 'commander'}
        <label class="brewpopfield">
          <span class="brewlabel">Commander</span>
          <input bind:value={cmdrText} oninput={() => set({ commander: cmdrText })}
                 maxlength="200" autocomplete="off" spellcheck="false"
                 placeholder="a legendary creature, or leave it to Brew" />
        </label>
        <div class="brewpoprow">
          <label class="brewpopfield">
            <span class="brewlabel">Budget</span>
            <input bind:value={budgetText} oninput={setBudget} inputmode="decimal"
                   autocomplete="off" placeholder={`${market().symbol} whole deck`} />
          </label>
          <label class="brewpopfield">
            <span class="brewlabel">Bracket</span>
            <select value={settled.bracket == null ? '' : String(settled.bracket)}
                    onchange={e => set({ bracket: e.currentTarget.value ? Number(e.currentTarget.value) : null })}>
              <option value="">any</option>
              {#each BRACKETS as [n, label] (n)}<option value={String(n)}>{label}</option>{/each}
            </select>
          </label>
        </div>
      {:else if settled.frame === 'constructed'}
        <div class="brewpopfield">
          <span class="brewlabel" id="br-bo">Games</span>
          <div class="segctl" role="group" aria-labelledby="br-bo">
            <button type="button" aria-pressed={settled.bo === 1}
                    onclick={() => set({ bo: 1 })}>Bo1</button>
            <button type="button" aria-pressed={settled.bo !== 1}
                    onclick={() => set({ bo: 3 })}>Bo3</button>
          </div>
        </div>
      {/if}

      <p class="note brewpopnote">What you set here wins over what it reads from your words.</p>
      <div class="brewpopgo">
        <button type="button" class="btn" onclick={() => shut()}>Done</button>
        {#if anyChoice}
          <button type="button" class="btn sm" onclick={reset}>Go back to what it reads</button>
        {/if}
      </div>
    </div>
  {/if}
</div>
