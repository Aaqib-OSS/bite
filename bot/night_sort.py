"""Night shift, part three: sorts every open pull request by itself, merges what's ready, and pings CH once a day.

Before this, the night shift only merged what Claude wrote into a handoff. Now, every sort_every_minutes, it looks
at every open pull request on night_sort_repos and puts each one in one bucket:

- merge: every box checked, so it's merged (squash, pinned to the commit it checked). At most one merge per repo
  per pass, so the next one is checked again against the new main (one merge at a time).
- fix: one of our own pull requests that a machine can fix: CodeRabbit left an exact ```suggestion block on an open
  thread, a lint check is red, a test check is red, or it's behind main. night_fix.py tries the fix in a sandbox
  and pushes it only if the full test suite passes there. The tests judge, never the model.
- wait: CI is still running, or CodeRabbit hasn't reviewed it yet. Nothing to do but wait.
- hold: anything a person must decide, with the reason: a draft, a hold label, files only CH may OK (.github/,
  CLAUDE.md, .coderabbit.yaml, releases/, a version bump), a real merge conflict, a red check no machine can fix,
  an open review comment with no exact suggestion, or an outside contributor's pull request (merged only after a
  person reviews it, unless auto_merge_outside is on). Site repos (a merge there deploys) are always held.

Outside pull requests are never run, changed or pushed to: when one needs its author (a red check or a conflict),
one comment says what's wrong, edited in place, never repeated for the same commit.

Every day at ping_hour (22 = 10 PM, PC time), one new comment on ping_issue, posted by the bot and @mentioning the
owner so it reaches their phone: what needs them first, then what merged, what got fixed, what's held and why,
every item linked. Labels alone don't reach CH (he lives in the notifications inbox), and a post made as connabyss
doesn't notify connabyss, so the ping comes from the bot.

Bot-raised issues too (findability reports, watchdog, Docs Keeper, Siege, the README smoke robot...): nobody gets
a notification when a bot opens or reopens an issue, so one sat 18 h unseen. Every pass also sorts each open
issue a bot opened on issue_sort_repos into robot (a contributor shelf or a bot job has it), claude (needs a
Claude session) or ch (only CH can: secrets, permissions, a deploy, a decision). Standing issues (ledgers, live
logs, the handoff) are skipped. Any that has been open over issue_alert_hours (6) goes at the top of the ping,
linked. A repo it can't read is named in the ping, never skipped quietly.

No model in this file: plain code decides every bucket. Off: jobs.night_sort false, or the night shift's off switch.
"""
import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

import night_suggest

SORT_MARK = "<!-- night-shift:outside -->"
PING_MARK = "<!-- night-shift:ping -->"
OUR_BOTS = night_suggest.OUR_BOTS | {"dependabot[bot]"}
GREEN = {"success", "skipped", "neutral"}
# only CH may OK these (CLAUDE.md in every repo): the night shift holds them for him
CH_PATHS = (".github/", "CLAUDE.md", ".coderabbit.yaml", "releases/")
VERSION_FILES = ("pyproject.toml", "package.json", "server.json", "Cargo.toml")
VERSION_LINE = re.compile(r'^[+-]\s*"?version"?\s*[=:]', re.M)
HOLD_LABELS = {"hold", "do not merge", "do-not-merge", "needs ch", "waiting on ch", "wip"}
LINT = re.compile(r"\b(lint|ruff|flake8|eslint|format)\b", re.I)
TEST = re.compile(r"\b(test|tests|pytest)\b", re.I)
THREADS = """query($owner: String!, $name: String!, $pr: Int!) {
  repository(owner: $owner, name: $name) { pullRequest(number: $pr) {
    reviewThreads(first: 100) { nodes { isResolved isOutdated
      comments(first: 50) { nodes { databaseId author { login } } } } } } } }"""
