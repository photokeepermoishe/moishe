import os, sys, random
import numpy as np, cv2, pytest
from PIL import Image
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PHOTOKEEPER_HOME", str(tmp_path / "appdata"))
    yield


class FakeEngine:
    """Stand-in for YuNet+SFace: faces are saturated red-orange squares; the green channel is the 'identity'."""
    BASE = {i: (lambda r: r / np.linalg.norm(r))(np.random.default_rng(100 + i).normal(size=128)) for i in range(8)}

    def detect(self, bgr):
        from pk.faces import Face
        b, g, r = [bgr[:, :, i].astype(int) for i in range(3)]
        mask = ((r > 200) & (b < 70)).astype(np.uint8)
        n, lab, stats, _ = cv2.connectedComponentsWithStats(mask)
        out = []
        for i in range(1, n):
            x, y, w, h, a = stats[i]
            if a > 100:
                out.append(Face(float(x), float(y), float(w), float(h), 0.95, np.array([x, y, w, h])))
        return out

    def embed(self, bgr, f):
        x, y, w, h = [int(v) for v in f.raw]
        gmean = bgr[y + h // 2, x + w // 2, 1]
        ident = int(round(gmean / 30))
        e = self.BASE[ident] + np.random.default_rng(int(x * 7 + y)).normal(size=128) * 0.03
        return (e / np.linalg.norm(e)).astype(np.float32)


def textured(w=900, h=700, seed=0):
    rng = np.random.default_rng(seed)
    base = rng.integers(0, 255, (h // 8, w // 8, 3), dtype=np.uint8)
    im = cv2.resize(base, (w, h), interpolation=cv2.INTER_NEAREST)
    im = cv2.GaussianBlur(im, (0, 0), 1.2) + rng.integers(0, 20, (h, w, 3), dtype=np.uint8)
    im[:, :, 2] = np.minimum(im[:, :, 2], 180)  # keep random texture from looking like a 'face'
    return im


def add_face(im, x, y, size, ident):
    im[y:y + size, x:x + size] = (0, ident * 30, 255)  # BGR: red-orange, green encodes identity
    return im


def write(path, arr_bgr, fmt=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.fromarray(cv2.cvtColor(arr_bgr, cv2.COLOR_BGR2RGB)).save(path, fmt, quality=92) if (fmt or path.endswith(".jpg")) else Image.fromarray(cv2.cvtColor(arr_bgr, cv2.COLOR_BGR2RGB)).save(path)


@pytest.fixture
def library(tmp_path):
    root = str(tmp_path / "photos")
    P = lambda *a: os.path.join(root, *a)
    # Alice (id 1) x3, Bob (id 2) x2, a group photo of both, no-face, blurry, small, many faces, duplicates
    for i in range(3):
        write(P("trip", f"alice{i}.jpg"), add_face(textured(seed=i), 200 + i * 20, 150, 140, 1))
    for i in range(2):
        write(P("trip", f"bob{i}.jpg"), add_face(textured(seed=10 + i), 300, 200 + i * 10, 140, 2))
    write(P("trip", "both.jpg"), add_face(add_face(textured(seed=20), 100, 150, 130, 1), 500, 150, 130, 2))
    write(P("misc", "noface.jpg"), textured(seed=30))
    write(P("misc", "blurry.jpg"), cv2.GaussianBlur(add_face(textured(seed=31), 300, 200, 150, 1), (0, 0), 14))
    write(P("misc", "tiny.jpg"), add_face(textured(300, 200, seed=32), 100, 60, 30, 1))
    big = textured(seed=33)
    for k in range(6):
        add_face(big, 40 + k * 140, 300, 90, 3)
    write(P("misc", "crowd.jpg"), big)
    src = add_face(textured(seed=40), 250, 180, 150, 4)
    write(P("dups", "orig.jpg"), src)
    import shutil
    os.makedirs(P("dups"), exist_ok=True)
    shutil.copy(P("dups", "orig.jpg"), P("dups", "copy_of_orig.jpg"))
    write(P("dups", "resized.jpg"), cv2.resize(src, (450, 350)))
    write(P("art", "gen.png"), textured(1024, 1024, seed=50))  # square PNG, no camera data
    flat = np.full((600, 800, 3), 240, np.uint8); cv2.circle(flat, (400, 300), 120, (30, 90, 200), -1)
    write(P("art", "drawing.png"), flat)
    c = np.full((800, 1000, 3), 255, np.uint8)
    for (x, y) in [(10, 10), (510, 10), (10, 410), (510, 410)]:
        c[y:y + 380, x:x + 480] = textured(480, 380, seed=x + y)
    write(P("art", "collage.jpg"), c)
    return root


@pytest.fixture
def db():
    from pk.db import DB
    from pk.paths import data_dir
    return DB(data_dir() / "catalog.db")
