"""Reach and capability (plans/brew.md P3a): the read tools `card`, `search`,
`reach`, `field` and `archetype`, measured against the live data copy.

The acceptance test is the 2026-10-08 sketch Chris and the engine made by hand
for The Theorist, Jace Beleren ({2}{U}{U}): Azorius Control can cast it, the
splash-blue decks cannot, and Esper is an empty spot. The sketch was a scratch
count, so these assert its SHAPE, never its numbers.
"""
import json
import time

import pytest

from decksmith import db, mana, reach, tools

THEORIST = "The Theorist, Jace Beleren"


@pytest.fixture(scope="module")
def conn():
    # The corpus read-only over an empty member: the shape `tools.Ctx` gets on
    # a real request, and nothing here can write the copy either.
    c = db.connect_shared()
    yield c
    c.close()


def ctx(conn, fmt="modern"):
    return tools.Ctx(conn=conn, deck_id=0, fmt=fmt)


@pytest.fixture(scope="module")
def theorist(conn):
    return tools.call(ctx(conn), "reach", {"card": THEORIST})


# --- the acceptance test -------------------------------------------------------

def test_azorius_control_is_a_home_for_theorist(theorist):
    """Azorius Control plays cards like it (the two Teferis) and runs the 20
    blue sources UU on turn 4 needs."""
    assert theorist["reliable"] and theorist["population"] >= reach.MIN_DECKS
    assert theorist["pips"] == {"U": 2} and theorist["needs"] == {"U": 20}
    row = next(r for r in theorist["played_by"] if r["archetype"] == "Azorius Control")
    assert row["castable"] >= 0.9, row
    assert row["home"], row
    assert "Teferi, Time Raveler" in row["plays"]


def test_splash_blue_decks_are_flagged_short_on_uu(theorist):
    """The sketch's other half: most blue decks run 13-17 sources and cannot
    cast UU on time. Grixis Frog, where it shows up, must read under 0.9; and
    every row's verdict must agree with its own median, which is the check
    that the flag means what it says."""
    frog = [r for r in theorist["played_by"] if r["archetype"] == "Grixis Frog"]
    for r in frog:
        assert r["castable"] < 0.9, r
    need = theorist["needs"]["U"]
    for r in theorist["played_by"]:
        u = r["sources_median"]["U"]
        if u <= need - 1:
            assert r["castable"] < 0.9 and not r["home"], r
        if u >= need + 1:
            assert r["castable"] >= 0.9, r
    # Esper Blink (Yore Blink before 2026-11-05) is the case the mana filter
    # exists for: an Esper deck that plays Teferi, Time Raveler at splash-blue
    # sources.
    short = [r for r in theorist["played_by"] if r["castable"] < 0.9]
    assert short, "every blue deck in Modern casting UU on time is not the field"


def test_esper_is_open_and_azorius_is_not(theorist):
    """Chris named the empty spot: no Esper control deck. Azorius is taken by
    Azorius Control, so it must not be offered as open."""
    opens = {o["colours"]: o for o in theorist["open"]}
    assert "WUB" in opens, [o["colours"] for o in theorist["open"]]
    assert "WU" not in opens
    esper = opens["WUB"]
    assert esper["name"] == "Esper"
    assert esper["mana"]["reaching"] >= reach.MIN_CARD_DECKS
    assert "20+ U" in esper["why"]
    # The job that makes it control-ish is the engine's own reading.
    assert {"card_advantage", "removal_spot"} <= set(theorist["roles"])


def test_like_it_is_the_job_not_the_colour(theorist):
    """Cards like Theorist share two of its roles at 3-5 mana: the Teferis and
    Jace, the Mind Sculptor, not every blue card-advantage spell."""
    names = [c["name"] for c in theorist["like_it"]]
    assert "Teferi, Time Raveler" in names
    assert "Jace, the Mind Sculptor" in names
    assert len(names) <= reach.LIKE_SHOWN <= theorist["like_it_total"]
    for c in theorist["like_it"]:
        assert len(set(c["roles"]) & set(theorist["roles"])) >= 2, c


# --- the 1v1 reading of a Commander role ----------------------------------------

