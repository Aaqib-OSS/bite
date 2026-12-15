"""The robot team's shared rules: one place every robot's posts are checked against, and the team log.

Plain code, no AI, no key. The Manager (.github/front_desk.py) uses it every hour, and any robot can import it.

- lint(login, body): the mistakes a stranger would trip on in one robot post. Each check comes from a real mistake
  in team/MISTAKES.md: a blank post, a sentence cut off, a raw field label or empty field inside a sentence, and
  in-house words a stranger can't know.
- repeats(posts): the same robot saying the same thing twice on one item.
- over_budget(comments): a stranger's pull request gets at most BUDGET comments from our robots. CodeRabbit is
  someone else's robot, so it doesn't count.
- maintainer_spoke(comments, owner, since): the rule every robot that talks to an outside contributor calls first.
  Once a maintainer (or check-in, which posts as the owner) has commented on a pull request or issue since its
  newest commit or event, our robots stay quiet toward the contributor: a person's word beats the robot's, and
  robot status goes on the Manager's board instead (bite issue 87 and PR 430, 12-12).
- The team log: log.jsonl on the orphan `team` branch of connabyss/bite, one JSON line per robot post the Manager
  has seen: {"when", "robot", "repo", "item", "kind", "link"}. read_log() and append() read and write it, and
  seen() is the read before a robot posts: did another robot already post this kind of thing on this item lately?
"""
import base64
import json
import re
import sys
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # loaded by path from tests too, not only as a script
from robot_rules import maintainer_spoke  # noqa: E402,F401  (the shared rule lives with every repo's robots)

BRANCH = "team"
LOG_FILE = "log.jsonl"
KEEP_DAYS = 7  # the log keeps a week; older lines drop off on the next write
BUDGET = 2  # robot comments a stranger's pull request may get from us (one hello edited in place, plus Bite's check)
OUR_ROBOTS = {"github-actions[bot]", "night-clerk-bite[bot]", "connabyss-bots[bot]"}
OUTSIDE_ROBOTS = {"coderabbitai[bot]"}

# In-house words a stranger can't know (CH 12-11: "stop using cute words that make sense to us"). A post may use one
# only if the same sentence says what it is: "the Siege (a game where you try to break Past Forever)".
JARGON = ("overseer", "lane", "slip", "seat", "shelf", "ledger", "doorbell", "night shift", "front desk", "copy desk",
          "siege", "a(13)", "census", "heartbeat", "kit trial", "gene", "genome", "wiggle", "wobble")
EXPLAINED = re.compile(r"\(| is (a|an|the|our|where|when)\b| means\b| — ")
CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)
HIDDEN = re.compile(r"<!--.*?-->", re.S)
URL = re.compile(r"https?://\S+|\]\([^)]*\)")
# a bare file path ("siege/check.py") names a file, like code does: PF 243 got flagged for one on 12-15
# Only a real path counts: folders, then a file with an extension ("siege/checker" is still prose).
PATH = re.compile(r"(?<![\w/])(?:~|\.{1,2})?/?(?:[\w.-]+/)+[\w-]+\.[A-Za-z0-9]+\b")
TAGS = re.compile(r"</?(details|summary|sub|sup|br|p|b|i|em|strong|code|a)\b[^>]*>", re.I)
# a field the robot forgot to fill: "by ." / "in , and" / "None" / "null" / "{}" where words should be
EMPTY_FIELD = re.compile(r"(\b(?:[Bb]y|[Ff]or|[Ii]n|[Oo]n|[Ff]rom|[Tt]o|[Ww]hich|[Nn]amed|[Cc]alled)\s+[.,;:)](?=\s|$))|"
                         r"(\b(None|null|undefined|NaN)\b)|(\{\s*\}|\[\s*\])")
# a raw label leaked into a sentence: "heads-up: outside contributor: test is red"
RAW_LABEL = re.compile(r"(?i)\b(outside contributor|bucket|needs|kind|state|status|verdict)\s*:\s+[a-z]")
CUT = re.compile(r"(\.\.\.|…|\.\.\.\.)\s*$")


def prose(body):
    """The words a stranger reads: no hidden markers, code, links or HTML tags."""
    text = HIDDEN.sub(" ", body or "")
    text = CODE.sub(" CODE ", text)  # a word stands in, so taking code out never leaves a hole in the sentence
    text = URL.sub(" LINK ", text)
    text = PATH.sub(" CODE ", text)
    text = TAGS.sub(" ", text)
    return text


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def jargon(body):
    """In-house words used in a sentence that doesn't explain them, each once, in list order."""
    found = []
    for s in sentences(prose(body)):
        low = s.lower()
        for w in JARGON:
            if w in found:
                continue
            if re.search(r"(?<![\w-])" + re.escape(w) + r"(?:s|es)?(?![\w-])", low) and not EXPLAINED.search(s):
                found.append(w)
    return found


def lint(login, body):
    """Plain-words problems in one post by one of our robots. Someone else's robot or a person gets none."""
    if login not in OUR_ROBOTS:
        return []
    out = []
    words = prose(body).strip()
    if not re.sub(r"[\W_]+", "", words):
        return ["is blank: it says nothing (delete it instead)"]
    for s in sentences(words):
        if CUT.search(s):
            out.append(f'cuts a sentence off: "{s[-60:]}"')
            break
    m = EMPTY_FIELD.search(words)
    if m:
        out.append(f'has an empty field in a sentence: "{m.group(0).strip()}"')
    m = RAW_LABEL.search(words)
    if m:
        out.append(f'has a raw label inside a sentence: "{m.group(0)}"')
    j = jargon(body)
    if j:
        out.append("uses words a stranger can't know without saying what they are: " + ", ".join(j))
    return out


