"""SQLite connection + schema management.

**Two databases, not one.** A shared `corpus.sqlite` holds everything that
`decksmith ingest` can rebuild -- cards, printings, legalities, combos, the
metagame, the annotations, and the 190 MTGJSON precons that `role_budget` computes
its bands from. Each person gets their own small file under `users/` holding the
things that are theirs and irreplaceable: decks, collection, findings.

The user's file is opened as `main` and the corpus is ATTACHed. That ordering is
the whole design:

  * `card`, `printing`, `combo`, `card_predicate`, `meta_*` exist only in the
    corpus, so an unqualified name finds them there. The ~40 engine queries that
    join `deck_card` to `card` needed no changes at all.
  * `deck`, `deck_card`, `collection_item`, `finding` exist in the user's file,
    and `main` wins name resolution, so they are always that user's.
  * Isolation is structural. You cannot read another person's deck because their
    database is not attached -- not because a `WHERE owner_id=?` was remembered.

**The trap this creates.** `deck` and `deck_card` exist on BOTH sides, so an
unqualified `SELECT ... FROM deck WHERE source='mtgjson_precon'` silently
returns ZERO rows rather than 190: it reads the user's decks. Every query that
means the precon population must say `corpus.deck` explicitly.
`tests/test_tenancy.py` attaches an EMPTY user database and asserts the
baselines still find 190, which fails loudly for any site left unqualified.
"""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Overridable so the container can point at its mounted volume, and so the
# tests can run against a disposable copy.
DB_DIR = Path(os.environ.get("DECKSMITH_DB_DIR", ROOT / "data" / "db"))
CORPUS_PATH = Path(os.environ.get("DECKSMITH_CORPUS", DB_DIR / "corpus.sqlite"))
USERS_DIR = Path(os.environ.get("DECKSMITH_USERS", DB_DIR / "users"))

SCHEMA_PATH = ROOT / "sql" / "schema.sql"
USER_SCHEMA_PATH = ROOT / "sql" / "user_schema.sql"


def users() -> list[str]:
    """Every user, which is just every file in the users directory.

    There is no registry table on purpose: the file IS the account. Adding one
    is a file, deleting one is `rm`, and backing one up is `cp`. A registry
    would only add a second place for the two to disagree.
    """
    if not USERS_DIR.exists():
        return []
    return sorted(p.stem for p in USERS_DIR.glob("*.sqlite"))


def resolve_user(name: str | None = None) -> str:
    """Which user a command means: explicit, then env, then the only one there.

    Falling back to "the only user" keeps single-person use exactly as it was --
    no flag, no env var. It refuses to guess once a second person exists, which
    is the moment guessing would start silently reading the wrong decks.
    """
    name = name or os.environ.get("DECKSMITH_USER")
    if name:
        return name
    found = users()
    if len(found) == 1:
        return found[0]
    if not found:
        raise SystemExit(
            f"no users yet under {USERS_DIR}\n  create one: decksmith user add <name>")
    raise SystemExit(
        f"more than one user ({', '.join(found)}) -- name one\n"
        f"  decksmith --user <name> ...   or   DECKSMITH_USER=<name>")


# A user name becomes a PATH, so it is checked at the one place it becomes one.
# Unchecked, `?user=../corpus` resolved to `users/../corpus.sqlite` -- the
# shared corpus -- and `connect()` opened it as `main`, WRITABLE, and ran
# `_migrate_user` over it: reproduced 2026-09-15 against a corpus-shaped file,
# a plain GET added 2 columns, the `deck_run` table and 3 triggers before it
# failed. The read-only ATTACH never applied, because the corpus was not the
# attached database; it was `main`. `?user=../backup/decksmith-pre-tenancy`
# opened the whole pre-split monolith the same way.
USER_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")


def user_path(name: str) -> Path:
    if not USER_NAME.fullmatch(name or ""):
        raise SystemExit(f"not a user name: {name!r} "
                         "(lowercase letters, digits, - and _; at most 32)")
    return USERS_DIR / f"{name}.sqlite"


