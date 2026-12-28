"""Folder scan: hashing, previews, sharpness, metadata, faces. Pausable, resumable, safe to kill."""
import os, threading, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import cv2
from . import imaging, faces as F
from .db import u64
from .paths import sub

STAGE_DONE = 2


def thumb_path(photo_id):
    return str(sub("thumbs") / f"{photo_id}.jpg")


def walk(root, excluded_dirs):
    ex = [os.path.normcase(os.path.abspath(p)) for p in excluded_dirs]
    for dp, dns, fns in os.walk(root):
        ndp = os.path.normcase(os.path.abspath(dp))
        dns[:] = [d for d in dns if not any(os.path.normcase(os.path.abspath(os.path.join(dp, d))).startswith(e) for e in ex) and not d.startswith(".")]
        if any(ndp.startswith(e) for e in ex):
            continue
        for fn in fns:
            if os.path.splitext(fn)[1].lower() in imaging.EXTS and not fn.startswith("."):
                yield os.path.join(dp, fn)


class Scanner:
    def __init__(self, db, engine=None, on_progress=None, workers=None, rest=None):
        self.db, self.engine, self.on_progress = db, engine, on_progress or (lambda *a: None)
        from . import gentle
        prof = gentle.profile(db)
        self.workers = workers if workers is not None else prof['workers']
        self.rest = rest if rest is not None else prof['rest']  # pause after each photo, as a share of the time it took
        self._run = threading.Event()
        self._run.set()
        self._cancel = threading.Event()
        self.done = self.total = 0
        self.found = self.faces = self.errors = 0
        self.phase, self.current, self.started = "idle", "", 0.0

    def pause(self):
        self._run.clear()

    def resume(self):
        self._run.set()

    def cancel(self):
        self._cancel.set()
        self._run.set()

    def register(self, root):
        """Find files and add new or changed ones to the catalog. Returns ids that need analysis."""
        db = self.db
        db.q("INSERT OR IGNORE INTO roots(path) VALUES(?)", (root,))
        rid = db.one("SELECT id FROM roots WHERE path=?", (root,))["id"]
        excl = [r["path"] for r in db.all("SELECT path FROM excluded_dirs")]
        seen = set()
        for p in walk(root, excl):
            try:
                st = os.stat(p)
            except OSError:
                continue
            seen.add(p)
            self.found += 1
            row = db.one("SELECT id,size,mtime,stage FROM photos WHERE path=?", (p,))
            if row is None:
                db.q("INSERT INTO photos(path,root_id,size,mtime) VALUES(?,?,?,?)", (p, rid, st.st_size, st.st_mtime))
            elif row["size"] != st.st_size or abs(row["mtime"] - st.st_mtime) > 1:
                db.q("UPDATE photos SET size=?,mtime=?,stage=0,missing=0 WHERE id=?", (st.st_size, st.st_mtime, row["id"]))
                db.q("DELETE FROM faces WHERE photo_id=? AND state='auto'", (row["id"],))
            else:
                db.q("UPDATE photos SET missing=0 WHERE id=?", (row["id"],))
        for r in db.all("SELECT id,path FROM photos WHERE root_id=?", (rid,)):
            if r["path"] not in seen:
                db.q("UPDATE photos SET missing=1 WHERE id=?", (r["id"],))
        db.commit()
        return [r["id"] for r in db.all("SELECT id FROM photos WHERE root_id=? AND stage<? AND missing=0 ORDER BY id", (rid, STAGE_DONE))]

    def analyze_one(self, pid):
        db = self.db
        row = db.one("SELECT path FROM photos WHERE id=?", (pid,))
        path = row["path"]
        try:
            sha = imaging.sha256_file(path)
            im, size, info, exif = imaging.load(path, max_side=getattr(self.engine, "load_side", 1600))
            rgb = np.asarray(im)
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            imaging.save_thumb(im, thumb_path(pid))
            small = cv2.resize(rgb, (64, 64), interpolation=cv2.INTER_AREA)
            kind = []
            hint = imaging.metadata_hints(info, exif)
            if hint:
                kind.append("ai:" + hint)
            elif (not imaging.has_camera_exif(exif)) and os.path.splitext(path)[1].lower() == ".png" and size[0] == size[1] and size[0] in (512, 768, 1024, 1536, 2048):
                kind.append("ai:Square PNG of a common generator size with no camera data")
            if imaging.looks_flat(small):
                kind.append("art:Few flat colours, like a drawing or screenshot")
            if imaging.looks_collage(gray):
                kind.append("collage:Several frames separated by blank bands")
            result = dict(sha=sha, dh=u64(imaging.dhash(gray)), w=size[0], h=size[1], taken=imaging.taken_date(exif),
                          sharp=imaging.sharpness(gray), kind="|".join(kind), exif=int(imaging.has_camera_exif(exif)))
            fl = []
            if self.engine is not None:
                bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                scale = max(im.size) and (max(size) / max(im.size))
                for f in self.engine.detect(bgr):
                    emb = self.engine.embed(bgr, f)
                    q = F.face_quality(bgr, f)
                    fl.append((f.x * scale, f.y * scale, f.w * scale, f.h * scale, f.score, q, F.emb_to_blob(emb), self.crop_bytes(im, f)))
            result["faces"] = fl
            return pid, result, None
        except Exception as e:  # unreadable file: record and continue
            return pid, None, f"{type(e).__name__}: {e}"

    def analyze_rested(self, pid):
        t = time.time()
        r = self.analyze_one(pid)
        if self.rest > 0:
            time.sleep(min((time.time() - t) * self.rest, 2.0))  # let the computer breathe
        return r

    @staticmethod
    def crop_bytes(im, f, side=160, pad=0.35):
        """The small face picture shown in People, cut now while the photo is already open (saves re-opening it later)."""
        try:
            import io
            x0, y0 = f.x - f.w * pad, f.y - f.h * pad
            x1, y1 = f.x + f.w * (1 + pad), f.y + f.h * (1 + pad)
            c = im.crop((max(0, int(x0)), max(0, int(y0)), min(im.width, int(x1)), min(im.height, int(y1)))).convert("RGB")
            c.thumbnail((side, side))
            b = io.BytesIO(); c.save(b, "JPEG", quality=88)
            return b.getvalue()
        except Exception:
            return None

    def store(self, pid, r, err):
        db = self.db
        if err:
            db.q("UPDATE photos SET stage=?,error=? WHERE id=?", (STAGE_DONE, err, pid))
        else:
            db.q("""UPDATE photos SET sha256=?,dhash=?,width=?,height=?,taken=?,sharp=?,kind=?,has_exif=?,nfaces=?,stage=?,error=NULL WHERE id=?""",
                 (r["sha"], r["dh"], r["w"], r["h"], r["taken"], r["sharp"], r["kind"], r["exif"], len(r["faces"]), STAGE_DONE, pid))
            db.q("DELETE FROM faces WHERE photo_id=? AND state='auto'", (pid,))
            for (x, y, w, h, s, q, blob, crop) in r["faces"]:
                cur = db.q("INSERT INTO faces(photo_id,x,y,w,h,score,quality,emb) VALUES(?,?,?,?,?,?,?,?)", (pid, x, y, w, h, s, q, blob))
                if crop:
                    try:
                        with open(sub("faces") / f"{cur.lastrowid}.jpg", "wb") as fh:
                            fh.write(crop)
                    except OSError:
                        pass
        db.commit()

    def run(self, roots):
        """Scan every root. Returns number analysed. Blocks; call from a background thread."""
        import time as _t
        ids = []
        self.found = self.faces = self.errors = 0
        self.phase, self.started = "finding", _t.time()
        for r in roots:
            ids += self.register(r)
        self.total, self.done = len(ids), 0
        self.phase, self.started = "analysing", _t.time()
        self.on_progress(0, self.total, "")
        with ThreadPoolExecutor(self.workers) as ex:
            it = iter(ids)
            pending = set()
            from concurrent.futures import wait, FIRST_COMPLETED
            exhausted = False
            while (pending or not exhausted) and not self._cancel.is_set():
                self._run.wait()
                while not exhausted and len(pending) < self.workers * 2 and self._run.is_set() and not self._cancel.is_set():
                    try:
                        pid = next(it)
                    except StopIteration:
                        exhausted = True
                        break
                    pending.add(ex.submit(self.analyze_rested, pid))
                if not pending:
                    continue
                fin, pending = wait(pending, timeout=0.2, return_when=FIRST_COMPLETED)
                for fu in fin:
                    pid, r, err = fu.result()
                    self.store(pid, r, err)
                    self.faces += len(r["faces"]) if r else 0
                    self.errors += 1 if err else 0
                    self.current = os.path.basename(self.db.one("SELECT path FROM photos WHERE id=?", (pid,))["path"])
                    self.done += 1
                    self.on_progress(self.done, self.total, "")
        self.phase = "done"
        return self.done