KEEP_DAYS = 3  # events kept for the ping
ROBOT_LABELS = {"good first issue", "help wanted", "bot-autofix", "pf-bot", "trawl-bot"}
CH_LABELS = {"needs ch", "waiting on ch", "decision", "hold"}
CH_WORDS = re.compile(r"\b(secrets?|tokens?|permissions?|billing|deploy|release|password|sudo|sign[- ]in|approve)\b", re.I)
STANDING = re.compile(r"\b(ledger|live log|handoff|night shift log)\b", re.I)
SITE_REPOS = ("connabyss/connabyss.github.io",)
ISSUE_PAGES = 10  # 1,000 open issues and PRs per repo


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def stamp(text):
    """GitHub's "2026-12-02T06:20:11Z" as seconds; 0 when missing."""
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() if text else 0.0


def ours(p, repo, owner):
    """Opened by the owner or our own bots, from a branch in the same repo: code we wrote, so it may be run and
    pushed to. Anything else is an outside contributor's."""
    who = (p.get("user") or {}).get("login", "")
    head_repo = ((p.get("head") or {}).get("repo") or {}).get("full_name", "")
    return (who.lower() == owner or who in OUR_BOTS) and head_repo.lower() == repo.lower()


def ch_files(files):
    """The first file in the diff that only CH may OK, or a version bump, as a reason; "" when there's none."""
    for f in files:
        name = f.get("filename", "")
        for path in (name, f.get("previous_filename") or ""):  # a rename out of .github/ still touches it
            if path and any(path.startswith(p) if p.endswith("/") else path == p for p in CH_PATHS):
                return f"touches {path}, which needs CH's OK in his own words"
        if name.rsplit("/", 1)[-1] in VERSION_FILES and VERSION_LINE.search(f.get("patch") or ""):
            return f"changes the version in {name}: that's a release, CH's call"
    return ""


def check_state(runs, total):
    """("green" | "red" | "waiting", names of red checks). A listing it couldn't read to the end is waiting."""
    if not runs or len(runs) < total or any(r.get("status") != "completed" for r in runs):
        return "waiting", []
    red = sorted({r.get("name", "?") for r in runs if r.get("conclusion") not in GREEN})
    return ("red", red) if red else ("green", [])


def open_threads(threads):
    """Review threads still open. GitHub won't merge with one open (the repos require resolved threads), so an
    answer alone isn't enough: someone has to resolve it."""
    return [t for t in threads if not t.get("isResolved")]


def sort(f, cfg):
    """One pull request's bucket from its facts. Pure, so the tests can walk every rule.
    Returns {"bucket": merge|fix|wait|hold, "why": plain words, "fix": suggest|lint|test|update|None,
    "needs": "ch"|"author"|None}."""
    def out(bucket, why, fix=None, needs=None):
        return {"bucket": bucket, "why": why, "fix": fix, "needs": needs}

    if f["never"]:
        return out("hold", "site repo: a merge there deploys, so it's always CH's call", needs="ch")
    if f["draft"]:
        return out("hold", "a draft: not marked ready yet")
    labels = {x.lower() for x in f["labels"]}
    if labels & HOLD_LABELS:
        return out("hold", f"labeled {sorted(labels & HOLD_LABELS)[0]!r}", needs="ch")
    reason = ch_files(f["files"])
    if reason:
        return out("hold", reason, needs="ch")
    if f["mergeable_state"] == "dirty":
        return out("hold", "merge conflict with main", needs="author" if not f["ours"] else "ch")
    state, red = f["checks"]
    if not f["ours"]:
        if state == "red":
            return out("hold", f"outside contributor: {red[0]} is red", needs="author")
        if state == "waiting":
            return out("wait", "CI still running")
        if not f["coderabbit"]:
            return out("wait", "waiting for CodeRabbit to review the newest commit" if f.get("stale_review")
                   else "waiting for CodeRabbit's review")
        if f["threads"]:
            return out("hold", "outside contributor: an open review comment", needs="author")
        if not cfg.get("auto_merge_outside"):
            return out("hold", "outside contributor, all green: needs a review before it merges", needs="ch")
    if state == "waiting":
        return out("wait", "CI still running")
    if f["suggestions"]:
        return out("fix", "CodeRabbit left an exact suggestion", "suggest")
    if state == "red":
        if all(LINT.search(n) for n in red):
            return out("fix", f"{red[0]} is red", "lint")
        if f["ours"] and any(TEST.search(n) for n in red) and f.get("testable"):
            return out("fix", f"{red[0]} is red", "test")
        return out("hold", f"{red[0]} is red", needs="ch")
    if not f["coderabbit"]:
        return out("wait", "waiting for CodeRabbit to review the newest commit" if f.get("stale_review")
                   else "waiting for CodeRabbit's review")
    if f["threads"]:
        return out("hold", "an open review comment with no exact suggestion", needs="ch")
    if f["behind"] > 0:
        if f["ours"]:
            return out("fix", f"{f['behind']} commit(s) behind main", "update")
        return out("hold", f"outside contributor, {f['behind']} commit(s) behind main", needs="author")
    if f["mergeable_state"] != "clean":
        return out("wait", f"GitHub says {f['mergeable_state']!r}, not clean")
    return out("merge", "every box checked")