def test_per_opponent_removal_reads_as_spot_removal_in_a_duel(conn):
    """Theorist's -2 bounces one creature per opponent: a sweep at a four-
    player table (the annotation, written for Commander) and one bounce 1v1."""
    modern = tools.call(ctx(conn), "card", {"name": THEORIST})
    assert "removal_spot" in modern["roles"] and "removal_mass" not in modern["roles"]
    assert "removal_mass" in modern["roles_note"]
    edh = tools.call(ctx(conn, "commander"), "card", {"name": THEORIST})
    assert "removal_mass" in edh["roles"]
    assert "roles_note" not in edh


@pytest.mark.parametrize("text,spot", [
    ("Choose one —\n• Each opponent sacrifices a nontoken creature of their choice.", True),
    ("−2: For each opponent, return up to one target artifact or creature that "
     "player controls to its owner's hand.", True),
    ("Destroy all creatures. They can't be regenerated.", False),
    ("Target opponent sacrifices half the creatures they control of their "
     "choice, rounded up.", False),
    ("Choose a number between 0 and 13. Each player sacrifices that many "
     "creatures of their choice.", False),
    ("Each opponent sacrifices a creature. Then each creature gets -1/-1 "
     "until end of turn.", False),
])
def test_one_v_one_is_narrow(text, spot):
    """Only per-opponent removal is re-read; a real sweep never is."""
    got = reach._one_v_one(frozenset({"removal_mass"}), text)
    assert (got == {"removal_spot"}) is spot


# --- card -----------------------------------------------------------------------

def test_card_reads_a_new_card_honestly(conn):
    c = tools.call(ctx(conn), "card", {"name": THEORIST})
    assert c["mana_cost"] == "{2}{U}{U}" and c["legal"] == "legal"
    assert c["arena"] is True and c["roles_read"] is True
    assert c["rarity"] == "mythic"
    # magic.db stops before Reality Fracture: "not read", never "does nothing".
    assert set(c["mechanics"]) == {"read", "wants", "gives", "hostile"}


def test_card_fills_faces(conn):
    """A transform card's text lives on its faces (cardtext.py)."""
    c = tools.call(ctx(conn), "card", {"name": "Journey to Eternity"})
    assert "Atzal" in c["text"] and c["mana_cost"]


def test_card_gives_each_faces_body(conn):
    """Brew 218's model would not price Traxos without its power and
    toughness (2026-10-13). A transform card reads face by face; a card with
    no body says so with an empty list, not a missing key."""
    def stats(name):
        return tools.call(ctx(conn, "historic"), "card", {"name": name})["stats"]
    assert stats("Traxos, Academy Guardian") == [
        {"face": "Traxos, Academy Guardian", "power": "1", "toughness": "5"}]
    assert stats("Tamiyo, Inquisitive Student") == [
        {"face": "Tamiyo, Inquisitive Student", "power": "0", "toughness": "3"},
        {"face": "Tamiyo, Seasoned Scholar", "loyalty": "2"}]
    assert stats("Bonecrusher Giant") == [
        {"face": "Bonecrusher Giant", "power": "4", "toughness": "3"}]
    assert stats("Get Lost") == []


def test_card_states_only_confirmed_sweeps(conn):
    """`agreed` is Forge's second opinion: Plaguecrafter's planeswalker sweep
    is ours alone (agreed 0) and is not stated; Farewell's is confirmed."""
    plague = tools.call(ctx(conn), "card", {"name": "Plaguecrafter"})["mechanics"]
    assert not any("sweeps" in h for h in plague["hostile"]), plague
    farewell = tools.call(ctx(conn), "card", {"name": "Farewell"})["mechanics"]
    assert any(h.startswith("artifact (sweeps") for h in farewell["hostile"]), farewell


def test_unknown_card_comes_back_to_the_model_with_close_names(conn):
    out = tools.call(ctx(conn), "card", {"name": "Jace Belern"})
    assert "Jace Beleren" in out["error"]
    out = tools.call(ctx(conn), "reach", {"card": "Theoristt, Jace"})
    assert "error" in out


# --- search ---------------------------------------------------------------------

