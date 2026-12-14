"""Tests for the Docs Keeper (.github/docs_keeper.py). Offline: no network, no token. The same file is in bite, trawl
and past-forever. Runs under pytest, or by itself: python tests/<this file>."""

import importlib.util
import json
import re
import shutil
import tempfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("docs_keeper", HERE.parent / ".github" / "docs_keeper.py")
dk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dk)


def make(files: dict, cfg: dict) -> Path:
    root = Path(tempfile.mkdtemp())
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return root, dk.load_config(Path("no-such-config.json")) | cfg


def run(files, **cfg):
    root, config = make(files, cfg)
    return dk.check(root, config), root


def texts(result):
    return [f"{r['kind']} {r['file']}:{r['line']} {r['text']}" for r in result["report"]]


def test_stale_version_pin_is_fixed():
    files = {"pyproject.toml": '[project]\nname = "x"\nversion = "1.2.3"\n',
             "README.md": "uses: me/x@v1.0.0\nuses: me/x@v1.2.3\n"}
    result, root = run(files, versions=[{"source": "pyproject.toml", "patterns": [r"me/x@v(\d+\.\d+\.\d+)"]}])
    assert [(f["line"], f["old"], f["new"]) for f in result["fixes"]] == [(1, "1.0.0", "1.2.3")]
    assert dk.apply_fixes(root, result["fixes"]) == result["fixes"]
    assert (root / "README.md").read_text(encoding="utf-8") == "uses: me/x@v1.2.3\nuses: me/x@v1.2.3\n"
    shutil.rmtree(root)


def test_version_from_package_json():
    files = {"package.json": '{"version": "0.2.2"}', "GUIDE.md": "npx x@0.2.1 run\n"}
    result, root = run(files, versions=[{"source": "package.json", "patterns": [r"x@(\d+\.\d+\.\d+)"]}])
    assert result["fixes"][0]["new"] == "0.2.2"
    shutil.rmtree(root)


def test_renamed_example_is_fixed_and_a_missing_one_is_reported():
    files = {"examples/graham.forever": "x\n", "examples/keep.txt": "y\n",
             "README.md": "Run `examples/graham.txt` or `examples/keep.txt`.\n\n```\nnode cli.js examples/gone.txt\n```\n"
                          "Your own `src/app.py` is fine.\n"}
    result, root = run(files)
    assert [(f["old"], f["new"]) for f in result["fixes"]] == [("examples/graham.txt", "examples/graham.forever")]
    assert texts(result) == ["paths README.md:4 names `examples/gone.txt`, which doesn't exist"]
    dk.apply_fixes(root, result["fixes"])
    assert "`examples/graham.forever`" in (root / "README.md").read_text(encoding="utf-8")
    shutil.rmtree(root)


def test_fix_is_skipped_when_the_line_moved():
    files = {"package.json": '{"version": "2.0.0"}', "README.md": "x@1.0.0\n"}
    result, root = run(files, versions=[{"source": "package.json", "patterns": [r"x@(\d+\.\d+\.\d+)"]}])
    (root / "README.md").write_text("new first line\nx@1.0.0\n", encoding="utf-8")
    assert dk.apply_fixes(root, result["fixes"]) == []
    shutil.rmtree(root)


def test_unknown_flag_is_reported():
    files = {"cli.py": 'p.add_argument("--why")\np.add_argument("--json")\n',
             "README.md": "```\nmytool prog.txt --why --jsn  # --notaflag in a comment\n```\nAlso `mytool --json`.\n"}
    result, root = run(files, cli=[{"commands": ["mytool"], "sources": ["*.py"]}])
    assert texts(result) == ["flags README.md:2 `--jsn` isn't a flag `mytool` has"]
    shutil.rmtree(root)


def test_links_and_anchors():
    files = {"docs/a.md": "# Install it\n## Install it\n", "README.md":
             "[ok](docs/a.md#install-it) [ok2](docs/a.md#install-it-1) [bad](docs/a.md#nope) [gone](docs/b.md) "
             "[self](#top-part)\n# Top part\n[own](https://github.com/me/x/blob/main/docs/missing.md)\n"
             "```\n[not a link](inside/code.md)\n```\n"}
    result, root = run(files, repo_url="https://github.com/me/x")
    assert texts(result) == [
        "links README.md:1 links to `docs/a.md#nope`, but that heading isn't there",
        "links README.md:1 links to `docs/b.md`, which doesn't exist",
        "links README.md:3 links to `/docs/missing.md`, which doesn't exist",
    ]
    shutil.rmtree(root)


def test_outside_links_report_only_dead_ones():
    files = {"README.md": "[a](https://ok.example/) [b](https://dead.example/x) [c](https://dead.example/x)\n"}
    real = dk.fetch_status
    dk.fetch_status = lambda url: "HTTP 404" if "dead" in url else None
    try:
        result, root = run(files, external_links=True)
    finally:
        dk.fetch_status = real
    assert texts(result) == ["links README.md:1 <https://dead.example/x> is dead: HTTP 404 (and 1 more place)"]
    shutil.rmtree(root)


def python_prefix():
    return "python" if shutil.which("python") else "python3"


