-- What a card CARES ABOUT and what it SUPPLIES, as facts decksmith owns.
--
-- A role says what a card is for (ramp, removal). It cannot say Emry, Lurker of
-- the Loch belongs in an artifact deck: she is a Merfolk Wizard, and the word
-- "artifact" on her is in a keyword and a graveyard target. Nor can it say
-- Consider beats Ponder in a dredge deck, where EDHREC ranks them 383 and 142.
--
-- Filled from the JSON readings in `data/db/magic.db` (`card_reading`), NOT its
-- flat `ability_index`: the index holds 81 keyword rows against 15,177 keyword
-- abilities in the JSON and never carries a CHOOSE_TARGETS effect, which is
-- where both of Emry's artifact references live.
--
-- Deliberately narrow. magic.db is a frozen snapshot of a pipeline its author
-- has moved on from, so nothing downstream may depend on its schema -- only
-- `mechanics.read` knows that, and `source` is here so decksmith's own
-- annotation pass can write the same facts for sets the file never saw.
--
-- `side`:  wants | gives | hostile | _read
-- `broad`: the reference named two or more type groups ("artifact or
--          creature"). Never counted toward a deck's appetite.
-- `_read` marks a card the source covered at all, for the same reason as
-- `card_predicate._annotated` and `card_magnitude._indexed`: without it "no
-- facts" cannot be told apart from "never read".
CREATE TABLE IF NOT EXISTS card_mechanic (
    oracle_id  TEXT NOT NULL REFERENCES card(oracle_id) ON DELETE CASCADE,
    side       TEXT NOT NULL,
    subject    TEXT NOT NULL,   -- artifact | zombie | graveyard | death | ...
    how        TEXT NOT NULL,   -- trigger | scales | cost | makes | answers | ...
    broad      INTEGER NOT NULL DEFAULT 0,
    source     TEXT NOT NULL,
    PRIMARY KEY (oracle_id, side, subject, how)
);
CREATE INDEX IF NOT EXISTS idx_mechanic_subject ON card_mechanic(subject, side);
