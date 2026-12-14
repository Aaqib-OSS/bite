"""Bugs Proof Gate found when it replayed old pull requests (scorecard 12-14), each still failing on main.
Every test here was written by Proof Gate's model, checked to fail before the fix, and lightly tidied."""
import base64
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bot"))

import bite  # noqa: E402
import night_fix  # noqa: E402
import night_shift  # noqa: E402
import night_sort  # noqa: E402
import night_suggest  # noqa: E402
import recent  # noqa: E402

PYTEST = ("python" if bite.WINDOWS else "python3") + " -m pytest -q"
SHA = "a" * 40


# ---------------------------------------------------------------- recent.py: pairing a revert with its commit

def test_ambiguous_short_revert_sha_is_not_paired_with_first_match():
    wrong, right = "a" * 7 + "1" * 33, "a" * 7 + "2" * 33
    cs = [{"sha": "b" * 40, "body": "This reverts commit " + "a" * 7 + ".", "code": ["shop.py"]},
          {"sha": wrong, "body": "", "code": ["shop.py"]},
          {"sha": right, "body": "", "code": ["shop.py"]}]
    assert recent.reverts_in_run(cs) == {}


def test_uppercase_revert_target_sha_is_paired():
    cs = [{"sha": "b" * 40, "body": "This reverts commit " + "A" * 40 + ".", "code": ["shop.py"]},
          {"sha": "a" * 40, "body": "", "code": ["shop.py"]}]
    assert recent.reverts_in_run(cs) == {"b" * 40: "a" * 40}


# ---------------------------------------------------------------- bite.py: guessing unittest vs pytest

def _guess(tmp_path, monkeypatch, files):
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    monkeypatch.setattr(bite, "pytest_installed", lambda py: False)
    return bite.guess_test_command(tmp_path)


UNIT = "import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n"


def test_a_class_whose_base_only_contains_testcase_is_not_unittest(tmp_path, monkeypatch):
    assert _guess(tmp_path, monkeypatch, {"test_a.py": UNIT + (
        "\nclass NotTestCase:\n    def test_bad(self):\n        assert False\n\n"
        "class TestExtra(NotTestCase):\n    pass\n")}) == PYTEST


def test_a_deep_pytest_named_file_blocks_the_unittest_guess(tmp_path, monkeypatch):
    assert _guess(tmp_path, monkeypatch, {"test_a.py": UNIT,
                                          "sub/deep/feature_test.py": "def test_bad():\n    assert False\n"}) == PYTEST


def test_pytest_files_inside_a_virtualenv_are_not_counted(tmp_path, monkeypatch):
    assert _guess(tmp_path, monkeypatch, {"test_a.py": UNIT, "myenv/pyvenv.cfg": "home = /usr\n",
                                          "myenv/lib/x_test.py": "def test_x():\n    pass\n"}) != PYTEST


def test_a_source_folder_named_like_build_output_still_counts(tmp_path, monkeypatch):
    # CodeRabbit on 490: env/, build/, dist/ can hold real source
    assert _guess(tmp_path, monkeypatch, {"test_a.py": UNIT,
                                          "env/tests/feature_test.py": "def test_x():\n    pass\n"}) == PYTEST


def test_a_shared_base_testcase_from_elsewhere_still_counts_as_unittest(tmp_path, monkeypatch):
    # CodeRabbit on 490: class TestThing(MyTestCase) runs under unittest when MyTestCase is a TestCase
    assert _guess(tmp_path, monkeypatch, {"test_a.py": "import unittest\nfrom base import MyTestCase\n\n"
                                          "class TestThing(MyTestCase):\n    def test_a(self):\n        pass\n"}) \
        != PYTEST


def test_import_unittest_comma_pytest_blocks_the_unittest_guess(tmp_path, monkeypatch):
    assert _guess(tmp_path, monkeypatch, {"test_a.py": UNIT.replace("import unittest", "import unittest, pytest")}) \
        == PYTEST


# ---------------------------------------------------------------- night shift: which handoff it reads

