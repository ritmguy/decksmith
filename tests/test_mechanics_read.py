"""Our own mechanics reading pass (plans/brew.md D17, D18, D29), on FAKE API
responses: no test here spends a cent or needs a key.

The fake Batches client answers from a dict of facts per card name, so each
test says what "the model" read and checks what reached the database -- or,
for a calibration, what never did.
"""
import importlib
import json
import sqlite3
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from decksmith import annotate, mechanics, scryfall
from decksmith import mechanics_read as R
from decksmith.mechanics import Fact, GIVES, HOSTILE, READ, WANTS

ROOT = Path(__file__).resolve().parent.parent
MODEL = R.MODEL
SRC = R.source(MODEL)


# --- a corpus small enough to read -------------------------------------------

def _corpus(path):
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE card (oracle_id TEXT PRIMARY KEY, name TEXT, layout TEXT, mana_cost TEXT,
                           type_line TEXT, oracle_text TEXT, types TEXT, subtypes TEXT, supertypes TEXT);
        CREATE TABLE card_face (oracle_id TEXT, face_index INT, name TEXT, oracle_text TEXT);
        CREATE TABLE legality (oracle_id TEXT, format TEXT, status TEXT);
        CREATE TABLE deck (id INTEGER PRIMARY KEY, format TEXT);
        CREATE TABLE deck_card (deck_id INT, oracle_id TEXT, zone TEXT, quantity INT);
    """)
    for f in sorted((ROOT / "sql").glob("0*_mechanic*.sql")):
        c.executescript(f.read_text())
    return c


CARDS = [
    # oracle_id, name, layout, type_line, text, legal
    ("o-theorist", "The Theorist, Jace Beleren", "normal", "Legendary Planeswalker — Jace",
     "At the beginning of each opponent's draw step, you draw a card.", True),
    ("o-watcher", "Watcher", "normal", "Creature — Kraken",
     "Whenever you draw a card during an opponent's turn, create a 1/1 Tentacle.", True),
    ("o-vanilla", "Plain Bear", "normal", "Creature — Bear", "", True),
    ("o-dfc", "Front // Back", "transform", "Creature — Zombie // Creature — Zombie", "", True),
    ("o-consider", "Consider", "normal", "Instant", "Surveil 1. Draw a card.", True),
    ("o-ponder", "Ponder", "normal", "Sorcery", "Look at the top three cards. Draw a card.", True),
    ("o-token", "Watcher Token", "token", "Creature — Kraken", "", True),
    ("o-illegal", "Shahrazad", "normal", "Sorcery", "Players play a Magic subgame.", False),
    ("o-z1", "Zombie One", "normal", "Creature — Zombie", "", True),
    ("o-z2", "Zombie Two", "normal", "Creature — Zombie", "", True),
]


@pytest.fixture
def corpus(tmp_path):
    c = _corpus(tmp_path / "corpus.sqlite")
    for oid, name, layout, tl, text, legal in CARDS:
        subs = json.dumps([tl.split("— ")[-1].split(" //")[0]]) if "—" in tl else "[]"
        c.execute("INSERT INTO card VALUES (?,?,?,?,?,?,?,?,?)",
                  (oid, name, layout, "{1}", tl, text, json.dumps([tl.split(" —")[0].split()[-1]]),
                   subs, "[]"))
        c.execute("INSERT INTO legality VALUES (?, 'historic', ?)",
                  (oid, "legal" if legal else "banned"))
    c.executemany("INSERT INTO card_face VALUES ('o-dfc', ?, ?, ?)",
                  [(0, "Front", "Whenever you draw your second card each turn, transform."),
                   (1, "Back", "Zombies you control get +1/+1.")])
    # magic.db read Consider (it fills the graveyard) and Ponder (nothing to say).
    c.executemany("INSERT INTO card_mechanic (oracle_id, side, subject, how, source)"
                  " VALUES (?,?,?,?,'magic.db:magic.db')",
                  [("o-consider", READ, "", ""), ("o-consider", GIVES, "graveyard", "fills"),
                   ("o-ponder", READ, "", "")])
    c.commit()
    c.row_factory = sqlite3.Row
    return c


@pytest.fixture
def raw(tmp_path, monkeypatch):
    """Where the mapping goes: `scryfall.RAW_DIR`, as in the container."""
    d = tmp_path / "raw"
    monkeypatch.setattr(scryfall, "RAW_DIR", d)
    return d


# --- a fake Batches API ------------------------------------------------------

def fact(side, subject, how, broad=False, shared=False):
    return {"side": side, "subject": subject, "how": how, "broad": broad, "shared": shared}


class FakeBatches:
    """`answers` maps a card NAME to the facts "the model" gives it; a name
    mapped to None is left out of the answer. `fail` names custom ids whose
    request errors."""

    def __init__(self, conn, answers, fail=(), text=None):
        self.conn, self.answers, self.fail, self.text = conn, answers, set(fail), text
        self.created = []

    def create(self, requests):
        self.created.append(requests)
        return SimpleNamespace(id=f"msgbatch_test{len(self.created)}")

    def retrieve(self, batch_id):
        return SimpleNamespace(processing_status="ended",
                               request_counts=SimpleNamespace(processing=0))

    def results(self, batch_id):
        mapping = json.loads(R.mapping_path(batch_id).read_text())
        names = {r["oracle_id"]: r["name"] for r in self.conn.execute("SELECT oracle_id, name FROM card")}
        for cid, oids in mapping["index"].items():
            if cid in self.fail:
                yield SimpleNamespace(custom_id=cid, result=SimpleNamespace(type="errored"))
                continue
            cards = [{"index": i, "facts": self.answers[names[o]]}
                     for i, o in enumerate(oids) if self.answers.get(names[o]) is not None]
            text = self.text if self.text is not None else json.dumps({"cards": cards})
            msg = SimpleNamespace(
                content=[SimpleNamespace(type="thinking", thinking=""),
                         SimpleNamespace(type="text", text=text)],
                usage=SimpleNamespace(input_tokens=1000, output_tokens=400),
                stop_reason="end_turn")
            yield SimpleNamespace(custom_id=cid, result=SimpleNamespace(type="succeeded", message=msg))


def client(batches):
    return SimpleNamespace(messages=SimpleNamespace(batches=batches))


THEORIST_READ = {
    "The Theorist, Jace Beleren": [fact(GIVES, "draw", "produces")],
    "Watcher": [fact(WANTS, "draw", "trigger"), fact(GIVES, "Tokens", "makes"),
                fact(WANTS, "energy", "trigger"),          # not in the vocabulary
                fact(GIVES, "draw", "creates")],           # not one of its side's hows
    "Plain Bear": [],
    "Front // Back": [fact(WANTS, "draw", "trigger"), fact(WANTS, "Zombies", "supports")],
}


def _run(corpus, raw, answers=THEORIST_READ, **kw):
    rows = R.scope(corpus)
    fake = FakeBatches(corpus, answers, **kw)
    bid = R.submit(rows, "run", client=client(fake))
    out = R.collect(corpus, bid, client=client(fake), wait=False)
    return bid, out, fake


# --- the vocabulary ----------------------------------------------------------

def test_parse_keeps_the_vocabulary_and_counts_what_it_drops():
    allowed = frozenset({*R.MECHANICS, "artifact", "zombie", "elf", "fox"})
    drops = {"subject": Counter(), "how": Counter(), "index": Counter()}
    text = json.dumps({"cards": [
        {"index": 0, "facts": [fact(WANTS, "Zombies", "supports"), fact(WANTS, "Elves", "trigger"),
                               fact(GIVES, "token", "makes"), fact(WANTS, "foxes", "scales"),
                               # a mechanic is never broad or shared, whatever was said
                               fact(WANTS, "draw", "trigger", broad=True, shared=True),
                               fact(WANTS, "artifact", "cost", broad=True)]},
        {"index": 1, "facts": [fact(WANTS, "energy", "trigger"), fact(WANTS, "creature", "trigger"),
                               fact(GIVES, "draw", "trigger"), fact(HOSTILE, "artifact", "destroys")]},
        {"index": 7, "facts": [fact(GIVES, "draw", "produces")]},
        {"index": True, "facts": []},
    ]})
    got = R.parse(text, 2, allowed, drops)
    assert set(got[0]) == {Fact(WANTS, "zombie", "supports"), Fact(WANTS, "elf", "trigger"),
                           Fact(GIVES, "tokens", "makes"), Fact(WANTS, "fox", "scales"),
                           Fact(WANTS, "draw", "trigger"), Fact(WANTS, "artifact", "cost", True)}
    assert got[1] == []                    # read, and nothing survived
    assert drops["subject"] == {"energy": 1, "creature": 1}
    assert drops["how"] == {"gives/trigger": 1, "hostile/destroys": 1}
    assert sum(drops["index"].values()) == 2
    with pytest.raises(ValueError):
        R.parse("not json", 1, allowed, drops)


def test_every_live_subject_is_in_the_vocabulary():
    """The validator must not drop what magic.db itself says: every subject in
    the live table is one this pass accepts."""
    from decksmith import db
    conn = db.connect_corpus()
    live = {s for (s,) in conn.execute(
        "SELECT DISTINCT subject FROM card_mechanic WHERE side <> ?", (READ,))}
    assert live and live <= R.subjects(conn)


# --- scope -------------------------------------------------------------------

def test_scope_is_what_nothing_has_read_with_faces_filled(corpus):
    rows = {r["name"]: r for r in R.scope(corpus)}
    # Not Consider or Ponder (magic.db read them), not a token, not a card
    # legal nowhere.
    assert set(rows) == {"The Theorist, Jace Beleren", "Watcher", "Plain Bear", "Front // Back",
                         "Zombie One", "Zombie Two"}
    # A double-faced card is never sent blind (annotate.fetch_cards).
    assert "second card each turn" in rows["Front // Back"]["oracle_text"]
    assert "Zombies you control" in rows["Front // Back"]["oracle_text"]


def test_the_prompt_sends_every_card_with_its_text(corpus):
    rows = R.scope(corpus)
    p = R._params(rows[:3])
    assert p["model"] == MODEL and p["output_config"]["format"]["schema"] == R.SCHEMA
    assert p["system"] == R.SYSTEM and "[2]" in p["messages"][0]["content"]
    # Every mechanic is defined in the prompt, by its exact word.
    assert all(f"- {m}:" in R.SYSTEM for m in R.MECHANICS)


def test_estimate_counts_requests_and_halves_for_a_batch(corpus):
    rows = R.scope(corpus) * 7                        # 42 cards
    e = R.estimate(rows)
    assert e["requests"] == 3 and e["cards"] == 42
    assert e["out_tokens"] == 42 * R.OUT_PER_CARD
    assert 0 < e["usd"] < R.estimate(rows, batch=False)["usd"]


# --- submit: D29 -------------------------------------------------------------

def test_the_mapping_goes_under_decksmith_raw_before_anything_is_spent(corpus, raw):
    rows = R.scope(corpus)
    fake = FakeBatches(corpus, {})
    bid = R.submit(rows, "run", client=client(fake))
    m = json.loads(R.mapping_path(bid).read_text())
    assert R.mapping_path(bid).parent == raw
    assert (m["kind"], m["model"], m["batch_id"]) == ("run", MODEL, bid)
    assert [o for ids in m["index"].values() for o in ids] == [r["oracle_id"] for r in rows]
    assert not list(raw.glob("*pending*"))
    assert len(fake.created[0]) == 1 and fake.created[0][0]["custom_id"] == "cards-00000"


def test_an_unwritable_raw_dir_fails_before_the_batch_is_created(corpus, tmp_path, monkeypatch):
    """msgbatch_019fMM7kK7xW2RmF8hpZpbXv was paid for and then stranded
    because its mapping could not be written. Here nothing is sent."""
    blocker = tmp_path / "a-file"
    blocker.write_text("")
    monkeypatch.setattr(scryfall, "RAW_DIR", blocker / "raw")
    fake = FakeBatches(corpus, {})
    with pytest.raises(OSError):
        R.submit(R.scope(corpus), "run", client=client(fake))
    assert fake.created == []


def test_annotate_index_path_follows_decksmith_raw(monkeypatch, tmp_path):
    """D29's one line. On the host the two paths coincide, so comparing them
    there would pass against the broken code: set the variable and reload."""
    monkeypatch.setenv("DECKSMITH_RAW", str(tmp_path))
    try:
        importlib.reload(scryfall)
        assert annotate._index_path("msgbatch_x") == tmp_path / "batch-msgbatch_x.json"
    finally:
        monkeypatch.delenv("DECKSMITH_RAW")
        importlib.reload(scryfall)
    assert annotate._index_path("b") == scryfall.RAW_DIR / "batch-b.json"


def test_a_second_run_is_refused_while_one_waits(corpus, raw):
    assert R.pending_runs() == []
    api = client(FakeBatches(corpus, {}))
    bid = R.submit(R.scope(corpus), "run", client=api)
    assert [p.name for p in R.pending_runs()] == [R.mapping_path(bid).name]
    # A calibration is never "pending": it is never imported.
    R.submit(R.scope(corpus), "calibrate", client=api)
    assert len(R.pending_runs()) == 1


# --- collect and import ------------------------------------------------------

def _rows(conn, src=SRC):
    return sorted((r[0], r[1], r[2], r[3]) for r in conn.execute(
        "SELECT oracle_id, side, subject, how FROM card_mechanic WHERE source = ?", (src,)))


def test_collect_validates_and_writes_nothing_to_the_database(corpus, raw):
    before = corpus.execute("SELECT COUNT(*) FROM card_mechanic").fetchone()[0]
    bid, out, _ = _run(corpus, raw)
    assert corpus.execute("SELECT COUNT(*) FROM card_mechanic").fetchone()[0] == before
    assert out["cards_sent"] == 6 and out["cards_read"] == 4 and out["missing"] == 2
    assert out["dropped"] == {"subject": 1, "how": 1, "index": 0}
    assert out["dropped_detail"]["subject"] == {"energy": 1}
    assert out["usage"]["in_tokens"] == 1000 and out["usage"]["usd"] > 0
    saved = json.loads(R.results_path(bid).read_text())
    assert saved["facts"]["o-theorist"] == [[GIVES, "draw", "produces", False, False]]


def test_import_writes_our_rows_and_a_read_marker_per_card(corpus, raw):
    bid, out, _ = _run(corpus, raw)
    got = R.import_results(corpus, bid)
    assert got["cards"] == 4 and got["source"] == SRC
    assert _rows(corpus) == sorted([
        ("o-theorist", READ, "", ""), ("o-theorist", GIVES, "draw", "produces"),
        ("o-watcher", READ, "", ""), ("o-watcher", WANTS, "draw", "trigger"),
        ("o-watcher", GIVES, "tokens", "makes"),
        # Read, nothing to say: the marker is what tells it from never read.
        ("o-vanilla", READ, "", ""),
        ("o-dfc", READ, "", ""), ("o-dfc", WANTS, "draw", "trigger"),
        ("o-dfc", WANTS, "zombie", "supports")])
    # Idempotent, and the file says it was imported (no longer pending).
    first = _rows(corpus)
    R.import_results(corpus, bid)
    assert _rows(corpus) == first
    assert R.pending_runs() == [] and R.collected_runs() == []
    # The two cards that did not come back stay unread, for the next run.
    assert {r["name"] for r in R.scope(corpus)} == {"Zombie One", "Zombie Two"}


def test_a_failed_request_reads_nothing(corpus, raw):
    bid, out, _ = _run(corpus, raw, fail={"cards-00000"})
    assert out["errored_requests"] == 1 and out["cards_read"] == 0
    bid, out, _ = _run(corpus, raw, text='{"cards": [{"index": 0, "fa')    # truncated
    assert out["errored_requests"] == 1 and out["cards_read"] == 0


def test_the_engine_counts_a_card_we_read_as_read(corpus, raw):
    corpus.execute("INSERT INTO deck VALUES (1, 'historic')")
    corpus.executemany("INSERT INTO deck_card VALUES (1, ?, 'main', 4)",
                       [("o-theorist",), ("o-consider",)])
    corpus.commit()
    mechanics._POP_CACHE.clear()
    assert mechanics.themes(corpus, 1)["unread"] == 4            # Theorist x4
    bid, _, _ = _run(corpus, raw)
    R.import_results(corpus, bid)
    mechanics._POP_CACHE.clear()
    prof = mechanics.deck_profile(corpus, 1)
    assert prof["read"] == prof["cards"] == 8
    (draw,) = [r for r in prof["subjects"] if r["subject"] == "draw"]
    assert draw["give_cards"] == ["The Theorist, Jace Beleren ×4"]


# --- one card, one reader ----------------------------------------------------

@pytest.fixture
def magic_db(tmp_path):
    """A magic.db that reads Consider, and also Watcher -- which our pass read."""
    p = tmp_path / "magic.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE card_reading_current (card_name TEXT, payload TEXT)")
    fills = {"abilities": [{"kind": "spell", "text": "Surveil 1.", "trigger": None, "cost": None,
                            "effects": [{"action": "SURVEIL", "subject": "you", "owner": "you"}]}]}
    c.executemany("INSERT INTO card_reading_current VALUES (?,?)",
                  [("Consider", json.dumps(fills)), ("Watcher", json.dumps(fills))])
    c.commit(); c.close()
    return p


def test_a_magic_db_reimport_never_touches_our_reading(corpus, raw, magic_db):
    bid, _, _ = _run(corpus, raw)
    R.import_results(corpus, bid)
    ours = _rows(corpus)
    got = mechanics.import_from(corpus, magic_db)
    assert got["kept_ours"] == 1                      # Watcher: ours, skipped whole
    assert _rows(corpus) == ours
    # ...and Watcher did not pick up half of magic.db's reading beside ours.
    assert not corpus.execute("SELECT 1 FROM card_mechanic WHERE oracle_id = 'o-watcher'"
                              " AND source LIKE 'magic.db:%'").fetchall()
    assert ("o-consider", GIVES, "graveyard", "fills") in _rows(corpus, "magic.db:magic.db")


def test_our_import_never_touches_a_card_magic_db_read(corpus, raw):
    """A card magic.db reads between submit and import is skipped, not
    overwritten, and magic.db's rows stay exactly as they were."""
    rows = R.scope(corpus)
    corpus.execute("INSERT INTO card_mechanic (oracle_id, side, subject, how, source)"
                   " VALUES ('o-watcher', ?, '', '', 'magic.db:magic.db')", (READ,))
    corpus.commit()
    theirs = _rows(corpus, "magic.db:magic.db")
    fake = FakeBatches(corpus, THEORIST_READ)
    bid = R.submit(rows, "run", client=client(fake))
    R.collect(corpus, bid, client=client(fake), wait=False)
    got = R.import_results(corpus, bid)
    assert got["read_by_another_source"] == 1 and got["cards"] == 3
    assert _rows(corpus, "magic.db:magic.db") == theirs
    assert not [r for r in _rows(corpus) if r[0] == "o-watcher"]


