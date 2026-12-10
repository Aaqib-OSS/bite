"""The night shift: a robot that merges your ready pull requests while you sleep, after it earns the right.

Every run it looks at each open pull request and puts it in one bucket, by plain rules (no AI anywhere):

- merge: every check green, nothing open, quiet for a while, and an author it may merge for.
- wait: CI still running, GitHub still working out mergeability, or a push too recent.
- hold: a person has to decide (a draft, a hold label, a protected path, changes requested, an open review
  thread, a red check, a conflict, no CI at all, or an outside contributor nobody with write access approved).

A newly hired night shift is ON PROBATION. It merges nothing. It writes down what it WOULD have merged, then
watches what you do with those pull requests:

- agreed: you merged exactly that commit (or only merged main into it first).
- not ready: you closed it, or pushed real changes before merging. The probation clock starts over.

When it has been on probation for probation-days and has at least min-calls agreed calls with zero misses since
the last reset, it earns merge rights and says so in a comment. If one of its own merges is later reverted or its
checks go red on the default branch, it loses them and goes back on probation. Its whole record lives in one issue,
"Night shift report", edited in place each run, with every call linked.

Run by action.yml. Config comes from the action's inputs (INPUT_* environment variables). Standard library only.
"""
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

HOME = "https://github.com/connabyss/night-shift"
STATE_MARK = "<!-- night-shift:state "
GREEN = {"success", "skipped", "neutral"}
HOLD_LABELS = {"hold", "do not merge", "do-not-merge", "wip", "work in progress", "blocked"}
WRITERS = {"OWNER", "MEMBER", "COLLABORATOR"}
DEFAULT_AUTHORS = {"dependabot[bot]", "renovate[bot]"}
THREADS = """query($owner: String!, $name: String!, $pr: Int!, $after: String) {
  repository(owner: $owner, name: $name) { pullRequest(number: $pr) {
    reviewThreads(first: 100, after: $after) { nodes { isResolved } pageInfo { hasNextPage endCursor } } } } }"""
KEEP = 60  # calls kept in the record
DAY = 86400.0


# ---------------------------------------------------------------- small helpers