def test_search_keeps_cards_nobody_plays(conn):
    """D14: ordered by play, with unplayed cards still in. Every result is
    legal, buyable in paper, and inside the colours asked for."""
    out = tools.call(ctx(conn), "search", {
        "colours": "UW", "roles": ["card_advantage", "removal_spot"],
        "mv_min": 3, "mv_max": 5, "limit": 10})
    cards = out["cards"]
    assert 0 < len(cards) <= 10 and out["total"] >= len(cards)
    played = [c for c in cards if c["decks"]]
    unplayed = [c for c in cards if not c["decks"]]
    assert played and unplayed, out
    assert [c["decks"] for c in played] == sorted((c["decks"] for c in played), reverse=True)
    assert cards.index(played[-1]) < cards.index(unplayed[0])   # played first
    for c in cards:
        assert {"card_advantage", "removal_spot"} <= set(c["roles"])
        row = conn.execute(
            """SELECT c.color_identity,
                      (SELECT status FROM legality WHERE oracle_id = c.oracle_id
                        AND format = 'modern'),
                      (SELECT MIN(price_usd) FROM printing WHERE oracle_id = c.oracle_id)
               FROM card c WHERE c.name = ?""", (c["name"],)).fetchone()
        assert set(json.loads(row[0])) <= {"W", "U"}, c
        assert row[1] == "legal" and row[2] is not None, c


def test_search_in_historic_includes_arena_only_cards(conn):
    """922 Historic-legal cards have no paper price; a paper-price filter
    would drop every one of them."""
    oid, name, text, ci, mv = conn.execute(
        """SELECT c.oracle_id, c.name, c.oracle_text, c.color_identity, c.mana_value
           FROM card c
           WHERE EXISTS (SELECT 1 FROM legality l WHERE l.oracle_id = c.oracle_id
                          AND l.format = 'historic' AND l.status = 'legal')
             AND NOT EXISTS (SELECT 1 FROM printing p WHERE p.oracle_id = c.oracle_id
                              AND p.price_usd IS NOT NULL)
             AND c.oracle_text IS NOT NULL AND length(c.oracle_text) > 40
           ORDER BY c.name LIMIT 1""").fetchone()
    phrase = text.splitlines()[0][:40]
    out = tools.call(ctx(conn, "historic"), "search", {
        "colours": "".join(json.loads(ci)) or "C", "text": phrase,
        "mv_min": int(mv), "mv_max": int(mv) + 1, "limit": 40})
    assert name in [c["name"] for c in out["cards"]], (name, phrase, out)


def test_search_answers_bad_filters_with_the_real_vocabulary(conn):
    out = tools.call(ctx(conn), "search", {"colours": "U", "roles": ["counterspel"]})
    assert "counterspell" in out["error"] and "removal_spot" in out["error"]
    out = tools.call(ctx(conn), "search", {"colours": "U", "wants": ["flurb"]})
    assert "graveyard" in out["error"]
    out = tools.call(ctx(conn), "search", {"colours": "purple"})
    assert "WUBRG" in out["error"]


def test_search_caps_its_limit_and_reads_guild_names(conn):
    out = tools.call(ctx(conn), "search", {"colours": "Esper", "limit": 500})
    assert len(out["cards"]) == reach.SEARCH_MAX
    assert reach._parse_colours("Esper") == {"W", "U", "B"}


# --- card history (brew-polish item 8) ----------------------------------------------
#
# Brew 218's model invented Alchemy "reversions" and could not find Reality
# Fracture by its set (2026-10-13). The engine holds both answers.

def _new_in(conn, code, fmt="historic"):
    """A card legal in `fmt` whose only printings are in set `code`."""
    return conn.execute(
        """SELECT c.name FROM card c JOIN legality l ON l.oracle_id = c.oracle_id
           WHERE l.format = ? AND l.status = 'legal'
             AND EXISTS (SELECT 1 FROM printing p WHERE p.oracle_id = c.oracle_id
                         AND p.set_code = ?)
             AND NOT EXISTS (SELECT 1 FROM printing p WHERE p.oracle_id = c.oracle_id
                             AND p.set_code <> ?)
           ORDER BY c.name LIMIT 1""", (fmt, code, code)).fetchone()[0]


