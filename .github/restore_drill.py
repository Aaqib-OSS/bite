"""Restore drill: once a quarter, takes the newest weekly backup bundles (.github/backup_bundles.py), brings each one
back into a scratch folder the way a person would after losing the repo, and runs that repo's own tests on the restored
copy. A backup nobody has restored is only a guess that it works, so this is where the guess gets tested.

For each repo it checks, in this order, and stops at the first thing that fails:
  1. the newest bundle is there and isn't older than MAX_AGE_DAYS (an old one means the weekly robot stopped saving)
  2. `git clone` of the bundle works, `git bundle verify` is happy and `git fsck --full` finds nothing broken
  3. the restored copy has as many branches and tags as MANIFEST.txt says the bundle was made with
  4. the repo's own install and test commands (the table below) pass on the restored copy

A repo that fails, runs out of time or blows up in a way nobody expected never stops the others from being tried, and
any failure turns the run red. No AI involved, no keys. Runs from .github/workflows/restore-drill.yml, which fetches
the newest stored backup first. Set the repository variable RESTORE_DRILL_OFF to true to stop it.

Local run, on a folder made by backup_bundles.py: python .github/restore_drill.py --bundles bundles
One repo only: python .github/restore_drill.py --bundles bundles trawl
(Needs python3 with venv, git, and node with npm for past-forever.)
"""
import datetime as dt
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PY = "{py}"  # the Python inside the scratch virtual environment made for that repo
HASHED_TEST_TOOLS = [PY, "-m", "pip", "install", "--quiet", "--require-hashes", "-r", ".github/requirements/test.txt"]
INSTALL_ITSELF = [PY, "-m", "pip", "install", "--quiet", "--no-deps", "-e", "."]

# How each repo is set up and tested after a restore. bite and trawl use the commands their own CI uses (tests.yml and
# test.yml). past-forever runs `npm test` from its package.json: its main tests, but not every check its CI has.
FAMILY = {
    "bite": {
        "setup": [HASHED_TEST_TOOLS, INSTALL_ITSELF],
        "test": [PY, "-m", "pytest", "-q", "-n", "auto", "--dist", "worksteal"],
    },
    "trawl": {
        "setup": [HASHED_TEST_TOOLS, INSTALL_ITSELF],
        "test": [PY, "-m", "pytest", "-q", "--all", "-n", "auto"],
    },
    "past-forever": {
        "setup": [],
        "test": ["npm", "test"],
    },
}
REPO_SECONDS = 25 * 60  # per repo, setup and tests together; three repos fit in the workflow's 90 minutes
MAX_AGE_DAYS = 14  # the weekly robot runs every Sunday, so a bundle this old means it has missed a week or more
MANIFEST_LINE = re.compile(r"^- (?P<file>\S+\.bundle): (?P<branches>\d+) branches, (?P<tags>\d+) tags", re.MULTILINE)


class DrillError(Exception):
    """One repo failed the drill. The message says where and why, in plain words."""


def run(cmd, cwd=None, until=None, env=None):
    """Run one command and return its output. A non-zero exit, a missing program or the deadline (a
    time.monotonic() value) is a DrillError. On a timeout the whole process group is stopped, so test runners that
    started helpers don't keep running. env, when given, is the whole environment, and its PATH is also where the
    program is looked up."""
    timeout = None
    if until is not None:
        timeout = until - time.monotonic()
        if timeout <= 0:
            raise DrillError("it ran out of time")
    # on Windows npm is npm.cmd, which Popen doesn't find by the name npm
    program = shutil.which(cmd[0], path=None if env is None else env.get("PATH"))
    if program is None:
        raise DrillError(f"{cmd[0]} isn't installed here")
    proc = subprocess.Popen([program, *cmd[1:]], cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, errors="replace", start_new_session=(os.name != "nt"))
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":  # /T stops its helpers too: npm.cmd only starts node, which would keep running
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
            proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise DrillError("it ran out of time") from None
    if proc.returncode != 0:
        tail = "\n".join((out + err).strip().splitlines()[-12:]) or "no output"
        shown = " ".join(str(part) for part in cmd)
        raise DrillError(f"`{shown if len(shown) <= 110 else shown[:107] + '...'}` failed (exit {proc.returncode}):\n{tail}")
    return out


