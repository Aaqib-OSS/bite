"""Small breaks in the changed lines (mutate.py): after a test noticed a change, bite live breaks just the lines
that changed, one at a time, and names any break the tests still pass with. No key, no network: a tiny repo."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
import bite_mcp  # noqa: E402
import live  # noqa: E402
import mutate  # noqa: E402

PY = sys.executable
CODE = "def total(prices, discount=0):\n    return sum(prices) - discount\n"
# The fix adds a guard. Its test checks a 10% discount, so nothing tells `> 0` from `> 1`: a discount of 1 is
# never tried. Taking the whole fix out fails the test, so the old check says "a test noticed".
FIXED = ("def total(prices, discount=0):\n"
         "    if discount > 0:\n"
         "        return sum(prices) * (1 - discount / 100)\n"
         "    return sum(prices)\n")
TEST = ("from cart import total\n\n\ndef test_plain():\n    assert total([10, 20]) == 30\n\n\n"
        "def test_discount():\n    assert total([200], 10) == 180\n")
TIGHT = TEST + "\n\ndef test_one_percent():\n    assert total([100], 1) == 99\n"


def git(root, *a):
    subprocess.run(["git", *a], cwd=root, check=True, capture_output=True)


def make(tmp_path, ini=""):
    root = tmp_path / "shop"
    root.mkdir()
    git(root, "init", "-q")
    (root / "cart.py").write_text(CODE, encoding="utf-8")
    (root / "test_cart.py").write_text("from cart import total\n\n\ndef test_plain():\n    assert total([10, 20]) == 30\n", encoding="utf-8")
    (root / ".bite.ini").write_text(f"[bite]\ntest_command = {PY} -m pytest -q -p no:cacheprovider\n{ini}", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "start")
    (root / "cart.py").write_text(FIXED, encoding="utf-8")
    (root / "test_cart.py").write_text(TEST, encoding="utf-8")
    return root


def test_a_break_the_tests_miss_is_named_by_file_and_line(tmp_path):
    root = make(tmp_path)
    r = live.check(root)
    assert r["status"] == "survivors"
    got = {(s["file"], s["line"], s["was"], s["now"]) for s in r["mutants"]["survived"]}
    assert ("cart.py", 2, "0", "1") in got  # discount > 1: no test tries a discount of 1
    assert r["mutants"]["caught"] >= 3  # `*` to `/`, `-` to `+`, `/` to `*` all fail test_discount
    said = live.say(r)
    assert "⚠️" in said and "cart.py:2 `0` to `1`" in said and "got past the tests" in said
    # the user's own files are never touched
    assert (root / "cart.py").read_text(encoding="utf-8") == FIXED


def test_the_hook_sends_the_ai_back_once_with_the_breaks_then_warns(tmp_path):
    root = make(tmp_path)
    first = live.hook({"session_id": "s1", "cwd": str(root), "stop_hook_active": False, "transcript_path": ""})
    assert first.get("decision") == "block"
    assert "small breaks in the lines you changed" in first["reason"] and "cart.py:2 `0` to `1`" in first["reason"]
    second = live.hook({"session_id": "s1", "cwd": str(root), "stop_hook_active": True, "transcript_path": ""})
    assert "decision" not in second and "got past the tests" in second["systemMessage"]


def test_a_test_that_pins_the_line_turns_it_green(tmp_path):
    root = make(tmp_path)
    (root / "test_cart.py").write_text(TIGHT, encoding="utf-8")
    r = live.check(root)
    # Only `> 0` to `>= 0` is left, and it can't change any answer (a 0% discount is the same either way)
    assert [(s["line"], s["was"], s["now"]) for s in r["mutants"]["survived"]] == [(2, ">", ">=")]
    # so a person marks that line, the way mutmut users do
    (root / "cart.py").write_text(FIXED.replace("if discount > 0:", "if discount > 0:  # pragma: no mutate"), encoding="utf-8")
    r = live.check(root)
    assert r["status"] == "guarded", r.get("mutants")
    assert "caught every one" in live.say(r)


def test_mutate_off_in_bite_ini_skips_the_breaks(tmp_path):
    root = make(tmp_path, ini="mutate = off\n")
    r = live.check(root)
    assert r["status"] == "guarded" and "mutants" not in r


def test_the_cli_and_mcp_can_skip_them_once(tmp_path):
    root = make(tmp_path)
    assert live.check(root, breaks=False)["status"] == "guarded"
    text, err = bite_mcp.check_fix({"folder": str(root), "mutate": False})
    assert not err and "✅" in text
    text, err = bite_mcp.check_fix({"folder": str(root)})
    assert not err and "got past the tests" in text and "Then call check_fix again" in text
    p = subprocess.run([PY, str(KIT / "recent.py"), "live", "--no-mutate"], cwd=root, capture_output=True, text=True,
                       timeout=300)
    assert p.returncode == 0, p.stdout + p.stderr
    p = subprocess.run([PY, str(KIT / "recent.py"), "live"], cwd=root, capture_output=True, text=True, timeout=300)
    assert p.returncode == 1 and "cart.py:2" in p.stdout, p.stdout + p.stderr


def test_mutate_max_caps_the_runs_and_says_what_was_left(tmp_path):
    root = make(tmp_path, ini="mutate_max = 2\n")
    m = live.check(root)["mutants"]
    assert m["tried"] == 2 and m["left"] >= 1
    assert "raise mutate_max" in mutate.summary(m)


def test_mutate_seconds_is_read_from_bite_ini(tmp_path):
    root = make(tmp_path, ini="mutate_seconds = 0\n")  # no time at all: no break is tried
    r = live.check(root)
    assert r["status"] == "guarded" and r["mutants"]["tried"] == 0 and r["mutants"]["left"] >= 1
    assert "no time left to make the small breaks" in live.say(r)  # not a quiet pass


# ---- the breaks themselves, without running tests ----------------------------------

def test_only_changed_lines_are_broken():
    assert mutate.changed_lines("a\nb\nc\n", "a\nB\nc\nd\n") == {2, 4}
    assert mutate.changed_lines(None, "x\ny\n") == {1, 2}


def test_python_breaks_skip_strings_comments_and_anything_that_wont_parse():
    text = ('def f(*args, **kw):\n'
            '    s = "a < b and True"  # x == 1\n'
            '    return not args and len(args) <= 2\n')
    got = {(row, was, now) for row, _, was, now in mutate.python_breaks(text, {1, 2, 3})}
    assert not any(row == 1 for row, _, _ in got)  # `*args` to `/args` doesn't parse: dropped
    assert not any(row == 2 for row, _, _ in got)  # inside a string and a comment
    assert {(3, "and", "or"), (3, "<=", "<"), (3, "2", "3"), (3, "not ", "")} <= got


def test_other_languages_leave_generics_arrows_strings_and_comments_alone():
    line = 'const m: Map<string, number> = xs.filter(x => x.n >= 2 && x.s !== "a < b"); // i == 0\n'
    got = {(was, now) for _, _, was, now in mutate.other_breaks(line, {1}, ".ts")}
    assert got == {(">=", ">"), ("&&", "||"), ("!==", "==="), ("2", "3")}
    spaced = "if (a < b) { total = total + 1; }\n"
    got = {(was, now) for _, _, was, now in mutate.other_breaks(spaced, {1}, ".js")}
    assert {(" < ", " <= "), (" + ", " - "), ("1", "2")} <= got


def test_a_no_mutate_comment_keeps_a_line_out(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q")
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "start")
    (root / "a.py").write_text("x = 2 > 1  # pragma: no mutate\ny = 3 > 1\n", encoding="utf-8")
    found = mutate.breaks(root, "HEAD", ["a.py"])
    assert found and all(b[1] == 2 for b in found)
    # a name that happens to say no_mutate isn't the comment
    (root / "a.py").write_text("x = no_mutate_on > 1\n", encoding="utf-8")
    assert mutate.breaks(root, "HEAD", ["a.py"])


def test_a_break_that_stops_the_code_loading_is_not_counted_as_caught(tmp_path, monkeypatch):
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q")
    (root / "a.js").write_text("let x = 1;\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "start")
    (root / "a.js").write_text("let x = 2;\n", encoding="utf-8")
    folder = tmp_path / "copy"
    folder.mkdir()
    (folder / "a.js").write_text("let x = 1;\n", encoding="utf-8")
    monkeypatch.setattr(mutate.bite, "run_tests",
                        lambda cfg, f: {"ok": False, "out": "SyntaxError: missing ) after argument list", "hung": False})

    class Cfg:
        test_cmd, box_test_cmd, contain, test_timeout = "npm test", "", "", 60
    m = mutate.run(root, "HEAD", ["a.js"], folder, Cfg(), "")
    assert m["tried"] == 0 and m["caught"] == 0 and m["broken"] == 1
    assert (folder / "a.js").read_text(encoding="utf-8") == "let x = 2;\n"  # the change is back in, unbroken


def test_block_comments_are_left_alone_even_across_lines():
    text = ("return x > 0; /* true means allowed */\n"
            "/* a long note:\n"
            "   if a == 1 then true */ y = a == 2;\n")
    got = {(n, was) for n, _, was, _ in mutate.other_breaks(text, {1, 2, 3}, ".js")}
    assert got == {(1, " > "), (1, "0"), (3, "=="), (3, "2")}
    # a quote inside a comment doesn't start a string, and // inside a string doesn't start a comment
    text = '/* " */ const label = "ok";\nif (x == 1) work();\nconst u = "http://a"; y = 3;\n'
    got = {(n, was) for n, _, was, _ in mutate.other_breaks(text, {1, 2, 3}, ".js")}
    assert got == {(2, "=="), (2, "1"), (3, "3")}


def test_a_deleted_file_stays_deleted_while_the_lines_are_broken(tmp_path, monkeypatch):
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q")
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    (root / "old.py").write_text("y = 1\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "start")
    folder = tmp_path / "copy"
    folder.mkdir()
    (folder / "a.py").write_text("x = 1\n", encoding="utf-8")  # the change taken out: a.py back, old.py back
    (folder / "old.py").write_text("y = 1\n", encoding="utf-8")
    seen = []
    monkeypatch.setattr(mutate.bite, "run_tests", lambda cfg, f: seen.append((f / "old.py").exists()) or
                        {"ok": True, "out": "1 passed in 0.1s"})

    class Cfg:
        test_cmd, box_test_cmd, contain, test_timeout = "pytest", "", "", 60
    m = mutate.run(root, "HEAD", ["a.py", "old.py"], folder, Cfg(), "", sources={"a.py": b"x = 2\n", "old.py": None})
    assert m["tried"] >= 1 and seen and not any(seen)
    assert (folder / "a.py").read_text(encoding="utf-8") == "x = 2\n" and not (folder / "old.py").exists()


def test_a_busy_test_lane_is_not_counted_as_caught(tmp_path, monkeypatch):
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q")
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "start")
    folder = tmp_path / "copy"
    folder.mkdir()
    monkeypatch.setattr(mutate.bite, "run_tests", lambda cfg, f: {"ok": False, "out": "not run: lane busy", "hung": False})

    class Cfg:
        test_cmd, box_test_cmd, contain, test_timeout = "pytest", "", "", 60
    m = mutate.run(root, "HEAD", ["a.py"], folder, Cfg(), "", sources={"a.py": b"x = 2 > 1\n"})
    assert m["tried"] == 0 and m["caught"] == 0 and m["left"] >= 1


def test_the_hook_checks_again_when_the_mutate_settings_change(tmp_path):
    root = make(tmp_path, ini="mutate = off\n")
    first = live.hook({"session_id": "s1", "cwd": str(root), "stop_hook_active": False, "transcript_path": ""})
    assert "decision" not in first and "✅" in first["systemMessage"]
    ini = root / ".bite.ini"
    ini.write_text(ini.read_text(encoding="utf-8").replace("mutate = off\n", ""), encoding="utf-8")
    again = live.hook({"session_id": "s1", "cwd": str(root), "stop_hook_active": False, "transcript_path": ""})
    assert again.get("decision") == "block" and "cart.py:2" in again["reason"]


def test_a_run_still_going_when_time_is_up_is_stopped_and_not_counted(tmp_path, monkeypatch):
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q")
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "start")
    folder = tmp_path / "copy"
    folder.mkdir()
    clock = [0.0]
    monkeypatch.setattr(mutate.time, "monotonic", lambda: clock[0])
    seen = []

    def runner(cfg, f):  # the run takes all the time there is, and stops there as if hung
        seen.append((mutate.bite.run_limit(cfg), getattr(cfg, "lane_wait", 0), cfg.test_timeout))
        clock[0] += 10
        return {"ok": False, "out": "timed out", "hung": True}
    monkeypatch.setattr(mutate.bite, "run_tests", runner)

    class Cfg:
        test_cmd, box_test_cmd, contain, test_timeout = "pytest", "", "", 600
    m = mutate.run(root, "HEAD", ["a.py"], folder, Cfg(), "", seconds=10, sources={"a.py": b"x = 2 > 1\n"})
    assert seen == [(10, 10, 600)]  # cut to the time left; the lane lock's own timeout is left alone
    assert m["tried"] == 0 and m["caught"] == 0 and m["left"] >= 1
    assert (folder / "a.py").read_bytes() == b"x = 2 > 1\n"


def test_the_breaks_use_the_code_the_first_check_tested(tmp_path, monkeypatch):
    root = make(tmp_path)
    real = live.recent.take_out

    def take_out_while_editing(*a, **kw):  # the person saves another edit while the check runs
        (root / "cart.py").write_text(FIXED.replace("discount > 0", "discount < 0"), encoding="utf-8")
        return real(*a, **kw)
    monkeypatch.setattr(live.recent, "take_out", take_out_while_editing)
    r = live.check(root)
    assert r["status"] == "survivors"
    assert ("cart.py", 2, "0", "1") in {(s["file"], s["line"], s["was"], s["now"]) for s in r["mutants"]["survived"]}
    assert all(s["was"] != "<" for s in r["mutants"]["survived"])


def test_rust_lifetimes_are_not_strings_but_char_literals_are():
    line = "fn positive(s: &'static str) -> bool { s.len() > 0 && c == '>' }\n"
    got = {was for _, _, was, _ in mutate.other_breaks(line, {1}, ".rs")}
    assert got == {" > ", "0", "&&", "=="}  # the '>' char literal is left alone


def test_the_lane_wait_is_cut_but_the_lock_keeps_its_own_timeout(tmp_path, monkeypatch):
    made = []

    class Lock:
        def __init__(self, folder, lane, max_hold, who="bite"):
            made.append(("hold", max_hold))

        def acquire(self, wait):
            made.append(("wait", wait))
            return ""

        def release(self):
            pass
    monkeypatch.setattr(mutate.bite, "HeavyLock", Lock)
    monkeypatch.setattr(mutate.bite, "run_cmd", lambda cmd, cwd, limit: (made.append(("limit", limit)) or 0, ""))

    class Cfg:
        test_cmd, box_test_cmd, contain, test_timeout, lock_dir, lane = "pytest", "", "", 600, None, "cpu"
    mutate.bite.locked_run(mutate.within(Cfg(), 20), "pytest", tmp_path)
    assert made == [("hold", 600), ("wait", 20), ("limit", 20)]


def test_a_take_out_run_the_lane_refused_is_no_answer_and_is_tried_again(tmp_path, monkeypatch):
    root = make(tmp_path)
    real = live.bite.run_tests
    calls = []

    def lane_busy_second_time(cfg, folder):
        calls.append(1)
        if len(calls) == 2:
            return {"ok": False, "why": "the cpu lane is busy", "out": "not run: the cpu lane is busy", "hung": False}
        return real(cfg, folder)
    monkeypatch.setattr(live.bite, "run_tests", lane_busy_second_time)
    first = live.hook({"session_id": "s1", "cwd": str(root), "stop_hook_active": False, "transcript_path": ""})
    assert "couldn't start" in first["systemMessage"]
    again = live.hook({"session_id": "s1", "cwd": str(root), "stop_hook_active": False, "transcript_path": ""})
    assert again.get("decision") == "block"  # checked again (not the saved "couldn't"), and the breaks ran


def test_rust_raw_strings_stay_masked_to_their_own_end():
    line = 'fn value(_: &\'static str) -> usize { let _l = r#"status " > 0 "#; x > 1 }\n'
    got = {(was, col) for _, col, was, _ in mutate.other_breaks(line, {1}, ".rs")}
    assert {was for was, _ in got} == {" > ", "1"} and all(col > line.index('"#;') for _, col in got)


def test_a_busy_lane_while_picking_the_quick_tests_leaves_the_breaks_open_to_retry(tmp_path, monkeypatch):
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q")
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "start")
    folder = tmp_path / "copy"
    folder.mkdir()
    clock = [0.0]
    monkeypatch.setattr(mutate.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(mutate.recent, "failed_only", lambda cfg, f, out: cfg)  # some quick tests to check first

    def busy(cfg, f):  # the lane refuses, and the wait used up the time
        clock[0] += 60
        return {"ok": False, "out": "not run: the cpu lane is busy", "hung": False}
    monkeypatch.setattr(mutate.bite, "run_tests", busy)

    class Cfg:
        test_cmd, box_test_cmd, contain, test_timeout = "pytest", "", "", 600
    m = mutate.run(root, "HEAD", ["a.py"], folder, Cfg(), "", seconds=30, sources={"a.py": b"x = 2 > 1\n"})
    assert m["tried"] == 0 and m["left"] >= 1 and m.get("incomplete") is True


def test_the_base_is_pinned_before_the_check_starts(tmp_path, monkeypatch):
    root = make(tmp_path)
    git(root, "branch", "base")
    real = live.bite.run_tests
    moved = []

    def move_the_branch_on_first_run(cfg, folder):  # someone commits on the branch while the tests run
        if not moved:
            moved.append(1)
            git(root, "stash", "-q", "-u")
            (root / "cart.py").write_text(FIXED, encoding="utf-8")
            git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "moved")
            git(root, "branch", "-f", "base", "HEAD")
            git(root, "reset", "-q", "--hard", "HEAD~1")
            git(root, "stash", "pop", "-q")
        return real(cfg, folder)
    monkeypatch.setattr(live.bite, "run_tests", move_the_branch_on_first_run)
    r = live.check(root, "base")
    # against the moved branch, cart.py wouldn't have changed at all: no take-out, no breaks
    assert r["status"] == "survivors", r


def test_a_rust_raw_string_over_several_lines_stays_masked():
    text = 'const LABEL: &str = r#"start\nstatus > 0\n"#; let y = x > 1;\n'.replace("\\n", "\n")
    got = {(n, was) for n, _, was, _ in mutate.other_breaks(text, {1, 2, 3}, ".rs")}
    assert got == {(3, " > "), (3, "1")}


def test_each_break_is_written_again_before_the_whole_suite_runs(tmp_path, monkeypatch):
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q")
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "start")
    folder = tmp_path / "copy"
    folder.mkdir()
    class Quick:
        test_cmd, box_test_cmd, contain, test_timeout = "pytest -k x", "", "", 60
    monkeypatch.setattr(mutate.recent, "failed_only", lambda cfg, f, out: Quick())
    seen = []

    def runner(cfg, f):
        if isinstance(cfg, Quick):  # the quick tests regenerate the file (a build step, say) and pass
            (f / "a.py").write_bytes(b"x = 2 > 1\n")
            return {"ok": True, "out": "1 passed in 0.1s"}
        seen.append((f / "a.py").read_bytes())
        return {"ok": False, "out": "1 failed in 0.1s", "hung": False}
    monkeypatch.setattr(mutate.bite, "run_tests", runner)

    class Cfg:
        test_cmd, box_test_cmd, contain, test_timeout = "pytest", "", "", 60
    mutate.run(root, "HEAD", ["a.py"], folder, Cfg(), "", most=1, sources={"a.py": b"x = 2 > 1\n"})
    assert seen and seen[0] != b"x = 2 > 1\n"  # the whole suite ran on the break, not the regenerated file
    assert (folder / "a.py").read_bytes() == b"x = 2 > 1\n"


def test_a_path_the_tests_turned_into_a_link_is_never_read_or_broken(tmp_path):
    import os
    import pytest
    folder = tmp_path / "copy"
    folder.mkdir()
    secret = tmp_path / "outside.txt"
    secret.write_text("host secret\n", encoding="utf-8")
    (folder / "plain.py").write_bytes(b"x = 1\n")
    try:
        os.symlink(secret, folder / "new.py")
    except (OSError, NotImplementedError):
        pytest.skip("this system can't make links")
    assert mutate.snapshot(folder, ["plain.py", "new.py"]) == {"plain.py": b"x = 1\n"}


def test_a_plain_rust_string_over_several_lines_stays_masked():
    text = 'let s = "start\nstatus > 0\n"; let y = x > 1;\n'.replace("\\n", "\n")
    got = {(n, was) for n, _, was, _ in mutate.other_breaks(text, {1, 2, 3}, ".rs")}
    assert got == {(3, " > "), (3, "1")}


def test_no_breaks_when_a_changed_path_became_a_link(tmp_path):
    import os
    import pytest
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q")
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "start")
    folder = tmp_path / "copy"
    folder.mkdir()
    try:
        os.symlink(tmp_path / "elsewhere.py", folder / "new.py")
    except (OSError, NotImplementedError):
        pytest.skip("this system can't make links")

    class Cfg:
        test_cmd, box_test_cmd, contain, test_timeout = "pytest", "", "", 60
    m = mutate.run(root, "HEAD", ["a.py", "new.py"], folder, Cfg(), "", sources={"a.py": b"x = 2 > 1\n"})
    assert m["skipped"] and m["tried"] == 0 and m["caught"] == 0


def test_the_snapshot_is_taken_before_the_first_test_run(tmp_path, monkeypatch):
    root = make(tmp_path)
    real, calls, got = live.bite.run_tests, [], {}

    def first_run_rewrites(cfg, folder):  # a test that rewrites the code it tests, on the very first run
        calls.append(folder)
        if len(calls) == 1:
            (folder / "cart.py").write_text(FIXED + "# rewritten by a test\n", encoding="utf-8")
        return real(cfg, folder)
    monkeypatch.setattr(live.bite, "run_tests", first_run_rewrites)

    def fake_run(root, base, code, folder, fcfg, out, most, seconds, log, sources):
        got.update(sources)
        return {"tried": 0, "caught": 0, "survived": [], "left": 0, "broken": 0, "total": 0}
    monkeypatch.setattr(live.mutate, "run", fake_run)
    live.check(root)
    assert got["cart.py"].replace(b"\r\n", b"\n") == FIXED.encode("utf-8")


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_a_pipe_left_where_the_code_was_is_replaced_not_opened(tmp_path):
    folder = tmp_path / "copy"
    folder.mkdir()
    os.mkfifo(folder / "a.py")  # a write that opened this would wait forever for a reader
    mutate.put(folder, "a.py", b"x = 1\n")
    assert (folder / "a.py").is_file() and (folder / "a.py").read_bytes() == b"x = 1\n"
    (folder / "b.py").mkdir()
    with pytest.raises(OSError):
        mutate.put(folder, "b.py", b"x = 1\n")
