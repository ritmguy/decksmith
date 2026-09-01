<script lang="ts">
  import { arch, nice } from '../lib/util'
  // Ranked magnitude, one series; length carries the value, rows direct-labelled.
  let { rows, valueKey, labelKey, unit }: {
    rows: any[]; valueKey: string; labelKey: string; unit: string
  } = $props()
  const top = $derived(rows.length ? rows[0][valueKey] : 1)
</script>

<div class="shares">
  {#each rows as r}
    <div class="share">
      <span class="lbl" title={r[labelKey]}>{nice(arch(r[labelKey]))}{#if r.kind === 'unmatched'}<span class="unmatched" title="matched no archetype definition">?</span>{/if}</span>
      <span class="bartrack">
        <span class="bar" style="width:{Math.round(r[valueKey] / top * 1000) / 10}%"
              title="{r[labelKey]}: {r[valueKey].toLocaleString()} {unit}"></span>
      </span>
      <span class="amt">{(r.share * 100).toFixed(1)}%
        <small>{r[valueKey].toLocaleString()}</small></span>
    </div>
  {/each}
</div>
