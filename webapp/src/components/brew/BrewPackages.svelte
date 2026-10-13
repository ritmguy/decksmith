<!--
  BrewPackages -- the draft as a decklist annotated by a careful player.

  Grouped by PACKAGE, not by card type, because packages are what a brew
  edits: cards sit together by what they do for the thesis, and each one
  records why it is in. That is what makes reopening a batch safe -- "swapping
  X out removes the only enabler for package Y" is only visible when X is
  shown beside the package it holds up.

  The pencil (D11). A batch goes into the draft the moment the engine has
  checked it, marked ✎. The person STRIKES what they do not want, and their
  next message keeps the rest. So the rows of an open batch carry four states,
  and each one's button says what pressing it will do:

    ✎ pencil   proposed add, in the deck       -> "strike" takes it out
    ✎ struck   proposed add, struck            -> "put back"
    − out      proposed removal, out of deck   -> "keep it" restores it
      kept     proposed removal, struck        -> "take out" lets it go

  A struck add and a removal are not in the deck, so the server's packages do
  not carry them; they are drawn from the batches as struck-through ghosts in
  the package they belonged to, so undoing one is a tap in the place it was.

  Why a card is in shows on hover with a pointer. A tap on the name opens the
  card viewer over that package's rows, with the why inside it (D35) -- hover
  does not exist on the phone this is read on at a table, and brew 218's
  suggested cards could not be read anywhere in the app. Ghost rows open too:
  a struck add is the card the person is deciding whether to put back.
-->
<script lang="ts">
  import Mana from '../Mana.svelte'
  import CardModal from '../CardModal.svelte'
  import { KIND, isOpen, isStruck, wildcardParts, type Mark, type Row } from '../../lib/brew'
  import type { BrewBatch, BrewPackage, PackageKind, Wildcards } from '../../lib/types'

  type Group = { name: string; kind: PackageKind | null; n: number; rows: Row[] }

  let { packages, batches, wildcards, price, disabled, pending = '', onstrike }: {
    packages: BrewPackage[]
    batches: BrewBatch[]
    wildcards: Wildcards | null
    price: number | null
    disabled: boolean
    /** The draft edit in flight; `strike:<row key>` is one of these rows. */
    pending?: string
    onstrike: (row: Row) => void
  } = $props()

  // A removal the batch did not file under a package still has to be drawn
  // somewhere it can be undone.
  const OUT = 'Taken out'
  const k = (c: { oracle_id: string; zone: string }) => `${c.oracle_id}|${c.zone}`

  const groups = $derived.by(() => {
    const open = batches.filter(isOpen)
    // A removal the person struck: the card stayed, and its button undoes that.
    const kept = new Map<string, number>()
    for (const b of open) for (const r of b.remove) if (isStruck(b, r)) kept.set(k(r), b.id)

    const out = new Map<string, Group>()
    for (const p of packages) {
      out.set(p.name, {
        name: p.name, kind: p.kind, n: p.n,
        rows: p.cards.map(c => {
          const pencil = c.pencilled && c.batch_id !== null
          const kb = kept.get(k(c))
          const mark: Mark = pencil ? 'pencil' : kb !== undefined ? 'kept' : 'plain'
          return { key: `${k(c)}|${c.batch_id}`, oracle_id: c.oracle_id, name: c.name,
                   mana_cost: c.mana_cost, qty: c.qty, zone: c.zone, why: c.why, mark,
                   batch: pencil ? c.batch_id : kb ?? null, wincon: c.wincon }
        }),
      })
    }
    const ghost = (pkg: string, kind: PackageKind | null, row: Row) => {
      if (!out.has(pkg)) out.set(pkg, { name: pkg, kind, n: 0, rows: [] })
      out.get(pkg)!.rows.push(row)
    }
    for (const b of open) {
      for (const a of b.add) {
        if (!isStruck(b, a)) continue
        ghost(a.package ?? OUT, a.kind ?? null,
              { key: `s|${k(a)}|${b.id}`, oracle_id: a.oracle_id, name: a.name, mana_cost: null,
                qty: a.qty, zone: a.zone, why: a.why, mark: 'struck', batch: b.id })
      }
      for (const r of b.remove) {
        if (isStruck(b, r)) continue
        ghost(r.package ?? OUT, r.kind ?? null,
              { key: `o|${k(r)}|${b.id}`, oracle_id: r.oracle_id, name: r.name, mana_cost: null,
                qty: r.qty, zone: r.zone, why: r.why, mark: 'out', batch: b.id })
      }
    }
    return [...out.values()]
  })

  const ACT: Record<Mark, string> = {
    plain: '', pencil: 'strike', struck: 'put back', out: 'keep it', kept: 'take out',
  }
  const SAYS: Record<Mark, string> = {
    plain: '', pencil: 'pencilled in', struck: 'struck', out: 'taken out', kept: 'kept',
  }

  // The card viewer, over one package's rows in the order they are drawn.
  let viewing = $state<{ rows: Row[]; i: number; from: HTMLElement | null } | null>(null)
  function openCard(g: Group, r: Row, e: MouseEvent) {
    viewing = { rows: g.rows, i: g.rows.findIndex(x => x.key === r.key),
                from: e.currentTarget as HTMLElement }
  }
  function closeCard() {
    const from = viewing?.from
    viewing = null
    from?.focus?.()
  }
  const whyOf = (rows: Row[]) => (oid: string) => rows.find(r => r.oracle_id === oid)?.why ?? null

  const wc = $derived(wildcards ? wildcardParts(wildcards) : [])
