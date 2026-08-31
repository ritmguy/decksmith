-- Commander Spellbook combo corpus.
-- Combos are the win-condition graph: `produces` is a curated feature
-- vocabulary ("Infinite creature ETB"), and bracket_tag rates each combo's
-- power on Spellbook's own scale, which gates a deck's Commander bracket.
CREATE TABLE IF NOT EXISTS combo (
    id                TEXT PRIMARY KEY,
    status            TEXT,
    identity          TEXT,
    bracket_tag       TEXT,     -- R Ruthless S Spicy P Powerful O Oddball
                                -- C Core  E Exhibition  B Banned
    popularity        INTEGER,
    mana_needed       TEXT,
    mana_value_needed INTEGER,
    card_count        INTEGER,
    template_count    INTEGER,  -- combos needing a CATEGORY (e.g. "a sac outlet")
    description       TEXT,
    notable_prereqs   TEXT
);
CREATE INDEX IF NOT EXISTS idx_combo_bracket ON combo(bracket_tag);
CREATE INDEX IF NOT EXISTS idx_combo_pop ON combo(popularity DESC);
CREATE INDEX IF NOT EXISTS idx_combo_size ON combo(card_count);

CREATE TABLE IF NOT EXISTS combo_card (
    combo_id   TEXT NOT NULL REFERENCES combo(id) ON DELETE CASCADE,
    oracle_id  TEXT NOT NULL,
    quantity   INTEGER DEFAULT 1,
    must_be_commander INTEGER DEFAULT 0,
    zones      TEXT,
    PRIMARY KEY (combo_id, oracle_id)
);
CREATE INDEX IF NOT EXISTS idx_combocard_oracle ON combo_card(oracle_id);

CREATE TABLE IF NOT EXISTS combo_produces (
    combo_id TEXT NOT NULL REFERENCES combo(id) ON DELETE CASCADE,
    feature  TEXT NOT NULL,
    PRIMARY KEY (combo_id, feature)
);
CREATE INDEX IF NOT EXISTS idx_produces_feature ON combo_produces(feature);

CREATE TABLE IF NOT EXISTS combo_legality (
    combo_id TEXT NOT NULL REFERENCES combo(id) ON DELETE CASCADE,
    format   TEXT NOT NULL,
    PRIMARY KEY (combo_id, format)
);
