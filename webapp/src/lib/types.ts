// The frontend/backend seam, written down.
//
// `web/app.py` declares no `response_model` and every route returns a raw dict
// through `_j()`, so a renamed field is not a compile error, not a test
// failure and not a runtime exception -- it is a blank space on a page. These
// types do not add safety so much as turn on safety that was already paid for:
// `svelte-check` has run in `npm run build` since 2026-09-11 and will now fail
// the build, and the image, on a field that no longer exists.
//
// DERIVED FROM THE LIVE PAYLOAD (`/api/deck/196`, 2026-09-11), not from
// reading the server and hoping. Where the server can send null it is typed
// `| null` rather than optional, because the key is always present.
//
// NOT COVERED, and these need tests rather than types:
//   * `Shares` takes its field name as a string prop (`valueKey="decks"`),
//     so the compiler cannot see which key it reads.
//   * SSE event keys are string-matched in `lib/stream.ts` consumers.
//   * `finding.payload` is genuinely polymorphic -- its shape follows `kind`,
//     and `Finding.svelte` switches on that at runtime.

/** `_base()` -- rides on exactly 4 of ~24 API routes (deck bundle, /meta,
 *  /decks, /command-zone). A page cannot assume these exist elsewhere.
 *
 *  `user` is the SIGNED-IN person, who is also the owner of every deck the
 *  payload carries (plan multi-user D2/D10). `users` -- the list of everyone,
 *  which fed the nav's row of name pills -- left on 2026-09-15: decks are
 *  private, so who else has an account is not this page's business. `admin`
 *  only decides whether the nav offers the usage page; the server re-checks
 *  on the route itself (D17). */
export type Base = {
  user: string
  admin: boolean
  llm: boolean
  scan: boolean
  /** Whose money every price in the answer is (`prices.Market.payload`). */
  money: Money
}

/** A price market: TCGplayer dollars or Cardmarket euros, chosen per member
 *  on the Account page. `lib/money.svelte.ts` writes the sign from it. */
export type Money = {
  market: 'usd' | 'eur'
  symbol: string
  code: string
  name: string
  source: string
}

// ---------------------------------------------------------------- accounts
//
// `/api/auth/*` and `/api/admin/usage` carry no `_base()`.

/** What `/api/auth/signup`, `/login`, `/password` and `/me` answer on success.
 *  The session itself is an HttpOnly cookie and never appears in a payload. */
export type Me = {
  user: string
  admin: boolean
}

/** `GET /api/auth/signup`: whether the sign-in page offers "Create account". */
export type SignupState = {
  open: boolean
}

/** What the nav reads: `Me`, plus, from `/api/meta` only, `arena`: the member
 *  has added an MTGA log, so the nav shows Match log (plans/game-memory.md D3).
 *  Not on `Me`, which is exactly what sign-in and `/api/auth/me` send (the
 *  guide's nav reads the latter, signed in or not). */
export type NavMe = Me & { arena?: boolean }

/** One member's row on the admin page. Every member is a row, including one
 *  who has never made a call -- zero is a measurement. TOKENS, never dollars:
 *  there is no price table in the repo (D16), and a dollar column computed
 *  from a remembered price would be a confident wrong number. */
export type UsageMember = {
  user: string
  calls: number
  input_tokens: number
  output_tokens: number
  cache_read: number
  cache_write: number
  /** ISO-8601 UTC, or null for a member who has never called. */
  last_at: string | null
  /** Calls per route (`usage.record`'s `route`): ask, brew, review,
   *  note-write, note-check, and the retired brief and build. A route this
   *  member never used is absent, not 0. Keyed by string because the admin
   *  page draws a column for whatever routes the rows hold. */
  routes: Record<string, number>
}

export type UsagePayload = {
  members: UsageMember[]
}

export type Deck = {
  id: number
  name: string
  format: string
  source: string | null
  source_ref: string | null
  notes: string | null
  created_at: string
  updated_at: string | null
  target_bracket: number | null
  detected_bracket: number | null
  archetype: string | null
}

/** One printing, attached to a card row. `is_promo` is an INT from SQLite,
 *  not a bool. */
export type Print = {
  oracle_id: string
  scryfall_id: string
  set_code: string
  set_name: string
  collector_number: string
  rarity: string
  released_at: string | null
  image_normal: string | null
  /** This printing, in the member's market (`Base.price`). */
  price: number | null
  is_promo: number
  owned: boolean
}

export type Card = {
  oracle_id: string
  quantity: number
  zone: string
  name: string
  mana_cost: string | null
  type_line: string | null
  /** REAL, not int: Un-set halves are 0.5. */
  mana_value: number | null
  /** A JSON-encoded STRING, not an array -- it arrives straight from the
   *  column. `Pips` parses it. */
  color_identity: string
  oracle_text: string | null
  roles: string[]
  print?: Print
  /** Only on SEARCH results (`/api/deck/{id}/search`), where the page marks a
   *  card already in the list. Absent on the deck's own rows. */
  in_deck?: boolean
}

export type Group = { label: string; cards: Card[]; n: number }

/** One strip cell. Objects, not the 4-tuple this used to be: it was
 *  destructured by POSITION, so reordering a column silently mislabelled
 *  every stat. `verdict` is computed server-side (D1) -- never in the page. */
export type StripCell = {
  key: string
  label: string
  value: string
  base: string | null
  who: string
  low: number | null
  high: number | null
  verdict: 'below' | 'typical' | 'above' | null
}

export type Stats = {
  size: number
  lands: number
  ramp: number
  sources: number
  gc: number
  salt: number
  avg_mv: number
  tutors: number
  combos: number
} & Record<string, number>

export type Finding = {
  id: number
  code: string
  layer: string
  severity: 'error' | 'warn' | 'info'
  claim: string
  kind: string
  /** Shape follows `kind`; `Finding.svelte` switches on it at runtime. */
  payload: FindingPayload
}

export type Run = {
  run_id: string
  created_at: string
  /** When this run was last confirmed current: the startup and hourly
   *  refresh stamp a run whose findings did not change instead of adding an
   *  identical one. "Last checked" reads this. */
  checked_at: string
  n: number
  errors: number
  warns: number
}

export type Curve = { buckets: number[]; top: number }

/** `null` for Commander, which has no tournament field to match against. */
export type Archetype = {
  archetype: string | null
  kind: 'archetype' | 'declared' | 'unavailable' | string
  declared: string | null
  candidates: { archetype: string; decks: number }[]
  /** A clean role pass is a payload field, not a finding (D7/D13). */
  pass: { archetype: string; n: number; roles: string[] } | null
}

/** `null` in Commander, which has no sideboard. `salt` may still ride on the
 *  payload but is never drawn: every format with a sideboard is a format with
 *  no commander, and nothing judges salt there (S11). */
export type Sideboard = {
  size: number
  lands: number
  avg_mv: number
  salt?: number
  curve: Curve
}

/** One bracket, spelled one way (plan sweep-fixes S9). `label` is what every
 *  surface PRINTS -- detected 1 reads "1-2", because brackets 1 and 2 differ
 *  only in whether extra turns are forbidden or discouraged, and the rules
 *  table cannot tell a casual 1 from a precon-strength 2. `effective` is what
 *  every COMPARISON uses: max(detected, 2), so a bracket-2 pick is not "a
 *  raise" over a deck that reads 1-2. All three null for a format with no
 *  commander (S11), and for a Commander deck that has never been checked. */
