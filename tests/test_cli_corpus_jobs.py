"""The cron's corpus jobs must not ask which member runs them.

Chris made a second member file (pattrick) on 2026-11-17 at 21:33. From the
next morning, every `meta ingest` and `meta classify` cron job for Modern and
Standard exited on "more than one user (chris, pattrick) -- name one" before
writing a row, so the metagame froze at 2026-11-17's ingest and nothing on the
Corpus page said why (found 2026-11-20). `cli._meta` asked `db.connect()` for a
member's file; a corpus job has none. The suite didn't catch it because
`conftest.py` sets `DECKSMITH_USER`, so here `resolve_user()` refuses the way
it does in the cron container.

`test_every_corpus_job_in_the_crontab_runs_without_a_member` is the guard for
the whole family: it reads the crontab itself, so a job added there is either
covered or fails here asking for its stub.
"""
import re
import importlib.util
import shutil
import sqlite3
import urllib.request
from pathlib import Path

import pytest

from decksmith import audit, cli, corpus, db

ROOT = Path(__file__).resolve().parent.parent
REFUSAL = "more than one user (chris, pattrick) -- name one"


@pytest.fixture
def two_members(monkeypatch):
    def refuse(user=None):
        raise SystemExit(REFUSAL)
    monkeypatch.setattr(db, "resolve_user", refuse)


def test_meta_status_needs_no_member(two_members, monkeypatch, capsys):
    # `staleness()` asks GitHub for the upstream head and survives a refusal.
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("no network in tests")))
    assert cli.main(["meta", "status"]) == 0


def test_meta_archetypes_needs_no_member(two_members, capsys):
    assert cli.main(["meta", "archetypes", "modern"]) == 0


def test_sideboard_needs_no_member(two_members, capsys):
    """Not a cron job, but the same call (`cli.py` `_sideboard`): it reads the
    field, cards and annotations only, and refused outright with two members."""
    assert cli.main(["sideboard", "field"]) == 0


# ------------------------------------------------- every job in the crontab

# Jobs that work per member by NAME, so no member file is a problem for them:
# `audit --stale` loops `db.users()` and opens each with `db.connect(user)`
# (scripts/audit.py `stale`), and `arena recount` does the same through
# `gamenotes.recount_member(user)` (cli.py `_arena`). Neither writes the corpus.
PER_MEMBER = ("audit --stale", "arena recount")


# `CRON_TZ=America/New_York`: a variable for supercronic, not a job.
ENV_LINE = re.compile(r"^[A-Z_]+=")


def _cron_jobs() -> list[list[str]]:
    jobs = []
    for ln in (ROOT / "crontab").read_text().splitlines():
        if not ln.strip() or ln.lstrip().startswith("#") or ENV_LINE.match(ln):
            continue
        jobs.append(ln.split("python -m decksmith ", 1)[1].split())
    return jobs


CORPUS_JOBS = [j for j in _cron_jobs() if " ".join(j[:2]) not in PER_MEMBER]


@pytest.fixture(scope="module")
def _schema_only(tmp_path_factory):
    """An empty corpus with today's schema: each job writes here, never the
    suite's copy. An `ok` row there would move `audit.last_ingest` and mark
    every deck in the copy stale for the tests after this one."""
    p = tmp_path_factory.mktemp("corpus") / "corpus.sqlite"
    conn = sqlite3.connect(p)
    db.init_schema(conn)
    db.apply_migrations(conn)
    conn.close()
    return p


@pytest.fixture
def scratch(_schema_only, tmp_path, monkeypatch):
    p = tmp_path / "corpus.sqlite"
    shutil.copy(_schema_only, p)
    monkeypatch.setattr(db, "CORPUS_PATH", p)
    return p


@pytest.fixture
def no_member_no_network(two_members, monkeypatch):
    """The cron container's shape, made loud: no member resolves, any member
    connection at all is a failure, and so is any request."""
    def member(*a, **k):
        raise AssertionError("a corpus job opened a member's file")

    def network(*a, **k):
        raise AssertionError(f"a corpus job reached the network: {a[:1]}")
    monkeypatch.setattr(db, "connect", member)
    monkeypatch.setattr(urllib.request, "urlopen", network)