def venv_python(venv):
    return Path(venv) / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


# Files GitHub Actions gives a step to write into the job: its summary, its outputs and the environment of later
# steps. The restored repos' own code must not write there (bite's robot tests otherwise add lines to the drill's
# summary), so their commands run without them.
RUNNER_FILES = ("GITHUB_STEP_SUMMARY", "GITHUB_OUTPUT", "GITHUB_ENV", "GITHUB_PATH", "GITHUB_STATE")


def repo_environment():
    """The environment a restored repo's commands run with: this one, minus the job's own files."""
    return {key: value for key, value in os.environ.items() if key not in RUNNER_FILES}


def venv_environment(venv):
    """The environment an activated venv gives: its own scripts folder first on PATH and VIRTUAL_ENV set. A repo's
    tests that start a bare `python -m pytest` (bite's tests/test_hang.py does) then get the venv's Python, with the
    test tools in it, not whatever Python the runner has."""
    env = repo_environment()
    env.pop("PYTHONHOME", None)
    env["VIRTUAL_ENV"] = str(venv)
    env["PATH"] = str(venv_python(venv).parent) + os.pathsep + env.get("PATH", "")
    return env


def newest_bundle(folder, name):
    """The newest NAME-YYYY-MM-DD.bundle in folder and the day it was made, or None."""
    pattern = re.compile(re.escape(name) + r"-(\d{4}-\d{2}-\d{2})\.bundle")
    found = sorted((path.name, path) for path in Path(folder).iterdir() if pattern.fullmatch(path.name))
    if not found:
        return None
    file_name, path = found[-1]
    match = pattern.fullmatch(file_name)
    assert match is not None  # Every name in found was checked against this pattern.
    return path, dt.date.fromisoformat(match.group(1))


def promised(folder):
    """What MANIFEST.txt says each bundle holds: {file name: (branches, tags)}. Empty when there is no manifest."""
    manifest = Path(folder) / "MANIFEST.txt"
    if not manifest.exists():
        return {}
    text = manifest.read_text(encoding="utf-8", errors="replace")
    return {m["file"]: (int(m["branches"]), int(m["tags"])) for m in MANIFEST_LINE.finditer(text)}


def restored_counts(repo):
    """Branches and tags the restored copy has. A clone sees the bundle's branches as origin/NAME."""
    names = run(["git", "for-each-ref", "--format=%(refname)", "refs/remotes/origin", "refs/tags"], cwd=repo).split()
    branches = sum(n.startswith("refs/remotes/origin/") and n != "refs/remotes/origin/HEAD" for n in names)
    return branches, sum(n.startswith("refs/tags/") for n in names)


def restore(bundle, scratch, name, until):
    """Clone the bundle the way a person would, then check it's whole. Returns the restored folder."""
    target = Path(scratch) / name
    try:
        run(["git", "clone", "--quiet", str(bundle), str(target)], until=until)
        run(["git", "bundle", "verify", "--quiet", str(bundle)], cwd=target, until=until)
        run(["git", "fsck", "--full"], cwd=target, until=until)
    except DrillError as err:
        raise DrillError(f"restoring the bundle: {err}") from None
    return target


