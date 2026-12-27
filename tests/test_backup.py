import pytest
from conftest import FakeEngine
from pk import backup, scan, review, people


def _setup(db, library):
    db.q("INSERT OR IGNORE INTO roots(path) VALUES(?)", (library,)); db.commit()
    scan.Scanner(db, FakeEngine()).run([library]); review.recompute(db); review.auto_sort(db); people.assign_pending(db)


def test_backup_and_restore_brings_back_names(db, library):
    _setup(db, library)
    pid = db.one("SELECT id FROM people LIMIT 1")["id"]
    people.rename(db, pid, "Anna")
    b = backup.make(db, "test")
    assert b.exists()
    people.rename(db, pid, "Wrong name")
    db.q("DELETE FROM photos"); db.commit()
    backup.restore(db, b)
    assert db.one("SELECT name FROM people WHERE id=?", (pid,))["name"] == "Anna"
    assert db.one("SELECT COUNT(*) c FROM photos")["c"] > 0
    reasons = [r[2] for r in backup.listing()]
    assert "before-restore" in reasons  # the state before restoring is itself saved


def test_prune_keeps_newest(db, library, monkeypatch):
    monkeypatch.setattr(backup, "KEEP", 3)
    for i in range(5):
        backup.make(db, f"n{i}")
    backup.prune(3)
    assert len(backup.listing()) == 3


def test_daily_backup_only_once(db):
    assert backup.make_daily(db) is not None
    assert backup.make_daily(db) is None


def test_damaged_backup_is_refused(db, tmp_path):
    bad = tmp_path / "catalog-20260101-000000-x.db"
    bad.write_bytes(b"this is not a database")
    with pytest.raises(Exception):
        backup.restore(db, bad)
    assert db.one("SELECT COUNT(*) c FROM people")["c"] >= 0  # app data still works
