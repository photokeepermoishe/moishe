"""Duplicates and review flags. Flags are derived and can always be recomputed; your decisions are kept."""
import numpy as np
from .db import from_s64

BLUR_BELOW = 60.0
LOW_RES_BELOW = 480
NEAR_DUP_BITS = 6
MAX_FACES = 4


def _popcount_rows(x):
    b = x.view(np.uint8).reshape(len(x), 8)
    return np.unpackbits(b, axis=1).sum(axis=1)


def near_groups(items, bits=NEAR_DUP_BITS):
    """items: list of (photo_id, dhash_unsigned). Union photos within `bits` of each other.
    Fast for big libraries: the 64-bit hash is cut into bits+1 pieces; two hashes that differ in at most `bits` places must
    match exactly in at least one piece, so only photos sharing a piece are compared."""
    n = len(items)
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    arr = np.array([h for _, h in items], dtype=np.uint64)
    k = bits + 1
    edges = [round(i * 64 / k) for i in range(k + 1)]
    seen = set()
    for c in range(k):
        lo, hi = edges[c], edges[c + 1]
        keys = (arr >> np.uint64(lo)) & np.uint64((1 << (hi - lo)) - 1)
        order = np.argsort(keys, kind="stable")
        sk = keys[order]
        cuts = np.flatnonzero(np.diff(sk)) + 1
        for grp in np.split(order, cuts):
            if len(grp) < 2:
                continue
            for pos in range(len(grp) - 1):
                i = int(grp[pos]); rest = grp[pos + 1:]
                d = _popcount_rows(arr[rest] ^ arr[i])
                for j in rest[d <= bits]:
                    j = int(j)
                    ra, rb = find(i), find(j)
                    if ra != rb:
                        parent[ra] = rb
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(items[i][0])
    return [g for g in groups.values() if len(g) > 1]


def quality_key(p):
    return (p["width"] or 0) * (p["height"] or 0), p["sharp"] or 0, p["size"] or 0


def recompute(db):
    """Rebuild duplicate groups and flags for every visible photo."""
    photos = {p["id"]: p for p in db.all("SELECT * FROM photos WHERE missing=0 AND hidden=0 AND stage>=2 AND error IS NULL")}
    db.q("DELETE FROM flags")
    db.q("DELETE FROM dupgroups")
    # duplicate families: identical files and look-alikes (bursts, resaves, resized copies) in one pass
    items = [(i, from_s64(p["dhash"])) for i, p in photos.items() if p["dhash"] is not None]
    groups = near_groups(items)
    gid = 0
    for ids in groups:
        gid += 1
        chosen = [i for i in ids if photos[i]["dup_keep"]]
        keeper = chosen[0] if chosen else max(ids, key=lambda i: quality_key(photos[i]))
        kind = "exact" if len({photos[i]["sha256"] for i in ids}) == 1 else "similar"
        for i in ids:
            db.q("INSERT INTO dupgroups(photo_id,grp,kind,keeper) VALUES(?,?,?,?)", (i, gid, kind, int(i == keeper)))
            if i != keeper:
                same = photos[i]["sha256"] == photos[keeper]["sha256"]
                db.q("INSERT INTO flags VALUES(?,?,?)", (i, "duplicate" if same else "similar",
                     "Same file contents as another photo." if same else "Nearly the same picture as another photo (burst, re-save or resized copy)."))
    faces_by_photo = {}
    for f in db.all("SELECT photo_id,w,score,quality FROM faces"):
        faces_by_photo.setdefault(f["photo_id"], []).append(f)
    small_pct = float(db.get("small_face_pct", "1.5"))
    blur_below = BLUR_BELOW * float(db.get("blur_factor", "1.0"))
    for i, p in photos.items():
        add = lambda code, why: db.q("INSERT OR REPLACE INTO flags VALUES(?,?,?)", (i, code, why))
        if (p["sharp"] or 0) < blur_below:
            add("blurry", f"Edges are soft (sharpness {p['sharp']:.0f}, flagged below {blur_below:.0f}).")
        if min(p["width"] or 0, p["height"] or 0) < LOW_RES_BELOW:
            add("lowres", f"Small picture ({p['width']}x{p['height']}).")
        for k in filter(None, (p["kind"] or "").split("|")):
            code, _, why = k.partition(":")
            label = {"ai": ("ai", "Possible AI image: " + why + ". This is a guess and can be wrong."), "art": ("illustration", "Looks like an illustration or screenshot: " + why + "."),
                     "collage": ("collage", "Looks like a collage or contact sheet: " + why + ".")}[code]
            add(*label)
        fs = faces_by_photo.get(i, [])
        if not fs:
            add("noface", "No face was found.")
        else:
            if len(fs) > MAX_FACES:
                add("manyfaces", f"{len(fs)} faces found. Photos with more than {MAX_FACES} are held back from person albums.")
            small = [f for f in fs if f["w"] < max(40, small_pct / 100 * max(p["width"], p["height"]))]
            if small:
                add("smallface", f"{len(small)} face(s) are too small or distant to identify reliably.")
            weak = [f for f in fs if (f["quality"] or 0) < 0.45 and f not in small]
            if weak:
                add("unclearface", f"{len(weak)} face(s) are blurry, turned away or partly covered.")
    db.commit()


