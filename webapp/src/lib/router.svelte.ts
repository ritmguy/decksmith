// A hand-rolled router: a dozen routes do not need a dependency, and the
// history plumbing fits in 40 lines.
//
// Identity is NOT in the address. It used to be: `?user=<name>` rode on every
// link, and the server read it as "whose decks". Since the 2026-09-15 accounts
// (plan multi-user D10) the owner of every read and write is whoever the
// session cookie says, and the browser never sees that token -- so nothing
// here carries a user, and nothing may start to.
//
// A bookmark from before then still says `?user=chris`. It is dropped from the
// address once, here, before the first render: ignored is not enough, because
// `setParams` copies whatever is in `location.search` forward and would carry a
// dead parameter onto every Sideboard filter change.
{
  const p = new URLSearchParams(location.search)
  if (p.has('user')) {
    p.delete('user')
    history.replaceState(history.state, '', location.pathname + (p.size ? '?' + p : '') + location.hash)
  }
}

export const route = $state({
  path: location.pathname,
  params: new URLSearchParams(location.search),
})

function sync() {
  route.path = location.pathname
  route.params = new URLSearchParams(location.search)
}

export function navigate(to: string) {
  history.pushState({}, '', to)
  sync()
  window.scrollTo(0, 0)
}

/** Update query params on the current path without a history entry per keystroke. */
export function setParams(patch: Record<string, string | null>, push = false) {
  const p = new URLSearchParams(location.search)
  for (const [k, v] of Object.entries(patch)) {
    if (v === null || v === '') p.delete(k)
    else p.set(k, v)
  }
  const url = location.pathname + (p.size ? '?' + p : '')
  push ? history.pushState({}, '', url) : history.replaceState({}, '', url)
  sync()
}

window.addEventListener('popstate', sync)

/** Intercept plain left-clicks on internal <a> links so the SPA routes them. */
export function link(node: HTMLAnchorElement) {
  node.addEventListener('click', (e: MouseEvent) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return
    const href = node.getAttribute('href')
    if (!href || href.startsWith('http')) return
    e.preventDefault()
    navigate(href)
  })
}
