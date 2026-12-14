"""Offline checks for .github/asset_librarian.py: made-up folders, no network."""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "asset_librarian", Path(__file__).resolve().parent.parent / ".github" / "asset_librarian.py")
assert spec is not None and spec.loader is not None
al = importlib.util.module_from_spec(spec)
spec.loader.exec_module(al)


@pytest.fixture(autouse=True)
def switch_on(monkeypatch):
    monkeypatch.delenv("ASSET_LIBRARIAN_OFF", raising=False)


def entry(path, source="own work", license="MIT", **more):
    return {"path": path, "source": source, "license": license, **more}


def repo(tmp_path, files=(), entries=None, credits=True):
    """A small repo: the files exist, the list holds entries, and CREDITS.md matches the list (unless told not to)."""
    for name in files:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"x")
    if entries is not None:
        (tmp_path / ".github").mkdir(exist_ok=True)
        (tmp_path / al.LIST).write_text(json.dumps({"assets": entries}), encoding="utf-8")
        if credits:
            (tmp_path / al.CREDITS).write_text(al.build_credits(entries), encoding="utf-8", newline="\n")
    return tmp_path


def test_finds_pictures_fonts_and_sounds_and_nothing_else(tmp_path):
    repo(tmp_path, ["a.PNG", "b.svg", "c.woff2", "d.mp3", "notes.md", "script.py", "assets/e.jpg"])
    assert al.find_assets(tmp_path) == ["a.PNG", "assets/e.jpg", "b.svg", "c.woff2", "d.mp3"]


def test_test_fixtures_and_tool_folders_are_left_out(tmp_path):
    repo(tmp_path, [".github/ship-gate/fixtures/old.jpg", ".git/x.png", "node_modules/p/logo.svg",
                    ".github/ship-gate/other.png", "assets/logo.svg"])
    assert al.find_assets(tmp_path) == [".github/ship-gate/other.png", "assets/logo.svg"]


def test_only_the_fixtures_folder_at_the_root_is_skipped(tmp_path):
    repo(tmp_path, ["docs/.github/ship-gate/fixtures/a.png"])
    assert al.find_assets(tmp_path) == ["docs/.github/ship-gate/fixtures/a.png"]


