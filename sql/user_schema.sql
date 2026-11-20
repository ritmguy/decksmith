-- Per-user database schema. One file per user; see scripts/split_db.py.
-- deck_card's REFERENCES card(oracle_id) is deliberately absent: SQLite
-- enforces foreign keys only within one database, and card lives in the
-- corpus. deck_id -> deck stays, because that one is intra-database.

CREATE TABLE collection_item (
    id              INTEGER PRIMARY KEY,
    scryfall_id     TEXT,           -- specific printing owned
    oracle_id       TEXT,           -- denormalized: "do I own this card at all"
    quantity        INTEGER NOT NULL DEFAULT 1,
    finish          TEXT,           -- normal | foil | etched
    condition       TEXT,
    language        TEXT,
    purchase_price  REAL,
    purchase_currency TEXT,
    binder_name     TEXT,
    binder_type     TEXT,
    is_misprint     INTEGER DEFAULT 0,
    is_altered      INTEGER DEFAULT 0,
    source          TEXT,           -- 'manabox'
    import_batch    TEXT,
    imported_at     TEXT
);
CREATE TABLE deck (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    format      TEXT NOT NULL,
    source      TEXT,               -- manabox | moxfield | manual
    source_ref  TEXT,
    notes       TEXT,
    created_at  TEXT
, target_bracket INTEGER, detected_bracket INTEGER, archetype TEXT, updated_at TEXT);
CREATE TABLE deck_card (
    deck_id     INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    oracle_id   TEXT NOT NULL,
    zone        TEXT NOT NULL DEFAULT 'main',  -- main|side|commander|maybe
    quantity    INTEGER NOT NULL DEFAULT 1,
    scryfall_id TEXT,               -- specific print, when known
    PRIMARY KEY (deck_id, oracle_id, zone)
);
CREATE TABLE finding (
    id              INTEGER PRIMARY KEY,
    deck_id         INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    layer           TEXT NOT NULL,  -- diagnosis | measurement | prescription
    code            TEXT NOT NULL,  -- MANA_COLOR_SHORT, SYNERGY_ORPHAN, ...
    subject_oracle_id TEXT,
    claim           TEXT NOT NULL,
    evidence        TEXT,           -- JSON
    severity        TEXT,           -- info | warn | error
    confidence      REAL DEFAULT 1.0,
    suggested_action TEXT,          -- JSON: {cut: oid, add: oid, reason: ...}
    run_id          TEXT,
    created_at      TEXT
);
-- One row per audit, so that "we checked and found nothing" is a state the
-- database can hold. Runs used to be derived from DISTINCT run_id over
-- `finding`, which cannot represent a clean deck: a run with no findings wrote
-- no rows, `runs()` never saw it, and the page went on showing the previous
-- run's findings with its timestamp. A deck that had just been fixed looked
-- broken. Kept byte-identical to db._USER_TABLES; a test asserts it.
-- `deck.updated_at` is maintained by triggers on deck_card, defined in
-- db._USER_TRIGGERS and created by _migrate_user. Kept there rather than here
-- so the trigger bodies have one definition; tests/test_user_schema.py asserts
-- a provisioned database and a migrated one end up identical either way.
CREATE TABLE IF NOT EXISTS deck_run (
    run_id      TEXT PRIMARY KEY,
    deck_id     INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL,
    engine      TEXT,
    checked_at  TEXT
);
-- One row per model call; kept identical to db._USER_TABLES.
CREATE TABLE IF NOT EXISTS llm_usage (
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
);
CREATE TABLE user_meta (
                     key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX idx_coll_batch ON collection_item(import_batch);
CREATE INDEX idx_coll_oracle ON collection_item(oracle_id);
CREATE INDEX idx_coll_scryfall ON collection_item(scryfall_id);
CREATE INDEX idx_deckcard_oracle ON deck_card(oracle_id);
CREATE INDEX idx_finding_deck ON finding(deck_id, run_id);
-- Brew (plans/brew.md); kept identical to db._USER_TABLES, where each table's
-- reason is written down.
CREATE TABLE IF NOT EXISTS brew (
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
);
CREATE TABLE IF NOT EXISTS brew_turn (
    id          INTEGER PRIMARY KEY,
    deck_id     INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    at          TEXT NOT NULL,
    role        TEXT NOT NULL,
    content     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS brew_batch (
    id          INTEGER PRIMARY KEY,
    deck_id     INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    turn_id     INTEGER,
    at          TEXT NOT NULL,
    cards       TEXT NOT NULL,
    struck      TEXT NOT NULL DEFAULT '[]',
    status      TEXT NOT NULL DEFAULT 'pencilled'
);
CREATE TABLE IF NOT EXISTS deck_card_note (
    deck_id     INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    oracle_id   TEXT NOT NULL,
    zone        TEXT NOT NULL DEFAULT 'main',
    package     TEXT,
    kind        TEXT,
    why         TEXT,
    batch_id    INTEGER,
    PRIMARY KEY (deck_id, oracle_id, zone)
);
CREATE TABLE IF NOT EXISTS brew_risk (
    id           INTEGER PRIMARY KEY,
    deck_id      INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    note         TEXT NOT NULL,
    metric       TEXT,
    value        REAL,
    worse_if     TEXT,
    raised_at    TEXT NOT NULL,
    overruled_at TEXT,
    reraised_at  TEXT
);
CREATE TABLE IF NOT EXISTS deck_version (
    id          INTEGER PRIMARY KEY,
    deck_id     INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    at          TEXT NOT NULL,
    reason      TEXT NOT NULL,
    label       TEXT,
    cards       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS brew_list (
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
);
CREATE TABLE IF NOT EXISTS field_deck (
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
);
CREATE TABLE IF NOT EXISTS arena_match (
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
);
CREATE TABLE IF NOT EXISTS arena_upload (
    id          INTEGER PRIMARY KEY,
    at          TEXT NOT NULL,
    files       TEXT NOT NULL,
    matches_new INTEGER NOT NULL DEFAULT 0,
    matches_dup INTEGER NOT NULL DEFAULT 0,
    account     TEXT,
    inventory   TEXT
);
CREATE TABLE IF NOT EXISTS arena_game (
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
);
CREATE TABLE IF NOT EXISTS arena_turn (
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
);
CREATE TABLE IF NOT EXISTS arena_event (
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
);
CREATE TABLE IF NOT EXISTS arena_review (
    match_id    TEXT NOT NULL,
    game        INTEGER NOT NULL,
    at          TEXT NOT NULL,
    model       TEXT,
    text        TEXT NOT NULL,
    PRIMARY KEY (match_id, game)
);
-- The board, turn by turn (game-memory D30, record 3); db.py says why.
CREATE TABLE IF NOT EXISTS arena_board (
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
);
-- A note and the query that counts it (game-memory B4, D30-D36); db.py says why.
CREATE TABLE IF NOT EXISTS arena_note (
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
);