def test_an_expired_local_handoff_does_not_hide_the_one_on_the_issue(tmp_path, monkeypatch):
    now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc).timestamp()
    item = {"repo": "connabyss/bite", "pr": 375, "sha": SHA}

    class IssueGH:
        def pages(self, path, limit=10):
            body = night_shift.HANDOFF_MARK + "\n```json\n" + json.dumps(
                {"until": night_shift.iso(now + 3600), "merge": [item]}) + "\n```"
            return [{"user": {"login": "connabyss"}, "body": body}]

    monkeypatch.setattr(night_shift, "HERE", tmp_path)
    (tmp_path / night_shift.HANDOFF_FILE).write_text(
        json.dumps({"until": night_shift.iso(now - 3600), "merge": [item]}), encoding="utf-8")
    got = night_shift.read_handoff({"night_shift_issue": {"repo": "connabyss/bite", "number": 5}}, lambda r: IssueGH())
    assert got is not None and got["until"] > now


def test_an_expired_local_handoff_still_ends_when_the_issue_cannot_be_read(tmp_path, monkeypatch):
    # CodeRabbit on 490: the ending (watches handed back to Claude) must still run
    class Down:
        def pages(self, path, limit=10):
            raise OSError("offline")

    monkeypatch.setattr(night_shift, "HERE", tmp_path)
    (tmp_path / night_shift.HANDOFF_FILE).write_text(json.dumps({"until": "2026-01-01T00:00:00Z", "merge": []}),
                                                     encoding="utf-8")
    got = night_shift.read_handoff({"night_shift_issue": {"repo": "connabyss/bite", "number": 5}}, lambda r: Down())
    assert got is not None and got["until"] < datetime(2026, 2, 1, tzinfo=timezone.utc).timestamp()


# ---------------------------------------------------------------- night_suggest.apply

def test_a_suggestion_past_the_last_real_line_is_refused():
    assert night_suggest.apply("a\nb\n", [{"start": 3, "end": 3, "text": "c\n"}]) is None
    assert night_suggest.apply("a\nb\n", [{"start": 2, "end": 2, "text": "c\n"}]) == "a\nc\n"


def test_a_blank_line_suggestion_replaces_the_line_instead_of_deleting_it():
    assert night_suggest.apply("a\nb\nc\n", [{"start": 2, "end": 2, "text": "\n"}]) == "a\n\nc\n"
    assert night_suggest.apply("a\nb\nc\n", [{"start": 2, "end": 2, "text": ""}]) == "a\nc\n"


def test_a_suggestion_that_arrives_after_the_first_pass_is_still_applied():
    class Fake:
        def __init__(self):
            self.file, self.head, self.gh, self.comments = "a = 1\nb = []\n", SHA, self, []

        def get(self, path):
            if path.endswith("/pulls/7"):
                return {"state": "open", "user": {"login": "connabyss"}, "base": {"ref": "main"},
                        "head": {"sha": self.head, "ref": "fix", "repo": {"full_name": "connabyss/bite"}}}
            if "/contents/" in path:
                return {"content": base64.b64encode(self.file.encode()).decode(), "sha": "blob1"}
            raise AssertionError(path)

        def pages(self, path, limit=10):
            return self.comments

        def call(self, method, path, data):
            self.file = base64.b64decode(data["content"]).decode()
            old, self.head = self.head, "b" * 40
            return {"commit": {"sha": self.head, "parents": [{"sha": old}]}, "content": {"sha": "blob2"}}

    gh, st = Fake(), {}
    item = {"repo": "connabyss/bite", "pr": 7, "sha": SHA}
    night_suggest.run(lambda r: gh, [item], st, "connabyss", set(), False, print, lambda: False)
    assert st["suggest_done"] == []  # nothing to apply yet: not done
    gh.comments = [{"user": {"login": "coderabbitai[bot]"}, "commit_id": SHA, "path": "x.py", "line": 2,
                    "start_line": None, "body": "```suggestion\nb = set()\n```", "side": "RIGHT"}]
    night_suggest.run(lambda r: gh, [item], st, "connabyss", set(), False, print, lambda: False)
    assert gh.file == "a = 1\nb = set()\n"


def test_the_handoff_route_never_commits_a_suggestion_to_a_test_file():
    # CodeRabbit on 490: the same rule as night_fix.allowed, on the handoff's own route
    class Fake:
        def __init__(self):
            self.gh, self.puts = self, []

        def get(self, path):
            if path.endswith("/pulls/7"):
                return {"state": "open", "user": {"login": "connabyss"}, "base": {"ref": "main"},
                        "head": {"sha": SHA, "ref": "fix", "repo": {"full_name": "connabyss/bite"}}}
            if "/contents/" in path:
                return {"content": base64.b64encode(b"assert x\n").decode(), "sha": "blob1"}
            raise AssertionError(path)

        def pages(self, path, limit=10):
            return [{"user": {"login": "coderabbitai[bot]"}, "commit_id": SHA, "path": p, "line": 1,
                     "start_line": None, "body": "```suggestion\npass\n```", "side": "RIGHT"}
                    for p in ("tests/test_x.py", "conftest.py")]

        def call(self, method, path, data):
            self.puts.append(path)
            raise AssertionError("no commit expected")

    gh = Fake()
    night_suggest.run(lambda r: gh, [{"repo": "connabyss/bite", "pr": 7, "sha": SHA}], {}, "connabyss", set(), False,
                      print, lambda: False)
    assert gh.puts == []