def check_runs(gh, repo, sha):
    """Every check run on a commit (up to 1,000) and GitHub's total. Shared with night_fix.py's watch."""
    runs, total, page = [], 0, 1
    while True:
        got = gh.get(f"/repos/{repo}/commits/{sha}/check-runs?per_page=100&page={page}") or {}
        runs += got.get("check_runs") or []
        total = max(total, int(got.get("total_count") or 0))
        if len(runs) >= total or not got.get("check_runs") or page >= 10:
            return runs, total
        page += 1


def facts(gh, repo, p, owner, never, testable):
    """Everything sort() needs about one pull request, read from GitHub."""
    pr, sha = p["number"], p["head"]["sha"]
    full = gh.get(f"/repos/{repo}/pulls/{pr}")  # the list leaves out mergeable_state
    runs, total = check_runs(gh, repo, sha)
    reviews = gh.pages(f"/repos/{repo}/pulls/{pr}/reviews")
    # CodeRabbit reviews once per PR (no incremental reviews), so a later push needs a fresh "@coderabbitai review"
    coderabbit = any((r.get("user") or {}).get("login") == night_suggest.BOT and r.get("commit_id") == sha
                     for r in reviews)
    stale = not coderabbit and any((r.get("user") or {}).get("login") == night_suggest.BOT for r in reviews)
    name, number = repo.split("/")
    data = gh.graphql(THREADS, {"owner": name, "name": number, "pr": pr})
    nodes = (((data.get("repository") or {}).get("pullRequest") or {}).get("reviewThreads") or {}).get("nodes") or []
    threads = open_threads(nodes)
    open_ids = {c.get("databaseId") for t in threads for c in ((t.get("comments") or {}).get("nodes") or [])}
    is_ours = ours(full, repo, owner)
    sugs = []
    if is_ours and threads:  # an exact suggestion still on an open thread, pointing at the head commit
        comments = [c for c in gh.pages(f"/repos/{repo}/pulls/{pr}/comments") if c.get("id") in open_ids]
        sugs = night_suggest.suggestions(comments, sha)
    base = (full.get("base") or {}).get("ref", "main")
    behind = int((gh.get(f"/repos/{repo}/compare/{base}...{sha}") or {}).get("behind_by") or 0)
    return {"repo": repo, "pr": pr, "sha": sha, "title": full.get("title", ""), "url": full.get("html_url", ""),
            "opened": stamp(full.get("created_at") or p.get("created_at")),
            "author": (full.get("user") or {}).get("login", ""), "never": repo.lower() in never,
            "draft": bool(full.get("draft")), "labels": [x.get("name", "") for x in full.get("labels") or []],
            "files": gh.pages(f"/repos/{repo}/pulls/{pr}/files", 30), "mergeable_state": full.get("mergeable_state"),
            "checks": check_state(runs, total), "coderabbit": coderabbit, "threads": threads, "suggestions": sugs,
            "behind": behind, "ours": is_ours, "stale_review": stale, "branch": (full.get("head") or {}).get("ref", ""), "base": base,
            "testable": testable}


