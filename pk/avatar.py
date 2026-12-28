"""Profile pictures drawn by the computer from a person's own photos.

For each person the app looks at their best photos, picks the sharpest, clearest, biggest face, cuts it out
from the ORIGINAL photo at high resolution (not a small thumbnail), cleans it and paints it as a smooth
illustration. Everything happens on this computer; nothing is uploaded."""
import cv2
import numpy as np
from PIL import Image

OUT = 384


def _sharpness(bgr):
    g = cv2.cvtColor(cv2.resize(bgr, (192, 192), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(g, cv2.CV_64F).var())


def portrait(bgr, size=OUT):
    """Clean, bright, painted-looking portrait of a face picture."""
    h, w = bgr.shape[:2]
    side = min(h, w)
    y0, x0 = (h - side) // 2, (w - side) // 2
    im = cv2.resize(bgr[y0:y0 + side, x0:x0 + side], (size, size), interpolation=cv2.INTER_LANCZOS4 if side < size else cv2.INTER_AREA)
    im = cv2.fastNlMeansDenoisingColored(im, None, 5, 5, 5, 15)  # remove grain and phone-camera noise
    soft = cv2.edgePreservingFilter(im, flags=1, sigma_s=40, sigma_r=0.25)  # smooth skin, keep features
    paint = cv2.stylization(im, sigma_s=45, sigma_r=0.28)  # painted look
    base = cv2.addWeighted(soft, 0.55, paint, 0.45, 0)
    # keep the eyes, brows, mouth and hair lines readable
    blur = cv2.GaussianBlur(im, (0, 0), 2.0)
    detail = cv2.subtract(im, blur)
    base = cv2.add(base, (detail * 0.9).astype(np.uint8))
    gray = cv2.medianBlur(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), 5)
    edges = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 11, 8)
    line = cv2.cvtColor(cv2.addWeighted(edges, 0.3, np.full_like(edges, 255), 0.7, 0), cv2.COLOR_GRAY2BGR)
    base = (base.astype(np.float32) * (line.astype(np.float32) / 255.0)).clip(0, 255).astype(np.uint8)
    # lively colour, even light
    lab = cv2.cvtColor(base, cv2.COLOR_BGR2LAB)
    lab[..., 0] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(lab[..., 0])
    base = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    hsv = cv2.cvtColor(base, cv2.COLOR_BGR2HSV).astype(np.float32)
    hsv[..., 1] = np.clip(hsv[..., 1] * 1.18, 0, 255); hsv[..., 2] = np.clip(hsv[..., 2] * 1.06, 0, 255)
    base = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
    # soft vignette so the face stands out
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    d = np.sqrt((xx - size / 2) ** 2 + (yy - size / 2) ** 2) / (size / 2)
    v = (1.0 - 0.22 * np.clip(d - 0.55, 0, 1) ** 1.5)[..., None]
    return (base.astype(np.float32) * v).clip(0, 255).astype(np.uint8)


def hi_crop(db, face_id, side=OUT, pad=0.10):
    """The face cut from the original photo at full detail."""
    from . import imaging
    r = db.one("SELECT f.x,f.y,f.w,f.h,p.path FROM faces f JOIN photos p ON p.id=f.photo_id WHERE f.id=?", (face_id,))
    im, size, *_ = imaging.load(r["path"], max_side=5000)
    s = im.width / size[0] if size[0] else 1
    cx, cy = (r["x"] + r["w"] / 2) * s, (r["y"] + r["h"] / 2) * s
    half = max(r["w"], r["h"]) * (0.5 + pad) * s
    box = (int(max(0, cx - half)), int(max(0, cy - half)), int(min(im.width, cx + half)), int(min(im.height, cy + half)))
    c = im.crop(box).convert("RGB")
    return cv2.cvtColor(np.asarray(c), cv2.COLOR_RGB2BGR)


BACKGROUNDS = [(224, 196, 140), (150, 205, 190), (190, 170, 235), (140, 175, 245), (150, 150, 240), (225, 190, 170), (170, 215, 150), (200, 200, 120)]


def face_only(img, key=0):
    """Keep only the face: an oval cut-out on a plain soft colour (no hair-line background, hats, people or rooms)."""
    size = img.shape[0]
    mask = np.zeros((size, size), np.float32)
    cv2.ellipse(mask, (size // 2, int(size * 0.50)), (int(size * 0.36), int(size * 0.44)), 0, 0, 360, 1.0, -1)
    mask = cv2.GaussianBlur(mask, (0, 0), size * 0.012)[..., None]
    b, g, r = BACKGROUNDS[key % len(BACKGROUNDS)]
    yy = np.linspace(1.0, 0.82, size, dtype=np.float32)[:, None, None]
    bg = (np.array([b, g, r], np.float32)[None, None, :] * yy) * np.ones((size, size, 1), np.float32)
    return (img.astype(np.float32) * mask + bg * (1 - mask)).clip(0, 255).astype(np.uint8)


def best_candidate(db, person_id, first_face, tries=5):
    """Sharpest and biggest face among the person's best photos."""
    ids = [first_face] if first_face else []
    for r in db.all("SELECT id FROM faces WHERE person_id=? AND state IN ('auto','confirmed') AND emb IS NOT NULL ORDER BY quality DESC LIMIT ?", (person_id, tries)):
        if r["id"] not in ids:
            ids.append(r["id"])
    best, best_score = None, -1.0
    for fid in ids[:tries]:
        try:
            c = hi_crop(db, fid)
        except Exception:
            continue
        score = _sharpness(c) * min(c.shape[0], 400) / 400.0
        if best is None or score > best_score:
            best, best_score = c, score
    if best is None:
        raise ValueError("no usable face picture")
    return best


def make_portrait(db, person_id, first_face, out_path):
    cv2.imwrite(out_path, face_only(portrait(best_candidate(db, person_id, first_face)), person_id), [cv2.IMWRITE_JPEG_QUALITY, 94])
