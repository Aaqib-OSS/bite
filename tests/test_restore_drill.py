"""Offline checks for .github/restore_drill.py: tiny repos and bundles made on the spot, no network, no keys. The
repos' real test commands are never run here; each test swaps in a small command so it stays quick."""
import datetime as dt
import importlib.util
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest  # type: ignore[import-not-found]

ROOT = Path(__file__).resolve().parent.parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / ".github" / file)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rd = load("restore_drill", "restore_drill.py")
bb = load("backup_bundles", "backup_bundles.py")

TODAY = dt.datetime.now(dt.timezone.utc).date()
# passes only when it runs inside a restored copy of make_repo's repo (a.txt is there with its first line)
TESTS_PASS = [sys.executable, "-c", "import pathlib, sys; sys.exit(0 if pathlib.Path('a.txt').read_text() == 'one\\n' else 1)"]
TESTS_FAIL = [sys.executable, "-c", "print('1 failed'); raise SystemExit(1)"]


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd,
                   check=True, capture_output=True, text=True)


def make_repo(path, branches=("main",), tags=()):
    path.mkdir(parents=True)
    git("init", "-q", "-b", "main", cwd=path)
    (path / "a.txt").write_text("one\n")
    git("add", ".", cwd=path)
    git("commit", "-q", "-m", "first", cwd=path)
    for name in branches:
        if name != "main":
            git("switch", "-q", "-c", name, cwd=path)
            (path / f"{name}.txt").write_text(name)
            git("add", ".", cwd=path)
            git("commit", "-q", "-m", f"on {name}", cwd=path)
    git("switch", "-q", "main", cwd=path)
    for tag in tags:
        git("tag", "-a", tag, "-m", f"release {tag}", cwd=path)
    return path


def put_bundle(folder, name, days_old=1, branches=("main",), tags=(), promise: str | tuple[int, int] | None = "honest"):
    """Make a real repo and bundle it like backup_bundles.py does (--all, so HEAD is in), as NAME-DATE.bundle in
    folder, and add its line to MANIFEST.txt. promise 'honest' writes the real counts, a tuple writes those instead,
    None writes no line."""
    folder = Path(folder)
    folder.mkdir(exist_ok=True)
    repo = make_repo(folder.parent / f"src-{folder.name}-{name}-{days_old}", branches, tags)
    file_name = f"{name}-{(TODAY - dt.timedelta(days=days_old)).isoformat()}.bundle"
    git("bundle", "create", "--quiet", str(folder / file_name), "--all", cwd=repo)
    if promise is not None:
        counts = (len(branches), len(tags)) if promise == "honest" else promise
        with open(folder / "MANIFEST.txt", "a", encoding="utf-8") as handle:
            handle.write(f"- {file_name}: {counts[0]} branches, {counts[1]} tags, 2 KB, restore checked\n")
    return folder / file_name


def only(monkeypatch, **commands):
    """Make FAMILY a small table: name=(setup commands, test command)."""
    monkeypatch.setattr(rd, "FAMILY", {name: {"setup": setup, "test": test} for name, (setup, test) in commands.items()})


@pytest.fixture(autouse=True)
def plain_environment(monkeypatch):
    monkeypatch.delenv("RESTORE_DRILL_OFF", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)


def drill(folder, *names):
    return rd.main(["--bundles", str(folder), *names])


def test_a_good_bundle_is_restored_checked_and_its_tests_run_on_the_restored_copy(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "bite", branches=("main", "side"), tags=("v1",))
    only(monkeypatch, bite=([], TESTS_PASS))
    assert drill(tmp_path / "b") == 0
    out = capsys.readouterr().out
    assert "passed: bite restored from bite-" in out
    assert "(2 branches, 1 tags)" in out and "1 passed, 0 failed." in out


def test_a_relative_bundles_folder_works_like_the_workflow_passes_it(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "bundles", "bite")
    only(monkeypatch, bite=([], TESTS_PASS))
    monkeypatch.chdir(tmp_path)
    assert drill("bundles") == 0, capsys.readouterr().out


