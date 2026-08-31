-- Archetype definitions from Badaro/MTGOFormatData, and the assignment of
-- ingested tournament decks to them.
CREATE TABLE IF NOT EXISTS archetype (
    id          INTEGER PRIMARY KEY,
    format      TEXT NOT NULL,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL,       -- archetype | fallback
    include_color INTEGER DEFAULT 0, -- prefix the deck's colours to the name
    definition  TEXT NOT NULL,       -- raw JSON, so re-matching needs no refetch
    source_sha  TEXT,
    UNIQUE (format, name, kind)
);

ALTER TABLE meta_deck ADD COLUMN archetype TEXT;
ALTER TABLE meta_deck ADD COLUMN archetype_kind TEXT;   -- archetype|fallback|unmatched
CREATE INDEX IF NOT EXISTS idx_meta_deck_arch ON meta_deck(archetype);
