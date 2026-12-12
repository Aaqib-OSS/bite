"""PR desk: the friendly front of every pull request. Runs from the Greeter (.github/workflows/welcome.yml) as a sweep over
the open pull requests (no pull_request_target: GitHub blocks it on public repos). Fixed text, no AI, standard
library plus the `gh` CLI. It never fails a pull request and never blocks a merge.

1. A friendly check. When an outside contributor's title isn't a Conventional Commit, or "How you checked it" is
   empty, it posts ONE comment saying what's missing. When both are fixed, that same comment turns into a check
   mark. It never posts a second one.
2. Auto-claim. When a pull request says "Fixes #N" (or closes/resolves) for an open starter issue ("good first
   issue" or "help wanted"), the issue gets one "Taken by @x in PR N" comment, and @x is assigned when GitHub allows
   it. Every other robot (the thank-you's "Want another?" offer, the starter shelf, stale-claims) already treats a
   comment or an assignee as a claim. If the pull request closes without merging, the issue says it's open again
   and the assignment we made is taken back.

Same file in bite, trawl and Past Forever: fix it in all three.
Local dry run: GITHUB_REPOSITORY=connabyss/<repo> python .github/pr_desk.py --dry-run
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys

CHECK = "<!-- pr-desk:check -->"
END = "<!-- /pr-desk:check -->"  # closes the note when it sits inside the welcome bot's hello
HELLO = "<!-- welcome:first-pr -->"  # the welcome bot's hello on a first pull request (welcome.yml)
THANKED = "<!-- welcome:merged -->"  # ... after the welcome bot turned it into the thank-you
GRACE = dt.timedelta(minutes=15)
ASSIGNED = "<!-- pr-desk:assigned -->"  # on a claim note when the desk itself assigned them
STARTER_LABELS = {"good first issue", "help wanted"}
CLOSED_DAYS = 3  # a pull request closed unmerged this recently frees its claims
# ...but only once it has been closed this long and the issue is still open: we sometimes close a pull request
# unmerged and land its fix another way, then close the issue ourselves (CH, 12-11). Then nothing is said.
UNCLAIM_AFTER = dt.timedelta(hours=2)
START = dt.datetime(2026, 12, 12, tzinfo=dt.timezone.utc)  # the friendly note is for pull requests opened from here on
TYPES = "feat|fix|docs|style|refactor|perf|test|tests|build|ci|chore|revert|i18n"
TITLE = re.compile(rf"^({TYPES})(\([^()\s][^()]*\))?!?: \S", re.I)
REF = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#(\d{1,9})\b", re.I)  # a 5000-digit "#" number can't crash int()
HOW = re.compile(r"^#{1,6}\s*how (?:you|it was|i) (?:checked|tested)", re.I | re.M)


def title_ok(title):
    return bool(TITLE.match((title or "").strip()))


def how_you_checked(body):
    """What they wrote under "How you checked it" (comments and the template's own lines taken out), or None when
    the heading isn't there at all."""
    body = re.sub(r"<!--.*?-->", "", body or "", flags=re.S)
    m = HOW.search(body)
    if not m:
        return None
    rest = body[m.end():].split("\n", 1)[1] if "\n" in body[m.end():] else ""
    lines = []
    for line in rest.splitlines():
        t = line.strip()
        if re.match(r"^#{1,6}\s", t):
            break  # the next section
        box = re.match(r"^[-*]\s+\[[ xX]\]\s*", t)
        if box:  # the template's own two boxes are skipped; a box someone wrote their check into still counts
            t = t[box.end():]
            if not t or t.startswith(("The title is a short", "A fix has a test")):
                continue
        if not re.sub(r"[\s,.;:#&]|\band\b|\b(fixe[sd]|fix|close[sd]?|resolve[sd]?)\b|\d", "", t, flags=re.I):
            continue  # the "Fixes #N" line, filled in or not
        if t:
            lines.append(t)
    return "\n".join(lines)


def problems(title, body):
    out = []
    if not title_ok(title):
        out.append("The title should be a short [Conventional Commit](https://www.conventionalcommits.org/), like "
                   "`fix: handle an empty file` or `docs: add the Spanish README`. It becomes the line in the "
                   "release notes.")
    if not how_you_checked(body):
        out.append('"How you checked it" is empty. One line with the command you ran and what it printed is '
                   "plenty (or a screenshot, for something you can see).")
    return out


def check_text(left):
    if not left:
        return f"{CHECK}\n✅ Title and \"How you checked it\" both look good. Thanks!"
    items = "\n".join(f"- {x}" for x in left)
    return (f"{CHECK}\nThanks for this! {'One small thing' if len(left) == 1 else 'Two small things'}, whenever "
            f"you get a minute:\n\n{items}\n\nNothing here blocks your pull request. This note turns into a check "
            f"mark once {'it is' if len(left) == 1 else 'both are'} in.")


def fix_refs(title, body):
    text = re.sub(r"<!--.*?-->", "", f"{title or ''}\n{body or ''}", flags=re.S)
    return sorted({int(n) for n in REF.findall(text)})


def parse(ts):
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))


