"""Small face pictures for the People screens. Made in the background, one photo opened once for all its faces."""
import os
from . import imaging
from .paths import sub


def crop_file(face_id):
    return str(sub("faces") / f"{face_id}.jpg")


def missing(db):
    return [r["id"] for r in db.all("SELECT id FROM faces") if not os.path.exists(crop_file(r["id"]))]


def make_for(db, face_ids, progress=None, side=160, pad=0.35, stop=None):
    """Create the missing pictures. Returns the ids that were made."""
    want = [f for f in face_ids if not os.path.exists(crop_file(f))]
    by_photo = {}
    for i in range(0, len(want), 500):
        chunk = want[i:i + 500]
        q = ",".join("?" * len(chunk))
        for r in db.all(f"SELECT f.id,f.x,f.y,f.w,f.h,p.path FROM faces f JOIN photos p ON p.id=f.photo_id WHERE f.id IN ({q})", chunk):
            by_photo.setdefault(r["path"], []).append(r)
    made, done = [], 0
    for path, rows in by_photo.items():
        if stop is not None and stop():
            break
        try:
            im, size, *_ = imaging.load(path, max_side=2600)
            s = im.width / size[0] if size[0] else 1
            for r in rows:
                x0, y0 = (r["x"] - r["w"] * pad) * s, (r["y"] - r["h"] * pad) * s
                x1, y1 = (r["x"] + r["w"] * (1 + pad)) * s, (r["y"] + r["h"] * (1 + pad)) * s
                c = im.crop((max(0, int(x0)), max(0, int(y0)), min(im.width, int(x1)), min(im.height, int(y1)))).convert("RGB")
                c.thumbnail((side, side))
                c.save(crop_file(r["id"]), "JPEG", quality=88)
                made.append(r["id"])
        except Exception:
            pass  # unreadable photo: its faces just show a grey square
        done += 1
        if progress:
            progress(done, len(by_photo))
    return made
