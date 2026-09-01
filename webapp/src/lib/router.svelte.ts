// A hand-rolled router: six routes do not need a dependency, and keeping the
// history plumbing in 30 lines means the ?user= convention stays explicit.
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

/** The ?user= convention: carried on every internal link, exactly as before. */
export function withUser(path: string): string {
  const user = route.params.get('user')
  if (!user) return path
  return path + (path.includes('?') ? '&' : '?') + 'user=' + encodeURIComponent(user)
}
