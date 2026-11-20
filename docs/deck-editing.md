# Deck editing

How a deck gets into Whetstone, changes, and leaves, and what each write sets
off (an audit, a run, a new `deck.updated_at`). The vocabulary is the point: on
2026-09-12 the editor could only say *one copy, into `main`*. A 4-of took 8
clicks and 4 re-audits to cut, the commander could not change, a swap audited
a 99-card deck, and a re-pasted list made a second deck (two "Aurelia"s).

Last verified against the code: 2026-11-20 (where it changed since
2026-09-15: how decks get in, stale findings, versions, ManaBox)

Every route here needs a session. A member's decks live in their own SQLite
file (`data/db/users/<name>.sqlite`), and deck ids are per file: another
member's id answers 404, never with their deck.

## Getting a deck in

Paste (the Import dialog, `POST /api/import {name, format, decklist}`, opened
from Decks' *Import a deck* or `/brew?import`), scan (`/api/scan/land`,
commander marked `*CMDR*`) and a Sideboard field list's Import
(`POST /api/field/list/{id}/import`, the list's own format) all create a deck
through `edit.import_text`. Brew makes its own deck at the first turn
(`brew.create`, `source='brew'`). The one-shot builder landed through
`import_text` too, as `source='llm'`, until it retired on 2026-11-05. A
ManaBox CSV is CLI only.

| Pasted | Read as |
|---|---|
| `4 Lightning Bolt`, `4x …`, `4 x …`, `4X …`, tab-separated | 4 copies |
| `Lightning Bolt` | 1 copy |
| `1 Sol Ring (C21) 125`, `1 Sol Ring (PLST) C21-125` | printing suffix stripped |
| `… *F*`, `… [Ramp]`, `… # note` | foil marker, category tag, comment stripped (the tag is read for a zone first) |
| `… [Maybeboard{noDeck}]`, `… [Sideboard]`, `… [Commander]` | Archidekt category tags → zone `maybe` · `side` · `commander` |
| `1 Sol Ring (C21) 125★` | `★` collector numbers (Arena special printings) |
| lines starting `#` or `//`, blank lines | skipped |
| `SB: 2 Rest in Peace` | zone `side` (MTGO) |
| `1 Kodama of the East Tree *CMDR*` (any case) | zone `commander`, in any section |
| `Commander(s)` · `Deck`/`Main`/`Mainboard`/`Maindeck` · `Sideboard`/`Side` · `Maybeboard`/`Maybe`/`Considering` | headers for `commander` · `main` · `side` · `maybe` (any case, optional `:`) |
| `About` | header; its lines are metadata, not cards |

Lines before any header go to `main`; repeats in a zone are summed. `main` and
`commander` count toward size, `side` is described but unmeasured, `maybe`
counts toward nothing. Sections, stripping and `About` are tested in
`tests/test_import_text.py`; other rows checked via `parse_decklist` 2026-09-15.

**Unresolved lines are reported, not fatal.** `resolve_entries` calls
`names.resolve_in` -- exact names first, then faces of joined names, then
English `printed_name`, then folded spellings. A key claimed by more than one
card resolves to NOTHING rather than to a coin flip: `Fire` is the front of both
`Fire // Ice` and `Start // Fire`, so `1 Fire` is now an unresolved line (9 keys
were ambiguous like that on 2026-09-15). Anything unresolved is left out and named, "because
a 99-card deck with one typo should arrive as 99 cards and one named
complaint". No card lines at all is a 400. The response (`deck_id`, `name`,
`cards`, `unresolved`, `commander`, finding counts) comes after the audit ran.

**Auto-naming** (blank name, `web/app.py` `_import_deck`) tries an Arena `About`
block's `Name` line, then the commander's short name ("Aurelia", as the pod
says it), then the full commander name if that is taken, and only then a
`unique_deck_name` number. Three identical pastes land as `Aurelia`,
`Aurelia, Exemplar of Justice`, `Aurelia, Exemplar of Justice (2)` (tested).