def _stub(job: list[str], monkeypatch, tmp_path: Path) -> list[str]:
    """No-op the job's network and heavy work; returns the argv to run.

    Unknown jobs fail here by name, so a new crontab line is covered or red.
    """
    from decksmith import (annotate, archetypes, arenacards, magicgg, metagame,
                           mtgjson, predicates, scryfall, spellbook)
    key = " ".join(job[:2])
    dump = lambda kind, force=False: (tmp_path / f"{kind}.jsonl.gz", "2026-11-20T00:00:00+00:00")
    if key in ("ingest oracle", "ingest printings"):
        monkeypatch.setattr(scryfall, "download", dump)
        monkeypatch.setattr(scryfall, "ingest_oracle", lambda conn, p: 0)
        monkeypatch.setattr(scryfall, "ingest_printings", lambda conn, p: 0)
        monkeypatch.setattr(predicates, "refresh_creature_types", lambda: "stubbed")
        # The rule pass that follows oracle is left REAL: on an empty corpus
        # it is instant, and it is the newest thing this job does.
        monkeypatch.setattr(metagame, "reresolve",
                            lambda conn: {"names_fixed": 0, "names_repointed": 0})
    elif key == "ingest arena-ids":
        monkeypatch.setattr(arenacards, "refresh",
                            lambda conn: {"rows": 0, "unresolved": 0, "by_source": {}, "down": {}})
    elif key == "ingest precons":
        monkeypatch.setattr(mtgjson, "ingest_precons", lambda conn, force=False: {"decks": 0})
    elif key == "ingest combos":
        monkeypatch.setattr(spellbook, "download",
                            lambda: (tmp_path / "cs_variants.json", "2026-12-10T20:20:24+00:00", True))
        monkeypatch.setattr(spellbook, "ingest", lambda conn, path, force=False: {"combos": 0})
    elif job[:3] == ["meta", "ingest", "historic"]:
        monkeypatch.setattr(magicgg, "ingest", lambda conn, since=None: {
            "since": "2025-11-20", "pages": 0, "walked": False, "events_read": [],
            "events": 0, "decks": 0, "unmatched": 0, "pruned": 0, "held": 0,
            "newest": None, "unmatched_names": [], "pages_failed": [], "kept": []})
    elif key == "meta ingest":
        monkeypatch.setattr(metagame, "ingest_month", lambda conn, y, m, fmt: {
            "sha": "0" * 40, "sha_date": "2026-11-20", "unmatched": 0})
    elif key == "meta classify":
        monkeypatch.setattr(archetypes, "fetch", lambda fmt: ([], "0" * 40))
        monkeypatch.setattr(archetypes, "store", lambda *a, **k: None)
        monkeypatch.setattr(archetypes, "classify_all", lambda conn, fmt: {
            "archetype": 0, "fallback": 0, "unmatched": 0})
    elif key == "annotations export":
        def export(conn, path):
            Path(path).write_bytes(b"stub")
            return {"rows": 1, "versions": [1]}
        monkeypatch.setattr(annotate, "export_annotations", export)
        # The crontab names the container's /data mount; never the host's.
        return [a.replace("/data/db/", f"{tmp_path}/") for a in job]
    else:
        raise AssertionError(f"crontab job {' '.join(job)!r} has no stub here: "
                             "add one, or name it in PER_MEMBER if it is per-member")
    return job


@pytest.mark.parametrize("job", CORPUS_JOBS, ids=" ".join)
def test_every_corpus_job_in_the_crontab_runs_without_a_member(
        job, no_member_no_network, scratch, monkeypatch, tmp_path, capsys):
    """The test that would have caught 2026-11-18 for any job: each line of
    `crontab`, through `cli.main`, in the cron container's shape."""
    assert cli.main(_stub(job, monkeypatch, tmp_path)) == 0, capsys.readouterr()
    conn = sqlite3.connect(scratch)
    assert conn.execute(
        "SELECT COUNT(*) FROM ingest_log WHERE status='failed'").fetchone()[0] == 0


def test_the_crontab_is_what_this_module_thinks_it_is():
    """The parametrised test above is only as good as its parse: it must see
    every daily corpus writer, and the exclusions must be real lines."""
    seen = {" ".join(j) for j in _cron_jobs()}
    for want in ("ingest oracle", "meta ingest modern", "meta classify standard",
                 "meta ingest historic"):
        assert want in seen
    for job in PER_MEMBER:
        assert job in seen, f"{job!r} is excused but no longer scheduled"


# --------------------------------------------- a failed job is on the record

def _log(conn):
    return conn.execute("SELECT source, status, bulk_type FROM ingest_log"
                        " ORDER BY id").fetchall()


def test_the_november_outage_now_leaves_a_failed_row(two_members, scratch, monkeypatch):
    """Replays 2026-11-18: `meta ingest modern` dies on `resolve_user()` before
    writing anything. The Corpus page prints a latest `failed` attempt as "The
    last update didn't finish", so the row is what makes it visible the same
    morning instead of on day three, when the 3-day limit lapsed."""
    from decksmith import metagame
    conn = sqlite3.connect(scratch)
    conn.execute("""INSERT INTO ingest_log (source, bulk_type, row_count, started_at,
        finished_at, status) VALUES ('metagame:modern', '2026-11', 120,
        '2026-11-17T10:08:00+00:00', '2026-11-17T10:10:00+00:00', 'ok')""")
    conn.commit()
    before = audit.last_ingest(db.connect_corpus())

    def dies(conn, y, m, fmt):
        db.resolve_user()
    monkeypatch.setattr(metagame, "ingest_month", dies)
    with pytest.raises(SystemExit):
        cli.main(["meta", "ingest", "modern"])

    rows = _log(conn)
    assert [r[:2] for r in rows] == [("metagame:modern", "ok"), ("metagame:modern", "failed")]
    assert REFUSAL in rows[-1][2] and rows[-1][2].startswith("meta ingest modern -- SystemExit")
    c = sqlite3.connect(scratch)
    c.row_factory = sqlite3.Row
    fresh = {r["source"]: r for r in corpus.freshness(c)}["metagame:modern"]
    assert fresh["status"] == "failed" and REFUSAL in fresh["failure"]
    assert fresh["rows"] == 120, "the last GOOD run is still what the data is"
    # A failure must never mark findings stale: only an `ok` row may.
    assert audit.last_ingest(db.connect_corpus()) == before


