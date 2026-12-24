"""Draws the Photo Keeper logo and writes assets/icon.png, assets/icon.ico and assets/logo.svg. Run: python tools/make_icon.py"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "assets"
S = 2048  # drawn large, then scaled down for smooth edges
TEAL_TOP, TEAL_BOT = (22, 178, 160), (10, 72, 112)
CORAL, AMBER, WHITE = (255, 112, 96), (255, 196, 64), (255, 255, 255)


def gradient(size, top, bot):
    g = Image.new("RGB", (1, size))
    for y in range(size):
        t = y / (size - 1)
        g.putpixel((0, y), tuple(int(top[i] * (1 - t) + bot[i] * t) for i in range(3)))
    return g.resize((size, size))


def rounded_mask(size, box, r):
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).rounded_rectangle(box, r, fill=255)
    return m


def card(size, box, r, fill, angle, shadow=True):
    """A rounded card rotated about its centre, returned as an RGBA layer (with a soft shadow)."""
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(box, r, fill=fill + (255,))
    layer = layer.rotate(angle, resample=Image.BICUBIC, center=((box[0] + box[2]) / 2, (box[1] + box[3]) / 2))
    if shadow:
        sh = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        sh.paste((0, 30, 50, 120), mask=layer.split()[3])
        sh = sh.filter(ImageFilter.GaussianBlur(size * 0.012)).transform((size, size), Image.AFFINE, (1, 0, 0, 0, 1, -size * 0.012))
        return sh, layer
    return None, layer


def draw():
    base = gradient(S, TEAL_TOP, TEAL_BOT).convert("RGBA")
    bg = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bg.paste(base, mask=rounded_mask(S, (0, 0, S - 1, S - 1), int(S * 0.22)))
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))  # the photo stack, centred afterwards
    # back photo card (coral) and middle card (amber), fanned out
    for fill, ang, box in ((CORAL, 14, (430, 340, 1530, 1330)), (AMBER, 6, (400, 360, 1500, 1350))):
        sh, ly = card(S, box, 130, fill, ang)
        img = Image.alpha_composite(img, sh); img = Image.alpha_composite(img, ly)
    # front card: white photo with a person
    front = (330, 430, 1450, 1500)
    sh, ly = card(S, front, 140, WHITE, -5)
    img = Image.alpha_composite(img, sh); img = Image.alpha_composite(img, ly)
    # photo area inside the front card, with a sky-to-teal gradient, clipped to a rounded rectangle
    inner = (400, 500, 1380, 1430)
    pic = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    pg = gradient(S, (150, 226, 214), (22, 150, 150)).convert("RGBA")
    pic.paste(pg, mask=rounded_mask(S, inner, 90))
    d = ImageDraw.Draw(pic)
    cx = (inner[0] + inner[2]) // 2
    d.ellipse((inner[0] + 90, inner[1] + 80, inner[0] + 250, inner[1] + 240), fill=AMBER + (255,))  # sun
    d.ellipse((cx - 150, 640, cx + 150, 940), fill=(11, 74, 104, 255))                               # head
    d.ellipse((cx - 330, 960, cx + 330, 1660), fill=(11, 74, 104, 255))                              # shoulders
    clip = rounded_mask(S, inner, 90)
    pic.putalpha(Image.composite(pic.split()[3], Image.new("L", (S, S), 0), clip))
    rot = Image.new("RGBA", (S, S), (0, 0, 0, 0)); rot.alpha_composite(pic)
    rot = rot.rotate(-5, resample=Image.BICUBIC, center=((front[0] + front[2]) / 2, (front[1] + front[3]) / 2))
    img = Image.alpha_composite(img, rot)
    # sparkle in the corner
    sp = ImageDraw.Draw(img)
    x, y, r = 1560, 520, 190
    sp.polygon([(x, y - r), (x + r * .28, y - r * .28), (x + r, y), (x + r * .28, y + r * .28), (x, y + r), (x - r * .28, y + r * .28), (x - r, y), (x - r * .28, y - r * .28)], fill=WHITE + (255,))
    # centre and enlarge the stack: content spans about x 330-1760, y 330-1500
    k = 1.12
    cx, cy = 1045, 915
    tx, ty = S / 2 - cx * k, S / 2 + 10 - cy * k
    img = img.transform((S, S), Image.AFFINE, (1 / k, 0, -tx / k, 0, 1 / k, -ty / k), resample=Image.BICUBIC)
    return Image.alpha_composite(bg, img)


SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2048 2048" width="512" height="512">
<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#16b2a0"/><stop offset="1" stop-color="#0a4870"/></linearGradient>
<linearGradient id="p" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#96e2d6"/><stop offset="1" stop-color="#169696"/></linearGradient>
<clipPath id="c"><rect x="400" y="500" width="980" height="930" rx="90"/></clipPath></defs>
<rect width="2048" height="2048" rx="450" fill="url(#g)"/>
<g transform="translate(-142.4 -115.8) scale(1.12)"><rect x="430" y="340" width="1100" height="990" rx="130" fill="#ff7060" transform="rotate(-14 980 835)"/>
<rect x="400" y="360" width="1100" height="990" rx="130" fill="#ffc440" transform="rotate(-6 950 855)"/>
<g transform="rotate(5 890 965)"><rect x="330" y="430" width="1120" height="1070" rx="140" fill="#fff"/>
<g clip-path="url(#c)"><rect x="400" y="500" width="980" height="930" fill="url(#p)"/><circle cx="580" cy="660" r="80" fill="#ffc440"/>
<circle cx="890" cy="790" r="150" fill="#0b4a68"/><ellipse cx="890" cy="1310" rx="330" ry="350" fill="#0b4a68"/></g></g>
<path d="M1560 330l53 142 147 48-147 50-53 140-53-140-147-50 147-48z" fill="#fff"/></g></svg>
"""


def main():
    OUT.mkdir(exist_ok=True)
    img = draw()
    img.resize((512, 512), Image.LANCZOS).save(OUT / "icon.png")
    img.resize((256, 256), Image.LANCZOS).save(OUT / "icon.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    (OUT / "logo.svg").write_text(SVG, encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
