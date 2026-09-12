-- `card_magnitude` needed the zone a card comes FROM, not just the action.
--
-- `recursion` is defined by a zone, not a verb: "moves a card out of YOUR OWN
-- graveyard". Keyed on action alone the table cannot express that, and the
-- action is not a safe proxy -- **RETURN_TO_HAND is 768 rows from the
-- battlefield against 721 from a graveyard**, so a recursion total built on
-- the action would count every Unsummon in the format. EXILE-from-graveyard
-- is the same trap pointing the other way: 487 rows, and they are graveyard
-- HATE (Rakdos Charm), which the role definition excludes by name.
--
-- Cheap to add: of the five actions already imported, all are zone_from
-- 'none' except DRAW, which carries 171 'library' rows meaning the same thing
-- as its 3,222 'none' ones. Nothing else fragments.
--
-- Recreated rather than ALTERed because the PRIMARY KEY gains a column, and
-- `magnitude.import_from` rewrites every row anyway.
DROP TABLE IF EXISTS card_magnitude;
CREATE TABLE card_magnitude (
    oracle_id  TEXT NOT NULL REFERENCES card(oracle_id) ON DELETE CASCADE,
    action     TEXT NOT NULL,   -- ADD_MANA | DRAW | ... | _indexed
    zone_from  TEXT NOT NULL DEFAULT 'none',   -- graveyard | library | none | ...
    units      REAL,            -- NULL: present but not measurable
    unit       TEXT,
    abilities  INTEGER NOT NULL DEFAULT 0,
    held       INTEGER NOT NULL DEFAULT 0,
    source     TEXT NOT NULL,
    PRIMARY KEY (oracle_id, action, zone_from)
);
CREATE INDEX IF NOT EXISTS idx_magnitude_action ON card_magnitude(action);
