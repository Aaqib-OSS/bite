"""Offline checks for the Findability check (.github/findability.py): no browser, no network. Runs under pytest
or on its own (python3 tests/<this file>). The browser part only measures boxes; the judging is here."""
import importlib.util
import json
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("findability", ROOT / ".github" / "findability.py")
findability = importlib.util.module_from_spec(spec)
spec.loader.exec_module(findability)
place = findability.placement


def box(x, y, w, h):
    return {"x": x, "y": y, "width": w, "height": h}


def test_a_payoff_wholly_on_the_first_screen_passes():
    assert place("hero", box(260, 120, 760, 360), 20, 1280, 800) is None


def test_a_payoff_below_the_first_screen_fails_and_says_by_how_much():
    assert place("hero", box(260, 600, 760, 360), 20, 1280, 800) == \
        "~ the payoff 'hero' ends 140px below the README's first screen (800px)"


def test_a_payoff_off_the_side_fails_even_when_its_bottom_fits():
    assert "runs off the side" in place("hero", box(1400, 100, 300, 327), 0, 1280, 800)
    assert "runs off the side" in place("hero", box(-40, 100, 300, 327), 0, 1280, 800)


def test_a_picture_that_did_not_load_fails_even_with_a_box():
    assert place("hero.svg", box(260, 120, 760, 360), 20, 1280, 800, loaded=False) == \
        "~ the picture 'hero.svg' is in the README but didn't load"


def test_a_hidden_payoff_fails():
    assert "not shown" in place("hero", box(0, 0, 0, 0), 0, 1280, 800)
    assert "not shown" in place("hero", None, 0, 1280, 800)


def test_findability_refuses_a_payoff_that_is_both_or_neither():
    for bad in ([{"text": "a", "image": "b.svg"}], [{}], [], ["text"], {"text": "a"}):
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "f.json"
            cfg.write_text(json.dumps({"repo": "x/y", "payoffs": bad}), encoding="utf-8")
            try:
                findability.load_config(cfg)
            except ValueError:
                continue
            raise AssertionError(f"accepted {bad}")
    for root in ([], None, "x"):
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "f.json"
            cfg.write_text(json.dumps(root), encoding="utf-8")
            try:
                findability.load_config(cfg)
            except ValueError:
                continue
            raise AssertionError(f"accepted a config that is just {root!r}")


def test_every_payoff_is_in_the_readme_before_any_badge():
    _, width, height, payoffs = findability.load_config()
    assert (width, height) == (1280, 800)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    first_badge = readme.index("[![")
    for p in payoffs:
        what = p.get("text") or p["image"]
        assert what in readme, f"{what!r} isn't in README.md"
        assert readme.index(what) < first_badge, f"{what!r} comes after the first badge"


# ---- the browser side, with a stand-in page: what check() and main() do with the boxes they measure ----

class FakeEl:
    def __init__(self, box, text="", src="", loaded=True):
        self.box, self.text, self.src, self.loaded = box, text, src, loaded

    def bounding_box(self):
        return self.box

    def scroll_into_view_if_needed(self):
        pass

    def evaluate(self, js):
        return self.loaded

    def element_handle(self):
        return self


class FakeHits:
    def __init__(self, els):
        self.els = els
        self.first = els[0] if els else self  # like Playwright: .first of nothing still answers count() == 0

    def count(self):
        return len(self.els)


class FakeReadme(FakeEl):
    def __init__(self, top, children):
        super().__init__(box(0, top, 1280, 4000))
        self.children = children
        self.first = self

    def count(self):
        return 1

    def get_by_text(self, text, exact=False):
        return FakeHits([c for c in self.children if text in c.text])

    def locator(self, selector):
        name = selector.split('"')[1]
        return FakeHits([c for c in self.children if name in c.src])


class FakePage:
    def __init__(self, readme):
        self.readme = readme
        self.shots = []

    def locator(self, selector):
        assert selector == "article.markdown-body"
        return self.readme or FakeHits([])

    def evaluate(self, js, handle):
        pass

    def wait_for_timeout(self, ms):
        pass

    def goto(self, url, **kw):
        self.url = url

    def screenshot(self, path):
        self.shots.append(path)


def _page(*children, top=20):
    return FakePage(FakeReadme(top, list(children)))


def test_check_passes_when_every_payoff_is_on_the_first_screen():
    page = _page(FakeEl(box(8, 60, 600, 40), text="the tagline"), FakeEl(box(260, 120, 760, 360), src="hero.svg"))
    assert findability.check(page, 1280, 800, [{"text": "tagline"}, {"image": "hero.svg"}]) == (findability.SHOWN, [])


