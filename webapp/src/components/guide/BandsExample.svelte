<!--
  The band meter as the Command Zone draws a deck against the yardstick: one
  row under its band, one inside it carrying the how-much line, one over.
  The bands are the live Commander ones (the middle 60% of 809 player decks)
  and the ramp row is Meren's, whose "9 mana from 6 · 7 another way" is the
  sentence the guide quotes. The labels are real roles, because `BandsShape`
  links each one to its definition page (a row the server marks with a `role`).
-->
<script lang="ts">
  import BandsShape from '../BandsShape.svelte'
  import type { BandsPayload } from '../../lib/types'

  const p: BandsPayload = {
    rows: [
      { label: 'ramp', role: 'ramp', value: 13, low: 10, high: 21, status: 'ok',
        magnitude: { units: 9, unit: 'mana', cards: 6, elsewhere: 7, unknown: 0,
                     action: 'ADD_MANA' } },
      { label: 'card_advantage', role: 'card_advantage', value: 8, low: 11, high: 21, status: 'low' },
      { label: 'removal_spot', role: 'removal_spot', value: 11, low: 5, high: 10, status: 'high' },
    ],
  }
</script>

<BandsShape {p} />
