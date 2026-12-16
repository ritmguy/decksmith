"""Commander Spellbook's export: `spellbook.download` and the combo replace.

Until 2026-12-10 nothing downloaded the export (live re-read an August file
every Sunday), and the replace emptied the tables and committed before reading
it. Scratch corpora on the real schema; nothing reaches the network.
"""
import io
import json
import os
import sqlite3
import urllib.request
from email.utils import format_datetime
from datetime import datetime, timezone

import pytest

from decksmith import db, spellbook

EXPORTED = datetime(2026, 12, 10, 20, 20, 24, tzinfo=timezone.utc)


def _variant(cid, *oids):
    return {"id": cid, "status": "OK", "identity": "G",
            "uses": [{"card": {"oracleId": o}, "quantity": 1} for o in oids],
            "produces": [{"feature": {"name": "Infinite mana"}}],
            "legalities": {"commander": True}, "manaValueNeeded": 3}


def _export(n, start=0) -> bytes:
    return json.dumps({"variants": [_variant(f"c{i}", "oid-a", "oid-b")
                                    for i in range(start, start + n)]}).encode()


@pytest.fixture
def corpus(tmp_path):
    path = tmp_path / "corpus.sqlite"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")          # as live reads it
    db.init_schema(conn)
    db.apply_migrations(conn)
    conn.executemany("INSERT INTO card (oracle_id, name) VALUES (?, ?)",
                     [("oid-a", "A"), ("oid-b", "B")])
    conn.commit()
    yield conn
    conn.close()


def _load(conn, tmp_path, body: bytes, **kw):
    f = tmp_path / "cs_variants.json"
    f.write_bytes(body)
    return spellbook.ingest(conn, f, **kw)


def _count(conn):
    return conn.execute("SELECT COUNT(*) FROM combo").fetchone()[0]


# ------------------------------------------------------------- the replace

def test_a_broken_export_leaves_the_old_combos(corpus, tmp_path):
    """The old replace committed its DELETE first: an export that failed to
    parse part way stayed half-loaded."""
    _load(corpus, tmp_path, _export(20))
    with pytest.raises(Exception):
        _load(corpus, tmp_path, _export(30)[:-40])          # cut off mid-array
    assert _count(corpus) == 20
    assert corpus.execute("SELECT COUNT(*) FROM combo_card").fetchone()[0] == 40


def test_a_thin_export_is_refused_unless_forced(corpus, tmp_path):
    _load(corpus, tmp_path, _export(20))
    with pytest.raises(spellbook.Refused, match="--force"):
        _load(corpus, tmp_path, _export(17))                # 85% of 20
    assert _count(corpus) == 20
    assert _load(corpus, tmp_path, _export(17), force=True)["combos"] == 17
    assert _count(corpus) == 17


def test_an_empty_table_takes_any_export(corpus, tmp_path):
    assert _load(corpus, tmp_path, _export(1))["combos"] == 1


def test_a_reader_sees_the_old_combos_until_the_new_set_is_whole(corpus, tmp_path, monkeypatch):
    """The web app reads the corpus under WAL while Sunday's run writes it:
    for its 2-2.5 minutes, decks read their combos as missing or partial."""
    _load(corpus, tmp_path, _export(20))
    reader = sqlite3.connect(tmp_path / "corpus.sqlite")          # the web app
    seen = []
    real = spellbook.ijson.items

    def items(fh, prefix):
        for i, v in enumerate(real(fh, prefix)):
            if i in (0, 2500):                 # before and after a 2,000 batch
                seen.append(_count(reader))
            yield v
    monkeypatch.setattr(spellbook.ijson, "items", items)
    _load(corpus, tmp_path, _export(3000, start=100))
    assert seen == [20, 20]
    assert _count(reader) == 3000


# ------------------------------------------------------------- the download

class _Resp:
    def __init__(self, body: bytes, headers: dict):
        self._b, self.headers = io.BytesIO(body), headers

    def read(self, n=-1):
        return self._b.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _server(monkeypatch, body: bytes, *, length=None, when=EXPORTED):
    calls = []

    def urlopen(req, timeout=None):
        calls.append(req.get_method())
        headers = {"Content-Length": str(len(body) if length is None else length),
                   "Last-Modified": format_datetime(when, usegmt=True)}
        return _Resp(b"" if req.get_method() == "HEAD" else body, headers)
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return calls


def test_download_fetches_then_skips_an_unchanged_export(tmp_path, monkeypatch):
    calls = _server(monkeypatch, _export(3))
    dest = tmp_path / "cs_variants.json"
    path, exported, fresh = spellbook.download(dest)
    assert (path, exported, fresh) == (dest, EXPORTED.isoformat(), True)
    assert path.read_bytes() == _export(3)
    assert int(os.stat(path).st_mtime) == int(EXPORTED.timestamp()), \
        "stamped with the export's date, which is how the next run knows it"
    assert spellbook.download(dest)[2] is False
    assert calls == ["HEAD", "GET", "HEAD"], "an unchanged export is not fetched again"


def test_a_newer_export_replaces_the_file(tmp_path, monkeypatch):
    dest = tmp_path / "cs_variants.json"
    _server(monkeypatch, _export(3))
    spellbook.download(dest)
    _server(monkeypatch, _export(4), when=EXPORTED.replace(day=11))
    assert spellbook.download(dest)[2] is True
    assert dest.read_bytes() == _export(4)


def test_a_download_cut_short_keeps_last_week_s_file(tmp_path, monkeypatch):
    dest = tmp_path / "cs_variants.json"
    dest.write_bytes(b"last week")
    _server(monkeypatch, _export(3), length=10**6)
    with pytest.raises(OSError, match="stopped at"):
        spellbook.download(dest)
    assert dest.read_bytes() == b"last week"
    assert not list(tmp_path.glob("*.part")), "no half file left behind"


def test_the_cli_logs_the_export_s_own_date(corpus, tmp_path, monkeypatch):
    from decksmith import cli
    monkeypatch.setattr(spellbook, "BULK", tmp_path / "cs_variants.json")
    _server(monkeypatch, _export(5))
    monkeypatch.setattr(db, "connect_corpus", lambda: corpus)
    assert cli._ingest(["combos"]) == 0
    assert corpus.execute(
        "SELECT status, updated_at, row_count FROM ingest_log WHERE source = 'combos'"
        " ORDER BY id DESC LIMIT 1").fetchone() == ("ok", EXPORTED.isoformat(), 5)