export type Bracket = {
  detected: number | null
  label: string | null
  effective: number | null
}

export type Changes = {
  resolved: string[]
  appeared: string[]
  persisting: string[]
}

/** What `/api/deck/{id}` returns. `Deck.svelte` reads ~20 fields of it. */
// What the deck is doing, read off its own cards (`mechanics.themes`). A theme
// is a claim against a population, so `reliable: false` -- no population for
// this format, or a corpus without `card_mechanic` -- means draw nothing.
export type Theme = {
  subject: string
  /** As a player says it: "the graveyard", "Auras", "Angels". */
  label: string
  kind: 'mechanic' | 'type' | 'tribe'
  /** What `enablers` counts: "enablers", or the label ("Equipment"). Null when
   *  the second number would say nothing (attacking: every deck has creatures). */
  counted: string | null
  /** Its singular, for a count of one: "enabler", "Aura". */
  counted_one: string | null
  /** [one, many] for the first number. "payoffs" everywhere but blink, where
   *  the cards that WANT enter triggers are what a player calls the enablers. */
  payoff_words: [string, string]
  payoffs: number
  enablers: number
  /** Share of the population with strictly fewer payoffs, 0..1. */
  more_than: number | null
  underfed: boolean
  /** The middle deck built around the same thing; null when too few are. */
  typical_enablers: number | null
  theme_decks: number
  payoff_cards: string[]
  enabler_cards: string[]
  /** Cards IN THE DECK that sweep this theme, the player's own included --
   *  and only those Forge's scripts agree on (sql/013). Usually empty. */
  sweepers: string[]
}
export type Themes = {
  reliable: boolean
  population: number
  /** "Commander decks", "Modern tournament decks". */
  population_label: string
  /** What is looked for, so an empty list is not read as a verdict. */
  reads: string[]
  cards: number
  /** Cards printed after the source stops: not read, which is not "no theme". */
  unread: number
  themes: Theme[]
}

export type DeckBundle = Base & {
  deck: Deck
  /** Read this, not `deck.detected_bracket`, which stays only for
   *  compatibility (S9). */
  bracket: Bracket
  archetype: Archetype | null
  sideboard: Sideboard | null
  identity: string[]
  stats: Stats
  strip: StripCell[]
  baseline: { label: string; n: number; labels: Record<string, string> }
  runs: Run[]
  current: string | null
  compared_to: string | null
  changes: Changes
  findings: Finding[]
  groups: Group[]
  curve: Curve
  cmdr: Card | null
  themes: Themes
  /** Where the deck's Brew build stands, for the chip beside `versions`
   *  (brew-polish item 2). Null for a deck that is not a brew, and when no AI
   *  provider is configured (the workspace would answer 503). */
  brew: BrewChip | null
  /** The brews started from this deck, newest change first (brew-apply
   *  D43): they are off the Decks list, so the meta line's "N brews" is where
   *  they are found, and the open one is what "Continue brew" opens (D42).
   *  Empty for a deck no brew started from. Present with the AI off. */
  brews: BrewOf[]
  /** The deck page's Compare preset (D36), as Compare's `a`/`b` refs
   *  (`deck:N`, `version:N`). A brew with a start version: its start against
   *  itself. A deck a brew started from: itself against its latest brew.
   *  Any other deck: `a` null and `b` itself, so the picker opens with b set. */
  compare: { a: string | null; b: string }
  /** The deck's results on MTGA, from the player's uploaded logs (D57, D59):
   *  the "on MTGA" line under the stat strip. Null when no match MTGA played
   *  is this deck (D48 against the deck and every version). */
  mtga: DeckMtga | null
}

export type BrewChip = {
  status: 'draft' | 'done'
  /** Cards still pencilled in, waiting on the person to keep or strike. */
  pencilled: number
  /** Overruled risks the engine has brought back (D13) and no turn has answered. */
  reraised: number
  /** The deck this brew was started from, while it exists: what Apply
   *  writes to (brew-apply D38). Null for a card or idea start. */
  original: DeckRef | null
}

export type DeckRef = { id: number; name: string }

/** One brew of a deck, on its original's page (brew-apply D43). */
export type BrewOf = {
  deck_id: number
  name: string
  status: 'draft' | 'done'
  updated_at: string
}

// --------------------------------------------------------------- /api/sideboard
//
// `Sideboard.svelte` reads eight top-level keys and a further ~20 nested ones
// off a `$state<any>`. Typed from the live payload (`?format=modern`).
// NOTE: `/api/sideboard` does NOT carry `_base()`, so there is no `user`/`llm`
// here -- one of four routes that do against ~20 that do not.

export type FieldRow = {
  archetype: string
  kind: string
  decks: number
  share: number
  winning: number
  /** `winning / decks`, or null on a field whose results were never
   *  published (Historic: magic.gg lists carry no records), where 0% would
   *  read as every archetype losing (brew-merge Stage B). */
  win_rate: number | null
  /** Share in the last complete month minus the first (as `TrendRow.change`);
   *  null where the archetype has no monthly series, or the field has one
   *  month (nothing to move from). */
  change: number | null
}

export type TrendMonth = { month: string; decks: number; partial: boolean }

export type TrendRow = {
  archetype: string
  decks: number
  counts: number[]
  shares: number[]
  change: number | null
}

export type Staple = {
  name: string
  /** Null for a name the resolver never matched: the page leaves it as text
   *  rather than a button that opens nothing (field-lists D7). */
  oracle_id: string | null
  decks: number
  share: number
  avg_copies: number
  pool: number
  /** Written onto the row by `/api/sideboard`; see the cache note in
   *  `metagame.mainboard` about why the cached rows are copied first. */
  win_share: number
}

export type RoleDemand = { role: string; slots: number; share: number }

export type PlanGroup = RoleDemand & {
  /** `oracle_id` opens the card (field-lists D7). */
  cards: { name: string; slots: number; oracle_id: string }[]
}

export type SideboardPayload = {
  /** `format`, not `fmt`: `fmt` is the ENGINE's word (`formats.get(fmt)`) and
   *  was the last one left on the wire. Renamed 2026-09-12. */
  format: string
  colors: string
  formats: string[]
  field: FieldRow[]
  trend: { format: string; months: TrendMonth[]; rows: TrendRow[] }
  staples: Staple[]
  winner_pool: number
  demand: { format: string; slots: number; annotated: number; coverage: number
            roles: RoleDemand[] }
  plan: { colors: string; format: string; coverage: number; groups: PlanGroup[] }
  /** `usable: false` is the refusal-to-report-noise signal, with `note`
   *  carrying why. */
  matchups: { matches: number; pairings: number; largest_pairing: number
              usable: boolean; note: string }
}

/** The `how much` clause under a role-budget band. `units` is **null**, never
 *  0, when nothing in that role carried a summable quantity -- 0 would state a
 *  measurement of zero where there is no measurement. */
