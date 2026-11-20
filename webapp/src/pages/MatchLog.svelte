<!--
  MatchLog -- your MTGA games, and each one turn by turn (plans/game-memory.md
  B2). A page of its own since D3 (Chris, 2026-11-16): Sideboard's Historic
  tab already held six sections, and the games and their reviews would have
  doubled it. Before that, Chris on 2026-10-16: "I'm not sold on this being a
  new page that needs to surface" -- true while the log's only job was the
  field; a game record is something to sit and read.

  The upload moved here from Sideboard's "Your field" (BrewMtga, unchanged in
  what it does). Sideboard keeps the table of who you faced, because that is
  field data, and links here. The nav shows "Match log" only once a log has
  come in (D3): the pod members who don't play Arena never see it.

  `?deck=<id>` keeps one deck's games (the deck page's "turn by turn" link);
  `?game=<match>:<n>` opens one game. Both are in the address so Back works
  and a game can be linked to.

  What a turn says is the RECORD, never a judgement: "could have cast" means
  sorcery speed, payable, and the lands still up as you passed (arenagame's
  three corrections); "held" is an instant or flash card kept in hand with
  the mana for it, which is usually a choice. The review that says whether a
  line was right is B3, on a press (GameReview, above the turns).

  B2b (D16, Chris 2026-11-17): "How you're playing" (MatchStats) now opens the
  page, and the upload is its one row under the title with no section head:
  you add a log once a day and read the record every time. `?deck=` picks
  the deck it shows: a deck id (the deck page's link), `name:<MTGA name>` for
  a deck that isn't in Decks, or `all`; with none, the deck played last
  (D18). The games list follows that deck, and a count's "show these games"
  narrows it further (D19).

  B4 (D30-D36, Chris 2026-11-18): "Notes" sits under "How you're playing".
  A note is a sentence the AI proposed from a review plus the engine's count
  of it (MatchNotes). Notes are made automatically when a review finishes
  (D31); an older review gets a button. A second AI checks each before it
  counts (D33). The section shows only when there are notes or an AI to make
  them: with the AI off, nothing that makes one is drawn.

  plans/match-log-layout.md L1 (Chris, 2026-11-20: "A on phone, B on
  laptop"): the sections were stacked, 4,499px on a desk and 7,389px on a
  phone. Now the layout follows the width (56rem). On a laptop (B) the games
  are a sticky column beside the rest, and a game opens beside the list, so
  the next is one press away. On a phone (A) each section is a card that opens
  whole in a sheet (Sheet), and the Opponents card opens the MTGA dialog's
  Opponents tab, the one list (plans/opponents.md D12). Back from a game
  opened in a sheet lands in that sheet. The deck buttons sit above it all,
  since they pick the notes and the games as well as the record.
-->
<script lang="ts">
  import { untrack } from 'svelte'
  import type { Snippet } from 'svelte'
  import { get, post } from '../lib/api'
  import { link, route, setParams } from '../lib/router.svelte'
  import { day } from '../lib/util'
  import BrewMtga from '../components/brew/BrewMtga.svelte'
  import CardModal from '../components/CardModal.svelte'
  import GameReview from '../components/GameReview.svelte'
  import HelpLink from '../components/HelpLink.svelte'
  import Info from '../components/Info.svelte'
  import MatchNotes from '../components/MatchNotes.svelte'
  import MatchStats from '../components/MatchStats.svelte'
  import Opponents from '../components/Opponents.svelte'
  import Sheet from '../components/Sheet.svelte'
  import State from '../components/State.svelte'
  import type { ArenaCard, ArenaEvent, ArenaGame, ArenaGameHead, ArenaGames, ArenaNote, ArenaNotes,
                ArenaNotesMade, ArenaStats, ArenaTurn, BrewCardRef } from '../lib/types'

  const deckParam = $derived(route.params.get('deck'))
  const opened = $derived(route.params.get('game'))

  // The layout follows the width (plans/match-log-layout.md L1, Chris
  // 2026-11-20: "A on phone, B on laptop"). The page had grown to 4,499px on
  // a desk and 7,389px on a phone, the right third of a desk empty beside
  // every chart. On a laptop the games are a column beside everything else,
  // and a game opens beside the list (B: 1,881px). On a phone each section is
  // a card that opens whole in a sheet (A: 1,738px).
  const NARROW = '(max-width: 56rem)'
  let narrow = $state(typeof matchMedia !== 'undefined' && matchMedia(NARROW).matches)
  const layout = $derived<'a' | 'b'>(narrow ? 'a' : 'b')
  type SheetKey = 'how' | 'notes' | 'games'
  let sheet = $state<SheetKey | null>(null)
  /** The sheet a game was opened from (A): it opens again on the way back. */
  let returnTo = $state<SheetKey | null>(null)
  let gamesAll = $state(false)
  let mtga = $state<ReturnType<typeof BrewMtga> | undefined>()
  // A laptop has no sheets: one left open when the window widens closes.
  $effect(() => { if (!narrow) { sheet = null; returnTo = null } })
  $effect(() => {
    const m = matchMedia(NARROW)
    const f = () => (narrow = m.matches)
    m.addEventListener('change', f)
    return () => m.removeEventListener('change', f)
  })

  // Every game and the stats, read together: the page filters the list by
  // deck itself, so switching decks costs no request.
  let data = $state<ArenaGames | null>(null)
  let stats = $state<ArenaStats | null>(null)
  let failed = $state(false)
  async function load() {
    failed = false
    try {
      const [g, s] = await Promise.all([get('/api/arena/games'), get('/api/arena/stats')])
      data = g; stats = s
    } catch { failed = true }
  }
  load()

  /** `?deck=` as a stats key: digits are a deck here, `all` is every deck. */
  const selected = $derived(
    !deckParam ? (stats?.pick ?? '*') : deckParam === 'all' ? '*'
      : /^\d+$/.test(deckParam) ? `deck:${deckParam}` : deckParam)
  const pick = (key: string) => {
    shown = null
    gamesAll = false
    setParams({ deck: key === '*' ? 'all' : key.startsWith('deck:') ? key.slice(5) : key })
  }
  const label = $derived(selected === '*' ? null
    : stats?.decks.find(d => d.key === selected)?.label ?? null)
  // The deck buttons, as MatchStats draws them: a deck from `min_deck_matches`.
  const deckButtons = $derived(!stats ? [] : [
    ...stats.decks.filter(d => d.matches >= stats!.min_deck_matches || d.key === selected),
    ...(stats.all ? [stats.all] : []),
  ])
  const shownKey = $derived(((selected === '*' ? stats?.all : stats?.decks.find(x => x.key === selected))
    ?? stats?.all)?.key ?? '')

  // "Show these games" (D19): the games behind a count, until another deck is
  // picked or "show all" is pressed.
  let shown = $state<{ games: string[]; text: string } | null>(null)
  const listed = $derived((data?.games ?? []).filter(g =>
    (selected === '*' || g.group === selected) &&
    (!shown || shown.games.includes(`${g.match_id}:${g.n}`))))

  // Notes (B4): every note, read once; the page keeps the picked deck's, as it
  // does the games.
  let notes = $state<ArenaNote[]>([])
  let notesLlm = $state(false)
  let notesFailed = $state(false)
  async function loadNotes() {
    try {
      const r: ArenaNotes = await get('/api/arena/notes')
      notes = r.notes; notesLlm = r.llm; notesFailed = false
    } catch { notesFailed = true }
  }
  loadNotes()
  const deckNotes = $derived(selected === '*' ? notes : notes.filter(n => n.deck === selected))
  const LIVE = ['held up', 'finding', 'hunch', 'waiting', 'broken']
  const liveNotes = $derived(deckNotes.filter(n => LIVE.includes(n.standing)))
  // Bumped when the upload row names or tidies something, so Opponents reads again.
  let oppTick = $state(0)
  let noteBusy = $state<number | null>(null)
  let noteErr = $state('')
  async function noteAct(id: number, act: 'dismiss' | 'check') {
    noteBusy = id; noteErr = ''
    try { await post(`/api/arena/note/${id}/${act}`); await loadNotes() }
    catch (e: any) { noteErr = String(e?.message ?? e) }
    finally { noteBusy = null }
  }

  // Notes from the review on screen: made when a review finishes (D31), or on
  // a press for a review kept before notes existed. `tried` remembers a
  // review the AI found nothing countable in, so its button doesn't return.
  let making = $state<string | null>(null)
  let makeErr = $state<{ key: string; text: string } | null>(null)
  let tried = $state<string[]>([])
  async function makeNotes(key: string) {
    making = key; makeErr = null
    const at = key.lastIndexOf(':')
    try {
      const r: ArenaNotesMade = await post(
        `/api/arena/game/${encodeURIComponent(key.slice(0, at))}/${encodeURIComponent(key.slice(at + 1))}/notes`)
      await loadNotes()
      tried = [...tried, key]
      if (r.errors.length)
        makeErr = { key, text: "A note's check didn't finish. It's under “Set aside” in Notes, where you can ask again." }
    } catch (e: any) {
      makeErr = { key, text: String(e?.message ?? e) }
    } finally {
      if (making === key) making = null
    }
  }
  const fromReview = (r: ArenaGame) => !r.review ? [] : notes.filter(n =>
    n.from?.match_id === r.match_id && n.from?.n === r.n && n.at >= r.review!.at)

  let rec = $state<ArenaGame | null>(null)
  let recFailed = $state('')
  function readGame(key: string, keep = false) {
    if (!keep) { rec = null; recFailed = '' }
    const at = key.lastIndexOf(':')
    const mid = key.slice(0, at), n = key.slice(at + 1)
    get(`/api/arena/game/${encodeURIComponent(mid)}/${encodeURIComponent(n)}`)
      .then((r: ArenaGame) => { if (opened === key) rec = r })
      .catch((e: any) => { if (opened === key) recFailed = String(e?.message ?? e) })
  }
  $effect(() => {
    const key = opened
    rec = null
    recFailed = ''
    if (key) readGame(key)
    // Back from a game opened in a sheet (A) lands in that sheet again.
    else if (untrack(() => returnTo)) { sheet = untrack(() => returnTo); returnTo = null }
  })

  const openKey = (key: string) => {
    if (sheet) { returnTo = sheet; sheet = null }
    setParams({ game: key }, true)
    window.scrollTo(0, 0)
  }
  const open = (g: ArenaGameHead) => openKey(`${g.match_id}:${g.n}`)
  const back = () => setParams({ game: null }, true)

  /** "Show these games" (D19): the games list, narrowed, wherever the layout keeps it. */
  function showGames(games: string[], text: string) {
    shown = { games, text }
    if (layout === 'a') { sheet = 'games'; return }
    requestAnimationFrame(() => document.getElementById('ml-games')?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
  }
  /** The teal button, when there's nothing to name: the Opponents list. */
  function goOpp() {
    document.getElementById('ml-opp')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  /** A point in a chart: its game, if it has a record; otherwise its row. */
  let flash = $state('')
  function openPoint(key: string) {
    const g = data?.games.find(x => `${x.match_id}:${x.n}` === key)
    if (g?.recorded) return openKey(key)
    shown = null
    gamesAll = true
    flash = key
    if (layout === 'a') sheet = 'games'
    setTimeout(() => document.getElementById(`ml-row-${key}`)
      ?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 60)
    setTimeout(() => { if (flash === key) flash = '' }, 1600)
  }

  /** A turn named in the review (D12): scrolled to, and lit for a moment. */
  let litTurn = $state<number | null>(null)
  function goTurn(n: number) {
    const el = document.getElementById(`ml-t-${n}`)
    if (!el) return
    el.scrollIntoView({ behavior: 'smooth', block: 'center' })
    litTurn = n
    setTimeout(() => { if (litTurn === n) litTurn = null }, 1600)
  }

  /** Every card the record names, so the review's mentions of them open the
   *  card (Prose links exact names only, `cardrefs.ts`). */
  const recCards = $derived.by((): BrewCardRef[] => {
    if (!rec) return []
    const seen = new Map<string, BrewCardRef>()
    const add = (c: ArenaCard | null) => { if (c?.oracle_id && !seen.has(c.oracle_id)) seen.set(c.oracle_id, { oracle_id: c.oracle_id, name: c.name }) }
    rec.opening?.forEach(add)
    for (const t of rec.turn_rows) { t.hand?.forEach(add); t.events.forEach(e => add(e.card)) }
    return [...seen.values()]
  })
  function viewId(oracle_id: string) {
    const c = recCards.find(x => x.oracle_id === oracle_id)
    if (!c) return
    opener = document.activeElement as HTMLElement | null
    viewing = { cards: [{ oracle_id: c.oracle_id, name: c.name, mana_cost: null }], i: 0 }
  }

  // The ⓘ under each head, by the head's id.
  let whys = $state<Record<string, boolean>>({ how: false, notes: false, opp: false, game: false, games: false })

  // ---- words
  const result = (g: ArenaGameHead) => g.won === null ? 'unknown' : g.won ? 'won' : 'lost'
  const seat = (g: ArenaGameHead) => g.on_play === null ? '' : g.on_play ? 'on the play' : 'on the draw'
  const quit = (g: ArenaGameHead) =>
    g.conceded === 'you' ? 'you conceded' : g.conceded === 'them' ? 'they conceded' : ''
  const turnsOf = (n: number | null) => (n ? `${n} ${n === 1 ? 'turn' : 'turns'}` : '')
  const facing = (g: ArenaGameHead) => g.opponent ?? 'a deck not named yet'
  const yours = (g: ArenaGameHead) => g.deck?.name ?? g.deck_name ?? 'your deck'

  /** One card per name with a count: four Swamps read "Swamp ×4". */
  function grouped(cards: ArenaCard[]): { card: ArenaCard; n: number }[] {
    const out: { card: ArenaCard; n: number }[] = []
    for (const c of cards) {
      const had = out.find(o => o.card.name === c.name)
      if (had) had.n++
      else out.push({ card: c, n: 1 })
    }
    return out
  }

  // What each kind of event says. ACTS follow "You" / "They" ("cast X");
  // the others have the CARD as their subject and are sentences of their own
  // ("Their Ugin's Labyrinth was destroyed."): after "You" they read as
  // "You Leyline of the Void went to the battlefield" (screenshot, 11/16).
  const ACT: Record<string, string> = {
    draw: 'drew', land: 'played', cast: 'cast', discard: 'discarded', took: 'took',
    sacrifice: 'sacrificed', mill: 'milled', seek: 'sought', put: 'put', return: 'returned',
  }
  const PASSIVE: Record<string, string> = {
    died: 'died', destroy: 'was destroyed', exile: 'was exiled', countered: 'was countered',
  }
  const INTO: Record<string, string> = {
    battlefield: ' onto the battlefield', graveyard: ' into the graveyard', exile: ' into exile',
    library: ' into the library',
  }
  // A sentence is fragments: words, and cards that open the viewer. Combat
  // and "X did Y to Z" need two cards in one sentence (format 2, B1b).
  type Frag = { t: string } | { c: ArenaCard | null }
  type Part = { pre: string; card: ArenaCard | null; post: string; hidden?: number; cause?: ArenaCard | null }
  type Line = { who: 'you' | 'them'; parts: Part[]; after: Frag[][] }
  type Side = 'you' | 'them'

  const own = (w: Side | string | null) => (w === 'you' ? 'your' : 'their')
  const Own = (w: Side | string | null) => (w === 'you' ? 'Your' : 'Their')
  /** "you", or "your Liliana of the Veil": what an attack or a hit landed on. */
  const onto = (e: ArenaEvent): Frag[] =>
    e.target ? [{ t: `${own(e.target_who)} ` }, { c: e.target }] : [{ t: e.target_who === 'them' ? 'them' : 'you' }]
  /** Cards as "A", "A and B", "A, B and C", a repeat as "×2" the way a hand
   *  shows "Swamp ×3": two tokens of one kind read "Elf Warrior token and Elf
   *  Warrior token" (screenshot, 11/15's Elves game). */
  function and(cards: (ArenaCard | null)[]): Frag[] {
    const one: { c: ArenaCard | null; n: number }[] = []
    for (const c of cards) {
      const had = one.find(o => o.c?.name === c?.name)
      if (had) had.n++
      else one.push({ c, n: 1 })
    }
    const out: Frag[] = []
    one.forEach((o, i) => {
      if (i) out.push({ t: i === one.length - 1 ? ' and ' : ', ' })
      out.push({ c: o.c })
      if (o.n > 1) out.push({ t: ` ×${o.n}` })
    })
    return out
  }
  /** A target that says nothing new: the same card's damage or removal names
   *  it too ("Fatal Push targeted their Elvish Warmaster" beside "was destroyed
   *  by Fatal Push", screenshot). */
  const told = (t: ArenaTurn, e: ArenaEvent) => t.events.some(x => x !== e && (
    (x.card?.name === e.target?.name && x.cause?.name === e.card?.name) ||
    ((x.kind === 'damage' || x.kind === 'combat_damage') && x.card?.name === e.card?.name &&
      x.target?.name === e.target?.name)))
  /** An event that says again what the turn already said, by the two rules of
   *  gamereview `_restated` (the model reads the same sentences): a trip to the
   *  stack beside the same player's cast of that card, and a target already
   *  said. 11/20's Red Deck Wins game, turn 7: Monstrous Rage and Bulk Up each
   *  "went to the stack" twice and "targeted" Slickshot Show-Off three times,
   *  nine sentences where three were news. With no cast, the trip stays. */
  function restated(t: ArenaTurn, e: ArenaEvent): boolean {
    const nm = (c: ArenaCard | null) => c?.name ?? null
    if (e.kind === 'moved' && e.zone === 'stack')
      return t.events.some(x => x.kind === 'cast' && x.who === e.who && !!x.card && x.card.name === nm(e.card))
    if (e.kind === 'target' && e.target) {
      for (const x of t.events) {
        if (x === e) return false
        if (x.kind === 'target' && x.target && x.who === e.who && nm(x.card) === nm(e.card) &&
            x.target_who === e.target_who && x.target.name === e.target.name) return true
      }
    }
    return false
  }
  /** A cause worth saying: not the card doing it to itself (a fetch land, a
   *  Hopeless Nightmare sacrificing itself). */
  const causeOf = (e: ArenaEvent) => (e.cause && e.cause.name !== e.card?.name ? e.cause : null)
  // How a removal reads with its cause: "Your Orcish Bowmasters died to an
  // Elf Warrior token", "Their Vodalian Hexcatcher was destroyed by Go for the Throat".
  const BY: Record<string, string> = { died: ' to ', destroy: ' by ', exile: ' by ', countered: ' by ' }

  function where(kind: string, zone: string | null, who: 'you' | 'them') {
    // Only a put, a return or a seek says where: a draw is always "into your
    // hand", which read "drew Sheoldred into your hand" on every turn.
    if (!['put', 'return', 'seek'].includes(kind)) return ''
    if (zone === 'hand') return kind === 'return' ? ` to ${who === 'you' ? 'your' : 'their'} hand`
      : ` into ${who === 'you' ? 'your' : 'their'} hand`
    if (kind === 'put') return INTO[zone ?? ''] ?? ''
    if (kind === 'return') return zone ? ` to the ${zone}` : ''
    return ''
  }

  /** A turn's events, one line per player, the player whose turn it was
   *  first, in the order things happened. Their hidden draws merge where they
   *  fell ("drew 2 cards" after Nulldrifter, not all at the front); their
   *  shown hand, and what you could have cast or held, get lines of their own.
   *
   *  Combat (record format 2) is a line of its own, in the order a combat
   *  runs: who attacked what, who blocked whom, then what each hit did. A
   *  player's combat damage is added up per attacker ("hit you for 3"), the
   *  way the life total moved; damage to a creature is said per hit, because
   *  that is what killed it. Targets are said only when they are a card: a
   *  Thoughtseize "targeting them" is already said by what it took. */
  function lines(t: ArenaTurn) {
    const by: Record<string, Line> = {}
    const seen: ArenaCard[] = []
    const stuck: ArenaCard[] = [], held: ArenaCard[] = [], unused: ArenaCard[] = []
    const attacks: ArenaEvent[] = [], blocks: ArenaEvent[] = [], hits: ArenaEvent[] = []
    // A creature killed in combat is said at the END of the combat line, after
    // the hit that killed it: above the line it read "died" before "attacked"
    // (screenshot, 11/15's Elves game, turn 8).
    const fell = (e: ArenaEvent) => e.kind === 'died' && !!e.cause && t.events.some(x =>
      x.kind === 'combat_damage' && x.card?.name === e.cause?.name && x.target?.name === e.card?.name)
    const fallen: ArenaEvent[] = []
    for (const e of t.events as ArenaEvent[]) {
      if (e.kind === 'seen') { if (e.card) seen.push(e.card); continue }
      if (e.kind === 'stuck' && e.card) { stuck.push(e.card); continue }
      if (e.kind === 'held' && e.card) { held.push(e.card); continue }
      if (e.kind === 'unused' && e.card) { unused.push(e.card); continue }
      if (e.kind === 'attack') { attacks.push(e); continue }
      if (e.kind === 'block') { blocks.push(e); continue }
      if (e.kind === 'combat_damage') { hits.push(e); continue }
      if (fell(e)) { fallen.push(e); continue }
      if (restated(t, e)) continue
      const who: Side = e.who === 'them' ? 'them' : 'you'
      const l = (by[who] ??= { who, parts: [], after: [] })
      if (e.kind === 'draw' && !e.card) {
        const last = l.parts[l.parts.length - 1]
        if (last?.hidden) last.hidden++
        else l.parts.push({ pre: '', card: null, post: '', hidden: 1 })
        continue
      }
      if (e.kind === 'activate') {
        const n = e.amount ?? 0
        l.parts.push({ pre: 'used ', card: e.card, post: `'s ${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n)}` })
        continue
      }
      if (e.kind === 'damage') {
        l.after.push([{ t: `${Own(who)} ` }, { c: e.card }, { t: ` dealt ${e.amount ?? '?'} to ` }, ...onto(e), { t: '.' }])
        continue
      }
      if (e.kind === 'target') {
        if (e.target && !told(t, e)) l.after.push([{ t: `${Own(who)} ` }, { c: e.card }, { t: ' targeted ' }, ...onto(e), { t: '.' }])
        continue
      }
      if (e.kind === 'life') {
        const n = e.amount ?? 0
        if (!n) continue
        l.after.push([{ t: `${who === 'you' ? 'You' : 'They'} ${n > 0 ? 'gained' : 'lost'} ${Math.abs(n)} life ${n > 0 ? 'from' : 'to'} ` },
                      { c: e.card }, { t: '.' }])
        continue
      }
      if (ACT[e.kind]) {
        const cause = e.kind === 'discard' || e.kind === 'sacrifice' ? causeOf(e) : null
        l.parts.push({ pre: ACT[e.kind] + (e.card ? ' ' : ' a card'), card: e.card,
                       post: where(e.kind, e.zone, who), cause })
        continue
      }
      const verb = PASSIVE[e.kind] ?? (e.zone ? `went to the ${e.zone}` : 'moved')
      const cause = BY[e.kind] ? causeOf(e) : null
      const tail: Frag[] = cause ? [{ t: BY[e.kind] }, { c: cause }, { t: '.' }] : [{ t: '.' }]
      l.after.push(e.card
        ? [{ t: `${Own(who)} ` }, { c: e.card }, { t: ` ${verb}` }, ...tail]
        : [{ t: `One of ${own(who)} cards ${verb}` }, ...tail])
    }
    for (const l of Object.values(by))
      for (const p of l.parts)
        if (p.hidden) p.pre = p.hidden === 1 ? 'drew a card' : `drew ${p.hidden} cards`
    // ---- combat
    const combat: Frag[][] = []
    const groups = new Map<string, ArenaEvent[]>()
    for (const a of attacks) {
      const k = `${a.who}|${a.target_who}|${a.target?.name ?? ''}`
      groups.set(k, [...(groups.get(k) ?? []), a])
    }
    for (const g of groups.values())
      combat.push([{ t: `${g[0].who === 'you' ? 'You' : 'They'} attacked ` }, ...onto(g[0]), { t: ' with ' },
                   ...and(g.map(a => a.card)), { t: '.' }])
    for (const b of blocks)
      combat.push([{ t: `${Own(b.who)} ` }, { c: b.card }, { t: ' blocked ' },
                   ...(b.target ? [{ t: `${own(b.target_who)} ` }, { c: b.target }] : [{ t: 'an attacker' }]), { t: '.' }])
    const toPlayer = new Map<string, { e: ArenaEvent; n: number }>()
    for (const h of hits) {
      if (h.target) {
        combat.push([{ t: `${Own(h.who)} ` }, { c: h.card }, { t: ` dealt ${h.amount ?? '?'} to ` }, ...onto(h), { t: '.' }])
        continue
      }
      const k = `${h.who}|${h.card?.name}|${h.target_who}`
      const was = toPlayer.get(k)
      if (was) was.n += h.amount ?? 0
      else toPlayer.set(k, { e: h, n: h.amount ?? 0 })
    }
    // Two attackers of one name hit as one line: "Elf Warrior token ×2 hit you for 4".
    for (const { e, n } of toPlayer.values()) {
      const many = attacks.filter(a => a.who === e.who && a.card?.name === e.card?.name).length
      combat.push([{ t: `${Own(e.who)} ` }, { c: e.card },
                   { t: `${many > 1 ? ` ×${many}` : ''} hit ${e.target_who === 'them' ? 'them' : 'you'} for ${n}.` }])
    }
    for (const e of fallen)
      combat.push([{ t: `${Own(e.who)} ` }, { c: e.card }, { t: ' died.' }])
    const order = t.whose === 'them' ? [by.them, by.you] : [by.you, by.them]
    return { lines: order.filter(Boolean), combat, seen, stuck, held, unused }
  }

  /** Lands by the end of your turn: the record counts them as your main
   *  phase began, before the land drop, which read "0 lands, spent 1". */
  const landsBy = (t: ArenaTurn) =>
    (t.lands ?? 0) + t.events.filter(e => e.who === 'you' && e.kind === 'land').length

  // ---- the card viewer: names with an oracle id open it.
  let viewing = $state<{ cards: { oracle_id: string; name: string; mana_cost: null }[]; i: number } | null>(null)
  let opener: HTMLElement | null = null
  function view(c: ArenaCard, e: MouseEvent) {
    if (!c.oracle_id) return
    opener = e.currentTarget as HTMLElement
    viewing = { cards: [{ oracle_id: c.oracle_id, name: c.name, mana_cost: null }], i: 0 }
  }
</script>

{#snippet name(c: ArenaCard | null)}
  {#if !c}a card{:else if c.oracle_id}<button type="button" class="cardlink" onclick={e => view(c, e)}>{c.name}</button>{:else}{c.name}{/if}
{/snippet}

{#snippet frags(s: Frag[])}{#each s as f}{#if 'c' in f}{@render name(f.c)}{:else}{f.t}{/if}{/each}{/snippet}

{#snippet list(cards: ArenaCard[])}
  {#each grouped(cards) as g, i (g.card.name)}{#if i}{', '}{/if}{@render name(g.card)}{#if g.n > 1}{' '}<span class="num mlx">×{g.n}</span>{/if}{/each}
{/snippet}

<!-- ============================================================ the parts
     Each section's head and body once, so every layout draws the same thing. -->

{#snippet head(id: string, title: string, why: Snippet, kind = '', n = '', extra?: Snippet)}
  <div class="layerhead {kind}"><h2 id="ml-{id}">{title}</h2><Info bind:open={whys[id]}
    controls="ml-{id}-why" /><span class="line"></span>{#if n}<span class="n">{n}</span>{/if}{@render extra?.()}</div>
  <div class="infonote" id="ml-{id}-why" hidden={!whys[id]}>{@render why()}</div>
{/snippet}

{#snippet howWhy()}
  <p>Counted from your games, one deck at a time. <b>The trend</b> is your win % after each
    match, oldest on the left, and a dashed line marks where the deck's 60 changed: point at
    it to see the cards. <b>When games end</b> puts each game at the turn it ended, both
    players' turns counted. Press a point to open its game. The last three counts come from
    games with a turn-by-turn record.</p>
{/snippet}
{#snippet notesWhy()}
  <p>A note is something a review noticed that might be a habit, like “When a game goes
    past turn 12, you lose.” Whetstone counts it across every game of this deck, so the
    number is never the AI's word. A second AI checks each note first, and tries to show
    the count doesn't match the sentence. A note is a <b>hunch</b> from 3 games and a
    <b>finding</b> from 25. It has <b>held up</b> when games you play after it agree, and
    it's <b>retired</b> when they don't. Games added before combat or the board were kept
    can't count a note that needs them.</p>
{/snippet}
{#snippet oppWhy()}
  <p>Every deck you've faced in the logs you added, and how you did against each. You name
    a deck once, from <b>Opponents</b> above; later matches with its cards get the name too.
    A deck that comes in different lists has <b>builds</b>: the same plan with different
    cards, counted under one name and kept apart. “Make it a build of…” puts a deck under
    another name, and “make it its own deck” takes it back out. These are counts, not win
    rates: a few matches against a deck can't say how the matchup goes.</p>
{/snippet}
{#snippet gamesWhy()}
  <p>Every game in the logs you've added, newest first, for the deck picked above. A game
    added before Whetstone kept games turn by turn, or played with MTGA's Detailed Logs off,
    has its result but can't be opened.</p>
{/snippet}
{#snippet turnWhy()}
  <p>What happened, read from your log: your hand at the start of each of your turns,
    what each of you drew, played and cast, combat, and life at the end of the turn. Their
    draws are hidden from you, so they're counted, not named. Games added before combat was
    kept have no combat lines. <b>Could have cast</b> means a
    card you could still pay for, with the lands you had untapped, when you passed the
    turn. <b>Held</b> is an instant or flash card you kept with the mana up for it, which
    is usually a choice. Mana from something other than a land isn't counted, so a card
    can be missing from these lines, but never wrongly in them.</p>
{/snippet}
<!-- Leaving a game. A button, not the "all games" word link it was (Chris,
     2026-11-20: "That should be a button that says 'Back' or 'Close' since
     that makes the most sense in the operation"): on a laptop the game is a
     pane beside the list, so it closes; on a phone it took the page, so you go
     back (to the sheet you opened it from, if any). -->
{#snippet backLink()}
  <button class="btn sm mlclose" type="button" onclick={back}>{layout === 'b' ? 'Close' : 'Back'}</button>
{/snippet}

<!-- The deck buttons, above everything they scope: inside "How you're playing"
     (B2b) they already picked the notes and the games too. -->
{#snippet picker()}
  {#if stats?.all}
    <div class="mldecks mlpicker" role="group" aria-label="Which deck">
      {#each deckButtons as b (b.key)}
        <button type="button" aria-pressed={b.key === shownKey} onclick={() => pick(b.key)}>
          <span class:dn={b.key !== '*'}>{b.label}</span><span class="num">{b.matches}</span></button>
      {/each}
    </div>
  {/if}
{/snippet}

{#snippet howBody(mode: 'full' | 'brief' | 'face')}
  {#if stats?.all}
    <MatchStats {stats} {selected} onopen={openPoint} onshow={showGames} {mode} />
  {:else if stats}
    <p class="yfwhat">Your record shows here once you've added a log with a game in it.</p>
  {:else if failed}
    <State kind="failed" text="Couldn't read your record." action={{ label: 'Try again', onclick: load }} />
  {:else}
    <State kind="loading" text="Counting your games…" />
  {/if}
{/snippet}

{#snippet notesBody()}
  {#if noteErr}<p class="formmsg err">{noteErr}</p>{/if}
  {#if notesFailed}
    <State kind="failed" text="Couldn't read your notes." action={{ label: 'Try again', onclick: loadNotes }} />
  {:else}
    <MatchNotes notes={deckNotes} llm={notesLlm} busy={noteBusy} onopen={openKey}
      ondismiss={id => noteAct(id, 'dismiss')} oncheck={id => noteAct(id, 'check')}
      onshow={showGames} />
  {/if}
{/snippet}

<!-- The games, newest first, as rows that open: `cap` rows, then "show all"
     (`more`); a filter ("show these games") shows every game it keeps. -->
{#snippet gamesBody(cap: number, more = true)}
  {@const n = cap && !gamesAll && !shown ? Math.min(cap, listed.length) : listed.length}
  {#if shown}
    <p class="mlfilter">Showing the {listed.length === 1 ? 'game' : `${listed.length} games`}
      {shown.text}. <button class="btn sm" type="button" onclick={() => (shown = null)}>show all</button></p>
  {/if}
  {#if data}
    {#if listed.length}
      <ol class="mlglist">
        {#each listed.slice(0, n) as g (g.match_id + ':' + g.n)}
          {@const k = `${g.match_id}:${g.n}`}
          <li id="ml-row-{k}" class:flash={flash === k} class:on={opened === k}>
            {#if g.recorded}
              <button type="button" class="mlgrow" aria-current={opened === k ? 'true' : undefined}
                      onclick={() => open(g)}>{@render grow(g)}</button>
            {:else}
              <div class="mlgrow">{@render grow(g)}</div>
            {/if}
          </li>
        {/each}
      </ol>
      {#if more && n < listed.length}
        <p class="mlmoreg"><button class="btn sm" type="button" onclick={() => (gamesAll = true)}>show all
          {listed.length} games</button></p>
      {/if}
    {:else}
      <p class="yfwhat">No games yet. Add your MTGA log after you play, and each game shows
        here, turn by turn.</p>
    {/if}
  {:else if failed}
    <State kind="failed" text="Couldn't read your games." action={{ label: 'Try again', onclick: load }} />
  {:else}
    <State kind="loading" text="Reading your games…" />
  {/if}
{/snippet}

<!-- One game as a row of the list: who, then how it went, with everything the
     table it replaced said (who conceded, "no record"). The deck is said only
     under "All decks": with one deck picked, every row would repeat it. -->
{#snippet grow(g: ArenaGameHead)}
  <span class="mlgday">{day(g.played_at)}{#if g.bo === 3}<small>{` · g${g.n}`}</small>{/if}</span>
  <span class="mlgvs" class:mlquiet={!g.opponent}>{facing(g)}{#if selected === '*'}<small class="mldeck">{yours(g)}</small>{/if}</span>
  <span class="mlgres"><span class={g.won === null ? 'mlquiet' : g.won ? 'mlwon' : 'mllost'}>{result(g)}</span><span
    class="mlquiet">{[seat(g), turnsOf(g.turns), quit(g), g.recorded ? '' : 'no record'].filter(Boolean)
      .map(x => ` · ${x}`).join('')}</span></span>
  <span class="mlggo" aria-hidden="true">{g.recorded ? '›' : ''}</span>
{/snippet}

{#snippet turnBody()}
  {#if rec}
    <p class="headline sm mlhead"><span class={rec.won ? 'mlwon' : 'mllost'}>{result(rec)}</span>
      {seat(rec)}{rec.turns ? `, ${turnsOf(rec.turns)}` : ''}{quit(rec) ? `, ${quit(rec)}` : ''}</p>
    <p class="mlwho"><span class="mldeck">{yours(rec)}</span> against
      {#if rec.opponent}<span class="mldeck">{rec.opponent}</span>{:else}a deck not named yet{/if}
      <span class="mlquiet">· {day(rec.played_at)}{rec.bo === 3 ? ` · game ${rec.n} of a best-of-three` : ''}</span></p>
    <!-- How it ended, beside the result: it was the last line, under every
         turn (Chris, 2026-11-20: "No reason for it to be last"). -->
    {#if rec.life_you !== null}
      <p class="mlwho mllife">Life at the end: you <span class="num">{rec.life_you}</span>, them
        <span class="num">{rec.life_them}</span>. <span class="mlquiet">Each turn below shows life as
        that turn ended.</span></p>
    {/if}
    {#if rec.gaps.length}
      <p class="formmsg mlgap">Whetstone couldn't follow every turn of this game, so some of
        what's below may be missing.</p>
    {/if}
    <GameReview game={rec} cards={recCards} onturn={goTurn} oncard={viewId}
                onkept={() => { if (opened) { readGame(opened, true); makeNotes(opened) } }}>
      {#snippet after()}
        {@const key = `${rec!.match_id}:${rec!.n}`}
        {@const made = fromReview(rec!)}
        <div class="mlrevnotes">
          {#if making === key}
            <p class="mlquiet" aria-live="polite">Making notes from this review. A second AI checks
              each one before Whetstone counts it…</p>
          {:else if made.length}
            <p class="mlrevnoteshead"><span class="k">Notes from this review</span>
              <button class="btn sm" type="button" onclick={back}>all notes</button></p>
            <ul class="mlrevnotelist">
              {#each made as n (n.id)}
                <li>{n.claim} <span class="mlquiet">· {n.standing === 'rejected' ? "didn't pass the check"
                  : n.standing === 'proposed' ? 'waiting for the check' : n.why}</span></li>
              {/each}
            </ul>
          {:else if tried.includes(key)}
            <p class="mlquiet">No notes from this review: nothing in its “What to try” could be
              counted across games.</p>
          {:else if notesLlm}
            <p class="mlrevnotebar"><button class="btn sm" type="button" onclick={() => makeNotes(key)}>make notes from this review</button>
              <span class="mlquiet">The AI turns its “What to try” into notes Whetstone counts across
                your games.</span></p>
          {/if}
          {#if makeErr?.key === key}<p class="formmsg err">{makeErr.text}</p>{/if}
        </div>
      {/snippet}
    </GameReview>
    {#if rec.opening}
      <p class="mlopen"><span class="sblabel">you kept</span> {@render list(rec.opening)}</p>
    {/if}
    <ol class="mlturns">
      {#each rec.turn_rows as t (t.turn)}
        {@const r = lines(t)}
        <li class="mlturn" class:mine={t.whose === 'you'} class:lit={litTurn === t.turn} id="ml-t-{t.turn}">
          <p class="mlthead"><span class="mltn">Turn <span class="num">{t.turn}</span></span>
            <span class="mltwho">{t.whose === 'you' ? 'yours' : 'theirs'}</span>
            <span class="mltlife">life: you <span class="num">{t.life_you ?? '?'}</span>,
              them <span class="num">{t.life_them ?? '?'}</span></span>
            {#if t.whose === 'you' && t.lands !== null}
              <span class="mltmana"><span class="num">{landsBy(t)}</span> {landsBy(t) === 1 ? 'land' : 'lands'},
                spent <span class="num">{t.spent_you}</span></span>
            {/if}</p>
          {#if t.hand}
            <p class="mlhand"><span class="sblabel">hand</span> {#if t.hand.length}{@render list(t.hand)}{:else}empty{/if}</p>
          {/if}
          {#if t.board}
            <!-- Record 3 (D30): both sides as the main phase began. The model
                 reads the same line, with power, toughness and loyalty. -->
            {@const mine = t.board.filter(p => p.who === 'you' && p.card).map(p => p.card!)}
            {@const theirs = t.board.filter(p => p.who === 'them' && p.card).map(p => p.card!)}
            <p class="mlline mlboard"><span class="mlactor">Battlefield</span>
              yours: {#if mine.length}{@render list(mine)}{:else}nothing{/if};
              theirs: {#if theirs.length}{@render list(theirs)}{:else}nothing{/if}</p>
          {/if}
          {#each r.lines as l (l.who)}
            <p class="mlline">{#if l.parts.length}<span class="mlactor">{l.who === 'you' ? 'You' : 'They'}</span>
              {#each l.parts as p, i}{#if i}{', '}{/if}{p.pre}{#if p.card}{@render name(p.card)}{/if}{p.post}{#if p.cause}{' to '}{@render name(p.cause)}{/if}{/each}.{/if}
              {#each l.after as s}{' '}{@render frags(s)}{/each}</p>
          {/each}
          {#if r.combat.length}
            <p class="mlline mlcombat"><span class="mlactor">Combat</span>
              {#each r.combat as s, i}{#if i}{' '}{/if}{@render frags(s)}{/each}</p>
          {/if}
          {#if r.seen.length}
            <p class="mlline mlshown"><span class="mlactor">Their hand</span> showed {@render list(r.seen)}.</p>
          {/if}
          {#if r.stuck.length}
            <p class="mlline mlstuck"><span class="mlactor">Could have cast</span> {@render list(r.stuck)}</p>
          {/if}
          {#if r.held.length}
            <p class="mlline mlheld"><span class="mlactor">Held</span> {@render list(r.held)}</p>
          {/if}
          {#if r.unused.length}
            <p class="mlline mlheld"><span class="mlactor">Could still cast</span> {@render list(r.unused)}</p>
          {/if}
        </li>
      {/each}
    </ol>
  {:else if recFailed}
    <State kind="failed" text={recFailed} action={{ label: 'All games', onclick: back }} />
  {:else}
    <State kind="loading" text="Reading the game…" />
  {/if}
{/snippet}

{#snippet turnSection()}
  <section class="layer mllayer" aria-labelledby="ml-game">
    {@render head('game', 'Turn by turn', turnWhy, '', '', backLink)}
    {@render turnBody()}
  </section>
{/snippet}

<!-- ============================================================ the page -->

<header class="pagehead">
  <p class="eyebrow"><span>MTGA</span></p>
  <h1 class="title plain">Match log</h1>
  <p class="meta">Your MTG Arena games, read from your own log: what you played, who you
    faced, and each game turn by turn. <HelpLink at="match-log" /></p>
</header>

<!-- The upload, as one row (D16): no section head of its own. The D9 reminder
     ("after every session or two") rides in the row's own words. -->
<div class="mllayer mlupslim">
  <BrewMtga bind:this={mtga} onchanged={() => { load(); oppTick++ }}
            onopponents={layout === 'a' ? undefined : goOpp}>
    {#snippet lead()}
      {#if data?.games.length}
        <span class="yfrec"><span class="num">{data.games.length}</span>
          {data.games.length === 1 ? 'game' : 'games'} · <span class="num">{data.recorded}</span>
          turn by turn</span>
      {/if}
      <span class="mlquiet mlremind">add it after every session or two</span>
    {/snippet}
  </BrewMtga>
</div>

{#if layout === 'a'}
  <!-- ---------------------- A, a phone: cards that open whole in a sheet -->
  {#if opened}
    {@render turnSection()}
  {:else}
    {@render picker()}
    <div class="mlcards">
      <section class="mlcard mllayer mlstats" aria-labelledby="ml-how">
        <div class="layerhead"><h2 id="ml-how">How you're playing</h2><span class="line"></span>
          <button class="btn sm" type="button" onclick={() => (sheet = 'how')}>trend and counts</button></div>
        {@render howBody('face')}
      </section>
      <section class="mlcard mllayer" aria-labelledby="ml-games">
        <div class="layerhead"><h2 id="ml-games">Your games</h2><span class="line"></span>
          <button class="btn sm" type="button" onclick={() => (sheet = 'games')}>all {listed.length} games</button></div>
        {@render gamesBody(5, false)}
      </section>
      <section class="mlcard mllayer" aria-labelledby="ml-opp">
        <div class="layerhead kind-field"><h2 id="ml-opp">Opponents</h2><span class="line"></span>
          <button class="btn sm" type="button" onclick={() => mtga?.show('field')}>all decks</button></div>
        <Opponents face limit={5} refresh={oppTick} />
      </section>
      {#if notes.length || notesLlm}
        <section class="mlcard mllayer" aria-labelledby="ml-notes">
          <div class="layerhead"><h2 id="ml-notes">Notes</h2><span class="line"></span>
            <button class="btn sm" type="button" onclick={() => (sheet = 'notes')}>all notes</button></div>
          {#if liveNotes.length}
            <ul class="mlnoteface">
              {#each liveNotes.slice(0, 2) as n (n.id)}<li>{n.claim} <span class="mlquiet">· {n.standing}</span></li>{/each}
            </ul>
          {:else}
            <p class="yfwhat">No notes for {label ?? 'these decks'} yet. A review of a game can make one.</p>
          {/if}
          {#if deckNotes.length > liveNotes.length}
            <p class="mlquiet mlfacefoot"><span class="num">{deckNotes.length - liveNotes.length}</span> set aside</p>
          {/if}
        </section>
      {/if}
    </div>
  {/if}
  {#if sheet === 'how'}
    <Sheet title="How you're playing" sub={label ?? 'All decks'} onClose={() => (sheet = null)}>
      {#snippet info()}<Info bind:open={whys.how} controls="ml-how-why" />{/snippet}
      <div class="infonote" id="ml-how-why" hidden={!whys.how}>{@render howWhy()}</div>
      <div class="mlstats">{@render howBody('full')}</div></Sheet>
  {:else if sheet === 'games'}
    <Sheet title="Your games" sub={label ?? 'All decks'} onClose={() => (sheet = null)}>
      {#snippet info()}<Info bind:open={whys.games} controls="ml-games-why" />{/snippet}
      <div class="infonote" id="ml-games-why" hidden={!whys.games}>{@render gamesWhy()}</div>
      {@render gamesBody(0)}</Sheet>
  {:else if sheet === 'notes'}
    <Sheet title="Notes" sub={label ?? 'All decks'} onClose={() => (sheet = null)}>
      {#snippet info()}<Info bind:open={whys.notes} controls="ml-notes-why" />{/snippet}
      <div class="infonote" id="ml-notes-why" hidden={!whys.notes}>{@render notesWhy()}</div>
      {@render notesBody()}</Sheet>
  {/if}

{:else}
  <!-- ------- B, a laptop: the games beside everything else; a game opens
       beside the list, so the next one is one press away -->
  {@render picker()}
  <div class="mlsplit" class:reading={!!opened}>
    <section class="mlside mllayer" aria-labelledby="ml-games">
      {@render head('games', 'Your games', gamesWhy, '', String(listed.length))}
      {@render gamesBody(0)}
    </section>
    <div class="mlmain">
      {#if opened}
        {@render turnSection()}
      {:else}
        <section class="layer mllayer mlstats" aria-labelledby="ml-how">
          {@render head('how', "How you're playing", howWhy)}
          {@render howBody('brief')}
        </section>
        {#if notes.length || notesLlm}
          <section class="layer mllayer" aria-labelledby="ml-notes">
            {@render head('notes', 'Notes', notesWhy)}
            {@render notesBody()}
          </section>
        {/if}
        <section class="layer mllayer" aria-labelledby="ml-opp">
          {@render head('opp', 'Opponents', oppWhy, 'kind-field')}
          <Opponents refresh={oppTick} onchanged={load} limit={8} />
        </section>
      {/if}
    </div>
  </div>

{/if}

{#if viewing}
  <CardModal cards={viewing.cards} index={viewing.i} group="card" rolesLabel="What it does"
             onIndex={i => viewing && (viewing = { ...viewing, i })}
             onClose={() => { viewing = null; opener?.focus() }} />
{/if}