def test_files_git_ignores_are_left_out_but_new_ones_are_not(tmp_path):
    repo(tmp_path, ["a.png", "new.png", "gone.png", "bite_proof/x.png"])
    (tmp_path / ".gitignore").write_text("bite_proof/\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "a.png", "gone.png"], cwd=tmp_path, check=True)
    (tmp_path / "gone.png").unlink()
    assert al.find_assets(tmp_path) == ["a.png", "new.png"]


def test_a_complete_list_with_matching_credits_passes(tmp_path):
    repo(tmp_path, ["assets/logo.svg", "assets/a.png"], [entry("assets/logo.svg"), entry("assets/a.png", "https://x.org/a")])
    assert al.check(tmp_path) == []


def test_a_picture_missing_from_the_list_is_named(tmp_path):
    repo(tmp_path, ["assets/logo.svg", "assets/new.png"], [entry("assets/logo.svg")])
    assert al.check(tmp_path) == ["assets/new.png is not on the list."]


def test_a_listed_file_that_is_gone_is_named(tmp_path):
    repo(tmp_path, ["assets/logo.svg"], [entry("assets/logo.svg"), entry("assets/old.png")])
    assert al.check(tmp_path) == ["assets/old.png is on the list but the file is gone."]


def test_a_license_or_source_that_is_not_text_is_named(tmp_path):
    # "license": true would otherwise pass as the text "True" (CodeRabbit, PR 497)
    repo(tmp_path, ["a.png", "b.png"], [entry("a.png", license=True), entry("b.png", source=["own work"])])
    assert al.check(tmp_path) == ["a.png has no license on the list.", "b.png has no source on the list."]


def test_an_entry_without_a_source_or_license_is_named(tmp_path):
    repo(tmp_path, ["a.png", "b.png"], [entry("a.png", source=""), {"path": "b.png", "source": "own work"}])
    assert al.check(tmp_path) == ["a.png has no source on the list.", "b.png has no license on the list."]


def test_a_source_must_be_own_work_or_a_link(tmp_path):
    repo(tmp_path, ["a.png", "b.png", "c.png"],
         [entry("a.png", "TBD"), entry("b.png", "Own Work"), entry("c.png", "Jane Doe, https://x.org/c")])
    assert al.check(tmp_path) == ['a.png needs "own work" or a link as its source, not "TBD".']


def test_a_placeholder_is_not_a_license(tmp_path):
    repo(tmp_path, ["a.png", "b.png"], [entry("a.png", license="?"), entry("b.png", license="tbd")])
    assert al.check(tmp_path) == ['a.png needs a real license, not "?".', 'b.png needs a real license, not "tbd".']


def test_a_file_listed_twice_is_named(tmp_path):
    repo(tmp_path, ["a.png"], [entry("a.png"), entry("a.png")])
    assert al.check(tmp_path) == ["a.png is on the list twice."]


def test_a_broken_or_missing_list_is_said_plainly(tmp_path):
    assert al.check(tmp_path) == [f"{al.LIST} is missing."]
    (tmp_path / ".github").mkdir()
    (tmp_path / al.LIST).write_text("{not json", encoding="utf-8")
    assert al.check(tmp_path)[0].startswith(f"{al.LIST} isn't valid JSON")
    (tmp_path / al.LIST).write_text('{"assets": "nope"}', encoding="utf-8")
    assert "must look like" in al.check(tmp_path)[0]


def test_credits_rows_are_sorted_and_own_work_is_said_in_plain_words():
    text = al.build_credits([entry("b.png", "https://x.org/b", "CC-BY-4.0"), entry("a.svg", note="built by a script")])
    rows = [line for line in text.splitlines() if line.startswith("| `")]
    assert rows == ["| `a.svg` | Made in this repo (built by a script) | MIT |",
                    "| `b.png` | https://x.org/b | CC-BY-4.0 |"]
    assert text.endswith("|\n")


def test_a_pipe_in_a_cell_does_not_break_the_table():
    text = al.build_credits([entry("a.png", "me | you")])
    assert "me \\| you" in text


def test_credits_that_are_missing_or_out_of_date_fail(tmp_path):
    repo(tmp_path, ["a.png"], [entry("a.png")], credits=False)
    assert al.check(tmp_path) == [f"{al.CREDITS} is missing."]
    (tmp_path / al.CREDITS).write_text("old", encoding="utf-8")
    assert al.check(tmp_path) == [f"{al.CREDITS} doesn't match {al.LIST}."]


def test_credits_with_windows_line_ends_still_match(tmp_path):
    repo(tmp_path, ["a.png"], [entry("a.png")])
    text = (tmp_path / al.CREDITS).read_text(encoding="utf-8")
    (tmp_path / al.CREDITS).write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    assert al.check(tmp_path) == []


def test_write_builds_credits_with_plain_line_ends_and_then_the_check_passes(tmp_path, capsys):
    repo(tmp_path, ["a.png"], [entry("a.png")], credits=False)
    assert al.main(["--write"], root=tmp_path) == 0
    assert b"\r\n" not in (tmp_path / al.CREDITS).read_bytes()
    assert "Wrote CREDITS.md" in capsys.readouterr().out
    assert al.main([], root=tmp_path) == 0


def test_write_still_reports_a_picture_that_is_not_on_the_list(tmp_path, capsys):
    repo(tmp_path, ["a.png", "b.png"], [entry("a.png")], credits=False)
    assert al.main(["--write"], root=tmp_path) == 1
    out = capsys.readouterr().out
    assert "b.png is not on the list." in out
    assert "a.png" in (tmp_path / al.CREDITS).read_text(encoding="utf-8")


def test_a_failing_check_exits_1_and_says_how_to_fix_it(tmp_path, capsys):
    repo(tmp_path, ["a.png"], [])
    assert al.main([], root=tmp_path) == 1
    out = capsys.readouterr().out
    assert "a.png is not on the list." in out
    assert "--write" in out


def test_the_off_switch_does_nothing_even_when_something_is_wrong(tmp_path, monkeypatch, capsys):
    repo(tmp_path, ["a.png"], [], credits=False)
    monkeypatch.setenv("ASSET_LIBRARIAN_OFF", "true")
    assert al.main([], root=tmp_path) == 0
    assert "ASSET_LIBRARIAN_OFF is true" in capsys.readouterr().out
    assert not (tmp_path / al.CREDITS).exists()
    monkeypatch.setenv("ASSET_LIBRARIAN_OFF", "false")
    assert al.main([], root=tmp_path) == 1
