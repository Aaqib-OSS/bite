"""Offline checks for .github/seats.py (README smoke, next-issue nudge, first-response clock): made-up READMEs,
issues and timelines, no network. Runs under pytest or on its own (python3 tests/test_seats.py)."""
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "seats", Path(__file__).resolve().parent.parent / ".github" / "seats.py")
seats = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seats)

README = """# Thing

## Try it

Paste these:

```
pip install thing
thing run demo.txt     # …918212890625, the answer
```

Save this as `rivers.trawl`. It flows:

```
: flow dup ;
```

```
$ trawl run rivers.trawl
1 2 6
```

<!-- smoke: skip -->
```
needs-a-key --paid
```

```python
print("not shell")
```

## Later

```
not in the quick start
```
"""


def test_blocks_reads_only_the_quick_start():
    got = seats.blocks(README, ["## Try it"])
    assert got[0] == {"run": ["pip install thing", "thing run demo.txt     # …918212890625, the answer"],
                      "expect": ["…918212890625"]}
    assert got[1] == {"save": "rivers.trawl", "text": ": flow dup ;\n"}
    assert got[2] == {"run": ["trawl run rivers.trawl"], "expect": ["1 2 6"]}
    assert len(got) == 3  # the skipped block, the python block and the block under "## Later" are left out


def test_blocks_stops_when_the_start_is_gone():
    try:
        seats.blocks(README, ["## Quick start"])
    except SystemExit as e:
        assert "seats.json" in str(e)
    else:
        raise AssertionError("a missing start marker must stop the run, not pass quietly")


def test_the_real_readme_has_a_quick_start():
    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
    assert seats.blocks(readme, seats.CONFIG["smoke"]["starts"]), "the quick start has no commands to run"


def test_smoke_runs_bash_by_its_full_path():
    import os
    import shutil
    if shutil.which("bash") and os.name != "nt":
        assert os.path.isabs(seats.shell()), "a bare 'bash' on Windows starts WSL instead of Git's bash"


def test_windows_takes_gits_bash_even_when_system32_comes_first():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        git = Path(d) / "Git"
        (git / "cmd").mkdir(parents=True)
        (git / "bin").mkdir()
        (git / "cmd" / "git.exe").write_text("", encoding="utf-8")
        (git / "bin" / "bash.exe").write_text("", encoding="utf-8")
        paths = {"git": str(git / "cmd" / "git.exe"), "bash": r"C:\Windows\System32\bash.exe"}
        got = seats.shell(windows=True, which=paths.get)
        assert Path(got) == (git / "bin" / "bash.exe").resolve()
    try:
        seats.shell(windows=True, which={"bash": r"C:\Windows\System32\bash.exe"}.get)
    except SystemExit:
        pass
    else:
        raise AssertionError("the WSL launcher must never run the smoke")


def test_the_smoke_script_runs_with_shell():
    calls = []
    saved = seats.subprocess.run, seats.shell

    class Done:
        returncode, stdout, stderr = 0, "", ""
    seats.subprocess.run = lambda cmd, **k: calls.append(cmd) or Done()
    seats.shell = lambda: "/the/real/bash"
    try:
        seats.run_script("true", 5)
    finally:
        seats.subprocess.run, seats.shell = saved
    assert calls[0][0] == "/the/real/bash"


ISSUES = [
    {"number": 1, "title": "Typo in docs/GUIDE.md", "body": "", "assignees": []},
    {"number": 2, "title": "Speed up the parser", "body": "see `src/parse.py`", "assignees": []},
    {"number": 3, "title": "Claimed already", "body": "src/parse.py", "assignees": [{"login": "x"}]},
    {"number": 4, "title": "A pull request", "body": "src/parse.py", "assignees": [], "pull_request": {}},
]


def test_nudge_picks_the_issue_in_the_files_they_touched():
    issue, fits = seats.pick_issue(ISSUES, ["src/parse.py", "tests/test_parse.py"])
    assert (issue["number"], fits) == (2, True)


def test_nudge_never_offers_a_claimed_issue_or_a_pull_request():
    issue, _ = seats.pick_issue(ISSUES[2:], ["src/parse.py"])
    assert issue is None


