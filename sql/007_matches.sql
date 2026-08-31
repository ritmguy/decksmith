-- Round-by-round results and final standings.
--
-- Dropped on the first metagame ingest, which limited sideboard analysis to
-- "what is popular" instead of "what actually beats archetype X". Sideboarding
-- is optimisation against a weighted opponent field; these tables are what
-- supply the weights.
CREATE TABLE IF NOT EXISTS meta_match (
    id        INTEGER PRIMARY KEY,
    event_id  TEXT NOT NULL REFERENCES meta_event(id) ON DELETE CASCADE,
    round     TEXT,
    player1   TEXT,
    player2   TEXT,
    p1_games  INTEGER,      -- games won, from "2-1-0"
    p2_games  INTEGER,
    draws     INTEGER,
    winner    TEXT          -- player name, or NULL for a draw/bye
);
CREATE INDEX IF NOT EXISTS idx_match_event ON meta_match(event_id);
CREATE INDEX IF NOT EXISTS idx_match_p1 ON meta_match(event_id, player1);
CREATE INDEX IF NOT EXISTS idx_match_p2 ON meta_match(event_id, player2);

CREATE TABLE IF NOT EXISTS meta_standing (
    event_id  TEXT NOT NULL REFERENCES meta_event(id) ON DELETE CASCADE,
    player    TEXT NOT NULL,
    rank      INTEGER,
    points    INTEGER,
    wins      INTEGER,
    losses    INTEGER,
    draws     INTEGER,
    omwp      REAL,         -- opponents' match win percentage
    gwp       REAL,         -- game win percentage
    PRIMARY KEY (event_id, player)
);
