"""Ship gate: looks at every page a pull request touches the way a stranger would, before CH does.

For each page in .github/ship-gate.json it opens a real browser at phone (390 px) and PC (1280 px) width, takes
screenshots and checks five things a person notices first:

  contrast      text too faint against what's behind it, including text drawn on pictures (read with OCR)
  tap           buttons, links and clickable marks too small to hit (44 px on phone, 24 px on PC)
  overflow      the page scrolls sideways, or text runs off the screen or gets cut off
  crowded       too many words on the first phone screen
  tiny          text too small to read

The same checks run on the pull request's base, and only problems the pull request adds fail the job, so old
problems never block a fix. Every problem is listed either way.

  gate.py run --root DIR --out DIR [--config FILE] [--repo OWNER/NAME --sha SHA]
  gate.py diff HEAD_OUT BASE_OUT        writes summary.md and new.json into HEAD_OUT, exits 1 on new problems
  gate.py selftest                      proves each check fires on a bad page and stays quiet on a good one
  gate.py picture FILE@WIDTH ...        just the text-in-picture check, for generated art (exits 1 on a problem)

Needs: playwright (Python) with Chromium, Pillow, and tesseract for text inside pictures. No AI, no paid API.
"""
import argparse
import csv
import functools
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

try:
    from PIL import Image, ImageFilter
except ImportError:  # the parts that need no pictures (fingerprint, diff, README links) still load for the repo's tests
    Image = ImageFilter = None

HERE = Path(__file__).resolve().parent
VIEWPORTS = {"phone": (390, 844), "desktop": (1280, 800)}
# Text inside pictures is judged from pixels (OCR finds the words, a median filter guesses what's behind them), so
# anti-aliased edges make every reading a bit low. 3.5:1 keeps clean captions quiet and still catches text that
# drowns in the picture (the 12-09 profile caption measured 2.6:1; after its fix, 4.1:1).
IMAGE_TEXT_RATIO = 3.5
MAX_RUNS = 60  # text runs checked per style group
SCALE = 2  # screenshots at 2x, like a phone screen, so OCR and thin lines are judged fairly
DEFAULTS = {
    "min_tap": {"phone": 44, "desktop": 24},
    "crowd_words": 70,
    "min_font_px": 12,
    "min_image_text_px": 7,
    "ignore": [],
}

# ---------------------------------------------------------------------------------------------- color math

def _lin(v):
    v /= 255
    return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4


LUM = [_lin(v) for v in range(256)]


def lum(rgb):
    r, g, b = rgb[:3]
    return 0.2126 * LUM[int(r)] + 0.7152 * LUM[int(g)] + 0.0722 * LUM[int(b)]


def ratio(a, b):
    """WCAG contrast ratio between two relative luminances."""
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def blend(fg, alpha, bg):
    return tuple(fg[i] * alpha + bg[i] * (1 - alpha) for i in range(3))


def pct(values, p):
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * p))] if values else None


def needed_ratio(size_px, weight):
    """WCAG AA: 4.5:1, or 3:1 for large text (24 px, or 18.66 px bold)."""
    return 3.0 if size_px >= 24 or (size_px >= 18.66 and weight >= 700) else 4.5

# ---------------------------------------------------------------------------------------------- pages

GITHUB_CSS = """
body{margin:0;background:#fff;color:#1f2328;font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans",
Helvetica,Arial,sans-serif;word-wrap:break-word}
.markdown-body{box-sizing:border-box;max-width:894px;margin:0 auto;padding:32px}
@media (max-width:600px){.markdown-body{padding:16px}}
.markdown-body img{max-width:100%;box-sizing:content-box}
.markdown-body h1,.markdown-body h2{border-bottom:1px solid #d1d9e0b3;padding-bottom:.3em}
.markdown-body h1{font-size:2em}.markdown-body h2{font-size:1.5em}
.markdown-body a{color:#0969da;text-decoration:underline;text-underline-offset:.2rem}
.markdown-body code{background:#818b981f;border-radius:6px;padding:.2em .4em;font-size:85%}
.markdown-body pre{background:#f6f8fa;border-radius:6px;padding:16px;overflow:auto;font-size:85%}
.markdown-body pre code{background:none;padding:0;font-size:100%}
.markdown-body table{border-collapse:collapse;display:block;width:max-content;max-width:100%;overflow:auto}
.markdown-body td,.markdown-body th{border:1px solid #d1d9e0;padding:6px 13px}
.markdown-body blockquote{color:#59636e;border-left:.25em solid #d1d9e0;margin:0;padding:0 1em}
.markdown-body details summary{cursor:pointer}
"""


def same_commit_urls(html, repo, tree, upstream=None):
    """Pictures the README pulls from this repo's main branch are shown from the tree under test (the checkout the
    gate is looking at, so a pull request that changes one is judged on its new version, and base fixes made since it
    branched are in too). On a fork's pull request the README still points at upstream main; those go there too."""
    if not repo or not tree:
        return html
    for owner in dict.fromkeys(filter(None, (repo, upstream))):
        html = html.replace(f"https://raw.githubusercontent.com/{owner}/main/", tree)
    return html


def markdown_base(tree, rel_path):
    """Where a README's relative links point: its own folder in the tree under test."""
    rel = Path(rel_path).parent.as_posix()
    return tree + ("" if rel in ("", ".") else rel + "/")


