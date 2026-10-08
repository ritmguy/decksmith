"""The one name resolver (`decksmith/names.py`), against the whole corpus copy.

The per-name tests pin the cards that broke. The whole-corpus tests are the
contract: they re-derive every exact name, face alias and printed name from
the tables and check the index against them, so a future pass that lets an
alias shadow a real card, or hands an ambiguous key to whichever card came
first, fails here rather than in a pasted deck.
"""
import sqlite3

from decksmith import db, names


def _conn():
    return db.connect()


def _name(conn, oid):
    return conn.execute("SELECT name FROM card WHERE oracle_id=?", (oid,)).fetchone()[0]


def _legal_count(conn, oid):
    return conn.execute("""SELECT COUNT(*) FROM legality
                           WHERE oracle_id=? AND status='legal'""", (oid,)).fetchone()[0]


def _playable(conn):
    """Cards a decklist can mean: playable layouts that Scryfall still carries.
    A RETIRED card (sql/015) left the index on purpose -- the 216 Arena
    rebalances reverted 2026-09-22 resolve to their originals now -- so it is
    not a card whose own name must resolve to itself."""
    return conn.execute(
        f"""SELECT name, oracle_id FROM card
            WHERE layout NOT IN ({names._NP_Q}){names._retired_clause(conn)}""",
        names._NOT_PLAYABLE).fetchall()


# ------------------------------------------------------------- the contract

def test_no_alias_beats_an_exact_name_across_the_corpus():
    """Every playable card's own name resolves to a card OF that name."""
    conn = _conn()
    idx = names.index(conn)
    by_name: dict[str, set[str]] = {}
    for name, oid in _playable(conn):
        by_name.setdefault(names._key(name), set()).add(oid)
    wrong = [k for k, oids in by_name.items() if idx.get(k) not in oids]
    assert not wrong, f"{len(wrong)} exact names resolve elsewhere: {wrong[:5]}"


def test_a_shared_exact_name_goes_to_the_most_legal_card():
    """S14a. 15 exact names are held by more than one playable card; the tie
    breaks on legality, then oracle_id, so it is deterministic."""
    conn = _conn()
    idx = names.index(conn)
    by_name: dict[str, list[str]] = {}
    for name, oid in _playable(conn):
        by_name.setdefault(names._key(name), []).append(oid)
    shared = {k: v for k, v in by_name.items() if len(v) > 1}
    assert shared, "the corpus has no shared exact names -- this test proves nothing"
    for k, oids in shared.items():
        want = sorted(oids, key=lambda o: (-_legal_count(conn, o), o))[0]
        assert idx[k] == want, k


def test_the_playtest_twins_lose_to_the_real_cards():
    """Pick Your Poison sat on its Mystery Booster playtest card -- legal
    nowhere -- in 616 tournament slots. Under the legality audit that is a
    false ILLEGAL_CARD in every deck that plays it."""
    conn = _conn()
    for name in ("Pick Your Poison", "Red Herring", "Fast // Furious",
                 "Unquenchable Fury", "Fast", "Furious"):
        oid = names.resolve(conn, name)
        assert oid, name
        assert _legal_count(conn, oid) > 0, f"{name} resolved to a card legal nowhere"


def test_no_ambiguous_alias_key_resolves():
    """A face or printed-name key two different cards claim is dropped.
    Before, `Fire` went to `Start // Fire` in the tournament index and to
    `Fire // Ice` in the paste import -- the same line, two different cards."""
    conn = _conn()
    idx = names.index(conn)
    exact = {names._key(n) for n, _ in _playable(conn)}
    claims: dict[str, set[str]] = {}
    for name, _ in _playable(conn):
        low = names._key(name)
        for k in names._faces(low):
            claims.setdefault(k, set()).add(idx[low])
    ambiguous = {k for k, v in claims.items() if len(v) > 1 and k not in exact}
    assert ambiguous, "no ambiguous face keys in this corpus -- nothing tested"
    leaked = sorted(k for k in ambiguous if k in idx)
    assert not leaked, f"ambiguous keys resolve: {leaked[:5]}"
    for k in ("fire", "start", "monster", "royal"):
        assert names.resolve(conn, k) is None, k