export type Magnitude = {
  units: number | null
  unit: string | null
  cards: number
  /** Parsed, and fills the role by a DIFFERENT mechanism -- a fetchland ramps
   *  without adding mana; True Conviction is an anthem granting double strike
   *  and zero stat points. We know what these do. */
  elsewhere: number
  /** The size genuinely cannot be known: a scaling quantity the gate held
   *  back, or a card magic.db never parsed. */
  unknown: number
  action: string
}

// ------------------------------------------------------------- /api/decks

export type DeckSummary = {
  id: number
  name: string
  format: string
  detected_bracket: number | null
  source: string | null
  updated_at: string | null
  cards: number
  identity: string[]
  errors: number
  warns: number
  audited: boolean
  commander: string | null
  /** The commander's scan, or null -- every constructed deck, and a Commander
   *  deck whose commander has no printing on file. */
  art: string | null
  /** The deck this one is a brew of (brew-apply D43), or null. The Decks
   *  page leaves these out; Compare's picker lists them after the main decks. */
  brew_of: number | null
  /** What a tile without art leads with (UI revamp Stage 5): the main deck's
   *  lands and avg cost, and the archetype the engine reads it as -- null
   *  outside a field format, or when nothing matched. */
  lands: number | null
  avg_mv: number | null
  archetype: string | null
  /** The deck's MTGA record over the last 7 days, counted in matches as the
   *  deck page's "on MTGA" line counts them (brew-merge M13): a raw record,
   *  never a win rate. Null when the deck played no match in the window. */
  arena: { matches: number; won: number; lost: number } | null
}

export type DecksPayload = Base & {
  decks: DeckSummary[]
}

// ------------------------------------------------------------ /api/corpus
//
// No `_base()` here -- one of the ~20 routes that do not carry it.

/** One role's agreement against the hand baseline. `scored` is false when the
 *  support is under 25 or the baseline predates the role: two ways a score is
 *  not a fact, so `precision`/`recall`/`f1` must not be read without it. */
export type RoleScore = {
  role: string
  count: number
  baseline: number
  support: number
  scored: boolean
  post_baseline: boolean
  precision: number | null
  recall: number | null
  f1: number | null
  fp: number
  fn: number
  definition: string
}

/** One source's refresh record. `last`, `rows` and `detail` come from the
 *  last run that SUCCEEDED; `status` is the LATEST attempt, which can be
 *  "failed" while the data shown is still the older good run. `failure` /
 *  `failed_at` are set only when that latest attempt failed. `failure` is the
 *  engine's reason, for the log -- the page does not print it. */
export type Freshness = {
  source: string
  detail: string
  rows: number
  last: string | null
  status: string
  age_days: number | null
  limit_days: number
  stale: boolean
  failure: string | null
  failed_at: string | null
}

/** Whether the scheduled refreshes are running at all (S17). `stale` is the
 *  server's call -- no successful scheduled job in 36h -- and the page only
 *  prints it. A stopped `cron` service is otherwise silent: every number
 *  keeps rendering, just older than it looks (it was down 2026-09-04..12). */
export type CronHealth = {
  last_ok_at: string | null
  stale: boolean
}

export type CorpusPayload = {
  version: number
  cards: number
  roles: RoleScore[]
  overlap: number
  micro_f1: number | null
  exact: number | null
  freshness: Freshness[]
  cron: CronHealth
}

// -------------------------------------------------------- finding payloads
//
// `finding.payload` is genuinely polymorphic -- its shape follows `kind`, and
// `Finding.svelte` switches on that at runtime. These are the three shapes the
// renderers accept; a type cannot prove the switch picked the right one, so
// that part stays the renderer's job.

/** The band meter. Also the Command Zone's yardstick, where `bare` draws the
 *  band with no needle and `value` is not read. */
export type BandRow = {
  label: string
  /** The role key this band measures, or null for a band that is not a role
   *  ("mana sources", "<Format> size"). The label links to `/corpus/<role>`
   *  only when this is set: it used to link every label, and "mana sources"
   *  opened a page that could only fail (E9). */
  role: string | null
  value: number
  low: number | null
  high: number | null
  status: 'ok' | 'low' | 'high' | string
  magnitude?: Magnitude
}

export type PayloadCard = {
  name: string
  tag?: string
  owned?: boolean
  price?: number
  detail?: string
  note?: string
  /** Upgrades rows only (plans/deck-panel.md B1): the card, so the row can
   *  open it and Add can add it. Absent on a finding's rows. */
  oracle_id?: string
  /** A paired swap's cut, by name and id (B2): Add starts with it chosen. */
  cut?: string
  cut_oracle_id?: string
  /** On a brew: this build took the card out in a kept batch (B3). */
  brew_cut?: { qty: number; at: string }
}

/** What `Finding.svelte` can PROBE before it knows the shape. It tests
 *  `cards`/`rows`/`bullets` for a body, then dispatches on `f.kind` -- and
 *  that switch is what proves which of the three shapes below it really is.
 *  The compiler cannot follow that, so the cast lives at the dispatch, next to
 *  the check that justifies it. */
export type FindingPayload = {
  cards?: PayloadCard[]
  rows?: unknown[]
  bullets?: string[]
  columns?: string[]
  note?: string | null
  [key: string]: unknown
}

export type CardsPayload = { cards: PayloadCard[] }
export type TablePayload = { columns: string[]; rows: (string | number)[][] }
export type BandsPayload = { rows: BandRow[]; note?: string | null }

/** A row for `Shares`, which takes its field names as STRING PROPS
 *  (`valueKey="decks"`). The compiler cannot see which key is read, so the
 *  component coerces once through `lab()`/`val()`; only the fields it reads by
 *  a literal name can be typed here. */
export type ShareRow = {
  kind?: string
  share?: number
  [key: string]: string | number | null | undefined
}

// ------------------------------------------------- a list behind the field
//
// `GET /api/field/list` (plans/field-lists.md): the archetype's most typical
// recent list. `fieldlist.representative` is the source of truth; a field
// renamed there is renamed here, and `test_fieldlist.py` reads this block.

export type FieldListCard = {
  name: string
  /** Null when the name never resolved: shown, not openable. */
  oracle_id: string | null
  quantity: number
  mana_cost: string | null
  /** Fewer than half of the pool's lists play it, in this zone (D3). Never
   *  true when `typical` is false. */
  flex: boolean
}

export type FieldList = {
  format: string
  archetype: string
  /** 14, 30, or null for every list: the first window holding MIN_DECKS. */
  window_days: number | null
  /** Lists in that window. */
  pool: number
  /** pool >= MIN_CARD_DECKS. False: "one of N lists", and no flex marks. */
  typical: boolean
  /** The oldest list's date in the pool, YYYY-MM-DD. */
  since: string | null
  deck: { id: number; player: string | null; event: string | null; date: string
          /** "5-0", "2nd place"; null where results were never published. */
          result: string | null
          url: string | null }
  /** Deck-sheet order: spells by type, lands, then Sideboard. */
  groups: { label: string; n: number; cards: FieldListCard[] }[]
  flex: { main: number; side: number }
}

// ----------------------------------------------------- landing a new deck
//
// `/api/import` returns a summary of what landed, not a `DeckBundle`. Typing
// it as a bundle compiled fine and would have handed the page an object with
// no `deck`, `stats` or `strip` on it. (Build's stream ended on the same shape
// until Build retired, brew-merge Stage B.)