def test_card_says_when_it_was_printed_and_if_that_is_after_the_model(conn):
    from decksmith.advisor import CHAT_CUTOFF
    fra = tools.call(ctx(conn, "historic"), "card", {"name": _new_in(conn, "fra")})
    assert fra["printed"]["set"] == "fra" and fra["printed"]["date"] > CHAT_CUTOFF
    assert fra["newer_than_you"] is True
    core = tools.call(ctx(conn, "historic"), "card", {"name": "Mendicant Core, Guidelight"})
    assert core["printed"]["set"] == "dft" and core["printed"]["date"].startswith("2025")
    assert core["newer_than_you"] is False


def test_on_arena_is_the_first_arena_printing_not_the_first_printing(conn):
    """Kappa Cannoneer: Neon Dynasty Commander in paper (2022), Modern
    Horizons 3 on Arena (2024). Only an Arena format asks."""
    k = tools.call(ctx(conn, "historic"), "card", {"name": "Kappa Cannoneer"})
    assert (k["printed"]["set"], k["printed"]["date"][:4]) == ("nec", "2022")
    assert (k["on_arena"]["set"], k["on_arena"]["date"][:4]) == ("mh3", "2024")
    assert "on_arena" not in tools.call(ctx(conn), "card", {"name": "Kappa Cannoneer"})


def test_card_says_whether_an_arena_rebalance_ever_existed(conn):
    bow = tools.call(ctx(conn, "historic"), "card", {"name": "Orcish Bowmasters"})
    assert "A-Orcish Bowmasters" in bow["rebalance"]
    assert "reverted" in bow["rebalance"] and reach.REBALANCE_REVERTED in bow["rebalance"]
    emry = tools.call(ctx(conn, "historic"), "card", {"name": "Emry, Lurker of the Loch"})
    assert emry["rebalance"] == "No Arena rebalance of this card ever existed."
    # A paper format has no Arena history to state.
    assert "rebalance" not in tools.call(ctx(conn), "card", {"name": "Orcish Bowmasters"})


def test_rebalances_are_the_retired_a_cards_split_ones_included(conn):
    r = reach._rebalanced(conn)
    assert len(r) == conn.execute("SELECT COUNT(*) FROM card WHERE name LIKE 'A-%'"
                                  " AND retired_at IS NOT NULL").fetchone()[0]
    assert any("//" in k for k in r)
    assert "Town" not in r          # A-Town is a real card, never retired


def test_search_by_set_finds_the_sets_own_cards_and_fills_its_limit(conn):
    out = tools.call(ctx(conn, "historic"), "search",
                     {"colours": "WUBRG", "set": "FRA", "limit": 20})
    assert len(out["cards"]) == 20
    assert {c["set"] for c in out["cards"]} == {"fra"}
    names_ = [c["name"] for c in out["cards"]]
    marks = ",".join("?" * len(names_))
    in_fra = {n for (n,) in conn.execute(
        f"""SELECT DISTINCT c.name FROM card c JOIN printing p USING(oracle_id)
            WHERE p.set_code = 'fra' AND c.name IN ({marks})""", names_)}
    assert in_fra == set(names_)


def test_search_says_when_it_showed_fewer_than_matched(conn):
    """40 of Reality Fracture's 102 WU cards came back and the model said it
    had read all 102 (brew 218, 2026-10-13). A full answer says nothing."""
    part = tools.call(ctx(conn, "historic"), "search",
                      {"colours": "WU", "set": "fra", "limit": 10})
    assert part["shown"] == 10 < part["total"]
    assert part["note"].startswith(f"showing 10 of {part['total']}: the other "
                                   f"{part['total'] - 10} were not returned")
    whole = tools.call(ctx(conn, "historic"), "search",
                       {"colours": "WU", "set": "fra", "types": "Artifact", "limit": 40})
    assert whole["shown"] == whole["total"] == len(whole["cards"])
    assert "showing" not in (whole["note"] or "")


def test_search_since_keeps_cards_first_printed_on_or_after_it(conn):
    out = tools.call(ctx(conn), "search",
                     {"colours": "WUBRG", "since": "2026-07-01", "limit": 30})
    assert len(out["cards"]) == 30
    assert all(c["printed"] >= "2026-07-01" for c in out["cards"]), out["cards"]


def test_a_list_filter_sent_as_one_string_is_a_list(conn):
    """`types="Artifact"` used to be one LIKE per letter."""
    def get(**kw):
        return tools.call(ctx(conn), "search", {"colours": "UW", "limit": 10, **kw})
    assert get(roles="removal_spot") == get(roles=["removal_spot"])
    assert get(types="Artifact") == get(types=["Artifact"])
    assert tools._as_list(" artifact, creature ,") == ["artifact", "creature"]
    assert tools._as_list("") is None and tools._as_list(None) is None