# --- calibration -------------------------------------------------------------

def test_agreement_is_per_side_and_per_subject():
    ref = {"a": {Fact(WANTS, "draw", "trigger"), Fact(GIVES, "graveyard", "fills")},
           "b": {Fact(GIVES, "draw", "produces")},
           "c": {Fact(WANTS, "zombie", "supports")},
           "d": set()}
    ours = {"a": [[WANTS, "draw", "trigger", False, False]],                 # missed graveyard
            "b": [[GIVES, "draw", "keyword", False, False]],                  # right pair, other how
            "c": [[WANTS, "zombie", "supports", False, False],
                  [GIVES, "tokens", "makes", False, False]],                  # one extra
            "d": [],
            "unread": [[GIVES, "draw", "produces", False, False]]}            # not in ref: ignored
    rep = R.agreement(ours, ref, {"a": "A"})
    assert rep["cards"] == 4 and rep["exact"] == 2                            # b and d
    d = rep["by_subject"]["draw"]
    assert (d["both"], d["ours_only"], d["ref_only"]) == (2, 0, 0)
    assert d["recall"] == d["precision"] == 1.0 and d["how_same"] == 0.5
    assert rep["by_subject"]["graveyard"]["recall"] == 0.0
    assert rep["by_subject"]["creature types"]["both"] == 1
    assert rep["by_side"][GIVES] == {"both": 1, "ours_only": 1, "ref_only": 1, "recall": 0.5,
                                     "precision": 0.5, "how_same": 0.0}
    assert rep["examples"]["graveyard"]["ref_only"] == ["A (gives)"]
    # The mechanics come first, in their own order, then the roll-ups.
    assert list(rep["by_subject"])[:4] == ["graveyard", "tokens", "draw", "creature types"]


