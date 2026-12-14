"""The ship gate (.github/ship-gate/gate.py) runs only in its own workflow, so these tests check the parts that need
no browser here too: which files count as part of a page, how a pull request's problems are told from older ones,
and where README pictures come from. The full browser self-test runs below only when Playwright, Chromium and
tesseract are installed."""

import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

GATE_DIR = Path(__file__).resolve().parents[1] / ".github" / "ship-gate"


def _load():
    spec = importlib.util.spec_from_file_location("ship_gate", GATE_DIR / "gate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gate = _load()


def test_readme_pictures_from_main_are_shown_from_the_tree_under_test():
    u = gate.same_commit_urls('<img src="https://raw.githubusercontent.com/o/r/main/a.png">'
                              '<img src="https://x.org/main/b.png">', "o/r", "o/r/abc/")
    assert "o/r/abc/a.png" in u and "x.org/main/b.png" in u


def test_a_fork_pull_request_shows_its_own_pictures():
    u = gate.same_commit_urls('<img src="https://raw.githubusercontent.com/up/r/main/a.svg">', "fan/r", "fan/r/abc/", "up/r")
    assert "fan/r/abc/a.svg" in u


def test_readme_links_resolve_from_the_readmes_folder():
    assert gate.markdown_base("file:///t/", "README.md") == "file:///t/"
    assert gate.markdown_base("file:///t/", "docs/i18n/README.es.md") == "file:///t/docs/i18n/"


def _changes(root, page, path, before, after):
    (root / path).write_bytes(before)
    a = gate.fingerprint(root, page)
    (root / path).write_bytes(after)
    return a != gate.fingerprint(root, page)


def test_changing_a_picture_or_stylesheet_a_page_uses_changes_the_page(tmp_path):
    (tmp_path / "pic.html").write_text('<img srcset="small.jpg 1x, big.jpg 2x">', encoding="utf-8")
    assert _changes(tmp_path, "pic.html", "big.jpg", b"one", b"two"), "every srcset candidate is part of the page"
    (tmp_path / "theme.css").write_text('@import "palette.css";', encoding="utf-8")
    (tmp_path / "css.html").write_text('<link rel="stylesheet" href="theme.css">', encoding="utf-8")
    assert _changes(tmp_path, "css.html", "palette.css", b"p{color:#111}", b"p{color:#eee}"), "a CSS @import is part of the page"
    (tmp_path / "readme.md").write_text("![a](https://raw.githubusercontent.com/o/r/main/clean.png) ![b](my%20caption.png)",
                                        encoding="utf-8")
    assert _changes(tmp_path, "readme.md", "clean.png", b"one", b"two"), "a README's raw main picture is hashed from the tree"
    assert _changes(tmp_path, "readme.md", "my caption.png", b"one", b"two"), "%20 in a link is a space in the file name"
    (tmp_path / "other.png").write_bytes(b"x")
    assert not _changes(tmp_path, "pic.html", "other.png", b"x", b"y"), "a file the page doesn't use doesn't change it"


def _diff(tmp_path, base, head):
    for name, pages in (("base", base), ("head", head)):
        (tmp_path / name).mkdir(exist_ok=True)
        (tmp_path / name / "findings.json").write_text(json.dumps({"pages": pages}), encoding="utf-8")
    return gate.cmd_diff(argparse.Namespace(head=str(tmp_path / "head"), base=str(tmp_path / "base"), shots_url=""))


F = {"check": "tiny", "viewport": "phone", "target": "p.fine", "detail": "", "count": 1}


def test_more_of_an_old_problem_counts_as_new_but_not_on_an_untouched_page(tmp_path):
    assert _diff(tmp_path, {"p": {"findings": [F]}}, {"p": {"findings": [{**F, "count": 2}]}}) == 1
    assert _diff(tmp_path, {"p": {"fingerprint": "same", "findings": [F]}},
                 {"p": {"fingerprint": "same", "findings": [{**F, "count": 2}]}}) == 0
    assert _diff(tmp_path, {"p": {"findings": [F]}}, {"p": {"findings": [F]}}) == 0


def test_the_same_text_getting_fainter_counts_as_new(tmp_path):
    c = {**F, "check": "contrast"}
    assert _diff(tmp_path, {"p": {"findings": [{**c, "score": 4.0}]}}, {"p": {"findings": [{**c, "score": 2.0}]}}) == 1
    assert _diff(tmp_path, {"p": {"findings": [{**c, "score": 4.0}]}}, {"p": {"findings": [{**c, "score": 3.9}]}}) == 0


def test_a_page_or_picture_that_cant_be_checked_fails(tmp_path):
    assert _diff(tmp_path, {"p": {"findings": []}}, {"p": {"findings": [], "error": "could not check it: boom"}}) == 1
    assert "could not be checked" in (tmp_path / "head" / "summary.md").read_text(encoding="utf-8")
    pic = {**F, "check": "unchecked", "target": "text in picture a.png"}
    assert _diff(tmp_path, {"p": {"fingerprint": "same", "findings": []}},
                 {"p": {"fingerprint": "same", "findings": [pic]}}) == 1


def test_ocr_that_times_out_or_fails_means_the_picture_isnt_checked(monkeypatch):
    pytest.importorskip("PIL")
    pic = gate.Image.open(GATE_DIR / "fixtures" / "caption_old.jpg").convert("RGB")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("tesseract", 45)))
    assert gate.image_text(pic) is None
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "boom"))
    assert gate.image_text(pic) is None


