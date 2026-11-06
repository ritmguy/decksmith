// The in-app guide: `docs/guide/*.md`, read at BUILD time and parsed here.
//
// Why build time and not a fetch: the guide has to open for someone who is
// not signed in yet -- the sign-in page links to it -- and every `/api/` route
// sits behind the session gate. A glob with `?raw` inlines the files into the
// bundle with no dependency and no route, so `/guide` needs no API call at all.
//
// The path is relative to THIS file and resolves in both places the UI is
// built: `/repo/webapp/src/lib` -> `/repo/docs/guide` under `build-npm.sh`,
// and `/ui/src/lib` -> `/docs/guide` in the Dockerfile's node stage, which
// copies only `webapp/` into `/ui` and `docs/guide/` beside it for this.
//
// The content is written against a small contract (front matter, a markdown
// subset, `:::example <name>` lines), and it is parsed into TOKENS rather than
// HTML for the reason `Prose.svelte` gives: nothing a file says can become
// markup. The renderer is `GuideProse.svelte`.

const RAW = import.meta.glob('../../../docs/guide/*.md', {
  query: '?raw', import: 'default', eager: true,
}) as Record<string, string>

export type Inline =
  | { t: 'text'; s: string }
  | { t: 'b' | 'i'; kids: Inline[] }
  /** `route` is an app path (`/deck/196`), `anchor` another section or a
   *  heading in one (`#deck-page`), `external` a full http(s) address. */
  | { t: 'a'; href: string; kind: 'route' | 'anchor' | 'external'; kids: Inline[] }

export type Block =
  | { k: 'h2' | 'h3'; id: string; kids: Inline[] }
  | { k: 'p' | 'tip'; kids: Inline[] }
  | { k: 'ul' | 'ol'; items: Inline[][] }
  | { k: 'example'; name: string }

export type Section = {
  slug: string
  order: number
  title: string
  summary: string
  /** Route patterns; `*` is one path segment. Empty for no page. */
  pages: string[]
  blocks: Block[]
  /** Lowercased title + summary + body, for the guide's search box. */
  haystack: string
}

export type Term = { term: string; id: string; kids: Inline[]; haystack: string }

export type Glossary = Section & { terms: Term[] }

/** The example names the content may use. An unknown one renders nothing. */
export const EXAMPLES = ['strip', 'tiles', 'finding', 'bands', 'curve'] as const

// ------------------------------------------------------------------ inline

const kebab = (s: string) =>
  s.toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')

export const plain = (kids: Inline[]): string =>
  kids.map(k => (k.t === 'text' ? k.s : plain(k.kids))).join('')

function anchor(text: string, href: string): Inline[] {
  const kids = inline(text)
  if (href.startsWith('#') && href.length > 1) return [{ t: 'a', href, kind: 'anchor', kids }]
  // `//host` is protocol-relative -- an external address wearing a path's clothes.
  if (href.startsWith('/') && !href.startsWith('//')) return [{ t: 'a', href, kind: 'route', kids }]
  if (/^https?:\/\//i.test(href)) return [{ t: 'a', href, kind: 'external', kids }]
  // Anything else (`javascript:`, a bare word) keeps its words and loses the link.
  return kids
}

/** A scanner, not a regex split, so bold can hold a link and a link can hold
 *  bold -- the two nestings a hand-written guide actually produces. */
export function inline(src: string): Inline[] {
  const out: Inline[] = []
  let buf = ''
  const text = () => { if (buf) { out.push({ t: 'text', s: buf }); buf = '' } }
  let i = 0
  while (i < src.length) {
    if (src[i] === '[') {
      const m = /^\[([^\]]+)\]\(([^)\s]+)\)/.exec(src.slice(i))
      if (m) { text(); out.push(...anchor(m[1], m[2])); i += m[0].length; continue }
    } else if (src.startsWith('**', i)) {
      const end = src.indexOf('**', i + 2)
      if (end > i + 2) {
        text(); out.push({ t: 'b', kids: inline(src.slice(i + 2, end)) }); i = end + 2; continue
      }
    } else if (src[i] === '*' && src[i + 1] && !/\s/.test(src[i + 1])) {
      const end = src.indexOf('*', i + 1)
      if (end > i + 1) {
        text(); out.push({ t: 'i', kids: inline(src.slice(i + 1, end)) }); i = end + 1; continue
      }
    }
    buf += src[i++]
  }
  text()
  return out
}

// ------------------------------------------------------------------ blocks

/** Line-based. A wrapped line continues whatever it follows -- a paragraph, a
 *  tip or the last list item -- because hand-wrapped markdown is the norm. */
