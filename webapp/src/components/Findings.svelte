<script lang="ts">
  import Finding from './Finding.svelte'
  import { plural } from '../lib/util'
  // Aliased: `Finding` is already the component imported above.
  import type { Changes, Finding as FindingRow } from '../lib/types'

  // The engine's layers, in the reader's words. diagnosis -> measurement ->
  // prescription stays the spine; only the words on it are the reader's.
  const LAYER_NAMES: Record<string, string> = {
    diagnosis: 'What we noticed',
    measurement: 'How it measures up',
    prescription: 'Suggested fixes',
  }
  const LAYERS = ['diagnosis', 'measurement', 'prescription']

  let { findings, changes = null, llm = false }:
    { findings: FindingRow[]; changes?: Changes | null; llm?: boolean } = $props()
</script>

{#each LAYERS as layer (layer)}
  {@const group = findings.filter(f => f.layer === layer)}
  {#if group.length}
    <section class="layer">
      <div class="layerhead">
        <h2>{LAYER_NAMES[layer] ?? layer}</h2><span class="line"></span>
        <span class="n">{plural(group.length, 'finding')}</span>
      </div>
      {#each group as f (f.code + f.claim)}
        <Finding {f} isNew={!!changes?.appeared?.includes(f.code)} {llm} />
      {/each}
    </section>
  {/if}
{/each}
