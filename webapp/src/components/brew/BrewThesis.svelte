<!--
  BrewThesis -- what the deck is FOR: its intent, how it wins, its colours,
  where it sits in the field, and anything else worth writing down.

  D5: "What has to get settled is intent and how the deck wins" -- usually in
  the first phase, "but it may not" be, so every field is editable in place at
  any time, and an unsaid one reads as unsaid rather than as missing. The AI
  writes here too (a `thesis` event), and a person's edit goes to the same
  record: `PATCH {thesis: {<one field>}}`, partial by contract.

  Win conditions are a LIST; they are edited one per line, which is how a
  player writes them on paper anyway.
-->
<script lang="ts">
  import EditField from './EditField.svelte'
  import type { Thesis } from '../../lib/types'

  let { thesis, disabled, onsave }: {
    thesis: Thesis
    disabled: boolean
    onsave: (patch: Partial<Thesis>) => Promise<boolean>
  } = $props()

  const lines = (v: string | null) =>
    (v ?? '').split('\n').map(l => l.replace(/^[-•*]\s*/, '').trim()).filter(Boolean)
</script>

<section class="brewsec" aria-labelledby="bt-head">
  <div class="brewhead"><h3 id="bt-head">Thesis</h3><span class="line"></span></div>
  <dl class="brewthesis">
    <dt>intent</dt>
    <dd><EditField value={thesis.intent} label="Intent" multiline {disabled}
                   empty="What is this deck trying to do?"
                   onsave={v => onsave({ intent: v })} /></dd>
    <dt>wins with</dt>
    <dd><EditField value={thesis.win_cons.length ? thesis.win_cons.join('\n') : null}
                   label="Win conditions, one per line" multiline {disabled}
                   empty="How does it win? One per line."
                   onsave={v => onsave({ win_cons: lines(v) })} /></dd>
    <dt>colours</dt>
    <dd><EditField value={thesis.colours} label="Colours" {disabled}
                   onsave={v => onsave({ colours: v })} /></dd>
    <dt>in the field</dt>
    <dd><EditField value={thesis.field} label="Its place in the field" multiline {disabled}
                   empty="Where it sits among what people play, or the gap it fills"
                   onsave={v => onsave({ field: v })} /></dd>
    <dt>notes</dt>
    <dd><EditField value={thesis.notes} label="Notes" multiline {disabled} empty="—"
                   onsave={v => onsave({ notes: v })} /></dd>
  </dl>
</section>