def ask_review(gh, f, dry_run, log, stopped):
    """CodeRabbit reviewed an older commit: ask it once for this one (one comment per head commit)."""
    repo, pr = f["repo"], f["pr"]
    mark = f"<!-- night-shift:review {f['sha']} -->"
    if any(mark in (c.get("body") or "") for c in gh.pages(f"/repos/{repo}/issues/{pr}/comments")):
        return False
    if dry_run or stopped():
        return False
    gh.call("POST", f"/repos/{repo}/issues/{pr}/comments", {"body": f"@coderabbitai review\n\n{mark}"})
    log(f"night shift: asked CodeRabbit to review {repo}#{pr} at {f['sha'][:7]}")
    return True


def outside_note(gh, f, verdict, dry_run, log, stopped=lambda: False):
    """One comment on an outside pull request that needs its author, edited in place; never twice for one commit."""
    repo, pr = f["repo"], f["pr"]
    body = (f"Hi @{f['author']}! Quick heads-up from the maintainer's night shift bot: {verdict['why']} on "
            f"`{f['sha'][:7]}`. Nothing is merged while that's open. Once it's sorted, a person reviews it.\n\n"
            f"<sub>Plain code on the maintainer's PC, no AI judging your code.</sub>\n\n{SORT_MARK} {f['sha']}")
    mine = [c for c in gh.pages(f"/repos/{repo}/issues/{pr}/comments") if SORT_MARK in (c.get("body") or "")
            and (c.get("user") or {}).get("type") == "Bot"]
    if mine and f["sha"] in mine[-1]["body"] and verdict["why"] in mine[-1]["body"]:
        return False
    if dry_run:
        log(f"night shift (dry run): would note {repo}#{pr} for its author: {verdict['why']}")
        return False
    if stopped():
        return False
    if mine:
        gh.call("PATCH", f"/repos/{repo}/issues/comments/{mine[-1]['id']}", {"body": body})
    else:
        gh.call("POST", f"/repos/{repo}/issues/{pr}/comments", {"body": body})
    log(f"night shift: told the author of {repo}#{pr}: {verdict['why']}")
    return True


def merge(gh, f, dry_run, log, stopped):
    """Merge one pull request in the merge bucket, pinned to the commit sort() saw. Returns True if merged."""
    if f["never"] or f["bucket"] != "merge":
        raise PermissionError(f"night shift may not merge {f['repo']}#{f['pr']}")
    if dry_run:
        log(f"night shift (dry run): would merge {f['repo']}#{f['pr']} at {f['sha'][:7]}")
        return False
    if stopped():
        return False
    now = gh.get(f"/repos/{f['repo']}/pulls/{f['pr']}")  # retargeted since the sort? its checks were for another base
    if (now.get("base") or {}).get("ref") != f["base"] or (now.get("head") or {}).get("sha") != f["sha"]:
        log(f"~ night shift: {f['repo']}#{f['pr']} changed base or head since it was sorted; not merged this pass")
        return False
    if stopped():  # the switch may have gone on while that read waited
        return False
    gh.call("PUT", f"/repos/{f['repo']}/pulls/{f['pr']}/merge", {"merge_method": "squash", "sha": f["sha"]})
    log(f"night shift: merged {f['repo']}#{f['pr']} at {f['sha'][:7]} (sorted it itself)")
    return True


def busy(st, repo, pr):
    """A write on this PR is still being watched: night_fix's fix_watch or night_suggest's suggest_watch. Both jobs
    check this before writing, so neither moves a branch the other may still have to put back."""
    return any(r.get("repo") == repo and r.get("pr") == pr
               for r in (st.get("fix_watch") or []) + (st.get("suggest_watch") or []))


def event(st, now, kind, f, note=""):
    st.setdefault("events", []).append({"t": now, "kind": kind, "repo": f["repo"], "pr": f["pr"],
                                        "title": f.get("title", ""), "url": f.get("url", ""), "note": note})
    st["events"] = [e for e in st["events"] if e["t"] > now - KEEP_DAYS * 86400]


