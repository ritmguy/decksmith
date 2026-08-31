-- MTGJSON AtomicCards fields that Scryfall does not provide.
-- salt is a SOCIAL axis, orthogonal to the bracket power axis:
-- Sol Ring is high power / near-zero salt; Armageddon is the inverse.
ALTER TABLE card ADD COLUMN salt REAL;              -- edhrecSaltiness 0..4
ALTER TABLE card ADD COLUMN leadership TEXT;        -- JSON leadershipSkills
ALTER TABLE card ADD COLUMN can_command INTEGER DEFAULT 0;
ALTER TABLE card ADD COLUMN types TEXT;             -- JSON array
ALTER TABLE card ADD COLUMN subtypes TEXT;          -- JSON array (tribal)
ALTER TABLE card ADD COLUMN supertypes TEXT;        -- JSON array
CREATE INDEX IF NOT EXISTS idx_card_salt ON card(salt);
CREATE INDEX IF NOT EXISTS idx_card_command ON card(can_command);
