"""Reading images and measuring them. Originals are only ever opened read-only."""
import hashlib, os
from datetime import datetime
import numpy as np
import cv2
from PIL import Image, ImageOps

try:  # optional HEIC support
    import pillow_heif
    pillow_heif.register_heif_opener()
except Exception:
    pass

Image.MAX_IMAGE_PIXELS = 400_000_000
EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif", ".gif"}
AI_SOFTWARE = ("stable diffusion", "midjourney", "dall", "firefly", "comfyui", "automatic1111", "novelai", "leonardo", "imagen", "flux")
AI_KEYS = ("parameters", "prompt", "workflow", "sd-metadata", "invokeai", "dream")


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def load(path, max_side=1600):
    """Return (RGB PIL image scaled so its long side <= max_side, original size, PIL info dict, exif)."""
    im = Image.open(path)
    info = dict(im.info or {})
    try:
        exif = im.getexif()
    except Exception:
        exif = {}
    size = im.size
    try:  # EXIF orientation 5-8 means the picture is shown rotated a quarter turn: report the size as displayed
        if exif and exif.get(274, 1) in (5, 6, 7, 8):
            size = (size[1], size[0])
    except Exception:
        pass
    if im.format == "JPEG":
        im.draft("RGB", (max_side, max_side))
    im = ImageOps.exif_transpose(im)
    if im.mode not in ("RGB",):
        bg = im.convert("RGBA") if im.mode in ("P", "LA", "RGBA") or "transparency" in im.info else im
        if bg.mode == "RGBA":
            flat = Image.new("RGB", bg.size, (255, 255, 255))
            flat.paste(bg, mask=bg.split()[3])
            im = flat
        else:
            im = im.convert("RGB")
    if max(im.size) > max_side:
        im.thumbnail((max_side, max_side), Image.HAMMING, reducing_gap=2.0)
    return im, size, info, exif


def dhash(gray_small):
    g = cv2.resize(gray_small, (9, 8), interpolation=cv2.INTER_AREA)
    bits = (g[:, 1:] > g[:, :-1]).flatten()
    n = 0
    for b in bits:
        n = (n << 1) | int(b)
    return n


def hamming(a, b):
    return bin(a ^ b).count("1")


def sharpness(gray):
    h, w = gray.shape
    s = 800 / max(h, w)
    if s < 1:
        gray = cv2.resize(gray, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def looks_flat(rgb_small):
    """Illustration or screenshot: most pixels fall into very few colours."""
    q = (rgb_small // 16).reshape(-1, 3)
    codes = q[:, 0].astype(np.int32) * 256 + q[:, 1] * 16 + q[:, 2]
    _, counts = np.unique(codes, return_counts=True)
    top = np.sort(counts)[::-1][:12].sum() / counts.sum()
    return bool(top > 0.9)


def looks_collage(gray):
    """Contact sheets and collages have uniform bands crossing the whole picture."""
    h, w = gray.shape
    if min(h, w) < 120:
        return False
    s = 400 / max(h, w)
    g = cv2.resize(gray, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA).astype(np.float32)
    H, W = g.shape

    def bands(axis):
        prof_std = g.std(axis=axis)
        prof_mean = g.mean(axis=axis)
        flat = (prof_std < 6) & ((prof_mean > 235) | (prof_mean < 20))
        n, i, edge = 0, 0, 0
        L = len(flat)
        while i < L:
            if flat[i]:
                j = i
                while j < L and flat[j]:
                    j += 1
                if i > 0.05 * L and j < 0.95 * L:
                    n += 1
                i = j
            else:
                i += 1
        return n
    return bands(1) >= 1 and bands(0) >= 1


def metadata_hints(info, exif):
    txt = []
    for k, v in info.items():
        if isinstance(k, str) and k.lower() in AI_KEYS:
            return f"Embedded generator data ({k})"
        if isinstance(v, str):
            txt.append(v.lower())
    try:
        soft = str(exif.get(305, "")).lower()
        txt.append(soft)
    except Exception:
        pass
    for t in txt:
        if any(a in t for a in AI_SOFTWARE):
            return "Software tag names an image generator"
    return ""


def taken_date(exif):
    for tag in (36867, 306):
        try:
            v = exif.get_ifd(0x8769).get(tag) if tag == 36867 else exif.get(tag)
            if v:
                return datetime.strptime(str(v)[:19], "%Y:%m:%d %H:%M:%S").date().isoformat()
        except Exception:
            continue
    return None


def has_camera_exif(exif):
    try:
        return bool(exif.get(271) or exif.get(272))
    except Exception:
        return False


def save_thumb(im, dest, side=256):
    t = im.copy()
    t.thumbnail((side, side), Image.HAMMING, reducing_gap=2.0)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    t.save(dest, "JPEG", quality=82)