def test_sets_since_lists_new_sets_with_new_cards_here(conn):
    got = reach.sets_since(conn, "historic", "2026-06-30", "2026-10-13")
    codes = [s["code"] for s in got]
    assert {"fra", "hob"} <= set(codes)
    assert "sld" not in codes and "plst" not in codes   # older sets, or reprints only
    assert [s["released"] for s in got] == sorted(s["released"] for s in got)
    assert all("2026-06-30" < s["released"] <= "2026-10-13" for s in got)
    fra = next(s for s in got if s["code"] == "fra")
    assert fra == {"code": "fra", "name": "Reality Fracture", "released": "2026-10-02"}
    assert "fra" not in [s["code"] for s in
                         reach.sets_since(conn, "historic", "2026-06-30", "2026-09-01")]


# --- field and archetype ----------------------------------------------------------

def test_modern_field_is_dated_and_sourced(conn):
    f = tools.call(ctx(conn), "field", {})
    assert f["reliable"] and f["decks"] >= reach.MIN_DECKS
    assert f["since"] <= f["until"] and "MTGO" in f["source"]
    assert sum(a["share"] for a in f["archetypes"]) <= 1.0001
    top = f["archetypes"][0]
    assert top["decks"] >= f["archetypes"][-1]["decks"] and top["last_seen"]


def test_a_format_with_no_field_says_so(conn):
    """Historic's field arrives from magic.gg (P1); until then, and in any
    format never ingested, the answer is "no decks", not an empty verdict."""
    for fmt in ("pioneer", "historic"):
        f = tools.call(ctx(conn, fmt), "field", {})
        if f["decks"]:
            assert f["reliable"] == (f["decks"] >= reach.MIN_DECKS)
            continue
        assert f["reliable"] is False and f["archetypes"] == [] and f["note"]
        r = tools.call(ctx(conn, fmt), "reach", {"card": THEORIST})
        assert r["reliable"] is False and r["population"] == 0
        assert r["played_by"] == [] and r["open"] == []
        assert r["like_it"], "the job reading does not need a field"
        assert any("no " in n and "field" in n for n in r["notes"])


@pytest.fixture
def magicgg_probe():
    """A tiny Historic field in the shape P1 writes (plans/brew.md Schema):
    `source='magic.gg'`, WotC's label in `archetype` with kind `wotc`, NULL
    wins and losses. One event inside D15's 12 months, one outside it.
    Written to this run's throwaway corpus copy and removed again."""
    # Never the live corpus: conftest points DECKSMITH_DB_DIR at a temp copy.
    assert "decksmith-test-" in str(db.CORPUS_PATH), db.CORPUS_PATH
    w = db.connect_corpus()
    ids = {"new": "probe:magic.gg/historic-new", "old": "probe:magic.gg/historic-old"}
    lists = {"new": ("Probe Azorius Teferi", [
                 ("Teferi, Hero of Dominaria", 4), ("Memory Deluge", 4),
                 ("Island", 14), ("Hallowed Fountain", 4), ("Glacial Fortress", 2),
                 ("Plains", 2)]),
             "old": ("Probe Ancient List", [("Island", 20), ("Memory Deluge", 4)])}
    idx = {n: o for n, o in w.execute("SELECT name, oracle_id FROM card WHERE name IN "
                                      "(?,?,?,?,?,?)", ("Teferi, Hero of Dominaria",
                                      "Memory Deluge", "Island", "Hallowed Fountain",
                                      "Glacial Fortress", "Plains"))}
    try:
        for when, days in (("new", 10), ("old", 400)):
            w.execute("INSERT INTO meta_event (id, source, format, name, date, deck_count)"
                      " VALUES (?, 'magic.gg', 'historic', ?, date('now', ?), 30)",
                      (ids[when], f"probe {when}", f"-{days} days"))
            arch, cards = lists[when]
            for _ in range(30):
                did = w.execute("INSERT INTO meta_deck (event_id, archetype, archetype_kind)"
                                " VALUES (?, ?, 'wotc')", (ids[when], arch)).lastrowid
                w.executemany("INSERT INTO meta_deck_card (deck_id, card_name, oracle_id,"
                              " zone, count) VALUES (?, ?, ?, 'main', ?)",
                              [(did, n, idx[n], q) for n, q in cards])
        w.commit()
        yield lists["new"][0], lists["old"][0]
    finally:
        for eid in ids.values():
            w.execute("DELETE FROM meta_deck_card WHERE deck_id IN "
                      "(SELECT id FROM meta_deck WHERE event_id = ?)", (eid,))
            w.execute("DELETE FROM meta_deck WHERE event_id = ?", (eid,))
            w.execute("DELETE FROM meta_event WHERE id = ?", (eid,))
        w.commit()
        w.close()


