"""The doorbell: a `doorbell` label on every issue and pull request where someone other than the maintainer did
something (opened it, commented, reviewed, force-pushed, reopened) and the maintainer hasn't acted since. It comes off
by itself once the maintainer comments, reviews, labels, closes or merges, or takes the label off by hand.

So "what needs me?" is one search: is:open label:doorbell. No AI and no posts: it only adds and removes one
label. Runs from .github/workflows/doorbell.yml. Set the repository variable DOORBELL_OFF to true to stop it.

Local dry run: GITHUB_REPOSITORY=connabyss/bite python .github/doorbell.py --dry-run
"""
import datetime as dt
import json
import os
import subprocess
import sys

LABEL = "doorbell"
WINDOW_HOURS = 26  # new outside activity this recent rings; older rings only if it already did
# Events that say nothing about who acted: "mentioned" and "subscribed" name the person mentioned, not the writer.
NOT_ACTING = {"mentioned", "subscribed", "unsubscribed"}
# Outside activity that wants an answer. Labels, assignments and renames by someone else don't.
# Plain pushes don't ring: a commit's date is whatever the committer typed, and GitHub records no push time in the
# timeline. Open outside pull requests get a full look at every GitHub check-in anyway; a force-push does ring.
OUTSIDE = {"commented", "reviewed", "line-commented", "reopened", "ready_for_review",
           "head_ref_force_pushed"}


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


def is_bot(user):
    user = user or {}
    return user.get("type") == "Bot" or (user.get("login") or "").endswith("[bot]")


def who_and_when(e, author):
    """(user, time) for one timeline event, or (None, None) when it has neither."""
    kind = e.get("event")
    if kind == "committed":  # its date is the committer's own say-so (see OUTSIDE)
        return None, None
    if kind == "line-commented":
        comments = e.get("comments") or [{}]
        last = comments[-1]
        return last.get("user"), last.get("created_at")
    return e.get("user") or e.get("actor"), e.get("submitted_at") or e.get("created_at")


def decide(item, events, owner, now, window_hours=WINDOW_HOURS):
    """"ring", "clear" or None (leave it as it is) for one issue or pull request, from its timeline. Pure: no
    network, so the tests can feed it made-up timelines."""
    labeled = LABEL in [lb.get("name") for lb in item.get("labels", [])]
    author = item.get("user") or {}
    outside, mine = [], []
    if author.get("login") != owner and not is_bot(author):
        outside.append(parse(item["created_at"]))
    for e in events:
        kind = e.get("event")
        if kind in NOT_ACTING:
            continue
        user, when = who_and_when(e, author)
        if not when or not user:
            continue
        if user.get("login") == owner:
            # the bell's own label going on or off isn't the maintainer acting, unless they took it off themselves
            if not (kind == "labeled" and (e.get("label") or {}).get("name") == LABEL):
                mine.append(parse(when))
        elif kind in OUTSIDE and not is_bot(user):
            outside.append(parse(when))
    last_out = max(outside, default=None)
    last_mine = max(mine, default=None)
    answered = last_out is None or (last_mine is not None and last_mine >= last_out)
    closed_after = (not answered and item.get("state") == "closed" and bool(item.get("closed_at"))
                    and parse(item["closed_at"]) >= last_out)
    if answered or closed_after:
        return "clear" if labeled else None
    if labeled:
        return None
    if now - last_out <= dt.timedelta(hours=window_hours):
        return "ring"
    return None


def timeline(repo, n):
    return list(pages(f"repos/{repo}/issues/{n}/timeline"))


def check(repo, owner, now, dry):
    since = (now - dt.timedelta(hours=WINDOW_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    items = {i["number"]: i for i in pages(f"repos/{repo}/issues?state=all&since={since}")}
    items.update({i["number"]: i for i in pages(f"repos/{repo}/issues?state=all&labels={LABEL}")})
    done = []
    # newest activity first, so a run cut short by its time limit has already handled what's most likely waiting
    for n, item in sorted(items.items(), key=lambda kv: kv[1].get("updated_at") or "", reverse=True):
        try:
            what = decide(item, timeline(repo, n), owner, now)
            if what == "clear" and not dry:
                # Look again right before clearing: a comment that landed since the first read keeps the bell on.
                fresh = gh(f"repos/{repo}/issues/{n}")
                if decide(fresh, timeline(repo, n), owner, now) != "clear":
                    continue
        except subprocess.CalledProcessError as err:  # one item that can't be read doesn't stop the rest
            print(f"#{n}: couldn't read it: {(err.stderr or '').strip()}", file=sys.stderr)
            done.append((n, "failed to read", item))
            continue
        if what is None:
            continue
        if not dry:
            try:
                if what == "ring":
                    gh(f"repos/{repo}/issues/{n}/labels", data={"labels": [LABEL]})
                else:
                    gh("-X", "DELETE", f"repos/{repo}/issues/{n}/labels/{LABEL}")
            except subprocess.CalledProcessError as err:
                if not (what == "clear" and "404" in (err.stderr or "")):  # 404: someone took it off already
                    print(f"#{n}: couldn't {what}: {(err.stderr or '').strip()}", file=sys.stderr)
                    what = "failed to " + what
        done.append((n, what, item))
    return done


def plain(text):
    """A contributor's title, shown as text in the job summary: no links, images or formatting of theirs."""
    return "".join("\\" + c if c in "\\`*_[]()<>!|#~" else c for c in text)


def ensure_label(repo):
    try:
        gh(f"repos/{repo}/labels", data={"name": LABEL, "color": "fbca04",
                                         "description": "Someone is waiting on the maintainer (set by doorbell.yml)"})
    except subprocess.CalledProcessError:
        pass  # 422: it exists


def main():
    dry = "--dry-run" in sys.argv
    if os.environ.get("DOORBELL_OFF", "").lower() == "true":
        print("DOORBELL_OFF is true: doing nothing.")
        return 0
    repo = os.environ["GITHUB_REPOSITORY"]
    owner = os.environ.get("OWNER_LOGIN") or repo.split("/")[0]
    now = dt.datetime.now(dt.timezone.utc)
    if not dry:
        ensure_label(repo)
    done = check(repo, owner, now, dry)
    said = {"ring": "🔔 rang", "clear": "cleared"}
    lines = [f"- {said.get(what, '⚠️ ' + what)} [#{n}]({item['html_url']}): {plain(item['title'])}"
             for n, what, item in done]
    report = "\n".join(lines) or "Nothing new."
    print(report + (" (dry run)" if dry else ""))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(f"## Doorbell\n\n{report}\n\nWaiting on @{owner}: "
                    f"https://github.com/{repo}/issues?q=is%3Aopen+label%3A{LABEL}\n")
    return 1 if any(what.startswith("failed") for _, what, _ in done) else 0


if __name__ == "__main__":
    sys.exit(main())
