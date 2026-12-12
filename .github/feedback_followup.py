"""Feedback issue follow-up: keeps the pinned "Wanted: honest feedback" issue moving with no AI and no Claude.

- Every report (a comment from anyone but the owner or a bot) gets an eyes reaction within the hour, so the
  person knows it was seen. The owner gets GitHub's normal notification as the issue's author and replies himself.
- Seven days after the issue opens, it posts ONE reminder that pings only the people from the issue's
  "Who I'm asking" list who haven't written yet. Then it stays quiet for good.

Runs from the Greeter (.github/workflows/welcome.yml) on open issues labeled "feedback". Set the repository variable
FEEDBACK_OFF to true to stop it.
Local dry run: GITHUB_REPOSITORY=connabyss/<repo> python .github/feedback_followup.py --dry-run
(FEEDBACK_NOW=2026-12-20T00:00:00Z pretends it is a later date.)
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys

LABEL = "feedback"
REMIND_DAYS = 7
OWNER = "connabyss"
BOT = "github-actions[bot]"  # who acts as the workflow's GITHUB_TOKEN
MARK = "<!-- feedback-reminder -->"
FOOTER = "\n\n<sub>This note is automatic, from the feedback-followup workflow. It won't ping again.</sub>"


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


def is_report(comment):
    login = (comment.get("user") or {}).get("login", "")
    return login != OWNER and not login.endswith("[bot]") and (comment.get("user") or {}).get("type") != "Bot"


def asked(body):
    """The @logins in the issue's "Who I'm asking" paragraph, in order, without duplicates."""
    m = re.search(r"\*\*Who I'm asking\.\*\*(.*?)(?:\n\s*\n|$)", body or "", re.S)
    seen = []
    for login in re.findall(r"(?<![\w/])@([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))", m.group(1) if m else ""):
        if login.lower() != OWNER and login not in seen:
            seen.append(login)
    return seen


def needs_eyes(reactions):
    """True until the bot's own eyes reaction is on the report: someone else's eyes must not stand in for it."""
    return not any((r.get("user") or {}).get("login") == BOT and r.get("content") == "eyes" for r in reactions)


def reminder(issue, comments, now):
    """The reminder text to post, or None. Pure: the tests feed it made-up issues."""
    if now - parse(issue["created_at"]) < dt.timedelta(days=REMIND_DAYS):
        return None
    # only the bot's own marker counts: anyone could paste it into a comment to silence the reminder
    if any(MARK in (c.get("body") or "") and (c.get("user") or {}).get("login") == BOT for c in comments):
        return None
    reports = [c for c in comments if is_report(c)]
    wrote = {c["user"]["login"].lower() for c in reports}
    waiting = [x for x in asked(issue.get("body")) if x.lower() not in wrote]
    if len(wrote) == 0:  # people, not comments: two notes from one person count once
        so_far = "Nobody has written in yet, so the first report gets my full attention."
    elif len(wrote) == 1:
        so_far = "One person has written in so far. Thank you, that already helps."
    else:
        so_far = f"{len(wrote)} people have written in so far. Thank you, every one of those gets a reply."
    ping = ""
    if waiting:
        ping = ("\n\nIf you have 30 minutes this week, I'd still love to hear how it went: "
                + ", ".join("@" + x for x in waiting)
                + ". Short and blunt is perfect. Busy? No reply needed, this is the last ping.")
    return f"{MARK}\nA one-time reminder: this is still open. {so_far}{ping}{FOOTER}"


def main():
    dry = "--dry-run" in sys.argv
    if (os.environ.get("FEEDBACK_OFF") or "").lower() == "true":
        print("FEEDBACK_OFF is set; doing nothing.")
        return
    repo = os.environ["GITHUB_REPOSITORY"]
    now = parse(os.environ["FEEDBACK_NOW"]) if os.environ.get("FEEDBACK_NOW") else dt.datetime.now(dt.timezone.utc)
    for issue in pages(f"repos/{repo}/issues?state=open&labels={LABEL}"):
        if issue.get("pull_request") or issue["user"]["login"] != OWNER:
            continue
        n = issue["number"]
        comments = list(pages(f"repos/{repo}/issues/{n}/comments"))
        for c in comments:
            if not is_report(c):
                continue
            if needs_eyes(list(pages(f"repos/{repo}/issues/comments/{c['id']}/reactions"))):
                print(f"issue {n}: eyes on {c['user']['login']}'s report {c['html_url']}")
                if not dry:
                    try:  # one failed reaction must not block the reminder or the other reports
                        gh("-X", "POST", f"repos/{repo}/issues/comments/{c['id']}/reactions", data={"content": "eyes"})
                    except subprocess.CalledProcessError as e:
                        print(f"issue {n}: couldn't react ({e.stderr.strip()}); the next run tries again")
        text = reminder(issue, comments, now)
        if text:
            print(f"issue {n}: posting the one-time reminder\n{text}")
            if not dry:
                gh("-X", "POST", f"repos/{repo}/issues/{n}/comments", data={"body": text})


if __name__ == "__main__":
    main()