def claim_mark(pr):
    return f"<!-- pr-desk:claim:{pr} -->"


def unclaim_mark(pr):
    return f"<!-- pr-desk:unclaim:{pr} -->"


class GH:
    """The few GitHub calls the desk makes, through `gh api`. Tests swap in a fake with the same methods."""

    def __init__(self, repo, dry=False):
        self.repo, self.dry = repo, dry

    def _api(self, *args, data=None):
        cmd = ["gh", "api", *args]
        if data is not None:
            cmd += ["--input", "-"]
        out = subprocess.run(cmd, input=json.dumps(data) if data is not None else None,
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out) if out.strip() else None

    def _pages(self, path, limit=None):
        out, page = [], 1
        while True:
            batch = self._api(f"{path}&per_page=100&page={page}")
            out += batch
            if len(batch) < 100 or (limit and len(out) >= limit):
                return out
            page += 1

    def comments(self, n):
        return self._pages(f"repos/{self.repo}/issues/{n}/comments?sort=created")

    def pulls(self, state):
        if state == "open":
            return self._pages(f"repos/{self.repo}/pulls?state=open")
        return self._pages(f"repos/{self.repo}/pulls?state=closed&sort=updated&direction=desc", limit=100)

    def issue(self, n):
        return self._api(f"repos/{self.repo}/issues/{n}")

    def comment(self, comment_id):
        return self._api(f"repos/{self.repo}/issues/comments/{comment_id}")

    def post(self, n, body):
        print(f"comment on {n}: {body.splitlines()[-1][:80]}")
        if not self.dry:
            self._api(f"repos/{self.repo}/issues/{n}/comments", data={"body": body})

    def edit(self, comment_id, body):
        print(f"edit comment {comment_id}: {body.splitlines()[-1][:80]}")
        if not self.dry:
            self._api("-X", "PATCH", f"repos/{self.repo}/issues/comments/{comment_id}", data={"body": body})

    def assign(self, n, who):
        """True when GitHub really assigned them (it quietly drops people it won't assign)."""
        print(f"assign @{who} to {n}")
        if self.dry:
            return False
        got = self._api(f"repos/{self.repo}/issues/{n}/assignees", data={"assignees": [who]})
        return who in [a["login"] for a in (got or {}).get("assignees", [])]

    def unassign(self, n, who):
        print(f"unassign @{who} from {n}")
        if not self.dry:
            self._api("-X", "DELETE", f"repos/{self.repo}/issues/{n}/assignees", data={"assignees": [who]})


def ours(comment, mark):
    """A comment the desk itself posted: the workflow's bot wrote it and it carries the mark, so nobody can fake one
    by pasting the mark."""
    return (comment.get("user") or {}).get("type") == "Bot" and mark in (comment.get("body") or "")


def still_claimed(said, n):
    """The desk's latest claim note for pull request n, if its latest word on it is a claim and not a release."""
    moves = [c for c in said if ours(c, claim_mark(n)) or ours(c, unclaim_mark(n))]
    return moves[-1] if moves and ours(moves[-1], claim_mark(n)) else None


def their_other_claims(said, who, n):
    """The desk's still-standing claim notes for who's other pull requests on this issue."""
    numbers = {int(m) for c in said if ours(c, f"Taken: @{who} ")
               for m in re.findall(r"<!-- pr-desk:claim:(\d+) -->", c["body"])}
    return [note for note in (still_claimed(said, m) for m in sorted(numbers - {n})) if note]


def friendly_check(gh, pr, owner, now):
    """One note at most. On a first pull request it goes inside the welcome bot's hello (which the welcome bot later
    edits into the thank-you), so a stranger sees one robot comment, not three (fluff audit 12-11)."""
    who = pr["user"]["login"]
    if pr["user"].get("type") == "Bot" or who == owner or pr.get("state") != "open":
        return
    if now - parse(pr["created_at"]) < GRACE:
        return  # give the welcome bot's hello time to land first, so the note can ride along inside it
    said = gh.comments(pr["number"])
    left = problems(pr.get("title"), pr.get("body"))
    text = check_text(left)
    mine = [c for c in said if ours(c, CHECK)]
    hello = [c for c in said if ours(c, HELLO) and THANKED not in c.get("body", "")]
    if mine and END in mine[0].get("body", ""):  # our section inside the hello
        body = (gh.comment(mine[0]["id"]) or {}).get("body", "")  # read it again right before the edit
        if THANKED in body or CHECK not in body or END not in body:
            return  # the welcome bot just turned it into the thank-you: that edit wins
        new = body[:body.index(CHECK)] + text + END + body[body.index(END) + len(END):]
        if new != body:
            gh.edit(mine[0]["id"], new)
    elif mine:
        if mine[0].get("body") != text:
            gh.edit(mine[0]["id"], text)
    elif left and hello:
        body = (gh.comment(hello[0]["id"]) or {}).get("body", "")  # read it again right before the edit
        if THANKED in body or HELLO not in body:
            return  # merged in between: the thank-you stays as the welcome bot wrote it
        cut = body.index(HELLO)
        gh.edit(hello[0]["id"], body[:cut].rstrip() + "\n\n" + text + END + "\n" + body[cut:])
    elif left:
        gh.post(pr["number"], text)