**The non-playable trap.** Tokens, emblems, Jumpstart dividers (`front_card`),
art cards (`art_series`), planes, schemes and vanguards carry a real card's
name but are not cards (`metagame._NOT_PLAYABLE`, a list that has been
incomplete three times). Such a line resolves cleanly, so the import reports
nothing, and the deck gets the wrong type, mana value, legality and price.
Before `edit.py` applied the list (2026-09-12), 45 names landed on a token:
"Ajani's Pridemate" arrived as a costless `Token Creature`. Deck 193 held an
art card where Needleverge Pathway belonged, 36 lands against a real 37 in a
37–39 band, so a fine deck read `below`. The list now guards `search`,
`resolve_entries` and `_card` (the write guard, which also refuses a raw
`oracle_id` sent in a request). A test in `tests/test_edit.py` asserts no deck
holds one; it will fail when the next product layout lands.

Tournament rows keep the typed name raw (`meta_deck_card.card_name`) so they
can be re-resolved later; `deck_card` keeps only `oracle_id`.
`edit.reresolve_deck_cards()` repairs a bad row anyway, since its own name is
the real card's name, and merges it into any existing row.

## Changing a deck

| UI | Route (`/api/deck/{id}/…`) | Notes |
|---|---|---|
| `+` in a row's `− n +` stepper | `POST cards?oracle_id=&zone=&qty=` | one copy into that row's zone |
| `−` | `POST cards/remove?oracle_id=&zone=&qty=` | at once while copies remain; the last copy asks `remove?` for 4s |
| Add a card (search) | `GET search?q=`, then `POST cards` | always into `main` |
| `⇄`, then the Swap dialog | `POST cards/swap?out=&into=&zone=&qty=` | one call, one audit, same zone |
| `rename` | `POST rename?name=` | Enter or blur saves, Esc cancels; no audit |
| archetype `change` / `set it` | `POST archetype?archetype=` | `""` returns to the auto match; audits |
| Delete deck (two clicks) | `DELETE /api/deck/{id}` | returns `{deck_id, name, cards}` |

`zone` is one of the four zones and defaults to `main`; not sending it was the
whole commander bug. `qty` outside 1–999 is a 422. The engine answers 400 for
an unknown zone, an unknown or non-playable card, a card not in the deck, too
few copies, or swapping a card for itself. A deck outside your file is a 404.

**Every edit returns the whole re-audited bundle**, the same payload as
`GET /api/deck/{id}`. `_mutate` writes, audits and persists first, and the
client swaps in everything rather than patching fields, so the strip, curve,
findings and run diff never disagree. Rename returns it without an audit,
since nothing measured depends on a name.

**Changing the commander** is `⇄` on the commander row. A swap keeps its zone,
so it is the only browser path to a new commander. On deck 196, Meren →
Atraxa → Meren read 100 cards at every step. Swap is one route because
`_mutate` audits per call, and remove-then-add would measure a 99-card deck.
Both cards are checked before the cut. The picker is not limited to legal
commanders; colour identity is reported (`COLOR_IDENTITY`), not enforced.
Declaring an archetype is a 400 for Commander/Brawl decks and for names the
field lacks, since no decks means no band. No row control moves a card between
zones, adds a new card to `side` or `maybe`, or fills an *empty* command
zone. Update from list does all three.

## Update from list vs import

`/api/import` only creates, so re-pasting made a second deck (decks 193 and 195
are both "Aurelia"). With **no undo anywhere in this app**, updating takes two
steps, from a dialog that opens holding the deck's own export.

1. **Preview changes** (`POST paste/preview {decklist}`) writes nothing. It returns
   `add`/`cut`/`change` rows `{oracle_id, name, zone, was, now}`, `unresolved` and counts.
2. **Apply N changes**, `POST paste`, returns `{deck: <bundle>, applied: <diff>}`.

