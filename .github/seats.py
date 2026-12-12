"""Three small robots from the org chart (connabyss.github.io/room, "the company"), one file in every repo.
No AI anywhere: plain Python, this repo's own token, fixed text. Settings in .github/seats.json.

  smoke   README is the test. Runs the code blocks of the README's quick start in a clean box (daily, on Linux,
          macOS and Windows) and, when one breaks on main, files ONE starter issue with the log.
  nudge   Seven days after someone's first merged pull request, comes back once with an open starter issue in
          the files they already touched.
  clock   First-response clock. Times how long each outside issue or pull request waits for its first real
          reply, and after 12 hours of silence posts one holding reply that says what happens next.

Local dry runs (no writes): python .github/seats.py smoke --list
                            GITHUB_REPOSITORY=connabyss/<repo> python .github/seats.py nudge --dry-run
                            GITHUB_REPOSITORY=connabyss/<repo> python .github/seats.py clock --dry-run
Stop any of them with the repository variable SEATS_OFF set to "smoke", "nudge", "clock" or "all"
(several: comma-separated).
"""
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import file_issue  # noqa: E402  every robot opens its issues through the same door

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / ".github" / "seats.json").read_text(encoding="utf-8"))
OWNER = "connabyss"
STARTER = "good first issue"
FOOTER = "\n\n<sub>This note is automatic and has no AI in it: {what} ([how it works]({link})).</sub>"
SCRIPT_LINK = "https://github.com/{repo}/blob/main/.github/seats.py"
# The nudge goes out once per person across all of these, never once per repo (12-09: one person got three).
FAMILY = ("connabyss/bite", "connabyss/trawl", "connabyss/past-forever")
NAMES = {"connabyss/bite": "Bite", "connabyss/trawl": "Trawl", "connabyss/past-forever": "Past Forever"}


# ---------- GitHub (gh api, like the repo's other helpers) ----------

def gh(*args, data=None):
    cmd = ["gh", "api", *args]
    if data is not None:
        cmd += ["--input", "-"]
    for wait in (0, 20, 40, 60):  # search allows 30 calls a minute: wait out a rate limit, then try again
        time.sleep(wait)
        r = subprocess.run(cmd, input=json.dumps(data) if data is not None else None,
                           capture_output=True, text=True, encoding="utf-8")
        if r.returncode == 0 or "rate limit" not in (r.stdout + r.stderr).lower():
            break
    if r.returncode:
        raise subprocess.CalledProcessError(r.returncode, cmd, r.stdout, r.stderr)
    out = r.stdout
    return json.loads(out) if out.strip() else None


def pages(path, limit=1000):
    page, seen = 1, 0
    while seen < limit:
        sep = "&" if "?" in path else "?"
        batch = gh(f"{path}{sep}per_page=100&page={page}")
        if isinstance(batch, dict):  # search results
            if batch.get("incomplete_results"):
                raise RuntimeError(f"search came back incomplete: {path}")
            batch = batch.get("items", [])
        yield from batch
        seen += len(batch)
        if len(batch) < 100:
            return
        page += 1


def parse(ts):
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))


def is_bot(login):
    return login.endswith("[bot]") or login in ("dependabot", "github-actions")


def off(name):
    v = os.environ.get("SEATS_OFF", "").lower().replace(" ", "")
    return "all" in v.split(",") or name in v.split(",")


# ---------- smoke: the README is the test ----------

SHELLS = {"", "sh", "bash", "shell", "console", "powershell", "cmd"}
SAVE = re.compile(r"[Ss]ave (?:this|it) as `([^`/\\]+)`")
SKIP = "<!-- smoke: skip -->"
EXPECT = re.compile(r"#\s*(…\d+|ok:)")