def drill_repo(name, spec, folder, scratch, manifest, today):
    """Restore and test one repo. Returns a dict for the summary, or raises DrillError."""
    started = time.monotonic()
    until = started + REPO_SECONDS
    found = newest_bundle(folder, name)
    if found is None:
        raise DrillError(f"no bundle for it in {folder}: the weekly backup hasn't saved it")
    bundle, made = found
    age = (today - made).days
    if age > MAX_AGE_DAYS:
        raise DrillError(f"the newest bundle, {bundle.name}, is {age} days old: the weekly backup has stopped saving it")
    repo = restore(bundle, scratch, name, until)
    if bundle.name not in manifest:
        raise DrillError(f"MANIFEST.txt doesn't say what {bundle.name} should hold, so the restore can't be compared")
    got, want = restored_counts(repo), manifest[bundle.name]
    if got != want:
        raise DrillError(f"the manifest says {want[0]} branches and {want[1]} tags, the restore has {got[0]} and {got[1]}")
    commands = spec["setup"] + [spec["test"]]
    env = repo_environment()  # npm test keeps the PATH it has
    if any(PY in command for command in commands):
        venv = Path(scratch) / f"{name}-venv"
        python, env = venv_python(venv), venv_environment(venv)
        try:
            run([sys.executable, "-m", "venv", str(venv)], until=until)
        except DrillError as err:
            raise DrillError(f"making a scratch Python environment: {err}") from None
    for at, command in enumerate(commands):
        command = [str(python) if part == PY else part for part in command]
        try:
            run(command, cwd=repo, until=until, env=env)
        except DrillError as err:
            step = "its tests" if at == len(commands) - 1 else "setting it up for the tests"
            raise DrillError(f"{step}: {err}") from None
    return {"name": name, "file": bundle.name, "branches": want[0], "tags": want[1], "seconds": time.monotonic() - started}


def summary(day, passed, failed):
    """The plain-words report: what was restored and tested, and what wasn't."""
    lines = [f"Restore drill, {day}", ""]
    for item in passed:
        lines.append(f"- {item['name']}: restored from {item['file']} ({item['branches']} branches, {item['tags']} tags), "
                     f"checked with git fsck, and its own tests passed in {item['seconds'] / 60:.1f} minutes")
    for message in failed:
        lines.append(f"- FAILED, {message}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if os.environ.get("RESTORE_DRILL_OFF", "").strip().lower() == "true":
        print("RESTORE_DRILL_OFF is true: doing nothing.")
        return 0
    folder = "bundles"
    if "--bundles" in args:
        at = args.index("--bundles")
        if at + 1 == len(args):
            print("--bundles needs a folder, for example: --bundles bundles")
            return 2
        folder = args[at + 1]
        del args[at:at + 2]
    unknown = [name for name in args if name not in FAMILY]
    if unknown:
        print(f"I don't know how to test {', '.join(unknown)}. The repos are: {', '.join(FAMILY)}.")
        return 2
    if not Path(folder).is_dir():
        print(f"There is no folder called {folder}: nothing to restore.")
        return 1
    folder = Path(folder).resolve()  # git runs inside the restored copy, where a relative folder would mean another place
    names = args or list(FAMILY)
    today = dt.datetime.now(dt.timezone.utc).date()
    manifest = promised(folder)
    passed, failed = [], []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        for name in names:
            try:
                item = drill_repo(name, FAMILY[name], folder, scratch, manifest, today)
            except DrillError as err:
                failed.append(f"{name}: {err}")
                print(f"FAILED: {name}: {err}")
                continue
            except Exception as err:  # noqa: BLE001 - one repo's surprise mustn't stop the others being tried
                message = f"{name}: something unexpected went wrong ({type(err).__name__}: {err})"
                failed.append(message)
                print(f"FAILED: {message}")
                continue
            passed.append(item)
            print(f"passed: {name} restored from {item['file']} and its tests pass")
            shutil.rmtree(Path(scratch) / name, ignore_errors=True)  # keep the runner's disk free for the next repo
    report = summary(today.isoformat(), passed, failed)
    print(report)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as handle:
            handle.write(report)
    print(f"{len(passed)} passed, {len(failed)} failed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
