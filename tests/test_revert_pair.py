"""A pull request that holds a commit and its revert (issue #339).

Neither change reaches the merge, but the free pass checked each commit on its own: the revert re-added the test its
target removed and was flagged as "ITS TESTS DIDN'T NOTICE", turning the check red for a pull request whose net
change is fine. The revert is now paired with its target and skipped; the target keeps its "reverted on purpose".
"""

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import recent  # noqa: E402

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]


def project(steps: list) -> Path:
    """A git repo with one commit per (subject, {file: text or None to delete}). Returns its folder."""
    root = Path(tempfile.mkdtemp(prefix="bite_revert_test_"))
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    for subject, files in steps:
        for name, text in files.items():
            if text is None:
                (root / name).unlink()
            else:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(text, encoding="utf-8", newline="\n")
        subprocess.run([*GIT, "add", "-A"], cwd=root, check=True)
        subprocess.run([*GIT, "commit", "-q", "-m", subject], cwd=root, check=True)
    return root


def test_a_revert_of_a_commit_in_the_run_is_paired():
    # git writes "This reverts commit <sha>." into the body, which is what the run reads.
    root = project([("Start", {"shop.py": "def total(p):\n    return sum(p)\n",
                               "tests/test_shop.py": "def test_total():\n    assert 1 + 1 == 2\n\n\ndef test_more():\n    assert 2 + 2 == 4\n"}),
                    ("Fix totals", {"shop.py": "def total(p):\n    return round(sum(p), 2)\n",
                                    "tests/test_shop.py": "def test_total():\n    assert 1 + 1 == 2\n"})])
    head = subprocess.run([*GIT, "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run([*GIT, "revert", "--no-edit", head], cwd=root, check=True, capture_output=True)

    cs = recent.commits(root, 10)
    for c in cs:
        c["code"] = ["shop.py", "tests/test_shop.py"]
    pairs = recent.reverts_in_run(cs, root)
    revert, target = cs[0], cs[1]
    assert revert["subject"].startswith("Revert")
    assert pairs == {revert["sha"]: target["sha"]}

    kind, label, text = recent.say({"sha": revert["sha"], "subject": revert["subject"],
                                    "undo": "reverts a commit in this run", "reverts": target["sha"]})
    assert kind == "skip" and "reverts a commit here" in label
    assert target["sha"][:8] in text and "keeps neither" in text


def test_a_revert_over_other_files_is_not_paired():
    cs = [{"sha": "b" * 40, "body": "This reverts commit " + "a" * 40 + ".", "code": ["shop.py"]},
          {"sha": "a" * 40, "body": "", "code": ["other.py"]}]
    assert recent.reverts_in_run(cs) == {}


def test_a_revert_of_a_commit_outside_the_run_is_not_paired():
    # A revert of something merged before this pull request: nothing in the run nets it out.
    cs = [{"sha": "b" * 40, "body": "This reverts commit " + "c" * 40 + ".", "code": ["shop.py"]},
          {"sha": "a" * 40, "body": "", "code": ["shop.py"]}]
    assert recent.reverts_in_run(cs) == {}


def test_a_plain_commit_is_not_paired():
    cs = [{"sha": "b" * 40, "body": "Fixes it properly.", "code": ["shop.py"]},
          {"sha": "a" * 40, "body": "", "code": ["shop.py"]}]
    assert recent.reverts_in_run(cs) == {}


def test_a_short_target_sha_is_resolved():
    cs = [{"sha": "b" * 40, "body": "This reverts commit " + "a" * 12, "code": ["shop.py"]},
          {"sha": "a" * 40, "body": "", "code": ["shop.py"]}]
    assert recent.reverts_in_run(cs) == {"b" * 40: "a" * 40}


def test_a_revert_of_a_revert_stays_checked():
    # A, B (reverts A), D (a test-only commit), C (reverts B). C puts A's code back, so it reaches the merge:
    # B nets out against A, but C must stay in the free checks, or a test D added could fail at HEAD unseen.
    root = project([("Start", {"shop.py": "def total(p):\n    return sum(p)\n",
                               "tests/test_shop.py": "def test_total():\n    assert 1 + 1 == 2\n"}),
                    ("Round totals", {"shop.py": "def total(p):\n    return round(sum(p), 2)\n"})])

    def git(*args):
        return subprocess.run([*GIT, *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()

    a = git("rev-parse", "HEAD")
    git("revert", "--no-edit", a)
    b = git("rev-parse", "HEAD")
    (root / "tests" / "test_more.py").write_text("def test_more():\n    assert 2 + 2 == 4\n", encoding="utf-8", newline="\n")
    git("add", "-A")
    git("commit", "-q", "-m", "Test more")
    git("revert", "--no-edit", b)
    c = git("rev-parse", "HEAD")

    cs = recent.commits(root, 10)
    for commit in cs:
        commit["code"] = ["tests/test_more.py"] if commit["subject"] == "Test more" else ["shop.py"]
    pairs = recent.reverts_in_run(cs, root)
    assert pairs == {b: a}
    assert c not in pairs


def test_a_revert_of_a_revert_from_outside_the_run_is_not_paired():
    # B reverts something merged earlier; C reverts B. Neither nets out against a commit in this run.
    cs = [{"sha": "c" * 40, "body": "This reverts commit " + "b" * 40 + ".", "code": ["shop.py"]},
          {"sha": "b" * 40, "body": "This reverts commit " + "f" * 40 + ".", "code": ["shop.py"]}]
    assert recent.reverts_in_run(cs) == {}


def test_a_revert_with_an_extra_edit_stays_checked():
    # git revert --no-commit, one more line, then commit: the body still says "This reverts commit <sha>" and the
    # files match, but the extra line reaches the merge, so the commit must not be skipped.
    root = project([("Start", {"shop.py": "def total(p):\n    return sum(p)\n",
                               "tests/test_shop.py": "def test_total():\n    assert 1 + 1 == 2\n"}),
                    ("Round totals", {"shop.py": "def total(p):\n    return round(sum(p), 2)\n"})])

    def git(*args):
        return subprocess.run([*GIT, *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()

    target = git("rev-parse", "HEAD")
    git("revert", "--no-commit", target)
    (root / "shop.py").write_text("def total(p):\n    return sum(p) + 1\n", encoding="utf-8", newline="\n")
    git("add", "-A")
    git("commit", "-q", "-m", f'Revert "Round totals"\n\nThis reverts commit {target}.')

    cs = recent.commits(root, 10)
    for commit in cs:
        commit["code"] = ["shop.py"]
    assert recent.REVERTS.search(cs[0]["body"])
    assert recent.reverts_in_run(cs, root) == {}
    assert not recent.nets_out(root, cs[0]["sha"], target)


def test_an_exact_revert_nets_out_and_a_first_commit_does_not():
    root = project([("Start", {"shop.py": "def total(p):\n    return sum(p)\n"}),
                    ("Round totals", {"shop.py": "def total(p):\n    return round(sum(p), 2)\n"})])

    def git(*args):
        return subprocess.run([*GIT, *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()

    target = git("rev-parse", "HEAD")
    first = git("rev-parse", "HEAD^")
    git("revert", "--no-edit", target)
    revert = git("rev-parse", "HEAD")
    assert recent.nets_out(root, revert, target)
    assert not recent.nets_out(root, revert, first)  # the first commit has no parent to compare with



def _revert_with_extra_edit(name: str) -> Path:
    """Round totals in name, then a "Revert" that also adds a TAX line to it. Returns the repo's folder."""
    root = project([("Start", {name: "def total(p):\n    return sum(p)\n"}),
                    ("Round totals", {name: "def total(p):\n    return round(sum(p), 2)\n"})])

    def git(*args):
        return subprocess.run([*GIT, *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()

    a = git("rev-parse", "HEAD")
    git("revert", "--no-commit", a)
    (root / name).write_text("def total(p):\n    return sum(p)\n\n\nTAX = 0.2\n", encoding="utf-8", newline="\n")
    git("add", "-A")
    git("commit", "-q", "-m", f"Revert \"Round totals\"\n\nThis reverts commit {a}.")
    return root


def test_a_file_name_with_a_leading_space_is_compared_as_it_is():
    # Stripped to "shop.py", the name points at no file, git sees no difference, and the extra edit was skipped.
    root = _revert_with_extra_edit(" shop.py")
    cs = recent.commits(root, 10)
    for commit in cs:
        commit["code"] = [" shop.py"]
    assert recent.reverts_in_run(cs, root) == {}


def test_a_comparison_git_cannot_start_keeps_the_revert_checked(monkeypatch):
    # Too many paths for one command line: git never starts (OSError). The run goes on and the revert stays checked.
    root = project([("Start", {"shop.py": "def total(p):\n    return sum(p)\n"}),
                    ("Round totals", {"shop.py": "def total(p):\n    return round(sum(p), 2)\n"})])
    head = subprocess.run([*GIT, "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run([*GIT, "revert", "--no-edit", head], cwd=root, check=True, capture_output=True)
    cs = recent.commits(root, 10)
    for commit in cs:
        commit["code"] = ["shop.py"]
    assert len(recent.reverts_in_run(cs, root)) == 1  # an exact undo pairs when git runs

    real = recent.repo.git

    def no_room(root_, *args, **kw):
        if "diff" in args and "--quiet" in args:
            raise OSError(7, "Argument list too long")
        return real(root_, *args, **kw)

    monkeypatch.setattr(recent.repo, "git", no_room)
    assert recent.reverts_in_run(cs, root) == {}


def test_a_file_name_like_a_pattern_is_compared_as_that_file():
    # "a[1].py" read as a pattern also matches "a1.py", which changed in between: the exact undo would look inexact.
    root = project([("Start", {"a[1].py": "X = 1\n", "a1.py": "Y = 1\n"}),
                    ("Change X", {"a[1].py": "X = 2\n"}),
                    ("Change Y", {"a1.py": "Y = 2\n"})])

    def git(*args):
        return subprocess.run([*GIT, *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()

    a = git("rev-parse", "HEAD~1")
    git("revert", "--no-edit", a)
    cs = recent.commits(root, 10)
    for commit in cs:
        commit["code"] = ["a1.py"] if commit["subject"] == "Change Y" else ["a[1].py"]
    assert recent.reverts_in_run(cs, root) == {cs[0]["sha"]: a}