def blocks(readme, starts):
    """The quick-start blocks: every fenced block with no language (or a shell one) between each start marker and
    the next ## heading. Gives (commands, file_to_save, expected) per block, in order. A block right after
    'Save this as `x`' is a file, not commands. A block right after <!-- smoke: skip --> is left out.
    Lines starting with '$ ' are commands and the lines under them are their output (checked loosely)."""
    lines = readme.splitlines()
    out = []
    for start in starts:
        at = next((i for i, l in enumerate(lines) if start in l), None)
        if at is None:
            raise SystemExit(f"README has no '{start}' any more: update .github/seats.json")
        i = at
        while i < len(lines):
            line = lines[i]
            if i > at and line.startswith("## "):
                break
            m = re.match(r"^```\s*(\S*)\s*$", line)
            if not m:
                i += 1
                continue
            lang = m.group(1).lower()
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            body = lines[i + 1:j]
            before = [l for l in lines[max(at, i - 6):i] if l.strip()]
            prev = before[-1] if before else ""
            save = SAVE.search(" ".join(before[-2:])) if before else None
            if SKIP in prev:
                pass
            elif save and lang in SHELLS | {"trawl", "forever", "text"}:
                out.append({"save": save.group(1), "text": "\n".join(body) + "\n"})
            elif lang in SHELLS:
                out.append(commands(body))
            i = j + 1
    return [b for b in out if b.get("save") or b.get("run")]


def commands(body):
    has_dollar = any(l.startswith("$ ") for l in body)
    run, expect = [], []
    for l in body:
        if not l.strip():
            continue
        if has_dollar:
            if l.startswith("$ "):
                run.append(l[2:])
            else:
                expect.append(l.strip())
            continue
        run.append(l)
        m = EXPECT.search(l)
        if m and m.group(1).startswith("…"):
            expect.append(m.group(1))
    return {"run": run, "expect": expect}


def shell(windows=os.name == "nt", which=shutil.which):
    """bash by its full path. On Windows that is Git's bash, found next to git itself: System32's bash.exe is the
    WSL launcher, and it can come first on PATH."""
    if windows:
        git = which("git")
        if git:
            root = Path(git).resolve().parent.parent  # ...\Git\cmd\git.exe -> ...\Git
            for c in (root / "bin" / "bash.exe", root / "usr" / "bin" / "bash.exe"):
                if c.exists():
                    return str(c)
        found = which("bash")
        if found and "system32" not in found.lower():
            return found
        raise SystemExit("~ no Git bash found (System32's bash.exe is WSL, which can't run the quick start)")
    return which("bash") or "bash"


def shown(command):
    """The command as the log shows it: without its "# …digits" comment, so the echo can't satisfy the check."""
    m = EXPECT.search(command)
    return command[:m.start()].rstrip() if m else command


