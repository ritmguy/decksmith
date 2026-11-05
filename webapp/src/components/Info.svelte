<!--
  Info -- the ⓘ after a heading or a number, which opens the sentence that
  explains it (UI revamp R3 b, 2026-11-05).

  The explanations were the faintest text on screen -- `--ink-3`, 3.0:1, at
  13px -- and they were also the most of it: Command Zone's two footnotes
  alone ran 140 words under 48 band rows. Chris chose "behind an ⓘ, and the
  page stays clean". Verdict lines, headlines and empty states are content,
  not explanations, so they never go behind one.

  The note opens IN PLACE, not in the ? drawer: these sentences carry live
  numbers ("809 player decks", "198 Commander precons") that a guide page
  cannot. A "how to read this" HelpLink, where one exists, goes inside the
  note, so the longer reading is one more press from the short one.

  This is the button only. The caller owns the note, because the button sits
  in a heading row while the note belongs under it:

      let why = $state(false)
      <h2>…</h2><Info bind:open={why} controls="cz-why" />
      <div class="infonote" id="cz-why" hidden={!why}>…</div>

  Props
    open      bindable; collapsed by default and not remembered
    controls  the note's id, for `aria-controls`
    label     the accessible name; "What this means" unless the spot wants other
-->
<script lang="ts">
  let { open = $bindable(false), controls, label = 'What this means' }:
    { open?: boolean; controls: string; label?: string } = $props()
</script>

<button class="info" type="button" aria-label={label} title={label}
        aria-expanded={open} aria-controls={controls}
        onclick={() => (open = !open)}><span aria-hidden="true">ⓘ</span></button>