# ---------------------------------------------------------------- cache epoch
#
# Every long-lived cache here was keyed on a `COUNT(*)` standing in for "has
# the corpus changed", and a count cannot see a change that REPLACES rows
# rather than adding them. Two real mutators do exactly that:
# `metagame.reresolve()` rewrites `meta_deck_card.oracle_id` in place, and
# `archetypes.classify_all()` fills `meta_deck.archetype` -- neither moves
# `COUNT(*) FROM meta_deck_card`, which is what `audit._BASELINE_CACHE` and
# `metagame._PLAYRATE_CACHE` were keyed on. The baselines change; the key does
# not; the stale answer is served until the process restarts.
#
# `PRAGMA data_version` is the primitive SQLite provides for precisely this: it
# changes when ANOTHER connection commits, and is stable across reads. That
# covers the deployment shape -- a long-running web process reading while cron
# and the CLI write from their own processes. Measured against the counts it
# replaces, it is also free: the count it displaces in `role_budget` cost 74ms.
#
# It does NOT bump for commits on the SAME connection (documented SQLite
# behaviour, verified 2026-09-11), so `touch_corpus()` covers the in-process
# case -- a CLI that ingests and then reads, or a test that writes annotations
# and asks for a baseline. Mutators call it; `annotate.py` deliberately does
# not, because that file is off limits and it runs as its own CLI process,
# where `data_version` already sees it.
_LOCAL_EPOCH = 0


def touch_corpus() -> None:
    """Invalidate every corpus-derived cache in THIS process.

    Call after mutating corpus content on a connection those caches may also
    be reading from. Cross-process writers need nothing: `data_version` sees
    them.
    """
    global _LOCAL_EPOCH
    _LOCAL_EPOCH += 1


def corpus_epoch(conn: sqlite3.Connection) -> tuple:
    """A cache key component that changes whenever corpus content changes.

    Replaces the `COUNT(*)` proxies. Use it as ONE element of a key whose other
    elements are the genuine parameters (source, format, archetype, version) --
    it answers "is what I cached still valid", not "what did I cache".

    **`data_version` alone is not enough, and the deployment shape is exactly
    where it fails.** It changes only for commits another connection makes
    WHILE THIS ONE IS OPEN, and `web/app.py` opens a fresh connection per
    request -- which therefore reads the same starting value forever.
    Reproduced 2026-09-15 (W2, confirmed by the lead): three commits from
    another process, and a connection opened after each read `1` every time,
    while a connection held open across them went 1 -> 2. So the running web
    app never saw the nightly ingest: every cache keyed on this -- the audit
    baselines, the role budget, the play rates, the sideboard -- served
    pre-ingest numbers until the container was restarted, and a deploy is what
    "fixed" it each time.
    A `stat` of the corpus file and its WAL costs microseconds, moves on every
    commit (a commit writes the WAL), and is stable across reads, which is the
    whole contract this key has to meet.

    **An EMPTY WAL counts as no WAL** (2026-10-08). SQLite deletes the WAL
    when the last connection closes after any write transaction on the
    handle -- a writable ATTACH whose request wrote only the user's own file
    is enough -- and the next connection recreates it at 0 bytes with a new
    mtime. Reproduced on a scratch WAL corpus in the web's shape (a fresh
    connection per request, write routes attaching the corpus writable): the
    key moved on 3 of 8 requests with no corpus content changing, and each
    move rebuilt every corpus cache -- the name index alone 0.75s cold
    in-container, ~1.3s per Brew turn as first noted, and the audit
    baselines behind it seconds more. An empty WAL holds no frames, so
    nothing in it can be content; a commit writes frames (size > 0, or a new
    mtime on a WAL already that size), and a checkpoint that empties it
    rewrites the main file, whose stat is in the key either way. Both
    halves are in `test_corpus_epoch`.
    """
    # `corpus` when the user's file is `main` and the corpus is ATTACHed
    # (`connect`), `main` when the corpus IS the database (`connect_corpus`).
    # Reading the wrong schema's counter would miss every corpus write.
    rows = list(conn.execute("PRAGMA database_list"))
    names = {r[1] for r in rows}
    schema = "corpus" if "corpus" in names else "main"
    # The path off the connection, not CORPUS_PATH: tests attach a temporary
    # corpus, and keying on a file this connection is not reading would make
    # the cache miss every real change and hit on someone else's.
    path = next((r[2] for r in rows if r[1] == schema), None)
    stamp = []
    for suffix in ("", "-wal"):
        try:
            st = os.stat(f"{path}{suffix}") if path else None
        except OSError:
            st = None
        if st is not None and suffix and st.st_size == 0:
            st = None                   # an empty WAL is no WAL: see above
        stamp.append((st.st_size, st.st_mtime_ns) if st else None)
    return (conn.execute(f"PRAGMA {schema}.data_version").fetchone()[0],
            _LOCAL_EPOCH, *stamp)


