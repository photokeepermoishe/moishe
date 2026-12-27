"""Organising and exporting. Plans are previewed first; every file operation is journalled so it can be resumed or undone."""
import os, re, shutil
from . import imaging
from .people import album

RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def safe_name(name, fallback="Unnamed"):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name).strip().rstrip(". ")
    if not s:
        s = fallback
    if s.lower() in RESERVED:
        s += "_"
    return s[:80]


def build_plan(db, dest, mode="copy", primary=None, include_people=True, include_collections=True, include_other=True):
    """Returns {'ops': [...], 'folders': {rel_dir: count}, 'bytes': needed, 'shared': [photos in several folders]}."""
    primary = primary or {}
    targets = {}
    if include_people:
        for p in db.all("SELECT id,name FROM people WHERE name!='' ORDER BY name"):
            for pid in album(db, p["id"]):
                targets.setdefault(pid, []).append(os.path.join("People", safe_name(p["name"])))
    if include_collections:
        for c in db.all("SELECT id,name FROM collections ORDER BY name"):
            for r in db.all("SELECT photo_id FROM collection_photos WHERE collection_id=?", (c["id"],)):
                if db.one("SELECT 1 FROM photos WHERE id=? AND missing=0", (r["photo_id"],)):
                    targets.setdefault(r["photo_id"], []).append(os.path.join("Collections", safe_name(c["name"])))
    if include_other:
        for r in db.all("SELECT id FROM photos WHERE decision='other' AND missing=0 AND hidden=0"):
            targets.setdefault(r["id"], []).append("Other pictures")
    used, ops, folders, shared = {}, [], {}, []
    for pid, dirs in sorted(targets.items()):
        dirs = list(dict.fromkeys(dirs))
        if mode == "move":
            if len(dirs) > 1:
                shared.append(pid)
            dirs = [primary.get(pid) if primary.get(pid) in dirs else dirs[0]]
        ph = db.one("SELECT path,size,sha256 FROM photos WHERE id=?", (pid,))
        for d in dirs:
            base = os.path.basename(ph["path"])
            stem, ext = os.path.splitext(base)
            n, name = 1, base
            taken = used.setdefault(d, set())
            while name.lower() in taken or os.path.exists(os.path.join(dest, d, name)):
                n += 1
                name = f"{stem} ({n}){ext}"
            taken.add(name.lower())
            ops.append(dict(photo_id=pid, src=ph["path"], dst=os.path.join(dest, d, name), rel=os.path.join(d, name), size=ph["size"] or 0, sha=ph["sha256"], renamed=name != base))
            folders[d] = folders.get(d, 0) + 1
    need = sum(o["size"] for o in ops) if mode == "copy" else 0
    return dict(ops=ops, folders=folders, bytes=need, shared=shared)


def free_space(path):
    p = path
    while p and not os.path.exists(p):
        p = os.path.dirname(p)
    return shutil.disk_usage(p or ".").free


def start_job(db, plan, mode, dest):
    jid = db.q("INSERT INTO jobs(mode,dest,state) VALUES(?,?,'running')", (mode, dest)).lastrowid
    db.con.executemany("INSERT INTO ops(job_id,photo_id,src,dst,sha256) VALUES(?,?,?,?,?)", [(jid, o["photo_id"], o["src"], o["dst"], o["sha"]) for o in plan["ops"]])
    db.commit()
    return jid


def _unique(dst):
    if not os.path.exists(dst):
        return dst
    stem, ext = os.path.splitext(dst)
    n = 2
    while os.path.exists(f"{stem} ({n}){ext}"):
        n += 1
    return f"{stem} ({n}){ext}"


