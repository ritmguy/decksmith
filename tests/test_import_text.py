"""Pasted-decklist import: the web's answer to `decksmith import`.

The parser is tested without a corpus (it is pure), the importer against the
test copy. The dialects covered are the ones a pod actually pastes: Moxfield
sections, Arena "(SET) 123" suffixes, MTGO "SB:", Archidekt markers.
"""

import pytest

from decksmith import db, edit as E  # noqa: E402

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")


# -------------------------------------------------------------------- parse

def test_parse_reads_sections_and_quantities():
    got = E.parse_decklist(
        "Commander\n1 Aurelia, Exemplar of Justice\n\n"
        "Deck\n4x Lightning Bolt\nSol Ring\n\n"
        "Sideboard\n2 Rest in Peace\n")
    assert (1, "Aurelia, Exemplar of Justice", "commander") in got
    assert (4, "Lightning Bolt", "main") in got
    assert (1, "Sol Ring", "main") in got
    assert (2, "Rest in Peace", "side") in got


def test_parse_strips_export_noise():
    """Arena printing suffixes, foil stars, category tags, comments."""
    got = E.parse_decklist(
        "1 Sol Ring (C21) 125 *F*\n"
        "1 Arcane Signet [Ramp]\n"
        "SB: 1 Rest in Peace\n"
        "1 Kodama of the East Tree *CMDR*\n"
        "# a comment\n// another\n")
    assert (1, "Sol Ring", "main") in got
    assert (1, "Arcane Signet", "main") in got
    assert (1, "Rest in Peace", "side") in got
    assert (1, "Kodama of the East Tree", "commander") in got
    assert len(got) == 4


def test_archidekt_category_tags_carry_the_zone():
    """S12. Archidekt writes the zone INSIDE the category tag, and the noise
    pass strips every tag -- so its commander, sideboard and maybeboard all
    landed in `main`. Reproduced 2026-09-15: three off-colour maybeboard cards
    became a COLOR_IDENTITY error and a bracket jump on a deck holding none."""
    got = E.parse_decklist(
        "1x Aurelia, Exemplar of Justice (mh2) 191 [Commander{top}]\n"
        "1x Sol Ring (c21) 125 *F* [Ramp] ^Have,#37d67a^\n"
        "1x Rhystic Study [Maybeboard{noDeck}{noPrice}]\n"
        "1x Rest in Peace [Removal,Sideboard{noDeck}]\n"
        "1x Treasure Token [Tokens{noDeck}]\n")
    assert got == [(1, "Aurelia, Exemplar of Justice", "commander"),
                   (1, "Sol Ring", "main"),
                   (1, "Rhystic Study", "maybe"),
                   (1, "Rest in Peace", "side"),
                   (1, "Treasure Token", "maybe")]


def test_arena_companion_goes_to_the_sideboard():
    got = E.parse_decklist("Companion\n1 Lurrus of the Dream-Den\n\n"
                           "Deck\n4 Lightning Bolt\n")
    assert got == [(1, "Lurrus of the Dream-Den", "side"),
                   (4, "Lightning Bolt", "main")]


def test_a_star_collector_number_is_a_printing_suffix():
    """`(SLD) 123★` did not match the suffix pattern, so the name kept it and
    failed to resolve."""
    assert E.parse_decklist("1 Sol Ring (SLD) 1512★\n1 Brainstorm (STA) 13★ *F*\n") == [
        (1, "Sol Ring", "main"), (1, "Brainstorm", "main")]


_MTGO = "4 Lightning Bolt\n4 Monastery Swiftspear\n52 Mountain\n\n3 Rest in Peace\n2 Pyroclasm\n"


def test_mtgo_blank_line_sideboard_needs_the_format():
    """MTGO's .txt export has no headers: maindeck, blank line, sideboard.
    Without a format nothing is inferred -- `verify_draft` parses that way."""
    assert E.parse_decklist(_MTGO, "modern")[-2:] == [
        (3, "Rest in Peace", "side"), (2, "Pyroclasm", "side")]
    assert all(z == "main" for _, _, z in E.parse_decklist(_MTGO))


def test_mtgo_inference_refuses_what_is_not_a_sideboard():
    """A blank line is also how people group a list by type."""
    three_blocks = "20 Mountain\n\n4 Lightning Bolt\n\n4 Monastery Swiftspear\n"
    assert all(z == "main" for _, _, z in E.parse_decklist(three_blocks, "modern"))
    too_big = "36 Lightning Bolt\n\n24 Mountain\n"
    assert all(z == "main" for _, _, z in E.parse_decklist(too_big, "modern"))
    headed = "Deck\n56 Mountain\n\n4 Lightning Bolt\n"
    assert all(z == "main" for _, _, z in E.parse_decklist(headed, "modern"))
    marked = "56 Mountain\nSB: 1 Pyroclasm\n\n4 Lightning Bolt\n"
    assert [z for _, _, z in E.parse_decklist(marked, "modern")] == ["main", "side", "main"]