export type LandingResult = {
  deck_id: number
  name: string
  cards: number
  /** Names the resolver could not match -- reported BY NAME, never swallowed. */
  unresolved: string[]
  commander: string | null
  distinct?: number
  /** The audit that ran on landing, so the result can say what it found
   *  rather than just "100 cards" and a link (C5). */
  findings?: { errors: number; warns: number; total: number }
}

// ---------------------------------------------------------------- brew
//
// plans/brew.md. Written in P0 BEFORE the server exists, as the contract P4
// (decksmith/brew.py), P5 (web/app.py) and P6 (pages/Brew.svelte) build
// against. A field changed here is changed in brew.py's docstring too.

/** What a build started from (D6). */
export type BrewSeed = {
  /** `commander` (brew-merge E1): a legal commander, put in the commander
   *  zone at create. */
  kind: 'card' | 'idea' | 'list' | 'archetype' | 'commander'
  text: string
  card?: string
  deck_id?: number
  /** The name of the deck a build started from (the model's `start_from`). */
  deck?: string
  archetype?: string
  /** The pasted list a build started from, once saved as a deck (D45). */
  list?: string
  /** A start whose box held a pasted list: its name before the build had a
   *  better one, and its words without the list (D45). */
  placeholder?: string
  words?: string
}

/** A decklist pasted into a Brew message (plans/brew-import.md D45/D46). The
 *  message's text keeps `⟦list A⟧` where it was; this is what it read as.
 *  `role` is null until the AI places it: `mine` (saved to Decks as `saved`
 *  and started from) or `theirs` (filed in your own field as `field`). */
export type BrewPastedList = {
  label: string
  name: string | null
  main: number
  side: number
  /** Names the engine could not read, as written. */
  unresolved: string[]
  role: 'mine' | 'theirs' | null
  saved: { deck_id: number; name: string } | null
  field: { id: number; name: string } | null
  cards: { name: string; qty: number; zone: string }[]
}

/** `POST /api/brew/read`: what a box's text would read as, before it is sent.
 *  `near` are runs that looked like a list (8+ `qty name` lines) but resolved
 *  under 80%, so they will be sent as words. */
export type BrewListRead = {
  lists: { name: string | null; main: number; side: number; unresolved: string[] }[]
  near: { lines: number; read: number; unresolved: string[] }[]
  /** What the words ask for (brew-merge M6): read by the engine, no AI. */
  reads: BrewReads
}

/** The three readings of the seed card's job (D14): the engine's measured
 *  "cards like it", the model's reading of the text, and the person's own,
 *  which leads. Any can be null while unsaid. */
export type JobReading = {
  card: string | null
  engine: string | null
  model: string | null
  mine: string | null
}

/** A card a win condition rests on (brew-polish item 5). `copies` counts the
 *  main deck; `lost` is null while it is there, and otherwise says why it is
 *  not -- "struck in turn 1", "cut in turn 3", "not in the deck". */
export type WinConCard = { oracle_id: string; name: string; copies: number; lost: string | null }

/** One way the deck wins, with the cards it names. A brew from before
 *  2026-10-08 stored only the sentence; its cards are read from the names in
 *  it, so an old thesis still counts. */
export type WinCon = { text: string; cards: WinConCard[] }

/** The ONE count of the deck's win conditions: cards a win con names, plus
 *  cards filed as a win condition that none names (`filed`). The guide strip,
 *  the thesis and the packages all read it. `p_by_turn` is the engine's
 *  chance of having seen at least one by turns 4, 6 and 8, keyed "4"/"6"/"8". */
export type WinCons = {
  filed: { oracle_id: string; name: string; copies: number }[]
  cards: number
  copies: number
  p_by_turn: Record<string, number>
}

export type Thesis = {
  intent: string | null
  /** In the PATCH body a person sends lines of text (`string[]`); a line
   *  that comes back unchanged keeps its cards. */
  win_cons: WinCon[]
  colours: string | null
  /** Where it sits in the field, or the empty spot it fills. */
  field: string | null
  job: JobReading | null
  notes: string | null
}

export type PackageKind = 'wincon' | 'engine' | 'interaction' | 'cardflow' | 'mana' | 'other'

export type BrewCard = {
  oracle_id: string
  name: string
  mana_cost: string | null
  qty: number
  zone: 'main' | 'side' | 'commander'
  /** The same test the guide's land count uses (`land_sql`). */
  is_land: boolean
  package: string | null
  kind: PackageKind | null
  why: string | null
  /** In a batch that is still pencilled (or reopened): shown with ✎ and strikeable. */
  pencilled: boolean
  batch_id: number | null
  /** Counted as a win condition (WinCons), whatever its package's kind. */
  wincon: boolean
}

export type BrewPackage = { name: string; kind: PackageKind | null; n: number; cards: BrewCard[] }

export type BrewBatchCard = {
  oracle_id: string
  name: string
  qty: number
  /** `commander` since brew-merge E1: a Commander brew can propose its commander. */
  zone: 'main' | 'side' | 'commander'
  package?: string | null
  kind?: PackageKind | null
  why: string
  /** brew-merge E2: the cheapest printing's $ (paper formats) and the card's
   *  Arena rarity (Arena formats), so a batch row shows its cost without a
   *  second fetch. Null when the engine has no price; always sent, on adds
   *  and removes, in the state and the streamed `{"batch"}` (Stage B made
   *  them required). */
  price: number | null
  rarity: string | null
}

export type BrewBatch = {
  id: number
  turn_id: number | null
  at: string
  add: BrewBatchCard[]
  remove: BrewBatchCard[]
  /** Proposed but refused by the engine (unknown name, not legal, over the copy limit), with why. */
  refused: { card: string; reason: string }[]
  struck: { oracle_id: string; zone: string }[]
  status: 'pencilled' | 'kept' | 'reopened'
}

/** An overruled concern with its number (D13). `now` is the metric's current value. */
export type BrewRisk = {
  id: number
  note: string
  metric: string | null
  value: number | null
  worse_if: 'lower' | 'higher' | null
  now: number | null
  raised_at: string
  overruled_at: string | null
  reraised_at: string | null
}

/** A card an answer may name, for linking (brew-polish item 12, D35). */
export type BrewCardRef = { oracle_id: string; name: string }

/** One message for display. Tool calls show as one-line summaries, never raw JSON.
 *  The engine's own re-ask (D30) is stored as a turn row but is never a
 *  message: it does not appear here and does not start a turn. */
export type BrewMessage = {
  id: number
  at: string
  /** `ask` (brew-merge M4): the conversation Ask handed off, drawn as the
   *  "From Ask" block; `text` is its summary, `handoff` what it settled. */
  role: 'user' | 'assistant' | 'ask'
  text: string
  /** Set on an `ask` row only. */
  handoff?: Handoff | null
  /** Set on an `ask` row only: the Ask turns it carried, capped. */
  ask_transcript?: AskTurn[]
  tools: { name: string; summary: string }[]
  batch_id: number | null
  /** The answer describes a change, but the turn made no write even after
   *  the engine asked again (D30). Always false on a person's message. */
  unwritten: boolean
  /** The card names this answer may link (D35): what the turn looked up or
   *  proposed, the current draft, and the win-con cards. Empty on a
   *  person's message -- Brew-only links (D37) never touch what they typed. */
  cards: BrewCardRef[]
  /** The decklists a person's message carried, one per `⟦list X⟧` marker in
   *  `text` (D45). Always empty on an answer. */
  lists: BrewPastedList[]
  /** Field tidy-ups this answer proposed (U6). Always empty on a person's. */
  field_edits: FieldEdit[]
}