def _browser_ready():
    if gate.Image is None or not shutil.which("tesseract"):  # the self-test opens pictures with Pillow
        return False
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            p.chromium.launch().close()
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _browser_ready(), reason="needs Playwright with Chromium and tesseract (the ship gate workflow has them)")
def test_the_gates_own_selftest_passes():
    r = subprocess.run([sys.executable, str(GATE_DIR / "gate.py"), "selftest"], capture_output=True, text=True,
                       encoding="utf-8", timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_picture_that_didnt_load_is_checked_whatever_its_size():
    pic = {"opacity": 1, "drawn": True, "broken": True, "rect": [0, 0, 0, 0]}
    assert gate.picture_counts(pic), "a broken picture with empty alt and no size is 0 px wide but still fails"
    assert not gate.picture_counts({**pic, "drawn": False}), "a picture that isn't drawn at all is skipped"
    assert not gate.picture_counts({**pic, "opacity": 0.01}), "a faded-out picture is skipped"
    assert not gate.picture_counts({**pic, "broken": False}), "a tiny picture that loaded is too small to hold text"
    assert gate.picture_counts({**pic, "broken": False, "rect": [0, 0, 300, 100]})


def test_contributors_profile_photos_are_not_read_for_text():
    # 12-12, bite PR 430: OCR read "ty" in a contributor's photo on the README's thank-you table and blocked an
    # outside pull request that only added a README section; the photo is live and not ours to fix
    pic = {"src": "https://avatars.githubusercontent.com/u/237350863?v=4&size=80", "rect": [0, 0, 80, 80]}
    assert not gate.picture_counts(pic)
    assert not gate.picture_counts({**pic, "broken": True}), "a photo GitHub was slow to serve isn't our page's fault"
    assert gate.picture_counts({**pic, "src": "https://raw.githubusercontent.com/o/r/main/avatar.png"})
    assert gate.picture_counts({**pic, "src": "https://raw.githubusercontent.com/o/r/main/avatars.githubusercontent.com/a.png"}), \
        "only the photo host itself is skipped, not a repo picture whose path merely names it"


def test_hidden_pictures_dont_push_real_ones_off_the_page_text():
    hidden = [{"src": f"icon{n}.png", "alt": "", "opacity": 1, "drawn": False, "broken": False, "rect": [0, 0, 300, 100]}
              for n in range(25)]
    diagram = {"src": "diagram.png", "alt": "how it works", "opacity": 1, "drawn": True, "broken": False, "rect": [0, 0, 600, 400]}
    assert gate.page_pictures(hidden + [diagram]) == [{"src": "diagram.png", "alt": "how it works"}]


class _FakeShot:
    width, height = 10, 10

    def save(self, *a, **k):
        pass

    def crop(self, *a):
        return self

    def convert(self, *a):
        return self


def test_the_saved_page_text_lists_only_pictures_that_get_checked(tmp_path, monkeypatch):
    """cmd_run writes the page text explain-back reads; run it with a stand-in browser (no Chromium needed)."""
    import types
    fake = types.ModuleType("playwright.sync_api")

    class _Ctx:
        def __enter__(self):
            ns = types.SimpleNamespace()
            ns.chromium = types.SimpleNamespace(launch=lambda **k: types.SimpleNamespace(
                new_context=lambda **k: types.SimpleNamespace(new_page=lambda: None), close=lambda: None))
            return ns

        def __exit__(self, *a):
            return False

    fake.sync_playwright = _Ctx
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake)
    hidden = [{"src": f"icon{n}.png", "alt": "", "opacity": 1, "drawn": False, "broken": False, "rect": [0, 0, 300, 100]}
              for n in range(25)]
    diagram = {"src": "diagram.png", "alt": "how it works", "opacity": 1, "drawn": True, "broken": False, "rect": [0, 0, 600, 400]}
    data = {"title": "t", "headings": [], "first_screen_text": "", "all_text": "", "images": hidden + [diagram]}
    monkeypatch.setattr(gate, "look", lambda *a, **k: ([], data, _FakeShot()))
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "index.html").write_text("<p>hi</p>", encoding="utf-8")
    (tmp_path / "cfg.json").write_text(json.dumps({"pages": [{"name": "home", "html": "index.html"}]}), encoding="utf-8")
    gate.cmd_run(argparse.Namespace(root=str(tmp_path / "site"), out=str(tmp_path / "out"), config=str(tmp_path / "cfg.json"),
                                    repo="o/r", sha="HEAD"))
    home = json.loads((tmp_path / "out" / "findings.json").read_text(encoding="utf-8"))["pages"]["home"]
    assert not home.get("error"), home
    assert home["text"]["phone"]["images"] == [{"src": "diagram.png", "alt": "how it works"}]


def test_an_ignore_rule_can_match_the_text_the_summary_shows():
    # the summary's "what" column is the example text (a badge's "PyPI"), while the target is the element path
    f = {"check": "tap", "target": "div > p:nth-of-type(2) > a", "example": "PyPI", "detail": "88 x 24 px, needs 44 x 44"}
    cfg = {"ignore": [{"page": "README", "check": "tap", "match": "PyPI", "why": "badge row"}]}
    assert gate.ignored(cfg, "README", f) == "badge row"
    assert gate.ignored(cfg, "other", f) is None
    assert gate.ignored({"ignore": [{"check": "tap", "match": "Sponsor"}]}, "README", f) is None