def flags_of(db, photo_id):
    return db.all("SELECT code,reason FROM flags WHERE photo_id=?", (photo_id,))


def status(db, photo_id):
    p = db.one("SELECT decision FROM photos WHERE id=?", (photo_id,))
    if p["decision"] == "include":
        return "approved"
    if p["decision"] == "exclude":
        return "excluded"
    return "needs review" if flags_of(db, photo_id) else "ready"


def set_decision(db, ids, decision):
    db.con.executemany("UPDATE photos SET decision=? WHERE id=?", [(decision, i) for i in ids])
    db.log("decision", f"{decision}:{len(ids)} photos")
    db.commit()


def approve_unflagged(db):
    ids = [r["id"] for r in db.all("""SELECT id FROM photos WHERE missing=0 AND hidden=0 AND stage>=2 AND error IS NULL AND decision IS NULL
                                       AND id NOT IN (SELECT photo_id FROM flags)""")]
    set_decision(db, ids, "include")
    return len(ids)


def choose_keeper(db, photo_id):
    """Keep this photo; the other members of its group are excluded (nothing is deleted)."""
    g = db.one("SELECT grp FROM dupgroups WHERE photo_id=?", (photo_id,))
    members = [r["photo_id"] for r in db.all("SELECT photo_id FROM dupgroups WHERE grp=?", (g["grp"],))]
    for m in members:
        db.q("UPDATE photos SET dup_keep=? WHERE id=?", (int(m == photo_id), m))
    others = [m for m in members if m != photo_id]
    set_decision(db, [photo_id], "include")
    set_decision(db, others, "exclude")
    recompute(db)
    return others


def trash(db, photo_ids, to_trash=None):
    """Send files to the system Recycle Bin (after your confirmation in the UI). Returns the ids moved."""
    if to_trash is None:
        try:
            from send2trash import send2trash as to_trash
        except Exception as e:
            raise RuntimeError("Recycle Bin support is not installed (send2trash).") from e
    done = []
    for i in photo_ids:
        p = db.one("SELECT path FROM photos WHERE id=?", (i,))
        try:
            to_trash(p["path"])
        except FileNotFoundError:
            pass
        db.q("UPDATE photos SET missing=1,decision='exclude' WHERE id=?", (i,))
        done.append(i)
    db.log("trash", f"{len(done)} photos to Recycle Bin")
    db.commit()
    recompute(db)
    return done


def auto_sort(db):
    """Faces-only sorting, no questions asked. Photos nobody has decided on yet:
       - at least one face  -> included (the People step will ask only about faces it is unsure of)
       - an exact copy of another photo -> excluded (the original stays)
       - no face at all     -> 'other': set aside in 'Other pictures' (objects and places will use them later)
    Choices the user made themselves are never changed."""
    rows = db.all("""SELECT p.id, (SELECT COUNT(*) FROM faces f WHERE f.photo_id=p.id) nf,
                            EXISTS(SELECT 1 FROM flags g WHERE g.photo_id=p.id AND g.code='duplicate') dup
                     FROM photos p WHERE p.missing=0 AND p.hidden=0 AND p.stage>=2 AND p.error IS NULL AND p.decision IS NULL""")
    inc = [r["id"] for r in rows if r["nf"] and not r["dup"]]
    exc = [r["id"] for r in rows if r["dup"]]
    oth = [r["id"] for r in rows if not r["nf"] and not r["dup"]]
    for ids, d in ((inc, "include"), (exc, "exclude"), (oth, "other")):
        if ids:
            set_decision(db, ids, d)
    return dict(included=len(inc), copies=len(exc), other=len(oth))
