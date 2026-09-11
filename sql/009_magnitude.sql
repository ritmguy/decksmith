-- How MUCH, not just what kind.
--
-- `card_predicate` answers "is this ramp" and its `value` column is prose --
-- {"note": "Mana rock producing two colors"} on 31 cards, {"note": "Mana
-- dork"} on 20. So a role budget can say "13 ramp cards, median 13 for the
-- population" and can never say how much mana that is.
--
-- Filled from `data/db/magic.db` (a co-worker's parse of oracle text into
-- structured abilities, 34,566 playable cards). Only the quantities that
-- survive a gate get here: 41,288 of its 57,697 ability rows carry a number
-- with no declared assumption, no `scales_with` and no X. The 16,409 that do
-- NOT are the ones where a number would be invented -- Krenko, Mob Boss and
-- Hordeling Outburst both read `units=3.0` and only one of them is real.
--
-- Three states, and the difference between them is the whole point:
--   * a row with `units`      -- measured
--   * a row with `units` NULL -- the ability is there and is NOT measurable
--   * no row at all           -- ask `_indexed` before concluding anything
-- `_indexed` marks a card magic.db's ability parse actually covered. Its build
-- is truncated (runs b031/b032/b033 indexed 156/13/6 of ~1000 each), so 4,237
-- text-bearing cards have no abilities parsed -- Deflecting Swat, Panharmonicon,
-- Endurance, Spellskite among them. Those must read as unknown, never as zero.
CREATE TABLE IF NOT EXISTS card_magnitude (
    oracle_id  TEXT NOT NULL REFERENCES card(oracle_id) ON DELETE CASCADE,
    action     TEXT NOT NULL,   -- ADD_MANA | DRAW | GAIN_LIFE | CREATE_TOKEN | _indexed
    units      REAL,            -- NULL: present but not measurable
    unit       TEXT,            -- mana | cards | life | 1/1 tokens | ...
    abilities  INTEGER NOT NULL DEFAULT 0,  -- summable ability rows behind `units`
    held       INTEGER NOT NULL DEFAULT 0,  -- rows the gate refused
    source     TEXT NOT NULL,
    PRIMARY KEY (oracle_id, action)
);
CREATE INDEX IF NOT EXISTS idx_magnitude_action ON card_magnitude(action);