Apply resolves the text again rather than trusting the preview, and the
dialog drops a shown diff on any keystroke. One commit saves the old list as a
`replace` version (`versions.snapshot`, since 2026-10-08; not when nothing
changes or the deck was empty), deletes every `deck_card` row and inserts the
list, then one audit runs. Id, name, format, archetype, `created_at` and run
history are kept; zones come from the headers. A version can be compared
against (`/compare`) but not restored: there is still no undo.
A list where nothing resolves is refused whole, or 100 misspelled lines would
empty the deck. The preview names unresolved lines "would be dropped",
because on a replace a silent typo is a cut nobody asked for.

## Export

`GET /api/deck/{id}/export` is `text/plain` (`inline`, `<ascii-slug>.txt`), so
the URL opens as a readable list. The dialog fetches it, never rebuilding it in
TypeScript where a second copy would drift, and copies via `execCommand`
because `navigator.clipboard` is missing over plain HTTP. `format_decklist`
writes `<qty> <name>` lines, alphabetical per section so exports diff
cleanly. `Commander`/`Deck`/`Sideboard`/`Maybeboard` headers appear only when
more than one zone is used. There are no printing suffixes and no `About`
block, so a re-imported export is named after its commander.

**Round trip.** The export writes exactly the headers `parse_decklist` reads.
Three tests hold that: `test_export_round_trips_through_the_parser`,
`test_export_serves_text_a_paste_box_can_read` and
`test_pasting_a_decks_own_export_changes_nothing`, the canary, since drift
would make every Update from list diff suspect. Only this app's parser is
under test; Moxfield, Archidekt, Arena and MTGGoldfish are docstring targets.

**Delete** is a `DELETE`, so no stray form or prefetch can reach it.
`deck_card`, `finding` and `deck_run` cascade. Ids are never reused: without
`AUTOINCREMENT`, deleted deck 199's replacement came back as 199 and showed
the dead deck's Ask chat, so `create_deck` draws from `user_meta.deck_seq`.

## Audits, runs and `updated_at`

**Writes audit; reads never do.** Card edits, paste, scan, import and archetype
changes call `audit.audit` + `audit.persist` before responding; "Check deck
again" (`POST /api/deck/{id}/audit`) audits without a change. `persist` always
inserts a `deck_run` row first: a clean audit writes no findings, and runs
derived from `finding` once left a fixed deck showing its old ones. Anything
listing or diffing runs reads `deck_run`. Each stepper press is a run.

**`updated_at`** comes from three `AFTER INSERT/UPDATE/DELETE` triggers on
`deck_card` (`db._USER_TRIGGERS`), not a helper to remember: nine write paths
in six modules touch `deck_card` (a test covers raw SQL). `create_deck`,
`rename_deck` and `archetypes.declare` set it inline. Not bumped: the derived
`detected_bracket` write in `audit.persist` (tested), the import auto-name,
the retired builder's `source='llm'`. The Decks page sorts by it. Stamps are to the
millisecond, so tests age the row first.

**Stale findings refresh themselves** (`plans/stale-findings.md`, since
2026-10-13). An engine change or the `cron` service's daily price and
metagame refresh changes what an audit would say, and an untouched deck used
to keep its old run until a write or "Check deck again": deck 211 showed 4
findings against a fresh audit's 3 (run of 2026-09-07). A run now records the
engine that made it (`audit.engine_version`) and when it was last confirmed;
`audit.refresh_stale` re-audits a deck whose findings predate the last ingest
or came from another engine, at web startup (the `[warm] findings` log line)
and hourly from cron (`audit --stale`, every member). A deck whose findings
did not change is stamped, not re-run. Still never from a GET.

## CLI equivalents

The CLI has no paste import, card edit, swap, export, rename or delete. Pass
`--user <name>` once more than one user file exists.

| Command | Does |
|---|---|
| `decksmith --user <name> import <manabox.csv>` | loads the collection and its decks |
| `decksmith --user <name> commander <id> "<card>"` | moves a `can_command` card already in the deck to `commander`; the old commander goes to `main`; no audit |
| `DECKSMITH_USER=<name> .venv/bin/python scripts/set_commander.py <id> "<card>"` | the same, as a script |
| `decksmith --user <name> decks` · `audit [id]` | list decks · audit and persist |
| `decksmith audit --stale` | re-audit every member's stale decks (cron, hourly); needs no `--user` |