/** How far the draft has moved from where it started (D31): its `start`
 *  version (a deck or list start), else its latest checkpoint. Null for a
 *  card or idea start before its first checkpoint. */
export type BrewDrift = {
  /** "start: Historic Azorious Affinity (13 Oct)", "checkpoint: <label> (13
   *  Oct)", or "list applied to Historic Azorious Affinity (14 Oct)". */
  from: string
  /** What `from` is: once a brew is applied, drift reads from the list it
   *  applied (brew-apply D41), and the chip says "since you applied". */
  kind: 'start' | 'applied' | 'checkpoint'
  /** The larger of copies in and copies out, main deck and sideboard: a
   *  straight swap of 15 for 15 (+15 −15) is "15 changed", not 30. */
  changed: number
  in: { name: string; qty: number; zone: 'main' | 'side' | 'commander' }[]
  out: { name: string; qty: number; zone: 'main' | 'side' | 'commander' }[]
}

/** The guide strip, read off the deck's own state; never a gate (D5). */
export type BrewGuide = {
  thesis: boolean
  /** WinCons' count: conditions (D34), distinct cards, and copies in the
   *  main deck -- "4 win cons · 8 cards" is `conditions` and `cards`. */
  win_cons: { conditions: number; cards: number; copies: number }
  core: { cards: number; packages: number }
  main: number
  side: number
  lands: number
  size: number
  sideboard: number
  drift: BrewDrift | null
}

export type Wildcards = { mythic: number; rare: number; uncommon: number; common: number; unknown: number }

export type BrewState = Base & {
  deck: { id: number; name: string; format: string; archetype: string | null }
  /** The deck this brew came from, while it exists: Apply's target (D38). */
  original: DeckRef | null
  bo: 1 | 3
  effort: 'low' | 'medium' | 'high'
  status: 'draft' | 'done'
  seed: BrewSeed | null
  thesis: Thesis
  wincons: WinCons
  packages: BrewPackage[]
  batches: BrewBatch[]
  risks: BrewRisk[]
  messages: BrewMessage[]
  /** Retires in Stage B: the workspace reads `strip` (brew-merge M8). */
  guide: BrewGuide
  /** Which rules this brew follows (M1), from `formats.get(deck.format)`. */
  frame: BrewFrame
  /** 0-2 cards (2 only for a Partner or Background pair); [] on 60-card. */
  commander: BrewCommander[]
  /** Commander only: the pod's $ budget; null is "no budget", not $0. */
  budget: number | null
  /** Commander only. `target` is `deck.target_bracket`; `detected` is
   *  `audit.bracket_label` of the draft as it stands ("1-2", "3", ...). */
  bracket: { target: number | null; detected: string | null } | null
  prefer_owned: boolean
  /** The numbers the strip shows, chosen by the ENGINE per frame (M8). */
  strip: BrewStrip
  /** Slots still empty: deck size less main and commander, kept and
   *  pencilled. Build the rest shows while it is above 0 (M2). */
  empty: number
  /** brew-merge E2: the drawer's band chips, the deck's roles against the
   *  population it is measured with (Commander: Command Zone's bands; 60-card:
   *  the archetype's ranges where it has one). Empty when nothing is reliable. */
  bands: BrewBand[]
  /** Whose numbers the bands are: "198 Commander precons for mana, and 814
   *  player decks for avg cost, salt and tutors". Null with no bands. */
  bands_source: string | null
  /** Sideboard (Bo3) or wishboard (Bo1) copies; 0 on Commander. Replaces
   *  `guide.side` (Settings' Bo3->Bo1 question) before `guide` retires. */
  side: number
  /** Commander with `prefer_owned`: how many draft cards the member owns. */
  owned: number | null
  /** Arena formats only (Historic); null for paper formats, which show `price`.
   *  The WHOLE draft's cost, as if nothing were owned: kept because the
   *  engine's `measure.wildcards` keys are stored in risk metrics (D13). */
  wildcards: Wildcards | null
  /** D58: what the draft still needs crafted, after what the player is known
   *  to own. Arena formats only; null for paper formats. */
  bill: CraftBill | null
  price: number | null
}

export type BrewSummary = {
  deck_id: number
  name: string
  format: string
  status: 'draft' | 'done'
  main: number
  updated_at: string
  /** brew-merge: so a row can say "Commander · 63 of 100". */
  frame: BrewFrame
  bo: 1 | 3 | null
  /** Main plus commander, against `size`. */
  count: number
  size: number
}

export type DeckVersion = {
  id: number
  at: string
  /** `start`: the cards a deck or list start brought in (D31). `applied`: a
   *  brew's own list as Apply sent it to its original (brew-apply D41); the
   *  original keeps what Apply overwrote as a `replace`. */
  reason: 'replace' | 'checkpoint' | 'manual' | 'start' | 'applied'
  label: string | null
  cards: number
}

export type CompareCard = { name: string; qty: number; zone: string }

/** What Apply would do, or did (brew-apply D38-D41): `GET /api/brew/{id}/apply`,
 *  and `apply` on the POST's BrewState. */
export type BrewApply = {
  original: DeckRef
  /** Null on Commander, which has no Bo1/Bo3 and no sideboard line. */
  bo: 1 | 3 | null
  /** Does Apply write the sideboard? Always for Bo3; for Bo1 only when the
   *  brew holds a wishboard (D53), else the original's stays as it is (D40). */
  side: boolean
  applied: boolean
  /** The original now against the brew, in the zones Apply writes: main and
   *  side when `side`, main only otherwise. */
  changes: { in: CompareCard[]; out: CompareCard[] }
  /** Slots that change: the larger of copies in and copies out. */
  changed: number
  /** Copies still pencilled. Apply keeps them (D39, changed 2026-10-14). */
  pencilled: number
  waiting: { sign: '+' | '-'; name: string; qty: number; zone: 'main' | 'side' | 'commander' }[]
  /** Set when the original moved since the brew last matched it: `in`/`out`
   *  are what moved THERE, which Apply would undo. `from` is null when the
   *  brew has no base to check against. */
  conflict: { from: string | null; in: CompareCard[]; out: CompareCard[] } | null
}

/** D26. `measures` walks the same keys as the engine's `measure`, so a risk's metric means the same here. */
export type Comparison = {
  a: { ref: string; name: string; at: string | null }
  b: { ref: string; name: string; at: string | null }
  cards: { in: CompareCard[]; out: CompareCard[] }
  measures: { metric: string; a: number | null; b: number | null; delta: number | null }[]
}

// ------------------------------------------------------------------ MTGA log
// plans/brew-import.md D50, D51, D55-D59. The log is uploaded on the Brew page
// (D59), read, and thrown away; what is kept is in the member's own file.
// Card ids are Arena's; every name here is already resolved server-side.