def run(cfg, st, now, log, gh_for, fixer, stopped, never, owner, testable=lambda repo: False):
    """One sort pass over every repo. gh_for(repo) is the night shift's client (may merge, update a branch, ask
    GraphQL); fixer(f, verdict) runs night_fix.py on one of our own pull requests and
    returns {"kind", "line"} or None.
    Saves the buckets in st["sorted"] for the ping. Returns lines for the night shift log."""
    every = float(cfg.get("sort_every_minutes") or 30) * 60
    if now < float(st.get("next_sort") or 0):
        return []
    st["next_sort"] = now + every
    dry_run, lines, board = bool(cfg.get("dry_run", True)), [], []
    for repo in cfg.get("night_sort_repos") or []:
        repo = repo.lower()
        try:
            gh = gh_for(repo)
            open_prs = gh.pages(f"/repos/{repo}/pulls?state=open&sort=created&direction=asc", 3)
        except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
            log(f"~ night shift: couldn't list {repo}'s pull requests this pass: {e}")
            continue
        merged = in_flight = False
        for p in open_prs:
            if stopped():
                return lines
            try:
                f = facts(gh, repo, p, owner, never, testable(repo))
                v = sort(f, cfg)
                board.append({**{k: f.get(k) for k in ("repo", "pr", "title", "url", "author", "sha", "opened", "draft")},
                              **v})
                if v["bucket"] == "merge" and not merged:
                    if merge(gh, {**f, "bucket": v["bucket"]}, dry_run, log, stopped):
                        merged = True
                        event(st, now, "merged", f)
                        lines.append(f"merged {repo}#{f['pr']} at `{f['sha'][:7]}` (sorted it itself)")
                        board[-1]["bucket"] = "merged"
                elif v["bucket"] == "fix" and busy(st, repo, f["pr"]):
                    # our last fix there is still being watched (maybe owed an undo), by this sort or by the
                    # handoff's suggestion job: no new fix on top of it
                    board[-1].update(bucket="wait", why="waiting on CI for the night shift's last fix")
                elif v["bucket"] == "fix" and f"{repo}#{f['pr']}@{f['sha']}:{v['fix']}" in st.get("fix_tried", []):
                    # tried at this exact commit and the tests said no: a person looks, no retry every pass
                    board[-1].update(bucket="hold", why=f"the night shift tried a {v['fix']} fix and the tests "
                                     "said no", needs="ch")
                elif v["bucket"] == "fix" and f["ours"] and not in_flight:
                    # one fix in flight per repo: an update or a pushed fix moves main's line for the rest
                    if dry_run:
                        log(f"night shift (dry run): would try a {v['fix']} fix on {repo}#{f['pr']}")
                        continue
                    got = fixer(f, v)  # {"kind": "pushed" | "fixed" | "fix_failed", "line": ...} or None
                    in_flight = got is not None  # a fixer that did nothing doesn't take the repo's one slot
                    if got:
                        lines.append(got["line"])
                        event(st, now, got["kind"], f, got["line"])
                        if got["kind"] == "fix_failed":
                            tried = st.setdefault("fix_tried", [])
                            tried.append(f"{repo}#{f['pr']}@{f['sha']}:{v['fix']}")
                            del tried[:-200]
                elif v["needs"] == "author" and cfg.get("outside_comments", True) and not f["ours"]:
                    outside_note(gh, f, v, dry_run, log, stopped)
                elif v["bucket"] == "wait" and f.get("stale_review") and f["checks"][0] == "green":
                    ask_review(gh, f, dry_run, log, stopped)
            except (urllib.error.URLError, OSError, ValueError, KeyError, PermissionError) as e:
                log(f"~ night shift: {repo}#{p.get('number')} skipped this pass: {e}")
    st["sorted"] = {"t": now, "board": board}
    return lines


# ---------------------------------------------------------------- bot-raised issues

def bot_issue(i):
    u = i.get("user") or {}
    return "pull_request" not in i and (u.get("type") == "Bot" or str(u.get("login", "")).endswith("[bot]"))