def test_documented_runs_are_checked():
    py = python_prefix()
    prog = "import sys\nprint('...918212890625')\nprint('yes  (proved)')\n"
    files = {"prog.py": prog, "README.md":
             f"```\n{py} prog.py   # …918212890625, yes (proved): fine\n"
             f"{py} prog.py   # …111112890625, wrong number\n"
             f"{py} prog.py   # no (proved): wrong phrase\n"
             f"{py} missing.py\n```\n\n```console\n$ {py} prog.py\n...918212890625\nyes  (proved)\n\n"
             f"$ {py} prog.py\n...918212890625\nno  (proved)\n```\n"}
    result, root = run(files, run={"prefixes": [f"{py} "], "phrases": ["yes (proved)", "no (proved)"]})
    assert texts(result) == [
        f"runs README.md:3 `{py} prog.py` no longer prints 111112890625",
        f"runs README.md:4 `{py} prog.py` no longer prints no (proved)",
        f"runs README.md:13 `{py} prog.py` output line 2: doc says `no  (proved)`, it prints `yes  (proved)`",
    ]
    shutil.rmtree(root)


def test_runs_with_an_output_file_and_expected_prints():
    py = python_prefix()
    prog = "import sys\nprint('count 53')\nif len(sys.argv) > 2:\n    open(sys.argv[2], 'w').write('r')\n"
    files = {"prog.py": prog, "README.md":
             f"```\n{py} prog.py --receipt new.receipt   # 53 of them\n{py} prog.py   # 54 of them\n```\n"}
    expect = [{"cmd": f"{py} prog.py --receipt new.receipt", "prints": ["count 53"]},
              {"cmd": f"{py} prog.py", "prints": ["count 54"]}]
    result, root = run(files, run={"prefixes": [f"{py} "], "expect": expect})
    assert texts(result) == [f"runs README.md:3 `{py} prog.py` no longer prints count 54"]
    assert (root / "new.receipt").exists()  # line 2 ran although its receipt didn't exist yet
    shutil.rmtree(root)


def test_expected_prints_match_whole_numbers():
    py = python_prefix()
    files = {"prog.py": "print('count 530')\n", "README.md": f"```\n{py} prog.py\n```\n"}
    result, root = run(files, run={"prefixes": [f"{py} "], "expect": [{"cmd": f"{py} prog.py", "prints": ["count 53"]}]})
    assert texts(result) == [f"runs README.md:2 `{py} prog.py` no longer prints count 53"]
    shutil.rmtree(root)


def test_a_file_a_run_writes_is_not_taken_for_a_rename():
    py = python_prefix()
    prog = "open('examples/x.forever', 'w').write('made by the run')\n"
    files = {"prog.py": prog, "examples/keep.txt": "", "README.md": f"```\n{py} prog.py\n```\n",
             "docs/guide.md": "`examples/x.txt`\n"}
    result, root = run(files, run={"prefixes": [f"{py} "]})
    assert result["fixes"] == []
    assert texts(result) == ["paths docs/guide.md:1 names `examples/x.txt`, which doesn't exist"]
    shutil.rmtree(root)


def test_a_file_after_a_plain_option_is_still_an_input():
    py = python_prefix()
    files = {"docs/prog.py": "print('ok')\n", "docs/README.md": f"```\n{py} -u prog.py\n```\n"}
    result, root = run(files, run={"prefixes": [f"{py} "]})
    assert texts(result) == []  # it ran in docs/, where prog.py is, not in the root
    shutil.rmtree(root)


def test_a_failing_run_is_reported():
    py = python_prefix()
    files = {"bad.py": "raise SystemExit('boom')\n", "README.md": f"```\n{py} bad.py\n```\n"}
    result, root = run(files, run={"prefixes": [f"{py} "]})
    assert texts(result) == [f"runs README.md:2 `{py} bad.py` exits with 1: boom"]
    shutil.rmtree(root)


def test_skip_list_and_fences():
    files = {"CHANGELOG.md": "`examples/old.txt`\n", "examples/x.txt": "", "README.md":
             "````\n```\n`examples/also-old.txt`\n````\nprose examples/prose-old.txt\n"}
    result, root = run(files)
    assert texts(result) == ["paths README.md:3 names `examples/also-old.txt`, which doesn't exist"]
    shutil.rmtree(root)


class FakeGitHub:
    def __init__(self, pulls=(), files=None, issues=(), pr_state=None, runs=1, head_msg="", issue_state=None):
        self.pulls, self.files, self.issues, self.calls = list(pulls), files or {}, list(issues), []
        self.pr_state, self.runs = pr_state or {"mergeable": True, "head": {"sha": "b" * 40}}, runs
        self.head_msg, self.issue_state = head_msg, issue_state

    def paths(self):
        return [c[0][0] for c in self.calls]

    def __call__(self, *args, data=None):
        path = args[0]
        self.calls.append((args, data))
        if "/actions/workflows/" in path and "/runs?head_sha=" in path:
            return {"total_count": self.runs}
        if "/actions/runs?" in path:
            return {"total_count": 5}  # other workflows ran on the head: that must not count
        if "/commits/" in path:
            return {"commit": {"message": self.head_msg}}
        if path.rstrip("0123456789").endswith("/issues/") and len(args) == 1:
            return self.issue_state or (self.issues[0] if self.issues else {})
        if path.rstrip("0123456789").endswith("/pulls/") and len(args) == 1:
            return self.pr_state
        if path.endswith("/issues") and data:
            return {"number": 98}
        if path.endswith("/files?per_page=100&page=1"):
            return self.files.get(int(path.split("/pulls/")[1].split("/")[0]), [])
        if "/pulls?state=open" in path or "/pulls?state=all" in path:
            return self.pulls
        if "/issues?state=all" in path:
            return self.issues
        return {"number": 99}


