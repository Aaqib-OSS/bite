"""One look for every picture CH's repos draw: the green screen of his profile picture (CH, 12-15: "should the
background and theme of all the pictures match?" and "should the text match too?").

This file is the single source. Copies live in trawl (.github/theme.py) and connabyss.github.io
(.github/scripts/theme.py, plus theme.css for the pages); a test in each repo fails when its copy drifts.
Plain Python, no numpy, so any script can import it.
"""
from pathlib import Path

# ---- the screen ------------------------------------------------------------------------------------------------
GROUND = "#113c2b"  # the avatar's screen green, read off the profile picture (its cells are 0f3728 to 20654a)
GRID = "#3e7c64"  # the avatar's grid lines
MAJOR, MINOR = 40, 10  # px between grid lines at the size the picture is shown
MAJOR_ALPHA, MINOR_ALPHA = 0.30, 0.09
SCAN_ALPHA = 0.14  # one dark scanline every 3 px, like the avatar's CRT
EDGE_ALPHA = 0.38  # how dark the corners get
BORDER, BORDER_ALPHA = GRID, 0.75  # a 1 px frame around every picture
RADIUS = 14  # corner radius, px as shown
GLOW_BLUR, GLOW_ALPHA = 4, 0.22  # a soft glow under text, light enough to stay sharp
FRINGE = ("#de2878", "#28d6e2")  # the avatar's torn magenta and cyan edges: left edge, top half then bottom half

# ---- text ------------------------------------------------------------------------------------------------------
FONT = "JetBrains Mono"  # Medium for body, Bold for titles, numbers and links; Apache-2.0, in sun/fonts/
# every color is at least 4.5:1 on GROUND (WCAG AA); tests check it
TITLE = "#ecfff4"  # names, big numbers (11.8:1)
BODY = "#c4eed6"  # ordinary text (9.7:1)
MUTED = "#96c8b0"  # notes, captions (6.6:1)
ALERT = "#ff7ab0"  # failures, deadlines (5.1:1)
LINK = "#28d6e2"  # anything you can tap, and good news (6.9:1)
# sizes in px as the picture is shown on a desktop; a picture drawn bigger multiplies them by its own scale
SIZE = {"number": 30, "title": 22, "body": 13, "small": 11}

HERE = Path(__file__).resolve().parent
FONTS = HERE / "fonts" if (HERE / "fonts").is_dir() else HERE / "sun" / "fonts"
MONO, SANS = "JetBrainsMono", "Inter"  # files: JetBrainsMono-Medium.ttf, Inter-Bold.otf, ...
SANS_LABELS = True  # sentences and labels in Inter (sits well beside GitHub's own text); code and numbers in mono
_FILES = {}


def font_file(family, weight):
    for ext in ("ttf", "otf"):
        f = FONTS / f"{family}-{weight}.{ext}"
        if f.exists():
            return f
    raise FileNotFoundError(f"{family}-{weight} not in {FONTS}")


def _font(family, weight):
    key = (family, weight)
    if key not in _FILES:
        from fontTools.ttLib import TTFont
        f = TTFont(str(font_file(family, weight)))
        _FILES[key] = (f.getGlyphSet(), f.getBestCmap(), f["hmtx"].metrics, f["head"].unitsPerEm, f["hhea"].ascent)
    return _FILES[key]


def text_width(text, size, family=MONO, weight="Medium"):
    gs, cmap, hmtx, upm, _ = _font(family, weight)
    return sum(hmtx[cmap.get(ord(ch), ".notdef")][0] for ch in text) * size / upm


def ascent(size, family=MONO, weight="Medium"):
    """px from the top of a line to its baseline"""
    return round(_font(family, weight)[4] * size / _font(family, weight)[3])


def svg_text(text, size, x, baseline, color, family=MONO, weight="Medium", anchor="start"):
    """One <path> of text in outlines, placed like SVG <text> (x, baseline, text-anchor start or end)."""
    if anchor == "end":
        x -= text_width(text, size, family, weight)
    d, _ = text_path(text, size, x, baseline - ascent(size, family, weight), family, weight)
    words = text.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
    return f'<path data-text="{words}" fill="{color}" d="{d}"/>' if d else ""