def sort_issue(repo, i, cfg):
    """robot / claude / ch for one bot-raised issue, with the reason. Pure."""
    labels = {str(x.get("name", "")).lower() for x in i.get("labels") or []}
    if repo in SITE_REPOS or labels & CH_LABELS:
        return "ch", "site repo (a fix there deploys)" if repo in SITE_REPOS else "labeled for you"
    if CH_WORDS.search(i.get("title") or ""):
        return "ch", "touches " + CH_WORDS.search(i["title"]).group(0).lower()
    if labels & ROBOT_LABELS:
        return "robot", "on the contributor shelf" if labels & {"good first issue", "help wanted"} else "a bot job has it"
    return "claude", "needs a Claude session"


class Public:
    """Read-only, no token: GitHub's public API, for a public repo the app isn't installed on (60 reads an hour)."""

    def pages(self, path, limit=10):
        out = []
        for page in range(1, limit + 1):
            req = urllib.request.Request(f"https://api.github.com{path}&per_page=100&page={page}",
                                         headers={"Accept": "application/vnd.github+json",
                                                  "User-Agent": "night-clerk"})
            with urllib.request.urlopen(req, timeout=30) as r:
                got = json.loads(r.read().decode("utf-8"))
            out += got
            if len(got) < 100:
                return out
        return out


def issues(cfg, st, now, log, gh_for, stopped=lambda: False, public=None):
    """Sort every open bot-raised issue, and list open PRs on pr_watch_repos (the profile and the site: our tools
    open those as CH, so nothing there ever notifies him). A repo the app can't read is read through the public
    API instead, and the ping says so. Saves st["issues"] = {"t", "board", "prs", "unread", "public"}."""
    if now < float(st.get("next_issue_sort") or 0):
        return
    st["next_issue_sort"] = now + float(cfg.get("sort_every_minutes") or 30) * 60
    skip = {(str(x.get("repo", "")).lower(), int(x.get("number") or 0))
            for x in (cfg.get("ping_issue") or {}, cfg.get("night_shift_issue") or {})}
    sort_repos = [r.lower() for r in cfg.get("issue_sort_repos") or []]
    pr_repos = [r.lower() for r in cfg.get("pr_watch_repos") or []]
    board, prs, unread, via_public = [], [], [], []
    for repo in dict.fromkeys(sort_repos + pr_repos):
        if stopped():
            return
        path = f"/repos/{repo}/issues?state=open&sort=created&direction=asc"
        try:
            found = gh_for(repo).pages(path, ISSUE_PAGES)
        except (urllib.error.URLError, OSError, ValueError, KeyError, PermissionError) as e:
            try:
                found = (public or Public()).pages(path, ISSUE_PAGES)
                via_public.append(repo)
            except (urllib.error.URLError, OSError, ValueError, KeyError) as e2:
                log(f"~ night shift: couldn't read {repo}'s issues this pass: {e}; public read: {e2}")
                unread.append(repo)
                continue
        if len(found) >= ISSUE_PAGES * 100:  # the issues list holds PRs too: say it was cut short, never hide it
            log(f"~ night shift: {repo} has over {ISSUE_PAGES * 100} open issues and PRs; read only those")
            unread.append(f"{repo} (past the first {ISSUE_PAGES * 100})")
        for i in found:
            if "pull_request" in i:
                if repo in pr_repos:
                    prs.append({"repo": repo, "pr": i["number"], "title": i.get("title", ""),
                                "url": i.get("html_url", ""), "opened": stamp(i.get("created_at")),
                                "draft": bool(i.get("draft"))})
                continue
            if repo not in sort_repos or not bot_issue(i) or STANDING.search(i.get("title") or "") \
                    or (repo, i.get("number")) in skip:
                continue
            bucket, why = sort_issue(repo, i, cfg)
            board.append({"repo": repo, "pr": i["number"], "title": i.get("title", ""), "url": i.get("html_url", ""),
                          "bucket": bucket, "why": why, "opened": stamp(i.get("created_at"))})
    st["issues"] = {"t": now, "board": board, "prs": prs, "unread": unread, "public": via_public}