def test_publish_leaves_files_alone_that_an_open_pr_changes():
    files = {"package.json": '{"version": "2.0.0"}', "README.md": "x@1.0.0\n", "GUIDE.md": "x@1.0.0\n"}
    result, root = run(files, versions=[{"source": "package.json", "patterns": [r"x@(\d+\.\d+\.\d+)"]}])
    result["fixes"].append({"file": "setup.py", "line": 1, "col": 0, "old": "a", "new": "b", "why": "planted"})
    fake = FakeGitHub(pulls=[{"number": 5, "head": {"ref": "readme-pass"}, "state": "open"}],
                      files={5: [{"filename": "README.md"}]})
    seen = {}
    old = dk.gh, dk.publish_pr, dk.publish_issue
    dk.gh = fake
    dk.publish_pr = lambda repo, sha, base, owner, fixes, root: seen.update(fixes=fixes)
    dk.publish_issue = lambda repo, sha, owner, report: seen.update(report=report)
    env = {"GITHUB_REPOSITORY": "me/x", "KEEPER_SHA": "a" * 40}
    saved = {k: dk.os.environ.get(k) for k in env}
    dk.os.environ.update(env)
    try:
        dk.publish(result, root)
    finally:
        dk.gh, dk.publish_pr, dk.publish_issue = old
        for k, v in saved.items():
            if v is None:
                dk.os.environ.pop(k, None)
            else:
                dk.os.environ[k] = v
    assert [f["file"] for f in seen["fixes"]] == ["GUIDE.md"]  # README.md is busy; setup.py isn't a checked doc
    assert seen["report"][0]["text"] == "has fixes waiting; left alone while me/x#5 changes this file"
    assert (root / "README.md").read_text(encoding="utf-8") == "x@1.0.0\n"
    shutil.rmtree(root)


def test_a_failed_fix_pr_still_publishes_the_report():
    files = {"package.json": '{"version": "2.0.0"}', "README.md": "x@1.0.0\n"}
    result, root = run(files, versions=[{"source": "package.json", "patterns": [r"x@(\d+\.\d+\.\d+)"]}])
    result["report"] = [{"kind": "paths", "file": "README.md", "line": 1, "text": "t"}]
    seen = {}

    def refuse(*a):
        raise RuntimeError("push refused")
    old = dk.gh, dk.publish_pr, dk.publish_issue
    dk.gh = FakeGitHub()
    dk.publish_pr = refuse
    dk.publish_issue = lambda repo, sha, owner, report: seen.update(report=report)
    dk.os.environ.update({"GITHUB_REPOSITORY": "me/x", "KEEPER_SHA": "a" * 40})
    try:
        try:
            dk.publish(result, root)
            raised = False
        except SystemExit:
            raised = True
    finally:
        dk.gh, dk.publish_pr, dk.publish_issue = old
        dk.os.environ.pop("GITHUB_REPOSITORY", None)
        dk.os.environ.pop("KEEPER_SHA", None)
    assert raised and seen["report"][0]["text"] == "t"
    shutil.rmtree(root)


def test_a_rejected_fix_set_is_not_offered_again():
    fixes = [{"file": "README.md", "line": 1, "col": 2, "old": "1.0.0", "new": "2.0.0", "why": "w"}]
    tag = dk.digest(fixes, ("file", "old", "new"))
    fake = FakeGitHub(pulls=[{"number": 7, "state": "closed", "merged_at": None, "body": dk.PR_MARK.format(tag)}])
    old = dk.gh
    dk.gh = fake
    try:
        dk.publish_pr("me/x", "a" * 40, "main", "me", fixes, Path("."))
    finally:
        dk.gh = old
    assert len(fake.calls) == 1  # only the lookup: no push, no new pull request


def test_same_report_closed_by_a_person_is_not_reopened():
    report = [{"kind": "paths", "file": "README.md", "line": 1, "text": "t"}]
    tag = dk.digest(report, ("file", "kind", "text"))
    fake = FakeGitHub(issues=[{"number": 3, "state": "closed", "user": {"login": "github-actions[bot]"},
                               "body": dk.ISSUE_MARK.format(tag)}])
    with_fake(fake, lambda: dk.publish_issue("me/x", "a" * 40, "me", report))
    assert len(fake.calls) == 1


def test_dot_relative_paths_are_checked_from_the_doc():
    files = {"examples/a.txt": "", "package.json": "{}", "docs/guide.md":
             "`../examples/a.txt` `../examples/gone.txt` `./missing/x.py`\n"
             "`../../outside/x.txt` `../package.toml` `../gone.cfg`\n"}
    result, root = run(files)
    assert [(f["old"], f["new"]) for f in result["fixes"]] == [("../package.toml", "../package.json")]
    assert texts(result) == ["paths docs/guide.md:1 names `../examples/gone.txt`, which doesn't exist",
                             "paths docs/guide.md:1 names `./missing/x.py`, which doesn't exist",
                             "paths docs/guide.md:2 names `../gone.cfg`, which doesn't exist"]
    shutil.rmtree(root)


