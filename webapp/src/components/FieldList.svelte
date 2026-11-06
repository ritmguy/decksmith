<!--
  FieldList -- one real list behind a field bar (plans/field-lists.md).

  Tapping "Eldrazi" on Sideboard opens the archetype's most TYPICAL recent
  list: the real 75 closest to the average of its lists (D1). Not the newest,
  which is luck, and not the "winningest", which every published list is.
  The engine picks; this dialog only shows the pick and says how it was made
  ("the most typical of 163 Eldrazi lists from the last two weeks").

  Flex cards are marked (D3): fewer than half of those lists play them, so
  they are this player's choices, not the archetype's core. One list, no
  browsing (D4); the credit links to the original. Import lands it as the
  member's own deck and goes there (D5) -- unless a name did not resolve,
  which is said here by name, because a deck one card short with no word of
  why is the failure the paste import exists to prevent.

  A dialog for the reasons CardModal is one. The card viewer opens ON TOP of
  it (a second `showModal`), so Esc closes the card first, then the list.

  Props
    format     the field's format ("modern")
    archetype  the stored name ("GoryoReanimator"); shown opened up
    share      its share of the field, for the header
    onClose    () => void -- the parent owns whether this is mounted
-->
<script lang="ts">
  import { fieldList, importFieldList } from '../lib/api'
  import { navigate } from '../lib/router.svelte'
  import { arch, nice, plural, titleCase } from '../lib/util'
  import { monthName } from '../lib/headlines'
  import { tip } from '../lib/tip'
  import CardModal from './CardModal.svelte'
  import State from './State.svelte'
  import type { FieldList, FieldListCard, LandingResult } from '../lib/types'

  let { format, archetype, share, onClose }: {
    format: string; archetype: string; share: number; onClose: () => void
  } = $props()

  const name = $derived(nice(arch(archetype)))
  let list = $state<FieldList | null>(null)
  let err = $state('')
  let tries = $state(0)

  $effect(() => {
    tries                        // read, so "Try again" re-runs the fetch
    let live = true
    err = ''
    fieldList(format, archetype)
      .then(l => { if (live) list = l })
      .catch(e => { if (live) err = String(e.message ?? e) })
    return () => { live = false }
  })

  // "from the last two weeks" / "from the last month" / "since May": which
  // window the engine had to open to find enough lists, in words.
  function span(l: FieldList): string {
    if (l.window_days === 14) return 'from the last two weeks'
    if (l.window_days === 30) return 'from the last month'
    return l.since ? `since ${monthName(l.since.slice(0, 7))}` : ''
  }
  function lead(l: FieldList): string {
    if (l.pool === 1) return `The only ${name} list ${span(l)}.`
    if (l.typical) {
      const all = l.window_days === null ? 'all ' : ''
      return `The most typical of ${all}${l.pool} ${name} lists ${span(l)}.`
    }
    return `One of ${l.pool} ${name} lists ${span(l)}: too few to say which is typical.`
  }
  // "Oct 21", with the year only when it is not this one. Read at noon UTC so
  // no timezone moves a date across midnight.
  function day(d: string): string {
    const t = new Date(`${d}T12:00:00Z`)
    if (isNaN(+t)) return d
    return t.toLocaleDateString(undefined, { month: 'short', day: 'numeric',
      ...(t.getUTCFullYear() !== new Date().getUTCFullYear() ? { year: 'numeric' } : {}) })
  }
  // The link names the site it goes to.
  function site(url: string): string {
    try {
      const h = new URL(url).hostname.replace(/^www\./, '')
      return h.includes('mtgo') ? 'MTGO' : h
    } catch { return 'the original' }
  }
  const flexes = $derived(list ? list.flex.main + list.flex.side : 0)

  // ---- the card viewer, over the list. One group per deck-sheet group, of
  // the cards that resolved: an unresolved name has nothing to open.
  type Openable = FieldListCard & { oracle_id: string }
  const openable = (c: FieldListCard): c is Openable => !!c.oracle_id
  let viewing = $state<{ label: string; cards: Openable[]; i: number } | null>(null)
  let opener: HTMLElement | null = null
  function openCard(label: string, cards: FieldListCard[], c: FieldListCard, e: MouseEvent) {
    const open = cards.filter(openable)
    opener = e.currentTarget as HTMLElement
    viewing = { label, cards: open, i: Math.max(0, open.findIndex(x => x.oracle_id === c.oracle_id)) }
  }
  function closedCard() {
    viewing = null
    // Back to the row the player opened, so the list keeps their place.
    opener?.focus()
  }

  // ---- import
  let busy = $state(false)
  let landed = $state<LandingResult | null>(null)
  let importErr = $state('')
  async function take() {
    if (!list || busy) return
    busy = true; importErr = ''
    try {
      const r = await importFieldList(list.deck.id, name)
      if (r.unresolved.length) landed = r
      else navigate(`/deck/${r.deck_id}`)
    } catch (e: any) {
      importErr = String(e.message ?? e)
    } finally { busy = false }
  }

  let dlg = $state<HTMLDialogElement | null>(null)
  let panel = $state<HTMLElement | null>(null)
  $effect(() => {
    if (dlg && !dlg.open) { dlg.showModal(); panel?.focus() }
  })
  // `showModal` makes the page inert but does not lock its scroll.
  $effect(() => {
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prev }
  })
  function shut() { dlg?.close() }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<dialog class="cmodal flmodal" bind:this={dlg} aria-labelledby="fl-title"
        onclose={onClose} onclick={e => { if (e.target === dlg) shut() }}>
  <div class="cmpanel flpanel" bind:this={panel} tabindex="-1">
    <header class="cmhead">
      <h2 class="flname" id="fl-title">{name}</h2>
      <span class="flshare">{(share * 100).toFixed(1)}% <small>of the field</small></span>
      <button class="btn cmx" type="button" onclick={shut} aria-label="Close">×</button>
    </header>

    <div class="flbody">
      {#if list}
        <p class="fllead">{lead(list)}</p>
        <p class="flcredit">
          {#if list.deck.player}<span>{list.deck.player}</span>{/if}
          {#if list.deck.event}<span>{list.deck.event}</span>{/if}
          {#if list.deck.result}<span class="num">{list.deck.result}</span>{/if}
          {#if list.deck.date}<span>{day(list.deck.date)}</span>{/if}
          <!-- Wrapped, so the separator before it is not underlined as part
               of the link. -->
          {#if list.deck.url}<span><a href={list.deck.url} target="_blank"
            rel="noopener noreferrer">on {site(list.deck.url)} ↗</a></span>{/if}
        </p>
        {#if list.typical}
          <p class="fllegend">
            {#if flexes}<span class="flflex" aria-hidden="true">flex</span> marks a card
              fewer than half of these {list.pool} lists play: this player's own choice.
            {:else}Every card here is played by at least half of these {list.pool} lists.{/if}
          </p>
        {/if}

        <div class="flcols">
          {#each list.groups as g (g.label)}
            <section class="flgroup" aria-label={g.label}>
              <h3>{g.label} <span class="num">{g.n}</span></h3>
              <ul>
                {#each g.cards as c (c.name)}
                  <li>
                    <span class="flq num">{c.quantity}</span>
                    {#if c.oracle_id}
                      <button class="flcard" type="button" aria-haspopup="dialog"
                              onclick={e => openCard(g.label, g.cards, c, e)}>{c.name}</button>
                    {:else}
                      <span class="flcard plain">{c.name}</span>
                    {/if}
                    {#if c.flex}<span class="flflex" use:tip={`Fewer than half of these ${list.pool} lists play it`}>flex<span
                      class="vh">: fewer than half of these lists play it</span></span>{/if}
                  </li>
                {/each}
              </ul>
            </section>
          {/each}
        </div>
      {:else if err}
        <State kind="failed" text="Couldn't fetch this list."
               action={{ label: 'Try again', onclick: () => tries++ }}>
          <p class="note">{err}</p>
        </State>
      {:else}
        <State kind="loading" text="Finding the most typical list…" />
      {/if}
    </div>

    <footer class="cmfoot flfoot">
      {#if landed}
        <!-- Only when a name did not resolve: otherwise the import goes
             straight to the deck (D5). -->
        <p class="flwarn">Imported as <b>{landed.name}</b>, {plural(landed.unresolved.length, 'card')}
          short: {landed.unresolved.join(', ')} didn't match a card.</p>
        <button class="btn primary" type="button"
                onclick={() => landed && navigate(`/deck/${landed.deck_id}`)}>Open the deck</button>
      {:else}
        {#if importErr}<p class="flwarn">{importErr}</p>{/if}
        <button class="btn primary" type="button" onclick={take} disabled={!list || busy}>
          {busy ? 'Importing…' : 'Import this deck'}</button>
        <p class="cmwhere">adds it to your decks as {titleCase(format)} · esc to close</p>
      {/if}
    </footer>
  </div>
</dialog>

{#if viewing}
  <CardModal cards={viewing.cards} index={viewing.i} group={viewing.label}
             rolesLabel="What it does"
             onIndex={i => viewing && (viewing = { ...viewing, i })}
             onClose={closedCard} />
{/if}
