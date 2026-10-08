<!--
  BrewStart -- the four ways into a brew (D6), and the three settings a build
  carries from its first turn: the format, Bo1 or Bo3 (D8), and how hard the
  AI thinks (D12).

  The seed is WORDS as well as a kind. `seed.text` is the first message the
  workspace sends, so a card seed with nothing else typed still opens on a
  real turn ("Build around The Theorist, Jace Beleren.") rather than on an
  empty box. Whatever the person adds rides after it, in their own words.

  Only 60-card formats are offered: Commander is the Build page's (D1, D22).
  The list comes from `/api/formats`, so Historic appears because the server
  registered it, not because this file names it -- except as the DEFAULT,
  which is D2's choice: Historic is where Chris builds.
-->
<script lang="ts">
  import { createBrew, formats, get, type Effort, type Format } from '../../lib/api'
  import { navigate } from '../../lib/router.svelte'
  import { firstTurn, SEED_KINDS } from '../../lib/brew'
  import { titleCase } from '../../lib/util'
  import type { BrewSeed, DeckSummary } from '../../lib/types'

  type Kind = BrewSeed['kind']

  let kind = $state<Kind>('card')
  let card = $state('')
  let idea = $state('')
  let deckId = $state<number | null>(null)
  let archetype = $state('')
  let note = $state('')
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

  // "One of my decks": fetched the first time that kind is picked, not on
  // every visit to a page most visits never need it on.
  let decks = $state<DeckSummary[] | null>(null)
  $effect(() => {
    if (kind !== 'list' || decks) return
    get('/api/decks').then(d => (decks = d.decks)).catch(() => (decks = []))
  })
  const sixty = $derived((decks ?? []).filter(d => fmts.some(f => f.key === d.format)))
  const others = $derived((decks ?? []).filter(d => !fmts.some(f => f.key === d.format)))
  const picked = $derived(decks?.find(d => d.id === deckId) ?? null)
  // A deck you start from is usually a deck in the format you mean to brew in;
  // a Commander list is the exception, and it leaves the format alone.
  $effect(() => {
    const f = picked?.format
    if (f && fmts.some(x => x.key === f)) fmt = f
  })

  // "A known archetype": the names the field actually uses, as suggestions
  // under a free-text box -- the AI looks the archetype up itself, so a name
  // the field has never seen is still a valid start. Cached per format for
  // the life of the page; the Sideboard payload is the one place the field
  // is listed, and it is not cheap.
  const fields = new Map<string, Promise<string[]>>()
  let suggestions = $state<string[]>([])
  $effect(() => {
    if (kind !== 'archetype' || !fmt) return
    const f = fmt
    if (!fields.has(f)) {
      fields.set(f, get(`/api/sideboard?format=${encodeURIComponent(f)}`)
        .then(p => (p.field ?? []).map((r: { archetype: string }) => r.archetype))
        .catch(() => { fields.delete(f); return [] }))
    }
    fields.get(f)!.then(a => { if (fmt === f) suggestions = a })
  })

  // The archetypes people are actually registering, with their share -- the
  // same measured openers the Build page used to offer, constructed ones only.
  // Build is Commander-only now (D22), and these are exactly D6's fourth way
  // in: "Izzet Prowess, made mine". One tap fills the archetype AND its
  // format, because a share is a share of one format's field.
  type Opener = { text: string; format: string; archetype: string | null; share: number | null }
  let openers = $state<Opener[]>([])
  $effect(() => {
    get('/api/build/openers')
      .then(r => (openers = (r.openers ?? []).filter((o: Opener) => o.archetype && o.share != null)))
      .catch(() => (openers = []))
  })
  function takeOpener(o: Opener) {
    archetype = o.archetype ?? ''
    if (fmts.some(f => f.key === o.format)) fmt = o.format
  }

  const join = (lead: string, rest: string) => (rest ? `${lead} ${rest}` : lead)

  function seed(): BrewSeed | null {
    const n = note.trim()
    if (kind === 'card') {
      const c = card.trim()
      return c ? { kind, card: c, text: join(`Build around ${c}.`, n) } : null
    }
    if (kind === 'idea') {
      const t = idea.trim()
      return t ? { kind, text: t } : null
    }
    if (kind === 'list') {
      return picked ? { kind, deck_id: picked.id,
                        text: join(`Start from my deck ${picked.name}.`, n) } : null
    }
    const a = archetype.trim()
    return a ? { kind, archetype: a, text: join(`Start from ${a}, and make it mine.`, n) } : null
  }
  const ready = $derived(!!fmt && !busy && (
    kind === 'card' ? !!card.trim() : kind === 'idea' ? !!idea.trim()
    : kind === 'list' ? !!picked : !!archetype.trim()))

  async function start(e: SubmitEvent) {
    e.preventDefault()
    const s = seed()
    if (!s || !fmt || busy) return
    busy = true
    error = ''
    try {
      const r = await createBrew({ seed: s, format: fmt, bo, effort, name: name.trim() || undefined })
      firstTurn.set(r.deck_id, s.text)
      navigate(`/brew/${r.deck_id}`)
    } catch (err: any) {
      error = String(err.message ?? err)
    } finally {
      busy = false
    }
  }

  const EFFORTS: Effort[] = ['low', 'medium', 'high']

  const PLACE: Record<Kind, string> = {
    card: 'What do you see in it? (optional)',
    idea: '',
    list: 'What should change? (optional)',
    archetype: 'How do you want to make it yours? (optional)',
  }