def render_markdown(md_path, repo, sha, rel_path="README.md", root=None):
    """Render a README the way GitHub does (GitHub's own markdown API), with GitHub-like styling."""
    text = Path(md_path).read_text(encoding="utf-8")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    req = urllib.request.Request(
        "https://api.github.com/markdown",
        data=json.dumps({"text": text, "mode": "gfm", "context": repo}).encode(),
        headers={"Accept": "application/vnd.github+json", "Content-Type": "application/json", "User-Agent": "ship-gate",
                 **({"Authorization": f"Bearer {token}"} if token else {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read().decode("utf-8")
    except Exception as e:  # no API (offline, rate limit): a plain local render still shows layout and pictures
        import markdown
        print(f"  GitHub's markdown API failed ({e}); using a local render", flush=True)
        body = markdown.markdown(text, extensions=["tables", "fenced_code"])
    tree = Path(root).resolve().as_uri() + "/" if root else f"https://raw.githubusercontent.com/{repo}/{sha}/"
    body = same_commit_urls(body, repo, tree, os.environ.get("GITHUB_REPOSITORY"))
    return (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,'
            f'initial-scale=1"><base href="{markdown_base(tree, rel_path)}"><title>{Path(md_path).name}'
            f'</title><style>{GITHUB_CSS}</style></head><body><article class="markdown-body">{body}</article>'
            f'</body></html>')


def image_page(src, widths):
    return (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,'
            f'initial-scale=1"><style>body{{margin:0;background:#0d1117}}img{{display:block;width:100%;margin:0 auto}}'
            f'@media (min-width:601px){{img{{width:{widths.get("desktop", 830)}px}}}}'
            f'@media (max-width:600px){{img{{width:{widths.get("phone", 358)}px}}}}</style></head>'
            f'<body><img src="{src}" alt=""></body></html>')


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve(root):
    handler = functools.partial(_Quiet, directory=str(root))
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd

# ---------------------------------------------------------------------------------------------- in the browser

COLLECT_JS = r"""
(cfg) => {
  const vw = innerWidth, vh = innerHeight, sy = scrollY, sx = scrollX;
  const SKIP = new Set(['SCRIPT','STYLE','NOSCRIPT','TEMPLATE','TITLE','HEAD']);
  const opac = (el) => { let o = 1; for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      const cs = getComputedStyle(e); if (cs.display === 'none' || cs.visibility === 'hidden') return 0;
      o *= parseFloat(cs.opacity); } return o; };
  const cv = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
  const color = (c) => { const m = (c || '').match(/^rgba?\(([^)]+)\)/); if (!m) {  // oklch(), lab(), color(): let the browser paint it
      if (!c || !cv) return null; cv.clearRect(0, 0, 1, 1); cv.fillStyle = 'rgba(0,0,0,0)'; cv.fillStyle = c; cv.fillRect(0, 0, 1, 1);
      const d = cv.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; }
      const p = m[1].split(/[ ,\/]+/).filter(Boolean).map(parseFloat); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; };
  const path = (el) => { const parts = []; for (let e = el; e && e.nodeType === 1 && parts.length < 4; e = e.parentElement) {
      let s = e.tagName.toLowerCase(); if (e.id) { parts.unshift(s + '#' + e.id); break; }
      const c = (e.getAttribute('class') || '').trim().split(/\s+/).filter(Boolean)[0];
      if (c) s += '.' + c; parts.unshift(s); } return parts.join(' > '); };
  const label = (el) => (el.getAttribute('aria-label') || el.getAttribute('title') || el.textContent || el.getAttribute('alt') ||
      (el.querySelector && el.querySelector('img[alt]:not([alt=""])') ? el.querySelector('img[alt]:not([alt=""])').getAttribute('alt') : '') || '')
      .replace(/\s+/g, ' ').trim().slice(0, 60);
  const scrollsX = (el) => { for (let e = el.parentElement; e && e !== document.body; e = e.parentElement) {
      const o = getComputedStyle(e).overflowX; if (o === 'auto' || o === 'scroll') return true; } return false; };
  const out = {texts: [], taps: [], overflow: [], images: [], tiny: [], words_first_screen: 0,
               page_width: document.documentElement.scrollWidth, view_width: vw, title: document.title};
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const firstScreen = []; let n;
  while ((n = w.nextNode())) {
    const t = n.textContent.replace(/\s+/g, ' ').trim(); const el = n.parentElement;
    if (!t || !el || SKIP.has(el.tagName)) continue;
    const o = opac(el); if (o < 0.05) continue;
    if (el.closest(':disabled,[aria-disabled="true"]')) continue;  // WCAG: disabled controls are exempt
    const r = document.createRange(); r.selectNodeContents(n);
    const rects = [...r.getClientRects()].filter(q => q.width > 1 && q.height > 1 && q.right > 0 && q.bottom > -sy);
    if (!rects.length) continue;
    const cs = getComputedStyle(el); const svg = el instanceof SVGElement;
    const c = color(svg ? cs.fill : (cs.webkitTextFillColor && cs.webkitTextFillColor !== cs.color ? cs.webkitTextFillColor : cs.color));
    const size = parseFloat(cs.fontSize) * (svg && el.getScreenCTM ? Math.abs(el.getScreenCTM().a || 1) : 1);
    const item = {text: t.slice(0, 80), sel: path(el), color: c, opacity: o, size, weight: parseInt(cs.fontWeight) || 400,
      rects: rects.slice(0, 6).map(q => [q.left + sx, q.top + sy, q.width, q.height])};
    out.texts.push(item);
    if (size < cfg.min_font_px && rects[0].height > 2) out.tiny.push({text: t.slice(0, 60), sel: item.sel, size: Math.round(size * 10) / 10});
    const seen = rects.filter(q => q.top < vh && q.bottom > 0).length;  // a paragraph half on screen counts half its words
    if (seen) { out.words_first_screen += Math.round(t.split(' ').length * seen / rects.length); firstScreen.push(t); }
    for (const q of rects) if ((q.right > vw + 1 || q.left < -1) && !scrollsX(el))
      { out.overflow.push({kind: 'off-screen', text: t.slice(0, 60), sel: item.sel}); break; }
  }
  for (const el of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(el); if (!el.firstChild || cs.display === 'none') continue;
    const hasText = el !== document.body && (el.textContent || '').trim();  // text in a child span can be clipped too
    if (!hasText) continue;
    const cut = (el.scrollWidth > el.clientWidth + 1 && ['hidden', 'clip'].includes(cs.overflowX) && el.clientWidth > 0)
             || (el.scrollHeight > el.clientHeight + 2 && ['hidden', 'clip'].includes(cs.overflowY) && el.clientHeight > 0);
    if (cut && opac(el) > 0.05) out.overflow.push({kind: 'cut off', text: label(el), sel: path(el)});
  }
  const SEL = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[role=button],[role=link],[role=tab],' +
              '[role=checkbox],[onclick],[tabindex]:not([tabindex="-1"])';
  const cands = new Set(document.querySelectorAll(SEL));
  for (const el of document.querySelectorAll('body *')) {
    if (getComputedStyle(el).cursor === 'pointer' && !(el.parentElement && getComputedStyle(el.parentElement).cursor === 'pointer')) cands.add(el);
  }
  for (const el of cands) {
    let inner = false;
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) if (cands.has(p)) { inner = true; break; }
    if (inner) continue;
    let b = el.getBoundingClientRect();
    const kids = el.querySelectorAll ? [...el.querySelectorAll('img,svg,picture,video,canvas')] : [];
    if (kids.length && !(el.textContent || '').trim() && kids.every(k => k.tagName === 'IMG' && k.getAttribute('alt') === '')) continue;  // invisible spacer
    for (const k of kids) { const q = k.getBoundingClientRect(); if (q.width && q.height) {
      const l = Math.min(b.left, q.left), t = Math.min(b.top, q.top), r = Math.max(b.right, q.right), bo = Math.max(b.bottom, q.bottom);
      b = {left: l, top: t, right: r, bottom: bo, width: r - l, height: bo - t}; } }
    if (b.width < 0.5 && b.height < 0.5) continue;
    if (opac(el) < 0.05) continue;
    const cs = getComputedStyle(el);
    if (el.tagName === 'A' && cs.display === 'inline') {  // a link inside a sentence is exempt (WCAG 2.5.8)
      let p = el.parentElement; while (p && getComputedStyle(p).display === 'inline') p = p.parentElement;
      if (p && (p.textContent || '').trim().length > (el.textContent || '').trim().length + 10) continue;
    }
    out.taps.push({text: label(el) || el.tagName.toLowerCase(), sel: path(el), w: Math.round(b.width * 10) / 10, h: Math.round(b.height * 10) / 10});
  }
  for (const el of document.querySelectorAll('img,canvas,svg image,video,object[type^="image"]')) {
    const b = el.getBoundingClientRect();
    // a picture that didn't load shrinks to its alt text, so it's kept whatever its size
    const broken = el.tagName === 'IMG' && !!(el.currentSrc || el.src) && !(el.complete && el.naturalWidth);
    // facts only: picture_counts() in Python decides which pictures are checked
    out.images.push({opacity: opac(el), drawn: el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden',
                     url: (el.currentSrc || el.src || '').toString(), natural: el.naturalWidth || 0,
                     src: (el.currentSrc || el.src || el.getAttribute('href') || el.tagName.toLowerCase()).toString().split('?')[0],
                     alt: el.getAttribute('alt') || '', broken, rect: [b.left + sx, b.top + sy, b.width, b.height]});
  }
  out.first_screen_text = firstScreen.join(' ').slice(0, 3000);
  out.headings = [...document.querySelectorAll('h1,h2,h3')].map(h => h.textContent.replace(/\s+/g, ' ').trim()).filter(Boolean).slice(0, 30);
  out.all_text = (document.body.innerText || '').replace(/\n{3,}/g, '\n\n').slice(0, 12000);
  return out;
}
"""

HIDE_TEXT_CSS = """*{-webkit-text-fill-color:transparent!important;caret-color:transparent!important;
text-decoration-color:transparent!important}svg text,svg tspan{fill:transparent!important;stroke:transparent!important}"""

# ---------------------------------------------------------------------------------------------- pixel checks


def text_contrast(px, size, item):
    """Worst-case contrast of one text run against the pixels really behind it (text hidden, shadows kept)."""
    if not item["color"] or item["color"][3] == 0:
        return None
    fg, alpha = item["color"][:3], item["color"][3] * item["opacity"]
    samples = []
    for x, y, w, h in item["rects"]:
        x0, y0 = max(0, int(x * SCALE)), max(0, int(y * SCALE))
        x1, y1 = min(size[0], int((x + w) * SCALE)), min(size[1], int((y + h) * SCALE))
        if x1 <= x0 or y1 <= y0:
            continue
        step = max(1, int(((x1 - x0) * (y1 - y0) / 600) ** 0.5))
        for yy in range(y0, y1, step):
            for xx in range(x0, x1, step):
                samples.append(px[xx, yy])
    if not samples:
        return None
    ratios = [ratio(lum(blend(fg, alpha, p)), lum(p)) for p in samples]
    return pct(ratios, 0.10)


def ocr_words(img):
    """Words tesseract can find in a picture: (text, conf, x, y, w, h) in the picture's own pixels."""
    k = 2 if img.width * img.height < 1_500_000 else 1  # small pictures get upscaled so OCR can see small text
    up = img.convert("L").resize((img.width * k, img.height * k), Image.LANCZOS)
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "i.png"
        up.save(p)
        try:
            done = subprocess.run(["tesseract", str(p), "-", "--psm", "11", "tsv"], capture_output=True, text=True,
                                  timeout=45, env={**os.environ, "OMP_THREAD_LIMIT": "1"})
        except subprocess.TimeoutExpired:
            print("    (OCR gave up on a very busy picture after 45 s)", flush=True)
            return None
    if done.returncode:
        print(f"    (OCR failed: {done.stderr.strip()[:120]})", flush=True)
        return None
    out = done.stdout
    words = []
    for r in csv.DictReader(io.StringIO(out), delimiter="\t", quoting=csv.QUOTE_NONE):
        if r.get("level") != "5" or not (r.get("text") or "").strip():
            continue
        words.append((r["text"].strip(), float(r["conf"]), *(int(r[c]) // k for c in ("left", "top", "width", "height")),
                      (r["block_num"], r["par_num"], r["line_num"])))
    # a word like "runs" has no tall letters: judge its size by the tallest word on its line
    tallest = {}
    for wd in words:
        tallest[wd[6]] = max(tallest.get(wd[6], 0), wd[5])
    return [(*wd[:6], tallest[wd[6]]) for wd in words]


def image_text(crop, css_per_px=1 / SCALE):
    """Text painted into a picture: how faint it gets against what's under it, and how small it is (CSS px)."""
    if crop.width > 1800:  # big pictures: OCR at 1800 px wide is plenty, and keeps the run fast
        f = 1800 / crop.width
        crop = crop.resize((1800, max(1, int(crop.height * f))), Image.LANCZOS)
        css_per_px /= f
    gray = crop.convert("L")
    faint, tiny = [], []
    words = ocr_words(crop)
    if words is None:
        return None
    started = time.time()  # the budget starts once OCR has answered
    for text, conf, x, y, w, h, line_h in words:
        if time.time() - started > 20:  # a picture full of noise never stalls the gate, but it isn't called clean
            return None
        alnum = sum(c.isalnum() for c in text)
        css_h = line_h * css_per_px
        if alnum >= 2 and conf >= 70 and css_h >= 2.5:
            k = max(3, int(h * 0.7)) | 1
            m = k
            box = (max(0, x - m), max(0, y - m), min(gray.width, x + w + m), min(gray.height, y + h + m))
            win = gray.crop(box)
            bgw = win.filter(ImageFilter.MedianFilter(k))
            ox, oy = box[0], box[1]
            wp, bp = win.load(), bgw.load()
            px = [(LUM[wp[i - ox, j - oy]], LUM[bp[i - ox, j - oy]])
                  for i in range(x, min(x + w, gray.width)) for j in range(y, min(y + h, gray.height))]
            if not px:
                continue
            d = sorted(px, key=lambda p: abs(p[0] - p[1]))
            top = d[int(len(d) * 0.9):]
            t_l = sum(p[0] for p in top) / len(top)
            worst = pct([ratio(t_l, p[1]) for p in px], 0.05)
            if worst < IMAGE_TEXT_RATIO:
                faint.append((text, round(worst, 1)))
        if alnum >= 3 and conf >= 75 and 2.5 <= css_h < CFG["min_image_text_px"]:
            tiny.append((text, round(css_h, 1)))
    return faint, tiny

# ---------------------------------------------------------------------------------------------- run

CFG = dict(DEFAULTS)


def load_config(path):
    cfg = dict(DEFAULTS)
    if path and Path(path).exists():
        cfg.update(json.loads(Path(path).read_text(encoding="utf-8")))
    return cfg


def ignored(cfg, page, f):
    for rule in cfg.get("ignore", []):
        # "match" can name what the summary's "what" column shows (the example text), not only the element path
        if rule.get("page", page) == page and rule.get("check", f["check"]) == f["check"] \
                and rule.get("match", "") in " ".join((f.get("target", ""), f.get("example", ""), f.get("detail", ""))):
            return rule.get("why", "ignored in ship-gate.json")
    return None


AVATARS = "avatars.githubusercontent.com"


def picture_counts(im):
    """Whether a picture on the page gets checked. Faded-out or undrawn ones never do. A picture that didn't load
    always does, whatever its size: it shrinks to its alt text, and with an empty alt and no size it is 0 px wide.
    Contributors' GitHub profile photos never do: they hold no text of ours and change whenever their owner likes."""
    if im.get("opacity", 1) < 0.05 or not im.get("drawn", True):
        return False
    if any(urllib.parse.urlparse(im.get(k) or "").hostname == AVATARS for k in ("src", "url")):  # people's profile photos: GitHub serves them live
        return False  # and anyone can change theirs, so a contributor's photo would wobble a README's result run to run
    return bool(im.get("broken")) or im["rect"][2] >= 80 and im["rect"][3] >= 24


def page_pictures(images, limit=20):
    """The pictures a reader of the page text is told about: only ones that get checked, so 20 hidden icons can't
    push the real diagram off the list."""
    return [{"src": i["src"], "alt": i["alt"]} for i in images if picture_counts(i)][:limit]


def look(page, url, vp, cfg):
    """Open one page at one size; return findings, the page's text and two screenshots."""
    w, h = VIEWPORTS[vp]
    ctx = page.context
    page.set_viewport_size({"width": w, "height": h})
    try:
        page.goto(url, wait_until="networkidle", timeout=15000)
    except Exception:
        page.goto(url, wait_until="load", timeout=45000)
    page.wait_for_timeout(1500)
    # lazy pictures below the first screen would be empty in the full-page shot (and look broken): load them all now
    page.evaluate("""() => Promise.race([new Promise(r => setTimeout(r, 10000)), Promise.all([...document.images].map(i => {
        if (i.loading === 'lazy') i.loading = 'eager';
        return i.complete ? null : new Promise(r => { i.addEventListener('load', r); i.addEventListener('error', r); });
    }))])""")
    t0 = time.time()
    data = page.evaluate(COLLECT_JS, cfg)
    print(f"  {vp}: read the page in {time.time() - t0:.1f}s ({len(data['texts'])} text runs)", flush=True)
    shot = page.screenshot(full_page=True, animations="disabled")
    style = page.add_style_tag(content=HIDE_TEXT_CSS)
    page.wait_for_timeout(100)
    bare = page.screenshot(full_page=True, animations="disabled")
    style.evaluate("e => e.remove()")
    img = Image.open(io.BytesIO(shot)).convert("RGB")
    bg = Image.open(io.BytesIO(bare)).convert("RGB")
    bgpx = bg.load()
    del ctx
    findings = []
    groups = {}

    def add(check, target, detail, sel="", example=""):
        """One finding per kind of thing (same check, same element path), so a list of 500 rows is one line."""
        k = (check, sel or target)
        if k in groups:
            groups[k]["count"] += 1
            return
        groups[k] = {"check": check, "viewport": vp, "target": sel or target, "detail": detail, "sel": sel,
                     "example": example or target, "count": 1}
        findings.append(groups[k])

    styles = {}
    for t in data["texts"]:
        styles.setdefault((t["sel"], str(t["color"]), round(t["opacity"], 2), t["size"], t["weight"]), []).append(t)
    for (sel, *_), items in styles.items():
        # every run gets its own background check (a long list is sampled evenly, MAX_RUNS of them), and the count is
        # how many runs fail, so a pull request that makes one more of them unreadable shows up as new
        pick = items if len(items) <= MAX_RUNS else [items[i * len(items) // MAX_RUNS] for i in range(MAX_RUNS)]
        need = needed_ratio(items[0]["size"], items[0]["weight"])
        failing = [(r, t) for t in pick if (r := text_contrast(bgpx, bg.size, t)) is not None and r < need]
        if failing:
            r, t = min(failing, key=lambda x: x[0])
            # several style groups can share one selector: add their failing runs up and keep the worst one
            k = ("contrast", sel or t["text"][:50])
            prev = groups.get(k)
            if prev is None:
                add("contrast", t["text"][:50], f"contrast {r:.1f}:1, needs {need}:1", sel, t["text"][:50])
                groups[k]["count"] = len(failing)
                groups[k]["score"] = round(r, 2)  # lower is worse; a drop counts as new (see diff)
            else:
                prev["count"] += len(failing)
                if r < prev.get("score", 99):
                    prev.update(detail=f"contrast {r:.1f}:1, needs {need}:1", example=t["text"][:50], score=round(r, 2))
    min_tap = cfg["min_tap"][vp]
    for t in data["taps"]:
        if t["w"] < min_tap or t["h"] < min_tap:
            add("tap", t["text"][:50], f'{t["w"]:g} x {t["h"]:g} px, needs {min_tap} x {min_tap}', t["sel"], t["text"][:50])
    if data["page_width"] > data["view_width"] + 1:
        add("overflow", "whole page", f'page is {data["page_width"]} px wide on a {data["view_width"]} px screen: it scrolls sideways')
    for o in data["overflow"]:
        add("overflow", o["text"][:50], "text runs off the screen" if o["kind"] == "off-screen" else "text is cut off",
            o["sel"] + (" (off-screen)" if o["kind"] == "off-screen" else ""), o["text"][:50])
    if vp == "phone" and data["words_first_screen"] > cfg["crowd_words"]:
        add("crowded", "first phone screen", f'{data["words_first_screen"]} words on the first screen, max {cfg["crowd_words"]}')
    for t in data["tiny"]:
        add("tiny", t["text"][:50], f'{t["size"]} px text, min {cfg["min_font_px"]}', t["sel"], t["text"][:50])
    for im in data["images"]:
        if not picture_counts(im):
            continue
        if im.get("broken"):  # an empty box has no text to read, so it would pass; a picture that didn't load fails
            add("unchecked", im.get("src") or "picture", "picture didn't load", im.get("src") or "picture")
            continue
        x, y, iw, ih = (v * SCALE for v in im["rect"])
        box = (int(max(0, x)), int(max(0, y)), int(min(img.width, x + iw)), int(min(img.height, y + ih)))
        if box[2] - box[0] < 40 or box[3] - box[1] < 20:
            continue
        crop = img.crop(box)
        work, css_per_px = crop, 1 / SCALE
        if im.get("url") and im.get("natural", 0) > crop.width:  # the picture's own pixels give OCR its best chance
            try:
                if im["url"].startswith("file:"):  # README pictures come from the checkout
                    from urllib.request import url2pathname
                    body = Path(url2pathname(urllib.parse.urlparse(im["url"]).path)).read_bytes()
                else:
                    resp = page.request.get(im["url"], timeout=30000)
                    body = resp.body() if resp.ok else None
                if body:
                    nat = Image.open(io.BytesIO(body)).convert("RGB")
                    work, css_per_px = nat, im["rect"][2] / nat.width
            except Exception:
                pass
        t0 = time.time()
        res = image_text(work, css_per_px)
        print(f"    picture {im['src'].rsplit('/', 1)[-1]}: {time.time() - t0:.1f}s", flush=True)
        name = im["src"].rsplit("/", 1)[-1] or im["src"]
        if res is None:
            add("unchecked", f"text in picture {name}", "too busy to read in time, so nobody knows if its text is readable")
            continue
        faint, tiny = res
        if faint:
            add("contrast", f"text in picture {name}", "hard to read against what's behind it: " +
                ", ".join(f'"{t}" {r}:1' for t, r in faint[:6]))
        if tiny:
            add("tiny", f"text in picture {name}", "too small to read: " + ", ".join(f'"{t}" {s} px' for t, s in tiny[:6]))
    return findings, data, img


def cmd_run(args):
    global CFG
    root = Path(args.root).resolve()
    cfg = CFG = load_config(args.config or root / ".github" / "ship-gate.json")
    out = Path(args.out)
    (out / "shots").mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="gate-"))
    httpd = serve(root)
    port = httpd.server_address[1]
    from playwright.sync_api import sync_playwright
    results = {"pages": {}, "sha": args.sha, "repo": args.repo}
    with sync_playwright() as p:
        exe = os.environ.get("SHIP_GATE_CHROMIUM")
        browser = p.chromium.launch(**({"executable_path": exe} if exe else {}))
        ctx = browser.new_context(device_scale_factor=SCALE, reduced_motion="reduce")
        page = ctx.new_page()
        for spec in cfg["pages"]:
            name = spec["name"]
            entry = results["pages"][name] = {"findings": [], "text": {}, "skipped": None}
            try:
                if "html" in spec:
                    if not (root / spec["html"]).exists():
                        entry["skipped"] = "file not in this version"
                        continue
                    rel = spec["html"]
                    url = f"http://127.0.0.1:{port}/" + rel.removesuffix("index.html")
                elif "markdown" in spec:
                    if not (root / spec["markdown"]).exists():
                        entry["skipped"] = "file not in this version"
                        continue
                    html = render_markdown(root / spec["markdown"], args.repo, args.sha or "HEAD", spec["markdown"], root)
                    f = work / f"{name}.html"
                    f.write_text(html, encoding="utf-8")
                    url = f.as_uri()
                elif "image" in spec:
                    src = root / spec["image"]
                    if not src.exists():
                        entry["skipped"] = "picture not made in this version"
                        continue
                    shutil.copy(src, work / src.name)
                    f = work / f"{name}.html"
                    f.write_text(image_page(src.name, spec.get("width", {})), encoding="utf-8")
                    url = f.as_uri()
                else:
                    continue
                entry["fingerprint"] = fingerprint(root, spec.get("html") or spec.get("markdown") or spec["image"])
                for vp in VIEWPORTS:
                    found, data, img = look(page, url, vp, cfg)
                    for fnd in found:
                        why = ignored(cfg, name, fnd)
                        if why:
                            fnd["ignored"] = why
                    entry["findings"] += found
                    entry["text"][vp] = {k: data[k] for k in ("title", "headings", "first_screen_text", "all_text")}
                    entry["text"][vp]["images"] = page_pictures(data["images"])
                    img.save(out / "shots" / f"{name}-{vp}-full.png", compress_level=1)
                    first = img.crop((0, 0, img.width, min(img.height, VIEWPORTS[vp][1] * SCALE)))
                    first.convert("RGB").save(out / "shots" / f"{name}-{vp}.jpg", quality=80)
            except Exception as e:  # one broken page never hides the others, but it fails the gate (see diff)
                entry["error"] = f"could not check it: {type(e).__name__}: {str(e)[:200]}"
        browser.close()
    httpd.shutdown()
    (out / "findings.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    n = sum(len([f for f in e["findings"] if not f.get("ignored")]) for e in results["pages"].values())
    print(f"ship gate: {len(results['pages'])} page(s), {n} problem(s)")
    return 0



def fingerprint(root, rel):
    """A hash of a page's file and the local files it points at (pictures, CSS, scripts). Two runs with the same
    fingerprint show the same page, so the diff can tell a page this pull request didn't touch from one it did:
    live pages (badges, timers, a playground that types) differ a little run to run, and that's not the PR's doing."""
    h = hashlib.sha256()
    src = root / rel
    seen = {src}
    todo = [src]
    while todo:
        f = todo.pop(0)
        if not f.is_file():
            continue
        data = f.read_bytes()
        h.update(str(f.relative_to(root)).encode() + b"\0" + data)
        if f.suffix.lower() not in (".html", ".htm", ".md", ".css", ".svg") or f != src and f.suffix.lower() != ".css":
            continue
        text = data.decode("utf-8", "replace")
        refs = [next((r for r in m if r), "") for m in re.findall(
            r'(?:src|href)\s*=\s*["\']([^"\'#?]+)|\]\(([^)\s#?]+)|url\(["\']?([^)"\'#?]+)', text)]
        refs += re.findall(r'@import\s+["\']([^"\'#?]+)', text)  # @import "palette.css"; (url() is caught above)
        for sset in re.findall(r'srcset\s*=\s*["\']([^"\']+)', text):  # "a.jpg 1x, b.jpg 2x": every candidate counts
            refs += [c.strip().split()[0].split("#")[0].split("?")[0] for c in sset.split(",") if c.strip()]
        for ref in refs:
            raw = re.match(r"https://raw\.githubusercontent\.com/[^/]+/[^/]+/[^/]+/(.+)", ref)
            if raw:  # the README's own pictures are shown from the tree under test (same_commit_urls), so hash them
                ref = "/" + raw.group(1)
            if not ref or re.match(r"^[a-z][a-z0-9+.-]*:|^//", ref, re.I):
                continue
            ref = urllib.parse.unquote(ref)  # my%20caption.png is the file "my caption.png"
            t = (root / ref.lstrip("/")) if ref.startswith("/") else (f.parent / ref)
            try:
                t = t.resolve()
                t.relative_to(root.resolve())
            except (ValueError, OSError):
                continue
            if t.is_dir():
                t = t / "index.html"
            if t not in seen:
                seen.add(t)
                todo.append(t)
    return h.hexdigest()[:16]


def key(page, f):
    return f'{page}|{f["viewport"]}|{f["check"]}|{f["target"]}'


def cmd_diff(args):
    head = json.loads((Path(args.head) / "findings.json").read_text(encoding="utf-8"))
    base_counts, base_prints, base_scores = {}, {}, {}
    bp = Path(args.base) / "findings.json" if args.base else None
    if bp and bp.exists():
        base = json.loads(bp.read_text(encoding="utf-8"))
        base_counts = {key(p, f): f.get("count", 1) for p, e in base["pages"].items() for f in e["findings"]}
        base_scores = {key(p, f): f["score"] for p, e in base["pages"].items() for f in e["findings"] if "score" in f}
        base_prints = {p: e.get("fingerprint") for p, e in base["pages"].items()}
    base_pages = base["pages"] if base_counts or base_prints else {}
    # a base page that couldn't be checked gives nothing to compare with: its problems count as older, and we say so
    base_broken = [p for p, e in base_pages.items() if e.get("error")]
    new, old, skipped, errors = [], [], [], []
    for p, e in head["pages"].items():
        if e.get("skipped"):
            was = base_pages.get(p)
            if was and not was.get("skipped"):  # the base had this page and the pull request took it away
                errors.append((p, f"it's listed in .github/ship-gate.json but this pull request removed it ({e['skipped']})"))
            else:
                skipped.append((p, e["skipped"]))
        if e.get("error"):
            errors.append((p, e["error"]))
        for f in e["findings"]:
            if f.get("ignored"):
                continue
            if f["check"] == "unchecked":  # an unfinished check is never "old": nobody knows what it would find
                errors.append((p, f'{f["target"]} ({f["viewport"]}): {f["detail"]}'))
                continue
            k = key(p, f)
            # the same kind of problem as before is old, unless the pull request adds more of it; a page whose files
            # this pull request didn't change can't have new problems (live content just wobbles run to run)
            same_page = bool(e.get("fingerprint")) and base_prints.get(p) == e.get("fingerprint") or p in base_broken
            worse = "score" in f and k in base_scores and f["score"] < base_scores[k] - 0.2  # same text, fainter now
            (old if same_page or k in base_counts and f.get("count", 1) <= base_counts[k] and not worse else new).append((p, f))
    shots = args.shots_url.rstrip("/") + "/" if args.shots_url else ""
    L = ["## Ship gate", ""]
    if errors:
        L.append(f"**{len(errors)} page(s) could not be checked**, so the gate can't say they're fine: "
                 + "; ".join(f"{p}: {why}" for p, why in errors))
        L.append("")
    if base_broken:
        L += [f"The base branch's copy of {', '.join(base_broken)} couldn't be checked, so its problems are listed as older.", ""]
    L.append(f"**{len(new)} new problem(s)** this pull request adds." if new else "**No new problems.** Nothing this pull request adds failed a check.")
    if old:
        L.append(f"{len(old)} older problem(s) were already on the base branch (listed below, not blocking).")
    L.append("")
    names = [p for p, e in head["pages"].items() if not e.get("skipped")]
    if shots and names:
        L += ["| page | phone (390 px) | PC (1280 px) |", "|---|---|---|"]
        for p in names:
            L.append(f'| {p} | <img src="{shots}{p}-phone.jpg" width="195"> | <img src="{shots}{p}-desktop.jpg" width="420"> |')
        L.append("")
    elif names:
        L += ["Screenshots are in this run's `ship-gate` artifact.", ""]
    plain = {"contrast": "hard to read", "tap": "too small to tap", "overflow": "runs off or gets cut off",
             "crowded": "crowded", "tiny": "text too small", "unchecked": "couldn't check"}
    for title, rows in (("New (fix before merge)", new), ("Already on the base branch", old)):
        if rows:
            L += [f"### {title}", "", "| page | size | problem | what | details |", "|---|---|---|---|---|"]
            for p, f in rows[:80]:
                cell = lambda s: str(s).replace("|", "\\|").replace("\n", " ")
                what = f.get("example") or f["target"]
                if f.get("count", 1) > 1:
                    what += f' (and {f["count"] - 1} more like it)'
                L.append(f'| {p} | {f["viewport"]} | {plain[f["check"]]} | {cell(what)} | {cell(f["detail"])} |')
            if len(rows) > 80:
                L.append(f"| … | | | {len(rows) - 80} more in findings.json | |")
            L.append("")
    for p, why in skipped:
        L.append(f"- {p}: skipped ({why})")
    L += ["", ("<sub>Checks: contrast (WCAG AA, also text inside pictures via OCR), tap size, sideways scroll and cut-off "
               "text, words on the first phone screen, tiny text. Settings and exceptions: `.github/ship-gate.json`.</sub>")]
    Path(args.head, "summary.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    Path(args.head, "new.json").write_text(json.dumps([{"page": p, **f} for p, f in new], indent=1), encoding="utf-8")
    print("\n".join(L))
    return 1 if new or errors else 0

# ---------------------------------------------------------------------------------------------- selftest


def cmd_selftest(args):
    """The gate must catch each kind of problem on a bad page, and pass a clean one."""
    fx = HERE / "fixtures"
    out = Path(tempfile.mkdtemp(prefix="gate-self-"))
    cfg = {"pages": [{"name": "bad", "html": "bad.html"}, {"name": "good", "html": "good.html"}]}
    (out / "cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
    ns = argparse.Namespace(root=str(fx), out=str(out / "o"), config=str(out / "cfg.json"), repo="x/y", sha="HEAD")
    cmd_run(ns)
    res = json.loads((out / "o" / "findings.json").read_text(encoding="utf-8"))["pages"]
    bad = res["bad"]["findings"]
    good = res["good"]["findings"]
    want = {
        "faint grey text": lambda f: f["check"] == "contrast" and f["example"].startswith("Faint"),
        "small button": lambda f: f["check"] == "tap" and f["example"] == "x",
        "thin clickable line": lambda f: f["check"] == "tap" and "mark" in f["sel"],
        "page scrolls sideways": lambda f: f["check"] == "overflow" and f["target"] == "whole page",
        "cut-off text": lambda f: f["check"] == "overflow" and f["detail"] == "text is cut off",
        "crowded phone screen": lambda f: f["check"] == "crowded",
        "tiny text": lambda f: f["check"] == "tiny" and f["example"].startswith("Fine print"),
        "two faint styles on one element add up": lambda f: f["check"] == "contrast" and "pale" in f["sel"] and f["count"] == 2
            and f["example"].startswith("Paler"),
        "a picture that didn't load": lambda f: f["check"] == "unchecked" and "missing-picture" in f["target"],
        "a picture that didn't load, with no alt and no size": lambda f: f["check"] == "unchecked" and "gone-quiet" in f["target"],
        "art caption hard to read (12-09 catch)": lambda f: f["check"] == "contrast" and "caption_old.jpg" in f["target"],
    }
    ok = True
    for name, test in want.items():
        hit = any(test(f) for f in bad)
        print(f"{'ok  ' if hit else 'MISS'} bad page: {name}")
        ok &= hit
    print(f"{'ok  ' if not good else 'FAIL'} good page: {len(good)} problem(s)")
    for f in good:
        print("     ", f)
    ok &= not good and not any(res[n].get("error") or res[n].get("skipped") for n in ("bad", "good"))
    u = same_commit_urls('<img src="https://raw.githubusercontent.com/o/r/main/a.png"><img src="https://x.org/main/b.png">', "o/r", "o/r/abc/")
    hit = "o/r/abc/a.png" in u and "x.org/main/b.png" in u
    print(f"{'ok  ' if hit else 'MISS'} README pictures from main are shown from the tree under test")
    ok &= hit
    fork = same_commit_urls('<img src="https://raw.githubusercontent.com/up/r/main/a.svg">', "fan/r", "fan/r/abc/", "up/r")
    base_ok = markdown_base("file:///t/", "README.md") == "file:///t/" \
        and markdown_base("file:///t/", "docs/i18n/README.es.md") == "file:///t/docs/i18n/"
    hit = "fan/r/abc/a.svg" in fork and base_ok
    print(f"{'ok  ' if hit else 'MISS'} fork PRs show their own pictures, and README links resolve from the README's folder")
    ok &= hit
    d = Path(tempfile.mkdtemp(prefix="gate-diff-"))
    f = {"check": "tiny", "viewport": "phone", "target": "p.fine", "detail": "", "count": 1}
    for name, count in (("base", 1), ("head", 2)):
        (d / name).mkdir()
        (d / name / "findings.json").write_text(json.dumps({"pages": {"p": {"findings": [{**f, "count": count}]}}}), encoding="utf-8")
    more = cmd_diff(argparse.Namespace(head=str(d / "head"), base=str(d / "base"), shots_url="")) == 1
    print(f"{'ok  ' if more else 'MISS'} one more of an old problem counts as new")
    for name, count in (("base", 1), ("head", 2)):
        (d / name / "findings.json").write_text(json.dumps({"pages": {"p": {"fingerprint": "same", "findings": [{**f, "count": count}]}}}), encoding="utf-8")
    calm = cmd_diff(argparse.Namespace(head=str(d / "head"), base=str(d / "base"), shots_url="")) == 0
    for name, score in (("base", 4.0), ("head", 2.0)):
        (d / name / "findings.json").write_text(json.dumps({"pages": {"p": {"findings": [{**f, "check": "contrast", "score": score}]}}}), encoding="utf-8")
    fainter = cmd_diff(argparse.Namespace(head=str(d / "head"), base=str(d / "base"), shots_url="")) == 1
    print(f"{'ok  ' if fainter else 'MISS'} the same text getting fainter counts as new")
    ok &= fainter
    (d / "head" / "findings.json").write_text(json.dumps({"pages": {"p": {"findings": [], "error": "could not check it: boom"}}}), encoding="utf-8")
    broke = cmd_diff(argparse.Namespace(head=str(d / "head"), base=str(d / "base"), shots_url="")) == 1 \
        and "could not be checked" in (d / "head" / "summary.md").read_text(encoding="utf-8")
    real_look = globals()["look"]
    globals()["look"] = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        cmd_run(argparse.Namespace(root=str(fx), out=str(d / "err"), config=str(out / "cfg.json"), repo="x/y", sha="HEAD"))
    finally:
        globals()["look"] = real_look
    broke &= "boom" in json.loads((d / "err" / "findings.json").read_text(encoding="utf-8"))["pages"]["good"].get("error", "")
    for name in ("base", "head"):
        (d / name / "findings.json").write_text(json.dumps({"pages": {"p": {"fingerprint": "same", "findings": [
            {**f, "check": "unchecked", "target": "text in picture a.png"}] if name == "head" else []}}}), encoding="utf-8")
    broke &= cmd_diff(argparse.Namespace(head=str(d / "head"), base=str(d / "base"), shots_url="")) == 1
    print(f"{'ok  ' if broke else 'MISS'} a page or picture that can't be checked fails the gate")
    ok &= broke
    print(f"{'ok  ' if calm else 'FAIL'} a page the pull request didn't change has no new problems")
    ok &= calm
    fx = Path(__file__).parent / "fixtures"
    touched = Path(tempfile.mkdtemp(prefix="gate-fp-"))
    shutil.copytree(fx, touched, dirs_exist_ok=True)
    before = fingerprint(touched, "bad.html")
    (touched / "caption_old.jpg").write_bytes(b"changed")
    moved = before != fingerprint(touched, "bad.html") and fingerprint(fx, "bad.html") == fingerprint(fx, "bad.html")
    (touched / "my caption.png").write_bytes(b"one")
    (touched / "readme.md").write_text("![a](https://raw.githubusercontent.com/o/r/main/caption_clean.png) ![b](my%20caption.png)", encoding="utf-8")
    before = fingerprint(touched, "readme.md")
    (touched / "caption_clean.png").write_bytes(b"changed")
    moved &= before != fingerprint(touched, "readme.md")
    before = fingerprint(touched, "readme.md")
    (touched / "my caption.png").write_bytes(b"two")
    moved &= before != fingerprint(touched, "readme.md")
    (touched / "big.jpg").write_bytes(b"one")
    (touched / "pic.html").write_text('<img srcset="small.jpg 1x, big.jpg 2x">', encoding="utf-8")
    before = fingerprint(touched, "pic.html")
    (touched / "big.jpg").write_bytes(b"two")
    moved &= before != fingerprint(touched, "pic.html")
    print(f"{'ok  ' if moved else 'MISS'} changing a picture a page shows counts as changing the page (srcset too)")
    (touched / "theme.css").write_text('@import "palette.css";', encoding="utf-8")
    (touched / "palette.css").write_text("p{color:#111}", encoding="utf-8")
    (touched / "css.html").write_text('<link rel="stylesheet" href="theme.css">', encoding="utf-8")
    before = fingerprint(touched, "css.html")
    (touched / "palette.css").write_text("p{color:#eee}", encoding="utf-8")
    moved &= before != fingerprint(touched, "css.html")
    print(f"{'ok  ' if moved else 'MISS'} a page's CSS @import counts as part of the page")
    ok &= moved
    # OCR that times out or fails must come back as "couldn't check", never as a clean picture
    real_run, honest = subprocess.run, True
    pic = Image.open(fx / "caption_old.jpg").convert("RGB")
    try:
        for fake in (lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("tesseract", 45)),
                     lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "boom")):
            subprocess.run = fake
            honest &= image_text(pic) is None
    finally:
        subprocess.run = real_run
    print(f"{'ok  ' if honest else 'MISS'} OCR that times out or fails means the picture isn't checked")
    ok &= honest
    ok &= more
    return 0 if ok else 1


def cmd_picture(args):
    """Check text painted into one picture file at the width people see it (no browser needed)."""
    global CFG
    CFG = load_config(None)
    bad = 0
    for spec in args.files:
        path, _, width = spec.partition("@")
        im = Image.open(path).convert("RGB")
        w = float(width) if width else im.width / SCALE
        res = image_text(im, w / im.width)
        name = Path(path).name
        if res is None:
            print(f"::warning title=ship gate::{name} at {w:g} px: too busy to read in time, so it isn't called clean")
            bad += 1
            continue
        faint, tiny = res
        if faint:
            print(f"::warning title=ship gate::{name} at {w:g} px: hard to read: " + ", ".join(f'"{t}" {r}:1' for t, r in faint))
        if tiny:
            print(f"::warning title=ship gate::{name} at {w:g} px: too small: " + ", ".join(f'"{t}" {h} px' for t, h in tiny))
        if not faint and not tiny:
            print(f"ok {name} at {w:g} px")
        bad += bool(faint or tiny)
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--root", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--config")
    r.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    r.add_argument("--sha", default="")
    d = sub.add_parser("diff")
    d.add_argument("head")
    d.add_argument("base", nargs="?")
    d.add_argument("--shots-url", default="")
    sub.add_parser("selftest")
    pic = sub.add_parser("picture", help="check text inside picture files: FILE@SHOWN_WIDTH_PX ...")
    pic.add_argument("files", nargs="+")
    args = ap.parse_args()
    return {"run": cmd_run, "diff": cmd_diff, "selftest": cmd_selftest, "picture": cmd_picture}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
