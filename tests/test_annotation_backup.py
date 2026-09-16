"""The scheduled annotation backup (plans/sweep-fixes.md A2/S16).

`card_predicate` is the one thing in the corpus no ingest can rebuild: a hand
pass and paid batch runs. On 2026-09-15 the active version (v18) was in no
backup at all -- the git-tracked `data/annotations.json.gz` ends at v15 -- and
the CLI's default export path was that same tracked file, RELATIVE, so inside a
container it wrote into the image's filesystem and was discarded on rebuild.

Scratch corpora only: the export reads through a monkeypatched
`db.connect_corpus`, never the shared test copy.
"""
import gzip
import json
import sqlite3
from pathlib import Path

from decksmith import cli, db

ROOT = Path(__file__).resolve().parent.parent


def _corpus(tmp_path, rows: int) -> Path:
    path = tmp_path / "corpus.sqlite"
    conn = sqlite3.connect(path)
    db.init_schema(conn)
    for i in range(rows):
        conn.execute("INSERT INTO card (oracle_id, name) VALUES (?, ?)", (f"o{i}", f"C{i}"))
        conn.execute("INSERT INTO card_predicate (oracle_id, predicate, role, source, version)"
                     " VALUES (?, 'ramp', 'is', 'manual', 18)", (f"o{i}",))
    conn.commit()
    conn.close()
    return path


def _use(monkeypatch, path):
    monkeypatch.setattr(db, "connect_corpus", lambda: db._tune(sqlite3.connect(path)))


def test_the_default_export_path_is_absolute_and_not_the_tracked_file():
    assert cli.ANNOTATIONS_BACKUP.is_absolute()
    assert cli.ANNOTATIONS_BACKUP == db.DB_DIR / "backup" / "annotations-latest.json.gz"
    assert cli.ANNOTATIONS_BACKUP.resolve() != (ROOT / "data" / "annotations.json.gz").resolve()


def test_export_with_no_path_writes_the_backup_creating_its_directory(tmp_path, monkeypatch):
    _use(monkeypatch, _corpus(tmp_path, 3))
    target = tmp_path / "db" / "backup" / "annotations-latest.json.gz"
    monkeypatch.setattr(cli, "ANNOTATIONS_BACKUP", target)
    assert cli._annotations(["export"]) == 0
    with gzip.open(target, "rt") as fh:
        assert json.load(fh)["n"] == 3
    assert [p.name for p in target.parent.iterdir()] == [target.name], "a .part file was left"


def test_an_empty_table_never_overwrites_the_last_good_backup(tmp_path, monkeypatch):
    """The moment a backup matters most is right after the table was lost."""
    target = tmp_path / "annotations-latest.json.gz"
    target.write_bytes(b"the last good copy")
    _use(monkeypatch, _corpus(tmp_path, 0))
    assert cli._annotations(["export", str(target)]) == 1
    assert target.read_bytes() == b"the last good copy"
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == []


def test_the_cron_writes_the_backup_weekly_to_the_data_mount():
    """After the Sunday writers (combos at 06:00), onto the bind mount -- the
    image sets DECKSMITH_DB_DIR=/data/db, so this is `ANNOTATIONS_BACKUP` as the
    container sees it."""
    lines = [ln for ln in (ROOT / "crontab").read_text().splitlines()
             if ln.strip() and not ln.lstrip().startswith("#")]
    export = [ln for ln in lines if "annotations export" in ln]
    assert len(export) == 1
    minute, hour, dom, month, dow, *cmd = export[0].split()
    assert (minute, hour, dom, month, dow) == ("30", "6", "*", "*", "0")
    assert cmd == ["python", "-m", "decksmith", "annotations", "export",
                   "/data/db/backup/annotations-latest.json.gz"]
    assert "DECKSMITH_DB_DIR=/data/db" in (ROOT / "Dockerfile").read_text()
    combos = next(ln.split() for ln in lines if ln.endswith("ingest combos"))
    assert combos[4] == "0" and (int(combos[1]), int(combos[0])) < (6, 30)