def test_setup_commands_run_before_the_tests_in_the_restored_folder(tmp_path, monkeypatch):
    put_bundle(tmp_path / "b", "bite")
    marker = [sys.executable, "-c", "import pathlib; pathlib.Path('setup-ran').write_text('x')"]
    needs_marker = [sys.executable, "-c", "import pathlib, sys; sys.exit(0 if pathlib.Path('setup-ran').exists() else 1)"]
    only(monkeypatch, bite=([marker], needs_marker))
    assert drill(tmp_path / "b") == 0


def test_a_failing_setup_step_is_named_as_setup_and_the_tests_never_run(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "bite")
    ran = tmp_path / "tests-ran"
    only(monkeypatch, bite=([TESTS_FAIL], [sys.executable, "-c", f"open({str(ran)!r}, 'w')"]))
    assert drill(tmp_path / "b") == 1
    assert "setting it up for the tests" in capsys.readouterr().out
    assert not ran.exists()


def test_failing_tests_turn_the_run_red_but_the_other_repos_are_still_tried(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "bite")
    put_bundle(tmp_path / "b", "trawl")
    only(monkeypatch, bite=([], TESTS_FAIL), trawl=([], TESTS_PASS))
    assert drill(tmp_path / "b") == 1
    out = capsys.readouterr().out
    assert "FAILED: bite: its tests:" in out and "1 failed" in out  # the runner's last lines are shown
    assert "passed: trawl restored" in out and "1 passed, 1 failed." in out


def test_a_missing_bundle_is_a_failure_not_a_skip(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "bite")
    only(monkeypatch, bite=([], TESTS_PASS), trawl=([], TESTS_PASS))
    assert drill(tmp_path / "b") == 1
    out = capsys.readouterr().out
    assert "FAILED: trawl: no bundle for it" in out and "the weekly backup hasn't saved it" in out
    assert "passed: bite" in out


def test_a_bundle_of_another_repo_with_a_similar_name_is_not_taken_for_it(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "past-forever")
    only(monkeypatch, past=([], TESTS_PASS))
    assert drill(tmp_path / "b") == 1
    assert "no bundle for it" in capsys.readouterr().out


def test_no_folder_at_all_is_said_in_plain_words(tmp_path, capsys):
    assert drill(tmp_path / "nothing-here") == 1
    assert "nothing to restore" in capsys.readouterr().out


def test_the_restore_is_a_clone_then_a_bundle_check_then_a_full_fsck(tmp_path, monkeypatch):
    put_bundle(tmp_path / "b", "bite")
    only(monkeypatch, bite=([], TESTS_PASS))
    seen, real = [], rd.run

    def spy(cmd, cwd=None, until=None, env=None):
        seen.append(cmd[:4])
        return real(cmd, cwd=cwd, until=until, env=env)

    monkeypatch.setattr(rd, "run", spy)
    assert drill(tmp_path / "b") == 0
    git_steps = [step[1] if step[1] != "bundle" else "bundle " + step[2] for step in seen if step[0] == "git"]
    assert git_steps[:3] == ["clone", "bundle verify", "fsck"]


@pytest.mark.parametrize("step", ["verify", "fsck"])
def test_a_bundle_that_fails_its_check_or_a_copy_that_fails_fsck_is_a_failure(tmp_path, monkeypatch, capsys, step):
    put_bundle(tmp_path / "b", "bite")
    ran = tmp_path / "tests-ran"
    only(monkeypatch, bite=([], [sys.executable, "-c", f"open({str(ran)!r}, 'w')"]))
    real = rd.run

    def run(cmd, cwd=None, until=None, env=None):
        if step in cmd:
            raise rd.DrillError(f"git {step} found a problem")
        return real(cmd, cwd=cwd, until=until, env=env)

    monkeypatch.setattr(rd, "run", run)
    assert drill(tmp_path / "b") == 1
    assert f"FAILED: bite: restoring the bundle: git {step} found a problem" in capsys.readouterr().out
    assert not ran.exists()  # a copy that didn't restore cleanly is never tested


