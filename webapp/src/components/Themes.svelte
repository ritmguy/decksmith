<!--
  Themes -- what the deck is DOING, read off its own cards (2026-09-18).

  The Commander counterpart of a constructed deck's archetype line: nobody
  declares it, and unlike an archetype it is not a name but a measurement --
  "13 cards want the graveyard, 15 feed it, more than 90% of Commander decks".

  Level B, which is what Chris chose: the themes and their BALANCE. Level C --
  a warning that a card in the deck sweeps the theme -- waited for a second
  opinion and is shown only where Forge's scripts agree: a warning rests on one
  card's parse, and the first live run told deck 196 that Living Death -- its
  finisher -- "sweeps your graveyard".

  `light on enablers` is the one judgement here and it is worded as a prompt,
  in the strip's register ("above and below aren't grades"): the count covers
  what this layer can see, and it is compared with decks doing the same thing,
  never with the whole population -- the median Commander deck has ONE way to
  kill its own creatures.

  Draws nothing when `reliable` is false: a theme is a claim against a
  population, and a format with no ingested field has none. A 60-card deck is
  read against its WHOLE format, not its archetype as the strip is -- against
  418 Boros Energy decks a Boros Energy deck is unusual in nothing.
-->
<script lang="ts">
  import HelpLink from './HelpLink.svelte'
  import Info from './Info.svelte'
  import type { Themes } from '../lib/types'

  let { t }: { t: Themes } = $props()
  // Whose decks the percentages are of, behind an ⓘ (R3 b).
  let why = $state(false)

  // "more than 90%": floored, so 0.899 never rounds up into a claim, and
  // capped at 99 because "more than 100% of decks" is not a thing.
  const pct = (v: number | null) =>
    v == null ? null : Math.min(99, Math.floor(v * 100))
  // A card is "1 payoff"; the engine's `counted` is already plural.
  const n = (k: number, one: string, many: string) => `${k} ${k === 1 ? one : many}`
  const word = (k: number, one: string, many: string) => k === 1 ? one : many
  // A type theme's second list is every card of that type -- 34 enchantments
  // on deck 192, a wall on a phone, and all of them are in the sheet below.
  const CAP = 14
  const some = (names: string[]) => names.length <= CAP
    ? names.join(' · ')
    : `${names.slice(0, CAP).join(' · ')} · and ${names.length - CAP} more`
</script>

{#if t.reliable}
  <section class="themes" aria-label="What this deck is doing">
    <div class="thead">
      <h3>What this deck is doing</h3><Info bind:open={why} controls="themes-why" />
    </div>
    <div class="infonote" id="themes-why" hidden={!why}>
      <p>Read from its own cards, against {t.population.toLocaleString()} {t.population_label}.{' '}<HelpLink
        at="reading-a-deck-what-this-deck-is-doing" /></p></div>
    {#if t.themes.length}
      {#each t.themes as th (th.subject)}
        <details class="theme">
          <summary>
            <span class="tname">{th.label}</span>
            <!-- The counts are numbers, the words are words: "13 payoffs" was
                 all Plex Mono, against the house rule (mono for numbers and
                 data only), 2026-11-05. -->
            <span class="tnum"><span class="n">{th.payoffs}</span> {word(th.payoffs, th.payoff_words[0], th.payoff_words[1])}{#if th.counted && th.counted_one}{' · '}<span
              class="n">{th.enablers}</span> {word(th.enablers, th.counted_one, th.counted)}{/if}</span>
            {#if pct(th.more_than) != null}
              <span class="tpop">more than {pct(th.more_than)}% of decks</span>
            {/if}
            {#if th.underfed}
              <span class="tverdict light">light on {th.counted}</span>
            {/if}
            {#if th.sweepers.length}
              <span class="tverdict light">{n(th.sweepers.length, 'card here sweeps', 'cards here sweep')} it</span>
            {/if}
          </summary>
          {#if th.sweepers.length}
            <!-- "can", because Austere Command is modal and the player may
                 never point it at their own artifacts. Shown only where a
                 second source agrees the card hits everyone's (sql/013): the
                 first live run said this of Living Death, deck 196's finisher. -->
            <p class="tnote">{th.sweepers.join(' and ')} can sweep your own {th.label} along
              with everyone else's. Worth knowing before you cast it, not a reason to cut it.</p>
          {/if}
          {#if th.underfed && th.typical_enablers != null}
            <p class="tnote">Decks built around {th.label} usually run about
              {th.typical_enablers} {th.counted}. Worth a look, not a verdict: this counts
              what Whetstone can read off the cards.</p>
          {/if}
          <dl class="tcards">
            <dt>{th.payoff_words[1]}</dt><dd>{some(th.payoff_cards)}</dd>
            {#if th.counted && th.enabler_cards.length}
              <dt>{th.counted}</dt><dd>{some(th.enabler_cards)}</dd>
            {/if}
          </dl>
        </details>
      {/each}
    {:else}
      <!-- Says what was LOOKED FOR. Deck 194 is Boros Energy and shows nothing
           because energy is not something Whetstone reads yet; "no theme" with
           no list beside it would read as a verdict on the deck. -->
      <p class="tnone">Nothing stands out among what Whetstone reads so far:
        {t.reads.join(', ')}. A deck built around something else, or around
        good cards, shows nothing here.</p>
    {/if}
    {#if t.unread}
      <p class="tnone">{n(t.unread, 'newer card isn\'t', 'newer cards aren\'t')} read yet, so
        {t.unread === 1 ? 'it counts' : 'they count'} toward nothing above.</p>
    {/if}
  </section>
{/if}
