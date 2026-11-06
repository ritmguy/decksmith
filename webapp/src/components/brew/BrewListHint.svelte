<!--
  BrewListHint -- under a Brew box: what its text will read as, before it is
  sent (plans/brew-import.md D45).

  A pasted Arena export is 75 lines the player cannot check by eye. This says
  "Reads as a decklist · 60 main · 15 sideboard" -- or names the lines that did
  not read -- so a typo or a half-copied list is caught BEFORE a paid turn
  starts, not three answers later.

  The reading is the SERVER's (`POST /api/brew/read`), the same parser the turn
  uses, so the two can never disagree; this file parses nothing. It asks only
  once the text has a list's worth of lines, and waits for typing to pause.

  Props
    text    the box's text
    format  the build's format, for the parser's one format-aware dialect
    read    the reading, when the parent already asks for it. The start page
            asks on every pause, for the line saying what the WORDS read as
            (brew-merge M6), and the one endpoint answers both; given, this
            only draws, so a pause costs one call and not two.
-->
<script lang="ts">
  import { readBrewText } from '../../lib/api'
  import type { BrewListRead } from '../../lib/types'

  let { text, format, read: given }:
    { text: string; format?: string; read?: BrewListRead | null } = $props()

  let fetched = $state<BrewListRead | null>(null)
  const read = $derived(given !== undefined ? given : fetched)
  let seq = 0

  $effect(() => {
    if (given !== undefined) return
    const t = text
    const f = format
    // Eight lines is the server's own floor for a list; below it there is
    // nothing to ask about, and the hint stays empty.
    if (t.split('\n').filter(l => l.trim()).length < 8) {
      fetched = null
      return
    }
    const mine = ++seq
    const timer = setTimeout(() => {
      readBrewText(t, f).then(r => { if (mine === seq) fetched = r })
        .catch(() => { if (mine === seq) fetched = null })
    }, 450)
    return () => clearTimeout(timer)
  })

  const plural = (n: number, one: string, many = one + 's') => `${n} ${n === 1 ? one : many}`
</script>

{#if read && (read.lists.length || read.near.length)}
  <div class="brewlisthint" aria-live="polite">
    {#each read.lists as l, i (i)}
      <p class="brewlisthintrow">
        <span class="brewlisttag">list</span>
        <span>Reads as a decklist{l.name ? `: ${l.name}` : ''}</span>
        <span class="brewlistcount">{l.main} main{l.side ? ` · ${l.side} sideboard` : ''}</span>
      </p>
      {#if l.unresolved.length}
        <p class="brewlisthintbad">{plural(l.unresolved.length, 'name')} not read:
          {l.unresolved.slice(0, 6).join(', ')}{l.unresolved.length > 6 ? '…' : ''}.
          Fix {l.unresolved.length === 1 ? 'it' : 'them'} here, or the AI works without
          {l.unresolved.length === 1 ? 'that card' : 'those cards'}.</p>
      {/if}
    {/each}
    {#each read.near as n, i (i)}
      <p class="brewlisthintbad">This looks like a list, but only {n.read} of its
        {n.lines} lines are cards we know{n.unresolved.length
          ? ` (not read: ${n.unresolved.slice(0, 4).join(', ')}${n.unresolved.length > 4 ? '…' : ''})`
          : ''}. It will be sent as words.</p>
    {/each}
  </div>
{/if}