</script>

<section class="brewsec" id="brew-packages" aria-labelledby="bp-head">
  <div class="brewhead"><h3 id="bp-head">Packages</h3><span class="line"></span></div>
  {#if !groups.length}
    <p class="brewunset brewempty">No cards yet. The AI pencils them in as you
      talk, and you strike what you don't want.</p>
  {/if}
  {#each groups as g (g.name)}
    <div class="brewpkg">
      <div class="brewpkhead">
        <h4>{g.name}</h4>
        {#if g.kind}<span class="brewkind">{KIND[g.kind]}</span>{/if}
        <span class="line"></span>
        <span class="n">{g.n}</span>
      </div>
      <ul class="brewcards">
        {#each g.rows as r (r.key)}
          <li class="brewcard {r.mark}">
            <span class="qty">{r.qty}</span>
            {#if r.mark === 'pencil' || r.mark === 'struck'}
              <span class="brewpen" role="img" title={SAYS[r.mark]} aria-label={SAYS[r.mark]}>✎</span>
            {:else if r.mark === 'out'}
              <span class="brewpen out" role="img" title={SAYS[r.mark]} aria-label={SAYS[r.mark]}>−</span>
            {/if}
            <button class="brewcname" type="button" aria-haspopup="dialog"
                    onclick={e => openCard(g, r, e)}>{r.name}</button>
            {#if r.mana_cost}<span class="brewcost"><Mana cost={r.mana_cost} /></span>{/if}
            {#if r.zone === 'side'}<span class="tag">side</span>{/if}
            <!-- The thesis's count, on every card it counts and on no other,
                 whatever the package's kind: Psychic Frog under card flow
                 still wins games, and a "win condition" package can hold an
                 engine (brew 216's Theorist; screenshot-caught). -->
            {#if r.wincon}<span class="tag">win con</span>{/if}
            {#if r.mark === 'kept'}<span class="brewkept">kept</span>{/if}
            {#if r.batch !== null}
              {@const waiting = pending === `strike:${r.key}`}
              <!-- Every strike re-audits the deck (fast when warm, seconds on
                   a cold cache): the button pressed says it is working, and
                   every other one waits with it. -->
              <button class="btn brewstrike" class:waiting type="button" {disabled}
                      aria-busy={waiting} onclick={() => onstrike(r)}
                >{waiting ? 'checking…' : ACT[r.mark]}</button>
            {/if}
            <!-- The hover note, for a pointer; a tap opens the viewer. -->
            {#if r.why}<span class="brewwhy" aria-hidden="true">{r.why}</span>{/if}
          </li>
        {/each}
      </ul>
    </div>
  {/each}

  {#if viewing}
    <CardModal cards={viewing.rows} index={viewing.i} group="card" why={whyOf(viewing.rows)}
               onIndex={i => viewing && (viewing = { ...viewing, i })}
               onClose={closeCard} />
  {/if}

  {#if wc.length || (wildcards && wildcards.unknown) || price !== null}
    <!-- The bill, under the list it pays for: wildcards on Arena (D16, no
         ceiling yet), dollars on paper. -->
    <p class="brewbill">
      {#if wildcards}
        <span class="brewlabel">wildcards</span>
        {#each wc as p (p.letter)}<span class="brewwc" title={p.word}
          aria-label={`${p.n} ${p.word}`}>{p.n}{p.letter}</span>{/each}
        {#if !wc.length}<span class="brewwc">none</span>{/if}
        {#if wildcards.unknown}<span class="brewwcnote">· {wildcards.unknown} with no Arena rarity on file</span>{/if}
      {:else if price !== null}
        <span class="brewlabel">paper price</span>
        <span class="brewwc">${Math.round(price).toLocaleString()}</span>
      {/if}
    </p>
  {/if}
</section>