def test_non_playable_entities_never_reach_the_index():
    conn = _conn()
    layout = dict(conn.execute("SELECT oracle_id, layout FROM card"))
    leaked = [k for k, oid in names.index(conn).items()
              if layout.get(oid) in names._NOT_PLAYABLE]
    assert not leaked, leaked[:5]


# ---------------------------------------------------------------- spellings

def test_slash_spellings_are_one_name():
    conn = _conn()
    want = names.resolve(conn, "Fire // Ice")
    assert want and _name(conn, want) == "Fire // Ice"
    for spelling in ("Fire/Ice", "Fire//Ice", "fire / ice", "Ice"):
        assert names.resolve(conn, spelling) == want, spelling


def test_back_faces_resolve():
    """The paste import only ever read FRONT faces."""
    conn = _conn()
    oid = names.resolve(conn, "Agadeem, the Undercrypt")
    assert oid and _name(conn, oid).startswith("Agadeem's Awakening")


def test_accents_and_curly_apostrophes_fold():
    conn = _conn()
    assert _name(conn, names.resolve(conn, "Nazgul")) == "Nazgûl"
    assert _name(conn, names.resolve(conn, "Lim-Dul's Vault")) == "Lim-Dûl's Vault"
    assert _name(conn, names.resolve(conn, "Ajani’s Pridemate")) == "Ajani's Pridemate"
    assert _name(conn, names.resolve(conn, "Aether Vial")) == "Aether Vial"
    assert _name(conn, names.resolve(conn, "Æther Vial")) == "Aether Vial"


def test_unknown_and_empty_names_are_none():
    conn = _conn()
    assert names.resolve(conn, "Not A Real Card At All") is None
    assert names.resolve(conn, "") is None
    assert names.resolve(conn, "   ") is None


# --------------------------------------------------------------------- cache

def test_the_index_is_cached_and_touch_invalidates_it():
    conn = _conn()
    first = names.index(conn)
    assert names.index(conn) is first
    db.touch_corpus()
    assert names.index(conn) is not first


def test_the_stamp_sees_a_write_a_fresh_connection_cannot(tmp_path, monkeypatch):
    """`PRAGMA data_version` only moves for another connection's commits while
    the reader is OPEN. The web app opens a fresh connection per request, and
    a fresh one reads the same starting value every time -- so a key of
    `corpus_epoch` alone would never see the nightly ingest."""
    corpus = tmp_path / "corpus.sqlite"
    w = sqlite3.connect(corpus)
    w.execute("PRAGMA journal_mode=wal")
    w.execute("CREATE TABLE t (x)"); w.commit()
    monkeypatch.setattr(db, "CORPUS_PATH", corpus)

    def fresh():
        r = sqlite3.connect(":memory:")
        r.execute("ATTACH DATABASE ? AS corpus", (str(corpus),))
        return r

    before_dv = fresh().execute("PRAGMA corpus.data_version").fetchone()[0]
    before_stamp = names.corpus_stamp(fresh())
    w.execute("INSERT INTO t VALUES (1)"); w.commit()
    assert fresh().execute("PRAGMA corpus.data_version").fetchone()[0] == before_dv, \
        "SQLite really does not bump a fresh connection's data_version"
    # The fix lives in `db.corpus_epoch` now (2026-09-15), so the two agree.
    assert names.corpus_stamp(fresh()) != before_stamp
    assert db.corpus_epoch(fresh()) != before_stamp
    w.close()


def test_a_retired_rebalance_resolves_to_its_original():
    """The other half of the narrowed contract above: a retired `A-` name is
    not dropped, it means the card Arena reverted it to (2026-09-22). Faces
    are stripped one by one -- 13 of the 216 were double-faced."""
    conn = _conn()
    retired = conn.execute("""SELECT name FROM card WHERE retired_at IS NOT NULL
                              AND name LIKE 'A-%'""").fetchall()
    assert retired, "no retired rebalances -- this test proves nothing"
    for (name,) in retired:
        orig = names.rebalance_original(name)
        got = names.resolve(conn, name)
        want = conn.execute("SELECT oracle_id FROM card WHERE name=? AND retired_at IS NULL",
                            (orig,)).fetchone()
        if want:                        # an original the corpus holds
            assert got == want[0], name