def test_a_damaged_bundle_fails_the_restore(tmp_path, monkeypatch, capsys):
    bundle = put_bundle(tmp_path / "b", "bite", branches=("main", "side", "more"))
    data = bundle.read_bytes()
    bundle.write_bytes(data[: len(data) // 2])
    only(monkeypatch, bite=([], TESTS_PASS))
    assert drill(tmp_path / "b") == 1
    assert "FAILED: bite: restoring the bundle:" in capsys.readouterr().out


def test_a_restore_with_fewer_branches_than_the_manifest_promised_fails(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "bite", branches=("main", "side"), promise=(3, 0))
    only(monkeypatch, bite=([], TESTS_PASS))
    assert drill(tmp_path / "b") == 1
    assert "the manifest says 3 branches and 0 tags, the restore has 2 and 0" in capsys.readouterr().out


def test_a_restore_with_fewer_tags_than_the_manifest_promised_fails(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "bite", tags=("v1",), promise=(1, 2))
    only(monkeypatch, bite=([], TESTS_PASS))
    assert drill(tmp_path / "b") == 1
    assert "the manifest says 1 branches and 2 tags, the restore has 1 and 1" in capsys.readouterr().out


def test_a_missing_manifest_fails_because_the_restore_has_nothing_to_be_compared_with(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "bite", promise=None)  # no MANIFEST.txt at all
    only(monkeypatch, bite=([], TESTS_PASS))
    assert drill(tmp_path / "b") == 1
    assert "MANIFEST.txt doesn't say what bite-" in capsys.readouterr().out


def test_a_bundle_the_manifest_doesnt_list_fails(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "trawl")  # the manifest lists trawl's file only
    put_bundle(tmp_path / "b", "bite", promise=None)
    only(monkeypatch, bite=([], TESTS_PASS))
    assert drill(tmp_path / "b") == 1
    assert "MANIFEST.txt doesn't say what bite-" in capsys.readouterr().out


def test_an_old_bundle_fails_because_the_weekly_robot_stopped(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "bite", days_old=rd.MAX_AGE_DAYS + 1)
    only(monkeypatch, bite=([], TESTS_PASS))
    assert drill(tmp_path / "b") == 1
    assert "days old: the weekly backup has stopped saving it" in capsys.readouterr().out


def test_a_bundle_exactly_at_the_age_limit_still_passes(tmp_path, monkeypatch):
    put_bundle(tmp_path / "b", "bite", days_old=rd.MAX_AGE_DAYS)
    only(monkeypatch, bite=([], TESTS_PASS))
    assert drill(tmp_path / "b") == 0


def test_the_newest_bundle_is_the_one_restored(tmp_path, monkeypatch, capsys):
    old = put_bundle(tmp_path / "b", "bite", days_old=5)
    old.write_bytes(b"not a bundle")  # the old one is garbage, so only the newest can pass
    put_bundle(tmp_path / "b", "bite", days_old=2)
    only(monkeypatch, bite=([], TESTS_PASS))
    assert drill(tmp_path / "b") == 0
    assert (TODAY - dt.timedelta(days=2)).isoformat() in capsys.readouterr().out


def test_a_newest_bundle_that_is_broken_fails_even_when_an_older_one_is_fine(tmp_path, monkeypatch):
    put_bundle(tmp_path / "b", "bite", days_old=5)
    newest = put_bundle(tmp_path / "b", "bite", days_old=2)
    newest.write_bytes(b"not a bundle")
    only(monkeypatch, bite=([], TESTS_PASS))
    assert drill(tmp_path / "b") == 1


def test_tests_that_never_end_are_stopped_and_the_next_repo_still_runs(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "bite")
    put_bundle(tmp_path / "b", "trawl")
    forever = [sys.executable, "-c", "import time; time.sleep(60)"]
    only(monkeypatch, bite=([], forever), trawl=([], TESTS_PASS))
    monkeypatch.setattr(rd, "REPO_SECONDS", 4)
    started = time.monotonic()
    assert drill(tmp_path / "b") == 1
    assert time.monotonic() - started < 30
    out = capsys.readouterr().out
    assert "FAILED: bite: its tests: it ran out of time" in out and "passed: trawl" in out


def test_helpers_a_test_runner_started_are_stopped_with_it(tmp_path):
    marker = tmp_path / "helper-survived"
    (tmp_path / "helper.py").write_text(
        f"import pathlib, time\ntime.sleep(3)\npathlib.Path({str(marker)!r}).write_text('x')\n", encoding="utf-8")
    (tmp_path / "runner.py").write_text(
        f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, {str(tmp_path / 'helper.py')!r}])\ntime.sleep(60)\n",
        encoding="utf-8")
    started = time.monotonic()
    with pytest.raises(rd.DrillError, match="ran out of time"):
        rd.run([sys.executable, str(tmp_path / "runner.py")], until=time.monotonic() + 1)
    assert time.monotonic() - started < 20  # a helper holding the output open would keep this waiting for 60 seconds
    time.sleep(4)
    assert not marker.exists()  # and the helper was stopped, not left running


