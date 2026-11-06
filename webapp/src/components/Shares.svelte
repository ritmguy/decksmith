<script lang="ts">
  import { arch, nice } from '../lib/util'
  import { roleName } from '../lib/roles'
  import { tip } from '../lib/tip'
  import type { ShareRow } from '../lib/types'
  // Ranked magnitude, one series; length carries the value, rows direct-labelled.
  let { rows, valueKey, labelKey, unit, rateKey = '', moveKey = '', since = '', onpick }: {
    // Keys are STRING PROPS, so the compiler cannot see which field is
    // read -- `valueKey="decks"`. That is the one shape a type cannot catch
    // here; it needs a test. The row itself is still worth narrowing.
    rows: ShareRow[]
    valueKey: string; labelKey: string; unit: string
    // A second measured column (the field's win rate). Optional, because most
    // callers have one series and a header-less extra number is a riddle.
    rateKey?: string
    // Which way each row is moving (UI revamp M1 b): one hue for how BIG, and
    // the blue/amber direction pair for which WAY, from the trend -- the bar
    // stays one series. `since` names the month the move is counted from.
    moveKey?: string
    since?: string
    // Tapping a label opens what is behind it: the field's archetypes open a
    // real list (plans/field-lists.md). Not the "<Colour> Unknown" piles
    // (`kind: 'unmatched'`), which are a mixture with no list to show (D6).
    onpick?: (r: ShareRow) => void
  } = $props()
  const pickable = (r: ShareRow) => !!onpick && r.kind !== 'unmatched'
  const move = (r: ShareRow) => (moveKey && r[moveKey] != null ? Number(r[moveKey]) : null)
  // One scale for the column: the biggest move is the strongest tint.
  const moveTop = $derived(Math.max(1e-9, ...rows.map(r => Math.abs(move(r) ?? 0))))
  const strength = (x: number) => Math.max(4, Math.round(Math.abs(x) / moveTop * 40))
  const dir = (x: number) => (Math.abs(x) < 0.0005 ? 0 : Math.sign(x))
  const WAY: Record<number, string> = { 1: 'up', 0: 'level', [-1]: 'down' }
  const GLYPH: Record<number, string> = { 1: '▲', 0: '·', [-1]: '▼' }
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
    <div class="share" class:rated={!!rateKey} class:moved={!!moveKey}>
      {#if pickable(r)}
        <button type="button" class="lbl pick" aria-haspopup="dialog" title={shown(r)}
                onclick={() => onpick?.(r)}>{shown(r)}</button>
      {:else}
        <span class="lbl" title={shown(r)}>{shown(r)}{#if r.kind === 'unmatched'}<span class="unmatched" title="matched no archetype definition">?</span>{/if}</span>
      {/if}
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
      {#if moveKey}
        {@const x = move(r)}
        {#if x == null}
          <span class="move none">—</span>
        {:else}
          <!-- Under half a point either way rounds to 0.0: level, uncoloured. -->
          {@const d = dir(x)}
          <span class="move" class:ri={d > 0} class:fa={d < 0} style="--m:{strength(x)}%"
                use:tip={`${shown(r)}: ${WAY[d]} ${Math.abs(x * 100).toFixed(1)} points since ${since}`}
            ><span aria-hidden="true">{GLYPH[d]}</span><span class="vh">{WAY[d]}</span>
            {Math.abs(x * 100).toFixed(1)}<span class="u">&nbsp;pts</span></span>
        {/if}
      {/if}
    </div>
  {/each}
</div>
