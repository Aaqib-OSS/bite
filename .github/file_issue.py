"""Every robot that opens an issue in this repo opens it through here, so the issue list stays short and readable.

- Never twice: an open robot issue with the same title means nothing new is opened. (A person's issue with that
  title doesn't block a robot, so nobody can silence a robot by opening a look-alike.)
- At most CAP (2) open starter issues from robots that nobody has taken yet. A third finding waits until one is
  taken, fixed or closed (the robot finds it again on its next run). Issues for the maintainer have no cap.
- Each issue says who it's for, in one plain line near the top.
- An issue for the maintainer never opens in a public repo (CH 12-12 "keep public repos clean"): it goes to the
  private robot room (ROOM), where the Robot manager's board lives. The robot needs ROOM_TOKEN, the bots app's token
  for that one repo; without it the robot fails loudly instead of filing in public. A starter issue for a contributor
  is the only kind a robot files in a public repo.

From Python (the robot keeps its own GitHub calls, so its tests still see them):
    file_issue.open_issue(repo, title, body, labels, who="contributor", get=..., post=...)
From a workflow:
    python3 .github/file_issue.py --repo OWNER/NAME --title "..." --who maintainer --label fuzz --body-file body.md

The same file lives in bite, trawl and past-forever. Fixed text, no AI.
"""
import argparse
import json
import os
import subprocess
import sys

CAP = 2
ROOM = os.environ.get("ROBOT_ROOM") or "connabyss/robot-room"
NO_ROOM = ("no ROOM_TOKEN, so this report for the maintainer can't reach the private robot room. It is never filed "
           "in a public repo instead: give the workflow the bots app's token for the room")
STARTER = "good first issue"
MARK = "<!-- robot-issue:{} -->"
WHO = {
    "contributor": "**Who this is for:** anyone looking for a small first contribution.",
    "maintainer": "**Who this is for:** the maintainer. A robot found this and can't fix it by itself.",
}


def stamp(body, who):
    """The body with its who-it's-for line (after any leading HTML comments, so markers stay first) and the robot
    mark at the end. Stamping twice changes nothing, so a robot that rewrites its issue can stamp every time."""
    body = body or ""
    if WHO[who] in body:
        return body
    lines = body.split("\n")
    i = 0
    while i < len(lines) and lines[i].strip().startswith("<!--") and lines[i].strip().endswith("-->"):
        i += 1
    head, rest = lines[:i], "\n".join(lines[i:]).lstrip("\n")
    return "\n".join([*head, WHO[who], "", rest]).rstrip("\n") + "\n\n" + MARK.format(who) + "\n"


def robot_starters(issues):
    """Open starter issues a robot opened and nobody has taken: what the cap counts."""
    out = []
    for i in issues:
        if "pull_request" in i or i.get("state", "open") != "open" or i.get("assignees") or i.get("assignee"):
            continue
        if not any((lb.get("name") if isinstance(lb, dict) else lb) == STARTER for lb in i.get("labels") or []):
            continue
        if by_robot(i):
            out.append(i)
    return out


def by_robot(issue):
    """Opened by a robot account. Only the author counts: anyone can paste the robot mark into an issue body."""
    user = issue.get("user") or {}
    return user.get("type") == "Bot" or str(user.get("login", "")).endswith("[bot]")


def decide(issues, title, who):
    """(True, "") when the issue may be opened, else (False, the reason in plain words).
    The limit is checked when a robot files; two robots filing in the same minute can go one over, and a claim
    that's let go puts its issue back in the count. The next filing waits until the count is under the limit."""
    if who not in WHO:
        raise ValueError(f"who must be one of {sorted(WHO)}, not {who!r}")
    same = next((i for i in issues if "pull_request" not in i and i.get("state", "open") == "open" and by_robot(i)
                 and (i.get("title") or "").strip().lower() == title.strip().lower()), None)
    if same:
        return False, f"an open issue already has this title (number {same.get('number')})"
    if who == "contributor":
        held = robot_starters(issues)
        if len(held) >= CAP:
            return False, (f"{len(held)} robot starter issues are already open and untaken (the limit is {CAP}), "
                           "so this one waits for the next run")
    return True, ""


def note(text):
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"- {text}\n")


def open_issue(repo, title, body, labels=(), who="maintainer", get=None, post=None, issues=None, assignees=()):
    """Opens the issue unless decide() says no. Returns the new issue, or None when nothing was opened.
    get(path) returns a list of issues; post(path, data) returns the new issue. Both default to the gh command.
    issues: the repo's open issues, when the caller already read them."""
    if who == "maintainer" and not in_room(repo):
        raise ValueError(f"\"{title}\" is for the maintainer, so it goes to the private robot room ({ROOM}), "
                         f"never to the public repo {repo}")
    get, post = get or gh_get, post or gh_post
    if issues is None:
        issues = []
        for page in range(1, 7):
            if page == 6:  # over 500 open: the count can't be trusted, so file nothing rather than guess
                note(f"Not opening \"{title}\": the repo has over 500 open issues, too many to count.")
                return None
            got = get(f"repos/{repo}/issues?state=open&per_page=100&page={page}")
            got = got if isinstance(got, list) else []
            issues += [i for i in got if isinstance(i, dict)]
            if len(got) < 100:
                break
    ok, why = decide(issues, title, who)
    if not ok:
        note(f"Not opening \"{title}\": {why}.")
        return None
    data = {"title": title, "body": stamp(body, who), "labels": list(labels)}
    if assignees:
        data["assignees"] = list(assignees)
    made = post(f"repos/{repo}/issues", data)
    if not made:
        raise RuntimeError("GitHub didn't return the new issue.")
    return made


def in_room(repo):
    return (repo or "").strip().lower() == ROOM.lower()


def room_title(repo, title):
    """A room issue's title names the public repo it's about, so two repos' reports never share a title."""
    return f"{title} ({repo.split('/')[-1]})"


def room_gh(*args, data=None):
    """`gh api ARGS` as the bots app in the robot room (ROOM_TOKEN). Raises RuntimeError with GitHub's words when the
    call fails, and when there is no token at all (never falls back to the public repo's token)."""
    token = os.environ.get("ROOM_TOKEN", "").strip()
    if not token:
        raise RuntimeError(NO_ROOM)
    cmd = ["gh", "api", *args] + (["--input", "-"] if data is not None else [])
    r = subprocess.run(cmd, input=json.dumps(data) if data is not None else None, capture_output=True, text=True,
                       encoding="utf-8", env={**os.environ, "GH_TOKEN": token})
    if r.returncode:
        raise RuntimeError(f"gh api {' '.join(args[:1])}: {r.stderr.strip()}")
    return json.loads(r.stdout) if r.stdout.strip() else None


def via(gh):
    """(get, post) for a robot whose own helper is gh(path, data=None), so its tests keep seeing every call."""
    return (lambda path: gh(path)), (lambda path, data: gh(path, data=data))


def gh_get(path):
    out = subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True).stdout
    return json.loads(out or "[]")


def gh_post(path, data):
    out = subprocess.run(["gh", "api", "-X", "POST", path, "--input", "-"], input=json.dumps(data), check=True,
                         capture_output=True, text=True).stdout
    return json.loads(out or "{}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--who", required=True, choices=sorted(WHO))
    ap.add_argument("--label", action="append", default=[])
    ap.add_argument("--body-file", required=True)
    a = ap.parse_args(argv)
    with open(a.body_file, encoding="utf-8") as f:
        body = f.read()
    made = open_issue(a.repo, a.title, body, a.label, a.who)
    if made:
        print("opened", made.get("html_url", ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
