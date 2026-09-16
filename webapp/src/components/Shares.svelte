<script lang="ts">
  import { arch, nice } from '../lib/util'
  import { roleName } from '../lib/roles'
  import type { ShareRow } from '../lib/types'
  // Ranked magnitude, one series; length carries the value, rows direct-labelled.
  let { rows, valueKey, labelKey, unit, rateKey = '' }: {
    // Keys are STRING PROPS, so the compiler cannot see which field is
    // read -- `valueKey="decks"`. That is the one shape a type cannot catch
    // here; it needs a test. The row itself is still worth narrowing.
    rows: ShareRow[]
    valueKey: string; labelKey: string; unit: string
    // A second measured column (the field's win rate). Optional, because most
    // callers have one series and a header-less extra number is a riddle.
    rateKey?: string
  } = $props()
  // The keys arrive as STRING PROPS, so a row's field types cannot be known
  // statically. Coerce once, here, rather than at five call sites: `labelKey`
  // always names text and `valueKey` always names a number, and saying so in
  // one place is the closest a type can get to a contract the compiler cannot
  // see. `Sideboard.svelte` passing a bad key is a test's job, not a type's.
  const lab = (r: ShareRow) => String(r[labelKey] ?? '')
  const val = (r: ShareRow) => Number(r[valueKey] ?? 0)
  const top = $derived(rows.length ? val(rows[0]) : 1)
  // A role row's label is a taxonomy KEY and reads as the player's name for it
  // (first-look D4: `removal_spot` -> `spot removal`); an archetype is a name
  // already and only needs its CamelCase opened up.
  const shown = (r: ShareRow) => labelKey === 'role' ? roleName(lab(r)) : nice(arch(lab(r)))
</script>

<div class="shares">
  {#each rows as r}
    <div class="share" class:rated={!!rateKey}>
      <span class="lbl" title={shown(r)}>{shown(r)}{#if r.kind === 'unmatched'}<span class="unmatched" title="matched no archetype definition">?</span>{/if}</span>
      <span class="bartrack">
        <span class="bar" style="width:{Math.round(val(r) / top * 1000) / 10}%"
              title="{lab(r)}: {val(r).toLocaleString()} {unit}"></span>
      </span>
      <!-- The unit is printed, not left to the bar's hover `title`: "11.8%
           1,737" asked "1,737 what?", and the answer differs by caller --
           decks in the field, slots in what sideboards want (first-look L14). -->
      <span class="amt">{(Number(r.share) * 100).toFixed(1)}%
        <small>{val(r).toLocaleString()} {unit}</small></span>
      {#if rateKey}
        <span class="rate">{r[rateKey] == null ? '—'
          : (Number(r[rateKey]) * 100).toFixed(0) + '%'}</span>
      {/if}
    </div>
  {/each}
</div>
