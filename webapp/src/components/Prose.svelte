<script lang="ts">
  /**
   * The little markdown the advisor actually writes, rendered as elements.
   *
   * The model answers in prose with bold leads, the odd bullet list and card
   * names in emphasis; before this the drawer showed the asterisks. Two rules
   * shaped it: no dependency (guardrail 8), and no `{@html}` — the text is
   * model output carrying user card names, so it is rendered as tokens into
   * real elements and can never become markup.
   *
   * Underscore italics are deliberately NOT supported: finding codes like
   * ANTI_SYNERGY_SHROUD would italicise their own middles.
   */
  let { text, cursor = false }: { text: string; cursor?: boolean } = $props()

  type Tok = { t: 'text' | 'b' | 'i' | 'code'; s: string }
  type Block =
    | { k: 'p' | 'h'; toks: Tok[] }
    | { k: 'ul'; items: Tok[][] }

  const INLINE = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\n]+\*)/g

  function inline(s: string): Tok[] {
    return s.split(INLINE).filter(Boolean).map(part => {
      if (part.startsWith('**') && part.endsWith('**'))
        return { t: 'b' as const, s: part.slice(2, -2) }
      if (part.startsWith('`') && part.endsWith('`'))
        return { t: 'code' as const, s: part.slice(1, -1) }
      if (part.startsWith('*') && part.endsWith('*') && part.length > 2)
        return { t: 'i' as const, s: part.slice(1, -1) }
      return { t: 'text' as const, s: part }
    })
  }

  /** Line-based on purpose: it must stay sane on a half-streamed answer. */
  function parse(src: string): Block[] {
    const out: Block[] = []
    let para: string[] = []
    const flush = () => {
      if (para.length) out.push({ k: 'p', toks: inline(para.join(' ')) })
      para = []
    }
    for (const raw of (src ?? '').split('\n')) {
      const line = raw.trim()
      const bullet = line.match(/^(?:[-*•]|\d+[.)])\s+(.*)$/)
      const head = line.match(/^#{1,4}\s+(.*)$/)
      if (!line) { flush(); continue }
      if (head) { flush(); out.push({ k: 'h', toks: inline(head[1]) }); continue }
      if (bullet) {
        flush()
        const last = out[out.length - 1]
        if (last?.k === 'ul') last.items.push(inline(bullet[1]))
        else out.push({ k: 'ul', items: [inline(bullet[1])] })
        continue
      }
      para.push(line)
    }
    flush()
    return out
  }

  const blocks = $derived(parse(text))
</script>

{#snippet run(toks: Tok[])}
  {#each toks as tk}
    {#if tk.t === 'b'}<strong>{tk.s}</strong>
    {:else if tk.t === 'i'}<em>{tk.s}</em>
    {:else if tk.t === 'code'}<code>{tk.s}</code>
    {:else}{tk.s}{/if}
  {/each}
{/snippet}

{#if cursor && !blocks.length}
  <!-- Adaptive thinking can run ten seconds before the first token; without
       this the log is an empty stub and the page looks broken. -->
  <p><span class="cursor">▋</span></p>
{/if}
{#each blocks as b, i (i)}
  {@const tip = cursor && i === blocks.length - 1}
  {#if b.k === 'h'}
    <p class="ph">{@render run(b.toks)}{#if tip}<span class="cursor">▋</span>{/if}</p>
  {:else if b.k === 'ul'}
    <ul class="pul">
      {#each b.items as it, j (j)}
        <li>{@render run(it)}{#if tip && j === b.items.length - 1}<span class="cursor">▋</span>{/if}</li>
      {/each}
    </ul>
  {:else}
    <p>{@render run(b.toks)}{#if tip}<span class="cursor">▋</span>{/if}</p>
  {/if}
{/each}