</script>

<form class="brewstart" onsubmit={start}>
  <div class="brewfield">
    <span class="brewlabel" id="bs-kind">start from</span>
    <div class="segctl kinds" role="group" aria-labelledby="bs-kind">
      {#each SEED_KINDS as k (k.key)}
        <button type="button" aria-pressed={kind === k.key} disabled={busy}
                onclick={() => (kind = k.key)}>{k.label}</button>
      {/each}
    </div>
  </div>

  {#if kind === 'card'}
    <label class="brewfield">
      <span class="brewlabel">the card</span>
      <input bind:value={card} disabled={busy} autocomplete="off" spellcheck="false"
             placeholder="The Theorist, Jace Beleren" />
    </label>
  {:else if kind === 'idea'}
    <label class="brewfield">
      <span class="brewlabel">the idea</span>
      <textarea bind:value={idea} disabled={busy} rows="3"
                placeholder="Punish people for drawing cards"></textarea>
    </label>
  {:else if kind === 'list'}
    <label class="brewfield">
      <span class="brewlabel">your deck</span>
      {#if decks === null}
        <span class="note brewinline">Reading your decks…</span>
      {:else if !decks.length}
        <span class="note brewinline">You have no decks yet. Paste one in from the
          Build page and it will be here.</span>
      {:else}
        <select bind:value={deckId} disabled={busy}>
          <option value={null}>Choose a deck</option>
          {#if sixty.length}
            <optgroup label="60-card decks">
              {#each sixty as d (d.id)}<option value={d.id}>{titleCase(d.name)} — {d.format}</option>{/each}
            </optgroup>
          {/if}
          {#if others.length}
            <optgroup label="other formats">
              {#each others as d (d.id)}<option value={d.id}>{titleCase(d.name)} — {d.format}</option>{/each}
            </optgroup>
          {/if}
        </select>
      {/if}
    </label>
  {:else}
    <label class="brewfield">
      <span class="brewlabel">the archetype</span>
      <input bind:value={archetype} disabled={busy} autocomplete="off" list="bs-archetypes"
             placeholder="Izzet Prowess" />
      <datalist id="bs-archetypes">
        {#each suggestions as a (a)}<option value={a}></option>{/each}
      </datalist>
    </label>
    {#if openers.length}
      <div class="brewfield">
        <span class="brewlabel">most played right now</span>
        <div class="brewopeners">
          {#each openers as o (o.text)}
            <button class="btn opener" type="button" disabled={busy}
                    aria-pressed={archetype === o.archetype && fmt === o.format}
                    onclick={() => takeOpener(o)}>
              <span>{o.text}</span>
              <span class="oshare">{((o.share ?? 0) * 100).toFixed(0)}% of the field</span>
            </button>
          {/each}
        </div>
      </div>
    {/if}
  {/if}

  {#if kind !== 'idea'}
    <label class="brewfield">
      <span class="brewlabel">anything else</span>
      <textarea bind:value={note} disabled={busy} rows="2" placeholder={PLACE[kind]}></textarea>
    </label>
  {/if}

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
    ? 'Bo1: no sideboard, so the main deck has to answer the field on its own.'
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