def test_something_unexpected_in_one_repo_doesnt_stop_the_others(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "bite")
    put_bundle(tmp_path / "b", "trawl")
    only(monkeypatch, bite=([], TESTS_PASS), trawl=([], TESTS_PASS))
    real = rd.restore

    def sometimes_breaks(bundle, scratch, name, until):
        if name == "bite":
            raise OSError("the disk is full")
        return real(bundle, scratch, name, until)

    monkeypatch.setattr(rd, "restore", sometimes_breaks)
    assert drill(tmp_path / "b") == 1
    out = capsys.readouterr().out
    assert "FAILED: bite: something unexpected went wrong (OSError: the disk is full)" in out
    assert "passed: trawl" in out


def test_a_program_that_isnt_installed_is_said_by_name(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "past-forever")
    only(monkeypatch, **{"past-forever": ([], ["no-such-program-xyz", "test"])})
    assert drill(tmp_path / "b") == 1
    assert "its tests: no-such-program-xyz isn't installed here" in capsys.readouterr().out


def test_a_program_that_is_a_cmd_file_on_windows_is_found_by_its_plain_name(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "past-forever")
    tools = tmp_path / "tools"
    tools.mkdir()
    if os.name == "nt":
        (tools / "pretend-npm.cmd").write_text("@exit /b 0\n", encoding="utf-8")  # the way npm is installed on Windows
    else:
        (tools / "pretend-npm").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (tools / "pretend-npm").chmod(0o755)
    monkeypatch.setenv("PATH", str(tools) + os.pathsep + os.environ["PATH"])
    only(monkeypatch, **{"past-forever": ([], ["pretend-npm", "test"])})
    assert drill(tmp_path / "b") == 0, capsys.readouterr().out


def test_one_repo_can_be_asked_for_by_name_and_an_unknown_name_is_refused(tmp_path, monkeypatch, capsys):
    put_bundle(tmp_path / "b", "bite")
    only(monkeypatch, bite=([], TESTS_PASS), trawl=([], TESTS_FAIL))
    assert drill(tmp_path / "b", "bite") == 0  # trawl has no bundle and would fail, but wasn't asked for
    assert drill(tmp_path / "b", "nonsense") == 2
    assert "I don't know how to test nonsense" in capsys.readouterr().out


def test_bundles_without_a_folder_is_said_in_plain_words(capsys):
    assert rd.main(["--bundles"]) == 2
    assert "--bundles needs a folder" in capsys.readouterr().out


def test_the_off_switch_does_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RESTORE_DRILL_OFF", "true")
    assert drill(tmp_path / "does-not-exist") == 0
    assert "RESTORE_DRILL_OFF is true: doing nothing." in capsys.readouterr().out


def test_the_job_summary_gets_the_report_when_github_asks_for_one(tmp_path, monkeypatch):
    put_bundle(tmp_path / "b", "bite")
    only(monkeypatch, bite=([], TESTS_PASS))
    report = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(report))
    assert drill(tmp_path / "b") == 0
    text = report.read_text(encoding="utf-8")
    assert text.startswith(f"Restore drill, {TODAY.isoformat()}") and "its own tests passed" in text


def test_the_python_of_a_scratch_environment_is_where_venv_puts_it(tmp_path):
    expected = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    assert rd.venv_python(tmp_path / "v") == tmp_path / "v" / expected


