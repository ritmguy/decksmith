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

// Addresses that moved. Build retired into Brew (brew-merge M3, Stage B,
// 2026-11-05), and its `/import` dialog moved with it to the Brew start page.
// A bookmark of either lands on the page that does the job now, with the
// address rewritten in place (no history entry) so the nav lights Brew and a
// reload stays put. Read at load, and again on every navigation and Back.
const MOVED: Record<string, string> = { '/build': '/brew', '/import': '/brew?import' }
function moved() {
  const to = MOVED[location.pathname]
  if (to) history.replaceState(history.state, '', to + location.hash)
}
moved()

export const route = $state({
  path: location.pathname,
  params: new URLSearchParams(location.search),
  /** `#slug` on `/guide` -- the one page whose address points INSIDE it. A
      section link from the help drawer is `navigate('/guide#deck-page')`, and
      the page has to hear the hash change when it is already mounted. */
  hash: location.hash,
})

function sync() {
  moved()
  route.path = location.pathname
  route.params = new URLSearchParams(location.search)
  route.hash = location.hash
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

/** Point the address at a place on the current page without a history entry:
    jumping between guide sections is reading, not travelling, and Back should
    leave the guide rather than unwind every section visited. */
export function setHash(hash: string) {
  history.replaceState(history.state, '', location.pathname + location.search + hash)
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