def test_links_resolve_from_the_doc_folder_only():
    files = {"docs/install.md": "", "docs/guide.md": "[a](docs/install.md) [b](install.md) [c](/docs/install.md)\n"}
    result, root = run(files)
    assert texts(result) == ["links docs/guide.md:1 links to `docs/install.md`, which doesn't exist"]
    shutil.rmtree(root)


ROOM = dk.file_issue.ROOM


def with_fake(fake, fn):
    old_gh, old_git, old_room = dk.gh, dk.git, dk.room_gh
    dk.gh, dk.room_gh, dk.git = fake, fake, (lambda *a, **k: fake.calls.append((("git",) + a, None)))
    dk.os.environ["KEEPER_CHECKS"] = "tests.yml"
    try:
        return fn()
    finally:
        dk.gh, dk.git, dk.room_gh = old_gh, old_git, old_room
        dk.os.environ.pop("KEEPER_CHECKS", None)


FIX = [{"file": "README.md", "line": 1, "col": 2, "old": "1.0.0", "new": "2.0.0", "why": "w"}]


def test_closing_its_own_pr_drops_the_mark_so_the_fixes_come_back():
    tag = dk.digest(FIX, ("file", "old", "new"))
    open_pr = {"number": 7, "state": "open", "body": dk.PR_MARK.format(tag) + "\nbody"}
    fake = FakeGitHub(pulls=[open_pr], pr_state=dict(open_pr))
    with_fake(fake, lambda: dk.publish_pr("me/x", "a" * 40, "main", "me", [], Path(".")))
    closing = [d for a, d in fake.calls if d and d.get("state") == "closed"][0]
    assert dk.PR_MARK.format(tag) not in closing["body"]
    later = FakeGitHub(pulls=[{"number": 7, "state": "closed", "merged_at": None, "body": closing["body"]}])
    with_fake(later, lambda: dk.publish_pr("me/x", "a" * 40, "main", "me", FIX, Path(".")))
    assert "repos/me/x/pulls" in later.paths()  # a new pull request with the fixes
    assert "repos/me/x/actions/workflows/tests.yml/dispatches" in later.paths()


def test_a_pr_a_person_closed_meanwhile_keeps_its_mark():
    tag = dk.digest(FIX, ("file", "old", "new"))
    seen_open = {"number": 7, "state": "open", "body": dk.PR_MARK.format(tag)}
    fake = FakeGitHub(pulls=[seen_open], pr_state={"number": 7, "state": "closed", "body": dk.PR_MARK.format(tag)})
    with_fake(fake, lambda: dk.publish_pr("me/x", "a" * 40, "main", "me", [], Path(".")))
    assert not any(d for a, d in fake.calls if d)  # no comment, no edit


def test_closing_its_own_issue_drops_the_mark_so_the_report_comes_back():
    report = [{"kind": "paths", "file": "README.md", "line": 1, "text": "t"}]
    tag = dk.digest(report, ("file", "kind", "text"))
    mine = {"number": 3, "state": "open", "user": {"login": "github-actions[bot]"},
            "body": dk.ISSUE_MARK.format(tag) + "\nlist"}
    fake = FakeGitHub(issues=[mine])
    with_fake(fake, lambda: dk.publish_issue("me/x", "a" * 40, "me", []))
    closing = [d for a, d in fake.calls if d and d.get("state") == "closed"][0]
    later = FakeGitHub(issues=[dict(mine, state="closed", body=closing["body"])])
    with_fake(later, lambda: dk.publish_issue("me/x", "a" * 40, "me", report))
    assert f"repos/{ROOM}/issues" in later.paths()  # the same report is opened again


def head_of(fixes):
    return (f"docs: fix\n\nDocs-Keeper-Fixes: {dk.digest(fixes, ('file', 'old', 'new'))}\n"
            f"Docs-Keeper-Lines: {dk.digest(fixes, ('file', 'line', 'old', 'new'))}")


def test_unchanged_pr_gets_its_missing_checks_started():
    tag = dk.digest(FIX, ("file", "old", "new"))
    fake = FakeGitHub(pulls=[{"number": 7, "state": "open", "body": dk.PR_MARK.format(tag)}], runs=0,
                      head_msg=head_of(FIX))
    with_fake(fake, lambda: dk.publish_pr("me/x", "a" * 40, "main", "me", FIX, Path(".")))
    assert "repos/me/x/actions/workflows/tests.yml/dispatches" in fake.paths()
    assert not any(c[0][0] == "git" for c in fake.calls)  # the branch was left alone


def test_same_fix_on_another_line_rebuilds_the_pr():
    tag = dk.digest(FIX, ("file", "old", "new"))
    moved = [dict(FIX[0], line=23)]  # main fixed line 1 by hand and the same stale pin turned up on line 23
    fake = FakeGitHub(pulls=[{"number": 7, "state": "open", "body": dk.PR_MARK.format(tag)}], head_msg=head_of(FIX))
    with_fake(fake, lambda: dk.publish_pr("me/x", "a" * 40, "main", "me", moved, Path(".")))
    assert ("git", "push", "--force", "origin", dk.BRANCH) in [c[0] for c in fake.calls]