def test_a_bare_python_in_the_venv_environment_is_the_venv_one(tmp_path):
    venv = tmp_path / "stand-in-venv"
    scripts = rd.venv_python(venv).parent
    scripts.mkdir(parents=True)
    if os.name == "nt":
        (scripts / "python.cmd").write_text("@echo stand-in\n", encoding="utf-8")
    else:
        (scripts / "python").write_text("#!/bin/sh\necho stand-in\n", encoding="utf-8")
        (scripts / "python").chmod(0o755)
    env = rd.venv_environment(venv)
    assert env["VIRTUAL_ENV"] == str(venv)
    # a child process that starts `python` by name, the way bite's tests/test_hang.py does, gets the stand-in
    ask = "import subprocess; print(subprocess.run(['python'], capture_output=True, text=True, shell=(__import__('os').name == 'nt')).stdout.strip())"
    assert rd.run([sys.executable, "-c", ask], env=env).strip() == "stand-in"
    assert rd.run(["python"], env=env).strip() == "stand-in"  # and so does the drill's own lookup


@pytest.mark.skipif(os.name == "nt", reason="Windows looks next to the running python.exe before PATH, and the drill "
                    "runs on Linux")
def test_a_python_repos_tests_start_the_venv_python_by_its_bare_name(tmp_path, monkeypatch):
    put_bundle(tmp_path / "b", "bite")
    # passes only when a bare `python` or `python3` started from the tests is the venv's own Python (on GitHub's
    # runner bite's tests found /usr/bin/python3, which has no pytest)
    same = ("import subprocess, sys; inner = [subprocess.run([name, '-c', 'import sys; print(sys.prefix)'], "
            "capture_output=True, text=True).stdout.strip() for name in ('python', 'python3')]; "
            "sys.exit(0 if inner == [sys.prefix, sys.prefix] else 1)")
    only(monkeypatch, bite=([], [rd.PY, "-c", same]))
    assert drill(tmp_path / "b") == 0


def test_npm_test_keeps_its_path_and_gets_no_venv(tmp_path, monkeypatch):
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)  # set when these tests run in an active venv, as in the drill itself
    put_bundle(tmp_path / "b", "past-forever")
    seen, real = [], rd.run

    def spy(cmd, cwd=None, until=None, env=None):
        seen.append(env)
        return real(cmd, cwd=cwd, until=until, env=env)

    monkeypatch.setattr(rd, "run", spy)
    only(monkeypatch, **{"past-forever": ([], TESTS_PASS)})
    assert drill(tmp_path / "b") == 0
    tests_env = seen[-1]
    assert tests_env["PATH"] == os.environ["PATH"] and "VIRTUAL_ENV" not in tests_env


@pytest.mark.parametrize("python_repo", [True, False])
def test_a_restored_repos_code_cant_write_into_the_job(tmp_path, monkeypatch, python_repo):
    put_bundle(tmp_path / "b", "bite")
    files = {name: tmp_path / f"{name}.txt" for name in rd.RUNNER_FILES}
    for name, path in files.items():
        path.write_text("", encoding="utf-8")
        monkeypatch.setenv(name, str(path))
    # what bite's robot tests did on the first real run: append to every job file they are handed
    writes = ("import os, sys; [open(os.environ[n], 'a').write('from the repo') for n in "
              f"{list(rd.RUNNER_FILES)!r} if n in os.environ]")
    only(monkeypatch, bite=([], [rd.PY if python_repo else sys.executable, "-c", writes]))
    assert drill(tmp_path / "b") == 0
    for path in files.values():
        assert "from the repo" not in path.read_text(encoding="utf-8")
    assert "Restore drill," in files["GITHUB_STEP_SUMMARY"].read_text(encoding="utf-8")  # the drill's own report still is


def test_the_manifest_backup_bundles_writes_is_the_one_the_drill_reads(tmp_path):
    made = [{"name": "bite", "file": "bite-2026-12-20.bundle", "branches": 12, "tags": 3, "bytes": 2048, "default": "main"},
            {"name": "trawl", "file": "trawl-2026-12-20.bundle", "branches": 1, "tags": 0, "bytes": 1024, "default": "main"}]
    (tmp_path / "MANIFEST.txt").write_text(bb.manifest("2026-12-20", made, ["past-forever: couldn't read it"]), encoding="utf-8")
    assert rd.promised(tmp_path) == {"bite-2026-12-20.bundle": (12, 3), "trawl-2026-12-20.bundle": (1, 0)}


