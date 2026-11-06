<!--
  DeckPanel -- Ask and Upgrades docked beside the deck (plans/deck-panel.md F6).

  Why it exists: on Chris's laptop (a 1,603px window, 2026-10-16) the deck
  column is capped at 1,080px and ~260px sat empty on each side, while asking
  about the deck meant leaving the card list for a tab. A front-end friend's
  review put it as "make the page come alive, respectably". The panel uses
  that empty width, so a question and its answer sit next to the cards they
  are about, and an Upgrades pick can name its cut in the list itself.

  Only on a wide screen (`Deck.svelte` decides, 75rem and up); a phone keeps
  the Ask and Upgrades tabs. Ask only with an AI provider -- graceful absence,
  as everywhere -- while Upgrades needs none and is always here.

  It reuses `AskDeck` and `Upgrade` whole. The conversation already lives in
  `askbus`, outside any component, so it is the SAME conversation as the tab's,
  and moving between the two loses nothing.

  On a brew, Ask here is the deck page's Ask, not the brew's own conversation:
  running brew turns from this page is the next item (deck-panel.md item 4).
  The status line says where that conversation is rather than pretend.

  Ask never writes (brew-merge M4): a change it agrees with the person is
  handed to Brew on a "Brew these changes" button. `brewing` is what that
  press needs from the deck -- its format, Bo1/Bo3, and its version.

  Props
    bundle    the deck bundle
    view      'ask' | 'upgrades', bindable: "Explain this" on a finding sets it
    stamp     the deck page's edit counter; Upgrades reloads on it
    ceiling   whether the format has a commander (a bracket ceiling)
    cards     the deck's main-zone cards, for an Add's cut
    refs      the deck's cards as name refs, for links in Ask's answers
    onBundle  the re-audited deck an Add answers with
    onHide    hide the panel (remembered per viewer by the deck page)
-->
<script lang="ts">
  import { link } from '../lib/router.svelte'
  import { brewing, scopeOf } from '../lib/askbus.svelte'
  import AskDeck from './AskDeck.svelte'
  import Upgrade from './Upgrade.svelte'
  import type { BrewCardRef, Card, DeckBundle } from '../lib/types'

  let { bundle, view = $bindable(), stamp, ceiling, cards, refs, onBundle, onHide, upCache }: {
    bundle: DeckBundle
    view: 'ask' | 'upgrades'
    stamp: number
    ceiling: boolean
    cards: Card[]
    refs: BrewCardRef[]
    onBundle: (b: DeckBundle) => void
    onHide: () => void
    upCache?: Map<string, unknown>
  } = $props()

  const id = $derived(bundle.deck.id)
  const asking = $derived(view === 'ask' && bundle.llm)
</script>

<aside class="deckpanel" aria-label={bundle.llm ? 'Ask and upgrades' : 'Upgrades'}>
  <div class="dphead">
    <div class="dprow">
      {#if bundle.llm}
        <div class="segctl" role="group" aria-label="Panel view">
          <button type="button" aria-pressed={view === 'ask'} onclick={() => (view = 'ask')}>Ask</button>
          <button type="button" aria-pressed={view === 'upgrades'}
                  onclick={() => (view = 'upgrades')}>Upgrades</button>
        </div>
      {:else}
        <h2 class="dptitle">Upgrades</h2>
      {/if}
      <span class="sp"></span>
      <!-- A control, not a person: the square `?` shape, never a pill. -->
      <button class="helpbtn dphide" type="button" aria-label="Hide the panel"
              title="Hide the panel" onclick={onHide}><span class="q" aria-hidden="true">›</span></button>
    </div>
    {#if bundle.brew}
      <p class="dpstate">a brew · {bundle.brew.status === 'done' ? 'finished' : 'in progress'}
        {#if bundle.brew.pencilled}· {bundle.brew.pencilled} pencilled{/if}
        · <a href="/brew/{id}" use:link>the brew’s own conversation</a></p>
    {/if}
  </div>
  <div class="dpbody" class:asking>
    {#if asking}
      <AskDeck deckId={id} scope={scopeOf(id, bundle.deck.created_at)} cards={refs}
               brewing={brewing(bundle, ceiling)} />
    {:else}
      <Upgrade deckId={id} {stamp} bracket={bundle.bracket ?? null} {ceiling} {cards} {onBundle}
               beside brewHref={bundle.brew ? `/brew/${id}` : undefined} cache={upCache} />
    {/if}
  </div>
</aside>