def test_unknown_mergeability_is_asked_again_before_keeping_the_pr():
    tag = dk.digest(FIX, ("file", "old", "new"))
    answers = [{"mergeable": None, "head": {"sha": "b" * 40}}, {"mergeable": True, "head": {"sha": "b" * 40}}]

    class Slow(FakeGitHub):
        @property
        def pr_state(self):
            return answers.pop(0) if len(answers) > 1 else answers[0]

        @pr_state.setter
        def pr_state(self, value):
            pass

    fake = Slow(pulls=[{"number": 7, "state": "open", "body": dk.PR_MARK.format(tag)}], head_msg=head_of(FIX))
    old_sleep = dk.time.sleep
    dk.time.sleep = lambda s: None
    try:
        with_fake(fake, lambda: dk.publish_pr("me/x", "a" * 40, "main", "me", FIX, Path(".")))
    finally:
        dk.time.sleep = old_sleep
    assert not any(c[0][0] == "git" for c in fake.calls)  # it waited for GitHub's answer and kept the clean PR
    assert fake.paths().count("repos/me/x/pulls/7") == 2  # it asked again after the null


def test_pr_whose_head_has_other_fixes_is_rebuilt():
    tag = dk.digest(FIX, ("file", "old", "new"))
    fake = FakeGitHub(pulls=[{"number": 7, "state": "open", "body": dk.PR_MARK.format(tag)}],
                      head_msg="docs: fix\n\nDocs-Keeper-Fixes: 000000000000")  # an update that stopped half-way
    with_fake(fake, lambda: dk.publish_pr("me/x", "a" * 40, "main", "me", FIX, Path(".")))
    assert ("git", "push", "--force", "origin", dk.BRANCH) in [c[0] for c in fake.calls]


def test_an_issue_a_person_closed_meanwhile_keeps_its_mark():
    mine = {"number": 3, "state": "open", "user": {"login": "github-actions[bot]"}, "body": dk.ISSUE_MARK.format("ab")}
    fake = FakeGitHub(issues=[mine], issue_state=dict(mine, state="closed"))
    with_fake(fake, lambda: dk.publish_issue("me/x", "a" * 40, "me", []))
    assert not any(d for a, d in fake.calls if d)


def test_conflicted_pr_is_rebuilt_even_with_the_same_fixes():
    tag = dk.digest(FIX, ("file", "old", "new"))
    fake = FakeGitHub(pulls=[{"number": 7, "state": "open", "body": dk.PR_MARK.format(tag)}],
                      pr_state={"mergeable": False, "head": {"sha": "b" * 40}})
    with_fake(fake, lambda: dk.publish_pr("me/x", "a" * 40, "main", "me", FIX, Path(".")))
    assert ("git", "push", "--force", "origin", dk.BRANCH) in [c[0] for c in fake.calls]


def test_report_issue_ignores_issues_the_keeper_did_not_open():
    report = [{"kind": "paths", "file": "README.md", "line": 1, "text": "t"}]
    someone = {"number": 3, "state": "open", "user": {"login": "someone"}, "body": "my own issue"}
    fake = FakeGitHub(issues=[someone])
    with_fake(fake, lambda: dk.publish_issue("me/x", "a" * 40, "me", []))
    assert len(fake.calls) == 1  # nothing to close: it isn't the keeper's
    with_fake(fake, lambda: dk.publish_issue("me/x", "a" * 40, "me", report))
    assert f"repos/{ROOM}/issues" in fake.paths()  # a new report, the person's issue untouched
    assert f"repos/{ROOM}/issues/3" not in fake.paths()


def test_busy_files_pages_open_prs_and_only_skips_the_keepers_own():
    own = {"number": 1, "head": {"ref": dk.BRANCH, "repo": {"full_name": "me/x"}}}
    fork = {"number": 2, "head": {"ref": dk.BRANCH, "repo": {"full_name": "them/x"}}}
    page1 = [own, fork] + [{"number": 100 + i, "head": {"ref": f"b{i}", "repo": None}} for i in range(98)]
    page2 = [{"number": 9, "head": {"ref": "late", "repo": {"full_name": "me/x"}}}]
    files = {1: [{"filename": "OWN.md"}], 2: [{"filename": "FORK.md"}],
             9: [{"filename": "docs/LATE.md", "previous_filename": "LATE.md"}]}

    def fake(path, data=None):
        if "pulls?state=open" in path:
            return page1 if path.endswith("page=1") else page2 if path.endswith("page=2") else []
        return files.get(int(path.split("/pulls/")[1].split("/")[0]), []) if path.endswith("page=1") else []

    old = dk.gh
    dk.gh = fake
    try:
        busy = dk.busy_files("me/x")
    finally:
        dk.gh = old
    assert busy == {"FORK.md": 2, "docs/LATE.md": 9, "LATE.md": 9}  # a move keeps the old path busy too


