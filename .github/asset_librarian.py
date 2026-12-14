"""Asset librarian: one list of every picture, font and sound in the repo (.github/assets.json), with where each
one came from and its license, and the CREDITS.md built from that list.

It only reads the repo and writes CREDITS.md on your own computer: no token, nothing is sent to GitHub. The check
fails when a picture, font or sound isn't on the list, when a listed file is gone or has no real source or license,
or when CREDITS.md doesn't match the list. Files git ignores are left out. No AI involved. Set the repository variable ASSET_LIBRARIAN_OFF to true to
stop it. Built by mohamednabel91 (bite issue 365).

  python .github/asset_librarian.py           check (what CI runs)
  python .github/asset_librarian.py --write   rebuild CREDITS.md from the list

.github/assets.json looks like this. Something you made here has the source "own work"; anything else gets a link:
  {"assets": [{"path": "assets/bite-logo.svg", "source": "own work", "license": "MIT", "note": "optional"}]}
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIST = ".github/assets.json"
CREDITS = "CREDITS.md"
KINDS = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".woff", ".woff2", ".ttf", ".otf",
         ".wav", ".mp3", ".ogg"}
# Test data, not art: the ship gate's own fixtures. Folders are matched from the repo root, by their whole path.
SKIP_PATHS = {".github/ship-gate/fixtures"}
SKIP_NAMES = {".git", "node_modules", ".venv", "venv", "__pycache__", "bite_check.egg-info"}
OWN = "own work"
NOT_A_LICENSE = {"?", "tbd", "todo", "unknown", "n/a"}


def git_files(root):
    """The files git tracks under root plus new ones it doesn't ignore, or None when root isn't a git checkout."""
    if not (root / ".git").exists():  # a plain copy, maybe inside some other repo: don't ask that one
        return None
    try:
        run = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                             cwd=root, capture_output=True)
    except OSError:
        return None
    if run.returncode != 0:
        return None
    # A file deleted but not committed yet is still in git's list, so look that it's there.
    return [f for f in run.stdout.decode("utf-8", "surrogateescape").split("\0") if f and (root / f).is_file()]


def find_assets(root):
    """Every picture, font and sound under root, as sorted paths with forward slashes, fixtures and tool folders left
    out, and in a git checkout the files git ignores too."""
    root = Path(root)
    listed = git_files(root)
    kept = None if listed is None else set(listed)
    found = []
    for folder, dirs, files in os.walk(root):
        here = Path(folder).relative_to(root).as_posix()
        dirs[:] = [d for d in dirs
                   if d not in SKIP_NAMES and (d if here == "." else f"{here}/{d}") not in SKIP_PATHS]
        for name in files:
            if Path(name).suffix.lower() in KINDS:
                found.append(name if here == "." else f"{here}/{name}")
    return sorted(f for f in found if kept is None or f in kept)


def load_list(root):
    """(entries, problems): the entries of .github/assets.json, and plain-words problems if it can't be read."""
    path = Path(root) / LIST
    if not path.is_file():
        return [], [f"{LIST} is missing."]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as err:
        return [], [f"{LIST} isn't valid JSON: {err}"]
    entries = data.get("assets") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not all(isinstance(e, dict) and isinstance(e.get("path"), str)
                                                for e in entries):
        return [], [f'{LIST} must look like {{"assets": [{{"path": "...", "source": "...", "license": "..."}}]}}.']
    return entries, []


def build_credits(entries):
    """The text of CREDITS.md for these entries: one table row per file, sorted by path."""
    def cell(text):
        return str(text or "").replace("|", "\\|").replace("\n", " ").strip()

    lines = [
        "# Credits",
        "",
        "Every picture, font and sound in this repo, and where it came from.",
        f"This file is built from `{LIST}` by `python .github/asset_librarian.py --write`: change the list, not this file.",
        "",
        "| File | Source | License |",
        "| --- | --- | --- |",
    ]
    for entry in sorted(entries, key=lambda e: e["path"]):
        source = "Made in this repo" if str(entry.get("source", "")).strip().lower() == OWN else cell(entry.get("source"))
        if entry.get("note"):
            source = f"{source} ({cell(entry['note'])})"
        lines.append(f"| `{cell(entry['path'])}` | {source} | {cell(entry.get('license'))} |")
    return "\n".join(lines) + "\n"


def problems_with_list(root):
    """What is wrong with the list itself, against the files that are really there."""
    entries, problems = load_list(root)
    if problems:
        return entries, problems
    seen = set()
    for entry in entries:
        path = entry["path"]
        if path in seen:
            problems.append(f"{path} is on the list twice.")
        seen.add(path)
        for field in ("source", "license"):
            value = entry.get(field)
            if not isinstance(value, str) or not value.strip():
                problems.append(f"{path} has no {field} on the list.")
        source = entry["source"].strip() if isinstance(entry.get("source"), str) else ""
        if source and source.lower() != OWN and not re.search(r"https?://\S", source):
            problems.append(f'{path} needs "{OWN}" or a link as its source, not "{source}".')
        license_ = entry["license"].strip() if isinstance(entry.get("license"), str) else ""
        if license_.lower() in NOT_A_LICENSE:
            problems.append(f'{path} needs a real license, not "{license_}".')
        if not (Path(root) / path).is_file():
            problems.append(f"{path} is on the list but the file is gone.")
    for path in find_assets(root):
        if path not in seen:
            problems.append(f"{path} is not on the list.")
    return entries, problems


def check(root):
    """Everything the check would complain about, as plain sentences. An empty list means all is well."""
    entries, problems = problems_with_list(root)
    if problems:
        return problems
    credits = Path(root) / CREDITS
    # Git on Windows can hand the file over with \r\n line ends: that is the same file.
    have = credits.read_text(encoding="utf-8").replace("\r\n", "\n") if credits.is_file() else None
    if have != build_credits(entries):
        return [f"{CREDITS} is missing." if have is None else f"{CREDITS} doesn't match {LIST}."]
    return []


def main(argv=None, root=ROOT):
    parser = argparse.ArgumentParser(description="Check the asset list and CREDITS.md.")
    parser.add_argument("--write", action="store_true", help="rebuild CREDITS.md from the list")
    args = parser.parse_args(argv)

    if os.environ.get("ASSET_LIBRARIAN_OFF", "").strip().lower() == "true":
        print("ASSET_LIBRARIAN_OFF is true: doing nothing.")
        return 0

    root = Path(root)
    if args.write:
        entries, problems = problems_with_list(root)
        if not any(p.startswith(LIST) for p in problems):
            (root / CREDITS).write_text(build_credits(entries), encoding="utf-8", newline="\n")
            print(f"Wrote {CREDITS} from {len(entries)} listed assets.")
    else:
        problems = check(root)

    for problem in problems:
        print(problem)
    if problems:
        print(f"To fix it: correct {LIST}, run python .github/asset_librarian.py --write, and commit {CREDITS}.")
        return 1
    if not args.write:
        print(f"Checked {len(load_list(root)[0])} assets; all are listed and {CREDITS} is up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