def text_path(text, size, x, y, family=MONO, weight="Medium"):
    """Text as plain vector outlines: sharp at any size, and no font needed on the reader's side (a picture shown
    through <img> can't load fonts). (x, y) is the top-left of the line. Returns (path data, x after the text)."""
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    gs, cmap, hmtx, upm, asc = _font(family, weight)
    k = size / upm
    base = y + round(asc * k)
    parts = []
    for ch in text:
        name = cmap.get(ord(ch), ".notdef")
        if not ch.isspace():
            pen = SVGPathPen(gs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
            gs[name].draw(TransformPen(pen, (k, 0, 0, -k, x, base)))
            parts.append(pen.getCommands())
        x += hmtx[name][0] * k
    return " ".join(q for q in parts if q), x


def rgb(color):
    """'#113c2b' -> (17, 60, 43)"""
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def contrast(a, b=GROUND):
    """WCAG contrast ratio of two '#rrggbb' colors."""
    def lum(c):
        v = [x / 255 for x in rgb(c)]
        v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def svg_defs(w, h, scale=1.0, uid="s"):
    """<defs> for svg_ground: grid patterns, scanlines, the corner shade, the rounded clip and the text glow."""
    M, m = MAJOR * scale, MINOR * scale
    return (
        f'<clipPath id="{uid}c"><rect width="{w}" height="{h}" rx="{RADIUS * scale:g}"/></clipPath>'
        f'<pattern id="{uid}m" width="{m:g}" height="{m:g}" patternUnits="userSpaceOnUse">'
        f'<path d="M0 0H{m:g}M0 0V{m:g}" stroke="{GRID}" stroke-opacity="{MINOR_ALPHA}" stroke-width="{scale:g}"/></pattern>'
        f'<pattern id="{uid}M" width="{M:g}" height="{M:g}" patternUnits="userSpaceOnUse">'
        f'<path d="M0 0H{M:g}M0 0V{M:g}" stroke="{GRID}" stroke-opacity="{MAJOR_ALPHA}" stroke-width="{2 * scale:g}"/></pattern>'
        f'<pattern id="{uid}l" width="4" height="{3 * scale:g}" patternUnits="userSpaceOnUse">'
        f'<rect width="4" height="{scale:g}" fill="#000" fill-opacity="{SCAN_ALPHA}"/></pattern>'
        f'<radialGradient id="{uid}v" cx=".5" cy=".5" r=".72"><stop offset=".5" stop-color="#000" stop-opacity="0"/>'
        f'<stop offset="1" stop-color="#000" stop-opacity="{EDGE_ALPHA}"/></radialGradient>'
        f'<filter id="{uid}g" x="-5%" y="-5%" width="110%" height="110%">'
        f'<feGaussianBlur stdDeviation="{GLOW_BLUR * scale:g}"/></filter>')


def svg_ground(w, h, scale=1.0, uid="s"):
    """The screen itself, to open a clip-path="url(#{uid}c)" group with (needs svg_defs)."""
    return (f'<rect width="{w}" height="{h}" fill="{GROUND}"/>'
            f'<rect width="{w}" height="{h}" fill="url(#{uid}m)"/><rect width="{w}" height="{h}" fill="url(#{uid}M)"/>'
            f'<rect width="{w}" height="{h}" fill="url(#{uid}l)"/><rect width="{w}" height="{h}" fill="url(#{uid}v)"/>')


def svg_frame(w, h, scale=1.0):
    """The 1 px border and the torn magenta/cyan fringe on the left edge, drawn last."""
    s = scale
    return (f'<rect x="1" y="{26 * s:g}" width="{2 * s:g}" height="{h * 0.42 - 26 * s:.0f}" fill="{FRINGE[0]}"/>'
            f'<rect x="{3 * s:g}" y="{h * 0.5:.0f}" width="{2 * s:g}" height="{h * 0.5 - 26 * s:.0f}" fill="{FRINGE[1]}"/>'
            f'<rect x="{s / 2:g}" y="{s / 2:g}" width="{w - s:g}" height="{h - s:g}" rx="{RADIUS * s:g}" fill="none" '
            f'stroke="{BORDER}" stroke-opacity="{BORDER_ALPHA}" stroke-width="{s:g}"/>')


def pil_ground(w, h, scale=1.0):
    """The same screen as a PIL image (RGBA, rounded corners see-through), for pictures drawn as PNGs."""
    from PIL import Image, ImageDraw, ImageFilter
    im = Image.new("RGB", (w, h), rgb(GROUND))
    over = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    g = rgb(GRID)
    for step, alpha, width in ((MINOR * scale, MINOR_ALPHA, max(1, round(scale))),
                               (MAJOR * scale, MAJOR_ALPHA, max(1, round(2 * scale)))):
        a = round(255 * alpha)
        x = 0.0
        while x < w:
            d.line([(round(x), 0), (round(x), h)], fill=g + (a,), width=width)
            x += step
        y = 0.0
        while y < h:
            d.line([(0, round(y)), (w, round(y))], fill=g + (a,), width=width)
            y += step
    im = Image.alpha_composite(im.convert("RGBA"), over)
    scan = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ds = ImageDraw.Draw(scan)
    y, line = 0.0, max(1, round(scale))
    while y < h:
        ds.rectangle([0, round(y), w, round(y) + line - 1], fill=(0, 0, 0, round(255 * SCAN_ALPHA)))
        y += 3 * scale
    im = Image.alpha_composite(im, scan)
    # corner shade: a small radial falloff, scaled up (cheap and smooth)
    sw, sh = 64, max(2, round(64 * h / w))
    shade = Image.new("L", (sw, sh))
    shade.putdata([round(255 * EDGE_ALPHA * min(1, max(0, (((x - sw / 2) / (sw / 2)) ** 2 + ((y - sh / 2) / (sh / 2)) ** 2) ** 0.5 / 1.44 - 0.5) / 0.5))
                   for y in range(sh) for x in range(sw)])
    dark = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dark.putalpha(shade.resize((w, h), Image.BICUBIC).filter(ImageFilter.GaussianBlur(2)))
    im = Image.alpha_composite(im, dark)
    return im


def pil_frame(im, scale=1.0):
    """Border, fringe and rounded corners on a PIL picture made with pil_ground (returns a new image)."""
    from PIL import Image, ImageDraw
    w, h = im.size
    s = scale
    over = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    d.rectangle([1, round(26 * s), 1 + round(2 * s) - 1, round(h * 0.42)], fill=rgb(FRINGE[0]) + (255,))
    d.rectangle([round(3 * s), round(h * 0.5), round(3 * s) + round(2 * s) - 1, h - round(26 * s)], fill=rgb(FRINGE[1]) + (255,))
    d.rounded_rectangle([0, 0, w - 1, h - 1], round(RADIUS * s), outline=rgb(BORDER) + (round(255 * BORDER_ALPHA),),
                        width=max(1, round(s)))
    out = Image.alpha_composite(im.convert("RGBA"), over)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], round(RADIUS * s), fill=255)
    out.putalpha(mask)
    return out


