"""Findability check: does a stranger see the payoff on the README's first screen?

Opens the README the way GitHub renders it, in a desktop browser window, and checks that each payoff in
.github/findability.json (a piece of text or a picture) sits wholly inside the first screen of the README:
not below it, not off to a side, and for a picture, actually loaded. It saves what it saw to findability.png.
Plain Python + Playwright, no AI.

    python .github/findability.py                     # the README on github.com, default branch
    python .github/findability.py --ref <sha>         # the README at a commit (pull requests)
    python .github/findability.py --file page.html    # a saved page

Exit code: 0 every payoff is there, 1 a payoff is missing or off the first screen (measured),
2 it couldn't measure at all (a broken config, the page didn't load, or GitHub changed its layout).
"""
import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "findability.json"
SHOWN, MISSING, COULD_NOT_MEASURE = 0, 1, 2


def load_config(path=CONFIG):
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        raise ValueError("findability.json: the top level must be an object")
    width, height = cfg.get("screen", [1280, 800])
    payoffs = cfg["payoffs"]
    if (not isinstance(payoffs, list) or not payoffs
            or not all(isinstance(p, dict) and ("text" in p) != ("image" in p) for p in payoffs)):
        raise ValueError("findability.json: each payoff needs exactly one of text or image")
    return cfg["repo"], width, height, payoffs


def placement(what, box, top, width, height, loaded=True):
    """One line saying why a payoff isn't wholly on the README's first screen, or None if it is.

    box is the payoff's page box (x, y, width, height, as the browser gives it), top is where the README
    starts on the same scale, and loaded says whether a picture actually loaded (a broken picture keeps its box).
    """
    if not loaded:
        return f"~ the picture {what!r} is in the README but didn't load"
    if box is None or box["width"] == 0 or box["height"] == 0:
        return f"~ the payoff {what!r} is in the README but not shown"
    if box["x"] < 0 or box["x"] + box["width"] > width + 1:
        return f"~ the payoff {what!r} runs off the side of the {width}px screen"
    below = round(box["y"] + box["height"] - top - height)
    if below > 0:
        return f"~ the payoff {what!r} ends {below}px below the README's first screen ({height}px)"
    return None


def locate(readme, payoff):
    """The element on the page for one payoff, or None."""
    if "text" in payoff:
        hit = readme.get_by_text(payoff["text"], exact=False)
    else:
        name = payoff["image"]
        hit = readme.locator(f'img[src*="{name}"], img[data-canonical-src*="{name}"]')
    return hit.first if hit.count() else None


def check(page, width, height, payoffs):
    """(exit code, lines saying what is and isn't on the README's first screen)."""
    readme = page.locator("article.markdown-body").first
    if not readme.count():
        return COULD_NOT_MEASURE, ["~ couldn't measure: no README on the page (GitHub may have changed its layout)"]
    page.evaluate("(el) => el.scrollIntoView({block: 'start'})", readme.element_handle())
    page.wait_for_timeout(500)
    top = readme.bounding_box()["y"]
    problems = []
    for payoff in payoffs:
        what = payoff.get("text") or payoff.get("image")
        el = locate(readme, payoff)
        if el is None:
            problems.append(f"~ the payoff {what!r} isn't in the README at all")
            continue
        loaded = True
        shown = el.bounding_box()
        if "image" in payoff and shown and shown["width"] and shown["height"]:  # a hidden one can't be scrolled to
            el.scroll_into_view_if_needed()
            loaded = el.evaluate("(img) => img.decode().then(() => img.naturalWidth > 0, () => false)")
            page.evaluate("(el) => el.scrollIntoView({block: 'start'})", readme.element_handle())
            top = readme.bounding_box()["y"]
        problem = placement(what, el.bounding_box(), top, width, height, loaded)
        if problem:
            problems.append(problem)
    return (MISSING if problems else SHOWN), problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ref", help="check the README at this commit instead of the default branch")
    ap.add_argument("--file", help="check a saved HTML page instead of github.com")
    ap.add_argument("--config", default=str(CONFIG))
    ap.add_argument("--shot", default="findability.png")
    args = ap.parse_args(argv)
    try:
        repo, width, height, payoffs = load_config(args.config)
    except (OSError, ValueError, KeyError, TypeError) as e:  # nothing was measured, so it isn't a missing payoff
        print(f"~ couldn't measure: {args.config} isn't a usable config: {e}")
        return COULD_NOT_MEASURE
    if args.file:
        url = Path(args.file).resolve().as_uri()
    elif args.ref:
        url = f"https://github.com/{repo}/blob/{args.ref}/README.md"
    else:
        url = f"https://github.com/{repo}"
    from playwright.sync_api import Error, sync_playwright

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("FINDABILITY_CHROME") or None)
            page = browser.new_page(viewport={"width": width, "height": height})
            page.goto(url, wait_until="load", timeout=60_000)
            code, problems = check(page, width, height, payoffs)
            page.screenshot(path=args.shot)
            browser.close()
    except Error as e:
        code, problems = COULD_NOT_MEASURE, [f"~ couldn't measure: the browser failed on {url}: {str(e).splitlines()[0]}"]
    if code == SHOWN:
        print(f"ok: every payoff is on the README's first screen at {width}x{height} ({url})")
    else:
        print("\n".join(problems))
        if code == MISSING:
            print(f"What the first screen shows: {args.shot}")
    return code


if __name__ == "__main__":
    sys.exit(main())