# ---------------------------------------------------------------- night_fix / night_sort

def test_an_unattended_suggestion_may_not_edit_the_tests_that_judge_it():
    pr_files = {"bite.py", "tests/test_x.py"}
    assert night_fix.allowed(["tests/test_x.py"], "suggest", pr_files) == "tests/test_x.py"
    assert night_fix.allowed(["bite.py"], "suggest", pr_files) is None


def test_a_fix_the_night_shift_cannot_try_is_held_not_left_as_fix_every_pass():
    from test_night_sort import CFG, GH, NOW, pr

    class RedLint(GH):
        def get(self, path):
            if "/check-runs" in path:
                return {"total_count": 1, "check_runs": [{"name": "ruff lint", "status": "completed",
                                                          "conclusion": "failure"}]}
            return super().get(path)

    st = {}
    night_sort.run(CFG, st, NOW, print, lambda r: RedLint({1: pr(1)}), lambda f, v: None, lambda: False,
                   night_shift.NEVER, "connabyss", lambda r: False)
    board = st["sorted"]["board"][0]
    assert (board["bucket"], board["needs"]) == ("hold", "claude")


def test_the_owner_answering_counts_whatever_the_case_of_the_login():
    review = {"id": 7, "user": {"login": "coderabbitai[bot]"}, "commit_id": "x", "submitted_at": "2026-12-10T23:13:49Z",
              "body": "<li><strong>Fix it.</strong> <!-- cr-comment:v1:abc123 --></li>"}
    later = {"user": {"login": "connabyss"}, "created_at": "2026-12-10T23:20:00Z", "body": "answered"}
    assert night_sort.coderabbit_notes([review], [later], {"Connabyss"}) == []


def test_a_stopped_pass_with_no_fix_result_neither_crashes_nor_holds():
    # CodeRabbit on 490: with the off switch on, a None from the fixer must not be read as a result
    from test_night_sort import CFG, GH, NOW, pr

    class RedLint(GH):
        def get(self, path):
            if "/check-runs" in path:
                return {"total_count": 1, "check_runs": [{"name": "ruff lint", "status": "completed",
                                                          "conclusion": "failure"}]}
            return super().get(path)

    st, calls = {}, []

    def stop():
        return bool(calls)  # turns on once the fixer was asked

    def fixer(f, v):
        calls.append(v)

    night_sort.run(CFG, st, NOW, print, lambda r: RedLint({1: pr(1)}), fixer, stop,
                   night_shift.NEVER, "connabyss", lambda r: False)
    assert calls and st["sorted"]["board"][0]["bucket"] == "fix"


# ---------------------------------------------------------------- CodeRabbit's third round on 490

def test_a_qualified_base_is_never_taken_for_this_files_own_class(tmp_path, monkeypatch):
    assert _guess(tmp_path, monkeypatch, {"test_a.py": "import unittest\nimport helpers\n\n"
                                          "class Base(unittest.TestCase):\n    pass\n\n"
                                          "class TestExtra(helpers.Base):\n    def test_a(self):\n        pass\n"}) \
        == PYTEST


def test_hidden_folders_are_not_walked_for_pytest_files(tmp_path, monkeypatch):
    assert _guess(tmp_path, monkeypatch, {"test_a.py": UNIT,
                                          ".cache/vendor_check_test.py": "def test_x():\n    pass\n"}) != PYTEST


def test_spec_files_are_test_files_too():
    for path in ("src/widget.spec.ts", "lib/thing_spec.rb", "src/__tests__/a.js"):
        assert night_suggest.off_limits(path), path
    assert not night_suggest.off_limits("src/widget.ts")


