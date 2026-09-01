<script lang="ts">
  // `{1}{W}{W}` -> coloured pips; costs are the subject's own notation.
  let { cost }: { cost: string | null } = $props()
  const parts = $derived.by(() => {
    if (!cost) return []
    const out: Array<{ sym: string } | { text: string }> = []
    let rest = String(cost)
    const re = /\{([^}]{1,3})\}/g
    let last = 0, m
    while ((m = re.exec(rest))) {
      if (m.index > last) out.push({ text: rest.slice(last, m.index) })
      out.push({ sym: m[1] })
      last = re.lastIndex
    }
    if (last < rest.length) out.push({ text: rest.slice(last) })
    return out
  })
</script>

{#each parts as p}
  {#if 'sym' in p}
    <i class="ms ms-{'WUBRG'.includes(p.sym) ? p.sym : 'C'}">{p.sym}</i>
  {:else}{p.text}{/if}
{/each}
