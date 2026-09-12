<script lang="ts">
  import Mana from './Mana.svelte'
  import type { TablePayload } from '../lib/types'
  let { p }: { p: TablePayload } = $props()
</script>

<div class="tblwrap">
  <table>
    <thead><tr>{#each p.columns as c}<th>{c}</th>{/each}</tr></thead>
    <tbody>
      {#each p.rows as row}
        <tr>{#each row as v}<td><Mana cost={String(v)} /></td>{/each}</tr>
      {/each}
    </tbody>
  </table>
</div>
