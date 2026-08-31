-- decksmith schema (SQLite)
-- Keyed on Scryfall oracle_id: stable across reprints. Printings are separate.

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------- corpus

-- One row per unique gameplay card (Scryfall "oracle-cards" bulk).
CREATE TABLE IF NOT EXISTS card (
    oracle_id       TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    mana_cost       TEXT,
    mana_value      REAL,           -- Scryfall cmc; REAL for Un-set halves
    type_line       TEXT,
    oracle_text     TEXT,
    power           TEXT,           -- TEXT: may be '*', '1+*'
    toughness       TEXT,
    loyalty         TEXT,
    defense         TEXT,
    colors          TEXT,           -- JSON array
    color_identity  TEXT,           -- JSON array
    color_count     INTEGER,        -- derived, for fast filtering
    produced_mana   TEXT,           -- JSON array
    keywords        TEXT,           -- JSON array
    layout          TEXT,
    is_reserved     INTEGER DEFAULT 0,
    is_game_changer INTEGER DEFAULT 0,   -- Commander bracket Game Changers list
    edhrec_rank     INTEGER,
    penny_rank      INTEGER,
    scryfall_uri    TEXT,
    ingested_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_card_name ON card(name);
CREATE INDEX IF NOT EXISTS idx_card_mv ON card(mana_value);
CREATE INDEX IF NOT EXISTS idx_card_edhrec ON card(edhrec_rank);

-- Faces of split/transform/MDFC cards. Matters: an MDFC's back may be a land.
CREATE TABLE IF NOT EXISTS card_face (
    oracle_id       TEXT NOT NULL REFERENCES card(oracle_id) ON DELETE CASCADE,
    face_index      INTEGER NOT NULL,
    name            TEXT,
    mana_cost       TEXT,
    type_line       TEXT,
    oracle_text     TEXT,
    power           TEXT,
    toughness       TEXT,
    loyalty         TEXT,
    colors          TEXT,           -- JSON array
    PRIMARY KEY (oracle_id, face_index)
);

-- Format legality. `format` is first-class everywhere in this schema.
CREATE TABLE IF NOT EXISTS legality (
    oracle_id   TEXT NOT NULL REFERENCES card(oracle_id) ON DELETE CASCADE,
    format      TEXT NOT NULL,      -- commander, modern, standard, pioneer, ...
    status      TEXT NOT NULL,      -- legal | not_legal | restricted | banned
    PRIMARY KEY (oracle_id, format)
);
CREATE INDEX IF NOT EXISTS idx_legality_fmt ON legality(format, status);

-- Physical printings (Scryfall "default-cards" bulk). Join target for ManaBox.
CREATE TABLE IF NOT EXISTS printing (
    scryfall_id     TEXT PRIMARY KEY,
    oracle_id       TEXT REFERENCES card(oracle_id) ON DELETE CASCADE,
    set_code        TEXT,
    set_name        TEXT,
    collector_number TEXT,
    rarity          TEXT,
    released_at     TEXT,
    lang            TEXT,
    is_promo        INTEGER DEFAULT 0,
    is_reprint      INTEGER DEFAULT 0,
    is_variation    INTEGER DEFAULT 0,
    finishes        TEXT,           -- JSON array
    image_normal    TEXT,
    price_usd       REAL,
    price_usd_foil  REAL,
    price_eur       REAL,
    price_tix       REAL
);
CREATE INDEX IF NOT EXISTS idx_printing_oracle ON printing(oracle_id);
CREATE INDEX IF NOT EXISTS idx_printing_set ON printing(set_code, collector_number);
CREATE INDEX IF NOT EXISTS idx_printing_released ON printing(released_at);

-- ---------------------------------------------------------------- inventory

CREATE TABLE IF NOT EXISTS collection_item (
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
CREATE INDEX IF NOT EXISTS idx_coll_oracle ON collection_item(oracle_id);
CREATE INDEX IF NOT EXISTS idx_coll_scryfall ON collection_item(scryfall_id);
CREATE INDEX IF NOT EXISTS idx_coll_batch ON collection_item(import_batch);

-- ---------------------------------------------------------------- decks

CREATE TABLE IF NOT EXISTS deck (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    format      TEXT NOT NULL,
    source      TEXT,               -- manabox | moxfield | manual
    source_ref  TEXT,
    notes       TEXT,
    created_at  TEXT
);

-- zone abstracts commander / sideboard / maindeck across all formats
CREATE TABLE IF NOT EXISTS deck_card (
    deck_id     INTEGER NOT NULL REFERENCES deck(id) ON DELETE CASCADE,
    oracle_id   TEXT NOT NULL REFERENCES card(oracle_id),
    zone        TEXT NOT NULL DEFAULT 'main',  -- main|side|commander|maybe
    quantity    INTEGER NOT NULL DEFAULT 1,
    scryfall_id TEXT,               -- specific print, when known
    PRIMARY KEY (deck_id, oracle_id, zone)
);
CREATE INDEX IF NOT EXISTS idx_deckcard_oracle ON deck_card(oracle_id);

-- ---------------------------------------------------------------- analysis

-- Card-intrinsic semantic annotations (the predicate ontology).
-- Versioned because oracle text receives errata and models get re-run.
CREATE TABLE IF NOT EXISTS card_predicate (
    oracle_id   TEXT NOT NULL REFERENCES card(oracle_id) ON DELETE CASCADE,
    predicate   TEXT NOT NULL,      -- e.g. 'creature_death_trigger'
    role        TEXT NOT NULL,      -- produces | consumes | is
    value       TEXT,               -- optional JSON params
    confidence  REAL DEFAULT 1.0,
    source      TEXT NOT NULL,      -- rule | llm:<model> | manual
    version     INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (oracle_id, predicate, role, version)
);
CREATE INDEX IF NOT EXISTS idx_pred_lookup ON card_predicate(predicate, role, version);

-- Format-conditioned scoring. Never store a global "power" number:
-- a 6-drop bomb is fine in Commander and unplayable in Modern.
CREATE TABLE IF NOT EXISTS card_score (
    oracle_id   TEXT NOT NULL REFERENCES card(oracle_id) ON DELETE CASCADE,
    format      TEXT NOT NULL,
    metric      TEXT NOT NULL,      -- power | playrate | synergy_prior | ...
    value       REAL NOT NULL,
    computed_at TEXT,
    PRIMARY KEY (oracle_id, format, metric)
);

-- Typed findings: identical shape from all three audit layers.
-- The engine emits these; the LLM only narrates them, never invents them.
CREATE TABLE IF NOT EXISTS finding (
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
CREATE INDEX IF NOT EXISTS idx_finding_deck ON finding(deck_id, run_id);

-- ---------------------------------------------------------------- meta

CREATE TABLE IF NOT EXISTS ingest_log (
    id          INTEGER PRIMARY KEY,
    source      TEXT NOT NULL,
    bulk_type   TEXT,
    updated_at  TEXT,               -- Scryfall's own timestamp for the dump
    row_count   INTEGER,
    started_at  TEXT,
    finished_at TEXT,
    status      TEXT
);
