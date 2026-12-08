"""Runs the pull request check's own script from action.yml with a stand-in `bite`, so the check's color is tested
against what the comment says. Needs bash and git; no network."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).parent.parent
BASH = shutil.which("bash")


def action_script():
    lines = (KIT / "action.yml").read_text(encoding="utf-8").splitlines()
    start = max(i for i, ln in enumerate(lines) if ln.strip() == "run: |") + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("    - ")), len(lines))  # the next step
    return "\n".join(ln[8:] for ln in lines[start:end])


def run_check(tmp_path, heading, report=False, wrote=False, comment=False, existing="", lookup_fails=False, extra="", dispatch=False, at_main=False):
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True).stdout.strip()  # noqa: E731
    git("init", "-q")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "base")
    base = git("rev-parse", "HEAD")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "change")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "bite.py").write_text(
        "import pathlib\n"
        "p = pathlib.Path('bite_proof'); p.mkdir(exist_ok=True)\n"
        f"(p / 'COMMENT.md').write_text('<!-- bite-check -->\\n### {heading}\\n\\n{extra}\\n', encoding='utf-8')\n"
        + ("(p / 'FREE_REPORT.md').write_text('gap', encoding='utf-8')\n" if report else "")
        + ("(p / 'missing_tests').mkdir(); (p / 'missing_tests' / 'test_bite_claim.py').write_text('x')\n" if wrote else ""))
    (fake / "bite").write_text(f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "{(fake / "bite.py").as_posix()}"\n')
    (fake / "bite").chmod(0o755)
    # a stand-in gh: lists `existing` as the bite-check comment's id and logs every call
    calls = tmp_path / "gh_calls.txt"
    answer = "exit 1" if lookup_fails else f'echo "{existing}"'
    (fake / "gh").write_text(f'#!/bin/sh\necho "$*" >> "{calls.as_posix()}"\n'
                             f'case "$*" in *--jq*) {answer};; esac\n')
    (fake / "gh").chmod(0o755)
    if dispatch:  # started by name on a branch: no pull request, so no base; the branch left main at `base`
        git("update-ref", "refs/remotes/origin/main", "HEAD" if at_main else base)
    env = dict(os.environ, PATH=f"{fake}{os.pathsep}{os.environ['PATH']}", BASE="" if dispatch else base,
               EVENT="workflow_dispatch" if dispatch else "pull_request", DEFAULT="main", BADGE_BRANCH="", MAX="20", ARGS="", FAIL="true",
               COMMENT="true" if comment else "false", PR="1", GITHUB_REPOSITORY="o/r", GITHUB_STEP_SUMMARY=str(tmp_path / "summary.md"),
               GITHUB_OUTPUT=str(tmp_path / "output.txt"))
    return subprocess.run([BASH, "-e", "-o", "pipefail", "-c", action_script()], cwd=repo, env=env,
                          capture_output=True, text=True)


@pytest.mark.skipif(not BASH or os.name == "nt", reason="needs bash (the check runs on Linux)")
def test_tests_already_failing_turn_the_check_red(tmp_path):
    r = run_check(tmp_path, "❌ Bite: your tests already fail")
    assert r.returncode == 1 and "couldn't check it" in r.stdout


@pytest.mark.skipif(not BASH or os.name == "nt", reason="needs bash (the check runs on Linux)")
def test_a_green_comment_keeps_the_check_green(tmp_path):
    r = run_check(tmp_path, "✅ Bite-proof. Nice work.")
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.skipif(not BASH or os.name == "nt", reason="needs bash (the check runs on Linux)")
def test_a_gap_still_turns_the_check_red(tmp_path):
    r = run_check(tmp_path, "⚠️ Bite: no test noticed 1 change", report=True)
    assert r.returncode == 1 and "isn't guarded" in r.stdout


@pytest.mark.skipif(not BASH or os.name == "nt", reason="needs bash (the check runs on Linux)")
def test_write_tests_without_a_key_runs_the_free_check_only(tmp_path, monkeypatch):
    monkeypatch.setenv("WRITE", "true")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = run_check(tmp_path, "✅ Bite-proof. Nice work.")
    assert r.returncode == 0 and "no anthropic-api-key" in r.stdout, r.stdout + r.stderr


@pytest.mark.skipif(not BASH or os.name == "nt", reason="needs bash (the check runs on Linux)")
def test_a_written_test_is_flagged_for_the_download_and_the_check_stays_red(tmp_path):
    r = run_check(tmp_path, "⚠️ Bite: no test noticed 1 change", report=True, wrote=True)
    assert r.returncode == 1 and "tests=true" in (tmp_path / "output.txt").read_text()


def test_the_download_step_runs_after_a_red_check():
    yaml = pytest.importorskip("yaml")
    steps = yaml.safe_load((KIT / "action.yml").read_text(encoding="utf-8"))["runs"]["steps"]
    up = steps[-1]
    assert up["uses"].startswith("actions/upload-artifact@") and "steps.bite.outputs.tests == 'true'" in up["if"]
    assert up["with"]["path"] == "bite_proof/missing_tests/" and "always()" in up["if"]


@pytest.mark.skipif(not BASH or os.name == "nt", reason="needs bash (the check runs on Linux)")
def test_no_written_test_means_no_download(tmp_path):
    r = run_check(tmp_path, "⚠️ Bite: no test noticed 1 change", report=True)
    assert r.returncode == 1 and not (tmp_path / "output.txt").exists()


def test_descriptions_hold_no_expressions():
    # GitHub reads ${{ }} even inside an input's description, and only github.* works in action.yml: one line
    # mentioning secrets.X there stops the action from loading at all.
    text = (KIT / "action.yml").read_text(encoding="utf-8")
    yaml = pytest.importorskip("yaml")
    assert yaml.safe_load(text)["inputs"]["write-tests"]["default"] == "false"
    assert not [ln for ln in text.splitlines() if ln.strip().startswith("description:") and "${{" in ln]


def test_marketplace_description_reads_cleanly():
    # The Marketplace listing showed "each commit s code change": it dropped the apostrophe. Keep the line free of
    # apostrophes, ending in a period, and within the 125 characters the listing shows.
    yaml = pytest.importorskip("yaml")
    line = yaml.safe_load((KIT / "action.yml").read_text(encoding="utf-8"))["description"]
    assert "'" not in line and "\u2019" not in line
    assert line.endswith(".") and len(line) <= 125


def test_readme_links_work_on_pypi():
    # PyPI shows the README too, but not the repo's files: a relative image or link there is broken.
    import re
    text = (KIT / "README.md").read_text(encoding="utf-8")
    relative = [t for t in re.findall(r'(?:src|srcset)="([^"]+)"|\]\(([^)]+)\)', text) for t in t if t
                and not t.startswith(("http://", "https://", "#", "mailto:"))]
    assert relative == []


@pytest.mark.skipif(not BASH or os.name == "nt", reason="needs bash (the check runs on Linux)")
def test_nothing_to_check_posts_no_new_comment_but_updates_an_old_one(tmp_path):
    # the real heading carries Bite's avatar before the emoji
    heading = '<img src="bite-avatar.png" alt="Bite"> ➖ Bite: nothing here to check'
    no_code = "No commit in this pull request changed code: only docs, settings or tests."
    r = run_check(tmp_path / "a", heading, comment=True, extra=no_code)
    calls = (tmp_path / "a" / "gh_calls.txt").read_text()
    assert r.returncode == 0 and "nothing here to check, so no comment" in r.stdout
    assert "-X PATCH" not in calls and "-F body" not in calls  # it only looked
    old = run_check(tmp_path / "b", heading, comment=True, existing="42", extra=no_code)
    assert old.returncode == 0 and "-X PATCH repos/o/r/issues/comments/42" in (tmp_path / "b" / "gh_calls.txt").read_text()
    news = run_check(tmp_path / "c", "✅ Bite-proof. Nice work.", comment=True)
    assert news.returncode == 0 and "issues/1/comments -F body" in (tmp_path / "c" / "gh_calls.txt").read_text()
    # code Bite couldn't check (say TypeScript under Python tests) keeps its comment, so the reason stays visible
    skipped = run_check(tmp_path / "d", heading, comment=True, extra="Bite skipped every commit here. Each one says why.")
    assert skipped.returncode == 0 and "issues/1/comments -F body" in (tmp_path / "d" / "gh_calls.txt").read_text()
    # Bite looked only at the newest commits: older ones may have changed code, so the comment still says so
    part = run_check(tmp_path / "e", heading, comment=True,
                     extra=no_code + "\\n\\nBite looked at the newest 40 of this pull request\\'s 55 commits.")  # escaped for the fake
    assert part.returncode == 0 and "issues/1/comments -F body" in (tmp_path / "e" / "gh_calls.txt").read_text()


@pytest.mark.skipif(not BASH or os.name == "nt", reason="needs bash (the check runs on Linux)")
def test_a_failed_comment_lookup_warns_and_keeps_the_check_result(tmp_path):
    r = run_check(tmp_path, "✅ Bite-proof. Nice work.", comment=True, lookup_fails=True)
    calls = (tmp_path / "gh_calls.txt").read_text()
    assert r.returncode == 0 and "couldn't read the pull request's comments" in r.stdout
    assert "-X PATCH" not in calls and "-F body" not in calls


@pytest.mark.skipif(not BASH or os.name == "nt", reason="needs bash (the check runs on Linux)")
def test_started_by_name_checks_the_branch_since_main_and_posts_no_comment(tmp_path):
    r = run_check(tmp_path, "✅ Bite-proof", comment=True, dispatch=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "1 commit(s) to check" in r.stdout
    assert not (tmp_path / "gh_calls.txt").exists()  # no pull request to comment on


@pytest.mark.skipif(not BASH or os.name == "nt", reason="needs bash (the check runs on Linux)")
def test_started_by_name_still_turns_red_on_a_gap(tmp_path):
    r = run_check(tmp_path, "⚠️ Bite: no test noticed", report=True, dispatch=True)
    assert r.returncode == 1 and "isn't guarded" in r.stdout


@pytest.mark.skipif(not BASH or os.name == "nt", reason="needs bash (the check runs on Linux)")
def test_started_by_name_on_main_itself_has_nothing_to_check(tmp_path):
    r = run_check(tmp_path, "❌ Bite: should not run", dispatch=True, at_main=True)
    assert r.returncode == 0 and "nothing to check" in r.stdout, r.stdout + r.stderr
