<!--
  EditField -- one value, edited where it is read (D5: the thesis "stays
  editable throughout", so editing it must not mean opening a form).

  The deck page's rename rules, for the same reason they are its rules: Enter
  commits, Escape abandons, blur commits -- a text field that only answers a
  button is a field people lose work in. A multi-line value takes Enter as a
  new line, so Ctrl/Cmd+Enter (or leaving the box) commits it instead.

  Props
    value      the current text, or null while it is unsaid
    label      what the field is, for the box's accessible name
    multiline  a paragraph or a one-per-line list rather than a phrase
    empty      what an unsaid value reads as
    disabled   while the AI is answering, or a save is in flight
    onsave     (next | null) => Promise<boolean>; false keeps the box open with
               the person's words still in it, so a failed save loses nothing
    shown      optional: what the value reads as when not being edited, for a
               value that is more than its text (the win conditions show the
               cards each one names). Spans only -- it renders inside a button.
-->
<script lang="ts">
  import type { Snippet } from 'svelte'

  let { value, label, multiline = false, empty = 'not settled yet', disabled = false, onsave, shown }: {
    value: string | null
    label: string
    multiline?: boolean
    empty?: string
    disabled?: boolean
    onsave: (next: string | null) => Promise<boolean>
    shown?: Snippet
  } = $props()

  let editing = $state(false)
  let text = $state('')
  let saving = $state(false)
  let box = $state<HTMLTextAreaElement | null>(null)

  function open() {
    if (disabled) return
    text = value ?? ''
    editing = true
  }
  async function commit() {
    if (!editing || saving) return
    const next = text.trim()
    if (next === (value ?? '').trim()) { editing = false; return }
    saving = true
    const ok = await onsave(next || null)
    saving = false
    if (ok) editing = false
  }
  function key(e: KeyboardEvent) {
    if (e.key === 'Escape') { e.preventDefault(); editing = false }
    else if (e.key === 'Enter' && !e.shiftKey && (!multiline || e.metaKey || e.ctrlKey)) {
      e.preventDefault()
      commit()
    }
  }
  // Focus once the box exists, caret at the end: the usual edit is adding a
  // clause, not retyping the thesis.
  $effect(() => {
    if (editing && box) {
      box.focus()
      box.setSelectionRange(box.value.length, box.value.length)
    }
  })
</script>

{#if editing}
  <textarea class="brewedit" class:multi={multiline} bind:this={box} bind:value={text}
            rows={multiline ? 3 : 1} aria-label={label} disabled={saving}
            onkeydown={key} onblur={commit}></textarea>
{:else}
  <button class="brewval" type="button" onclick={open} {disabled}
          aria-label={`${label}: ${value ?? empty}. Edit`}>
    {#if value && shown}<span class="brewvaltext">{@render shown()}</span>
    {:else if value}<span class="brewvaltext">{value}</span>{:else}<span class="brewunset">{empty}</span>{/if}
    <span class="brewedithint" aria-hidden="true">edit</span>
  </button>
{/if}
