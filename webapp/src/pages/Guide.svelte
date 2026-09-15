<!--
  Guide -- every section of `docs/guide/`, on one page, open to anyone.

  No API call: the files are inlined at build time (`lib/guide.ts`), which is
  what lets the sign-in page link here for someone who has no account yet.
  The nav handles the signed-out case; this page never knows the difference.

  One page rather than a page per section, because the reader's question is
  usually a word ("what is salt?") and not a chapter: the search box and the
  glossary's own filter answer that in one place. Sections collapse so a phone
  opens onto a contents list instead of five screens of the first section;
  on a desk they start open, because there is room to read.

  A deep link is `/guide#slug` (a section) or `/guide#slug-heading` (a heading
  inside one), and it opens whatever is closed or filtered away before it
  scrolls -- a link that lands on a collapsed block has not arrived.
-->
<script lang="ts">
  import { tick, untrack } from 'svelte'
  import { route, setHash } from '../lib/router.svelte'
  import { glossary, sections, type Block, type Term } from '../lib/guide'
  import GuideProse from '../components/GuideProse.svelte'
  import State from '../components/State.svelte'

  $effect(() => { document.title = 'guide · Whetstone' })

  // 60rem is where the contents list fits beside a readable column.
  const mq = matchMedia('(min-width: 60rem)')
  let wide = $state(mq.matches)
  $effect(() => {
    const f = () => (wide = mq.matches)
    mq.addEventListener('change', f)
    return () => mq.removeEventListener('change', f)
  })

  const every = glossary ? [...sections, glossary] : sections
  const glossSlug = glossary?.slug ?? ''
  let open = $state<Record<string, boolean>>(
    Object.fromEntries(every.map(s => [s.slug, mq.matches])))
  let tocOpen = $state(false)

  // Words, not a phrase: "salt score" should find the section that says
  // "score" in one sentence and "salt" in another.
  const terms = (s: string) => s.toLowerCase().split(/\s+/).filter(Boolean)

  let q = $state('')
  const words = $derived(terms(q))
  const hits = $derived(words.length
    ? sections.filter(s => words.every(w => s.haystack.includes(w))) : sections)
  const shown = $derived(new Set(hits.map(s => s.slug)))
  // A match hidden inside a closed block is not a match anyone can see.
  $effect(() => { if (words.length) for (const s of hits) open[s.slug] = true })

  let gq = $state('')
  const gwords = $derived(terms(gq))
  const entries = $derived(!glossary ? [] : gwords.length
    ? glossary.terms.filter(t => gwords.every(w => t.haystack.includes(w)))
    : glossary.terms)
  const defn = (t: Term): Block[] => [{ k: 'p', kids: t.kids }]

  // The search box does not filter the glossary (it has its own), but a word
  // the sections never use may be exactly the word the glossary defines --
  // "No section mentions mulligan" with the answer 40 terms down is a dead end.
  const termHits = $derived(!glossary || !words.length ? 0
    : glossary.terms.filter(t => words.every(w => t.haystack.includes(w))).length)
  function toGlossary() {
    gq = q
    go(glossSlug)
  }

  const byId = (id: string) => {
    try { return document.getElementById(id) } catch { return null }
  }

  async function reveal(id: string) {
    let el = byId(id)
    // Filtered away: a glossary term is not rendered at all while the filter
    // excludes it, and a section is `hidden`. Clear both and look again.
    if (!el || el.closest('[hidden]')) {
      q = ''
      gq = ''
      await tick()
      el = byId(id)
    }
    if (!el) return
    const slug = el.closest<HTMLElement>('[data-slug]')?.dataset.slug
    if (slug) open[slug] = true
    if (!wide) tocOpen = false
    await tick()
    el.scrollIntoView({ block: 'start' })
  }

  /** In-page links and the contents list: the address follows, without a
      history entry per section (see `setHash`). */
  function go(id: string) {
    if (route.hash === `#${id}`) reveal(id)
    else setHash(`#${id}`)
  }

  $effect(() => {
    const h = route.hash
    if (h.length < 2) return
    const id = decodeURIComponent(h.slice(1))
    untrack(() => {
      reveal(id)
      // Webfonts land after first paint and push everything down; a deep link
      // that scrolled before they arrived ends up a few lines short.
      document.fonts?.ready.then(() => byId(id)?.scrollIntoView({ block: 'start' }))
    })
  })

  const contentsClick = (e: MouseEvent, id: string) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return
    e.preventDefault()
    go(id)
  }