def test_a_commander_list_ending_in_one_card_names_its_commander():
    text = "1 Sol Ring\n98 Mountain\n\n1 Aurelia, Exemplar of Justice\n"
    assert E.parse_decklist(text, "commander")[-1] == (
        1, "Aurelia, Exemplar of Justice", "commander")
    # Commander has no sideboard: a bigger trailing block stays in the deck.
    two = "1 Sol Ring\n97 Mountain\n\n1 Aurelia, Exemplar of Justice\n1 Arcane Signet\n"
    assert all(z == "main" for _, _, z in E.parse_decklist(two, "commander"))


def test_parse_skips_arena_about_block():
    got = E.parse_decklist("About\nName Boros Burn\n\nDeck\n4 Lightning Bolt\n")
    assert got == [(4, "Lightning Bolt", "main")]


# ------------------------------------------------------------------- import

def test_import_creates_a_deck_that_audits():
    """The loop the feature exists for: paste a list, get an audited deck."""
    from decksmith import audit as A
    conn = db.connect()
    r = E.import_text(conn, "Pasted", "commander",
                      "Commander\n1 Aurelia, Exemplar of Justice\n"
                      "Deck\n1 Sol Ring\n1 Arcane Signet\n30 Mountain\n")
    assert r["unresolved"] == []
    assert r["commander"] == "Aurelia, Exemplar of Justice"
    assert r["cards"] == 33
    row = conn.execute("SELECT zone FROM deck_card dc JOIN card c USING(oracle_id)"
                       " WHERE deck_id=? AND c.name LIKE 'Aurelia,%'",
                       (r["deck_id"],)).fetchone()
    assert row[0] == "commander"
    assert A.audit(conn, r["deck_id"])          # findings render, not a crash
    conn.execute("DELETE FROM deck WHERE id=?", (r["deck_id"],)); conn.commit()


def test_import_reports_the_typo_instead_of_failing():
    conn = db.connect()
    r = E.import_text(conn, "Typos", "commander",
                      "1 Sol Ring\n1 Lighming Bolt\n")
    assert r["cards"] == 1
    assert r["unresolved"] == ["Lighming Bolt"]
    conn.execute("DELETE FROM deck WHERE id=?", (r["deck_id"],)); conn.commit()


def test_import_resolves_a_split_card_by_either_face():
    """Faces resolve -- both of them, which the paste import's own resolver
    never did. `Fire` is NOT one: `Fire // Ice` and `Start // Fire` both claim
    it, so it comes back unresolved rather than as whichever card came first.
    It used to be Fire // Ice here and Start // Fire in the tournament index."""
    conn = db.connect()
    r = E.import_text(conn, "Faces", "commander", "1 Ice\n1 Wear/Tear\n1 Fire\n")
    try:
        got = {n for (n,) in conn.execute(
            "SELECT c.name FROM deck_card dc JOIN card c USING(oracle_id)"
            " WHERE dc.deck_id=?", (r["deck_id"],))}
        assert got == {"Fire // Ice", "Wear // Tear"}
        assert r["unresolved"] == ["Fire"]
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (r["deck_id"],)); conn.commit()


def test_import_refuses_an_empty_paste():
    with pytest.raises(E.EditError):
        E.import_text(db.connect(), "Empty", "commander", "\n\n# nothing\n")


# --------------------------------------------------------------------- name
# A drafted deck names itself, and the name rides in the Arena `About` block
# the parser already skips -- so the same text is a decklist to one function
# and a title to the other, with no new dialect between them.

def test_parse_deck_name_reads_the_about_block():
    assert E.parse_deck_name(
        "About\nName Jeskai Spice\n\nDeck\n4 Lightning Bolt\n") == "Jeskai Spice"
    assert E.parse_deck_name(
        "About\nName: Meren Reanimator\nDeck\n1 Sol Ring\n") == "Meren Reanimator"


def test_a_named_list_still_parses_as_a_list():
    """The two readings of one text must not interfere: the About block is
    metadata to the parser and a title to `parse_deck_name`."""
    text = "About\nName Jeskai Spice\n\nDeck\n4 Lightning Bolt\n"
    assert E.parse_decklist(text) == [(4, "Lightning Bolt", "main")]


def test_parse_deck_name_is_empty_when_there_is_no_block():
    assert E.parse_deck_name("Deck\n4 Lightning Bolt\n") == ""
    assert E.parse_deck_name("") == ""


def test_unique_deck_name_numbers_a_taken_name():
    """Both write paths share this now. The LLM build had no de-dupe at all,
    which is how one user's file ended up with two decks called Aurelia."""
    conn = db.connect()
    taken = conn.execute("SELECT name FROM deck ORDER BY id").fetchone()[0]
    assert E.unique_deck_name(conn, taken) == f"{taken} (2)"
    assert E.unique_deck_name(conn, "Nothing Is Called This") == "Nothing Is Called This"
    assert E.unique_deck_name(conn, "   ") == "New deck"