def _tune(conn: sqlite3.Connection) -> sqlite3.Connection:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def connect(user: str | None = None, corpus_readonly: bool = False) -> sqlite3.Connection:
    """A user's database as `main`, with the shared corpus attached."""
    name = resolve_user(user)
    path = user_path(name)
    if not path.exists():
        raise SystemExit(f"no such user: {name}  ({path} does not exist)")
    conn = _tune(sqlite3.connect(path))
    _migrate_user(conn)
    if corpus_readonly:
        # For the web adapter: a reader must not be able to write the shared
        # corpus through a request. Ingest and annotate use the default.
        conn.execute("ATTACH DATABASE ? AS corpus",
                     (f"file:{CORPUS_PATH}?mode=ro",))
    else:
        conn.execute("ATTACH DATABASE ? AS corpus", (str(CORPUS_PATH),))
    return conn


# Columns added to the user side after a database was created. The corpus has
# sql/0*.sql for this and the user side never needed one -- until a per-deck
# setting arrived. Kept as a list rather than a migration framework: it is
# cheap (one PRAGMA on connect), it is idempotent, and it means a user file
# made before the column existed is not a special case anyone has to remember.
_USER_COLUMNS = (
    # The archetype a PERSON says this deck is. The matcher's guess lives on
    # the field's decks, not here; this is the override, and its absence means
    # "use the guess".
    ("deck", "archetype", "TEXT"),
    # When the deck last CHANGED, as opposed to when it was created. Backfilled
    # from created_at below, so an existing deck sorts by something sensible
    # rather than by NULL.
    ("deck", "updated_at", "TEXT"),
    # What produced a run, and when it was last confirmed current
    # (plans/stale-findings.md): `audit.engine_version()` and the time
    # `audit.refresh` last found the same findings. NULL on a run from before
    # 2026-10-13, which reads as stale and is refreshed once.
    ("deck_run", "engine", "TEXT"),
    ("deck_run", "checked_at", "TEXT"),
    # "Don't know" (UI revamp U6, 2026-11-05): an MTGA opponent the member
    # could not name is never asked about again and listed nowhere, while its
    # match stays in the record. A mark, not a delete, so the match keeps the
    # cards that opponent showed.
    ("field_deck", "dropped_at", "TEXT"),
    # Builds (plans/opponents.md O3, D4-D6, 2026-11-19): one deck name, two
    # different lists -- Chris met a Heliod Weenie White and a Thune one that
    # showed no card in common. A build is a named or pasted row of its own
    # under the shared name; `build` is its label (NULL: its cards stand in).
    # `build_of` is, on a log row, the build that opponent was (NULL: not
    # settled, D5). Backfilled once, below, when the column arrives.
    ("field_deck", "build", "TEXT"),
    ("field_deck", "build_of", "INTEGER"),
    # One engine for Commander and 60-card (plans/brew-merge.md, 2026-11-05).
    # A Commander brew carries the pod's $ budget, which Build's spec never
    # saved anywhere -- M9 makes it a hard limit on "build the rest", so it has
    # to outlive the first turn. NULL is "no budget", not $0. The target
    # bracket is NOT here: `deck.target_bracket` already exists for it.
    ("brew", "budget", "REAL"),
    # Build's "prefer cards I own": owned cards first in the fill shortlists,
    # 8 of every 15 (`shortlist.by_role`'s rule, moved there from Build).
    ("brew", "prefer_owned", "INTEGER NOT NULL DEFAULT 0"),
    # Combat in the game record (plans/game-memory.md B1b, record format 2):
    # what an event hit, blocked or targeted (a card, or a player alone in
    # `target_who`), how much (damage, life, loyalty), and what removed a card.
    # NULL on every format-1 row. `arena_game.tokens` names the record's tokens
    # ({grp: "Elf Warrior"}): the corpus has no token ids, and must not.
    ("arena_event", "target_grp", "INTEGER"),
    ("arena_event", "target_who", "TEXT"),
    ("arena_event", "amount", "INTEGER"),
    ("arena_event", "cause_grp", "INTEGER"),
    ("arena_game", "tokens", "TEXT"),
)

