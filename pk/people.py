"""Grouping faces into people. Your corrections are stored and steer every later suggestion."""
import numpy as np
from .faces import blob_to_emb

from .faces import PROFILES
MIN_QUALITY = 0.45
MAX_EXEMPLARS = 30

ELIGIBLE = "p.decision='include' AND p.missing=0 AND p.hidden=0"


def thresholds(db):
    """Matching cut-offs for the active face model, shifted by the 'Face matching' setting (higher = more careful)."""
    base = PROFILES.get(db.get("engine", "opencv"), PROFILES["opencv"])
    off = float(db.get("match_offset", "0"))
    return {k: v + off for k, v in base.items()}


def _exemplars(db, person_id):
    rows = db.all(f"""SELECT f.emb,f.state,f.quality FROM faces f JOIN photos p ON p.id=f.photo_id
                      WHERE f.person_id=? AND f.state IN ('auto','confirmed') AND {ELIGIBLE} AND f.emb IS NOT NULL""", (person_id,))
    conf = [r for r in rows if r["state"] == "confirmed"]
    conf += db.all("SELECT emb,'confirmed' state,quality FROM seeds WHERE person_id=? AND emb IS NOT NULL", (person_id,))  # kept across a re-scan
    use = conf if conf else rows
    use = sorted(use, key=lambda r: -(r["quality"] or 0))[:MAX_EXEMPLARS]
    return np.stack([blob_to_emb(r["emb"]) for r in use]) if use else None, bool(conf)


def _score(ex, e):
    s = np.sort(ex @ e)[::-1]
    return float(s[:3].mean()) if len(s) >= 3 else float(s[0])


def assign_pending(db):
    """Place faces that belong to approved photos and have no person yet. Returns number placed."""
    pending = db.all(f"""SELECT f.id,f.emb,f.quality FROM faces f JOIN photos p ON p.id=f.photo_id
                         WHERE f.person_id IS NULL AND f.state IN ('auto','uncertain') AND {ELIGIBLE} AND f.emb IS NOT NULL
                         ORDER BY f.quality DESC""")
    if not pending:
        return 0
    th = thresholds(db)
    T_MATCH, T_SURE, T_JOIN_NEW = th["match"], th["sure"], th["join"]
    people = {r["id"]: r for r in db.all("SELECT id,name FROM people")}
    cache = {pid: _exemplars(db, pid) for pid in people}
    n = 0
    rejected = {}
    for r in db.all("SELECT face_id,person_id FROM rejected"):
        rejected.setdefault(r["face_id"], set()).add(r["person_id"])
    for f in pending:
        e = blob_to_emb(f["emb"])
        rej = rejected.get(f["id"], ())
        best, best_s = None, -1.0
        for pid, (ex, has_conf) in cache.items():
            if ex is None or pid in rej:
                continue
            s = _score(ex, e)
            # named or confirmed people use the published threshold; unnamed groups need a clearer match
            floor = T_MATCH if (people[pid]["name"] or has_conf) else T_JOIN_NEW
            if s >= floor and s > best_s:
                best, best_s = pid, s
        if best is None:
            cur = db.q("INSERT INTO people(name) VALUES('')")
            best, best_s = cur.lastrowid, 1.0
            people[best] = {"id": best, "name": ""}
            cache[best] = (e[None, :], False)
            state = "auto" if (f["quality"] or 0) >= MIN_QUALITY else "uncertain"
        else:
            state = "auto" if (best_s >= T_SURE and (f["quality"] or 0) >= MIN_QUALITY) else "uncertain"
            ex, hc = cache[best]
            if state == "auto":
                cache[best] = (np.vstack([ex, e[None, :]]) if len(ex) < MAX_EXEMPLARS else ex, hc)
        db.q("UPDATE faces SET person_id=?,state=?,sim=? WHERE id=?", (best, state, best_s, f["id"]))
        n += 1
    db.commit()
    cleanup(db)
    return n


def cleanup(db):
    db.q("""DELETE FROM people WHERE name='' AND id NOT IN (SELECT DISTINCT person_id FROM faces WHERE person_id IS NOT NULL)""")
    db.commit()


def reevaluate(db):
    """After a correction: re-run matching for faces still waiting on you, using the new knowledge."""
    db.q("UPDATE faces SET person_id=NULL WHERE state='uncertain'")
    db.commit()
    return assign_pending(db)


# ---- corrections (every one is logged) ----
def rename(db, person_id, name):
    db.q("UPDATE people SET name=? WHERE id=?", (name.strip(), person_id))
    db.log("rename", f"{person_id}:{name}")
    db.commit()


def confirm(db, face_id):
    db.q("UPDATE faces SET state='confirmed' WHERE id=? AND person_id IS NOT NULL", (face_id,))
    db.log("confirm", face_id)
    db.commit()
    reevaluate(db)


def reject(db, face_id):
    f = db.one("SELECT person_id FROM faces WHERE id=?", (face_id,))
    if f["person_id"] is not None:
        db.q("INSERT OR IGNORE INTO rejected VALUES(?,?)", (face_id, f["person_id"]))
    db.q("UPDATE people SET profile_face=NULL WHERE profile_face=?", (face_id,))
    db.q("UPDATE faces SET person_id=NULL,state='auto' WHERE id=?", (face_id,))
    db.log("reject", face_id)
    db.commit()
    assign_pending(db)
    return db.one("SELECT person_id FROM faces WHERE id=?", (face_id,))["person_id"]