def css():
    """The same theme for web pages (connabyss.github.io/theme.css is this, written by write_css)."""
    return (":root{"
            f"--ground:{GROUND};--grid:{GRID};--title:{TITLE};--body:{BODY};--muted:{MUTED};--alert:{ALERT};"
            f"--link:{LINK};--fringe-a:{FRINGE[0]};--fringe-b:{FRINGE[1]};--radius:{RADIUS}px;"
            f"--font:'{FONT}',ui-monospace,monospace;"
            + "".join(f"--size-{k}:{v}px;" for k, v in SIZE.items()) + "}\n"
            ".screen{background-color:var(--ground);background-image:"
            f"radial-gradient(ellipse at center,transparent 50%,rgba(0,0,0,{EDGE_ALPHA}) 100%),"
            f"repeating-linear-gradient(0deg,rgba(0,0,0,{SCAN_ALPHA}) 0 1px,transparent 1px 3px),"
            f"linear-gradient(rgba(62,124,100,{MAJOR_ALPHA}) 2px,transparent 2px),"
            f"linear-gradient(90deg,rgba(62,124,100,{MAJOR_ALPHA}) 2px,transparent 2px),"
            f"linear-gradient(rgba(62,124,100,{MINOR_ALPHA}) 1px,transparent 1px),"
            f"linear-gradient(90deg,rgba(62,124,100,{MINOR_ALPHA}) 1px,transparent 1px);"
            f"background-size:100% 100%,100% 3px,{MAJOR}px {MAJOR}px,{MAJOR}px {MAJOR}px,{MINOR}px {MINOR}px,{MINOR}px {MINOR}px;"
            f"border:1px solid rgba(62,124,100,{BORDER_ALPHA});border-radius:var(--radius);color:var(--body);"
            "font-family:var(--font)}\n")
