"""Tech-debt scout: once a week, finds the longest function in the repo's Python code and turns it into one starter
issue, with its file, line and length, and a plain hint on how a newcomer could split it. No AI involved: it only
reads the code and posts fixed text. Runs from .github/workflows/tech-debt-scout.yml. Set the repository variable
TECH_DEBT_OFF to true to stop it.

Local dry run: GITHUB_REPOSITORY=connabyss/bite python .github/tech_debt_scout.py --dry-run
"""

import ast
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import file_issue  # noqa: E402  every robot opens its issues through the same door

# tests/ and .github/ hold test helpers and the robots themselves (this one too); evidence/ holds copies of other
# projects' tests. None of them is code a newcomer should split.
SKIP = {"tests", ".github", ".venv", "evidence"}
FOOTER = "\n\n<sub>This note is automatic, from the tech-debt-scout workflow.</sub>"
LABEL = "good first issue"
BOT = "github-actions[bot]"  # who posts as the workflow's GITHUB_TOKEN; only its issues count as the scout's

def parse(ts):
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))

def longest_function(root):
    """The longest function under root, skipping SKIP folders and files Python can't parse:
    (path relative to root, function node, length in lines), or None if there are no functions."""
    longest_length = -1
    longest_func = None
    longest_file = None

    for path in sorted(Path(root).rglob("*.py")):
        rel = path.relative_to(root)
        if any(part in SKIP for part in rel.parts):
            continue

        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError, ValueError):  # unreadable, broken, not UTF-8, or a null byte
            continue

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                end_lineno = node.end_lineno or node.lineno
                length = end_lineno - node.lineno + 1

                if length > longest_length:
                    longest_length = length
                    longest_func = node
                    longest_file = rel

    if longest_func is None:
        return None
    return longest_file, longest_func, longest_length


def marker(path, node):
    return f"<!-- tech-debt-scout:{path.as_posix()}:{node.name} -->"


def title(path, node, length):
    return f"Split {node.name}() in {path.as_posix()} ({length} lines)"


def issue_body(path, node, length, repo, sha=None):
    """The line numbers are from the commit the scout read, so the link names that commit: a link to HEAD would
    drift to other lines as soon as the file changes (12-14 robot text sweep: a link must land on what it says)."""
    start = node.lineno
    end = node.end_lineno or start
    rel_posix = path.as_posix()
    at = sha or os.environ.get("GITHUB_SHA") or "main"
    link = f"https://github.com/{repo}/blob/{at}/{rel_posix}#L{start}-L{end}"
    return (
        marker(path, node)
        + "\n"
        + f"`{node.name}()` in [{rel_posix} line {start}]({link}) is {length} lines long, the longest function "
        "in this repo's code (tests/ and .github/ are left out). A function that long is hard to read, test "
        "and change.\n\n"
        "**How to start:** pick one block inside it that does a single job, like a loop or a long `if`, move it "
        "into a small function with a clear name, and call that in its place. Run `python -m pytest -n auto` "
        "after each move. One small move is a fine first pull request.\n\n"
        "Comment here first to say you're taking it." + FOOTER
    )


# ---------- GitHub (gh api, like the repo's other helpers) ----------

def gh(*args, data=None):
    cmd = ["gh", "api", *args]
    if data is not None:
        cmd += ["--input", "-"]
    out = subprocess.run(cmd, input=json.dumps(data) if data is not None else None,
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out) if out.strip() else None


def pages(path):
    page = 1
    while True:
        sep = "&" if "?" in path else "?"
        batch = gh(f"{path}{sep}per_page=100&page={page}")
        if batch is None:
            return
        yield from batch
        if len(batch) < 100:
            return
        page += 1


def already_open(repo, mark):
    """The number of an open issue the scout itself filed with this marker, or None. Every open issue is checked,
    not just labeled ones, so taking the label off doesn't lead to a twin. Only the bot's own issues count, so
    nobody can hold a function back by pasting its marker into an issue of theirs."""
    for issue in pages(f"repos/{repo}/issues?state=open"):
        if "pull_request" in issue or (issue.get("user") or {}).get("login") != BOT:
            continue
        if mark in (issue.get("body") or ""):
            return issue["number"]
    return None


def scout(repo, root, dry):
    """Files one starter issue for the longest function, unless the scout already has one open or recently closed for it.
    Returns what it did: ("none", None), ("open", number), ("closed", number), ("dry", None) or ("new", number)."""
    found = longest_function(root)
    if found is None:
        return "none", None
    path, node, length = found
    n = already_open(repo, marker(path, node))
    if n:
        return "open", n
    closed = recently_closed(repo, marker(path, node))
    if closed:
        return "closed", closed
    if dry:
        print(f"--- would file: {title(path, node, length)}\n{issue_body(path, node, length, repo)}")
        return "dry", None
    try:
        gh(f"repos/{repo}/labels", "-X", "POST", "-f", f"name={LABEL}", "-f", "color=7057ff",
           "-f", "description=Good for newcomers")
    except subprocess.CalledProcessError:
        pass  # it exists
    issue = file_issue.open_issue(repo, title(path, node, length), issue_body(path, node, length, repo), [LABEL],
                                  "contributor", *file_issue.via(gh))
    if issue is None:
        return "held", None  # file_issue printed why (same title open, or the starter limit)
    return "new", issue["number"]


def recently_closed(repo, mark, days=90):
    """The number of a scout issue for this marker that was closed in the last `days` days, or None."""
    now = dt.datetime.now(dt.timezone.utc)
    for issue in pages(f"repos/{repo}/issues?state=closed"):
        if "pull_request" in issue or (issue.get("user") or {}).get("login") != BOT or not issue.get("closed_at"):
            continue
        if mark in (issue.get("body") or "") and (now - parse(issue["closed_at"])).days < days:
            return issue["number"]
    return None

def main(argv):
    if os.environ.get("TECH_DEBT_OFF", "").lower() == "true":
        print("TECH_DEBT_OFF is true: doing nothing.")
        return 0
    repo = os.environ["GITHUB_REPOSITORY"]
    what, n = scout(repo, Path(__file__).resolve().parent.parent, "--dry-run" in argv)
    print({"none": "no functions found", "open": f"already open: #{n}", "closed": f"closed recently, skipped: #{n}", "dry": "dry run, nothing filed",
           "held": "not filed this run (see the line above)",
           "new": f"filed #{n}"}[what])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
