<!--
  GuideProse -- the guide's markdown subset, rendered as real elements.

  The same posture as `Prose.svelte`, and for a sibling reason: no `{@html}`.
  The guide files are ours rather than a model's, but a renderer that turns
  text into markup is one careless file away from being an injection point,
  and the subset (headings, paragraphs, lists, bold, italic, links, tips,
  examples) is small enough to render as tokens. `lib/guide.ts` does the
  parsing; this only draws. Prose.svelte is left alone -- it has to survive a
  half-streamed answer, and this has to survive a link inside bold.

  Props
    blocks     parsed blocks from `lib/guide.ts`
    level      the element a `##` heading becomes (a `###` is one below it).
               The guide page's section titles are h2, so its body starts at
               3; the drawer's are h3, so it starts at 4.
    ids        false in the drawer, which can be open ON the guide page and
               would otherwise duplicate every heading id the page carries.
               Headings then carry the same string as `data-help-at` instead,
               which is what the drawer scrolls to when it opens AT a heading.
    mark       a heading id to mark as the one the reader was sent to. The
               drawer's scroll can only bring the LAST heading of a section
               partway up the panel, so position alone does not say which.
    onAnchor   what a `#slug` link does. The guide page reveals the section in
               place; everywhere else the default opens `/guide#slug`.
-->
<script lang="ts">
  import { link, navigate } from '../lib/router.svelte'
  import type { Block, Inline } from '../lib/guide'
  import Example from './guide/Example.svelte'

  let { blocks, level = 3, ids = true, mark, onAnchor }: {
    blocks: Block[]
    level?: number
    ids?: boolean
    mark?: string
    onAnchor?: (id: string) => void
  } = $props()

  function anchor(e: MouseEvent, href: string) {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return
    e.preventDefault()
    const id = href.slice(1)
    if (onAnchor) onAnchor(id)
    else navigate(`/guide#${id}`)
  }

  const h = (k: 'h2' | 'h3') => `h${Math.min(6, level + (k === 'h3' ? 1 : 0))}`
</script>

{#snippet run(kids: Inline[])}
  {#each kids as tk}
    {#if tk.t === 'text'}{tk.s}
    {:else if tk.t === 'a' && tk.kind === 'route'}<a class="glink" href={tk.href} use:link>{@render run(tk.kids)}</a>
    {:else if tk.t === 'a' && tk.kind === 'anchor'}<a class="glink" href="/guide{tk.href}"
      onclick={e => anchor(e, tk.href)}>{@render run(tk.kids)}</a>
    {:else if tk.t === 'a'}<a class="glink" href={tk.href} target="_blank"
      rel="noopener noreferrer">{@render run(tk.kids)}</a>
    {:else if tk.t === 'b'}<strong>{@render run(tk.kids)}</strong>
    {:else}<em>{@render run(tk.kids)}</em>{/if}
  {/each}
{/snippet}

<div class="gprose">
  {#each blocks as b, i (i)}
    {#if b.k === 'h2' || b.k === 'h3'}
      <svelte:element this={h(b.k)} class="gh {b.k}" class:helpat={mark === b.id}
        id={ids ? b.id : undefined} data-help-at={ids ? undefined : b.id}
        >{@render run(b.kids)}</svelte:element>
    {:else if b.k === 'p'}
      <p>{@render run(b.kids)}</p>
    {:else if b.k === 'tip'}
      <p class="gtip">{@render run(b.kids)}</p>
    {:else if b.k === 'ul'}
      <ul>{#each b.items as it, j (j)}<li>{@render run(it)}</li>{/each}</ul>
    {:else if b.k === 'ol'}
      <ol>{#each b.items as it, j (j)}<li>{@render run(it)}</li>{/each}</ol>
    {:else if b.k === 'example'}
      <Example name={b.name} />
    {/if}
  {/each}
</div>
