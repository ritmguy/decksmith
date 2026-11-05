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
   *
   * Mana costs (`{2}{U}{U}`) render as the same pips the card lists use. Brew
   * argues in costs -- "15 blue sources cast {U}{U} on turn four 78% of the
   * time" -- and braces are the one thing in an answer that reads as a
   * database dump. Matched only for real symbols, so `{x}` in a sentence or an
   * unclosed `{2` mid-stream stays text; `code` stays literal, as code should.
   *
   * Card names can be links (brew-polish item 12, D35): given `cards` and
   * `oncard`, every exact mention of one in the words -- bold and emphasis
   * included, code spans and mana pips never -- is a button that opens the
   * card. Brew passes them; Ask does not yet (D37), so it renders as before.
   */
  import Mana from './Mana.svelte'
  import { matcher } from '../lib/cardrefs'
  import type { BrewCardRef } from '../lib/types'

  let { text, cursor = false, cards, oncard, onlit }: {
    text: string
    cursor?: boolean
    cards?: BrewCardRef[]
    oncard?: (oracle_id: string) => void
    /** Which card a link is pointed at -- hover or focus -- and null when it
     *  is let go. The deck page's panel lights that card's row in the list
     *  beside it (plans/deck-panel.md F1). */
    onlit?: (oracle_id: string | null) => void
  } = $props()

  const names = $derived(oncard ? matcher(cards) : null)

  type Tok = { t: 'text' | 'b' | 'i' | 'code'; s: string }
  type Block =
    | { k: 'p' | 'h'; toks: Tok[] }
    | { k: 'ul'; items: Tok[][] }

  // Emphasis NESTS, one level each way: italic inside bold, bold inside
  // italic. Brew 218 wrote `**Bowmasters triggers on *your* extra draws**`,
  // and the old `\*\*[^*]+\*\*` could not span the inner stars, so the page
  // printed a stray `*`, an italic, a plain "your", an italic and another `*`
  // (2026-10-16). An italic may not close on a star that opens a bold
  // (`(?!\*)`), or `*a **b** c*` ends at `*a *`. `tests/test_prose_inline.py`
  // reads this line.
  const INLINE = /(\*\*(?:[^*]|\*[^*\n]+\*)+?\*\*|`[^`]+`|\*(?:[^*\n]|\*\*[^*\n]+\*\*)+?\*(?!\*))/g
  // One run of symbols, kept whole so `{2}{U}{U}` is one cost, not three.
  // Generic, coloured, hybrid, Phyrexian, X, snow, tap: what Mana.svelte draws.
  const SYM = String.raw`\{(?:[WUBRGCSXYZTQE]|\d{1,2}|[WUBRGC2]/[WUBRGP])\}`
  const MANA = new RegExp(`((?:${SYM})+)`)
  const WHOLE = new RegExp(`^(?:${SYM})+$`)
  const words = (s: string) => s.split(MANA).filter(Boolean)
  const isMana = (s: string) => WHOLE.test(s)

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

{#snippet said(s: string)}
  {#each words(s) as w}{#if isMana(w)}<Mana cost={w} />{:else if names}{#each names.split(w) as pc}{#if pc.ref}{@const r = pc.ref}<button
    class="cardref" type="button" onclick={() => oncard?.(r.oracle_id)}
    onmouseenter={() => onlit?.(r.oracle_id)} onmouseleave={() => onlit?.(null)}
    onfocus={() => onlit?.(r.oracle_id)} onblur={() => onlit?.(null)}>{pc.text}</button>{:else}{pc.text}{/if}{/each}{:else}{w}{/if}{/each}
{/snippet}

<!-- Bold and italic re-read their own words, so the one level of nesting
     INLINE allows renders as nesting rather than as literal stars. -->
{#snippet run(toks: Tok[])}
  {#each toks as tk}
    {#if tk.t === 'b'}<strong>{@render run(inline(tk.s))}</strong>
    {:else if tk.t === 'i'}<em>{@render run(inline(tk.s))}</em>
    {:else if tk.t === 'code'}<code>{tk.s}</code>
    {:else}{@render said(tk.s)}{/if}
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