def _copy_verified(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".pkpart"
    shutil.copy2(src, tmp)
    if os.path.getsize(tmp) != os.path.getsize(src):
        os.remove(tmp)
        raise IOError("Copied file has the wrong size")
    os.rename(tmp, dst)  # dst was checked free; a rename never replaces on Windows


def run_job(db, job_id, progress=None, should_stop=lambda: False):
    """Do every pending operation. Safe to call again after an interruption."""
    job = db.one("SELECT * FROM jobs WHERE id=?", (job_id,))
    db.q("UPDATE jobs SET state='running' WHERE id=?", (job_id,))
    db.commit()
    ops = db.all("SELECT * FROM ops WHERE job_id=? AND state IN ('pending','error') ORDER BY id", (job_id,))
    total = db.one("SELECT COUNT(*) c FROM ops WHERE job_id=?", (job_id,))["c"]
    done = total - len(ops)
    for op in ops:
        if should_stop():
            db.q("UPDATE jobs SET state='interrupted' WHERE id=?", (job_id,))
            db.commit()
            return "interrupted"
        try:
            dst = _unique(op["dst"])
            src = op["src"]
            if not os.path.exists(src):
                if os.path.exists(op["dst"]) and job["mode"] == "move":  # finished just before an interruption
                    db.q("UPDATE ops SET state='done' WHERE id=?", (op["id"],))
                    db.q("UPDATE photos SET path=? WHERE id=?", (op["dst"], op["photo_id"]))
                    db.commit()
                    done += 1
                    continue
                raise FileNotFoundError(src)
            if job["mode"] == "copy":
                _copy_verified(src, dst)
            else:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                try:
                    if os.stat(src).st_dev == os.stat(os.path.dirname(dst)).st_dev:
                        os.rename(src, dst)
                    else:
                        raise OSError("cross-device")
                except OSError:
                    _copy_verified(src, dst)
                    if op["sha256"] and imaging.sha256_file(dst) != op["sha256"]:
                        os.remove(dst)
                        raise IOError("Verification failed; original left in place")
                    os.remove(src)
                db.q("UPDATE photos SET path=? WHERE id=?", (dst, op["photo_id"]))
            db.q("UPDATE ops SET state='done',dst=? WHERE id=?", (dst, op["id"]))
        except Exception as e:
            db.q("UPDATE ops SET state='error',error=? WHERE id=?", (str(e)[:300], op["id"]))
            db.log("export-error", f"{op['src']}: {e}")
        db.commit()
        done += 1
        if progress:
            progress(done, total)
    left = db.one("SELECT COUNT(*) c FROM ops WHERE job_id=? AND state IN ('pending','error')", (job_id,))["c"]
    db.q("UPDATE jobs SET state=? WHERE id=?", ("finished" if not left else "needs attention", job_id))
    db.commit()
    return "finished" if not left else "needs attention"


def undo_job(db, job_id, progress=None):
    """Move originals back, or remove the copies this job made. Returns list of problems."""
    job = db.one("SELECT * FROM jobs WHERE id=?", (job_id,))
    ops = db.all("SELECT * FROM ops WHERE job_id=? AND state='done' ORDER BY id DESC", (job_id,))
    problems = []
    for i, op in enumerate(ops, 1):
        try:
            if job["mode"] == "move":
                if not os.path.exists(op["dst"]):
                    raise FileNotFoundError(op["dst"])
                if os.path.exists(op["src"]):
                    raise FileExistsError(f"{op['src']} already exists; left where it is")
                os.makedirs(os.path.dirname(op["src"]), exist_ok=True)
                try:
                    os.rename(op["dst"], op["src"])
                except OSError:
                    _copy_verified(op["dst"], op["src"])
                    if op["sha256"] and imaging.sha256_file(op["src"]) != op["sha256"]:
                        os.remove(op["src"])
                        raise IOError("The restored copy did not match; the exported file was left in place")
                    os.remove(op["dst"])
                db.q("UPDATE photos SET path=? WHERE id=?", (op["src"], op["photo_id"]))
            else:
                if os.path.exists(op["dst"]):
                    if op["sha256"] and imaging.sha256_file(op["dst"]) != op["sha256"]:
                        raise IOError(f"{op['dst']} was changed after export; not removed")
                    os.remove(op["dst"])
            db.q("UPDATE ops SET state='undone' WHERE id=?", (op["id"],))
        except Exception as e:
            problems.append(str(e))
        db.commit()
        if progress:
            progress(i, len(ops))
    if job["mode"] == "move":  # tidy folders we created, only if empty
        for d in sorted({os.path.dirname(o["dst"]) for o in ops}, key=len, reverse=True):
            try:
                os.rmdir(d)
            except OSError:
                pass
    db.q("UPDATE jobs SET state=? WHERE id=?", ("restored" if not problems else "restore incomplete", job_id))
    db.log("undo", f"job {job_id}: {len(problems)} problems")
    db.commit()
    return problems


def recover_interrupted(db):
    """On startup: any job left 'running' was cut off. Mark it so the UI offers resume or restore."""
    db.q("UPDATE jobs SET state='interrupted' WHERE state='running'")
    db.commit()
    return [r["id"] for r in db.all("SELECT id FROM jobs WHERE state='interrupted'")]


def write_catalog(db, folder):
    """Portable catalog: JSON plus CSV files with relative names and labels. No face measurements."""
    import csv, json
    os.makedirs(folder, exist_ok=True)
    people = db.all("SELECT id,name FROM people WHERE name!=''")
    data = {"people": [{"name": p["name"], "photos": [os.path.basename(db.one("SELECT path FROM photos WHERE id=?", (i,))["path"]) for i in album(db, p["id"])]} for p in people],
            "collections": [{"name": c["name"], "photos": [os.path.basename(r["path"]) for r in db.all("SELECT p.path FROM photos p JOIN collection_photos cp ON cp.photo_id=p.id WHERE cp.collection_id=?", (c["id"],))]} for c in db.all("SELECT id,name FROM collections")]}
    with open(os.path.join(folder, "catalog.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    with open(os.path.join(folder, "photos.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["path", "taken", "width", "height", "decision", "people", "collections"])
        for p in db.all("SELECT * FROM photos WHERE missing=0 AND stage>=2 AND error IS NULL ORDER BY path"):
            ppl = "; ".join(r["name"] for r in db.all("SELECT DISTINCT pe.name FROM people pe JOIN faces f ON f.person_id=pe.id WHERE f.photo_id=? AND pe.name!='' AND f.state IN ('auto','confirmed')", (p["id"],)))
            cols = "; ".join(r["name"] for r in db.all("SELECT c.name FROM collections c JOIN collection_photos cp ON cp.collection_id=c.id WHERE cp.photo_id=?", (p["id"],)))
            cell = lambda s: ("'" + s) if isinstance(s, str) and s[:1] in "=+-@" else s  # spreadsheet formula guard
            w.writerow([cell(p["path"]), p["taken"], p["width"], p["height"], p["decision"] or "", cell(ppl), cell(cols)])
    return folder