def stamp(text):
    """GitHub's "2026-12-10T06:20:11Z" as seconds since 1970; 0 when missing."""
    if not text:
        return 0.0
    return datetime.strptime(text[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def day(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def words(text):
    return {w.strip().lower() for w in (text or "").split(",") if w.strip()}


def config(env=None):
    env = os.environ if env is None else env

    def get(name, default):
        return (env.get("INPUT_" + name.upper().replace("-", "_")) or "").strip() or default

    repo = get("repo", env.get("GITHUB_REPOSITORY", ""))
    return {
        "repo": repo,
        "owner": repo.split("/")[0].lower(),
        "token": get("token", env.get("GITHUB_TOKEN", "")),
        "probation_days": float(get("probation-days", "7")),
        "min_calls": int(get("min-calls", "3")),
        "quiet_minutes": float(get("quiet-minutes", "60")),
        "authors": words(get("authors", "")) | DEFAULT_AUTHORS,
        "hold_paths": [p for p in words(get("hold-paths", ".github/"))],
        "ignore_checks": words(get("ignore-checks", "")),
        "merge_method": get("merge-method", "squash"),
        "max_merges": int(get("max-merges", "1")),
        "earn": get("earn-merge-rights", "true").lower() == "true",
        "dry_run": get("dry-run", "false").lower() == "true",
        "title": get("report-title", "Night shift report"),
        "run_url": (f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo}/actions/runs/{env['GITHUB_RUN_ID']}"
                    if env.get("GITHUB_RUN_ID") else ""),
    }


# ---------------------------------------------------------------- the rules (pure, so the tests walk every one)

def protected(files, hold_paths):
    """The first changed file under a hold path, or ""."""
    for f in files:
        for name in (f.get("filename") or "", f.get("previous_filename") or ""):
            for p in hold_paths:
                if name and (name.startswith(p) if p.endswith("/") else name == p):
                    return name
    return ""


def check_state(runs, statuses, ignore):
    """("green" | "red" | "waiting" | "none", names of red checks) from check runs and commit statuses."""
    runs = [r for r in runs if (r.get("name") or "").lower() not in ignore]
    statuses = [s for s in statuses if (s.get("context") or "").lower() not in ignore]
    if not runs and not statuses:
        return "none", []
    if any(r.get("status") != "completed" for r in runs) or any(s.get("state") == "pending" for s in statuses):
        return "waiting", []
    red = sorted({r.get("name", "?") for r in runs if r.get("conclusion") not in GREEN}
                 | {s.get("context", "?") for s in statuses if s.get("state") != "success"})
    return ("red", red) if red else ("green", [])


def latest_reviews(reviews):
    """Each reviewer's latest review that counts (comments don't change a verdict)."""
    last = {}
    for r in sorted(reviews, key=lambda r: r.get("submitted_at") or ""):
        if r.get("state") in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            last[(r.get("user") or {}).get("login", "")] = r
    return last


def sort(f, cfg, now):
    """One pull request's bucket. Returns {"bucket": merge|wait|hold, "why": plain words}."""
    def out(bucket, why):
        return {"bucket": bucket, "why": why}

    if f["draft"]:
        return out("hold", "a draft")
    hit = sorted({x.lower() for x in f["labels"]} & HOLD_LABELS)
    if hit:
        return out("hold", f"labeled “{hit[0]}”")
    path = protected(f["files"], cfg["hold_paths"])
    if path:
        return out("hold", f"changes {path}, a path a person signs off on")
    if f["base"] != f["default_branch"]:
        return out("hold", f"targets {f['base']}, not {f['default_branch']}")
    revs = latest_reviews(f["reviews"])
    asked = sorted(who for who, r in revs.items() if r.get("state") == "CHANGES_REQUESTED")
    if asked:
        return out("hold", f"@{asked[0]} asked for changes")
    approved = any(r.get("state") == "APPROVED" and r.get("commit_id") == f["sha"]
                   and r.get("author_association") in WRITERS for r in revs.values())
    trusted = f["author"].lower() == cfg["owner"] or f["author"].lower() in cfg["authors"]
    if not trusted and not approved:
        return out("hold", f"from @{f['author']}: someone with write access approves it first")
    if f["mergeable_state"] == "dirty":
        return out("hold", "merge conflict")
    state, red = f["checks"]
    if state == "none":
        return out("hold", "no CI ran on it: the night shift only merges what tests have passed")
    if state == "waiting":
        return out("wait", "CI still running")
    if state == "red":
        return out("hold", f"{red[0]} is red" + (f" (and {len(red) - 1} more)" if len(red) > 1 else ""))
    if f["threads"] is None:
        return out("wait", "couldn't read the review threads this time")
    if f["threads"]:
        return out("hold", f"{f['threads']} open review thread" + ("s" if f["threads"] > 1 else ""))
    quiet = (now - f["pushed"]) / 60
    if quiet < cfg["quiet_minutes"]:
        return out("wait", f"last push {int(quiet)} min ago; waits {int(cfg['quiet_minutes'])} so people can look")
    if f["mergeable_state"] in (None, "unknown"):
        return out("wait", "GitHub is still working out if it can merge")
    if f["mergeable_state"] == "behind":
        return out("hold", f"behind {f['default_branch']} and the branch rules want it up to date")
    if f["mergeable_state"] == "blocked":
        return out("hold", "the branch rules block it (a required review or check)")
    if f["mergeable_state"] not in ("clean", "has_hooks", "unstable"):
        return out("wait", f"GitHub says {f['mergeable_state']}")
    return out("merge", "every check green, nothing open" + (", approved" if approved and not trusted else ""))


def diff_hash(files):
    """A fingerprint of what a pull request changes: each file's name and its added and removed lines. Line numbers
    and unchanged context lines are left out, because merging main can move or edit those without touching the change
    itself. A file GitHub sends without a patch (a binary, or one too big) counts by its content's blob sha."""
    h = hashlib.sha256()
    for f in sorted(files, key=lambda f: f.get("filename") or ""):
        h.update((f.get("filename") or "").encode() + b"\0" + (f.get("status") or "").encode() + b"\0")
        if f.get("patch") is None:
            h.update(b"blob:" + (f.get("sha") or "").encode() + b"\n")
        for line in (f.get("patch") or "").splitlines():
            if line[:1] in "+-":
                h.update(line.encode() + b"\n")
    return h.hexdigest()[:16]


def outcome(call, pr, files):
    """What became of one would-have-merged call. pr = the pull request now, files = its changed files now.
    agreed: merged, and it changes exactly what it changed when the call was made (merging main in, or a rebase,
    leaves that alone). not ready: closed unmerged, or its change is different now (merged or still open).
    pending: still open with the same change."""
    if pr.get("state") != "open" and not pr.get("merged_at"):
        return "not ready"  # closed without merging
    same = (pr.get("head") or {}).get("sha") == call["sha"] or diff_hash(files) == call.get("diff")
    if pr.get("state") == "open":
        return "pending" if same else "not ready"
    return "agreed" if same else "not ready"


def verdict(state, cfg, now):
    """Probation status from the record: ("probation" | "earned" | "advisor", plain words)."""
    since = state["clock"]
    tail = [c for c in state["calls"] if c["at"] >= since and c.get("by") != "merged"]
    agreed = sum(1 for c in tail if c["result"] == "agreed")
    days = (now - since) / DAY
    if not cfg["earn"]:
        return "advisor", "reports what it would merge; earn-merge-rights is off"
    if state.get("rights"):
        return "earned", f"has merge rights since {day(state['rights'])}"
    left = []
    if days < cfg["probation_days"]:
        left.append(f"day {int(days) + 1} of {int(cfg['probation_days'])}")
    if agreed < cfg["min_calls"]:
        left.append(f"{agreed} of {cfg['min_calls']} agreed calls")
    if left:
        return "probation", "on probation: " + ", ".join(left)
    return "probation", "probation passed"


def ready_to_earn(state, cfg, now):
    return (cfg["earn"] and not state.get("rights")
            and verdict(state, cfg, now)[1] == "probation passed")


# ---------------------------------------------------------------- GitHub

class GitHub:
    def __init__(self, token, api="https://api.github.com"):
        self.token, self.api = token, api

    def call(self, method, path, body=None):
        req = urllib.request.Request(self.api + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None)
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("User-Agent", "night-shift")
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
        return json.loads(raw) if raw else {}

    def get(self, path):
        return self.call("GET", path)

    def pages(self, path, most=10):
        out, sep = [], "&" if "?" in path else "?"
        for page in range(1, most + 1):
            got = self.get(f"{path}{sep}per_page=100&page={page}")
            items = got if isinstance(got, list) else next((v for v in got.values() if isinstance(v, list)), [])
            out += items
            if len(items) < 100:
                break
        return out

    def threads(self, repo, pr):
        owner, name = repo.split("/")
        open_count, after = 0, None
        for _ in range(20):  # 2,000 threads; past that it says "unknown" and the pull request waits
            got = self.call("POST", "/graphql", {"query": THREADS, "variables": {
                "owner": owner, "name": name, "pr": pr, "after": after}})
            if got.get("errors"):
                raise RuntimeError(got["errors"])
            page = got["data"]["repository"]["pullRequest"]["reviewThreads"]
            open_count += sum(1 for t in page["nodes"] if not t.get("isResolved"))
            if not page["pageInfo"]["hasNextPage"]:
                return open_count
            after = page["pageInfo"]["endCursor"]
        raise RuntimeError("too many review threads to read")


def facts(gh, repo, number, default_branch):
    pr = gh.get(f"/repos/{repo}/pulls/{number}")
    sha = pr["head"]["sha"]
    runs = gh.pages(f"/repos/{repo}/commits/{sha}/check-runs")
    statuses = (gh.get(f"/repos/{repo}/commits/{sha}/status") or {}).get("statuses") or []
    commit = gh.get(f"/repos/{repo}/commits/{sha}")
    try:
        threads = gh.threads(repo, number)
    except (urllib.error.URLError, RuntimeError, KeyError, TypeError):
        threads = None
    return {
        "pr": number, "sha": sha, "title": pr.get("title", ""), "url": pr.get("html_url", ""),
        "author": (pr.get("user") or {}).get("login", ""), "draft": bool(pr.get("draft")),
        "labels": [x.get("name", "") for x in pr.get("labels") or []],
        "files": gh.pages(f"/repos/{repo}/pulls/{number}/files", 30),
        "base": (pr.get("base") or {}).get("ref", ""), "default_branch": default_branch,
        "reviews": gh.pages(f"/repos/{repo}/pulls/{number}/reviews"),
        "mergeable_state": pr.get("mergeable_state"), "checks": None, "_runs": runs, "_statuses": statuses,
        "threads": threads, "pushed": stamp(((commit.get("commit") or {}).get("committer") or {}).get("date")),
    }


def load(gh, cfg):
    """The report issue and the state inside it; a fresh hire when there's none."""
    me = None
    for issue in gh.pages(f"/repos/{cfg['repo']}/issues?state=open", 3):
        # only an issue a bot or someone with write access opened counts: anyone can open an issue with this
        # title, and a forged record could hand out merge rights
        trusted = (issue.get("user") or {}).get("type") == "Bot" or issue.get("author_association") in WRITERS
        if (issue.get("title") == cfg["title"] and STATE_MARK in (issue.get("body") or "") and trusted
                and not issue.get("pull_request")):
            me = issue
            break
    if me:
        body = me["body"]
        # the state is always the last thing in the body; display text above it is escaped, but read from the end
        raw = body[body.rindex(STATE_MARK) + len(STATE_MARK):].split(" -->", 1)[0]
        return me, json.loads(raw)
    return None, {"hired": None, "clock": None, "rights": None, "calls": [], "shifts": 0}


def record(gh, cfg, state, now, notes):
    """Score pending calls, and check the shift's own merges for reverts or red checks."""
    repo = cfg["repo"]
    for c in state["calls"]:
        if c["result"] != "pending" or c.get("by") == "merged":
            continue
        pr = gh.get(f"/repos/{repo}/pulls/{c['pr']}")
        same_head = (pr.get("head") or {}).get("sha") == c["sha"]
        files = [] if same_head else gh.pages(f"/repos/{repo}/pulls/{c['pr']}/files", 30)
        c["result"] = outcome(c, pr, files)
        if c["result"] == "not ready":
            c["settled"] = now
            state["clock"] = now
            notes.append(f"Call on [#{c['pr']}]({c['url']}) missed: it wasn't ready (you "
                         f"{'changed it' if pr.get('merged_at') or pr.get('state') == 'open' else 'closed it'}). "
                         "The probation clock starts over.")
        elif c["result"] == "agreed":
            c["settled"] = now
    for c in list(state["calls"]):
        if c.get("by") != "merged" or c["result"] != "pending":
            continue
        if not c.get("merge_sha"):  # written down just before a merge; did the merge happen?
            pr = gh.get(f"/repos/{repo}/pulls/{c['pr']}")
            if not pr.get("merged_at") or (pr.get("head") or {}).get("sha") != c["sha"]:
                state["calls"].remove(c)
                continue
            c["merge_sha"] = pr.get("merge_commit_sha")
        bad = merged_went_bad(gh, repo, c)
        if bad:
            c["result"] = bad
            state["rights"] = None
            state["clock"] = now
            notes.append(f"My merge of [#{c['pr']}]({c['url']}) {bad}. Merge rights handed back; "
                         "back on probation.")
        elif now - c["at"] > 3 * DAY:
            c["result"] = "held up"


def merged_went_bad(gh, repo, c):
    """"was reverted" or "went red on the default branch" for one of the shift's own merges, else ""."""
    sha = c.get("merge_sha")
    if not sha:
        return ""
    runs = gh.pages(f"/repos/{repo}/commits/{sha}/check-runs", 3)
    statuses = (gh.get(f"/repos/{repo}/commits/{sha}/status") or {}).get("statuses") or []
    if (any(r.get("status") == "completed" and r.get("conclusion") not in GREEN for r in runs)
            or any(st.get("state") in ("failure", "error") for st in statuses)):
        return "went red on the default branch"
    for commit in gh.get(f"/repos/{repo}/commits?since={iso(c['at'])}&per_page=100") or []:
        if f"This reverts commit {sha}" in ((commit.get("commit") or {}).get("message") or ""):
            return "was reverted"
    return ""


# ---------------------------------------------------------------- the report

def report(cfg, state, board, status, now):
    mode, why = status
    calls = [c for c in state["calls"] if c.get("by") != "merged"]
    agreed = sum(1 for c in calls if c["result"] == "agreed")
    missed = sum(1 for c in calls if c["result"] == "not ready")
    merged = [c for c in state["calls"] if c.get("by") == "merged"]
    headline = {"earned": "🌙 On shift, with merge rights", "advisor": "🌙 On shift, advising only",
                "probation": "🌙 On probation"}[mode]
    lines = [f"## {headline}", "",
             f"**{why[0].upper() + why[1:]}.** Would-have-merged calls so far: **{len(calls)}**, "
             f"**{agreed}** agreed with what you did, **{missed}** missed"
             + (f". Merged by itself: **{len(merged)}**, "
                f"{sum(1 for c in merged if c['result'] in ('was reverted', 'went red on the default branch'))} went bad"
                if merged else "") + ".", "",
             f"Last shift: {day(now)}" + (f" · [run log]({cfg['run_url']})" if cfg["run_url"] else "")
             + f" · hired {day(state['hired'])[:10]}", ""]
    lines += ["### Tonight's board", ""]
    if board:
        lines += ["| Pull request | Call | Why |", "|---|---|---|"]
        for b in board:
            call = {"merge": "✅ merged" if b.get("done") else "🟢 would merge", "wait": "⏳ wait", "hold": "✋ hold"}
            lines.append(f"| [#{b['pr']} {esc(b['title'])[:60]}]({b['url']}) | {call[b['bucket']]} | {esc(b['why'])} |")
    else:
        lines.append("No open pull requests. Quiet night.")
    lines += ["", "### The record", ""]
    shown = sorted(state["calls"], key=lambda c: c["at"], reverse=True)[:20]
    if shown:
        lines += ["| When | Pull request | Call | What happened |", "|---|---|---|---|"]
        for c in shown:
            mine = c.get("by") == "merged"
            what = ("⏳ merged; watching it for 3 days" if mine and c["result"] == "pending"
                    else RESULT.get(c["result"], c["result"]))
            lines.append(f"| {day(c['at'])[:10]} | [#{c['pr']}]({c['url']}) at `{c['sha'][:7]}` | "
                         f"{'merged it' if mine else 'would merge'} | {what} |")
    else:
        lines.append("No calls yet. It makes one when a pull request is ready to merge.")
    lines += ["", "<details><summary>How probation works</summary>", "",
              (f"For its first {int(cfg['probation_days'])} days the night shift merges nothing. It writes down each "
              "pull request it would have merged, pinned to the exact commit, then watches what you do. You merge "
              "that commit: agreed. You close it or push real changes first: missed, and the clock starts over. "
              f"After {int(cfg['probation_days'])} days with at least {cfg['min_calls']} agreed calls and no misses, "
              "it earns merge rights (unless `earn-merge-rights: false`). If one of its own merges is reverted or "
              "goes red, it hands them back."), "", "</details>", "",
              (f"<sub>Staffed by [the night shift]({HOME}): plain rules on GitHub Actions, no AI, no key, $0. "
              f"Its rules and its code are one file you can read.</sub>"), "",
              STATE_MARK + json.dumps(state, separators=(",", ":")) + " -->"]
    return "\n".join(lines)


RESULT = {"agreed": "✅ you merged that commit", "not ready": "❌ missed: it wasn't ready",
          "pending": "⏳ still open", "held up": "✅ held up (3 days, no revert, checks green)",
          "was reverted": "❌ reverted", "went red on the default branch": "❌ checks went red after merging"}


def esc(text):
    """Pull request titles are written by anyone: keep them from breaking the table or faking an HTML comment
    (the state lives in one)."""
    text = (text or "").replace("\n", " ").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([|\\])", r"\\\1", text)


# ---------------------------------------------------------------- one shift

def shift(gh, cfg, now, log=print):
    repo = cfg["repo"]
    info = gh.get(f"/repos/{repo}")
    default_branch = info.get("default_branch", "main")
    issue, state = load(gh, cfg)
    first = state["hired"] is None
    if first:
        state["hired"] = state["clock"] = now
    notes = []
    record(gh, cfg, state, now, notes)
    if ready_to_earn(state, cfg, now):
        state["rights"] = now
        notes.append(f"Probation passed: {int(cfg['probation_days'])}+ days, "
                     f"{cfg['min_calls']}+ agreed calls, no misses. From the next ready pull request on, "
                     "I merge it myself. Set `earn-merge-rights: false` to keep me advising only.")
    mode = verdict(state, cfg, now)
    board, merges = [], 0
    seen, open_now = state.setdefault("seen", {}), set()
    for p in gh.pages(f"/repos/{repo}/pulls?state=open", 5):
        f = facts(gh, repo, p["number"], default_branch)
        f["checks"] = check_state(f.pop("_runs"), f.pop("_statuses"), cfg["ignore_checks"])
        # a commit's date can be days old when it's pushed, so the quiet clock also starts when a head is first seen
        mark = seen.get(str(f["pr"]))
        if not mark or mark[0] != f["sha"]:
            mark = seen[str(f["pr"])] = [f["sha"], now]
        f["pushed"] = max(f["pushed"], mark[1])
        open_now.add(str(f["pr"]))
        v = sort(f, cfg, now)
        b = {"pr": f["pr"], "title": f["title"], "url": f["url"], "sha": f["sha"], **v}
        if v["bucket"] == "merge":
            # one open call per pull request: a new head with the same change keeps the first call, so one merge
            # can never count as two agreements
            known = {(c["pr"], c["sha"]) for c in state["calls"]}
            known |= {(c["pr"], f["sha"]) for c in state["calls"] if c["result"] == "pending" and c["pr"] == f["pr"]}
            if mode[0] == "earned" and merges < cfg["max_merges"]:
                if cfg["dry_run"] or issue is None:
                    log(f"dry run: would merge #{f['pr']} at {f['sha'][:7]}")
                else:
                    # write the intent down first, so a merge that lands before a later step fails is still
                    # watched next run (record() checks whether it really merged)
                    call = {"pr": f["pr"], "sha": f["sha"], "url": f["url"], "at": now, "by": "merged",
                            "merge_sha": None, "result": "pending", "diff": diff_hash(f["files"])}
                    state["calls"].append(call)
                    gh.call("PATCH", f"/repos/{repo}/issues/{issue['number']}",
                            {"body": report(cfg, state, board, mode, now)})
                    try:
                        done = gh.call("PUT", f"/repos/{repo}/pulls/{f['pr']}/merge",
                                       {"merge_method": cfg["merge_method"], "sha": f["sha"]})
                    except urllib.error.HTTPError as e:
                        state["calls"].remove(call)
                        b.update(bucket="hold", why=f"GitHub refused the merge ({e.code})")
                    else:
                        merges += 1
                        b["done"] = True
                        call["merge_sha"] = done.get("sha")
                        log(f"merged #{f['pr']} at {f['sha'][:7]}")
            elif (f["pr"], f["sha"]) not in known and mode[0] != "earned":
                state["calls"].append({"pr": f["pr"], "sha": f["sha"], "url": f["url"], "at": now,
                                       "result": "pending", "diff": diff_hash(f["files"])})
                log(f"call: would merge #{f['pr']} at {f['sha'][:7]}")
        board.append(b)
    state["calls"] = sorted(state["calls"], key=lambda c: c["at"])[-KEEP:]
    state["seen"] = {k: v for k, v in seen.items() if k in open_now}
    state["shifts"] = state.get("shifts", 0) + 1
    body = report(cfg, state, board, mode, now)
    if cfg["dry_run"]:
        log("dry run: report not written")
        return body, notes
    if issue is None:
        issue = gh.call("POST", f"/repos/{repo}/issues", {"title": cfg["title"], "body": body})
        notes.insert(0, f"Hired. I'm on probation for {int(cfg['probation_days'])} days: I merge nothing, I only "
                        "write down what I would have merged, and this issue keeps score.")
    else:
        gh.call("PATCH", f"/repos/{repo}/issues/{issue['number']}", {"body": body})
    for n in notes:  # comments only for news, so the owner gets one notification per real event
        gh.call("POST", f"/repos/{repo}/issues/{issue['number']}/comments",
                {"body": f"@{cfg['owner']} {n}\n\n<sub>[night shift]({HOME})</sub>"})
    return body, notes


def main(env=None):
    cfg = config(env)
    if not cfg["repo"] or not cfg["token"]:
        print("night shift: needs a repo and a token (the action passes both)")
        return 2
    now = datetime.now(timezone.utc).timestamp()
    body, notes = shift(GitHub(cfg["token"]), cfg, now)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(body.split(STATE_MARK)[0] + "\n")
    for n in notes:
        print("news:", n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