# Kept honest by TRIGGERS, not by remembering to call a helper. Nine separate
# write paths across six modules touch a user's deck_card -- edit.py, cli.py,
# advisor.py, manabox.py, scripts/set_commander.py -- and a tenth will appear.
# A trigger fires whichever one did the writing.
#
# `audit.persist`'s write to `detected_bracket` is deliberately NOT a trigger:
# it is derived, not edited, and the nightly cron would otherwise make every
# deck look freshly worked on every morning.
_USER_TRIGGERS = tuple(f"""
CREATE TRIGGER IF NOT EXISTS deck_touch_{event.lower()}
AFTER {event} ON deck_card BEGIN
    UPDATE deck SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    WHERE id = {'OLD' if event == 'DELETE' else 'NEW'}.deck_id;
END""" for event in ("INSERT", "UPDATE", "DELETE"))

# Tables added the same way. Kept BYTE-IDENTICAL to sql/user_schema.sql, which
# is what provisions a new user; tests/test_user_schema.py fails if a database
# built by one route differs from one built by the other.
_USER_TABLES = ("""CREATE TABLE IF NOT EXISTS deck_run (
    run_id      TEXT PRIMARY KEY,
    deck_id     INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL,
    engine      TEXT,
    checked_at  TEXT
)""",
# One row per MODEL CALL, in the member's own file (plans/multi-user.md D16).
# Ask and the brief are one call each; a build is one or two. Tokens rather
# than dollars: prices change, the token counts are what was actually spent.
"""CREATE TABLE IF NOT EXISTS llm_usage (
    id            INTEGER PRIMARY KEY,
    at            TEXT NOT NULL,
    route         TEXT NOT NULL,
    provider      TEXT,
    model         TEXT,
    input_tokens  INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read    INTEGER NOT NULL DEFAULT 0,
    cache_write   INTEGER NOT NULL DEFAULT 0,
    ok            INTEGER NOT NULL DEFAULT 1
)""",
# --- Brew (plans/brew.md). No CREATE INDEX here: tests/test_user_schema.py
# rewinds a database by DROP TABLE on the name after "EXISTS", which an index
# would break; these tables hold one member's builds, so they need no index.
#
# A Brew build is a real deck (deck.format is the truth for format) plus this
# row. `seed` and `thesis` are JSON; their shapes are `BrewSeed` and `Thesis` in
# webapp/src/lib/types.ts. `status` is draft|done: a draft holds back size and
# land-count findings while it is under size (the draft-aware audit default).
"""CREATE TABLE IF NOT EXISTS brew (
    deck_id     INTEGER PRIMARY KEY REFERENCES deck(id) ON DELETE CASCADE,
    bo          INTEGER NOT NULL DEFAULT 3,
    effort      TEXT NOT NULL DEFAULT 'high',
    seed        TEXT,
    thesis      TEXT,
    status      TEXT NOT NULL DEFAULT 'draft',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    budget      REAL,
    prefer_owned INTEGER NOT NULL DEFAULT 0
)""",
# The conversation, saved server-side so a build runs over days (D21). One row
# per message in the provider-neutral transcript `tools.py` documents: role is
# user|assistant|tool, content is that message as JSON.
"""CREATE TABLE IF NOT EXISTS brew_turn (
    id          INTEGER PRIMARY KEY,
    deck_id     INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    at          TEXT NOT NULL,
    role        TEXT NOT NULL,
    content     TEXT NOT NULL
)""",
# One proposed batch (D11). `cards` is {add, remove, refused}, plus M9's
# `over` and M11's `keep_all_at`; `struck` is the list of {oracle_id, zone}
# Chris struck out. pencilled -> kept when he sends his next message, applies,
# or presses Keep all (M11); reopened puts a kept batch back under the pencil (D5).
"""CREATE TABLE IF NOT EXISTS brew_batch (
    id          INTEGER PRIMARY KEY,
    deck_id     INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    turn_id     INTEGER,
    at          TEXT NOT NULL,
    cards       TEXT NOT NULL,
    struck      TEXT NOT NULL DEFAULT '[]',
    status      TEXT NOT NULL DEFAULT 'pencilled'
)""",
# Why each card is in, and which package it serves. This is what lets the
# engine say "swapping X removes the only enabler for package Y" when an early
# batch is reopened. `kind` is one of wincon|engine|interaction|cardflow|mana|
# other, so the guide strip can count win cons; `package` is the free label.
"""CREATE TABLE IF NOT EXISTS deck_card_note (
    deck_id     INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    oracle_id   TEXT NOT NULL,
    zone        TEXT NOT NULL DEFAULT 'main',
    package     TEXT,
    kind        TEXT,
    why         TEXT,
    batch_id    INTEGER,
    PRIMARY KEY (deck_id, oracle_id, zone)
)""",
# An overruled concern, kept WITH ITS NUMBER (D13): `metric` is a dotted path
# into `tools.measure()`'s result, `worse_if` is lower|higher. The model raises
# it again only when a later measurement moves past `value` that way.
"""CREATE TABLE IF NOT EXISTS brew_risk (
    id           INTEGER PRIMARY KEY,
    deck_id      INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    note         TEXT NOT NULL,
    metric       TEXT,
    value        REAL,
    worse_if     TEXT,
    raised_at    TEXT NOT NULL,
    overruled_at TEXT,
    reraised_at  TEXT
)""",
# Deck history for ANY deck, not only Brew ones (D25): saved on a list replace,
# at a Brew checkpoint, or by hand. `cards` is [{oracle_id, zone, quantity}].
"""CREATE TABLE IF NOT EXISTS deck_version (
    id          INTEGER PRIMARY KEY,
    deck_id     INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    at          TEXT NOT NULL,
    reason      TEXT NOT NULL,
    label       TEXT,
    cards       TEXT NOT NULL
)""",
# A decklist pasted into a Brew message (plans/brew-import.md D45/D46). The
# message keeps a marker where the list was; the list lives here, read once on
# the server. `label` is A, B, ... in the order this build received them.
# `cards` is [{oracle_id, name, zone, quantity}]. `role` is NULL until the AI
# reads whose it is: mine (saved to Decks as `deck_ref` and started from) or
# theirs (filed in the member's field as `field_ref`).
"""CREATE TABLE IF NOT EXISTS brew_list (
    id          INTEGER PRIMARY KEY,
    deck_id     INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    label       TEXT NOT NULL,
    at          TEXT NOT NULL,
    text        TEXT NOT NULL,
    cards       TEXT NOT NULL,
    unresolved  TEXT NOT NULL DEFAULT '[]',
    name        TEXT,
    role        TEXT,
    deck_ref    INTEGER,
    field_ref   INTEGER
)""",
# The member's OWN field (D47, which reverses brew.md D15): decks they face,
# beside the tournament field the corpus holds. In this file, never the corpus,
# so it shows only to them. `source` is paste (D45), said (D54: a deck the
# player names in words, with the key cards that anchor the name, if any) or
# log (D50, a later build); `complete` is 0 for anything that is not a whole
# list -- a named deck's key cards, a log's cards-seen. `mentions` counts how
# often a named deck was reported, `seen_at` the latest. `brew_id` is where it
# came in, kept without a foreign key: a deck in the field outlives the build.
"""CREATE TABLE IF NOT EXISTS field_deck (
    id          INTEGER PRIMARY KEY,
    format      TEXT NOT NULL,
    name        TEXT NOT NULL,
    seen_at     TEXT NOT NULL,
    source      TEXT NOT NULL,
    complete    INTEGER NOT NULL DEFAULT 1,
    cards       TEXT NOT NULL,
    brew_id     INTEGER,
    note        TEXT,
    mentions    INTEGER NOT NULL DEFAULT 1,
    dropped_at  TEXT,
    build       TEXT,
    build_of    INTEGER
)""",
# --- The Arena log (plans/brew-import.md D50, D56, D57). One row per match
# Arena played, from an uploaded Player.log, in the member's own file. The log
# itself is never kept: these are derived facts. Card ids stay RAW (Arena's
# grpId, JSON) because on 2026-10-16 17 of the 153 ids in Chris's first log had
# no name here -- the corpus's `arena_card` heals them on a later refresh (D55),
# which a stored name could not. Keyed on Arena's match id, so uploading the
# same file twice adds nothing. `deck_id` / `version_id` are D48's match and
# the version it equals (Arena held 217's PRE-Apply list), and `field_ref` the
# opponent's `field_deck` row; none of them a foreign key, since a match
# outlives the deck it was played with. `games` is JSON, one entry per game:
# won, on the play, mulligans, turns.
"""CREATE TABLE IF NOT EXISTS arena_match (
    match_id    TEXT PRIMARY KEY,
    played_at   TEXT,
    event       TEXT,
    format      TEXT,
    bo          INTEGER NOT NULL DEFAULT 1,
    won         INTEGER,
    games       TEXT NOT NULL,
    deck_name   TEXT,
    deck_cards  TEXT NOT NULL,
    deck_id     INTEGER,
    version_id  INTEGER,
    opp_cards   TEXT NOT NULL,
    field_ref   INTEGER,
    upload_id   INTEGER
)""",
# One row per upload: what came in, and the wildcards on hand at that moment
# (O5; the collection itself is not in the log, removed by Wizards in 2021).
# `account` is a short hash of Arena's account id, never the id (D50): it is
# there to notice a log from a different account, nothing else.
"""CREATE TABLE IF NOT EXISTS arena_upload (
    id          INTEGER PRIMARY KEY,
    at          TEXT NOT NULL,
    files       TEXT NOT NULL,
    matches_new INTEGER NOT NULL DEFAULT 0,
    matches_dup INTEGER NOT NULL DEFAULT 0,
    account     TEXT,
    inventory   TEXT
)""",
# --- The game record (plans/game-memory.md B1, D1/D2). One Arena game turn by
# turn, built from the log at upload and kept as derived facts; the log itself
# still never is (D50). Tables, not a JSON blob, because a note's query runs
# over them (D5b). Seats are "you" and "them", card ids raw grpIds as in
# `arena_match`. `arenagame.py` says what each column means and which traps
# wrote the rules. Keyed on (match, game) like `arena_match` is on the match,
# with no foreign key for the same reason: a match outlives what it refers to.
# About 3.8 KB a game measured with names (P1); 1,500 games a year is ~6 MB.
"""CREATE TABLE IF NOT EXISTS arena_game (
    match_id    TEXT NOT NULL,
    game        INTEGER NOT NULL,
    record      INTEGER NOT NULL,
    on_play     INTEGER,
    won         INTEGER,
    turns       INTEGER NOT NULL,
    mulligans   INTEGER NOT NULL DEFAULT 0,
    ended       TEXT,
    conceded    TEXT,
    life_you    INTEGER,
    life_them   INTEGER,
    opening     TEXT,
    keeps       TEXT,
    complete    INTEGER NOT NULL,
    checks      TEXT NOT NULL,
    tokens      TEXT,
    PRIMARY KEY (match_id, game)
)""",
"""CREATE TABLE IF NOT EXISTS arena_turn (
    match_id    TEXT NOT NULL,
    game        INTEGER NOT NULL,
    turn        INTEGER NOT NULL,
    whose       TEXT NOT NULL,
    life_you    INTEGER,
    life_them   INTEGER,
    lands       INTEGER,
    lands_left  INTEGER,
    spent_you   INTEGER NOT NULL DEFAULT 0,
    spent_them  INTEGER NOT NULL DEFAULT 0,
    hand        TEXT,
    PRIMARY KEY (match_id, game, turn)
)""",
"""CREATE TABLE IF NOT EXISTS arena_event (
    match_id    TEXT NOT NULL,
    game        INTEGER NOT NULL,
    seq         INTEGER NOT NULL,
    turn        INTEGER NOT NULL,
    who         TEXT NOT NULL,
    kind        TEXT NOT NULL,
    grp_id      INTEGER,
    mana        INTEGER,
    phase       TEXT,
    zone        TEXT,
    target_grp  INTEGER,
    target_who  TEXT,
    amount      INTEGER,
    cause_grp   INTEGER,
    PRIMARY KEY (match_id, game, seq)
)""",
# --- A game's review (plans/game-memory.md B3, D13): the model's words about
# ONE recorded game, kept with it, so reading it again costs nothing and
# "review again" (a new paid call) REPLACES it rather than piling up. One row
# per game: B4's notes are proposed from kept reviews, and two reviews of one
# game would be counted twice. `model` is what wrote it, for when the reviewer
# is picked by test (D7). Keyed like `arena_game`, no foreign key, same reason.
"""CREATE TABLE IF NOT EXISTS arena_review (
    match_id    TEXT NOT NULL,
    game        INTEGER NOT NULL,
    at          TEXT NOT NULL,
    model       TEXT,
    text        TEXT NOT NULL,
    PRIMARY KEY (match_id, game)
)""",
# --- The board, turn by turn (plans/game-memory.md D30, record format 3). Every
# permanent on the battlefield as each turn's first main phase begins, both
# sides', one row each. The first "What to try" on live ("when their board is
# light ... spend the mana") could not be counted without it: rebuilt from
# cast/died/exile events in a query, the battlefield is exactly where a written
# query goes wrong. `who` is the controller; `n` orders a snapshot. A format 1
# or 2 game has no rows here, and `arena_game.record` says which games could.
"""CREATE TABLE IF NOT EXISTS arena_board (
    match_id    TEXT NOT NULL,
    game        INTEGER NOT NULL,
    turn        INTEGER NOT NULL,
    n           INTEGER NOT NULL,
    who         TEXT NOT NULL,
    grp_id      INTEGER,
    types       TEXT,
    power       INTEGER,
    toughness   INTEGER,
    loyalty     INTEGER,
    tapped      INTEGER NOT NULL DEFAULT 0,
    token       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (match_id, game, turn, n)
)""",
# --- A note (plans/game-memory.md B4, D30-D36): a claim the model proposed
# from a kept review, and the query that counts it. The engine owns every
# number: the query returns one row per game (or turn) it applies to, with
# whether it held there (D36), and `count` is what the engine made of those
# rows the last time it ran them (at each upload and nightly, D35). `deck` is
# `arenagame.group_key`, so a note never folds two 60s that share an MTGA name.
# `at` splits old games from new: "held up" is judged on games played after it.
# `status` is the model side (proposed / checked / rejected) or Chris's
# (dismissed); hunch, finding, held up and retired are read from `count`.
"""CREATE TABLE IF NOT EXISTS arena_note (
    id          INTEGER PRIMARY KEY,
    deck        TEXT NOT NULL,
    at          TEXT NOT NULL,
    match_id    TEXT,
    game        INTEGER,
    claim       TEXT NOT NULL,
    query       TEXT NOT NULL,
    cards       TEXT,
    writer      TEXT,
    status      TEXT NOT NULL,
    verdict     TEXT,
    reviewer    TEXT,
    count       TEXT,
    counted_at  TEXT
)""")