def test_main_check_reads_the_repo_config():
    files = {"package.json": '{"version": "2.0.0"}', "README.md": "x@1.0.0\n",
             ".github/docs-keeper.json": json.dumps({"versions": [{"source": "package.json",
                                                                    "patterns": [r"x@(\d+\.\d+\.\d+)"]}]})}
    root, _ = make(files, {})
    out = root / "out.json"
    dk.main(["check", "--root", str(root), "--out", str(out)])
    assert [f["new"] for f in json.loads(out.read_text(encoding="utf-8"))["fixes"]] == ["2.0.0"]
    shutil.rmtree(root)


def test_config_files_in_this_repo_load():
    cfg = HERE.parent / ".github" / "docs-keeper.json"
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["docs"] and isinstance(data["versions"], list)
    for rule in data["versions"]:
        assert dk.read_version(HERE.parent, rule["source"]), rule["source"]


def test_a_pr_pushed_before_the_bots_app_is_pushed_again_by_the_app():
    tag = dk.digest(FIX, ("file", "old", "new"))
    pr = [{"number": 7, "state": "open", "body": dk.PR_MARK.format(tag)}]
    dk.os.environ["KEEPER_BOT_LOGIN"] = "connabyss-bots[bot]"
    try:
        old = FakeGitHub(pulls=pr, head_msg=head_of(FIX))  # same fixes, pushed with the workflow token
        with_fake(old, lambda: dk.publish_pr("me/x", "a" * 40, "main", "me", FIX, Path(".")))
        mine = FakeGitHub(pulls=pr, head_msg=head_of(FIX) + "\nDocs-Keeper-By: connabyss-bots[bot]")
        with_fake(mine, lambda: dk.publish_pr("me/x", "a" * 40, "main", "me", FIX, Path(".")))
    finally:
        del dk.os.environ["KEEPER_BOT_LOGIN"]
    pushed = [c[0] for c in old.calls]
    assert ("git", "push", "--force", "origin", dk.BRANCH) in pushed  # the app's push starts the PR's checks
    assert ("git", "config", "user.name", "connabyss-bots[bot]") in pushed
    assert not any(c[0][0] == "git" for c in mine.calls)  # already the app's: left alone


def test_the_apps_report_stays_its_own_after_falling_back_to_the_workflow_token():
    mine = {"number": 3, "state": "open", "user": {"login": "connabyss-bots[bot]", "type": "Bot"},
            "body": dk.ISSUE_MARK.format("ab") + "\nlist"}
    fake = FakeGitHub(issues=[mine])  # no KEEPER_BOT_LOGIN: the app's key is gone, the workflow token publishes
    with_fake(fake, lambda: dk.publish_issue("me/x", "a" * 40, "me", []))
    assert any(d and d.get("state") == "closed" for a, d in fake.calls)  # not left open, not duplicated


def test_changed_sections_names_what_moved_and_skips_code_block_headings():
    old = "# X\nintro\n## Install\n```\n# not a heading\npip install x\n```\n## Use\nrun it\n## Gone\nbye\n"
    new = "# X\nintro\n## Install\n```\n# not a heading\npip install x==2\n```\n## Use\nrun it\n## New\nhi\n"
    assert dk.changed_sections(old, new) == ["Install", "New", "Gone (taken out)"]
    assert dk.changed_sections(old, old) == []


def _git(root, *args):
    dk.subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True,
                      capture_output=True)


def test_a_translation_behind_the_english_readme_is_listed_with_its_changed_sections():
    # CH 12-11: our translations were short summaries and nothing said when they fell behind the English README
    root, _ = make({"README.md": "# X\n## Install\npip install x\n## Use\nrun it\n"}, {})
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "one")
    first = dk.subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
    (root / "docs/i18n").mkdir(parents=True)
    (root / "docs/i18n/README.es.md").write_text(f"# X\n<!-- en-readme: {first} -->\n", encoding="utf-8")
    (root / "docs/i18n/README.id.md").write_text("# X, no stamp: not tracked\n", encoding="utf-8")
    (root / "docs/i18n/README.ja.md").write_text("# X\n<!-- en-readme: 0123456 -->\n", encoding="utf-8")
    assert [t["code"] for t in dk.check_translations(root)] == ["ja"]  # es matches; ja names no real commit
    (root / "README.md").write_text("# X\n## Install\npipx install x\n## Use\nrun it\n", encoding="utf-8")
    got = {t["code"]: t for t in dk.check_translations(root)}
    assert got["es"]["sections"] == ["Install"] and got["es"]["since"] == first and "id" not in got
    assert "can't be found" in got["ja"]["sections"][0] and got["ja"]["lost"]