export function parseBlocks(body: string, slug: string): Block[] {
  const out: Block[] = []
  const ids = new Set<string>()
  type Open = { k: 'p' | 'tip'; lines: string[] } | { k: 'ul' | 'ol'; items: string[] }
  let cur = null as Open | null
  const flush = () => {
    const c = cur
    if (!c) return
    if ('items' in c) out.push({ k: c.k, items: c.items.map(inline) })
    else out.push({ k: c.k, kids: inline(c.lines.join(' ')) })
    cur = null
  }

  for (const raw of body.split('\n')) {
    const line = raw.trim()
    if (!line) { flush(); continue }

    const ex = /^:::\s*example\s+([\w-]+)\s*$/.exec(line)
    if (ex) { flush(); out.push({ k: 'example', name: ex[1] }); continue }

    const head = /^(#{1,6})\s+(.+?)\s*#*$/.exec(line)
    if (head) {
      flush()
      const kids = inline(head[2])
      let id = `${slug}-${kebab(plain(kids)) || 'part'}`
      for (let n = 2; ids.has(id); n++) id = `${slug}-${kebab(plain(kids))}-${n}`
      ids.add(id)
      out.push({ k: head[1].length <= 2 ? 'h2' : 'h3', id, kids })
      continue
    }

    const quote = /^>\s?(.*)$/.exec(line)
    if (quote) {
      if (cur?.k === 'tip') cur.lines.push(quote[1])
      else { flush(); cur = { k: 'tip', lines: [quote[1]] } }
      continue
    }

    const bullet = /^[-*]\s+(.*)$/.exec(line)
    const numbered = /^\d+[.)]\s+(.*)$/.exec(line)
    const item = bullet ?? numbered
    if (item) {
      const k = bullet ? 'ul' : 'ol'
      if (cur?.k === k) cur.items.push(item[1])
      else { flush(); cur = { k, items: [item[1]] } }
      continue
    }

    const c = cur
    if (!c) cur = { k: 'p', lines: [line] }
    else if ('items' in c) c.items[c.items.length - 1] += ' ' + line
    else c.lines.push(line)
  }
  flush()
  return out
}

function blockText(b: Block): string {
  if ('items' in b) return b.items.map(plain).join(' ')
  if ('kids' in b) return plain(b.kids)
  return ''
}

// ------------------------------------------------------------- front matter