def normal(body):
    return re.sub(r"\s+", " ", prose(body)).strip().lower()


def repeats(posts):
    """posts: (robot, item, body, link). The second and later copies of the same words by the same robot on the
    same item, as (robot, item, link)."""
    seen_once, out = set(), []
    for robot, item, body, link in posts:
        if robot not in OUR_ROBOTS:
            continue
        key = (robot, item, normal(body))
        if not key[2]:
            continue
        if key in seen_once:
            out.append((robot, item, link))
        seen_once.add(key)
    return out


def our_comments(comments):
    return [c for c in comments if ((c.get("user") or {}).get("login") or "") in OUR_ROBOTS]


def over_budget(comments, budget=BUDGET):
    """How many robot comments of ours sit on one pull request past the budget (0 when within it)."""
    return max(0, len(our_comments(comments)) - budget)


def kind(body):
    """What sort of post it is: the name in its first hidden marker (<!-- welcome:first-pr --> -> welcome), or
    "comment"."""
    m = re.search(r"<!--\s*([A-Za-z][\w-]*)", body or "")
    return m.group(1).lower() if m else "comment"


def row(robot, repo, item, body, link, when):
    return {"when": when, "robot": robot, "repo": repo, "item": int(item), "kind": kind(body), "link": link}


def stamp(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def seen(rows, repo, item, what, hours=24, now=None, robot=None):
    """True when another robot (not `robot`) posted this kind of thing on this item in the last `hours`: the read
    before acting. Then the robot that was about to post stays quiet."""
    now = now or datetime.now(timezone.utc)
    since = stamp(now - timedelta(hours=hours))
    return any(r.get("repo") == repo and r.get("item") == int(item) and r.get("kind") == what
               and r.get("when", "") >= since and r.get("robot") != robot for r in rows)


def read_log(gh, repo="connabyss/bite"):
    """The team log's rows, or [] when there's none yet."""
    try:
        cur = gh.call("GET", f"/repos/{repo}/contents/{LOG_FILE}?ref={BRANCH}")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return []
        raise
    return _rows(base64.b64decode((cur or {}).get("content") or "").decode("utf-8"))


def _rows(text):
    """The log's rows; a broken line is skipped, never a reason to stop writing the log."""
    out = []
    for ln in (text or "").splitlines():
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if isinstance(o, dict):
            out.append(o)
    return out


def _make_branch(gh, repo):
    tree = gh.call("POST", f"/repos/{repo}/git/trees", {"tree": [
        {"path": "README.md", "mode": "100644", "type": "blob",
         "content": "# The robot team's log\n\nOne line per robot post the Manager has seen in the last week "
                    "(.github/front_desk.py, .github/team.py). Robots read it before they post, so two robots never "
                    "say the same kind of thing on one issue or pull request. Written by the robot.\n"}]})
    com = gh.call("POST", f"/repos/{repo}/git/commits", {"message": "Team log", "tree": tree["sha"], "parents": []})
    gh.call("POST", f"/repos/{repo}/git/refs", {"ref": f"refs/heads/{BRANCH}", "sha": com["sha"]})


def merge(old_text, rows, now):
    """The log's new text: old lines from the last KEEP_DAYS plus rows not in it yet (by link). None when there's
    nothing new."""
    cutoff = stamp(now - timedelta(days=KEEP_DAYS))
    keep, links = [], set()
    for ln in (old_text or "").splitlines():
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if isinstance(o, dict) and o.get("when", "") >= cutoff:
            keep.append(ln)
            links.add(o.get("link"))
    fresh = [json.dumps(r, separators=(",", ":"), sort_keys=True) for r in rows
             if r.get("link") not in links and r.get("when", "") >= cutoff]
    if not fresh and len(keep) == len([ln for ln in (old_text or "").splitlines() if ln.strip()]):
        return None
    return "".join(x + "\n" for x in keep + fresh)


def append(gh, rows, now=None, repo="connabyss/bite"):
    """Add rows to the log (made on first use). A race with another run just retries. Returns how many were new."""
    now = now or datetime.now(timezone.utc)
    path = f"/repos/{repo}/contents/{LOG_FILE}"
    for _ in range(5):
        try:
            try:
                cur = gh.call("GET", f"{path}?ref={BRANCH}")
                old, sha = base64.b64decode(cur["content"]).decode("utf-8"), cur["sha"]
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                old, sha = "", None
                try:
                    gh.call("GET", f"/repos/{repo}/branches/{BRANCH}")
                except urllib.error.HTTPError as e2:
                    if e2.code != 404:
                        raise
                    _make_branch(gh, repo)
            new = merge(old, rows, now)
            if new is None:
                return 0
            before = {row.get("link") for row in _rows(old)}
            body = {"message": "Team log", "branch": BRANCH, "content": base64.b64encode(new.encode("utf-8")).decode()}
            if sha:
                body["sha"] = sha
            gh.call("PUT", path, body)
            return sum(1 for ln in new.splitlines() if json.loads(ln).get("link") not in before)
        except urllib.error.HTTPError as e:
            if e.code not in (409, 422):
                print(f"team log: couldn't write ({e.code})")
                return 0
    print("team log: gave up after 5 tries")
    return 0