def test_a_deck_id_is_never_reused():
    """`INTEGER PRIMARY KEY` is a rowid alias, so SQLite hands the largest free
    rowid to the next insert -- delete the newest deck, make another, and the
    new one wears the dead deck's number. Measured live on deck 199, where the
    Ask tab then showed the DELETED deck's conversation under its replacement
    and posted it back as history, so the model apologised for card names it
    had never got wrong.
    """
    conn = db.connect()
    a = E.create_deck(conn, "seq test A", "commander")
    b = E.create_deck(conn, "seq test B", "commander")
    assert b > a
    E.delete_deck(conn, b)
    c = E.create_deck(conn, "seq test C", "commander")
    try:
        assert c != b, "the freed id came back -- a deleted deck's URL now opens this one"
        assert c > b
    finally:
        for did in (a, c):
            E.delete_deck(conn, did)


def test_the_id_sequence_catches_up_to_a_bulk_ingest():
    """`MAX(id)` is read alongside the stored mark, so a deck inserted by a path
    that does not come through `create_deck` -- the ManaBox and Archidekt
    ingests both write their own INSERT -- cannot leave the sequence behind and
    collide with it later."""
    conn = db.connect()
    high = conn.execute("SELECT COALESCE(MAX(id),0) FROM deck").fetchone()[0] + 500
    conn.execute("INSERT INTO deck (id, name, format, created_at) VALUES (?,?,?,?)",
                 (high, "bulk ingest", "commander", "2026-01-01T00:00:00Z"))
    conn.commit()
    nxt = E.create_deck(conn, "after the ingest", "commander")
    try:
        assert nxt > high
    finally:
        conn.execute("DELETE FROM deck WHERE id IN (?,?)", (high, nxt))
        conn.commit()


# ------------------------------------------------------------------- export
# The export exists so a deck can LEAVE, and the only proof that it can is
# that this app's own parser reads back what it wrote. Anything that drifts
# apart -- a header word, a quantity form -- fails here first.

def test_export_writes_the_sectioned_dialect():
    text = E.format_decklist([
        {"zone": "commander", "name": "Aurelia, Exemplar of Justice", "quantity": 1},
        {"zone": "main", "name": "Sol Ring", "quantity": 1},
        {"zone": "main", "name": "Arcane Signet", "quantity": 1},
        {"zone": "side", "name": "Rest in Peace", "quantity": 2}])
    assert text == ("Commander\n1 Aurelia, Exemplar of Justice\n\n"
                    "Deck\n1 Arcane Signet\n1 Sol Ring\n\n"
                    "Sideboard\n2 Rest in Peace\n")


def test_export_omits_headers_for_a_one_zone_deck():
    """A lone "Deck" line is a header standing for nothing, and a bare list is
    what a 60-card deck gets pasted as."""
    assert E.format_decklist([
        {"zone": "main", "name": "Lightning Bolt", "quantity": 4},
        {"zone": "main", "name": "Mountain", "quantity": 20}]) == (
        "4 Lightning Bolt\n20 Mountain\n")


def test_export_round_trips_through_the_parser():
    cards = [{"zone": "commander", "name": "Kodama of the East Tree", "quantity": 1},
             {"zone": "main", "name": "Sol Ring", "quantity": 1},
             {"zone": "main", "name": "Forest", "quantity": 30},
             {"zone": "side", "name": "Rest in Peace", "quantity": 2},
             {"zone": "maybe", "name": "Arcane Signet", "quantity": 1}]
    got = E.parse_decklist(E.format_decklist(cards))
    assert sorted(got) == sorted((c["quantity"], c["name"], c["zone"]) for c in cards)


def test_export_of_nothing_is_empty_not_a_stray_newline():
    assert E.format_decklist([]) == ""


def test_an_archidekt_import_keeps_maybe_out_of_the_deck():
    """End to end through the database: the zones the tags name are the zones
    the rows land in."""
    conn = db.connect()
    r = E.import_text(conn, "Archidekt paste", "commander",
                      "1x Aurelia, Exemplar of Justice [Commander{top}]\n"
                      "1x Sol Ring [Ramp]\n"
                      "1x Rhystic Study [Maybeboard{noDeck}{noPrice}]\n")
    try:
        zones = dict(conn.execute(
            "SELECT c.name, dc.zone FROM deck_card dc JOIN card c USING(oracle_id)"
            " WHERE dc.deck_id=?", (r["deck_id"],)))
        assert zones == {"Aurelia, Exemplar of Justice": "commander",
                         "Sol Ring": "main", "Rhystic Study": "maybe"}
        assert r["commander"] == "Aurelia, Exemplar of Justice"
    finally:
        E.delete_deck(conn, r["deck_id"])


def test_paste_to_update_reads_an_mtgo_list_with_the_decks_format():
    conn = db.connect()
    did = E.create_deck(conn, "mtgo update test", "modern")
    try:
        d = E.diff_text(conn, did, _MTGO)
        side = {(x["name"], x["zone"]) for x in d["add"] if x["zone"] == "side"}
        assert side == {("Rest in Peace", "side"), ("Pyroclasm", "side")}
    finally:
        E.delete_deck(conn, did)
