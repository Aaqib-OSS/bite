"""Wake: start a scheduled workflow when GitHub's own timer skipped it.

GitHub drops many scheduled runs when it's busy: on 2026-12-08 the Machine Room (room.yml, every half hour) got no
timed run at all for hours. Night Clerk's PC is on all day, so on each full pass it looks at the workflows listed
under "wake" in night_clerk.json and, when one has had no run of any kind for its every_minutes, starts it with
workflow_dispatch on the default branch. It only starts the workflows listed there and never touches anything else.

Off: a file named WAKE_OFF next to this one, or jobs.wake false.
"""
import re
import subprocess
import urllib.error
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
OFF = "WAKE_OFF"
FILE = re.compile(r"[A-Za-z0-9._-]+\.ya?ml")
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
BUSY = {"queued", "in_progress", "waiting", "pending", "requested"}


def stamp(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def due(gh, repo, workflow, every, now):
    """True when the workflow has no run going and none started in the last `every` seconds."""
    base = f"/repos/{repo}/actions/workflows/{workflow}/runs"
    for status in sorted(BUSY):  # a run still going can be older than the newest few: ask for each status
        if gh.get(f"{base}?status={status}&per_page=1").get("total_count"):
            return False
    runs = gh.get(f"{base}?per_page=5").get("workflow_runs") or []
    if any(r.get("status") in BUSY for r in runs):
        return False
    last = max((stamp(r["created_at"]) for r in runs), default=0)
    return now - last >= every


def run(cfg, state, now, log, token_for):
    """One look at every listed workflow. token_for(repo) gives a GitHub client that may start workflows there."""
    if not cfg.get("jobs", {}).get("wake") or (HERE / OFF).exists():
        return
    st = state.setdefault("wake", {})
    for item in cfg.get("wake") or []:
        try:  # one odd entry must not stop the pass: the other jobs still save their state and send the heartbeat
            repo, workflow = str(item.get("repo", "")), str(item.get("workflow", ""))
            every = int(item.get("every_minutes") or 0) * 60
        except (AttributeError, TypeError, ValueError):
            repo = workflow = ""
            every = 0
        key = f"{repo}/{workflow}"
        if not REPO.fullmatch(repo) or not FILE.fullmatch(workflow) or every < 600:
            log(f"~ wake: skipping {item!r}: needs owner/name, a .yml file name and every_minutes of 10 or more")
            continue
        if now - st.get(key, 0) < every:  # started it ourselves this slot: GitHub may not list the run yet
            continue
        try:
            gh = token_for(repo)
            if not due(gh, repo, workflow, every, now):
                continue
            if cfg.get("dry_run"):
                log(f"wake: would start {key} (dry run)")
                continue
            ref = item.get("ref") or gh.get(f"/repos/{repo}")["default_branch"]
            gh.post(f"/repos/{repo}/actions/workflows/{workflow}/dispatches", {"ref": ref})
            st[key] = now
            log(f"wake: started {key}, no run in {every // 60} min")
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError, AttributeError,
                subprocess.CalledProcessError) as e:  # CalledProcessError: openssl couldn't sign a fresh token
            log(f"~ wake: {key}: {e}. Trying again next pass.")