def test_check_reports_each_payoff_that_is_missing_low_wide_or_broken():
    page = _page(FakeEl(box(8, 900, 600, 40), text="low line"), FakeEl(box(1400, 100, 300, 300), src="wide.png"),
                 FakeEl(box(260, 120, 760, 360), src="broken.svg", loaded=False))
    payoffs = [{"text": "low line"}, {"image": "wide.png"}, {"image": "broken.svg"}, {"text": "never written"}]
    code, problems = findability.check(page, 1280, 800, payoffs)
    assert code == findability.MISSING
    assert [p.split("'")[1] for p in problems] == ["low line", "wide.png", "broken.svg", "never written"]
    assert "isn't in the README at all" in problems[3]


def test_check_cannot_measure_a_page_without_a_readme():
    code, problems = findability.check(FakePage(None), 1280, 800, [{"text": "x"}])
    assert code == findability.COULD_NOT_MEASURE and problems[0].startswith("~ couldn't measure")


def _fake_playwright(page, fail=None):
    """A stand-in playwright.sync_api module whose browser serves page (or raises fail on goto)."""
    import types

    class Error(Exception):
        pass

    class Browser:
        def new_page(self, viewport):
            assert viewport == {"width": 1280, "height": 800}
            if fail:
                def boom(url, **kw):
                    raise Error(fail)
                page.goto = boom
            return page

        def close(self):
            pass

    class PW:
        chromium = types.SimpleNamespace(launch=lambda executable_path=None: Browser())

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    mod = types.ModuleType("playwright.sync_api")
    mod.Error, mod.sync_playwright = Error, PW
    pkg = types.ModuleType("playwright")
    pkg.sync_api = mod
    return {"playwright": pkg, "playwright.sync_api": mod}


def _main(page, args, fail=None):
    import contextlib
    import io
    import sys
    saved = {k: sys.modules.get(k) for k in ("playwright", "playwright.sync_api")}
    sys.modules.update(_fake_playwright(page, fail))
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            code = findability.main(args)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return code, out.getvalue()


def test_main_says_ok_and_exits_0_when_the_payoffs_are_there():
    _, _, _, payoffs = findability.load_config()
    kids = [FakeEl(box(8, 40 + 30 * i, 600, 20), text=p.get("text", ""), src=p.get("image", "")) for i, p in
            enumerate(payoffs)]
    page = _page(*kids)
    code, out = _main(page, ["--ref", "abc123", "--shot", "s.png"])
    assert code == 0 and out.startswith("ok: every payoff is on the README's first screen at 1280x800")
    assert page.url.endswith("/blob/abc123/README.md") and page.shots == ["s.png"]


def test_main_exits_1_with_the_reasons_when_a_payoff_is_off_the_first_screen():
    code, out = _main(_page(), ["--shot", "s.png"])
    assert code == 1 and "isn't in the README at all" in out and "What the first screen shows: s.png" in out


def test_main_exits_2_when_the_browser_fails():
    code, out = _main(_page(), ["--file", "nowhere.html"], fail="net::ERR_NAME_NOT_RESOLVED\nmore")
    assert code == 2 and out.startswith("~ couldn't measure: the browser failed on file:")
    assert "ERR_NAME_NOT_RESOLVED" in out and "more" not in out


def test_a_hidden_picture_is_reported_not_shown_without_scrolling_to_it():
    hidden = FakeEl(None, src="hidden.svg")
    hidden.scroll_into_view_if_needed = lambda: (_ for _ in ()).throw(AssertionError("scrolled to a hidden picture"))
    code, problems = findability.check(_page(hidden), 1280, 800, [{"image": "hidden.svg"}])
    assert code == findability.MISSING and "is in the README but not shown" in problems[0]


def test_main_exits_2_on_a_broken_config_without_opening_a_browser():
    with tempfile.TemporaryDirectory() as d:
        cfg = Path(d) / "f.json"
        cfg.write_text(json.dumps({"repo": "x/y", "payoffs": []}), encoding="utf-8")
        code, out = _main(_page(), ["--config", str(cfg)], fail="the browser should not start")
    assert code == 2 and out.startswith("~ couldn't measure:") and "isn't a usable config" in out


if __name__ == "__main__":
    tests = [f for name, f in sorted(globals().items()) if name.startswith("test_")]
    for t in tests:
        t()
    print(f"ok: {len(tests)} findability checks")
