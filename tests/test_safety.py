import os
from PIL import Image
from conftest import FakeEngine
from pk import scan, review, people, faces


def _scan(db, library):
    db.q("INSERT OR IGNORE INTO roots(path) VALUES(?)", (library,)); db.commit()
    scan.Scanner(db, FakeEngine()).run([library]); review.recompute(db); review.auto_sort(db); people.assign_pending(db)


def test_recycle_bin_only_touches_chosen_files(db, library):
    _scan(db, library)
    ids = [r["id"] for r in db.all("SELECT id FROM photos LIMIT 3")]
    keep = db.one("SELECT id,path FROM photos WHERE id NOT IN (?,?,?) LIMIT 1", tuple(ids))
    sent = []
    done = review.trash(db, ids[:2], to_trash=sent.append)
    assert done == ids[:2] and len(sent) == 2
    assert os.path.exists(keep["path"])  # nothing else is touched
    assert db.one("SELECT missing FROM photos WHERE id=?", (ids[0],))["missing"] == 1
    assert db.one("SELECT missing FROM photos WHERE id=?", (ids[2],))["missing"] == 0


def test_switching_face_model_clears_all_old_numbers(db, library):
    _scan(db, library)
    pid = db.one("SELECT id FROM people LIMIT 1")["id"]
    people.rename(db, pid, "Anna")
    people.keep_seeds(db)
    assert db.one("SELECT COUNT(*) c FROM seeds")["c"] > 0
    people.reset_faces(db)
    for t in ("faces", "people", "seeds", "rejected", "not_same"):
        assert db.one(f"SELECT COUNT(*) c FROM {t}")["c"] == 0
    assert db.one("SELECT COUNT(*) c FROM photos WHERE stage>0")["c"] == 0
    _scan(db, library)  # a fresh scan works with no leftovers from the old model
    assert db.one("SELECT COUNT(*) c FROM faces")["c"] > 0
