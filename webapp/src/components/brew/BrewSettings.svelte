<!--
  BrewSettings -- the three things a build carries that are not cards: Bo1 or
  Bo3 (D8), how hard the AI thinks (D12, default high), and whether the deck
  is finished.

  "Finished" is not a lock (D5 says nothing is). It is the switch the deck
  page's audit reads: while a brew is a draft and its main deck is short of
  the format's size, the size and land-count findings are held back, so a
  16-card core does not read "44 cards short, no lands".
-->
<script lang="ts">
  import type { BrewPatch, Effort } from '../../lib/api'

  let { bo, effort, status, disabled, pending = '', onchange }: {
    bo: 1 | 3
    effort: Effort
    status: 'draft' | 'done'
    disabled: boolean
    /** The setting being saved, by its field name. */
    pending?: string
    onchange: (p: BrewPatch) => void
  } = $props()

  const EFFORTS: Effort[] = ['low', 'medium', 'high']
</script>

<section class="brewsec" aria-labelledby="bs2-head">
  <div class="brewhead"><h3 id="bs2-head">Settings</h3><span class="line"></span></div>
  <div class="brewsettings">
    <span class="brewlabel" id="bs2-bo">games</span>
    <div class="brewsetval">
      <div class="segctl" role="group" aria-labelledby="bs2-bo">
        <button type="button" aria-pressed={bo === 1} {disabled}
                onclick={() => bo !== 1 && onchange({ bo: 1 })}>Bo1</button>
        <button type="button" aria-pressed={bo === 3} {disabled}
                onclick={() => bo !== 3 && onchange({ bo: 3 })}>Bo3</button>
      </div>
      <span class="note">{bo === 1 ? 'No sideboard: the main deck answers the field alone.'
                                   : 'A 15-card sideboard, built last.'}</span>
    </div>

    <span class="brewlabel" id="bs2-effort">effort</span>
    <div class="brewsetval">
      <div class="segctl" role="group" aria-labelledby="bs2-effort">
        {#each EFFORTS as e (e)}
          <button type="button" aria-pressed={effort === e} {disabled}
                  onclick={() => effort !== e && onchange({ effort: e })}>{e}</button>
        {/each}
      </div>
      <span class="note">How long the AI thinks before it answers.</span>
    </div>

    <span class="brewlabel">status</span>
    <div class="brewsetval">
      <span class="brewstatus">{status === 'done' ? 'finished' : 'draft'}</span>
      <!-- Changing status re-audits the deck (~2.5s), so the button says so. -->
      <button class="btn" class:waiting={pending === 'status'} type="button" {disabled}
              aria-busy={pending === 'status'}
              onclick={() => onchange({ status: status === 'done' ? 'draft' : 'done' })}
        >{pending === 'status' ? 'Checking the deck…'
          : status === 'done' ? 'Back to a draft' : 'Mark finished'}</button>
      <span class="note">{status === 'done'
        ? 'Every check runs on it now, size and lands included.'
        : 'While it is a draft, the deck page holds back the size and land-count checks.'}</span>
    </div>
  </div>
</section>