def test_historic_field_is_magicgg_inside_twelve_months(conn, magicgg_probe):
    """D15: the Historic field is magic.gg's last 12 months. A WotC-labelled
    archetype is a NAME, so it can be a home and close a colour spot, where an
    MTGO colour fallback cannot."""
    new, old = magicgg_probe
    f = tools.call(ctx(conn, "historic"), "field", {})
    names = [a["name"] for a in f["archetypes"]]
    assert new in names and old not in names
    assert "magic.gg" in f["source"] and f["window_days"] == 365
    r = tools.call(ctx(conn, "historic"), "reach", {"card": THEORIST})
    row = next(p for p in r["played_by"] if p["archetype"] == new)
    assert row["kind"] == "wotc" and row["sources_median"]["U"] == 20
    assert row["home"], row
    assert "WU" not in {o["colours"] for o in r["open"]}


def test_archetype_typical_list(conn):
    a = tools.call(ctx(conn), "archetype", {"name": "azorius control"})
    assert a["name"] == "Azorius Control" and a["reliable"]
    assert a["colours"] == "WU" and a["sources_median"]["U"] >= 18
    main = {c["name"]: c for c in a["cards"] if c["zone"] == "main"}
    assert main["Teferi, Time Raveler"]["play_rate"] > 0.9
    assert all(0.10 <= c["play_rate"] <= 1 for c in a["cards"])
    assert {c["zone"] for c in a["cards"]} == {"main", "side"}


def test_unknown_archetype_lists_the_near_ones(conn):
    """The name asked for must be one the field can never hold. It was "Esper
    Control" until 2026-11-17, when 6 Modern decks became exactly that and the
    lookup answered instead of erroring. The classifier names colour first, so
    "Control Esper" cannot become an archetype, and it holds the same words."""
    out = tools.call(ctx(conn), "archetype", {"name": "Control Esper"})
    assert "Esper GenericControl" in out["error"] and "Azorius Control" in out["error"]


# --- mana.py: the row-based counter -----------------------------------------------

def test_count_sources_takes_parsed_or_json_rows():
    """`source_counts` now goes through `count_sources`; the field passes rows
    already parsed. Both spellings must count the same deck the same way."""
    rows_json = [(4, '["U","W"]', '["Plains","Island"]', "Land — Plains Island", None),
                 (4, "[]", "[]", "Land",
                  "{T}, Pay 1 life, Sacrifice this land: Search your library for a "
                  "Plains or Island card, put it onto the battlefield, then shuffle."),
                 (2, '["U"]', '["Island"]', "Basic Land — Island", None)]
    rows_parsed = [(q, json.loads(p), json.loads(s), t, x) for q, p, s, t, x in rows_json]
    a, b = mana.count_sources(rows_json), mana.count_sources(rows_parsed)
    assert a == b == {"W": 8, "U": 10, "B": 0, "R": 0, "G": 0}


# --- speed --------------------------------------------------------------------------

def test_reach_is_fast_once_the_field_is_read(conn):
    """The field is read once per corpus epoch (~1.4s cold for 15k Modern
    decks; 2.2s for a whole cold reach); after that a reach is the like-it
    lookup alone, ~0.05s. Warmed here rather than relied on: any test that
    writes the corpus copy moves the epoch and empties every cache."""
    tools.call(ctx(conn), "reach", {"card": THEORIST})
    t = time.perf_counter()
    tools.call(ctx(conn), "reach", {"card": "Teferi, Hero of Dominaria"})
    assert time.perf_counter() - t < 0.5