def run_script(script, timeout):
    """(exit code, stdout, stderr). A run that hits the timeout comes back as a failure, never an exception,
    so the result file still gets written."""
    try:
        r = subprocess.run([shell(), "-c", script], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired as e:
        text = lambda b: (b.decode("utf-8", "replace") if isinstance(b, bytes) else (b or ""))
        return f"timeout after {timeout} s", text(e.stdout), text(e.stderr)


def smoke(argv):
    if hasattr(sys.stdout, "reconfigure"):  # Windows' console code page can't print every character a log holds
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    plan = blocks(readme, CONFIG["smoke"]["starts"])
    plan += CONFIG["smoke"].get("extra", [])  # README lines that live outside a code block (in a table, say)
    if "--list" in argv:
        for b in plan:
            print(f"save {b['save']}" if b.get("save") else "\n".join("$ " + c for c in b["run"]))
            for e in b.get("expect", []):
                print("  expect:", e)
        return 0
    if off("smoke"):
        print("SEATS_OFF says smoke is off")
        return 0
    box = Path(tempfile.mkdtemp(prefix="readme-smoke-"))
    script = ["set -eo pipefail", f"cd {json.dumps(box.as_posix())}"]
    expects = []
    for b in plan:
        if b.get("save"):
            (box / b["save"]).write_text(b["text"], encoding="utf-8", newline="\n")
            continue
        for c in b["run"]:
            script += [f"echo {json.dumps('$ ' + shown(c), ensure_ascii=False)}", c]
        expects += b["expect"]
    expects += CONFIG["smoke"].get("expect", [])  # what a working quick start always prints
    print("\n".join(script))
    print("----- running in a clean folder -----", flush=True)
    code, out, err = run_script("\n".join(script), CONFIG["smoke"].get("timeout", 900))
    log = (out + err)[-6000:]
    print(log)
    missing = [e for e in expects if e not in out]
    ok = code == 0 and not missing
    why = "" if ok else (f"exit code {code}" if code else "the output is missing: " + ", ".join(missing))
    Path(os.environ.get("SMOKE_OUT", box / "smoke.json")).write_text(
        json.dumps({"ok": ok, "why": why, "log": log}), encoding="utf-8")
    print("README quick start works" if ok else f"README quick start BROKE: {why}")
    return 0 if ok else 1


def median(xs):
    if not xs:
        return None
    mid = len(xs) // 2
    return xs[mid] if len(xs) % 2 else round((xs[mid - 1] + xs[mid]) / 2, 1)


def smoke_issue(argv):
    """Files ONE starter issue for a broken quick start (called by the workflow after the OS jobs, on main only).
    Reads the per-OS results from the folder in argv[0]; the other plain arguments name every system that should
    have sent one. A system with no result counts as broken."""
    repo = os.environ["GITHUB_REPOSITORY"]
    run = os.environ.get("RUN_URL", "")
    results = {}
    for f in sorted(Path(argv[0]).glob("*/smoke.json")):
        results[f.parent.name] = json.loads(f.read_text(encoding="utf-8"))
    for name in [a for a in argv[1:] if not a.startswith("--")]:
        results.setdefault(name, {"ok": False, "why": "this system sent no result (the job died before writing one)",
                                  "log": ""})
    broken = {k: v for k, v in results.items() if not v["ok"]}
    if not broken:
        print("every OS passed")
        return 0
    if off("smoke"):
        return 0
    mark = "<!-- seats:smoke -->"
    for i in pages(f"repos/{repo}/issues?state=open&labels=readme-smoke"):
        if mark in (i.get("body") or ""):
            print(f"already open: #{i['number']}")
            return 0
    names = ", ".join(broken)
    first = next(iter(broken.values()))
    body = (f"{mark}\nThe commands in the README's quick start stopped working on **{names}** "
            f"([the run]({run})). That is the first thing a stranger types, so it's worth fixing first.\n\n"
            f"What broke: {first['why']}\n\n<details><summary>The end of the log</summary>\n\n```\n"
            f"{first['log'][-3500:]}\n```\n</details>\n\n"
            "**To fix it:** run the README's quick start yourself in a fresh folder, find the line that fails, "
            "and fix the README or the code (whichever is wrong). `python .github/seats.py smoke --list` shows "
            "exactly which lines the robot runs. Comment here to claim it."
            + FOOTER.format(what="the README smoke robot runs the quick start every day on 3 systems",
                            link=SCRIPT_LINK.format(repo=repo)))
    if "--dry-run" in argv:
        print(body)
        return 0
    for name, color, desc in (("readme-smoke", "0c2c1f", "The README's quick start broke"),
                              (STARTER, "7057ff", "Good for newcomers")):
        try:
            gh(f"repos/{repo}/labels", "-X", "POST", "-f", f"name={name}", "-f", f"color={color}",
               "-f", f"description={desc}")
        except subprocess.CalledProcessError:
            pass  # it exists
    issue = file_issue.open_issue(repo, f"README quick start breaks on {names}", body, ["readme-smoke", STARTER],
                                  "contributor", *file_issue.via(gh))
    if issue:
        print("filed", issue["html_url"])
    return 0


# ---------- nudge: a second issue for a first-time contributor ----------

def touched_score(issue, files):
    """How well an issue fits the files someone touched: 3 per exact path named in the issue, 1 per file name or
    folder named. Pure, for the tests."""
    text = f"{issue.get('title', '')}\n{issue.get('body') or ''}"
    score = 0
    for f in files:
        name = f.rsplit("/", 1)[-1]
        folder = f.rsplit("/", 1)[0] + "/" if "/" in f else ""
        if f in text:
            score += 3
        elif re.search(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-])", text):
            score += 1
        elif folder and folder in text:
            score += 1
    return score


