-- The name a printing carries on the card, when it differs from the oracle name.
--
-- MTGO cannot use the Universes Beyond licences, so those cards ship there in
-- digital-only sets under in-universe names: `om1` ("Through the Omenpaths")
-- prints Marvel's Spider-Man cards, and its `Detect Intrusion` is the card
-- Scryfall names `Spider-Sense`. Same oracle_id, different printed name.
--
-- Tournament decklists come FROM MTGO, so they use the printed names, and the
-- corpus indexed only oracle names. That left 34 distinct cards and 4,360
-- maindeck slots permanently unresolvable -- including one card in 753 decks.
-- Scryfall has carried `printed_name` all along; the ingest simply dropped it.
ALTER TABLE printing ADD COLUMN printed_name TEXT;
CREATE INDEX IF NOT EXISTS idx_printing_printed_name
    ON printing(printed_name) WHERE printed_name IS NOT NULL;
