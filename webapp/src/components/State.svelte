<!--
  State -- the one component for what a page shows when it has nothing else to
  show (contract C7; decisions D10, D12). Four kinds, and none of them can be
  mistaken for another, which is the whole point: loading and total failure
  used to be pixel-identical (5a finding 15).

  Props
    kind     'loading' | 'failed' | 'empty' | 'clean'
    text     the line, in the app's voice:
               loading  "Measuring this deck…"        (a line, never a spinner)
               failed   "Couldn't reach the engine."  (say what broke)
               empty    "No decks here yet."          (neutral)
               clean    "Nothing broken."             (quiet, positive)
    action   optional { label, href?, onclick? }
               failed renders it as the retry ("Try again");
               empty renders it as the thing that would create data ("Import a
               deck"); loading and clean ignore it.
               Pass `href` already through withUser(); it is rendered as an
               <a> with use:link. With no href it is a <button>.
    children optional snippet rendered under the line -- the explanation
             paragraph or `.note` the existing sites carry as a second <p>.

  Treatment (app.css, "states"): loading is ink-3 italic text; failed wears the
  error rail and the `!` glyph and cannot read as a pass; empty is the dashed
  box; clean is a quiet info rail, NOT the dashed box.
-->
<script lang="ts">
  import type { Snippet } from 'svelte'
  import { link } from '../lib/router.svelte'

  let { kind, text, action, children }: {
    kind: 'loading' | 'failed' | 'empty' | 'clean'
    text: string
    action?: { label: string; href?: string; onclick?: () => void }
    children?: Snippet
  } = $props()
  const acts = $derived(!!action && (kind === 'failed' || kind === 'empty'))
</script>

<div class="state {kind}" role={kind === 'failed' ? 'alert' : undefined}
     aria-live={kind === 'loading' ? 'polite' : undefined}>
  {#if kind === 'failed'}<span class="bang" aria-hidden="true">!</span>{/if}
  <p class="text">{text}</p>
  {#if children}<div class="more">{@render children()}</div>{/if}
  {#if acts && action}
    {#if action.href}
      <a class="btn" class:primary={kind === 'empty'} href={action.href} use:link
         onclick={action.onclick}>{action.label}</a>
    {:else}
      <button class="btn" class:primary={kind === 'empty'} type="button"
              onclick={action.onclick}>{action.label}</button>
    {/if}
  {/if}
</div>