def test_a_calibration_is_reported_and_never_imported(corpus, raw, magic_db):
    # Calibrate on the cards magic.db read: Consider (fills) and Ponder.
    rows = R._fetch(corpus, "oracle_id IN ('o-consider', 'o-ponder')")
    answers = {"Consider": [fact(GIVES, "graveyard", "fills"), fact(GIVES, "draw", "produces")],
               "Ponder": []}
    fake = FakeBatches(corpus, answers)
    bid = R.submit(rows, "calibrate", client=client(fake))
    before = corpus.execute("SELECT COUNT(*) FROM card_mechanic").fetchone()[0]
    out = R.collect(corpus, bid, client=client(fake), wait=False)
    rep = R.calibration_report(corpus, json.loads(R.results_path(bid).read_text()),
                                      path=magic_db)
    assert corpus.execute("SELECT COUNT(*) FROM card_mechanic").fetchone()[0] == before
    assert R.report_path(bid).exists() and out["report"]["cards_sent"] == 2
    assert rep["by_subject"]["graveyard"]["both"] == 1
    assert rep["by_subject"]["draw"]["ours_only"] == 1
    assert "no pass mark" in rep["note"]
    with pytest.raises(ValueError, match="never imported"):
        R.import_results(corpus, bid)
    assert R.collected_runs() == []


def test_the_calibration_sample_is_seeded_and_tops_up_thin_mechanics(corpus):
    """Ponder and Consider are the only cards magic.db read here; the sample
    takes them both, and the same seed gives the same sample."""
    a = R.calibration_sample(corpus, n=1, per_subject=1, path=Path("/nonexistent"))
    b = R.calibration_sample(corpus, n=1, per_subject=1, path=Path("/nonexistent"))
    assert [r["oracle_id"] for r in a] == [r["oracle_id"] for r in b]
    # n=1 draws one card; the graveyard top-up guarantees Consider is in.
    assert "o-consider" in {r["oracle_id"] for r in a}