def pick_issue(issues, files):
    """The best open, unclaimed starter issue for someone who touched files: (issue, fits) or (None, False)."""
    free = [i for i in issues if not i.get("assignees") and "pull_request" not in i]
    if not free:
        return None, False
    best = max(free, key=lambda i: (touched_score(i, files), i["number"]))
    return best, touched_score(best, files) > 0


def helped_on(merged):
    """'Bite, Trawl and Past Forever': every repo in FAMILY where the person got a pull request merged."""
    names = [NAMES[r] for r in FAMILY if any(m["repository_url"].endswith("/repos/" + r) for m in merged)]
    return names[0] if len(names) < 2 else ", ".join(names[:-1]) + " and " + names[-1]


def nudge_text(login, pr, issue, fits, repo, helped=""):
    thanks = (f"You've helped on {helped}, which is really cool. " if helped and " and " in helped else "")
    where = ("It's in the same files you already know" if fits
             else "Nothing open touches the files you changed, but this one is free")
    return (f"<!-- seats:nudge -->\n@{login}, a week ago this merged. {thanks}Up for a second one? {where}: "
            f"#{issue['number']} ({issue['title']}). Comment there to claim it. No pressure either way, "
            "and thanks again."
            + FOOTER.format(what="the next-issue nudge comes back once, 7 days after a first merge",
                            link=SCRIPT_LINK.format(repo=repo)))


def repo_of(item):
    return item["repository_url"].split("/repos/", 1)[1]


def first_merge(merged):
    """The person's first merged pull request across FAMILY, as (repo, number). merged: search items. Every
    repo's run picks the same one, so the nudge can only go out from one repo even when all three run at
    once. Pure, for the tests."""
    if not merged:
        return None
    first = min(merged, key=lambda x: (x["closed_at"] or "9999", repo_of(x), x["number"]))
    return repo_of(first), first["number"]


def nudged_before(merged, comments_of):
    """True if any of the person's merged pull requests in FAMILY already carries a nudge."""
    return any("<!-- seats:nudge -->" in (c.get("body") or "")
               for m in merged for c in comments_of(repo_of(m), m["number"]))


def nudge(argv):
    if off("nudge"):
        print("SEATS_OFF says nudge is off")
        return 0
    repo = os.environ["GITHUB_REPOSITORY"]
    now = parse(os.environ["SEATS_NOW"]) if os.environ.get("SEATS_NOW") else dt.datetime.now(dt.timezone.utc)
    lo, hi = (now - dt.timedelta(days=14)).date(), (now - dt.timedelta(days=7)).date()
    q = f"repo:{repo} is:pr is:merged merged:{lo}..{hi} -author:{OWNER}"
    family = "+".join(f"repo:{r}" for r in FAMILY)
    issues = None
    for pr in pages(f"search/issues?q={q.replace(' ', '+')}", limit=200):
        login = pr["user"]["login"]
        if is_bot(login):
            continue
        p = gh(f"repos/{repo}/pulls/{pr['number']}")
        if not p.get("merged_at") or parse(p["merged_at"]) > now - dt.timedelta(days=7):
            continue
        merged = list(pages(f"search/issues?q={family}+is:pr+is:merged+author:{login}", limit=200))
        if first_merge(merged) != (repo, pr["number"]):
            continue  # not their first merged pull request in any of the repos: that one's run nudges, once
        if nudged_before(merged, lambda r, n: pages(f"repos/{r}/issues/{n}/comments")):
            continue
        if issues is None:
            issues = list(pages(f"repos/{repo}/issues?state=open&labels={STARTER.replace(' ', '%20')}"))
        files = [f["filename"] for f in pages(f"repos/{repo}/pulls/{pr['number']}/files")]
        open_prs = list(pages(f"repos/{repo}/pulls?state=open"))
        taken = {int(n) for p2 in open_prs for n in re.findall(r"#(\d+)", (p2.get("body") or "") + p2["title"])}
        issue, fits = pick_issue([i for i in issues if i["number"] not in taken], files)
        if not issue:
            print(f"#{pr['number']} {login}: no free starter issue to offer")
            continue
        text = nudge_text(login, pr, issue, fits, repo, helped_on(merged))
        print(f"#{pr['number']} {login} -> #{issue['number']} ({'fits' if fits else 'any'})")
        if "--dry-run" not in argv:
            gh(f"repos/{repo}/issues/{pr['number']}/comments", "-X", "POST", "-f", f"body={text}")
    return 0


