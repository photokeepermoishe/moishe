import numpy as np
from pk import people
from pk.faces import emb_to_blob


def _mk(db, name, vec, n=3):
    pid = db.q("INSERT INTO people(name) VALUES(?)", (name,)).lastrowid
    db.q("INSERT INTO photos(path,decision,stage,missing,hidden) VALUES(?,?,2,0,0)", (f"/x/{pid}.jpg", "include"))
    ph = db.one("SELECT id FROM photos WHERE path=?", (f"/x/{pid}.jpg",))["id"]
    for k in range(n):
        v = np.asarray(vec, dtype=np.float32); v = v / np.linalg.norm(v)
        db.q("INSERT INTO faces(photo_id,person_id,state,quality,emb) VALUES(?,?,?,?,?)", (ph, pid, "auto", 0.9, emb_to_blob(v)))
    db.commit(); return pid


def test_merge_suggestions(db):
    e = np.zeros(512); e[0] = 1
    a = _mk(db, "", e)
    near = e.copy(); near[1] = 0.3
    b = _mk(db, "Anna", near)
    far = np.zeros(512); far[5] = 1
    c = _mk(db, "", far)
    s = people.merge_suggestions(db)
    assert [(x, y) for x, y, _ in s] == [(a, b)]
    people.say_not_same(db, a, b)
    assert people.merge_suggestions(db) == []