def test_translation_issues_open_a_few_per_run_edit_in_place_close_when_done_and_keep_a_persons_close():
    items = [{"code": c, "file": f"docs/i18n/README.{c}.md", "since": "a" * 40, "sections": ["Install"]}
             for c in ("es", "ja", "ko", "vi")]
    mark = dk.translation_body(items[3], "me/x", "b" * 40).split("\n", 1)[0]
    bot = {"login": "github-actions[bot]"}
    fake = FakeGitHub(issues=[
        {"number": 1, "state": "open", "user": bot, "body": "<!-- docs-keeper-i18n es old -->\nold list"},
        {"number": 2, "state": "open", "user": bot, "body": "<!-- docs-keeper-i18n pt-BR x -->\nlist"},
        {"number": 3, "state": "closed", "user": bot, "body": mark + "\nlist"}])
    old = dk.gh
    dk.gh = fake
    try:
        dk.publish_translations("me/x", "b" * 40, items)
    finally:
        dk.gh = old
    calls = [(a[0], d) for a, d in fake.calls if d]
    titles = [d["title"] for path, d in calls if path == "repos/me/x/issues"]
    assert titles == ["Bring the Japanese README up to date (1 section)", "Bring the Korean README up to date (1 section)"]
    assert any(path == "repos/me/x/issues/1" and "Install" in d.get("body", "") for path, d in calls)  # edited
    assert any(path == "repos/me/x/issues/2" and d.get("state") == "closed" for path, d in calls)  # pt-BR caught up
    assert not any("Vietnamese" in d.get("title", "") for path, d in calls)  # a person closed this exact list


def test_a_translation_issue_the_keeper_closed_itself_comes_back_when_the_same_section_changes_again():
    # CodeRabbit on bite PR 421: the keeper's own close kept the list mark, so the next time the same section
    # changed it read its own close as a person's and never reopened the task
    item = {"code": "es", "file": "docs/i18n/README.es.md", "since": "a" * 40, "sections": ["Install"]}
    body = dk.translation_body(item, "me/x", "b" * 40)
    bot = {"login": "github-actions[bot]"}
    fake = FakeGitHub(issues=[{"number": 5, "state": "open", "user": bot, "body": body}])
    old = dk.gh
    dk.gh = fake
    try:
        dk.publish_translations("me/x", "c" * 40, [])  # caught up: the keeper closes it
        closed = next(d for a, d in fake.calls if d and d.get("state") == "closed")
        fake.issues = [{"number": 5, "state": "closed", "user": bot, "body": closed["body"]}]
        fake.calls.clear()
        dk.publish_translations("me/x", "d" * 40, [dict(item, since="c" * 40)])  # Install changed again
    finally:
        dk.gh = old
    assert any(a[0] == "repos/me/x/issues" and d and d.get("title", "").startswith("Bring the Spanish README up to date")
               for a, d in fake.calls)


def test_a_long_fence_holding_a_short_one_is_one_code_block():
    # CodeRabbit on trawl PR 168: a ```` block holding a ``` line and then "# sample" closed early
    text = "## Use\n````\n```\n# sample\n```\n````\nafter\n"
    assert list(dk.sections(text)) == ["", "Use"]


def test_an_open_translation_issue_gets_the_newest_compare_link_and_stamp_even_when_the_list_is_the_same():
    item = {"code": "es", "file": "docs/i18n/README.es.md", "since": "a" * 40, "sections": ["Install"]}
    bot = {"login": "github-actions[bot]"}
    fake = FakeGitHub(issues=[{"number": 5, "state": "open", "user": bot,
                               "body": dk.translation_body(item, "me/x", "b" * 40)}])
    old = dk.gh
    dk.gh = fake
    try:
        dk.publish_translations("me/x", "c" * 40, [item])
    finally:
        dk.gh = old
    edits = [d for a, d in fake.calls if a[0] == "repos/me/x/issues/5" and d and "body" in d]
    assert edits and "c" * 40 in edits[0]["body"] and "b" * 40 not in edits[0]["body"]
    assert not any(a[0] == "repos/me/x/issues" and d for a, d in fake.calls)  # no second issue


def test_translation_issues_are_read_past_the_first_hundred():
    seen = []

    def gh(*args, data=None):
        seen.append(args[0])
        if "labels=translation" in args[0]:
            return [{"number": n, "state": "closed", "user": {}, "body": ""} for n in range(100)] \
                if "page=1&" in args[0] else []
        return {}
    old = dk.gh
    dk.gh = gh
    try:
        dk.publish_translations("me/x", "c" * 40, [])
    finally:
        dk.gh = old
    assert any("page=2&" in s for s in seen)


def test_a_translation_issue_a_person_closed_after_the_list_was_read_keeps_its_mark():
    mark = "<!-- docs-keeper-i18n vi abc123 -->"
    calls = []

    def gh(*args, data=None):
        calls.append((args, data))
        if "labels=translation" in args[0]:
            return [{"number": 5, "state": "open", "user": {"type": "Bot"}, "body": mark + "\nlist"}]
        if args[0] == "repos/me/x/issues/5" and len(args) == 1:
            return {"number": 5, "state": "closed"}  # closed by a person a moment ago
        return {}
    old = dk.gh
    dk.gh = gh
    try:
        dk.publish_translations("me/x", "c" * 40, [])
    finally:
        dk.gh = old
    assert not any(d for a, d in calls if a[0] == "repos/me/x/issues/5" and d)  # no close, no mark swap
    assert not any(a[0].endswith("/comments") for a, d in calls)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"docs keeper: {len(tests)} tests passed")


def test_the_report_issue_the_bots_app_opened_is_still_its_own(monkeypatch):
    monkeypatch.setenv("KEEPER_BOT_LOGIN", "connabyss-bots[bot]")
    mine = {"number": 3, "state": "open", "user": {"login": "connabyss-bots[bot]"},
            "body": dk.ISSUE_MARK.format("ab") + "\nlist"}
    fake = FakeGitHub(issues=[mine])
    with_fake(fake, lambda: dk.publish_issue("me/x", "a" * 40, "me", []))
    assert any(d and d.get("state") == "closed" for a, d in fake.calls)  # nothing left to report: it closes its own