def test_each_repo_is_tested_with_its_own_commands():
    assert list(rd.FAMILY) == ["bite", "trawl", "past-forever"]
    hashed = rd.HASHED_TEST_TOOLS
    assert "--require-hashes" in hashed and ".github/requirements/test.txt" in hashed
    assert rd.FAMILY["bite"]["setup"] == [hashed, rd.INSTALL_ITSELF]
    assert rd.FAMILY["bite"]["test"] == [rd.PY, "-m", "pytest", "-q", "-n", "auto", "--dist", "worksteal"]
    assert rd.FAMILY["trawl"]["test"] == [rd.PY, "-m", "pytest", "-q", "--all", "-n", "auto"]  # CI always runs --all
    assert rd.FAMILY["past-forever"] == {"setup": [], "test": ["npm", "test"]}
    assert (ROOT / ".github" / "requirements" / "test.txt").exists()  # the file bite's own command points at


def test_the_drill_covers_the_same_repos_the_backup_does():
    assert [f"connabyss/{name}" for name in rd.FAMILY] == list(bb.FAMILY)


FLOW = (ROOT / ".github" / "workflows" / "restore-drill.yml").read_text(encoding="utf-8")


def test_the_workflow_runs_quarterly_and_by_hand_and_has_an_off_switch():
    assert re.search(r'cron: "\d+ \d+ \d+ 1,4,7,10 \*"', FLOW) and "workflow_dispatch:" in FLOW
    assert "vars.RESTORE_DRILL_OFF != 'true'" in FLOW and "github.repository_owner == 'connabyss'" in FLOW
    assert "RESTORE_DRILL_OFF: ${{ vars.RESTORE_DRILL_OFF }}" in FLOW


def test_the_workflow_reads_and_never_writes():
    assert re.search(r"^permissions: \{\}", FLOW, re.M)
    assert re.search(r"^    permissions:\n      contents: read\n      actions: read", FLOW, re.M)
    assert "write" not in re.findall(r"^\s+[\w-]+: (\w+)", FLOW, re.M)
    assert "persist-credentials: false" in FLOW
    assert "upload-artifact" not in FLOW  # it keeps nothing: the restored copies are thrown away


def test_the_workflow_takes_the_newest_stored_backup_and_fails_when_there_is_none():
    assert "artifacts?name=repo-backups" in FLOW and "select(.expired | not)" in FLOW
    # only from the backup robot's own runs on main, never a pull request's upload with the same name
    assert "actions/workflows/backup-bundles.yml/runs?branch=main" in FLOW
    assert 'select(.event == "schedule" or .event == "workflow_dispatch")' in FLOW
    assert "$GITHUB_REPOSITORY/actions/artifacts?" not in FLOW  # that list mixes every workflow's uploads
    assert "::error::No stored backup found" in FLOW
    assert "python3 .github/restore_drill.py --bundles bundles" in FLOW


def test_the_workflow_leaves_room_for_three_repos_and_says_what_it_does_and_doesnt_show():
    timeout_match = re.search(r"timeout-minutes: (\d+)", FLOW)
    assert timeout_match is not None
    minutes = int(timeout_match.group(1))
    assert minutes * 60 >= len(rd.FAMILY) * rd.REPO_SECONDS
    plain = " ".join(re.sub(r"^# ?", "", FLOW, flags=re.M).split())  # the comment wraps over several lines
    assert "not that it would survive losing the account" in plain


def test_nothing_here_needs_a_key():
    text = (ROOT / ".github" / "restore_drill.py").read_text(encoding="utf-8") + FLOW
    for secret in ("secrets.", "API_KEY", "ANTHROPIC", "OPENAI"):
        assert secret not in text
    assert re.findall(r"\$\{\{ (?:github|secrets)\.\w+ \}\}", FLOW) == ["${{ github.token }}"]  # the run's own token only
