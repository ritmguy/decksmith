<!--
  One finding at each severity, drawn by the real `Finding`. The claims and
  payloads are the engine's own shapes (`formats.size_error`, the
  `ANTI_SYNERGY_SHROUD` and `COMBO_ONE_AWAY` card lists in `findings.py`) so
  the sample reads like a deck page, not like a mock-up. The deck-size claim
  is `size_error`'s format exactly -- `(count - size:+d)`, so 95 of 100 is
  `(-5)`; a sample that printed `(+5)` would teach the wrong sign.

  `llm` stays false on purpose: "Explain this" writes a question onto the ask
  bus, and a sample finding would leave it waiting to ambush the next real
  deck the reader opens.
-->
<script lang="ts">
  import Finding from '../Finding.svelte'
  import type { Finding as FindingRow } from '../../lib/types'
  import { money } from '../../lib/money.svelte'

  const rows: FindingRow[] = $derived([
    { id: -1, code: 'DECK_SIZE', layer: 'measurement', severity: 'error',
      claim: '95 cards; Commander requires exactly 100 (-5)', kind: 'bands',
      payload: { kind: 'bands', note: null,
                 rows: [{ label: 'Commander size', role: null, value: 95, low: 100, high: 100,
                          status: 'low' }] } },
    { id: -2, code: 'ANTI_SYNERGY_SHROUD', layer: 'diagnosis', severity: 'warn',
      claim: 'Lightning Greaves grants shroud, which blocks your own targeting too',
      kind: 'card_list',
      payload: { kind: 'card_list', cards: [{ name: 'Lightning Greaves' }],
                 note: 'locks out 6 equipment / 0 auras — hexproof instead: Swiftfoot Boots' } },
    { id: -3, code: 'COMBO_ONE_AWAY', layer: 'prescription', severity: 'info',
      claim: '1 colour-legal combo is one card away', kind: 'card_list',
      payload: { kind: 'card_list',
                 cards: [{ name: 'Exquisite Blood', price: 4.5,
                           detail: 'with Sanguine Bond → drains every opponent' }],
                 note: `${money(4.5)} to complete all of them` } },
  ])
</script>

<div class="gexfindings">
  {#each rows as f (f.id)}<Finding {f} />{/each}
</div>