def mark_unclear(db, face_id):
    db.q("UPDATE people SET profile_face=NULL WHERE profile_face=?", (face_id,))
    db.q("UPDATE faces SET person_id=NULL,state='unclear' WHERE id=?", (face_id,))
    db.log("unclear", face_id)
    db.commit()
    cleanup(db)


def move(db, face_ids, person_id):
    for fid in face_ids:
        db.q("UPDATE faces SET person_id=?,state='confirmed' WHERE id=?", (person_id, fid))
        db.q("DELETE FROM rejected WHERE face_id=? AND person_id=?", (fid, person_id))
    db.log("move", f"{len(face_ids)} faces -> {person_id}")
    db.commit()
    cleanup(db)
    reevaluate(db)


def split(db, face_ids):
    pid = db.q("INSERT INTO people(name) VALUES('')").lastrowid
    move(db, face_ids, pid)
    return pid


def merge(db, from_id, into_id):
    a = db.one("SELECT name FROM people WHERE id=?", (from_id,))
    b = db.one("SELECT name,profile_face FROM people WHERE id=?", (into_id,))
    db.q("UPDATE faces SET person_id=? WHERE person_id=?", (into_id, from_id))
    if not b["name"] and a["name"]:
        db.q("UPDATE people SET name=? WHERE id=?", (a["name"], into_id))
    db.q("DELETE FROM people WHERE id=?", (from_id,))
    db.log("merge", f"{from_id}->{into_id}")
    db.commit()
    reevaluate(db)


def set_profile(db, person_id, face_id):
    db.q("UPDATE people SET profile_face=? WHERE id=?", (face_id, person_id))
    db.commit()


def best_face(db, person_id):
    r = db.one(f"""SELECT f.id,f.quality FROM faces f JOIN photos p ON p.id=f.photo_id
                   WHERE f.person_id=? AND f.state IN ('auto','confirmed') AND {ELIGIBLE} ORDER BY f.quality DESC LIMIT 1""", (person_id,))
    return r


def suggest_profile(db, person_id, margin=0.1):
    """A clearer portrait than the current profile picture, if there is one. Never applied without asking."""
    cur = db.one("SELECT profile_face FROM people WHERE id=?", (person_id,))["profile_face"]
    best = best_face(db, person_id)
    if not best:
        return None
    if cur is None:
        return best["id"]
    cq = db.one("SELECT quality FROM faces WHERE id=?", (cur,))
    if cq is None or best["quality"] >= (cq["quality"] or 0) + margin:
        return best["id"] if best["id"] != cur else None
    return None


def album(db, person_id):
    return [r["id"] for r in db.all(f"""SELECT DISTINCT p.id FROM photos p JOIN faces f ON f.photo_id=p.id
        WHERE f.person_id=? AND f.state IN ('auto','confirmed') AND {ELIGIBLE} ORDER BY p.taken,p.path""", (person_id,))]


def keep_seeds(db, per_person=8):
    """Before a re-scan: remember what each named person looks like, so names survive the faces being re-detected."""
    for p in db.all("SELECT id FROM people WHERE name IS NOT NULL AND name!=''"):
        rows = db.all("""SELECT emb,quality FROM faces WHERE person_id=? AND state IN ('auto','confirmed') AND emb IS NOT NULL
                         ORDER BY (state='confirmed') DESC, quality DESC LIMIT ?""", (p["id"], per_person))
        for r in rows:
            db.q("INSERT INTO seeds(person_id,emb,quality) VALUES(?,?,?)", (p["id"], r["emb"], r["quality"]))
    db.commit()


def merge_suggestions(db, limit=40):
    """Pairs of groups whose average faces look alike enough that they may be the same person (people often get split in two)."""
    cents = {}
    for pe in db.all("SELECT id,name FROM people"):
        ex, _ = _exemplars(db, pe["id"])
        if ex is None:
            continue
        c = ex.mean(axis=0); nrm = np.linalg.norm(c)
        if nrm > 0:
            cents[pe["id"]] = (c / nrm, pe["name"] or "")
    lo = thresholds(db)["match"]
    skip = {(r["a"], r["b"]) for r in db.all("SELECT a,b FROM not_same")}
    ids = sorted(cents); out = []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if cents[a][1] and cents[b][1]:
                continue  # both already named: the user decided they are different people
            if (a, b) in skip:
                continue
            sim = float(cents[a][0] @ cents[b][0])
            if sim >= lo:
                out.append((a, b, sim))
    out.sort(key=lambda t: -t[2])
    return out[:limit]


def say_not_same(db, a, b):
    a, b = sorted((a, b))
    db.q("INSERT OR IGNORE INTO not_same VALUES(?,?)", (a, b)); db.log("not-same", f"{a},{b}"); db.commit()


def reset_faces(db):
    """Throw away all face data (used when the face model changes: numbers from two models cannot be compared).
    Includes the remembered look-alikes of named people, which would otherwise be compared against the wrong model."""
    for t in ("faces", "people", "rejected", "seeds", "not_same"):
        db.q(f"DELETE FROM {t}")
    db.q("UPDATE photos SET stage=0")
    db.commit()