def test_an_expired_local_handoff_still_ends_when_the_issue_has_too_many_comments(tmp_path, monkeypatch):
    class Long:
        def pages(self, path, limit=10):
            return [{"user": {"login": "x"}, "body": ""}] * (night_shift.PAGES * 100)

    monkeypatch.setattr(night_shift, "HERE", tmp_path)
    (tmp_path / night_shift.HANDOFF_FILE).write_text(json.dumps({"until": "2026-01-01T00:00:00Z", "merge": []}),
                                                     encoding="utf-8")
    got = night_shift.read_handoff({"night_shift_issue": {"repo": "connabyss/bite", "number": 5}}, lambda r: Long())
    assert got is not None and got["merge"] == []


def test_a_handoff_with_only_a_protected_suggestion_stays_open_for_later_ones():
    class Fake:
        gh = None

        def get(self, path):
            return {"state": "open", "user": {"login": "connabyss"}, "base": {"ref": "main"},
                    "head": {"sha": SHA, "ref": "fix", "repo": {"full_name": "connabyss/bite"}}}

        def pages(self, path, limit=10):
            return [{"user": {"login": "coderabbitai[bot]"}, "commit_id": SHA, "path": "tests/test_x.py", "line": 1,
                     "start_line": None, "body": "```suggestion\npass\n```", "side": "RIGHT"}]

    st = {}
    night_suggest.run(lambda r: Fake(), [{"repo": "connabyss/bite", "pr": 7, "sha": SHA}], st, "connabyss", set(),
                      False, print, lambda: False)
    assert st["suggest_done"] == []


def test_the_sandbox_applies_the_safe_suggestion_and_skips_the_protected_one(tmp_path):
    from test_night_sort import FIXCFG, GH, Runner, fix_facts, pushes
    r = Runner(files={"bite.py": "y = 1\n", "test_x.py": "assert True\n"})
    sugs = [{"path": "bite.py", "start": 1, "end": 1, "text": "y = 2\n"},
            {"path": "test_x.py", "start": 1, "end": 1, "text": "pass\n"}]
    got = night_fix.fix(fix_facts(suggestions=sugs), {"fix": "suggest"}, GH({}), "tok",
                        {**FIXCFG, "night_fix_dir": tmp_path}, None, print, lambda: False, {}, r)
    assert got["kind"] == "pushed" and len(pushes(r)) == 1


# ---------------------------------------------------------------- CodeRabbit's fourth round on 490

def test_js_test_runner_settings_are_off_limits():
    for path in ("jest.config.js", "web/vitest.config.ts", "vitest.workspace.mts", "playwright.config.ts"):
        assert night_suggest.off_limits(path), path


def test_only_protected_suggestions_means_no_attempt_so_later_ones_stay_eligible(tmp_path):
    from test_night_sort import FIXCFG, GH, Runner, fix_facts
    r = Runner(files={"test_x.py": "assert True\n"})
    got = night_fix.fix(fix_facts(suggestions=[{"path": "test_x.py", "start": 1, "end": 1, "text": "pass\n"}]),
                        {"fix": "suggest"}, GH({}), "tok", {**FIXCFG, "night_fix_dir": tmp_path}, None, print,
                        lambda: False, {}, r)
    assert got is None


def test_an_unreadable_local_handoff_does_not_hide_the_issue(tmp_path, monkeypatch):
    class IssueGH:
        def pages(self, path, limit=10):
            body = night_shift.HANDOFF_MARK + "\n```json\n" + json.dumps(
                {"until": "2099-01-01T00:00:00Z", "merge": []}) + "\n```"
            return [{"user": {"login": "connabyss"}, "body": body}]

    monkeypatch.setattr(night_shift, "HERE", tmp_path)
    (tmp_path / night_shift.HANDOFF_FILE).write_bytes(b"\xff\xfe not utf-8")
    got = night_shift.read_handoff({"night_shift_issue": {"repo": "connabyss/bite", "number": 5}}, lambda r: IssueGH())
    assert got is not None and got["merge"] == []


# ---------------------------------------------------------------- CodeRabbit's fifth round on 490

def test_the_bots_know_every_test_name_bite_knows():
    assert night_suggest.TEST_GLOBS == bite.DEFAULT_TEST_FILES  # the PC copy runs without bite.py: keep them equal


def test_dotnet_java_and_kotlin_tests_are_off_limits():
    for path in ("sim/Game.Sim.Tests/HeatTests.cs", "src/test/java/a/FooTest.java", "app/FooTests.kt",
                 "src/integrationTest/java/X.java", "Lib.Tests/Thing.fs", "SPEC/x.rb"):
        assert night_suggest.off_limits(path), path
    for path in ("src/testkit/core.py", "bite.py", "src/Contest.cs.bak"):
        assert not night_suggest.off_limits(path), path