export type WildcardCounts = { mythic: number; rare: number; uncommon: number; common: number }

/** Wildcards on hand, from the latest upload (O5). Dated: it moves every session. */
export type MtgaInventory = WildcardCounts & { gems: number | null; gold: number | null; at: string }

/** D58: the bill split into owned and to-craft. A card counts as owned up to
 *  the most copies any ONE of the player's other Historic / Pioneer / Modern
 *  decks, or any list MTGA played, holds. Cards an Apply wrote into a deck do
 *  not count until a log shows them played. So `to_craft` is an upper bound,
 *  and the page says "at most". */
export type CraftBill = {
  to_craft: Wildcards
  /** Card by card, so it can be acquired: never dropped from the draft (D16).
   *  Only cards with `need` > 0, rarest first. Basic lands never appear. */
  cards: { name: string; rarity: 'mythic' | 'rare' | 'uncommon' | 'common' | null;
           in_draft: number; owned: number; need: number }[]
  /** Copies in the draft counted as owned, for "48 of 60 owned". */
  owned_copies: number
  draft_copies: number
  /** Null before the first upload. */
  on_hand: MtgaInventory | null
}

/** One match on the deck page's list (newest first, at most 20). */
export type MtgaMatch = {
  match_id: string
  played_at: string | null
  bo: 1 | 3
  won: boolean | null
  /** Game one's: null when the log never said. */
  on_play: boolean | null
  turns: number
  /** The version label MTGA's list equals ("before applying …"), or null for
   *  the deck's current list. */
  version_label: string | null
  /** The opponent's placed name, "Unplaced", or null when they showed nothing. */
  opponent: string | null
  /** What they showed, names, a floor and not a count. */
  opp_cards: string[]
}

export type DeckMtga = {
  matches: number
  games: number
  /** MATCHES won and lost, not games (`games` counts games). */
  wins: number
  losses: number
  /** A GAME win rate, only from `min_games` games (D57, the MIN_DECKS
   *  posture); else null. */
  win_rate: number | null
  reliable: boolean
  min_games: number
  on_play: { games: number; wins: number }
  on_draw: { games: number; wins: number }
  /** One row per version MTGA played, the current list as `current: true`. */
  versions: { version_id: number | null; current: boolean; exact: boolean; label: string | null;
              at: string | null; matches: number; games: number; wins: number; losses: number }[]
  /** Set when the list MTGA played most recently is NOT this deck's current
   *  list: "MTGA still has the list from before your Apply". */
  behind: { label: string; at: string | null } | null
  recent: MtgaMatch[]
}

/** `POST /api/mtga/log` body. The page reads each file's TEXT and sends it as
 *  JSON (no multipart: no new dependency). Several files at once. */
export type MtgaLogBody = { files: { name: string; text: string }[] }

/** `POST /api/mtga/log` answer: what one upload added. */
export type MtgaUpload = {
  /** Matches new to this member's file, and ones already there (keyed on
   *  MTGA's match id, so a second upload of the same file adds nothing). */
  added: number
  already: number
  /** Matches the log ended in the middle of: the next upload completes them. */
  unfinished: number
  /** Games given a turn-by-turn record by this upload (plans/game-memory.md
   *  B1), new matches or ones already here that had none. 0 when Detailed
   *  Logs was off. */
  recorded: number
  record: { won: number; lost: number; unknown: number }
  matches: { match_id: string; played_at: string | null; format: string | null; bo: 1 | 3;
             won: boolean | null; deck_name: string | null;
             deck: { deck_id: number; name: string; version_label: string | null; exact: boolean } | null;
             opponent: string | null }[]
  /** D51: lists MTGA played or saved that are not in Decks. "Bring in" posts
   *  `text` (a decklist) to the existing `/api/import`: nothing is imported
   *  without that press. */
  bring_in: { arena_id: string; name: string; format: string | null; main: number; text: string;
              closest: { deck_id: number; name: string; common: number } | null }[]
  /** Opponents no list placed: named once with `POST /api/mtga/opponent/{field_id}`. */
  unplaced: MtgaUnplaced[]
  /** Card ids no source names yet; they heal on a later refresh (D55). */
  unread: number
  inventory: MtgaInventory | null
  /** True when this log is from a different MTGA account than earlier ones. */
  account_changed: boolean
  /** Plain-language problems, e.g. no game data because Detailed Logs is off,
   *  or a file that is not an MTGA log. Empty when all went well. */
  warnings: string[]
}

/** An opponent no list placed, with the match it came from (U6): named by
 *  remembering the game, so the date, your deck and the result travel with it. */
export type MtgaUnplaced = { field_id: number; played_at: string | null; cards: string[]; shown: ShownCard[]; format: string | null; won: boolean | null; bo: number | null; deck: { deck_id: number; name: string } | null; deck_name: string | null }

/** A card an opponent showed, or one of a build's key cards, with the scan the
 *  card viewer shows (plans/opponents.md D2: named by sight, not by name). */
export type ShownCard = { oracle_id: string; name: string; image: string | null }

/** Matches against a deck: counts only, never a rate (one or two a deck). */
export type OpponentTally = { faced: number; won: number; lost: number }

/** One build of a named deck (O3): the same plan, a different list. `label`
 *  is the member's name for it (D4); without one, `own` -- the cards only this
 *  build has shown -- stands in. */
export type OpponentBuild = {
  id: number
  label: string | null
  own: string[]
  source: 'said' | 'paste'
  cards: ShownCard[]
  faced: number
  won: number
  lost: number
}

/** One deck faced (`GET /api/mtga/opponents`). `by` is who put the name on
 *  it: the member (it has builds) or Whetstone (a tournament list matched,
 *  and `seen` is what it showed). `ids` are its builds' field ids, the first
 *  the one rename/merge/forget act through. `unsettled`: with two builds or
 *  more, the matches no build was settled for (D5). */
export type OpponentDeck = {
  name: string
  faced: number
  won: number
  lost: number
  by: 'you' | 'whetstone'
  ids: number[]
  builds: OpponentBuild[]
  unsettled: OpponentTally | null
  seen: ShownCard[]
}

export type OpponentsFormat = {
  format: string
  matches: number
  won: number
  first_at: string | null
  last_at: string | null
  decks: OpponentDeck[]
  /** Matches where they showed nothing that could be named. */
  unnamed: OpponentTally
  /** Opponents the member marked "Don't know": listed nowhere, still counted. */
  dropped: number
}

/** `GET /api/mtga/opponents`: the Match log's Opponents (plans/opponents.md). */
export type MtgaOpponents = { formats: OpponentsFormat[] }

/** `GET /api/mtga`: the Brew page's line under "Add your MTGA log". */
export type MtgaStatus = {
  last: { at: string; added: number } | null
  matches: number
  record: { won: number; lost: number }
  unplaced: MtgaUnplaced[]
  /** Every opponent still to name -- `unplaced` is the newest ten. */
  to_name: number
  inventory: MtgaInventory | null
}

/** One game on the Match log (plans/game-memory.md B2). Every game of every
 *  match is listed; `recorded` says whether it can be opened turn by turn
 *  (no for games uploaded before records, or played with Detailed Logs off). */