function front(src: string): { meta: Record<string, string>; body: string } {
  const s = src.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n')
  const m = /^---\n([\s\S]*?)\n---[ \t]*(?:\n|$)/.exec(s)
  if (!m) return { meta: {}, body: s }
  const meta: Record<string, string> = {}
  for (const line of m[1].split('\n')) {
    const kv = /^([A-Za-z_]+)\s*:\s*(.*)$/.exec(line)
    if (kv) meta[kv[1].toLowerCase()] = kv[2].trim().replace(/^(["'])(.*)\1$/, '$2')
  }
  return { meta, body: s.slice(m[0].length) }
}

function section(path: string, src: string): Section {
  const file = path.split('/').pop() ?? path
  const nm = /^(\d+)-(.+)\.md$/.exec(file)
  const slug = kebab(nm ? nm[2] : file.replace(/\.md$/, ''))
  const { meta, body } = front(src)
  const blocks = parseBlocks(body, slug)
  const title = meta.title || slug.replace(/-/g, ' ')
  const summary = meta.summary ?? ''
  return {
    slug,
    order: nm ? Number(nm[1]) : Number.MAX_SAFE_INTEGER,
    title,
    summary,
    pages: (meta.pages ?? '').split(/\s+/).filter(Boolean),
    blocks,
    haystack: [title, summary, ...blocks.map(blockText)].join('\n').toLowerCase(),
  }
}

/** `- **Term** — definition` bullets become terms; anything else in the file
 *  (an intro line, a stray bullet) stays as ordinary blocks above them. */
function glossaryOf(s: Section): Glossary {
  const terms: Term[] = []
  const rest: Block[] = []
  for (const b of s.blocks) {
    if (b.k !== 'ul') { rest.push(b); continue }
    const left: Inline[][] = []
    for (const it of b.items) {
      const [lead, ...tail] = it
      if (lead?.t !== 'b') { left.push(it); continue }
      const first = tail[0]
      if (first?.t === 'text') {
        const s2 = first.s.replace(/^\s*[—–:-]+\s*/, '')
        tail[0] = { t: 'text', s: s2 }
        if (!s2) tail.shift()
      }
      const term = plain(lead.kids).trim()
      terms.push({ term, id: `${s.slug}-${kebab(term)}`, kids: tail,
                   haystack: `${term}\n${plain(tail)}`.toLowerCase() })
    }
    if (left.length) rest.push({ k: 'ul', items: left })
  }
  return { ...s, blocks: rest, terms }
}

const ALL = Object.entries(RAW).map(([p, src]) => section(p, src))
  .sort((a, b) => a.order - b.order || a.slug.localeCompare(b.slug))

const G = ALL.find(s => s.slug === 'glossary')

/** Every section except the glossary, in file order. */
export const sections: Section[] = ALL.filter(s => s !== G)
export const glossary: Glossary | null = G ? glossaryOf(G) : null

// Every heading id a drawer-visible section carries, mapped to its section.
// These are the ids `/guide` renders, so a help target and a `/guide#...` deep
// link are one string. `tests/test_help_links.py` recomputes them in Python
// with a port of `kebab` above, to fail a reworded heading before a link does.
const HEADS = new Map<string, { s: Section; title: string }>()
for (const s of sections) {
  for (const b of s.blocks) {
    if (b.k === 'h2' || b.k === 'h3') HEADS.set(b.id, { s, title: plain(b.kids) })
  }
}

/** The section a help target lives in: a section slug is its own section, a
 *  heading id is the section it sits under. `null` for anything else --
 *  including glossary terms, which the drawer never shows. */
export const sectionOf = (id: string): Section | null =>
  sections.find(s => s.slug === id) ?? HEADS.get(id)?.s ?? null

/** What a help target is called on screen: the heading's words, or the
 *  section's title. A `HelpLink`'s accessible name ends with this, so three
 *  "how to read this" links on one page are three different names. */
export const titleOf = (id: string): string =>
  sections.find(s => s.slug === id)?.title ?? HEADS.get(id)?.title ?? ''

/** Set by a guide example around the real components it draws, so a
 *  `HelpLink` inside one of them stays out of it: the example IS the reading,
 *  and a link there would open help over the help it sits in. */
export const IN_EXAMPLE = 'whetstone:guide-example'

/** Which sections the deck page's `?` puts first, per tab (first-look H1).
 *
 *  `/deck/*` matches six sections and the drawer opened the first of them,
 *  "Reading your deck page", whichever tab the reader was on -- a player on
 *  Upgrades asking what "impact" means got the stat strip. The route cannot
 *  tell the tabs apart (they are `$state`, not paths), so the page says which.
 *  Keys are `Deck.svelte`'s tab values; every slug is checked by the test. */
export const DECK_TAB_SECTIONS: Record<string, string[]> = {
  cards: ['reading-a-deck', 'editing-a-deck'],
  findings: ['findings'],
  upgrades: ['upgrades'],
  ask: ['ask'],
}

/** What the drawer shows when no section is about the page you are on. */
export const welcome: Section | null =
  sections.find(s => s.slug === 'welcome') ?? sections[0] ?? null

/** `*` matches exactly one non-empty segment; everything else is literal. */
export function matchesPage(pattern: string, path: string): boolean {
  const trim = (s: string) => (s.length > 1 ? s.replace(/\/+$/, '') : s)
  const a = trim(pattern).split('/')
  const b = trim(path).split('/')
  return a.length === b.length && a.every((seg, i) => (seg === '*' ? b[i] !== '' : seg === b[i]))
}

/** The sections about a route, narrowest first, file order within a tie.
 *
 *  Narrowest = fewest patterns. File order alone once opened "Adding a deck"
 *  on Build's page, because 02 listed `/ /build /import` and outranked 08,
 *  which listed `/build` alone -- so the page's own section was third in the
 *  drawer and closed. Build is gone (brew-merge M3), and the rule now orders
 *  the deck page: 15 lists `/compare /deck/*`, so it comes after 03-07 and
 *  09, which list `/deck/*` alone. A section written for one page is about
 *  that page; one written for several is about something those pages share. */
export const sectionsFor = (path: string): Section[] =>
  sections.filter(s => s.pages.some(p => matchesPage(p, path)))
    .map((s, i) => ({ s, i }))
    .sort((a, b) => a.s.pages.length - b.s.pages.length || a.i - b.i)
    .map(({ s }) => s)

if (import.meta.env.DEV) {
  for (const s of ALL) {
    for (const b of s.blocks) {
      if (b.k === 'example' && !(EXAMPLES as readonly string[]).includes(b.name))
        console.warn(`guide: ${s.slug} asks for an unknown example "${b.name}"`)
    }
  }
}
