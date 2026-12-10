"""No peeking: the paid step's worker writes its test on a copy of the project at the fix commit. It must not be
able to read the answer from the future: the commits after that one (the real fix, later tests). SWE-Bench Pro's
containers kept the full git history, and agents scored higher by reading it (arXiv 2606.17454, App. E).

Here a later commit plants the answer. The copy must hold none of it, and git run in the copy, the way the worker
runs it, must not reach the real history, even when GIT_DIR points at the real repo (a git hook sets one) or the
copy sits inside the project. No key, no network."""

import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from types import SimpleNamespace

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
import recent  # noqa: E402

SECRET = "ANSWER-7f3a: the real fix is in parse_price"


def git(root, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *a],
                          cwd=root, check=True, capture_output=True, text=True).stdout


def project(tmp_path):
    """bug -> claimed fix (the commit Bite checks) -> a later commit that holds the answer."""
    root = tmp_path / "proj"
    root.mkdir()
    git(root, "init", "-q")
    (root / "shop.py").write_text("def parse_price(s):\n    return int(s)\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "start")
    (root / "shop.py").write_text("def parse_price(s):\n    return int(s.strip())\n", encoding="utf-8")
    git(root, "commit", "-q", "-am", "fix: parse_price handles every price string")
    fix = git(root, "rev-parse", "HEAD").strip()
    (root / "shop.py").write_text("def parse_price(s):\n    return int(s.strip().lstrip('$'))\n", encoding="utf-8")
    (root / "ANSWER.txt").write_text(SECRET + "\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", SECRET)
    return root, fix


def git_in_copy(folder, extra_env):
    """git log --all in the copy, with the environment the worker's commands get."""
    env = {**os.environ, **extra_env}
    r = subprocess.run(["git", "log", "--all", "--format=%s"], cwd=folder, env=env, capture_output=True, text=True)
    return r.stdout + r.stderr


def test_the_copy_holds_nothing_from_later_commits(tmp_path):
    root, fix = project(tmp_path)
    folder = recent.export(root, fix, SimpleNamespace(copy_ignore=[]))
    assert not (folder / ".git").exists()
    assert not (folder / "ANSWER.txt").exists()
    assert "lstrip" not in (folder / "shop.py").read_text(encoding="utf-8")
    for p in folder.rglob("*"):
        if p.is_file():
            assert SECRET not in p.read_text(encoding="utf-8", errors="replace")


def test_git_in_the_copy_cant_reach_the_real_history_with_GIT_DIR_set(tmp_path, monkeypatch):
    root, fix = project(tmp_path)
    folder = recent.export(root, fix, SimpleNamespace(copy_ignore=[]))
    monkeypatch.setenv("GIT_DIR", str(root / ".git"))  # what a git hook leaves for whatever it runs
    assert SECRET in git_in_copy(folder, {})  # the leak is real without the seal
    assert SECRET not in git_in_copy(folder, recent.sealed_env(folder))


def test_git_in_the_copy_cant_reach_the_real_history_when_the_copy_is_inside_the_project(tmp_path, monkeypatch):
    root, fix = project(tmp_path)
    inner = root / "build_tmp"  # a TMPDIR inside the project
    inner.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(inner))
    folder = recent.export(root, fix, SimpleNamespace(copy_ignore=[]))
    assert folder.resolve().is_relative_to(root.resolve())
    assert SECRET in git_in_copy(folder, {})  # git finds the project's .git above the copy
    assert SECRET not in git_in_copy(folder, recent.sealed_env(folder))


def test_both_workers_get_the_seal(tmp_path, monkeypatch):
    """The seal only helps if the workers' commands run with it: check the options both workers start with."""
    seen = []
    sdk = types.ModuleType("claude_agent_sdk")
    sdk.ClaudeAgentOptions = lambda **kw: seen.append(kw) or kw
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", sdk)

    async def no_agent(opts, prompt):
        return "{}", 0.0
    monkeypatch.setattr(recent, "_agent", no_agent)
    monkeypatch.setattr(recent.bite, "load_key", lambda: "test-key")
    monkeypatch.setattr(recent.bite, "make_permission", lambda *a, **kw: None)
    monkeypatch.setattr(recent, "at", lambda cfg, folder: cfg)
    cfg = SimpleNamespace(model="m", max_turns=1)
    c = {"subject": "fix: x", "body": "", "part": ""}
    recent.worker(cfg, tmp_path, c, "diff", 0.1)
    recent.guard_worker(cfg, tmp_path, c, "diff", 0.1)
    assert len(seen) == 2
    for kw in seen:
        assert kw["env"]["GIT_DIR"] == str(tmp_path.resolve() / ".git")
        assert kw["env"]["GIT_CEILING_DIRECTORIES"] == str(tmp_path.resolve().parent)
