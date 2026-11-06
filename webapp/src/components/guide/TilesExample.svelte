<!--
  Three deck tiles, one per verdict word a tile can wear once it has been
  checked. The fourth, "not checked yet", is a deck that has never been
  measured and is left to the text. `href={null}`: a sample deck has no page.
-->
<script lang="ts">
  import DeckTile from '../DeckTile.svelte'
  import type { DeckSummary } from '../../lib/types'

  // Relative to now, so the tile's "2d ago" stays two days old.
  const daysAgo = (d: number) => new Date(Date.now() - d * 86400000).toISOString()

  const decks: DeckSummary[] = [
    { id: 0, name: 'Graveyard recursion', format: 'commander', detected_bracket: 2,
      source: 'manabox', updated_at: daysAgo(2), cards: 100, identity: ['B', 'G'],
      errors: 1, warns: 2, audited: true, commander: 'Meren of Clan Nel Toth', art: null, brew_of: null,
      lands: null, avg_mv: null, archetype: null, arena: null },
    { id: 0, name: 'Knights and equipment', format: 'commander', detected_bracket: 3,
      source: 'moxfield', updated_at: daysAgo(5), cards: 100, identity: ['W', 'R'],
      errors: 0, warns: 3, audited: true, commander: 'Aurelia, Exemplar of Justice', art: null, brew_of: null,
      lands: null, avg_mv: null, archetype: null, arena: null },
    { id: 0, name: 'Boros energy', format: 'modern', detected_bracket: null,
      source: 'arena', updated_at: daysAgo(9), cards: 75, identity: ['R', 'W'],
      errors: 0, warns: 0, audited: true, commander: null, art: null, brew_of: null,
      lands: 22, avg_mv: 1.83, archetype: 'Boros Energy', arena: null },
  ]
</script>

<div class="tiles">
  {#each decks as d, i (i)}<DeckTile {d} href={null} />{/each}
</div>