# ---------- clock: first-response clock ----------

def first_reply(author, events):
    """When the first real reply came: the earliest comment or review by anyone but the author, leaving out
    automatic reviewers and greeters (config clock.not_replies) and our own holding reply. events: list of
    {who, at, body}. None = still waiting. Pure, for the tests."""
    skip = set(CONFIG["clock"]["not_replies"])
    times = [parse(e["at"]) for e in events
             if e["who"] != author and e["who"] not in skip and "<!-- seats:clock -->" not in (e.get("body") or "")]
    return min(times) if times else None


def events_of(repo, item):
    n = item["number"]
    ev = [{"who": c["user"]["login"], "at": c["created_at"], "body": c.get("body")}
          for c in pages(f"repos/{repo}/issues/{n}/comments")]
    if item.get("pull_request"):
        ev += [{"who": r["user"]["login"], "at": r["submitted_at"], "body": r.get("body")}
               for r in pages(f"repos/{repo}/pulls/{n}/reviews") if r.get("submitted_at") and r.get("user")]
        ev += [{"who": c["user"]["login"], "at": c["created_at"], "body": c.get("body")}
               for c in pages(f"repos/{repo}/pulls/{n}/comments")]
    return ev


def holding_text(kind, repo):
    nxt = ("CI and the review bots run first; then CH reads the diff, and either merges it, asks for a change, or "
           "says why not." if kind == "pull request" else
           "CH reads every issue and will answer here: a fix, a question back, or a plain no with the reason.")
    return ("<!-- seats:clock -->\nNobody has answered this yet, so here's where it stands. Bite, Trawl and Past "
            "Forever are kept by one person, CH, who works nights (US Eastern). This " + kind + " is in the "
            "queue. " + nxt + " Nothing for you to do meanwhile, unless you want to add details."
            + FOOTER.format(what="the first-response clock posts this once, after 12 hours with no reply",
                            link=SCRIPT_LINK.format(repo=repo)))


def clock(argv):
    repo = os.environ["GITHUB_REPOSITORY"]
    now = dt.datetime.now(dt.timezone.utc)
    since = (now - dt.timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    hold_after = dt.timedelta(hours=CONFIG["clock"]["hold_hours"])
    rows = []
    for item in pages(f"repos/{repo}/issues?state=all&since={since}&sort=created&direction=desc", limit=300):
        author = item["user"]["login"]
        made = parse(item["created_at"])
        if author == OWNER or is_bot(author) or made < now - dt.timedelta(days=30):
            continue
        ev = events_of(repo, item)
        first = first_reply(author, ev)
        kind = "pull request" if item.get("pull_request") else "issue"
        wait = ((first or now) - made).total_seconds() / 3600
        rows.append({"number": item["number"], "kind": kind, "url": item["html_url"], "author": author,
                     "hours": round(wait, 1), "answered": first is not None})
        held = any("<!-- seats:clock -->" in (e.get("body") or "") for e in ev)
        if (first is None and item["state"] == "open" and not held and now - made >= hold_after
                and not off("clock")):
            print(f"#{item['number']}: {wait:.0f} h with no reply, posting the holding reply", file=sys.stderr)
            if "--dry-run" not in argv:
                gh(f"repos/{repo}/issues/{item['number']}/comments", "-X", "POST",
                   "-f", f"body={holding_text(kind, repo)}")
    answered = sorted(r["hours"] for r in rows if r["answered"])
    out = {"repo": repo, "at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "window_days": 30,
           "median_hours": median(answered),
           "waiting": [r for r in rows if not r["answered"]], "items": rows}
    print(json.dumps(out, indent=1))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"## First-response clock, last 30 days\n\nMedian first reply: "
                    f"{out['median_hours']} h over {len(answered)} answered; {len(out['waiting'])} waiting.\n")
    return 0


def main(argv):
    cmds = {"smoke": smoke, "smoke-issue": smoke_issue, "nudge": nudge, "clock": clock}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    return cmds[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
