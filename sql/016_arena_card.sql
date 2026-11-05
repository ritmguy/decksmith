-- Arena's card ids (`grpId`) -> the card they are (plans/brew-import.md D52,
-- D55). A Player.log names every card by this id and by nothing else.
--
-- Scryfall's `arena_id` alone could not read the log: on the 2026-10-15 dump,
-- 747 Historic-legal Arena cards had none on any printing (268 of them FRA,
-- the newest set), and 17 of the 153 ids in Chris's first real log went
-- unread -- among them his own Ancient Den, Drix Interlacer and special-art
-- basics. So one row per id from three sources, in this order of trust:
--   scryfall  -- `arena_id` on a printing; its oracle_id is taken as given.
--   17lands   -- the public `cards.csv` (CC BY 4.0), refreshed daily; the
--                name goes through `names.py` like any pasted name.
--   arena-db  -- Arena's own card database, uploaded by hand when the other
--                two lack an id (OM1's renamed printings); reduced to rows here
--                and never kept.
--
-- `oracle_id` is NULL when the name does not resolve TODAY. The row stays, so
-- the next refresh can heal it -- the `meta_deck_card.card_name` habit: the
-- index improves over time while the data does not. Card ids are the same for
-- every member, which is why this is corpus and not a user's file.
CREATE TABLE IF NOT EXISTS arena_card (
    grp_id      INTEGER PRIMARY KEY,
    oracle_id   TEXT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL
);