# ------------------------------------------------------------ corpus migrations
#
# TWO MECHANISMS, AND THE BOUNDARY IS THIS: `sql/0*.sql` migrates the CORPUS,
# `_migrate_user` below migrates a USER's file. They are not interchangeable
# and a new column belongs to whichever database owns the table -- corpus for
# `card`/`printing`/`combo`/`meta_*`/`card_predicate`/`card_magnitude`, user for
# `deck`/`deck_card`/`collection_item`/`finding`. The user side stays in Python
# because a user file is created on demand, in-process, for a person who has
# never run `ingest`; the corpus side is a file per change because `ingest` is
# the only thing that writes it and the files are the record of what changed.
#
# `PRAGMA user_version` is what makes "has this migration run?" answerable. It
# was 0 on both databases, so the only way to know was to read `sqlite_master`
# and look for the column -- which is also why every migration had to be
# written idempotent and re-executed on EVERY ingest, with a bare `except`
# swallowing the "duplicate column name" each one raised. They stay idempotent
# (that is a good property, not a workaround), but they no longer re-run.
def apply_migrations(conn: sqlite3.Connection, sql_dir: Path | None = None) -> dict:
    """Apply `sql/0NN_*.sql` newer than `PRAGMA user_version`, then stamp it.

    Ordering is by the NUMBER, not by filesystem order: `glob` returned
    `003, 002, 006, 004, 005, 008, 007` on this repo, so `006_archetypes.sql`
    ALTERed `meta_deck` before `005_metagame.sql` created it.

    A database stamped 0 with every migration already applied -- which is every
    existing corpus -- re-applies them once, harmlessly, because they are
    idempotent, and is then stamped. After that an ingest does no schema work.
    """
    sql_dir = sql_dir or ROOT / "sql"
    have = conn.execute("PRAGMA user_version").fetchone()[0]
    files = []
    for f in sql_dir.glob("0*.sql"):
        head = f.stem.split("_", 1)[0]
        if head.isdigit():
            files.append((int(head), f))
    files.sort()
    ran, failed = [], []
    for n, f in files:
        if n <= have:
            continue
        try:
            conn.executescript(f.read_text())
            ran.append(f.name)
        except Exception as e:
            # An idempotent re-apply is expected and quiet; anything else is a
            # real migration failure and is not allowed to be silent again.
            msg = str(e).lower()
            if "duplicate column name" in msg or "already exists" in msg:
                ran.append(f.name)
            else:
                failed.append((f.name, str(e)))
    newest = max((n for n, _ in files), default=have)
    if newest > have and not failed:
        # Not parameterisable -- PRAGMA takes a literal. `newest` is an int
        # parsed from the filename, so there is nothing to inject.
        conn.execute(f"PRAGMA user_version = {int(newest)}")
    conn.commit()
    return {"from": have, "to": conn.execute("PRAGMA user_version").fetchone()[0],
            "applied": ran, "failed": failed}


