"""The script half of the stranger read (.github/stranger_read.py): only words a pull request adds are judged."""
import importlib.util
import subprocess
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("stranger_read", Path(__file__).parents[1] / ".github" / "stranger_read.py")
sr = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sr)


def git(root, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True,
                   capture_output=True)


def test_selftest_passes():
    sr.selftest()


def test_only_added_lines_on_stranger_pages_count(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "README.md").write_text("Old text with a colour in it.\n", encoding="utf-8")
    (tmp_path / "bot").mkdir()
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()
    (tmp_path / "README.md").write_text("Old text with a colour in it.\nNo maths needed.\n", encoding="utf-8")
    (tmp_path / "bot" / "NOTES.md").write_text("The shelf job in maths.\n", encoding="utf-8")  # robot docs: skipped
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "head")
    assert sr.read(base, str(tmp_path)) == [("README.md", 2, 'US English: "maths" is "math"')]


def two_commits(tmp_path, before, after):
    """A repo with files `before`, then `after` committed on top; returns the first commit."""
    git(tmp_path, "init", "-q")
    for name, text in before.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base", "--allow-empty")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()
    for name, text in after.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "head")
    return base


def test_odd_file_names_are_still_read(tmp_path):
    # git quotes "café.md" and puts a tab after "my page.md"; both used to be dropped or misnamed.
    base = two_commits(tmp_path, {}, {"docs/my page.md": "No maths.\n", "café.md": "In grey.\n"})
    assert sorted(sr.read(base, str(tmp_path))) == [
        ("café.md", 1, 'US English: "grey" is "gray"'),
        ("docs/my page.md", 1, 'US English: "maths" is "math"')]


def test_an_added_line_starting_with_plus_plus_is_not_a_file_header(tmp_path):
    base = two_commits(tmp_path, {"README.md": "Top\n"}, {"README.md": "Top\n++ more maths\nThe colour.\n"})
    assert sr.read(base, str(tmp_path)) == [("README.md", 2, 'US English: "maths" is "math"'),
                                            ("README.md", 3, 'US English: "colour" is "color"')]


def test_code_in_a_page_is_not_read_but_prose_with_code_words_is(tmp_path):
    page = "<p>Then let it return the colour.</p>\n<script>\nconst seat = 'grey';\n</script>\n"
    md = "Words\n```\ncolour = maths()\n```\nAfter the grey box.\n"
    base = two_commits(tmp_path, {}, {"index.html": page, "README.md": md})
    assert sorted(sr.read(base, str(tmp_path))) == [
        ("README.md", 5, 'US English: "grey" is "gray"'),
        ("index.html", 1, 'US English: "colour" is "color"')]


def test_translation_counts_are_told_apart_from_total_languages(tmp_path):
    (tmp_path / "docs" / "i18n").mkdir(parents=True)
    for code in ("de", "es", "fr"):
        (tmp_path / "docs" / "i18n" / f"README.{code}.md").write_text("x\n", encoding="utf-8")
    assert sr.languages(tmp_path) == 4
    say = lambda s: sr.problems("README.md", s, {"allow": [], "retired": []}, 4)  # noqa: E731
    assert say("The README is in four languages.") == []
    assert say("The README is translated into three languages.") == []
    assert say("The README also comes in 3 other languages.") == []
    assert say("The README is in three languages.") != []
    assert say("The README is translated into four languages.") != []


def test_alt_text_is_found_with_spaces_and_not_in_other_attributes():
    say = lambda s: sr.problems("a.html", s, {"allow": [], "retired": []}, 1)  # noqa: E731
    assert say('<img src="a.png" alt = "A cat">') == []
    assert say('<img data-alt="A cat" src="a.png">') == ["a picture with no alt text: say what it shows"]


def test_quoted_fences_emphasis_code_pictures_and_split_tags(tmp_path):
    md = "> ```\n> colour = 1\n> ```\nShow it with `![](a.png)`.\n"
    page = "<p>Hi</p>\n<img\n  src=\"a.png\">\n<img src=\"b.png\"\n  alt=\"B\">\n"
    base = two_commits(tmp_path, {}, {"README.md": md, "index.html": page})
    assert sr.read(base, str(tmp_path)) == [("index.html", 2, "a picture with no alt text: say what it shows")]
    say = lambda s: sr.problems("README.md", s, {"allow": [], "retired": []}, 8)  # noqa: E731
    assert say("The README is translated into **7 languages**.") == []
    assert say("The README is translated into **8 languages**.") != []


def test_attribute_values_readme_by_path_code_phrases_and_odd_bytes(tmp_path):
    cfg = {"allow": [], "retired": [{"text": "PR desk note", "why": "muted"}]}
    assert sr.problems("a.html", '<img src="/i?alt=cat">', cfg, 1) == ["a picture with no alt text: say what it shows"]
    assert sr.problems("README.md", "The scoreboard (20 projects, 5 languages)", cfg, 8) == []  # code languages
    assert sr.problems("README.md", "The old name was `PR desk note`.", cfg, 8) == []
    base = two_commits(tmp_path, {}, {"README.md": "No maths.\n"})
    (tmp_path / "fixture.txt").write_bytes(b"\xe9\n")  # not UTF-8, and not a page strangers read
    (tmp_path / "README.md").write_text("No maths.\nThe grey cat.\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "odd bytes")
    assert sr.read(base, str(tmp_path)) == [("README.md", 1, 'US English: "maths" is "math"'),
                                            ("README.md", 2, 'US English: "grey" is "gray"')]
