"""Stranger sweep: once a day, read CH's front doors the way a newcomer would. Plain code, no AI, no key.

Copy Desk (copy_desk.py) reads each new comment as it's posted. Things that were true when posted go stale on
their own: a welcome post offers an issue that got closed, a pinned post links a page that moved. This sweep
re-reads, in every public repo CH owns:

- every pinned issue, every pinned Discussion, and any Discussion titled "Welcome..."
  - an issue offered as a starter ("grab one", "good first issue") that is now closed or assigned
  - a dead link (only a real 404 or 410 counts)
  - a claude.ai link (a stranger can't open it without a Claude login)
- a robot's "something needs fixing" issue (Findability report, Watchdog, a failing robot...) open over a day
  with nobody assigned: connabyss PR 36's Findability report kept reopening and nobody owned it (12-11)
- coverage: a repo that has had a pull request from outside but doesn't run Copy Desk
  (the thank-you workflow's coverage is checked by connabyss/connabyss watchdog.py, welcome_gaps)

What it finds goes in ONE folded comment under the Front desk board (connabyss/bite, BOARD_TITLE below), edited in
place, and it says "all clean" when everything is (fluff audit 12-11: one board, not a second daily issue). While
it lists something, the Front desk workflow re-runs this every 10 minutes (--if-open), so a fixed post
clears within minutes instead of waiting a day (CH 12-11: "why should this stay open for a day?"). It never edits anyone's post: a post a person wrote is theirs to fix.

    python .github/stranger_sweep.py           # what the workflow runs (needs GITHUB_TOKEN)
    python .github/stranger_sweep.py --dry     # print what it would report, write nothing
"""
import argparse
import base64
import importlib.util
import os
import re
import sys
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("copy_desk", HERE / "copy_desk.py")
cd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cd)

OWNER = "connabyss"
HOME = "connabyss/bite"
TITLE = "Stranger sweep: what a newcomer would trip on"  # its old daily issue, now retired (see report())
BOARD_TITLE = "Robot manager: who's waiting on us"  # front_desk.py's board: the sweep is a folded comment under it
BOARD_TITLES = {BOARD_TITLE, "Front desk: who's waiting on us"}  # its name before 12-11 (renamed on the next write)
BOARD_MARK = "<!-- front-desk -->"
MARK = "<!-- stranger-sweep -->"
# The board lives in the private robot room now (CH 12-12: internal robot reports stay out of public repos), so
# the report goes there, written by the bots app with a token for that one repo (ROOM_TOKEN). With no way in, it
# writes nothing: a public board is never the fallback.
ROOM = os.environ.get("ROBOT_ROOM") or "connabyss/robot-room"
ROOM_BY = "connabyss-bots[bot]"  # front_desk.py's room board and our comment under it are the bots app's
ROOM_TITLE = "The board: who's waiting on us"
SKIP_REPOS = {"coroner"}  # private and inactive (see copy-desk notes); public check below skips private anyway

ROBOTS = {"github-actions[bot]", "night-clerk-bite[bot]", "connabyss-bots[bot]"}
# robot issues that are logs or games by design, not "something needs fixing"
LOGS = ("Night shift report", "Fresh Catch", "The Night Ledger", "Hunting a(13)", TITLE,
        "Front desk: who's waiting on us", "Robot manager: who's waiting on us")
STALE_HOURS = 24

PINNED = """query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {
  pinnedIssues(first: 3) { nodes { issue { number title body url } } }
  pinnedDiscussions(first: 6) { nodes { discussion { number title body url } } } } }"""


def post_flags(text, repo, facts, links):
    """What a newcomer would trip on in one post. links(url) -> HTTP status or None."""
    flags = cd.starter_flags(text, facts, repo)
    body = cd.CODE.sub(" ", text or "")
    dead, seen = [], set()
    for url in re.findall(r"https?://[^\s<>()\[\]`\"']+", body):
        url = url.rstrip(".,;:!?*_")
        if url in seen:
            continue
        seen.add(url)
        # claude.ai pages need a Claude login (sessions, projects, chats, anything app-side); the bare
        # claude.ai/code page in our footers is public
        if re.match(r"https?://(?:www\.)?claude\.ai/(?!code/?$)\S", url):
            flags.append(f"links a claude.ai page a stranger can't open: {url}")
            continue
        if len(seen) <= 25 and links and links(url) in (404, 410):
            dead.append(url)
    if dead:
        flags.append("dead link" + ("s" if len(dead) > 1 else "") + ": " + ", ".join(dead[:5]))
    return flags


