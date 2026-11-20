<!--
  DeckMtga -- the deck page's "on MTGA" line (plans/brew-import.md D57, D59).

  Results live with the deck, because what MTGA played is a VERSION of it,
  not the deck: on 2026-10-16 MTGA's "Historic Azorius Affinity" was 45/60
  against deck 217 as it stood and 60/60 against its v5, "before applying".
  The page is the one place that can say "MTGA still has your older list",
  beside the versions that explain it.

  A line in the sideboard line's dress, under the strip's caption (the O2
  specimen first put it between the strip and its caption, which split the
  two). Its matches open in the same panel as versions and brews. A win rate
  only from `min_games` games (D57, the MIN_DECKS posture): before that,
  counts, and a sentence saying why there is no percentage.
-->
<script lang="ts">
  import { day } from '../lib/util'
  import type { DeckMtga } from '../lib/types'

  import { link } from '../lib/router.svelte'

  // `deckId`: the Match log's `?deck=` (plans/game-memory.md B2), this
  // deck's games turn by turn.
  let { m, deckId }: { m: DeckMtga; deckId: number } = $props()
  let open = $state(false)

  const matches = (n: number) => `${n} ${n === 1 ? 'match' : 'matches'}`
  const games = (n: number) => `${n} ${n === 1 ? 'game' : 'games'}`
  const pct = (x: number) => `${Math.round(x * 100)}%`
  const split = (s: { games: number; wins: number }) => `${s.wins} of ${s.games}`
  // One label for a version in both places it is named.
  const vs = (o: string) => (o === 'Unplaced' ? 'a deck not named yet' : o)
  // With one version played, the sentence above the list already names it:
  // repeating it per row put the same long label on the screen three times
  // (screenshot-caught, deck 217). Per version only when there are several.
  const several = $derived(m.versions.length > 1)
  const verName = (v: { current: boolean; label: string | null }) =>
    v.current ? 'this list' : `“${v.label ?? 'an older list'}”`
</script>

<div class="mtgadeckline">
  <p class="sbstats mtgaline"><span class="sblabel">on MTGA</span>
    <!-- `wins`/`losses` count MATCHES (lane 3a): "won" sits beside the match
         count, and games come after, or "9 games, won 3" reads as games. -->
    <span class="seg"><span class="dot">·</span> {matches(m.matches)}, won {m.wins}{m.losses
      ? `, lost ${m.losses}` : ''}{m.games !== m.matches ? ` · ${games(m.games)}` : ''}</span>
    {#if m.reliable && m.win_rate !== null}
      <span class="seg"><span class="dot">·</span> {pct(m.win_rate)} of games won</span>
    {/if}
    {#if m.behind}
      <!-- The version's own label is long ("before applying Historic Azorious
           Affinity (brew)") and took two lines of the strip's type on a
           phone: the line says what it means, the panel quotes it. -->
      <span class="seg" title={`MTGA played “${m.behind.label}”`}><span class="dot">·</span>
        MTGA has an older list</span>
    {/if}
    <span class="seg"><span class="dot">·</span> <button class="btn sm" type="button"
      aria-expanded={open} onclick={() => (open = !open)}>matches</button></span>
    <span class="seg"><span class="dot">·</span> <a class="archbtn" href={`/match-log?deck=${deckId}`}
      use:link>turn by turn</a></span>
  </p>

  {#if open}
    <div class="archpick versions mtgapanel">
      <div class="verhead">
        <p class="archwhy">
          {#if m.behind}MTGA still has an older list of this deck, “{m.behind.label}”.
            To bring it up to date, <b>Export</b> this deck and import it in MTGA.{' '}{/if}
          {#if m.reliable && m.win_rate !== null}
            {pct(m.win_rate)} of {games(m.games)} won: {split(m.on_play)} on the play,
            {split(m.on_draw)} on the draw.
          {:else}
            A win rate shows from {m.min_games} games; this deck has {m.games}.
          {/if}
        </p>
        <button class="btn sm" type="button" onclick={() => (open = false)}>close</button>
      </div>

      {#if several}
        <p class="brewlabel mtgasubhead">by the list MTGA played</p>
        <!-- Keyed with `exact` too: one version comes back as two rows when
             MTGA played it both as saved and close to it (deck 217's v5:
             1 match exact, 24 close). Keyed by the id alone, Svelte threw
             each_key_duplicate and "matches" opened nothing (2026-11-20). -->
        <ul class="verlist">
          {#each m.versions as v (`${v.version_id ?? 'current'}:${v.exact}`)}
            <li>
              <span class="verwhy">{verName(v)}{v.exact ? '' : ' (close to it)'}</span>
              <span class="verreason">{matches(v.matches)}, won {v.wins}{v.losses ? `, lost ${v.losses}` : ''}</span>
            </li>
          {/each}
        </ul>
      {/if}

      <p class="brewlabel mtgasubhead">latest matches</p>
      <ul class="mtgalist">
        {#each m.recent as r (r.match_id)}
          <li>
            <span class="mtgawhen">{day(r.played_at)}
              <small>{r.bo === 3 ? 'best-of-three' : 'best-of-one'}{r.on_play === null ? ''
                : r.on_play ? ' · on the play' : ' · on the draw'}{r.turns ? ` · ${r.turns} turns` : ''}</small></span>
            <span class="mtgacards">
              {#if r.opponent}vs {vs(r.opponent)}{r.opp_cards.length ? ': ' : ''}{/if}{r.opp_cards.join(', ')}
              {#if !r.opponent && !r.opp_cards.length}<span class="mtgaquiet">they showed nothing</span>{/if}
              {#if several && r.version_label}<span class="mtgaquiet"> · played as “{r.version_label}”</span>{/if}
            </span>
            <span class="mtgares">{r.won === null ? '?' : r.won ? 'won' : 'lost'}</span>
          </li>
        {/each}
      </ul>
      <p class="note mtganote">Cards they showed are the ones that hit the table or were
        revealed: a card they never drew is never seen.</p>
    </div>
  {/if}
</div>