export type ArenaGameHead = {
  match_id: string
  /** The game's number in its match: 1, or 2-3 in best-of-three. */
  n: number
  played_at: string | null
  format: string | null
  bo: number
  /** MTGA's name for the deck you played, and the deck here it matched. */
  deck_name: string | null
  deck: { deck_id: number; name: string } | null
  /** Which deck the game counts for on "How you're playing": `deck:<id>` when
   *  it matched a deck here, else `name:<MTGA name>` (B2b; a name alone once
   *  folded a different 60 into Affinity). */
  group: string
  /** The deck you faced, once named; null for one not named yet. */
  opponent: string | null
  won: boolean | null
  on_play: boolean | null
  turns: number | null
  mulligans: number
  recorded: boolean
  /** False when the record has a gap (a turn it couldn't follow). */
  complete: boolean | null
  /** How the game ended ('concede', 'game', ...), and who conceded. */
  ended: string | null
  conceded: 'you' | 'them' | null
}

/** `GET /api/arena/games[?deck=]`. */
export type ArenaGames = {
  games: ArenaGameHead[]
  /** The deck `?deck=` asked for, or null. */
  deck: { deck_id: number; name: string } | null
  recorded: number
}

/** A card in a game. `oracle_id` is null for a card the corpus can't name
 *  yet, whose `name` is then MTGA's own or `#<id>`. */
export type ArenaCard = { name: string; oracle_id: string | null }

/** One thing that happened. `held` / `stuck` split what you could still have
 *  cast as you passed: held is an instant or flash card (a choice), stuck is
 *  sorcery speed; `unused` when the card's speed isn't known. `seen` is a card
 *  their hand showed; `took` the one you chose from it. `card` is null for a
 *  card you couldn't see (their draws). */
export type ArenaEvent = {
  who: 'you' | 'them' | '?'
  kind: string
  card: ArenaCard | null
  zone: string | null
  mana: number | null
  /** Combat and what things did to each other (record format 2, game-memory
   *  B1b, D26-D29). Kinds: `attack` (card attacked; target is a planeswalker,
   *  or null when it attacked the player `target_who`), `block` (card blocked
   *  `target`), `combat_damage` / `damage` (card dealt `amount` to `target`, or
   *  to the player `target_who` when target is null), `target` (a spell or an
   *  ability of `card` targeted `target` or the player), `activate` (a
   *  planeswalker used the ability costing `amount` loyalty, +1 or -2),
   *  `life` (the player `who` gained or lost `amount` life because of `card`,
   *  beyond damage). On a removal (`destroy`, `exile`, `sacrifice`, `died`,
   *  ...) `cause` is what did it. All null on a format-1 record. A token is
   *  named from its creature types ("Elf Warrior token"), oracle_id null. */
  target: ArenaCard | null
  target_who: 'you' | 'them' | null
  amount: number | null
  cause: ArenaCard | null
}

/** One turn. `lands` / `lands_left` / `hand` are yours, on your turns only:
 *  lands at the start of your main phase, untapped as the turn ended. */
export type ArenaTurn = {
  turn: number
  whose: 'you' | 'them' | '?'
  life_you: number | null
  life_them: number | null
  lands: number | null
  lands_left: number | null
  spent_you: number
  spent_them: number
  hand: ArenaCard[] | null
  events: ArenaEvent[]
  /** Null on a record older than format 3, which never read the board. */
  board: ArenaPermanent[] | null
}

/** One permanent as a turn's first main phase began (record 3, game-memory D30). */
export type ArenaPermanent = {
  who: 'you' | 'them' | '?'
  card: ArenaCard | null
  types: string
  power: number | null
  toughness: number | null
  loyalty: number | null
  tapped: boolean
  token: boolean
}

/** `GET /api/arena/game/{match_id}/{n}`: one game, turn by turn. */
export type ArenaGame = ArenaGameHead & {
  /** The record's format version. */
  record: number
  /** The checks this record failed; empty when every turn was followed. */
  gaps: string[]
  life_you: number | null
  life_them: number | null
  /** The hand you kept, before any card went to the bottom. */
  opening: ArenaCard[] | null
  keeps: string[]
  turn_rows: ArenaTurn[]
  /** The kept review (B3, D13), or null before the first press. */
  review: ArenaReview | null
  /** Whether a review can be asked for at all (`advisor.available()`). */
  llm: boolean
}

/** A game's review, kept with it; "review again" replaces it (D13). `text`
 *  is the model's words in the fixed sections of D23. */
export type ArenaReview = { text: string; at: string; model: string | null }

/** A W–L with its win %: the % is null with no results. Shown at any count
 *  since D16, always beside its n. */
export type ArenaWL = { won: number; lost: number; pct: number | null }

/** One match on a deck's trend (D21): the running record after it, and the
 *  cards that changed since the match before, when the 60 changed. */
export type ArenaTrendPoint = {
  /** `match_id:n`, the game the point opens. */
  game: string
  at: string | null
  won: boolean
  opponent: string | null
  won_so_far: number
  lost_so_far: number
  pct: number | null
  /** "+1 Path to Exile", "−1 Hallowed Fountain"; null when the 60 didn't change. */
  change: string[] | null
}

/** A count from the turn-by-turn records, and the games behind it (D19). */
export type ArenaCount = { count: number; games: string[] }

/** One deck's "How you're playing" (B2b, D16–D21), or all decks together
 *  (`key: '*'`). The record and trend count matches; play/draw, mulligans and
 *  `ends` count games. */
export type ArenaDeckStats = {
  /** `deck:<id>`, `name:<MTGA name>` or `*`. */
  key: string
  label: string
  deck_id: number | null
  matches: number
  games: number
  /** Games with a turn-by-turn record. */
  recorded: number
  last_at: string | null
  record: ArenaWL
  play: ArenaWL & { games: number }
  draw: ArenaWL & { games: number }
  /** Games with at least one mulligan, and how they went. */
  mulligans: ArenaWL & { games: number }
  /** The last ten matches, oldest first. */
  last10: { game: string; at: string | null; won: boolean | null; opponent: string | null }[]
  trend: ArenaTrendPoint[]
  /** When each game ended, for "When games end" (D20). */
  ends: { game: string; at: string | null; turns: number; won: boolean;
          conceded: 'you' | 'them' | null; opponent: string | null; recorded: boolean }[]
  counts: {
    stuck: ArenaCount
    held: ArenaCount
    took: ArenaCount & { picks: { game: string; at: string | null; turn: number;
                                  card: ArenaCard; opponent: string | null }[] }
  }
}

/** `GET /api/arena/stats`. `decks` newest first; a deck gets a button from
 *  `min_deck_matches` matches. `pick` is the deck played last that has one
 *  (D18), or '*'. */
export type ArenaStats = {
  decks: ArenaDeckStats[]
  all: ArenaDeckStats | null
  pick: string
  min_deck_matches: number
  min_games: number
}

/** `POST /api/mtga/opponent/{field_id}` body and answer. Naming one also places
 *  later matches whose cards fit it (D56). */
/** `build`: "new", or one of the name's builds (O3); `label` names a new build (D4). */
export type MtgaNameBody = { name: string; build?: 'new' | number; label?: string }
export type MtgaNamed = { field_id: number; name: string; placed: number; build: number; new_build: boolean }
/** `POST /api/mtga/opponent/{field_id}/drop`: "Don't know" (U6). */
export type MtgaDropped = { field_id: number; dropped: boolean }

