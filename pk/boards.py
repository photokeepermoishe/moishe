"""Vision boards: a small JSON model, layouts, and a Pillow renderer for PNG/PDF export. Originals are only read."""
import json, math, os, random, string
from PIL import Image, ImageDraw, ImageFont, ImageOps
from . import imaging

CANVAS = (1600, 1100)  # logical units; export scales this up


def new_board(name, photo_ids, title=None, layout="grid", bg="#f6efe4"):
    b = {"name": name, "w": CANVAS[0], "h": CANVAS[1], "bg": bg, "items": []}
    for i in photo_ids[:24]:
        b["items"].append(dict(id=_id(), type="photo", photo_id=i, x=0, y=0, w=300, h=220, rot=0, zoom=1.0, px=0.0, py=0.0, z=1))
    if title is not None:
        b["items"].append(dict(id=_id(), type="text", text=title, x=50, y=30, size=84, color="#17332f", rot=0, z=50))
    apply_layout(b, layout)
    return b


def _id():
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=8))


def apply_layout(b, kind):
    ph = [i for i in b["items"] if i["type"] == "photo"]
    n = len(ph)
    if not n:
        return
    W, H, top, m = b["w"], b["h"], 170, 30
    for it in ph:
        it["rot"] = 0
    if kind == "grid":
        c = math.ceil(math.sqrt(n * (W - 2 * m) / (H - top - m)))
        r = math.ceil(n / c)
        w, h = (W - m * (c + 1)) / c, (H - top - m * (r + 1) + m) / r
        for k, it in enumerate(ph):
            it.update(x=m + (k % c) * (w + m), y=top + (k // c) * (h + m), w=w, h=h)
    elif kind == "feature":
        if n == 1:
            ph[0].update(x=m, y=top, w=W - 2 * m, h=H - top - m)
        else:
            ph[0].update(x=m, y=top, w=W * 0.62, h=H - top - m)
            rest = ph[1:]
            col = 1 if len(rest) <= 3 else 2
            rows = math.ceil(len(rest) / col)
            cw = (W * 0.38 - 2 * m - (col - 1) * m) / col
            ch = (H - top - m - (rows - 1) * m) / rows
            for k, it in enumerate(rest):
                it.update(x=W * 0.62 + 2 * m + (k % col) * (cw + m), y=top + (k // col) * (ch + m), w=cw, h=ch)
    else:  # scatter
        rnd = random.Random(7)
        c = math.ceil(math.sqrt(n * 1.5))
        r = math.ceil(n / c)
        w, h = min(420, (W - 2 * m) / c * 1.25), min(320, (H - top - m) / r * 1.25)
        for k, it in enumerate(ph):
            it.update(x=m + (k % c) * ((W - 2 * m - w) / max(1, c - 1)) + rnd.uniform(-15, 15), y=top + (k // c) * ((H - top - m - h) / max(1, r - 1)) + rnd.uniform(-15, 15), w=w, h=h, rot=rnd.choice([-1, 1]) * rnd.uniform(2, 7), z=1 + k)


def _font(size):
    for name in ("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _cover(im, w, h, zoom, px, py):
    w, h = max(1, int(w)), max(1, int(h))
    s = max(w / im.width, h / im.height) * max(1.0, zoom)
    r = im.resize((max(w, int(im.width * s)), max(h, int(im.height * s))), Image.LANCZOS)
    ox = (r.width - w) / 2 + px * (r.width - w) / 2
    oy = (r.height - h) / 2 + py * (r.height - h) / 2
    ox, oy = max(0, min(r.width - w, ox)), max(0, min(r.height - h, oy))
    return r.crop((int(ox), int(oy), int(ox) + w, int(oy) + h))


def render(db, b, scale=2.0, preview=False):
    """Draw the board. preview=True uses the small cached thumbnails (fast); otherwise the full-quality originals."""
    W, H = int(b["w"] * scale), int(b["h"] * scale)
    canvas = Image.new("RGB", (W, H), b["bg"])
    for it in sorted(b["items"], key=lambda i: i.get("z", 0)):
        w, h = it.get("w", 0) * scale, it.get("h", 0) * scale
        if it["type"] == "photo":
            row = db.one("SELECT path FROM photos WHERE id=?", (it["photo_id"],))
            if not row:
                continue
            try:
                if preview:
                    from .scan import thumb_path
                    im = Image.open(thumb_path(it["photo_id"])).convert("RGB")
                else:
                    im, *_ = imaging.load(row["path"], max_side=int(max(w, h) * 2 * max(1.0, it.get("zoom", 1))) + 200)
            except Exception:
                continue
            tile = _cover(im, w, h, it.get("zoom", 1.0), it.get("px", 0.0), it.get("py", 0.0)).convert("RGBA")
        else:
            f = _font(max(8, int(it["size"] * scale)))
            d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
            bb = d.textbbox((0, 0), it["text"], font=f)
            tile = Image.new("RGBA", (bb[2] + 4, bb[3] + 4), (0, 0, 0, 0))
            ImageDraw.Draw(tile).text((0, 0), it["text"], font=f, fill=it["color"])
            w, h = tile.size
        if it.get("rot"):
            tile = tile.rotate(-it["rot"], expand=True, resample=Image.BICUBIC)
        cx, cy = it["x"] * scale + w / 2, it["y"] * scale + h / 2
        canvas.paste(tile, (int(cx - tile.width / 2), int(cy - tile.height / 2)), tile)
    return canvas


def export(db, b, path, scale=3.0):
    """Save PNG, JPEG or a one-page PDF (landscape). High quality unless scale is lowered."""
    im = render(db, b, scale)
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        im.save(path, "PDF", resolution=im.width / 11.0)  # fits an 11-inch-wide page
    elif ext in (".jpg", ".jpeg"):
        im.save(path, "JPEG", quality=95)
    else:
        im.save(path, "PNG")
    return path


def save(db, board_id, b):
    db.q("UPDATE boards SET name=?,data=?,updated=CURRENT_TIMESTAMP WHERE id=?", (b["name"], json.dumps(b), board_id))
    db.commit()


def create(db, b):
    cur = db.q("INSERT INTO boards(name,data) VALUES(?,?)", (b["name"], json.dumps(b)))
    db.commit()
    return cur.lastrowid


def load(db, board_id):
    return json.loads(db.one("SELECT data FROM boards WHERE id=?", (board_id,))["data"])
