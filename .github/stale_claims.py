"""Stale claims on starter issues: a friendly nudge after 7 days with no pull request, and the issue goes back to
everyone after 10. No AI involved: it only reads issue events and posts fixed text. Runs from
the Greeter (.github/workflows/welcome.yml). Set the repository variable STARTER_SHELF_OFF to true to stop it.

Local dry run: GITHUB_REPOSITORY=connabyss/<repo> python .github/stale_claims.py --dry-run
(STALE_NOW=2026-12-20T00:00:00Z pretends it is a later date.)
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys

NUDGE_DAYS = 7
FREE_DAYS = 10
LABEL = "good first issue"
FOOTER = "\n\n<sub>This note is automatic, from the greeter robot.</sub>"
BOT = "github-actions[bot]"  # who posts as the workflow's GITHUB_TOKEN; only its nudges count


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
        yield from batch
        if len(batch) < 100:
            return
        page += 1


def parse(ts):
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))


def decide(events, who, now):
    """What to do about who's claim, from the issue's timeline: (action, days, marker), action None, "nudge" or
    "free". Pure: no network, so the tests can feed it made-up timelines."""
    comments = [e for e in events if e.get("event") == "commented"]
    assigned = [parse(e["created_at"]) for e in events
                if e.get("event") == "assigned" and (e.get("assignee") or {}).get("login") == who]
    if not assigned:
        return None, 0, ""
    since = max(assigned)
    # The PR desk (.github/pr_desk.py) assigns them after their pull request is opened, and says so in a note of
    # its own: that pull request is their claim, however old (CodeRabbit on trawl PR 169).
    desk = {int(m) for c in comments if (c.get("user") or c.get("actor") or {}).get("login") == BOT
            for m in re.findall(r"<!-- pr-desk:claim:(\d+) -->", c.get("body") or "")}
    # A pull request by them that mentions this issue and was opened since this claim counts, open or merged.
    for e in events:
        src = (e.get("source") or {}).get("issue") or {}
        pr = src.get("pull_request") or {}
        if (e.get("event") == "cross-referenced" and src.get("pull_request")
                and (parse(src.get("created_at") or "1970-01-01T00:00:00Z") >= since
                     or (src.get("number") in desk and src.get("state") == "open"))
                and (src.get("user") or {}).get("login") == who
                and (src.get("state") == "open" or pr.get("merged_at"))):
            return None, 0, ""
    # Their own comment after the assignment also counts as still working on it.
    last_word = max([since] + [parse(c["created_at"]) for c in comments
                               if (c.get("user") or c.get("actor") or {}).get("login") == who])
    days = (now - last_word).days
    marker = f"<!-- stale-claims:nudge:{who}:{last_word.date()} -->"
    # Only a nudge the workflow itself posted counts, so nobody can fake one by pasting the marker.
    nudges = [parse(c["created_at"]) for c in comments
              if (c.get("user") or c.get("actor") or {}).get("login") == BOT and marker in (c.get("body") or "")]
    # The nudge promises FREE_DAYS - NUDGE_DAYS more days, counted from when it was actually sent.
    if days >= FREE_DAYS and nudges and (now - max(nudges)).days >= FREE_DAYS - NUDGE_DAYS:
        return "free", days, marker
    if days >= NUDGE_DAYS and not nudges:
        return "nudge", days, marker
    return None, days, marker


def check(repo, now, dry):
    actions = []
    for issue in pages(f"repos/{repo}/issues?state=open&labels={LABEL.replace(' ', '%20')}"):
        if "pull_request" in issue or not issue["assignees"]:
            continue
        n = issue["number"]
        events = list(pages(f"repos/{repo}/issues/{n}/timeline"))
        for who in [a["login"] for a in issue["assignees"]]:
            what, days, marker = decide(events, who, now)
            if what == "free":
                if not dry:
                    # Look again right before acting: a new comment, pull request or reassignment since the first
                    # read changes the answer, and then we leave the claim alone.
                    fresh = gh(f"repos/{repo}/issues/{n}")
                    still = [a["login"] for a in fresh["assignees"]]
                    if (fresh["state"] != "open" or who not in still
                            or LABEL not in [lb["name"] for lb in fresh.get("labels", [])]):
                        continue
                    if decide(list(pages(f"repos/{repo}/issues/{n}/timeline")), who, now)[0] != "free":
                        continue
                    gh("-X", "DELETE", f"repos/{repo}/issues/{n}/assignees", data={"assignees": [who]})
                    others = [x for x in still if x != who]
                    free = (f"so @{who}'s part is free again ({', '.join('@' + x for x in others)} still on it)"
                            if others else "so this one is open to everyone again")
                    gh(f"repos/{repo}/issues/{n}/comments", data={"body":
                       f"No pull request here for {days} days, {free}. Thanks for looking at it, @{who}! You're "
                       f"welcome to pick it back up or grab another one any time." + FOOTER})
                actions.append((n, "free", who))
            elif what == "nudge":
                actions.append((n, "nudge", who))
                if not dry:
                    gh(f"repos/{repo}/issues/{n}/comments", data={"body":
                       f"{marker}\nHey @{who}, how's this one going? No rush. If you're stuck, ask here and someone "
                       f"will help. If you've moved on, that's fine too: just say so. If there's no pull request "
                       f"or comment in {FREE_DAYS - NUDGE_DAYS} more days, it goes back to everyone." + FOOTER})
    return actions


def main():
    dry = "--dry-run" in sys.argv
    if os.environ.get("STARTER_SHELF_OFF", "").lower() == "true":
        print("STARTER_SHELF_OFF is true: doing nothing.")
        return 0
    repo = os.environ["GITHUB_REPOSITORY"]
    now = parse(os.environ["STALE_NOW"]) if os.environ.get("STALE_NOW") else dt.datetime.now(dt.timezone.utc)
    actions = check(repo, now, dry)
    for n, what, who in actions:
        print(f"#{n}: {what} @{who}{' (dry run)' if dry else ''}")
    print(f"{len(actions)} action(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
