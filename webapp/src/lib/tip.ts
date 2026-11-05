// tip -- the hover/focus note on a cell or a mark (UI revamp Stage 3).
//
// Command Zone's matrix and Sideboard's heat table are dense on purpose: one
// number per cell, the colour doing the comparing. What a cell IS ("Meren of
// Clan Nel Toth: recursion 13, band 2-7, above") is said on the cell itself,
// on hover or keyboard focus, so it never has to be printed 48 times. A native
// `title` waits a second and cannot be styled or reached by keyboard; this is
// one shared element, positioned over the target and kept inside the window.
//
// On a touch screen there is no hover: a tap shows the note, and the next tap
// anywhere else hides it. The text is also the target's `aria-label` source
// for whoever passes it -- the action itself adds nothing a screen reader
// would read twice.
//
// Usage: <td use:tip={'Aurelia: ramp 12, band 10-21, in the band'}>

let el: HTMLDivElement | null = null
let owner: HTMLElement | null = null

function box(): HTMLDivElement {
  if (!el) {
    el = document.createElement('div')
    el.className = 'tip'
    el.setAttribute('role', 'tooltip')
    el.hidden = true
    document.body.appendChild(el)
    addEventListener('scroll', hide, { passive: true, capture: true })
    addEventListener('pointerdown', e => {
      if (owner && !owner.contains(e.target as Node)) hide()
    }, { capture: true })
  }
  return el
}

function show(target: HTMLElement, text: string) {
  const t = box()
  owner = target
  t.textContent = text
  t.hidden = false
  const r = target.getBoundingClientRect()
  const x = Math.min(Math.max(8, r.left + r.width / 2 - t.offsetWidth / 2),
                     innerWidth - t.offsetWidth - 8)
  let y = r.top - t.offsetHeight - 8
  if (y < 8) y = r.bottom + 8
  t.style.left = `${x}px`
  t.style.top = `${y}px`
}

function hide() {
  if (el) el.hidden = true
  owner = null
}

export function tip(node: HTMLElement, text: string) {
  let said = text
  const enter = (e: PointerEvent) => { if (e.pointerType !== 'touch') show(node, said) }
  const tap = (e: PointerEvent) => {
    if (e.pointerType !== 'touch') return
    if (owner === node) hide()
    else show(node, said)
  }
  const focus = () => show(node, said)
  node.addEventListener('pointerenter', enter)
  node.addEventListener('pointerleave', hide)
  node.addEventListener('pointerup', tap)
  node.addEventListener('focusin', focus)
  node.addEventListener('focusout', hide)
  return {
    update(next: string) { said = next; if (owner === node) show(node, said) },
    destroy() {
      if (owner === node) hide()
      node.removeEventListener('pointerenter', enter)
      node.removeEventListener('pointerleave', hide)
      node.removeEventListener('pointerup', tap)
      node.removeEventListener('focusin', focus)
      node.removeEventListener('focusout', hide)
    },
  }
}
