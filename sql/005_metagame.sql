-- Constructed metagame from tournament results.
-- Source: brossignol/MTGODecklistCache (maintained fork; upstream is 14 months
-- stale). Licence is undeclared, so this data is pulled at runtime and cached
-- locally -- never redistributed or baked into an image.
CREATE TABLE IF NOT EXISTS meta_event (
    id           TEXT PRIMARY KEY,   -- repo-relative path, stable and unique
    source       TEXT NOT NULL,      -- mtgo.com_limited_data | melee.gg | ...
    format       TEXT,               -- modern | pioneer | legacy | ...
    name         TEXT,
    date         TEXT,
    deck_count   INTEGER,
    -- Records the repo commit the data came from. A volunteer-maintained fork
    -- can stall; without this a frozen metagame looks like a quiet one.
    source_sha   TEXT,
    ingested_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_meta_event_fmt ON meta_event(format, date DESC);

CREATE TABLE IF NOT EXISTS meta_deck (
    id         INTEGER PRIMARY KEY,
    event_id   TEXT NOT NULL REFERENCES meta_event(id) ON DELETE CASCADE,
    player     TEXT,
    result     TEXT,                 -- as published, e.g. "5-0" or "1st Place"
    wins       INTEGER,
    losses     INTEGER,
    anchor_uri TEXT
);
CREATE INDEX IF NOT EXISTS idx_meta_deck_event ON meta_deck(event_id);

CREATE TABLE IF NOT EXISTS meta_deck_card (
    deck_id   INTEGER NOT NULL REFERENCES meta_deck(id) ON DELETE CASCADE,
    card_name TEXT NOT NULL,         -- kept raw: unmatched names must stay visible
    oracle_id TEXT,                  -- NULL when the name did not resolve
    zone      TEXT NOT NULL,         -- main | side
    count     INTEGER NOT NULL,
    PRIMARY KEY (deck_id, card_name, zone)
);
CREATE INDEX IF NOT EXISTS idx_meta_card_oracle ON meta_deck_card(oracle_id, zone);
