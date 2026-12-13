"""Backup robot: once a week, copies every branch and tag of bite, trawl and past-forever into one `git bundle` file
each, checks that the bundle can be restored, and writes a short MANIFEST.txt next to them. The workflow keeps the
files as a run artifact for 28 days, so the newest few always exist somewhere that isn't the repo itself. No AI
involved, no keys: it only runs git and writes plain text. Runs from .github/workflows/backup-bundles.yml. Set the
repository variable BACKUP_BUNDLES_OFF to true to stop it.

What the check after each bundle does: it fetches the bundle into a scratch repository and compares every branch
and tag with the original. A bundle that doesn't match is reported as a failure and the run turns red. A
restore that runs the repo's tests is a bigger job and can be a follow-up.

Local run: python .github/backup_bundles.py --out bundles
One repo, or a folder on this computer: python .github/backup_bundles.py --out bundles connabyss/bite ../trawl
(BACKUP_DAY=2026-12-20 pretends it is another day, for the file names.)

Not covered: issues, pull request conversations, wiki pages and Actions settings. Only the git history is copied. From
GitHub that includes the commits of pull requests, but the restore check compares only branches and tags.
"""
import datetime as dt
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

FAMILY = ("connabyss/bite", "connabyss/trawl", "connabyss/past-forever")


class BackupError(Exception):
    """One repo couldn't be backed up. The message says why, in plain words."""


def git(*args, cwd=None):
    try:
        run = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError as err:
        raise BackupError((err.stderr or err.stdout or "git failed").strip().splitlines()[-1]) from None
    except FileNotFoundError:
        raise BackupError("git isn't installed here") from None
    return run.stdout


def short_name(source):
    """bite for connabyss/bite, https://github.com/connabyss/bite.git or a folder called bite."""
    name = str(source).rstrip("/\\").replace("\\", "/").rsplit("/", 1)[-1]
    return name[:-4] if name.endswith(".git") else name


def clone_source(source):
    """Where to clone from: a folder on this computer as it is, OWNER/NAME from GitHub (public repos need no key)."""
    if Path(str(source)).exists():
        return str(Path(source).resolve())
    if str(source).count("/") == 1 and "://" not in str(source):
        return f"https://github.com/{source}"
    return str(source)


def bundle_name(source, day):
    return f"{short_name(source)}-{day}.bundle"


def refs(repo_dir):
    """Every branch and tag of a repository: {ref name: commit or tag id}."""
    out = git("for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/tags", cwd=repo_dir)
    return dict(line.split(" ", 1) for line in out.splitlines() if line.strip())


def restore_matches(bundle, expected):
    """Fetch the bundle into an empty scratch repository: True when its branches and tags are exactly expected."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        git("init", "--bare", "--quiet", scratch)
        git("fetch", "--quiet", str(bundle), "+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*", cwd=scratch)
        return refs(scratch) == expected


def make_bundle(source, out_dir, day):
    """Bundle every branch and tag of source into out_dir. Returns what the manifest says about it, or raises
    BackupError."""
    name = short_name(source)
    out_dir = Path(out_dir).resolve()  # git runs inside the mirror, where a relative folder would mean another place
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / bundle_name(source, day)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        mirror = Path(work) / "mirror.git"
        try:
            git("clone", "--quiet", "--mirror", clone_source(source), str(mirror))
        except BackupError as err:
            raise BackupError(f"{name}: couldn't read it ({err})") from None
        found = refs(mirror)
        if not any(ref.startswith("refs/heads/") for ref in found):
            raise BackupError(f"{name}: it has no branches, so there is nothing to back up")
        # --all takes every branch and tag, plus HEAD, so a plain git clone of the bundle checks out the default branch.
        # From GitHub it also takes the pull requests' commits (refs/pull/*), which the restore check doesn't compare.
        # made and checked in the scratch folder, and moved into out_dir only once its restore matches, so a
        # half-made or wrong bundle never sits where the upload picks files up
        draft = Path(work) / target.name
        try:
            git("bundle", "create", "--quiet", str(draft), "--all", cwd=mirror)
            git("bundle", "verify", "--quiet", str(draft), cwd=mirror)
            matches = restore_matches(draft, found)
        except BackupError as err:
            raise BackupError(f"{name}: the bundle couldn't be made or checked ({err}), so it was thrown away") from None
        if not matches:
            raise BackupError(f"{name}: the bundle didn't restore to the same branches and tags, so it was thrown away")
        shutil.move(str(draft), str(target))  # the scratch folder can be on another disk than out_dir
    return {
        "name": name,
        "file": target.name,
        "branches": sum(ref.startswith("refs/heads/") for ref in found),
        "tags": sum(ref.startswith("refs/tags/") for ref in found),
        "bytes": target.stat().st_size,
    }


def manifest(day, made, failed):
    """The plain-words MANIFEST.txt: what was saved, what wasn't, and how to get it back."""
    lines = [f"Backup bundles from {day}", ""]
    for item in made:
        lines.append(f"- {item['file']}: {item['branches']} branches, {item['tags']} tags, "
                     f"{item['bytes'] / 1024:.0f} KB, restore checked")
    for message in failed:
        lines.append(f"- NOT SAVED, {message}")
    lines += ["", "To get a repo back: git clone NAME-DATE.bundle NAME   (the other branches show up with git branch -a).",
              "Only the git history is in here: issues, pull requests and settings are not."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if os.environ.get("BACKUP_BUNDLES_OFF", "").strip().lower() == "true":
        print("BACKUP_BUNDLES_OFF is true: doing nothing.")
        return 0
    out_dir = "bundles"
    if "--out" in args:
        at = args.index("--out")
        if at + 1 == len(args):
            print("--out needs a folder, for example: --out bundles")
            return 2
        out_dir = args[at + 1]
        del args[at:at + 2]
    sources = args or list(FAMILY)
    day = os.environ.get("BACKUP_DAY") or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    made, failed = [], []
    for source in sources:
        try:
            item = make_bundle(source, out_dir, day)
        except Exception as err:  # noqa: BLE001 - one repo's surprise mustn't skip the others or the manifest
            message = str(err) if isinstance(err, BackupError) else (
                f"{short_name(source)}: something unexpected went wrong ({type(err).__name__}: {err})")
            failed.append(message)
            print(f"NOT SAVED: {message}")
            continue
        made.append(item)
        print(f"saved {item['file']}: {item['branches']} branches, {item['tags']} tags, restore checked")
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    (Path(out_dir) / "MANIFEST.txt").write_text(manifest(day, made, failed), encoding="utf-8")
    print(f"{len(made)} saved, {len(failed)} not saved.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
