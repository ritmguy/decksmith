-- Commander bracket support.
-- A card's value is bracket-conditional, so scoring gains a bracket dimension
-- and bracket rules are stored as DATA (WotC iterates on them), not code.

ALTER TABLE deck ADD COLUMN target_bracket INTEGER;   -- 1..5, user's intent
ALTER TABLE deck ADD COLUMN detected_bracket INTEGER; -- what the list actually is

-- card_score is keyed (oracle_id, format, metric); bracket refines `format`
-- via keys like 'commander:b3'. Kept as a lookup so it stays queryable.
CREATE TABLE IF NOT EXISTS bracket (
    id          INTEGER PRIMARY KEY,   -- 1..5
    slug        TEXT NOT NULL,
    name        TEXT NOT NULL,
    description TEXT
);

-- One row per constraint per bracket. Engine reads these; nothing hardcoded.
CREATE TABLE IF NOT EXISTS bracket_rule (
    bracket_id  INTEGER NOT NULL REFERENCES bracket(id) ON DELETE CASCADE,
    rule        TEXT NOT NULL,    -- game_changers | mass_land_denial |
                                  -- extra_turns | two_card_combo | tutors
    limit_kind  TEXT NOT NULL,    -- max_count | forbidden | allowed | discouraged
    limit_value INTEGER,          -- NULL when not a count
    note        TEXT,
    source_rev  TEXT,             -- which published revision this reflects
    PRIMARY KEY (bracket_id, rule, source_rev)
);