</script>

<header class="pagehead">
  <h1 class="title plain">Guide</h1>
  <p class="meta">How Whetstone reads a deck, and what the words and numbers on
    each page mean.</p>
</header>

{#if !sections.length && !glossary}
  <State kind="empty" text="The guide has no sections yet." />
{:else}
  <div class="guide">
    <nav class="gtoc" aria-label="Guide contents">
      {#if wide}<p class="eyebrow">Contents</p>{/if}
      <details open={wide || tocOpen}
               ontoggle={e => { if (!wide) tocOpen = (e.currentTarget as HTMLDetailsElement).open }}>
        <summary class="gtocsum" hidden={wide}>Contents<span class="chev"
          aria-hidden="true">▶</span></summary>
        <ol class="gtoclist">
          {#each hits as s (s.slug)}
            <li><a href="/guide#{s.slug}" onclick={e => contentsClick(e, s.slug)}>{s.title}</a></li>
          {/each}
          {#if glossary}
            <li class="gtocgloss"><a href="/guide#{glossary.slug}"
              onclick={e => contentsClick(e, glossSlug)}>{glossary.title}</a></li>
          {/if}
        </ol>
      </details>
    </nav>

    <div class="gmain">
      <div class="gsearch" role="search">
        <input type="search" bind:value={q} placeholder="Search the guide"
               aria-label="Search the guide" autocomplete="off" />
        <p class="gcount" aria-live="polite">{#if words.length}Showing {hits.length}
          of {sections.length} sections{#if termHits}<span class="dot">·</span><button
            class="archbtn" type="button" onclick={toGlossary}>{termHits} in the
            glossary</button>{/if}{/if}</p>
      </div>

      {#if words.length && !hits.length}
        <State kind="empty" text={`No section mentions “${q.trim()}”.`}
               action={{ label: 'Clear the search', onclick: () => (q = '') }} />
      {/if}

      {#each sections as s (s.slug)}
        <section class="gsec" id={s.slug} data-slug={s.slug} hidden={!shown.has(s.slug)}>
          <details bind:open={open[s.slug]}>
            <!-- One heading and phrasing content: all a <summary> may hold. -->
            <summary class="gsum">
              <h2 class="gtitle">{s.title}</h2>
              {#if s.summary}<span class="gsummary">{s.summary}</span>{/if}
              <span class="chev" aria-hidden="true">▶</span>
            </summary>
            <div class="gbody">
              <GuideProse blocks={s.blocks} level={3} onAnchor={go} />
            </div>
          </details>
        </section>
      {/each}

      {#if glossary}
        <!-- Last, and never hidden by the search above: it has its own
             filter, because a glossary is looked up one word at a time. -->
        <section class="gsec gglossary" id={glossary.slug} data-slug={glossary.slug}>
          <details bind:open={open[glossary.slug]}>
            <summary class="gsum">
              <h2 class="gtitle">{glossary.title}</h2>
              {#if glossary.summary}<span class="gsummary">{glossary.summary}</span>{/if}
              <span class="chev" aria-hidden="true">▶</span>
            </summary>
            <div class="gbody">
              {#if glossary.blocks.length}
                <GuideProse blocks={glossary.blocks} level={3} onAnchor={go} />
              {/if}
              <div class="gsearch">
                <input type="search" bind:value={gq} placeholder="Filter the glossary"
                       aria-label="Filter the glossary" autocomplete="off" />
                <p class="gcount" aria-live="polite">{gwords.length
                  ? `Showing ${entries.length} of ${glossary.terms.length} terms`
                  : `${glossary.terms.length} terms`}</p>
              </div>
              {#if entries.length}
                <dl class="gterms">
                  {#each entries as t (t.id)}
                    <div class="gterm" id={t.id}>
                      <dt>{t.term}</dt>
                      <dd><GuideProse blocks={defn(t)} onAnchor={go} /></dd>
                    </div>
                  {/each}
                </dl>
              {:else if gwords.length}
                <p class="note">No term matches “{gq.trim()}”.</p>
              {/if}
            </div>
          </details>
        </section>
      {/if}
    </div>
  </div>
{/if}
