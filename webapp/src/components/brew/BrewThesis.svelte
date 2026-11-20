<!--
  BrewThesis -- what the deck is FOR: its intent, how it wins, its colours,
  where it sits in the field, and anything else worth writing down.

  D5: "What has to get settled is intent and how the deck wins" -- usually in
  the first phase, "but it may not" be, so every field is editable in place at
  any time, and an unsaid one reads as unsaid rather than as missing. The AI
  writes here too (a `thesis` event), and a person's edit goes to the same
  record: `PATCH {thesis: {<one field>}}`, partial by contract.

  Win conditions are a LIST; they are edited one per line, which is how a
  player writes them on paper anyway. Each one shows the cards it rests on
  (brew-polish item 5): brew 216's thesis went on listing Kaito after Kaito
  was struck, so a named card that has left the main deck is flagged here,
  in warn, with why -- the same words the AI is told every turn. Under the
  list, the ONE count the status bar also prints, and the engine's chance of
  having drawn one: a number, never a verdict (D14: the person decides).
-->
<script lang="ts">
  import EditField from './EditField.svelte'
  import Pips from '../Pips.svelte'
  import { winconParts, winOdds } from '../../lib/brew'
  import type { ThesisPatch } from '../../lib/api'
  import type { Thesis, WinCons } from '../../lib/types'

  let { thesis, wincons, disabled, onsave, commander = false }: {
    thesis: Thesis
    wincons: WinCons
    /** A Commander brew has no tournament field to sit in (brief E1: 814
     *  player decks over 617 commanders), so "in the field" is not asked. */
    commander?: boolean
    disabled: boolean
    onsave: (patch: ThesisPatch) => Promise<boolean>
  } = $props()

  const lines = (v: string | null) =>
    (v ?? '').split('\n').map(l => l.replace(/^[-•*]\s*/, '').trim()).filter(Boolean)
  const winText = $derived(thesis.win_cons.length ? thesis.win_cons.map(w => w.text).join('\n') : null)
  // The bar's phrase (D34): conditions written here, then the cards they name.
  const count = $derived(winconParts({ conditions: thesis.win_cons.length, cards: wincons.cards }))
  // Colours as pips, the way every deck in the app shows them (Stage 4):
  // "WU" read as two letters. Only when the field IS colour letters; words
  // ("Azorius, splashing red") stay words.
  const pipsOf = (v: string | null) => {
    const k = (v ?? '').replace(/[\s/,+-]/g, '').toUpperCase()
    return /^[WUBRG]{1,5}$/.test(k) ? [...new Set(k.split(''))] : null
  }
  const colourPips = $derived(pipsOf(thesis.colours))
</script>

<section class="brewsec" aria-labelledby="bt-head">
  <div class="brewhead"><h3 id="bt-head">Thesis</h3><span class="line"></span></div>
  <dl class="brewthesis">
    <dt>intent</dt>
    <dd><EditField value={thesis.intent} label="Intent" multiline {disabled}
                   empty="What is this deck trying to do?"
                   onsave={v => onsave({ intent: v })} /></dd>
    <dt>wins with</dt>
    <dd>
      <EditField value={winText} label="Win conditions, one per line" multiline {disabled}
                 empty="How does it win? One per line."
                 onsave={v => onsave({ win_cons: lines(v) })}>
        {#snippet shown()}
          {#each thesis.win_cons as w, i (i)}
            <span class="brewwin">
              <span>{w.text}</span>
              {#if w.cards.length}
                <span class="brewwincards">
                  {#each w.cards as c (c.oracle_id)}
                    {#if c.lost}
                      <!-- U+FE0E: the text glyph, not the colour emoji a
                           fallback font draws for a bare ⚠. -->
                      <span class="brewwincard lost">⚠&#xFE0E; {c.name} — {c.lost}</span>
                    {:else}
                      <span class="brewwincard"><span class="qty">{c.copies}</span> {c.name}</span>
                    {/if}
                  {/each}
                </span>
              {/if}
            </span>
          {/each}
        {/snippet}
      </EditField>
      {#if wincons.filed.length}
        <!-- One span, so the line is ONE item of `.brewwinsum`'s grid. Bare,
             each card and each comma was a grid row of its own: "4 Ornithopter",
             then ",", then "2 Esper Sentinel" (screenshot, 2026-11-20). The comma
             is `{', '}` because Svelte trims the space at a block's edge, and
             the count is held to its card by a no-break space: inline, the line
             wrapped between "4" and "Ornithopter". -->
        <p class="brewwinsum"><span>also filed as a win condition:
          {#each wincons.filed as c, i (c.oracle_id)}{#if i}{', '}{/if}<span
            class="brewwincard"><span class="qty">{c.copies}</span>&nbsp;{c.name}</span>{/each}</span></p>
      {/if}
      {#if wincons.cards}
        <!-- Two lines on purpose: run together they wrapped with a stray
             leading dot (screenshot-caught). Compare's words for the same
             paths (lib/measures.ts). -->
        <p class="brewwinsum">
          <span class="brewwincount">{count}</span>
          <!-- The turns are the engine's: 4/6/8 for 60-card, 6/8/10 for a
               Commander brew (brew-merge E1). -->
          <span>a win con seen by {winOdds(wincons.p_by_turn)}</span>
        </p>
      {/if}
    </dd>
    <dt>colours</dt>
    <dd><EditField value={thesis.colours} label="Colours" {disabled}
                   onsave={v => onsave({ colours: v })}>
      {#snippet shown()}
        {#if colourPips}<span class="brewpips"><Pips identity={colourPips} /><span
          class="vh">{thesis.colours}</span></span>{:else}{thesis.colours}{/if}
      {/snippet}
    </EditField></dd>
    {#if !commander}
    <dt>in the field</dt>
    <dd><EditField value={thesis.field} label="Its place in the field" multiline {disabled}
                   empty="Where it sits among what people play, or the gap it fills"
                   onsave={v => onsave({ field: v })} /></dd>
    {/if}
    <dt>notes</dt>
    <dd><EditField value={thesis.notes} label="Notes" multiline {disabled} empty="—"
                   onsave={v => onsave({ notes: v })} /></dd>
  </dl>
</section>