def test_a_job_that_logs_its_own_failure_is_not_logged_twice(scratch, monkeypatch, capsys):
    """A refused precon fetch is logged by `_ingest`'s `run()`, with its reason."""
    from decksmith import mtgjson

    def thin(conn, force=False):
        raise mtgjson.Refused("41 of 198 decks fetched")
    monkeypatch.setattr(mtgjson, "ingest_precons", thin)
    assert cli.main(["ingest", "precons"]) == 1
    rows = _log(sqlite3.connect(scratch))
    assert [r[:2] for r in rows] == [("precons", "failed")]
    assert "41 of 198" in rows[0][2]


def test_a_failed_step_marks_the_job_that_ran_it(scratch, monkeypatch, capsys):
    """`ingest oracle` now runs the rule pass too. If that refuses, oracle's
    own data landed (`ok`), but the job did not finish; `predicates` is not a
    source the Corpus page lists, so the oracle row is where it can be seen."""
    from decksmith import metagame, predicates, scryfall
    monkeypatch.setattr(scryfall, "download",
                        lambda kind, force=False: (Path("/nonexistent"), "2026-11-20"))
    monkeypatch.setattr(scryfall, "ingest_oracle", lambda conn, p: 0)
    monkeypatch.setattr(metagame, "reresolve",
                        lambda conn: {"names_fixed": 0, "names_repointed": 0})
    monkeypatch.setattr(predicates, "CREATURE_TYPES", set())
    monkeypatch.setattr(predicates, "refresh_creature_types", lambda: "offline")
    assert cli.main(["ingest", "oracle"]) == 1
    rows = _log(sqlite3.connect(scratch))
    assert [r[:2] for r in rows] == [("oracle", "ok"), ("predicates", "failed"),
                                     ("oracle", "failed")]
    assert "(failed: predicates)" in rows[-1][2]


def test_a_member_command_that_fails_writes_no_corpus_row(two_members, scratch):
    """Only corpus jobs map to a source; `decks` belongs to a member."""
    with pytest.raises(SystemExit):
        cli.main(["decks"])
    assert _log(sqlite3.connect(scratch)) == []


# ------------------------------------------- annotate.py without a member

def _annotate_script():
    spec = importlib.util.spec_from_file_location("annotate_script",
                                                  ROOT / "scripts" / "annotate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_annotate_writes_the_corpus_without_a_member(two_members, scratch):
    """Its corpus-wide commands (estimate, a batch `corpus`/`collect`, eval,
    score) read no member table; with two members `db.connect()` refused all
    of them. They get the corpus attached WRITABLE over an empty member,
    because `collect` and `eval --run` store into its `card_predicate`."""
    s = _annotate_script()
    conn = s.connect("collect", ["annotate.py", "collect", "msgbatch_x"])
    assert conn.execute("SELECT COUNT(*) FROM deck").fetchone()[0] == 0
    conn.execute("INSERT INTO card (oracle_id, name) VALUES ('x', 'X')")
    conn.execute("INSERT INTO card_predicate (oracle_id, predicate, role, source, version)"
                 " VALUES ('x', 'tutor', 'is', 'llm:test', 99)")
    conn.commit()
    assert sqlite3.connect(scratch).execute(
        "SELECT COUNT(*) FROM card_predicate WHERE version=99").fetchone()[0] == 1


def test_annotate_progress_runs_without_a_member_and_says_what_it_skipped(
        two_members, capsys):
    s = _annotate_script()
    assert s.main(["annotate.py", "progress"]) == 0
    out = capsys.readouterr().out
    assert "decksmith --user <name> annotate progress" in out
    assert "precons" in out and "corpus" in out


def test_annotate_still_asks_for_a_member_where_it_reads_their_decks(two_members):
    """`decks` is the member's own deck_card: an empty member would annotate
    nobody's cards and say it had."""
    s = _annotate_script()
    for argv in (["annotate.py", "decks"], ["annotate.py", "next", "50", "decks"]):
        with pytest.raises(SystemExit, match="more than one user"):
            s.connect(argv[1], argv)