def _migrate_user(conn: sqlite3.Connection) -> None:
    added = set()
    for table, column, decl in _USER_COLUMNS:
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if cols and column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
            conn.commit()
            added.add((table, column))
    if ("field_deck", "build_of") in added:
        # Before builds a name had one named or pasted row, so every log row
        # filed under a name was that row's: file it there. Once, when the
        # column arrives; from then on naming and placing set it.
        conn.execute(
            """UPDATE field_deck SET build_of = (
                   SELECT s.id FROM field_deck s WHERE s.source IN ('said', 'paste')
                      AND s.format = field_deck.format
                      AND lower(s.name) = lower(field_deck.name) ORDER BY s.id LIMIT 1)
                WHERE source = 'log' AND build_of IS NULL""")
        conn.commit()
    for ddl in _USER_TABLES:
        conn.execute(ddl)
    for ddl in _USER_TRIGGERS:
        conn.execute(ddl)
    # A deck that predates the column has never been "updated"; created_at is
    # the honest stand-in, and leaving NULL would sort it arbitrarily.
    conn.execute("UPDATE deck SET updated_at = created_at WHERE updated_at IS NULL")
    # Runs used to exist only as a run_id repeated across finding rows, so a
    # database written before deck_run has history that would otherwise vanish
    # from the page the moment runs() started reading the new table.
    conn.execute("""INSERT OR IGNORE INTO deck_run (run_id, deck_id, created_at)
        SELECT run_id, deck_id, MIN(created_at) FROM finding
        WHERE run_id IS NOT NULL GROUP BY run_id, deck_id""")
    conn.commit()