def test_nudge_says_so_when_nothing_fits():
    issue, fits = seats.pick_issue(ISSUES[:2], ["cli.js"])
    assert issue["number"] == 2 and fits is False
    text = seats.nudge_text("alice", {}, issue, fits, "connabyss/x")
    assert "Nothing open touches the files you changed" in text and "@alice" in text and "#2" in text


def test_file_name_match_is_whole_word():
    assert seats.touched_score({"title": "fix parse.pyc", "body": ""}, ["src/parse.py"]) == 0
    assert seats.touched_score({"title": "fix parse.py", "body": ""}, ["src/parse.py"]) == 1


def ev(who, hour, body=""):
    return {"who": who, "at": f"2026-12-01T{hour:02d}:00:00Z", "body": body}


def test_first_reply_skips_the_author_review_bots_and_our_holding_reply():
    events = [ev("alice", 1), ev("coderabbitai[bot]", 2), ev("github-actions[bot]", 3),
              ev("night-clerk-bite[bot]", 4, "<!-- seats:clock --> holding"), ev("connabyss", 9)]
    assert seats.first_reply("alice", events).hour == 9


def test_first_reply_none_while_waiting():
    assert seats.first_reply("alice", [ev("alice", 1), ev("coderabbitai[bot]", 2)]) is None


def test_holding_reply_says_what_happens_next():
    text = seats.holding_text("pull request", "connabyss/x")
    assert text.startswith("<!-- seats:clock -->")
    assert "CI" in text and "no AI" in text


def test_the_echoed_command_cannot_satisfy_its_own_expectation():
    assert seats.shown("thing run demo.txt     # …918212890625, the answer") == "thing run demo.txt"
    assert seats.shown("echo hi") == "echo hi"


def test_a_timeout_is_a_failed_result_not_a_crash():
    import shutil
    if not shutil.which("bash"):
        return
    code, out, _ = seats.run_script("echo started; sleep 5", 1)
    assert str(code).startswith("timeout") and code != 0


def test_a_system_with_no_result_counts_as_broken():
    import contextlib
    import io
    import json
    import os
    import tempfile
    calls = []
    saved = seats.pages, seats.gh, os.environ.get("GITHUB_REPOSITORY")
    seats.pages, seats.gh = (lambda *a, **k: []), (lambda *a, **k: calls.append(a))
    os.environ["GITHUB_REPOSITORY"] = "connabyss/x"
    try:
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "ubuntu-latest").mkdir()
            (Path(d) / "ubuntu-latest" / "smoke.json").write_text(json.dumps({"ok": True, "why": "", "log": ""}),
                                                                 encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                seats.smoke_issue([d, "ubuntu-latest", "windows-latest", "--dry-run"])
    finally:
        seats.pages, seats.gh = saved[0], saved[1]
        if saved[2] is None:
            os.environ.pop("GITHUB_REPOSITORY")
        else:
            os.environ["GITHUB_REPOSITORY"] = saved[2]
    assert "every OS passed" not in out.getvalue() and "windows-latest" in out.getvalue()
    assert calls == [], "a dry run must not create labels or issues"


def test_median_of_an_even_count_averages_the_middle_two():
    assert seats.median([1, 3]) == 2
    assert seats.median([1, 2, 9]) == 2
    assert seats.median([]) is None


def test_smoke_survives_a_console_that_cant_print_its_log():
    import io
    import json
    import os
    import tempfile
    saved = seats.run_script, sys.stdout, os.environ.get("SMOKE_OUT")
    seats.run_script = lambda script, timeout: (0, "\u2713 done \ufffd", "")
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "smoke.json"
        os.environ["SMOKE_OUT"] = str(out)
        sys.stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
        try:
            seats.smoke([])
        finally:
            seats.run_script, sys.stdout = saved[0], saved[1]
            if saved[2] is None:
                os.environ.pop("SMOKE_OUT")
            else:
                os.environ["SMOKE_OUT"] = saved[2]
        assert "log" in json.loads(out.read_text(encoding="utf-8")), "the result must be written"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    sys.exit(0)
