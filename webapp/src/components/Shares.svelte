<script lang="ts">
  import { arch, nice } from '../lib/util'
  // Ranked magnitude, one series; length carries the value, rows direct-labelled.
  let { rows, valueKey, labelKey, unit, rateKey = '' }: {
    rows: any[]; valueKey: string; labelKey: string; unit: string
    // A second measured column (the field's win rate). Optional, because most
    // callers have one series and a header-less extra number is a riddle.
    rateKey?: string
  } = $props()
  const top = $derived(rows.length ? rows[0][valueKey] : 1)
</script>

<div class="shares">
  {#each rows as r}
    <div class="share" class:rated={!!rateKey}>
      <span class="lbl" title={r[labelKey]}>{nice(arch(r[labelKey]))}{#if r.kind === 'unmatched'}<span class="unmatched" title="matched no archetype definition">?</span>{/if}</span>
      <span class="bartrack">
        <span class="bar" style="width:{Math.round(r[valueKey] / top * 1000) / 10}%"
              title="{r[labelKey]}: {r[valueKey].toLocaleString()} {unit}"></span>
      </span>
      <span class="amt">{(r.share * 100).toFixed(1)}%
        <small>{r[valueKey].toLocaleString()}</small></span>
      {#if rateKey}
        <span class="rate">{r[rateKey] == null ? '—'
          : (r[rateKey] * 100).toFixed(0) + '%'}</span>
      {/if}
    </div>
  {/each}
</div>
