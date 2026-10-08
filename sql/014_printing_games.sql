-- Which games a printing exists in: Scryfall's `games` array, e.g.
-- ["paper","mtgo","arena"], stored as JSON text like `finishes`.
--
-- Wildcards are spent by RARITY, and a card's Arena rarity is the rarity of its
-- Arena printing, which is not always its paper one. Without this column the
-- only rarity on hand is whichever printing a query happens to pick
-- (plans/brew.md D16). NULL until the next `ingest printings` fills it.
ALTER TABLE printing ADD COLUMN games TEXT;