/** `GET /api/field`: one of the member's pasted or named decks (U6). `cards`
 *  is a pasted list's main-deck count; a named deck has `key_cards`. */
export type FieldEntry = {
  id: number
  format: string
  name: string
  source: 'said' | 'paste'
  seen: string
  mentions: number
  /** MTGA log matches filed under this name. */
  matches: number
  key_cards: string[]
  cards: number | null
  /** This build's own name (O3, D4), if it has one. */
  build: string | null
  /** How many builds its name has. */
  builds: number
}

/** A tidy-up of the field a Brew turn PROPOSED (U6, the `field_edit` event
 *  and `BrewMessage.field_edits`). Applied only when the member presses it,
 *  through `/api/field`. `stale` once the field no longer holds what it was
 *  about -- pressed already, or tidied by hand since. */
export type FieldEdit = {
  action: 'rename' | 'merge' | 'forget'
  ids: number[]
  names: string[]
  name: string | null
  format: string
  text: string
  stale: boolean
}

// ---------------------------------------------------------------- brew merge
//
// plans/brew-merge-build.md, Stage 0 (2026-11-05): the contract lanes E, K,
// U1, U2 and F build against. Written BEFORE the server, like brew.md's P0. A
// shape changed here is changed in the engine's docstring too, and only by the
// lead.

/** M1: the format decides the rules. `commander` for any format whose
 *  `formats.Format.has_commander` (Commander, Brawl). */
export type BrewFrame = 'commander' | 'constructed'

export type BrewCommander = { oracle_id: string; name: string; identity: string[] }

/** One number on the workspace strip (M8). The engine picks and orders them
 *  per frame -- Commander: count, lands, waiting, bill, bracket; 60-card:
 *  count, lands, win cons, side or wishboard, wildcards or bill -- so the
 *  page renders the list and never decides what a frame shows. */
export type BrewStripItem = {
  key: 'count' | 'lands' | 'waiting' | 'wincons' | 'side' | 'bill' | 'wildcards' | 'bracket' | 'drift'
  /** The words around the number: "lands", "waiting", "bracket". */
  label: string
  /** As shown, already formatted: "63", "$68", "8M 16R", "2". */
  value: string
  /** "100", "$100": drawn as "63 of 100". */
  of?: string | null
  /** warn: pencilled cards waiting, or over a hard limit's soft side (M9);
   *  low / high: under or over a band, as the band chips colour them. */
  tone?: 'warn' | 'low' | 'high' | null
}
export type BrewStrip = BrewStripItem[]

/** `/api/brew/read`'s reading of the WORDS in the box (M6). `sure` is false
 *  when two formats are named, or none and no commander; the line then says
 *  "Format: not sure yet" and the AI asks. `said` is the words it read. */
export type BrewReads = {
  format: string | null
  frame: BrewFrame | null
  bo: 1 | 3 | null
  commander: { name: string; identity: string[] } | null
  /** brew-merge E2: a short name that fits more than one legal commander
   *  ("Krenko": Mob Boss, Tin Street Kingpin) is NOT guessed -- `commander`
   *  stays null and these are the choices, for the line to ask. */
  commander_options: { name: string; identity: string[] }[]
  budget: number | null
  sure: boolean
  said: string[]
}

export type CardQty = { name: string; qty: number }

/** What Ask settled before handing off (M4), from its `handoff` tool:
 *  `agreed` becomes the brew's first batch; `said` and `readings` ride in its
 *  context. Streamed as `{"handoff": Handoff}` on Ask's stream only. */
export type Handoff = {
  summary: string
  agreed: { add: CardQty[]; remove: CardQty[] }
  said: string[]
  readings: string[]
}

/** One Ask message, as `askbus` holds it, sent with a handoff. */
export type AskTurn = { role: 'user' | 'assistant'; content: string }

/** `GET /api/field/{fmt}/record` (M7): the decks a member faced on MTGA and
 *  how they did, the log + "said" twins of one name counted once. */
export type FieldRecord = {
  format: string
  matches: number
  won: number
  first_at: string | null
  last_at: string | null
  decks: { name: string; faced: number; won: number; lost: number }[]
  unnamed: { faced: number; won: number; lost: number }
}

/** One band chip in the drawer (brew-merge E2), as Command Zone colours its
 *  cells: blue below the band, amber above, plain inside. */
export type BrewBand = {
  key: string
  label: string
  value: number
  low: number
  high: number
  status: 'low' | 'in' | 'high'
}

// ------------------------------------------------------------------ notes
// plans/game-memory.md B4 (D30-D36): a claim from a kept review, and the
// engine's count of it. The model writes the sentence and the query; every
// number here is the engine's.

/** What the engine made of a note's rows the last time it ran them. `unit` is
 *  what one row is: a game, or a turn of a game. `games` counts the games it
 *  applies in (D6's thresholds count games); `units` and `held` count rows.
 *  `older` is the deck's games whose record is too old for what the note reads
 *  (no combat or no board). `new` is the same tally over games played after
 *  the note was written. `applies_in` / `held_in` are "match/game" keys.
 *  A count that stopped working is `{error}` alone. */
export type ArenaNoteCount = {
  error?: string
  unit: 'game' | 'turn'
  needs: number
  deck_games: number
  counted_games: number
  older: number
  games: number
  units: number
  held: number
  held_games: number
  new: { games: number; units: number; held: number; held_games: number }
  applies_in: string[]
  held_in: string[]
}

/** The note's standing, in the plain words the page shows (D35). */
export type ArenaNoteStanding = 'proposed' | 'rejected' | 'waiting' | 'hunch' | 'finding'
  | 'held up' | 'retired' | 'broken' | 'dismissed'

export type ArenaNote = {
  id: number
  /** `arenagame.group_key`: the deck the note counts. */
  deck: string
  at: string
  /** The review it came from. */
  from: { match_id: string; n: number } | null
  claim: string
  query: string
  cards: string[]
  writer: string | null
  /** The model side (proposed / checked / rejected) or Chris's (dismissed). */
  status: 'proposed' | 'checked' | 'rejected' | 'dismissed'
  /** The checker's one line. */
  verdict: string | null
  reviewer: string | null
  count: ArenaNoteCount | null
  counted_at: string | null
  standing: ArenaNoteStanding
  /** Why it stands there, in a sentence. */
  why: string
  /** Brew and Ask see this note (game-memory B5): a checked note with a count
   *  behind it, or a retired one (as "didn't hold"), on a deck in Decks. */
  recalled: boolean
  /** Whether Brew and Ask use it, or what it waits on, in a sentence (K3 a). */
  recall: string
}

/** `GET /api/arena/notes`, and what the note actions answer with. `llm`: an
 *  AI is configured, so notes can be made and checked (graceful absence). */
export type ArenaNotes = { notes: ArenaNote[]; llm: boolean }

/** `POST /api/arena/game/{match_id}/{n}/notes`: the deck's notes, plus which
 *  were made from this review. `new` false: they were made by an earlier
 *  press, and no model was called. */
export type ArenaNotesMade = ArenaNotes & { made: number[]; new: boolean; errors: string[] }