def test_the_report_for_the_maintainer_lives_in_the_robot_room_one_per_repo():
    # 12-14 sweep: the report was a public issue a stranger can't act on. It goes to the private room now, and bite's
    # report never closes or edits trawl's there.
    report = [{"kind": "paths", "file": "README.md", "line": 1, "text": "t"}]
    trawls = {"number": 3, "state": "open", "user": {"login": "github-actions[bot]"},
              "body": dk.ISSUE_MARK.format("ab") + "\n" + dk.repo_mark("me/trawl")}
    fake = FakeGitHub(issues=[trawls])
    with_fake(fake, lambda: dk.publish_issue("me/x", "a" * 40, "me", []))
    assert len(fake.calls) == 1  # trawl's open report isn't bite's to close
    with_fake(fake, lambda: dk.publish_issue("me/x", "a" * 40, "me", report))
    assert not [p for p in fake.paths() if p.startswith("repos/me/")]  # nothing touches the public repo
    made = [d for a, d in fake.calls if a[0] == f"repos/{ROOM}/issues" and d]
    assert len(made) == 1 and made[0]["title"].endswith("(x)") and dk.repo_mark("me/x") in made[0]["body"]
    assert f"repos/{ROOM}/issues/3" not in fake.paths()  # trawl's report left alone


def test_no_room_token_fails_loudly_and_files_nothing_in_public(monkeypatch):
    monkeypatch.delenv("ROOM_TOKEN", raising=False)
    public = []
    old = dk.gh
    dk.gh = lambda *a, **k: public.append(a)
    try:
        with pytest.raises(RuntimeError, match="never filed in a public repo"):
            dk.publish_issue("me/x", "a" * 40, "me", [{"kind": "paths", "file": "R.md", "line": 1, "text": "t"}])
    finally:
        dk.gh = old
    assert public == []


def test_a_translation_issue_reads_plainly_for_someone_who_isnt_a_coder():
    # CH 12-14 on bite 483: "seems kinda confusing". No "hidden line", no "newest English commit", no robot name;
    # the payoff leads, the old English version is a real page, and the last line says what the issue does itself
    item = {"code": "es", "file": "docs/i18n/README.es.md", "since": "a" * 40, "sections": ["Install", "Use"]}
    body = dk.translation_body(item, "me/x", "b" * 40)
    for old in ("hidden line", "newest English commit", "what it said then", "Docs Keeper"):
        assert old not in body, old
    assert dk.translation_title("es", 2) == "Bring the Spanish README up to date (2 sections)"
    assert dk.translation_title("es", 1) == "Bring the Spanish README up to date (1 section)"
    assert "[the old English version](https://github.com/me/x/blob/" + "a" * 40 + "/README.md)" in body
    assert "(compare it with [README.md](https://github.com/me/x/blob/main/README.md) to see what changed)" in body
    assert "replace the line that starts with `<!-- en-readme:` with this line: `<!-- en-readme: " + "b" * 40 in body
    assert "This issue updates itself and closes on its own once the translation is caught up." in body


def test_every_translation_issue_link_points_at_the_readme_only():
    # CH 12-14: "what it said then" opened a whole-repo compare (53 commits, 119 files); a translator wants the
    # README. A compare page can't be cut down to one file (its #diff- anchor isn't there on a big compare), so none.
    item = {"code": "es", "file": "docs/i18n/README.es.md", "since": "a" * 40, "sections": ["Install"]}
    links = re.findall(r"\]\((https://[^)]+)\)", dk.translation_body(item, "me/x", "b" * 40))
    assert links and all(u.endswith(("/README.md", "/README.es.md")) for u in links), links
    assert not any("/compare/" in u or "/commit/" in u for u in links)


def test_a_translation_naming_a_lost_english_version_gets_no_broken_old_version_link():
    item = {"code": "ja", "file": "docs/i18n/README.ja.md", "since": "f" * 40, "lost": True,
            "sections": ["(the English version this translation names can't be found, so check the whole file)"]}
    body = dk.translation_body(item, "me/x", "b" * 40)
    assert "old English version" not in body and "f" * 40 not in body
    assert "update `docs/i18n/README.ja.md` to match it" in body


def test_an_open_translation_issue_gets_the_new_plain_title():
    item = {"code": "es", "file": "docs/i18n/README.es.md", "since": "a" * 40, "sections": ["Install"]}
    bot = {"login": "github-actions[bot]"}
    fake = FakeGitHub(issues=[{"number": 5, "state": "open", "user": bot, "title": "Update the Spanish README: 1 section changed",
                               "body": dk.translation_body(item, "me/x", "b" * 40)}])
    old = dk.gh
    dk.gh = fake
    try:
        dk.publish_translations("me/x", "b" * 40, [item])
    finally:
        dk.gh = old
    edits = [d for a, d in fake.calls if a[0] == "repos/me/x/issues/5" and d]
    assert edits and edits[0]["title"] == "Bring the Spanish README up to date (1 section)"
