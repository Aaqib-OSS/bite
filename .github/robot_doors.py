"""Robot doors: every file in this repo that can write to GitHub (open an issue, comment, edit, label, merge) has to be
on a short list in .github/robot_doors.json, with the public kind (or kinds) of post it makes. A robot report for the
maintainer is never a public kind: it goes to the private robot room. So a new robot, or a new path in an old one,
can't start posting in public without someone reading this list and saying what it posts and why (CH 12-14: "we keep
fixing but things keep leaking").

    python3 .github/robot_doors.py          # exits 1 and says what's wrong, else prints a one-line OK

It only reads the files (no network). Tests and the list's own kinds live here, so the list can't add a kind.
The same file lives in every repo of CH's that runs robots; edit bite's copy first, then copy it byte for byte.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

# The only kinds of robot post a public repo gets. Anything else goes to the private robot room.
KINDS = {
    "room": "writes only in the private robot room",
    "starter": "offers a small job to contributors, through file_issue.py (capped, never twice)",
    "game": "posts for a public game or hunt people play (Fresh Catch, Siege, puzzles, hunt logs)",
    "thanks": "the thank-you on a merged pull request",
    "needs-ch": "one issue that assigns or @mentions the owner for a real ask",
    "check": "a check's own result on a pull request",
    "bug": "a real bug in the project that anyone can fix (a crash the fuzzer found)",
    "pr": "the robot's own pull request with a real change, or merging one",
    "tidy": "edits, labels, closes or deletes robot posts; says nothing new to anyone",
    "asked": "answers only a person who called it by name (/pf, /trawl), and stays off while robots are muted",
    "muted": "would talk to outside contributors, but stays quiet while robots are muted (CH 12-12, ROBOTS_QUIET)",
    "product": "part of the tool people install: it runs in their repos, not ours",
    "actions": "starts, restarts or turns on workflows; posts nothing people read",
    "reads": "only reads GitHub; the write words below matched something else",
    "retired": "its only post is a job forced off in code; turning it back on means changing this list too",
}
LIST = ".github/robot_doors.json"
SELF = ".github/robot_doors.py"  # its own patterns would match themselves
CODE = re.compile(r"\.(py|ya?ml|js|mjs|cjs|sh)$")
SKIP = re.compile(r"(^|/)(tests?|node_modules|vendor)/|(^|/)test_[^/]*$|_test\.[a-z]+$|\.test\.[a-z]+$")
# Where GitHub keeps what people read: issues, pull requests, comments, discussions, labels.
SURFACE = re.compile(r"gh (issue|pr) |/issues|/comments|/pulls|/discussions|/labels|/assignees|createComment|"
                     r"rest\.(issues|pulls)|create-or-update-comment|create-pull-request|create-issue|"
                     r"\b(add|update|create)Discussion", re.I)
# Ways to write there. A line that says -X GET (a search) is a read.
WRITE = re.compile(r"""gh (issue|pr) (create|comment|edit|close|reopen|review|merge|lock|ready)\b|"""
                   r"""-X\s*["']?(POST|PATCH|PUT|DELETE)|--method[ =]["']?(POST|PATCH|PUT|DELETE)|"""
                   r"""method\s*=\s*["'](POST|PATCH|PUT|DELETE)|["'](POST|PATCH|PUT|DELETE)["']\s*,|"""
                   r"""gh api [^\n]*\s-(f|F)\s+[\w-]+=|--(raw-)?field\b|--input\b|[(,]\s*data\s*=\s*\{|"""
                   r"""createComment|issues\.(create|update)|pulls\.(create|merge)|create-or-update-comment|"""
                   r"""create-pull-request|create-issue|["'`]\s*mutation\b""", re.I)


def writes(text):
    """True when the file touches issues, pull requests or comments and has a write in it."""
    if not SURFACE.search(text):
        return False
    return any(WRITE.search(ln) and not re.search(r"-X\s*GET\b", ln) for ln in text.split("\n"))


def files(root):
    """The repo's code files: git's list, or every file on disk when the folder isn't a git checkout."""
    done = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True)
    if done.returncode == 0:
        found = done.stdout.split("\n")
    else:
        root = Path(root)
        found = [f.relative_to(root).as_posix() for f in root.rglob("*")
                 if f.is_file() and ".git" not in f.relative_to(root).parts]
    return sorted(p for p in found if p and CODE.search(p) and not SKIP.search(p) and p != SELF)


def problems(root, listed, paths=None):
    """Plain-words problems with the list, given {path: {"kind", "why"}}. Empty when all is well."""
    root = Path(root)
    found = {}
    for p in (files(root) if paths is None else paths):
        f = root / p
        if f.is_file() and writes(f.read_text(encoding="utf-8", errors="replace")):
            found[p] = True
    out = []
    for p in sorted(found):
        if p not in listed:
            out.append(f"{p} can write to GitHub (issues, comments or pull requests) but isn't in {LIST}. Add it with "
                       f"the public kind (or kinds) it posts ({', '.join(sorted(KINDS))}) and why. A report for the "
                       "maintainer isn't a public kind: send it to the private robot room instead.")
    for p, v in sorted(listed.items()):
        kinds, why = (v or {}).get("kind"), str((v or {}).get("why") or "").strip()
        kinds = kinds if isinstance(kinds, list) else [kinds]
        for kind in kinds or [None]:
            if kind not in KINDS:
                out.append(f"{p}: \"{kind}\" isn't a kind a public repo takes ({', '.join(sorted(KINDS))}).")
        if not why:
            out.append(f"{p}: say why in one line (\"why\").")
        if p not in found:
            out.append(f"{p} is on the list but doesn't write to GitHub any more (or is gone): take it off.")
    return out


def main(argv=None):
    root = Path(__file__).resolve().parents[1]
    listed = json.loads((root / LIST).read_text(encoding="utf-8")).get("files") or {}
    bad = problems(root, listed)
    for b in bad:
        print(f"- {b}")
    if bad:
        print(f"\nRobot doors: {len(bad)} problem(s). Every robot post to this public repo needs a kind on the list.")
        return 1
    print(f"Robot doors: {len(listed)} files write to GitHub, each with a public kind on the list.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