def claims(gh, pr, state, now):
    who, n = pr["user"]["login"], pr["number"]
    if pr["user"].get("type") == "Bot":
        return
    for ref in fix_refs(pr.get("title"), pr.get("body")):
        if ref == n:
            continue
        try:
            issue = gh.issue(ref)
        except subprocess.CalledProcessError:
            continue  # not an issue here (a number from another repo, or deleted)
        if "pull_request" in issue:
            continue
        starter = bool(STARTER_LABELS & {lb["name"].lower() for lb in issue.get("labels", [])})
        if state == "open" and not starter:
            continue  # only a starter issue gets a new claim; a claim already made is still taken back below
        said = gh.comments(ref)
        # the latest of our own claim and release notes for this pull request says where it stands, so a pull
        # request that closes, gets its claim lifted and then reopens is claimed again (once)
        active = still_claimed(said, n)
        if state == "closed":
            if pr.get("merged_at") or not active:
                continue  # a merge closes the issue by itself; we only take back a claim we made
            if now - parse(pr["closed_at"]) < UNCLAIM_AFTER or issue.get("state") != "open":
                continue  # give a fix landed another way time to close the issue; a closed issue needs no word
            if (who in [a["login"] for a in issue.get("assignees", [])] and ASSIGNED in active.get("body", "")
                    and not their_other_claims(said, who, n)):  # their other pull request here keeps it
                gh.unassign(ref, who)  # only an assignment the desk made: a maintainer's own stays
            # only this pull request's claim ends: someone else who said "I'll take this" here keeps theirs, so the
            # words stay clear of the stale-claims robot's "open to everyone again" (welcome_keeper reads that one)
            gh.post(ref, f"{unclaim_mark(n)}\nPull request #{n} closed without merging, so its claim on this "
                         f"issue is lifted.")
            continue
        if active or issue.get("state") != "open":
            continue
        assignees = [a["login"] for a in issue.get("assignees", [])]
        if any(a != who for a in assignees):
            continue  # someone else already has it: the desk never posts a second "Taken"
        already = who in assignees
        made = not already and gh.assign(ref, who)
        # a second pull request for the same issue shares the desk's assignment, so it ends with the last one
        assigned = made or (already and any(ASSIGNED in c["body"] for c in their_other_claims(said, who, n)))
        try:
            gh.post(ref, f"{claim_mark(n) + (ASSIGNED if assigned else '')}\nTaken: @{who} is fixing this in #{n}. "
                         f"Looking for one of your own? The other [good first issues]"
                         f"(https://github.com/{gh.repo}/labels/good%20first%20issue) are open to anyone.")
        except subprocess.CalledProcessError:
            if made:  # no note to say the desk assigned them: undo it, so the next sweep starts clean
                gh.unassign(ref, who)
            raise


def sweep(gh, owner, now):
    """Every open pull request, plus the ones closed in the last few days (to free their claims)."""
    since = now - dt.timedelta(days=CLOSED_DAYS)
    todo = [(pr, "open") for pr in gh.pulls("open")]
    todo += [(pr, "closed") for pr in gh.pulls("closed") if pr.get("closed_at") and parse(pr["closed_at"]) >= since]
    for pr, state in todo:
        steps = [lambda: claims(gh, pr, state, now)]
        if state == "open" and parse(pr["created_at"]) >= START:
            steps.insert(0, lambda: friendly_check(gh, pr, owner, now))  # pull requests from before the desk get no note
        for step in steps:
            try:
                step()
            except subprocess.CalledProcessError as e:  # a reminder, never a gate: say what failed and carry on
                print(f"::warning::PR desk, pull request {pr['number']}: a GitHub call failed: "
                      f"{(e.stderr or '').strip()[:200]}")


def main():
    if os.environ.get("PR_DESK_OFF", "").lower() == "true":
        print("PR_DESK_OFF is true: doing nothing.")
        return 0
    repo = os.environ["GITHUB_REPOSITORY"]
    sweep(GH(repo, dry="--dry-run" in sys.argv), repo.split("/")[0], dt.datetime.now(dt.timezone.utc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