def unowned_reports(issues, now):
    """(number, title, url, days) for each robot issue that says something needs fixing, open over STALE_HOURS,
    with nobody assigned."""
    out = []
    for i in issues:
        if i.get("pull_request") or (i.get("user") or {}).get("login") not in ROBOTS or i.get("assignees"):
            continue
        if (i.get("title") or "").startswith(LOGS):
            continue
        opened = datetime.strptime(i["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        hours = (now - opened).total_seconds() / 3600
        if hours > STALE_HOURS:
            out.append((i["number"], i["title"], i["html_url"], int(hours // 24)))
    return out


def outside_prs(pulls):
    """Logins of people outside CH and his bots who opened any of these pull requests."""
    return sorted({p["user"]["login"] for p in pulls
                   if p.get("user") and p["user"]["login"] not in cd.OWNERS
                   and not p["user"]["login"].endswith("[bot]")})


def runs_copy_desk(workflows):
    """workflows: {file name: text}. True if one of them is Copy Desk or calls bite's."""
    return any("copy-desk" in name or "copy-desk.yml" in (text or "") for name, text in workflows.items())


CLEAN = "**Stranger sweep:** all clean. Every pinned and welcome post reads fine to a newcomer."


def render(rows, errors=()):
    """The sweep's section of the Front desk board: one comment under it, folded (fluff audit 12-11: one board,
    not a second daily issue)."""
    lines = [MARK, f"<details><summary><b>Stranger sweep:</b> {len(rows)} thing{'' if len(rows) == 1 else 's'} "
             f"a newcomer would trip on</summary>", "",
             "Plain code, no AI: it reads every pinned post and welcome post in CH's public repos the way a "
             "newcomer would.", ""]
    lines += [f"- [{label}]({url}): {flag}" for label, url, flag in rows]
    lines += ["", "Fix the post and this list updates within about 10 minutes, then it says all clean. "
              "Source: [.github/stranger_sweep.py](https://github.com/connabyss/bite/blob/main/.github/"
              "stranger_sweep.py)."]
    if errors:  # a plain line, not <sub>: GitHub's sub overprints itself when it wraps on a phone
        lines += ["", f"This run couldn't read everything ({len(errors)} read{'' if len(errors) == 1 else 's'} "
                  "failed; see the workflow log), so the list may be short."]
    return "\n".join(lines + ["", "</details>"])


class Incomplete(Exception):
    """A read that didn't finish: the run must not call anything clean."""


class Sweep(cd.GitHub):
    def __init__(self, token, repo, home=HOME, by="github-actions[bot]", titles=BOARD_TITLES):
        super().__init__(token, repo)
        self.home, self.by, self.titles = home, by, titles  # where the board is, who writes it, its names
        self.errors = []  # reads that failed: with any, the report never says "all clean"
        self.failed = set()  # repos (short names) whose read didn't finish: their old rows are kept

    def graphql(self, query, **variables):
        got = self.call("POST", "/graphql", {"query": query, "variables": variables}) or {}
        if got.get("errors"):
            raise Incomplete(f"GraphQL: {got['errors'][0].get('message', got['errors'])}")
        return got

    def pages(self, path, cap=10):
        """Every item of a GitHub list, page by page (up to cap pages; hitting the cap counts as unfinished)."""
        got, sep = [], "&" if "?" in path else "?"
        for page in range(1, cap + 1):
            batch = self.call("GET", f"{path}{sep}per_page=100&page={page}") or []
            got += batch
            if len(batch) < 100:
                return got
        raise Incomplete(f"more than {cap * 100} items in {path}")

    def repos(self):
        got = self.pages(f"/users/{OWNER}/repos?type=owner")
        return [r["full_name"] for r in got if not (r.get("fork") or r.get("archived") or r.get("private"))
                and r["name"] not in SKIP_REPOS]

    def posts(self, repo):
        """(label, url, body) for each pinned issue, pinned Discussion and welcome Discussion."""
        out, owner, name = {}, *repo.split("/", 1)
        try:
            data = (self.graphql(PINNED, owner=owner, name=name).get("data") or {}).get("repository") or {}
            for n in (data.get("pinnedIssues") or {}).get("nodes") or []:
                it = n["issue"]
                out[it["url"]] = (f"{name}: pinned issue {it['number']}", it["url"], it.get("body") or "")
            for n in (data.get("pinnedDiscussions") or {}).get("nodes") or []:
                d = n["discussion"]
                out[d["url"]] = (f"{name}: pinned Discussion {d['number']}", d["url"], d.get("body") or "")
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError, Incomplete) as e:
            self.errors.append(f"{repo}: couldn't read pinned posts ({e})")
            self.failed.add(name)
        try:
            for d in self.pages(f"/repos/{repo}/discussions"):
                if re.match(r"(?i)\W*welcome", d.get("title") or "") and d["html_url"] not in out:
                    out[d["html_url"]] = (f"{name}: Discussion {d['number']}", d["html_url"], d.get("body") or "")
        except urllib.error.HTTPError as e:
            if e.code not in (404, 410):  # 404/410 is how Discussions turned off looks: nothing to read
                self.errors.append(f"{repo}: couldn't list Discussions ({e.code})")
                self.failed.add(name)
        except (urllib.error.URLError, OSError, ValueError, Incomplete) as e:
            self.errors.append(f"{repo}: couldn't list Discussions ({e})")
            self.failed.add(name)
        return list(out.values())

    def workflows(self, repo):
        out = {}
        try:
            for f in self.call("GET", f"/repos/{repo}/contents/.github/workflows") or []:
                if f.get("name", "").endswith((".yml", ".yaml")):
                    raw = self.call("GET", f"/repos/{repo}/contents/.github/workflows/{f['name']}") or {}
                    out[f["name"]] = base64.b64decode(raw.get("content") or "").decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
        return out

    def sweep(self):
        rows = []
        try:
            repos = self.repos()
        except (urllib.error.URLError, OSError, ValueError, Incomplete) as e:
            self.errors.append(f"couldn't list the repos ({e})")
            return rows
        for repo in repos:
            try:
                rows += self.sweep_repo(repo)
            except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError, Incomplete) as e:
                self.errors.append(f"{repo}: stopped part way ({e!r})")
                self.failed.add(repo.split("/", 1)[1])
        self.repo = HOME
        return rows

    def sweep_repo(self, repo):
        rows = []
        self.repo = repo  # link_status skips this owner's OTHER repos (they may be private), so say which this is
        facts = cd.Facts("", {}, self.issue_at)
        for label, url, body in self.posts(repo):
            for flag in post_flags(body, repo, facts, self.link_status):
                rows.append((label, url, flag))
        open_issues = self.pages(f"/repos/{repo}/issues?state=open")
        for num, title, url, days in unowned_reports(open_issues, datetime.now(timezone.utc)):
            rows.append((f"{repo.split('/')[1]}: issue {num}", url, f"a robot's report (\"{title}\") has been "
                         f"open {days} day{'' if days == 1 else 's'} with nobody assigned: fix it or assign "
                         "whoever will"))
        who = outside_prs(self.pages(f"/repos/{repo}/pulls?state=all"))
        if who and not runs_copy_desk(self.workflows(repo)):
            rows.append((f"{repo.split('/')[1]}: workflows", f"https://github.com/{repo}/tree/HEAD/.github/"
                         "workflows", f"has pull requests from outside ({', '.join(who[:3])}) but doesn't "
                         "run Copy Desk, so our replies there go unchecked: add the 25-line caller "
                         "(see connabyss/trawl .github/workflows/copy-desk.yml)"))
        self.repo = HOME
        return rows

    def board(self):
        """The Front desk board issue (front_desk.py keeps it, closed, as the one place CH looks)."""
        by = self.by.replace("[", "%5B").replace("]", "%5D")
        found = [i for i in self.pages(f"/repos/{self.home}/issues?state=all&creator={by}")
                 if i.get("title") in self.titles and not i.get("pull_request") and BOARD_MARK in (i.get("body") or "")
                 and (i.get("user") or {}).get("login", self.by) == self.by]
        return min(found, key=lambda i: i["number"]) if found else None

    def section(self, board):
        """Our one comment under the board, or None."""
        mine = [c for c in self.pages(f"/repos/{self.home}/issues/{board['number']}/comments")
                if (c.get("user") or {}).get("login") == self.by and MARK in (c.get("body") or "")]
        return mine[0] if mine else None

    def open_report(self):
        board = self.board()
        got = self.section(board) if board else None
        return bool(got) and CLEAN not in (got.get("body") or "")

    def retire_old_issue(self, board):
        """The sweep used to open its own daily issue: close any still open, pointing at the board."""
        for i in self.pages(f"/repos/{HOME}/issues?state=open&creator=github-actions%5Bbot%5D"):
            if i.get("title") == TITLE and not i.get("pull_request") and MARK in (i.get("body") or ""):
                self.call("POST", f"/repos/{HOME}/issues/{i['number']}/comments",
                          {"body": f"The stranger sweep now lives on the [Front desk board]({board['html_url']}), "
                                   "folded under it, so there's one place to look. Closing this one."})
                self.call("PATCH", f"/repos/{HOME}/issues/{i['number']}", {"state": "closed"})

    def report(self, rows):
        if self.errors:
            print("couldn't read everything:\n" + "\n".join(self.errors))
        board = self.board()
        if not board:
            print("no Front desk board yet: front_desk.py makes it; trying again next run")
            return
        mine = self.section(board)
        if not rows and self.errors:
            print("nothing found, but the read wasn't complete: leaving the section as it is")
            return
        if mine and self.failed:  # a repo we couldn't finish keeps what the last full read found there
            have = {f"- [{label}]({url}): {flag}" for label, url, flag in rows}
            for ln in (mine.get("body") or "").split("\n"):
                m = re.match(r"- \[([^:\]]+): ([^\]]*)\]\(([^)]*)\): (.*)$", ln)
                if m and m.group(1) in self.failed and ln not in have:
                    rows.append((f"{m.group(1)}: {m.group(2)}", m.group(3), m.group(4)))
        body = render(rows, self.errors) if rows else f"{MARK}\n{CLEAN}"
        if mine:
            if mine.get("body") != body:
                self.call("PATCH", f"/repos/{self.home}/issues/comments/{mine['id']}", {"body": body})
        else:
            self.call("POST", f"/repos/{self.home}/issues/{board['number']}/comments", {"body": body})
        print(body)
        if self.home != HOME:
            return True
        try:  # only once the board holds the report; a failed close never blocks it, and the next run tries again
            self.retire_old_issue(board)
        except Exception as e:  # noqa: BLE001
            print(f"::warning::couldn't close the old stranger sweep issue: {e}")
        return True

    def take_down_public_section(self):
        """Once the report is in the robot room, delete the sweep's old comment under the public board in bite."""
        board = self.board()
        mine = self.section(board) if board else None
        if mine:
            self.call("DELETE", f"/repos/{self.home}/issues/comments/{mine['id']}")
            print(f"deleted the old public sweep comment under {self.home} issue {board['number']}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry", action="store_true", help="print the report, write nothing")
    ap.add_argument("--if-open", action="store_true",
                    help="only run while the report issue is open (the 10-minute re-check, so a fix clears fast)")
    a = ap.parse_args(argv)
    sw = Sweep(os.environ.get("GITHUB_TOKEN"), HOME)
    room = (Sweep(os.environ["ROOM_TOKEN"], ROOM, home=ROOM, by=ROOM_BY, titles={ROOM_TITLE})
            if os.environ.get("ROOM_TOKEN") else None)
    if a.if_open and not (room and room.open_report()):
        print("report is closed: nothing to re-check")
        return 0
    rows = sw.sweep()
    if a.dry:
        print(render(rows, sw.errors) if rows else "all clean" if not sw.errors else "\n".join(sw.errors))
        return 0
    if room is None:
        print("::warning::no token for the robot room, so the report wasn't written (it never goes on a public board)")
        return 0
    room.errors, room.failed = sw.errors, sw.failed
    if room.report(rows):
        try:  # a failed delete never undoes the report; the next run tries again
            sw.take_down_public_section()
        except Exception as e:  # noqa: BLE001
            print(f"::warning::couldn't delete the old public sweep comment: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
