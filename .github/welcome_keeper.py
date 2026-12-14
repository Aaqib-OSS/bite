"""Welcome Keeper: keeps this repo's pinned Discussions true, so a stranger never lands on a stale welcome.

Each post is rebuilt from a template in .github/welcome/ plus live GitHub data (open starter issues nobody has taken,
the newest release, the newest outside contributor, and per repo: tonight's Fresh Catch, the a(13) hunt, the Siege).
Then a truth check follows every link in the result: a closed issue offered as something to grab, a file or release
that's gone, or an outside page that answers 404 is taken out before it's posted, and one report issue says what
was taken out and which template line to fix (in the private robot room, never the public repo). A hand edit to
a post is replaced on the next run: the template is the one place to change it. No AI, no API key.

    python .github/welcome_keeper.py            # rebuild, check and post (needs GH_TOKEN with discussions: write)
    python .github/welcome_keeper.py --dry-run  # print what it would post and what it would take out; writes nothing

The workflow (.github/workflows/welcome-keeper.yml) says when it runs.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import file_issue  # noqa: E402  every robot opens its issues through the same door

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "welcome" / "config.json"
REPORT_MARK = "<!-- welcome-keeper-report -->"
REPORT_LABEL = "welcome-keeper"
REPORT_TITLE = "Welcome Keeper: a pinned Discussion needs a fix"
POST_MARK = "<!-- welcome-keeper sha={} -->"
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
UA = "welcome-keeper (GitHub Actions)"
UNKNOWN = "couldn't check it"  # not proof it's fine, and not proof it's broken


# ---------- talking to GitHub ----------

def gh(*args, data=None):
    cmd = ["gh", "api", *args]
    if data is not None:
        cmd += ["--input", "-"]
    r = subprocess.run(cmd, input=json.dumps(data) if data is not None else None, capture_output=True, text=True)
    if r.returncode:  # say what GitHub said, so a failed run can be read without guessing
        # stderr stays gh's own line ("Not Found (HTTP 404)"), so a body that merely mentions "Not Found" can't
        # pass for a missing page; the answer's body rides along in output
        raise subprocess.CalledProcessError(r.returncode, cmd[:3], output=r.stdout, stderr=r.stderr)
    out = r.stdout
    if '"errors"' in out[:200] and args and args[0] == "graphql":  # GraphQL can answer 200 with an error inside
        raise subprocess.CalledProcessError(1, cmd[:3], output=out, stderr=out)
    return json.loads(out) if out.strip() else None


def github_said(e: subprocess.CalledProcessError) -> str:
    """GitHub's own reason in one short line: the GraphQL error messages if there are any, else gh's line."""
    for text in (e.output or "", e.stderr or ""):
        try:
            msgs = [x.get("message", "") for x in json.loads(text[text.index("{"):]).get("errors", [])]
        except (ValueError, AttributeError):
            continue
        if any(msgs):
            return " ".join("; ".join(m for m in msgs if m).split())[:300]
    return " ".join((e.stderr or e.output or "no reason given").split())[:300]


def gh_or_none(path):
    """A GET that answers None for 404 (a gone file, release or issue) instead of failing the run."""
    try:
        return gh(path)
    except subprocess.CalledProcessError as e:
        if "404" in (e.stderr or "") or "Not Found" in (e.stderr or ""):
            return None
        raise


class Truncated(RuntimeError):
    """More pages than the keeper reads: it says so rather than act on half the list."""


def pages(path, limit=10):
    for page in range(1, limit + 1):
        sep = "&" if "?" in path else "?"
        batch = gh(f"{path}{sep}per_page=100&page={page}")
        yield from batch
        if len(batch) < 100:
            return
    raise Truncated(f"{path} has more than {limit * 100} entries")


# ---------- small helpers (pure, tested offline) ----------

def day(ts: str) -> str:
    d = dt.date.fromisoformat(ts[:10])
    return f"{MONTHS[d.month - 1]} {d.day}"


def is_bot(user: dict) -> bool:
    return user.get("type") == "Bot" or user.get("login", "").endswith("[bot]")


def plain_title(title: str) -> str:
    """`feat(lib): add lcm (#52)` -> `add lcm`: a PR title as words a stranger reads."""
    t = re.sub(r"^\w+(\([^)]*\))?!?:\s*", "", title.strip())
    t = re.sub(r"\s*\(#\d+\)\s*$", "", t)
    return t[:1].lower() + t[1:] if t[:2] != t[:2].upper() else t


def nice(n: int) -> str:
    return f"{n:,}"


WORDS = "no one two three four five six seven eight nine ten eleven twelve".split()


def word(n: int) -> str:
    return WORDS[n] if 0 <= n < len(WORDS) else nice(n)


def render(template: str, values: dict) -> str:
    def sub(m):
        key = m.group(1)
        if key not in values:
            raise KeyError(f"the template asks for {{{{{key}}}}}, which the keeper doesn't know")
        return str(values[key])
    return re.sub(r"\{\{\s*([a-z0-9_]+)\s*\}\}", sub, template)


def wanted(template: str) -> set[str]:
    return set(re.findall(r"\{\{\s*([a-z0-9_]+)\s*\}\}", template))


CLAIM = re.compile(r"\b(i'?d (like|love) to (take|work|try|grab)|can i (take|work|have|grab|try)|i'?ll (take|work|grab)"
                   r"|i (want|would like) to (take|work)|assign (it |this )?(to )?me|i'?m (on it|working on)"
                   r"|working on (this|it)|claim(ing)? (this|it)|it'?s yours)", re.I)


FREED = re.compile(r"is free again|open to everyone again")  # the stale-claims robot handing an issue back


def claimed(comments: list[dict], owner: str) -> bool:
    """Someone asked for it (or was told it's theirs) in a comment, even before anyone assigned it. A claim the
    stale-claims robot later handed back doesn't count: only comments after its newest "free again" note do."""
    last_free = max((k for k, c in enumerate(comments)
                     if is_bot(c.get("user", {})) and FREED.search(c.get("body") or "")), default=-1)
    return any(CLAIM.search(c.get("body") or "") and not is_bot(c.get("user", {})) for c in comments[last_free + 1:])


KEYWORD = r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+"  # GitHub's own "this PR finishes that issue" words


def pr_refs(prs: list[dict], repo: str) -> set[int]:
    """This repo's issues that an open pull request says it finishes ("Fixes #9", "Fixes owner/repo#9", or "Closes"
    plus a link to this repo's issue 9). A link to another repo's issue 9, or a PR that only mentions an issue, doesn't count."""
    out = set()
    for p in prs:
        text = f"{p.get('title') or ''} {p.get('body') or ''}"
        for ref in re.findall(KEYWORD + r"(\S+)", text, re.I):
            m = (re.fullmatch(r"#(\d+)\W*", ref) or re.fullmatch(r"([\w.-]+/[\w.-]+)#(\d+)\W*", ref)
                 or re.fullmatch(r"(?:https://)?github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)\W*", ref))
            if m and (m.lastindex == 1 or m.group(1).lower() == repo.lower()):
                out.add(int(m.group(m.lastindex)))
    return out


def pick_grab(issues: list[dict], take: int = 4, taken=lambda i: False) -> list[dict]:
    """Open starter issues nobody has taken: good first issue first, then help wanted (robot seats left out).
    Taken means assigned, claimed in a comment, or named by an open pull request (the `taken` check)."""
    def labels(i):
        return {lb["name"] for lb in i.get("labels", [])}
    free = [i for i in issues if "pull_request" not in i and i.get("state", "open") == "open" and not i.get("assignees")
            and "help wanted: robot" not in labels(i)]
    first = [i for i in free if "good first issue" in labels(i)]
    help_ = [i for i in free if "help wanted" in labels(i) and i not in first]
    out = []
    for i in sorted(first, key=lambda i: -i["number"]) + sorted(help_, key=lambda i: -i["number"]):
        if len(out) == take:
            break
        if not taken(i):
            out.append(i)
    return out


def as_text(s: str) -> str:
    """A title someone else wrote, shown as plain words: no link, image, HTML, autolink or @mention can ride in."""
    s = re.sub(r"([\\`*_\[\]()<>#|!~])", r"\\\1", s)
    return s.replace("://", ":&#8203;//").replace("@", "@&#8203;").replace("www.", "www&#8203;.")


def grab_lines(picked: list[dict], repo: str) -> str:
    if not picked:
        return (f"- Nothing's open right now. Got an idea? "
                f"[Post it in Ideas](https://github.com/{repo}/discussions/categories/ideas).")
    out = []
    for i in picked:
        level = next((lb["name"].split(": ", 1)[1] for lb in i.get("labels", [])
                      if lb["name"].startswith("difficulty: ")), "")
        out.append(f"- [{as_text(i['title'])}]({i['html_url']})" + (f" ({level})" if level else ""))
    return "\n".join(out)


def cases_tally(cases_md: str) -> str:
    m = re.search(r"\*\*(Open \d+ · Reproduced \d+ · Resolved \d+ · Confirmed \d+)\*\*", cases_md)
    if not m:
        raise ValueError("CASES.md has no **Open N · Reproduced N · Resolved N · Confirmed N** line")
    return m.group(1)


def breakers(hall_md: str) -> int:
    """People who caught Past Forever out: entries under ## Breakers that link a fix."""
    part = hall_md.split("## Breakers", 1)[1] if "## Breakers" in hall_md else ""
    part = part.split("\n## ", 1)[0]
    return len(re.findall(r"\(\[fix\]\(", part))


def fresh_catch_line(issue: dict | None, wall: dict, repo: str) -> str:
    if not issue:
        return (f"**Fresh Catch:** no challenge is open right now. "
                f"[Past catches](https://github.com/{repo}/tree/fresh-catch).")
    body = issue.get("body") or ""
    cid = re.search(r"<!-- fresh-catch: ([\w-]+) -->", body)
    terms = re.search(r"\*\*([\d, ]+), \.\.\.\*\*", body)
    robot = re.search(r"fewer than \*\*(\d+) tokens\*\*", body)
    cid = cid.group(1) if cid else issue["title"]
    shown = ", ".join(terms.group(1).split(", ")[:10]) + ", ..." if terms else ""
    best = wall.get(cid)
    if best:
        rec = f"The record is {best['tokens']} tokens, by [{best['login']}]({best['url']})."
    elif robot:
        rec = f"The record to beat is the robot's {robot.group(1)} tokens. Trophy Wall: empty. Be the first."
    else:
        rec = ""
    return f"**Tonight's catch:** [{issue['title']}]({issue['html_url']}): {shown} {rec}".replace("  ", " ").strip()


def a13_line(comments: list[dict], issue_url: str, publisher: str = "night-clerk-bite[bot]") -> str:
    """The newest hunt status that the hunt's own robot posted. Anyone else's marker, or one that doesn't parse,
    is skipped, so a stray comment can't change the post or stop the run."""
    for c in reversed(comments):
        if c.get("user", {}).get("login") != publisher:
            continue
        m = re.search(r"<!-- hunt-status:(\{.*?\}) -->", c.get("body") or "")
        if not m:
            continue
        try:
            s = json.loads(m.group(1))
            done, total, cleared = int(s["chunks_done"]), int(s["chunks"]), int(s["cleared_to"])
        except (ValueError, KeyError, TypeError):
            continue
        if s.get("state") == "running":
            return (f"**The a(13) hunt:** {nice(done)} of {nice(total)} chunks done, no a(13) below "
                    f"{nice(cleared)} yet. [Live log]({issue_url}).")
        state = s.get("state") if s.get("state") in ("paused", "stopped", "done", "finished") else "paused"
        return f"**The a(13) hunt:** {state}, {nice(done)} of {nice(total)} chunks done. [Live log]({issue_url})."
    return f"**The a(13) hunt:** [live log]({issue_url})."


def siege_line(issues: list[dict], repo: str) -> str:
    attack = f"https://github.com/{repo}/issues/new?template=siege.yml"
    if not issues:
        return f"**The Siege:** no attacks yet. [Be the first]({attack})."
    people = {i["user"]["login"] for i in issues if not is_bot(i["user"])}
    held = sum(1 for i in issues if any(lb["name"] == "siege: held" for lb in i["labels"]))
    look = sum(1 for i in issues if any(lb["name"] == "siege: needs a look" for lb in i["labels"]))
    n = len(issues)
    if not people:
        return (f"**The Siege:** {n} attack{'s' * (n != 1)} so far ({held} held, {look} needed a look), all from my "
                f"own robot. No outside attacker yet. [Be the first]({attack}).")
    return (f"**The Siege:** {n} attacks so far from {len(people)} {'person' if len(people) == 1 else 'people'} "
            f"and my robot: {held} held, {look} needed a look. [Attack it]({attack}).")


# ---------- the truth check ----------

LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)|(?<![(\[])(https?://[^\s)<>]+)")


def links(md: str) -> list[str]:
    return sorted({m.group(2) or m.group(3).rstrip(".,") for m in LINK.finditer(md)})


def take_out(md: str, bad: set[str]) -> str:
    """Drop a list line built around a bad link; elsewhere keep the words and lose the link."""
    out = []
    for line in md.split("\n"):
        hit = [u for u in bad if u in links(line)]
        if hit and line.lstrip().startswith(("- ", "* ")):
            continue
        for u in hit:
            line = re.sub(r"\[([^\]]*)\]\(" + re.escape(u) + r"\)", r"\1", line)
            line = re.sub(re.escape(u) + r"(?![^\s)<>.,])", "", line)
        out.append(line)
    return "\n".join(out)


def check_link(url: str, repo: str, history=frozenset()) -> str | None:
    """None if the link is fine, or a plain reason it isn't. `history` holds this repo's issues that stay worth
    linking after they close (a finished hunt's log), unlike a starter offer."""
    m = re.match(r"https://github\.com/([\w.-]+/[\w.-]+)/(issues|pull)/(\d+)", url)
    if m:
        it = gh_or_none(f"repos/{m.group(1)}/issues/{m.group(3)}")
        if it is None:
            return "that issue or pull request doesn't exist"
        # a closed issue here was an offer that's gone; a closed one elsewhere is history (a report that got fixed)
        if (m.group(2) == "issues" and "pull_request" not in it and it["state"] == "closed"
                and m.group(1).lower() == repo.lower() and int(m.group(3)) not in history):
            return f"issue {m.group(3)} is closed ({it.get('state_reason') or 'done'})"
        return None
    m = re.match(r"https://github\.com/([\w.-]+/[\w.-]+)/(?:blob|tree)/([^/#?]+)/?([^#?]*)", url)
    if m:
        path = m.group(3).rstrip("/")
        if not path:
            return None if gh_or_none(f"repos/{m.group(1)}/branches/{m.group(2)}") else f"branch {m.group(2)} is gone"
        return None if gh_or_none(f"repos/{m.group(1)}/contents/{path}?ref={m.group(2)}") else f"{path} is gone"
    m = re.match(r"https://github\.com/([\w.-]+/[\w.-]+)/releases/tag/([^/#?]+)", url)
    if m:
        return None if gh_or_none(f"repos/{m.group(1)}/releases/tags/{m.group(2)}") else f"release {m.group(2)} is gone"
    m = re.match(r"https://github\.com/([\w.-]+/[\w.-]+)/issues/new\?template=([\w.-]+)", url)
    if m:
        p = f"repos/{m.group(1)}/contents/.github/ISSUE_TEMPLATE/{m.group(2)}"
        return None if gh_or_none(p) else f"issue form {m.group(2)} is gone"
    m = re.match(r"https://github\.com/([\w-]+)/?$", url)
    if m:
        return None if gh_or_none(f"users/{m.group(1)}") else f"GitHub user {m.group(1)} is gone"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            return None if r.status < 400 else f"it answers {r.status}"
    except urllib.error.HTTPError as e:
        return f"it answers {e.code}" if e.code in (404, 410) else UNKNOWN  # 403/429/5xx: can't tell
    except Exception:
        return UNKNOWN  # can't reach it from here: not proof it's dead


# ---------- gathering live facts ----------

class Facts:
    """Each fact is fetched only when a template asks for it."""

    def __init__(self, repo: str, cfg: dict):
        self.repo, self.cfg = repo, cfg
        self.owner = repo.split("/")[0]

    def get(self, key: str) -> str:
        return getattr(self, "f_" + key)()

    def f_date(self):
        return dt.datetime.now(dt.timezone.utc).date().isoformat()

    def f_release(self):
        r = gh_or_none(f"repos/{self.repo}/releases/latest")
        if not r:
            return "no release yet"
        return f"[{r['tag_name']}]({r['html_url']}), {day(r['published_at'])}"

    def _outside(self):
        if not hasattr(self, "_merged"):
            prs = [p for p in pages(f"repos/{self.repo}/pulls?state=closed&sort=updated&direction=desc", limit=30)
                   if p.get("merged_at") and p["user"]["login"].lower() != self.owner.lower() and not is_bot(p["user"])]
            self._merged = sorted(prs, key=lambda p: p["merged_at"])
        return self._merged

    def f_contributors(self):
        n = len({p["user"]["login"] for p in self._outside()})
        return f"{n} {'person' if n == 1 else 'people'}"

    def f_newest_contributor(self):
        if not self._outside():
            return "Yours could be the first."
        p = self._outside()[-1]
        who = p["user"]["login"]
        return (f"Newest: [{who}](https://github.com/{who}), who landed "
                f"[{as_text(plain_title(p['title']))}]({p['html_url']}) ({day(p['merged_at'])}).")

    def f_grab(self):
        issues = list(pages(f"repos/{self.repo}/issues?state=open", limit=3))
        refs = pr_refs(list(pages(f"repos/{self.repo}/pulls?state=open", limit=2)), self.repo)

        def taken(i):
            if i["number"] in refs:
                return True
            if not i.get("comments"):
                return False
            return claimed(list(pages(f"repos/{self.repo}/issues/{i['number']}/comments", limit=2)), self.owner)
        return grab_lines(pick_grab(issues, taken=taken), self.repo)

    def f_cases_tally(self):
        import base64
        c = gh(f"repos/{self.repo}/contents/CASES.md")
        return cases_tally(base64.b64decode(c["content"]).decode("utf-8"))

    def f_breakers(self):
        import base64
        c = gh(f"repos/{self.repo}/contents/HALL_OF_FAME.md")
        return word(breakers(base64.b64decode(c["content"]).decode("utf-8"))).capitalize()

    def f_fresh_catch(self):
        import base64
        open_ = gh(f"repos/{self.repo}/issues?state=open&labels=fresh-catch&per_page=10")
        issue = max(open_, key=lambda i: i["number"]) if open_ else None
        w = gh_or_none(f"repos/{self.repo}/contents/wall.json?ref=fresh-catch")
        wall = json.loads(base64.b64decode(w["content"]).decode("utf-8")) if w else {}
        return fresh_catch_line(issue, wall, self.repo)

    def f_a13(self):
        n = self.cfg["a13_issue"]
        comments = list(pages(f"repos/{self.repo}/issues/{n}/comments", limit=3))
        return a13_line(comments, f"https://github.com/{self.repo}/issues/{n}",
                        self.cfg.get("a13_publisher", "night-clerk-bite[bot]"))

    def f_siege(self):
        issues = [i for i in pages(f"repos/{self.repo}/issues?state=all&labels=siege", limit=3)
                  if "pull_request" not in i]
        return siege_line(issues, self.repo)


# ---------- posting ----------

def footer(repo: str, template: str, date: str) -> str:
    return (f"\n\n---\n<sub>A robot keeps this post true. It rebuilds it from "
            f"[a template](https://github.com/{repo}/blob/main/.github/welcome/{template}) and live GitHub data, and "
            f"checks every link, each time something changes here and at least once a day. Last check: {date}. "
            f"Edit the template, not this post: a hand edit gets replaced.</sub>")


def build(repo: str, cfg: dict, facts: Facts, name: str) -> str:
    text = (HERE / "welcome" / name).read_text(encoding="utf-8")
    values = {k: facts.get(k) for k in wanted(text)}
    return render(text, values).strip() + footer(repo, name, facts.f_date())


def update_discussion(node_id: str, body: str):
    q = "mutation($id: ID!, $body: String!) { updateDiscussion(input: {discussionId: $id, body: $body}) { discussion { url } } }"
    gh("graphql", data={"query": q, "variables": {"id": node_id, "body": body}})


def settle(why, url: str, was_bad: str):
    """An unknown result keeps a link only if it wasn't already taken out as broken: a hiccup can't bring a known-bad
    link back, or close the report as if it had been fixed."""
    if why != UNKNOWN:
        return why
    return "still broken last time, and it couldn't be checked now" if url in links(was_bad) else None


def kept_records(discussion: int, was_bad: str, problems: list[str]) -> list[str]:
    """Last report's bad links for a post this run didn't publish. Dropping them would let a later hiccup bring one
    back unchecked."""
    return [ln[2:] for ln in was_bad.splitlines()
            if ln.startswith(f"- Discussion {discussion} (`") and links(ln) and ln[2:] not in problems]


def room_mark(repo: str) -> str:
    """The report's marker in the robot room: one per public repo, so bite's report never closes trawl's."""
    return f"<!-- welcome-keeper-report {repo} -->"


def room_reports(repo: str) -> list[dict]:
    """This repo's open report issues in the private robot room (where every report for the maintainer goes)."""
    got = file_issue.room_gh(f"repos/{file_issue.ROOM}/issues?state=open&labels={REPORT_LABEL}&per_page=100") or []
    return [i for i in got if "pull_request" not in i and room_mark(repo) in (i.get("body") or "")]


def open_report_text(repo: str) -> str:
    """Last report's text, so a hiccup can't bring a known-bad link back. Without the room token (a dry run on a pull
    request) there's nothing to read: the real run has the token, and fails at the report if it doesn't."""
    try:
        return "\n".join(i.get("body") or "" for i in room_reports(repo))
    except RuntimeError as e:
        print(f"couldn't read the last report: {e}")
        return ""


def report(repo: str, problems: list[str], dry: bool, unsure: bool = False):
    """The one report for the maintainer, kept in the private robot room (never the public repo: CH 12-12 "keep
    public repos clean"). Opened when there's something to fix, rewritten while it lasts, closed when all is clear."""
    if dry:
        if problems:
            print("\nREPORT (would go to the robot room):\n" + "\n".join(f"- {p}" for p in problems))
        return
    found = room_reports(repo)
    if not problems:
        if unsure:  # a link couldn't be checked this time: "all clear" has to wait for a real check
            return
        for i in found:
            file_issue.room_gh(f"repos/{file_issue.ROOM}/issues/{i['number']}/comments", "-X", "POST",
                               data={"body": "Every post is up to date and every link checks out, so this is done."})
            file_issue.room_gh(f"repos/{file_issue.ROOM}/issues/{i['number']}", "-X", "PATCH", data={"state": "closed"})
        return
    title = file_issue.room_title(repo, REPORT_TITLE)
    body = (f"{REPORT_MARK}\n{room_mark(repo)}\nWelcome Keeper hit these while keeping the pinned Discussions of "
            f"{repo} true. A stale link is taken out before posting, so no stranger sees it, and the template needs a "
            f"fix so the line can come back. An edit GitHub refused, or a post it wouldn't show, means that post still "
            f"shows its old text, stale links included, until a later run gets through.\n\n"
            + "\n".join(f"- {p}" for p in problems)
            + f"\n\nThe robot is `.github/workflows/welcome-keeper.yml` in {repo}; templates live in "
              "`.github/welcome/`. This issue closes itself once a run posts everything with every link checked.")
    body = file_issue.stamp(body, "maintainer")
    if found:
        file_issue.room_gh(f"repos/{file_issue.ROOM}/issues/{found[0]['number']}", "-X", "PATCH",
                           data={"title": title, "body": body})
        return
    try:  # the label may not exist yet on the room's first report
        file_issue.room_gh(f"repos/{file_issue.ROOM}/labels", "-X", "POST", data={
            "name": REPORT_LABEL, "color": "0e8a16",
            "description": "Welcome Keeper found something in a pinned Discussion to fix"})
    except RuntimeError:
        pass  # already there
    # no assignee: the robots fix these, CH shouldn't get a ping
    file_issue.open_issue(file_issue.ROOM, title, body, [REPORT_LABEL], "maintainer",
                          *file_issue.via(file_issue.room_gh))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="print, write nothing")
    args = ap.parse_args(argv)
    repo = os.environ.get("GITHUB_REPOSITORY") or json.loads(CONFIG.read_text(encoding="utf-8"))["repo"]
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    facts = Facts(repo, cfg)
    problems = []
    was_bad = open_report_text(repo)
    unsure = False
    refused = False
    history = frozenset(int(n) for n in [*cfg.get("history_issues", []), cfg.get("a13_issue")] if n)
    for post in cfg["posts"]:
        try:
            body = build(repo, cfg, facts, post["template"])
        except Exception as e:  # one broken fact must not stop the other posts or the report
            print(f"Discussion {post['discussion']}: left as it is, couldn't build it ({type(e).__name__}: {e})")
            problems.append(f"Discussion {post['discussion']} (`{post['template']}`) wasn't rebuilt: "
                            f"{type(e).__name__}: {e}")
            problems += kept_records(post["discussion"], was_bad, problems)
            continue
        bad = {}
        for url in links(body):
            try:
                why = check_link(url, repo, history)
            except subprocess.CalledProcessError as e:  # rate limit, outage: can't tell
                print(f"couldn't check {url}: {(e.stderr or '').strip()[:120]}")
                why = UNKNOWN
            unsure |= why == UNKNOWN
            why = settle(why, url, was_bad)
            if why:
                bad[url] = why
        if bad:
            body = take_out(body, set(bad))
            problems += [f"Discussion {post['discussion']} (`{post['template']}`): {u} ({why})" for u, why in bad.items()]
        body += "\n" + POST_MARK.format(hashlib.sha256(body.encode()).hexdigest()[:12])
        try:
            live = gh(f"repos/{repo}/discussions/{post['discussion']}")
        except subprocess.CalledProcessError as e:  # one unreadable post must not stop the others or the report
            said = github_said(e)
            print(f"Discussion {post['discussion']}: couldn't read it: {said}")
            problems.append(f"Discussion {post['discussion']} wasn't updated, GitHub wouldn't show it: {said}")
            problems += kept_records(post["discussion"], was_bad, problems)
            refused = True
            continue
        if args.dry_run:
            print(f"===== Discussion {post['discussion']} ({post['template']})\n{body}\n")
            continue
        if live["body"].strip() == body.strip():
            print(f"Discussion {post['discussion']}: already true, left alone")
            continue
        marks = re.findall(r"<!-- welcome-keeper sha=(\w+) -->", live["body"])
        stamp = re.sub(r"\n<!-- welcome-keeper sha=\w+ -->$", "", live["body"].strip())
        if marks and hashlib.sha256(stamp.encode()).hexdigest()[:12] != marks[-1]:
            print(f"Discussion {post['discussion']}: someone edited it by hand; the template wins, so it's replaced")
        try:
            update_discussion(live["node_id"], body)
        except subprocess.CalledProcessError as e:  # still file the report: earlier edits' removals must be recorded
            said = github_said(e)
            print(f"Discussion {post['discussion']}: GitHub refused the edit: {said}")
            problems.append(f"Discussion {post['discussion']} wasn't updated, GitHub refused the edit: {said}")
            problems += kept_records(post["discussion"], was_bad, problems)
            refused = True
            continue
        print(f"Discussion {post['discussion']}: updated")
    report(repo, problems, args.dry_run, unsure)
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