def connect_corpus() -> sqlite3.Connection:
    """The corpus as `main`. For ingest, which builds it and has no user."""
    CORPUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    return _tune(sqlite3.connect(CORPUS_PATH))


def connect_shared(writable: bool = False) -> sqlite3.Connection:
    """The corpus READ-ONLY, attached as `corpus`, over an EMPTY in-memory user.

    For work that is identical for everyone -- warming the baselines, the
    health probe. Both used to call `connect()` with no user, which is
    `resolve_user(None)`, which refuses to guess once a second user file
    exists. It refuses with `SystemExit`, and the warmer's `except Exception`
    does not catch that: reproduced 2026-09-15 with two users, uvicorn printed
    "Application startup failed. Exiting." Under `restart: unless-stopped`,
    creating the second user would have put the app in a crash loop on the
    next deploy.

    Not `connect_corpus()`: that opens the corpus as `main` and writable, and
    engine SQL names the precon population `corpus.deck`. This is the shape
    `test_tenancy` proves the baselines against -- an empty user, the corpus
    attached -- so every query reads exactly what it reads on a real request.

    `writable=True` is for `scripts/annotate.py`, whose corpus-wide commands
    write `card_predicate` and need no member. It reads `corpus.deck_card`
    (the precon scope), so it needs this shape and not `connect_corpus()`;
    with `connect()` it refused every command once a second member file
    existed (2026-11-17). Nothing it writes is user-side, so the in-memory
    user loses nothing.
    """
    conn = _tune(sqlite3.connect(":memory:"))
    conn.executescript(USER_SCHEMA_PATH.read_text())
    conn.execute("ATTACH DATABASE ? AS corpus",
                 (str(CORPUS_PATH) if writable else f"file:{CORPUS_PATH}?mode=ro",))
    return conn


def create_user(name: str) -> Path:
    """Provision a user: one file, the user-side schema, done."""
    path = user_path(name)
    if path.exists():
        raise SystemExit(f"user already exists: {name} ({path})")
    USERS_DIR.mkdir(parents=True, exist_ok=True)
    conn = _tune(sqlite3.connect(path))
    conn.executescript(USER_SCHEMA_PATH.read_text())
    conn.execute("INSERT OR REPLACE INTO user_meta VALUES ('username', ?)", (name,))
    conn.commit()
    conn.close()
    return path


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text())
    conn.commit()
