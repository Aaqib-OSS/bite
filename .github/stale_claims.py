"""Stale claims on starter issues: a friendly nudge after 7 days with no pull request, and the issue goes back to
everyone after 10. No AI involved: it only reads issue events and posts fixed text. Runs from
the Greeter (.github/workflows/welcome.yml). Set the repository variable STARTER_SHELF_OFF to true to stop it.

While robots are muted toward contributors (ROBOTS_QUIET, CH 12-12) it posts nothing to them. A claim it would nudge
or free then goes on one list for the maintainer in the private robot room instead (12-14 sweep: bite issue 312 sat
locked for 11 days because the muted robot only wrote its plan in a log nobody reads). That list is rewritten every
run and closes itself when nothing waits.

Local dry run: GITHUB_REPOSITORY=connabyss/<repo> python .github/stale_claims.py --dry-run
(STALE_NOW=2026-12-20T00:00:00Z pretends it is a later date.)
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from robot_rules import maintainer_spoke, muted  # noqa: E402  a person's word beats the robot's (12-12)
import file_issue  # noqa: E402  the one door: a list for the maintainer goes to the private robot room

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


def fixes(item, number):
    """Whether a pull request's title or body says it fixes (or closes, or resolves) issue number."""
    text = f"{item.get('title') or ''}\n{item.get('body') or ''}"
    return re.search(rf"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#{number}\b", text, re.I) is not None


def decide(events, who, now, owner="connabyss", number=None):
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
                     or (src.get("state") == "open" and (src.get("number") in desk
                         # opened before a maintainer assigned them by hand (then the desk posts no note of its
                         # own, trawl PR 173): it counts while it's still being worked on since this claim
                         or (parse(src.get("updated_at") or "1970-01-01T00:00:00Z") >= since
                             # and it says it fixes this issue: a passing mention isn't someone working on it
                             and (number is None or fixes(src, number))))))
                and (src.get("user") or {}).get("login") == who
                and (src.get("state") == "open" or pr.get("merged_at"))):
            return None, 0, ""
    # Their own comment after the assignment also counts as still working on it.
    last_word = max([since] + [parse(c["created_at"]) for c in comments
                               if (c.get("user") or c.get("actor") or {}).get("login") == who])
    # A maintainer's word since then restarts the robot's clock: the robot doesn't talk over a person (12-12).
    talk = [{**c, "user": c.get("user") or c.get("actor")} for c in comments]
    if maintainer_spoke(talk, owner, max(last_word, now - dt.timedelta(days=NUDGE_DAYS)).isoformat()):
        return None, (now - last_word).days, ""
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


def check(repo, now, dry, found=None):
    """found, when given, collects (number, action, login, days) for every claim it would act on."""
    actions = []
    found = [] if found is None else found
    for issue in pages(f"repos/{repo}/issues?state=open&labels={LABEL.replace(' ', '%20')}"):
        if "pull_request" in issue or not issue["assignees"]:
            continue
        n = issue["number"]
        events = list(pages(f"repos/{repo}/issues/{n}/timeline"))
        for who in [a["login"] for a in issue["assignees"]]:
            what, days, marker = decide(events, who, now, repo.split("/")[0], n)
            if what:
                found.append((n, what, who, days))
            if what == "free":
                if not dry:
                    # Look again right before acting: a new comment, pull request or reassignment since the first
                    # read changes the answer, and then we leave the claim alone.
                    fresh = gh(f"repos/{repo}/issues/{n}")
                    still = [a["login"] for a in fresh["assignees"]]
                    if (fresh["state"] != "open" or who not in still
                            or LABEL not in [lb["name"] for lb in fresh.get("labels", [])]):
                        continue
                    if decide(list(pages(f"repos/{repo}/issues/{n}/timeline")), who, now, repo.split("/")[0], n)[0] != "free":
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


REPORT_LABEL = "stale-claims"
REPORT_TITLE = "Starter issues held by a quiet claim"
WHAT = {"nudge": "ask how it's going (claimed {days} days ago, no pull request)",
        "free": "free it for everyone ({days} days with no pull request, and the nudge got no answer)"}


def report_mark(repo):
    return f"<!-- stale-claims-report {repo} -->"


def room_report(repo, found, call=None):
    """The muted robot's to-do list for a person, kept in the private robot room: one issue per repo, rewritten each
    run, closed when nothing waits. found: [(number, action, login, days)]. Names are in backticks, never @-mentions:
    the contributor isn't in the room, and the robot never pings them."""
    call = call or file_issue.room_gh
    room = file_issue.ROOM
    mine = [i for i in call(f"repos/{room}/issues?state=open&labels={REPORT_LABEL}&per_page=100") or []
            if "pull_request" not in i and report_mark(repo) in (i.get("body") or "")]
    if not found:
        for i in mine:
            call(f"repos/{room}/issues/{i['number']}/comments", data={"body": "Nothing waits any more, closing."})
            call(f"repos/{room}/issues/{i['number']}", "-X", "PATCH", data={"state": "closed"})
        return None
    lines = [f"- https://github.com/{repo}/issues/{n}: `{who}`. The robot would {WHAT[what].format(days=days)}."
             for n, what, who, days in sorted(found)]
    body = file_issue.stamp(
        f"{report_mark(repo)}\nRobots are muted toward contributors, so the stale-claims robot in {repo} didn't post "
        f"these. A newcomer browsing starter issues sees each one as taken. Say it in your own words on the issue "
        f"(a nudge, or unassign and say it's free again); a maintainer's comment restarts the robot's clock.\n\n"
        + "\n".join(lines) + "\n\nRewritten every day; it closes itself when nothing waits.", "maintainer")
    title = file_issue.room_title(repo, REPORT_TITLE)
    if mine:
        call(f"repos/{room}/issues/{mine[0]['number']}", "-X", "PATCH", data={"title": title, "body": body})
        return mine[0]
    try:
        call(f"repos/{room}/labels", "-X", "POST", data={"name": REPORT_LABEL, "color": "c2e0c6",
                                                         "description": "A starter issue held by a quiet claim"})
    except RuntimeError:
        pass  # already there
    return file_issue.open_issue(room, title, body, [REPORT_LABEL], "maintainer", *file_issue.via(call))


def main():
    dry = "--dry-run" in sys.argv
    if os.environ.get("STARTER_SHELF_OFF", "").lower() == "true":
        print("STARTER_SHELF_OFF is true: doing nothing.")
        return 0
    quiet = muted()
    if quiet:  # robots are quiet toward contributors: post nothing to them, put the list in front of a person
        print("robots are muted toward outside contributors (ROBOTS_QUIET): nothing posted to them")
    repo = os.environ["GITHUB_REPOSITORY"]
    now = parse(os.environ["STALE_NOW"]) if os.environ.get("STALE_NOW") else dt.datetime.now(dt.timezone.utc)
    found = []
    actions = check(repo, now, dry or quiet, found)
    for n, what, who in actions:
        print(f"#{n}: {what} @{who}{' (not posted)' if dry or quiet else ''}")
    print(f"{len(actions)} action(s).")
    if not dry:
        waiting = found if quiet else []  # unmuted, the robot posted them itself: the room list closes
        if waiting or os.environ.get("ROOM_TOKEN", "").strip():
            room_report(repo, waiting)  # something to report but no room token: the run goes red (never public)
        else:
            print("no room token, and nothing waits on a person: the room list is left as it is")
    return 0


if __name__ == "__main__":
    sys.exit(main())