**Collection import is CLI only; web collection import is queued, not built**,
so "owned first" lists stay empty until the host runs it. Rows match `Scryfall
ID`, then name; `deck` binders also build an unaudited `commander` deck, all in `main`.

## Limits and known gaps

- **One copy per press on the stepper.** `−`/`+` move one copy, by design.
  **Swap** now moves the whole row (`qty`), so a 4-of swap is one request and
  one audit; bulk edits still belong in Update from list.
- ~~No legality or copy-limit finding~~ **fixed 2026-09-15.** `audit` emits
  `ILLEGAL_CARD` and `COPY_LIMIT` (both `error`, both `card_list`) from
  `decksmith/legality.py`, on every deck however it arrived, and Brew's
  `propose` check and Ask's `check_handoff` refuse the same problems from the
  same module (Build's `verify_draft` did, until 2026-11-05).
  `COLOR_IDENTITY` no longer reads `maybe`. Format still cannot change after
  import.
- ~~Narrow resolver~~ **fixed 2026-09-15.** Paste, ManaBox, the scanner and the
  metagame index all resolve through `decksmith/names.py`: back faces, `A/B`,
  English MTGO `printed_name` and folded spellings (`Nazgul`). 919 more names
  resolve than the old paste path managed, over 36,468 corpus strings.
- ~~Dialect gaps~~ **fixed 2026-09-15.** An MTGO list whose sideboard is only a
  trailing block after a blank line is read as a sideboard when NO section
  header appeared anywhere (for a Commander import, a single trailing card is
  the commander); Arena's `Companion` maps to `side`; Archidekt's category tags
  map to zones **before** the tag is stripped, and `★` is allowed in a
  collector number.
- **Naming.** A typed name is not de-duplicated or capped at 120 (rename
  caps it). A taken `About` name on a commander deck becomes the commander's
  full name. (The retired builder numbered the short name instead.)
- **Deck tiles lag a clean run.** `_decks` reads `finding`, not `deck_run`, so
  a deck whose newest run is clean keeps the previous run's counts on its tile.
- ~~ManaBox skips `_NOT_PLAYABLE` and `_next_deck_id`~~ **fixed by the
  2026-09-15 sweep**: `manabox.py` applies `_NOT_PLAYABLE` to its printings
  and draws ids from `edit._next_deck_id`. Still open: `reresolve_deck_cards()`
  has no command or route.
- **Mixed timestamps.** Triggers write `…:56.789Z`, Python `…:56.789012+00:00`;
  sorting is exact only to the second.

## Code and tests

| Area | Code | Tests |
|---|---|---|
| parse, resolve, import, names, ids, export | `decksmith/edit.py` | `tests/test_import_text.py` |
| add/remove/swap, paste, search, repair, triggers | `edit.py`, `db.py` | `tests/test_edit.py`, `test_user_schema.py` |
| routes, `_mutate`, `_deck_bundle`, auto-name | `web/app.py` | `tests/test_web.py` |
| runs, diffs, counts | `decksmith/findings.py`, `audit.persist` | `tests/test_findings.py` |
| `_NOT_PLAYABLE`, the name index, `resolve_in`, `fold` | `decksmith/names.py` (re-exported from `metagame`) | `test_names.py`, `test_metagame.py`, `test_edit.py` |
| `ILLEGAL_CARD`, `COPY_LIMIT`, `copy_limit` | `decksmith/legality.py` | `test_legality.py` |
| ManaBox; CLI `commander` | `manabox.py`; `cli.py`, `scripts/set_commander.py` | `test_manabox.py`; none |
| versions, staleness | `versions.py`; `audit.refresh_stale` | `test_versions.py`, `test_stale_findings.py` |
| UI | `pages/Deck.svelte`; `components/` `DeckCards`, `CardRow`, `SwapModal`, `PasteModal`, `ExportModal`, `ImportModal` (opened from `brew/BrewHome.svelte`) | screenshots |

Rationale and history: `plans/deck-editing.md` (local, untracked).
