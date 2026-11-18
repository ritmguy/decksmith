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
   * `oncard`, the FIRST exact mention of each card in the words -- bold and
   * emphasis included, code spans and mana pips never -- is a button that
   * opens the card. Later mentions in the same answer are plain words (UI
   * revamp B1, 2026-11-05): brew 218's three turns drew 52 links, and a dense
   * turn read as a list of links; once per card per answer is 33. Brew
   * passes them; Ask does not yet (D37), so it renders as before.
   */
  import Mana from './Mana.svelte'
  import { matcher } from '../lib/cardrefs'
  import type { BrewCardRef } from '../lib/types'

  let { text, cursor = false, cards, oncard, onlit, onturn }: {
    text: string
    cursor?: boolean
    cards?: BrewCardRef[]
    oncard?: (oracle_id: string) => void
    /** Which card a link is pointed at -- hover or focus -- and null when it
     *  is let go. The deck page's panel lights that card's row in the list
     *  beside it (plans/deck-panel.md F1). */
    onlit?: (oracle_id: string | null) => void
    /** The Match log's game review (game-memory B3, D12/D23): "turn 14" and
     *  "turns 7–12" become buttons that go to that turn of the record below.
     *  Only when given; Ask and Brew never pass it. */
    onturn?: (turn: number) => void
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

  // ---- B1: the words, cut into pieces once, in reading order, so "first
  // mention" is decided by position in the answer rather than by whichever
  // snippet happens to render first. One `seen` set per answer: each Prose
  // is one answer (Brew's turn, Ask's reply).
  type Piece = { mana: string } | { text: string; ref?: BrewCardRef; turn?: number }
  // "turn 14", "Turns 7–12", "turns 5-6": the link goes to the first turn
  // named. Whole words, so "return 3" never matches.
  const TURN = /(\b[Tt]urns?\s+\d{1,3}(?:\s*[–-]\s*\d{1,3})?\b)/
  const turnOf = (s: string) => TURN.test(s) && new RegExp(`^${TURN.source}$`).test(s)
    ? Number(s.match(/\d+/)![0]) : null
  type Node = { t: 'b' | 'i'; kids: Node[] } | { t: 'code'; s: string } | { t: 'words'; parts: Piece[] }
  type Out = { k: 'p' | 'h'; nodes: Node[] } | { k: 'ul'; items: Node[][] }
  function cut(toks: Tok[], seen: Set<string>): Node[] {
    return toks.map((tk): Node => {
      if (tk.t === 'b' || tk.t === 'i') return { t: tk.t, kids: cut(inline(tk.s), seen) }
      if (tk.t === 'code') return { t: 'code', s: tk.s }
      const parts: Piece[] = []
      for (const w0 of words(tk.s)) {
        if (isMana(w0)) { parts.push({ mana: w0 }); continue }
        for (const w of onturn ? w0.split(TURN).filter(Boolean) : [w0]) {
        const t = onturn ? turnOf(w) : null
        if (t !== null) { parts.push({ text: w, turn: t }); continue }
        if (!names) { parts.push({ text: w }); continue }
        for (const pc of names.split(w)) {
          if (pc.ref && !seen.has(pc.ref.oracle_id)) {
            seen.add(pc.ref.oracle_id)
            parts.push({ text: pc.text, ref: pc.ref })
          } else parts.push({ text: pc.text })
        }
        }
      }
      return { t: 'words', parts }
    })
  }
  const shown = $derived.by((): Out[] => {
    const seen = new Set<string>()
    return blocks.map(b => b.k === 'ul'
      ? { k: 'ul' as const, items: b.items.map(it => cut(it, seen)) }
      : { k: b.k, nodes: cut(b.toks, seen) })
  })
</script>

{#snippet said(parts: Piece[])}
  {#each parts as pc}{#if 'mana' in pc}<Mana cost={pc.mana} />{:else if pc.ref}{@const r = pc.ref}<button
    class="cardref" type="button" onclick={() => oncard?.(r.oracle_id)}
    onmouseenter={() => onlit?.(r.oracle_id)} onmouseleave={() => onlit?.(null)}
    onfocus={() => onlit?.(r.oracle_id)} onblur={() => onlit?.(null)}>{pc.text}</button>{:else if pc.turn != null}{@const n = pc.turn}<button
    class="turnref" type="button" onclick={() => onturn?.(n)}>{pc.text}</button>{:else}{pc.text}{/if}{/each}
{/snippet}

<!-- Bold and italic re-read their own words, so the one level of nesting
     INLINE allows renders as nesting rather than as literal stars. -->
{#snippet run(nodes: Node[])}
  {#each nodes as n}
    {#if n.t === 'b'}<strong>{@render run(n.kids)}</strong>
    {:else if n.t === 'i'}<em>{@render run(n.kids)}</em>
    {:else if n.t === 'code'}<code>{n.s}</code>
    {:else if n.t === 'words'}{@render said(n.parts)}{/if}
  {/each}
{/snippet}

{#if cursor && !shown.length}
  <!-- Adaptive thinking can run ten seconds before the first token; without
       this the log is an empty stub and the page looks broken. -->
  <p><span class="cursor">▋</span></p>
{/if}
{#each shown as b, i (i)}
  {@const tip = cursor && i === shown.length - 1}
  {#if b.k === 'h'}
    <p class="ph">{@render run(b.nodes)}{#if tip}<span class="cursor">▋</span>{/if}</p>
  {:else if b.k === 'ul'}
    <ul class="pul">
      {#each b.items as it, j (j)}
        <li>{@render run(it)}{#if tip && j === b.items.length - 1}<span class="cursor">▋</span>{/if}</li>
      {/each}
    </ul>
  {:else}
    <p>{@render run(b.nodes)}{#if tip}<span class="cursor">▋</span>{/if}</p>
  {/if}
{/each}