def age(seconds):
    h = int(seconds // 3600)
    return f"{h // 24} days" if h >= 48 else f"{h} h"


# ---------------------------------------------------------------- the fast lane

NUDGE_MARK = "<!-- night-shift:nudge -->"


def nudge(cfg, st, now, log, gh_for, owner, stopped=lambda: False):
    """Don't make CH wait for 10 PM when only he can move a PR: one @mention per PR, right away, once it has
    waited nudge_after_hours (1). Covers PRs held for his OK and every open PR on pr_watch_repos (the profile and
    the site, which nothing else ever notifies him about). On a repo the app can't comment on, the mention goes on
    the ping issue instead, with the link. Never repeated for the same PR. Returns the PRs it nudged."""
    after = float(cfg.get("nudge_after_hours", 1)) * 3600
    held = [b for b in (st.get("sorted") or {}).get("board") or [] if b.get("bucket") == "hold"
            and b.get("needs") == "ch"]
    watched = (st.get("issues") or {}).get("prs") or []
    done, out = st.get("nudged"), []
    if not isinstance(done, dict):  # {"repo#pr": last time it was a candidate}; an old list carries over
        done = st["nudged"] = {k: now for k in done or []}
    where = cfg.get("ping_issue") or cfg.get("night_shift_issue") or {}
    for b in held + watched:
        key = f"{b['repo']}#{b['pr']}"
        if key in done:
            done[key] = now  # still waiting: keep the record as long as the PR keeps showing up
            continue
        if b.get("draft") or not b.get("opened") or now - b["opened"] < after:
            continue
        why = b.get("why") or "opened as you, so GitHub never told you"
        body = f"@{owner} this one needs you: {why}. {NUDGE_MARK}"
        if cfg.get("dry_run", True):
            log(f"night shift (dry run): would nudge {owner} on {key}")
        else:
            if stopped():
                return out
            try:
                gh_for(b["repo"]).call("POST", f"/repos/{b['repo']}/issues/{b['pr']}/comments", {"body": body})
            except (urllib.error.URLError, OSError, ValueError, KeyError, PermissionError) as e:
                if stopped():  # the switch may have gone on while that first try failed
                    return out
                if not where.get("repo"):
                    log(f"~ night shift: couldn't nudge on {key} and there's no ping issue: {e}")
                    continue
                gh_for(str(where["repo"]).lower()).call(
                    "POST", f"/repos/{str(where['repo']).lower()}/issues/{int(where['number'])}/comments",
                    {"body": f"@{owner} {link(b)} {b.get('title', '')} needs you: {why}. {NUDGE_MARK}"})
            log(f"night shift: nudged {owner} on {key}")
        done[key] = now
        out.append(key)
    for key in [k for k, t in done.items() if t < now - 30 * 86400]:
        del done[key]  # gone from every list for a month: merged or closed long ago
    return out


# ---------------------------------------------------------------- the 10 PM ping

def local(now, cfg):
    off = cfg.get("utc_offset_hours")
    if off is None:
        return datetime.fromtimestamp(now)
    return datetime.fromtimestamp(now, timezone(timedelta(hours=off)))


def link(x):
    short = x["repo"].split("/")[-1]
    return f"[{short} #{x['pr']}]({x['url']})" if x.get("url") else f"{short} #{x['pr']}"


def ping_body(owner, when, board, events, issue_board=(), unread=(), now=0, alert_hours=6, watch_prs=(),
              via_public=()):
    """The daily "where you're needed" comment. Pure, for the tests and the sample."""
    who = {"ch": "needs you", "claude": "needs Claude", "robot": "robots on it"}
    old = sorted((b for b in issue_board if now - b["opened"] > alert_hours * 3600),
                 key=lambda b: ("ch", "claude", "robot").index(b["bucket"]))
    needs = [b for b in board if b["bucket"] == "hold" and b.get("needs") == "ch"]
    author = [b for b in board if b["bucket"] == "hold" and b.get("needs") == "author"]
    held = [b for b in board if b["bucket"] == "hold" and not b.get("needs")]
    waiting = [b for b in board if b["bucket"] in ("wait", "fix")]
    merged = [e for e in events if e["kind"] == "merged"]
    fixed = [e for e in events if e["kind"] == "fixed"]
    failed = [e for e in events if e["kind"] == "fix_failed"]
    out = [f"@{owner} **Where you're needed** · {when}", ""]
    if needs:
        out += [f"**Needs you ({len(needs)})**", ""] + [f"- {link(b)} {b['title']}: {b['why']}" for b in needs] + [""]
    else:
        out += ["**Nothing needs you tonight.**", ""]
    if old or unread:
        out += [f"**Bot issues open over {alert_hours} h ({len(old)})**", ""]
        out += [f"- {link(b)} {b['title']}: {who[b['bucket']]} ({b['why']}), open {age(now - b['opened'])}"
                for b in old]
        out += [f"- couldn't read {r}'s issues (is the app installed there?)" for r in unread] + [""]
    if watch_prs:  # profile and site PRs: opened as CH, so GitHub never notifies him about them
        out += [f"**Open on profile and site ({len(watch_prs)})**", ""]
        out += [f"- {link(b)} {b['title']}{' (draft)' if b.get('draft') else ''}, open {age(now - b['opened'])}"
                for b in watch_prs] + [""]
    if via_public:
        out += ["<sub>Read through GitHub's public API (the Night Clerk app isn't installed there): "
                + ", ".join(via_public) + "</sub>", ""]
    tally = f"Merged {len(merged)} · fixed {len(fixed)} · holding {len(needs) + len(author) + len(held)}"
    out += [tally, ""]
    sections = (("Merged since last ping", merged, lambda e: f"- {link(e)} {e['title']}"),
                ("Fixed by the night shift", fixed, lambda e: f"- {link(e)} {e['note']}"),
                ("Tried a fix, tests said no (nothing pushed)", failed, lambda e: f"- {link(e)} {e['note']}"),
                ("Waiting on the contributor", author, lambda b: f"- {link(b)} {b['why']}"),
                ("Held", held, lambda b: f"- {link(b)} {b['why']}"),
                ("In progress", waiting, lambda b: f"- {link(b)} {b['why']}"))
    for title, items, line in sections:
        if items:
            out += [f"<details><summary>{title} ({len(items)})</summary>", ""] + [line(x) for x in items] + [
                "", "</details>", ""]
    out += ["<sub>Night shift on the maintainer's PC. Plain code sorts and merges; the tests judge every fix. "
            "Off: a file named NIGHT_SHIFT_OFF in the Night Clerk folder.</sub>", "", PING_MARK]
    return "\n".join(out)


def ping(cfg, st, now, log, gh_for, owner, stopped):
    """Post the day's ping once, on the first pass at or after ping_hour. Skipped when there's nothing to say."""
    where = cfg.get("ping_issue") or cfg.get("night_shift_issue") or {}
    repo, number = str(where.get("repo", "")).lower(), int(where.get("number") or 0)
    t = local(now, cfg)
    day = t.strftime("%Y-%m-%d")
    if not repo or number <= 0 or t.hour < int(cfg.get("ping_hour", 22)) or st.get("last_ping_day") == day:
        return None
    since = float(st.get("last_ping") or now - 86400)
    events = [e for e in st.get("events") or [] if e["t"] > since]
    board = (st.get("sorted") or {}).get("board") or []
    got = st.get("issues") or {}
    alert = float(cfg.get("issue_alert_hours", 6)) * 3600
    old = [b for b in got.get("board") or [] if now - b["opened"] > alert]  # a fresh bot issue alone is no news
    if not events and not board and not old and not got.get("unread") and not got.get("prs"):
        st["last_ping_day"], st["last_ping"] = day, now
        return None
    when = t.strftime("%a %b %d, %I %p").replace(" 0", " ")
    body = ping_body(owner, when, board, events, got.get("board") or [], got.get("unread") or [], now,
                     float(cfg.get("issue_alert_hours", 6)), got.get("prs") or [], got.get("public") or [])
    if cfg.get("dry_run", True):
        log(f"night shift (dry run): would post tonight's ping on {repo}#{number}:\n{body}")
        st["last_ping_day"], st["last_ping"] = day, now
        return body
    if stopped():
        return None
    gh_for(repo).call("POST", f"/repos/{repo}/issues/{number}/comments", {"body": body})
    st["last_ping_day"], st["last_ping"] = day, now
    log(f"night shift: posted tonight's ping on {repo}#{number}")
    return body

