"""Rival watch: once a week, looks up the newest release of the few tools people would compare Bite with, and
remembers which one it saw last, so the digest can say when a rival ships something new. It never posts anywhere and
never contacts anyone. No AI involved, no keys: it reads public GitHub data and writes plain JSON.
Runs from .github/workflows/rival-watch.yml. Set the repository variable RIVAL_WATCH_OFF to true to stop it.

The rivals are listed in .github/rivals.json (name, repo, what it does). For each one the run asks for the latest
GitHub release and for the first 100 tags GitHub lists, and takes the highest version number of them all: some
projects never make a release, and some (mutmut) stop making them while they keep shipping new tags. Only tags that
are a plain version count (3.10.0, v10.1.1, release/v8.9.0), so a build number or a pre-release never does.

Where the result goes: the job summary, and one file, rival_watch.json, on the `rival-watch` branch of the repo the
workflow runs in (a branch of its own, so a weekly run adds nothing to main's history). The digest can read it with a
plain GET from raw.githubusercontent.com. The file looks like
{"week": "2026-12-14", "rivals": {"boxed/mutmut": {"name": "mutmut", "tag": "3.5.0", "url": "...",
"first_seen": "2026-12-14"}}}. "first_seen" is the day this robot first saw that tag. A re-run keeps it, so a tag
is never reported twice. It is null for the very first look at a rival: that tag is only remembered, not called new.
Whether a new release gives a rival something Bite lacks is for a person to judge. This robot only says it is there.

Local dry run (reads GitHub, writes nothing): GITHUB_REPOSITORY=connabyss/bite python .github/rival_watch.py --dry-run
(RIVAL_NOW=2026-12-21T00:00:00Z pretends it is another day.)
"""
import base64
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

LIST = Path(__file__).resolve().parent / "rivals.json"
BRANCH = "rival-watch"
FILE = "rival_watch.json"
# A tag with one of these words in it is a build on the way to a release, not a release.
EARLY = {"alpha", "beta", "rc", "dev", "pre", "preview", "snapshot", "nightly", "canary"}
# A tag that is a version and nothing else. PIT also has tags like build-number-3, which would beat 1.31.0.
VERSION = re.compile(r"(?:release[/-])?v?\d+(?:\.\d+)+", re.IGNORECASE)


def gh(*args, data=None):
    """One GitHub API call: the answer as JSON, or None when it has no body."""
    cmd = ["gh", "api", *args]
    if data is not None:
        cmd += ["--input", "-"]
    out = subprocess.run(cmd, input=json.dumps(data) if data is not None else None,
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return json.loads(out) if out.strip() else None


def gh_or_none(path):
    """What GitHub has at path, or None when it says 404 (not there). Any other error is raised: a rate limit or an
    outage doesn't mean the thing is gone."""
    try:
        return gh(path)
    except subprocess.CalledProcessError as err:
        if "HTTP 404" in (err.stderr or ""):
            return None
        raise


def what_failed(err):
    """The failed call's path and GitHub's answer, so a red run says which read broke."""
    cmd = err.cmd if isinstance(err.cmd, (list, tuple)) else []
    paths = [a for a in cmd[2:] if a not in ("-X", "PUT", "POST", "--input", "-")]
    where = f" (reading {paths[0]})" if paths else ""
    return f"{(err.stderr or '').strip()[:200]}{where}"


def version_key(tag):
    """The numbers in a tag, so v10.0 comes after v9.2. A tag with no number sorts first."""
    return tuple(int(n) for n in re.findall(r"\d+", tag))


def early(tag):
    return any(word in EARLY for word in re.findall(r"[a-z]+", tag.lower()))


def latest_of(repo):
    """(tag, link) of a rival's newest release, or of its newest tag when that is a higher version or there is no
    release. None when it has neither. A release whose tag isn't a plain version can't be compared, so it is kept."""
    release = gh_or_none(f"repos/{repo}/releases/latest") or {}
    released = release.get("tag_name")
    tags = gh_or_none(f"repos/{repo}/tags?per_page=100") or []
    names = [t["name"] for t in tags if VERSION.fullmatch(t.get("name") or "") and not early(t["name"])]
    tag = max(names, key=lambda n: (version_key(n), n), default=None)
    if released and (tag is None or not VERSION.fullmatch(released) or version_key(tag) <= version_key(released)):
        return released, release.get("html_url") or f"https://github.com/{repo}/releases/tag/{quote(released)}"
    return (tag, f"https://github.com/{repo}/tree/{quote(tag)}") if tag else None


def load_rivals(path=LIST):
    return json.loads(Path(path).read_text(encoding="utf-8"))["rivals"]


def collect(rivals):
    """{repo: (tag, link) or None} for every rival. Any error but a 404 is raised: one missing answer would make the
    week look different from what it was."""
    return {r["repo"]: latest_of(r["repo"]) for r in rivals}


def read_state(repo):
    """The rivals remembered from earlier runs: {repo: {...}}, empty when the branch or the file isn't there yet.
    A file that can't be read raises ValueError, so it is never written over."""
    old = gh_or_none(f"repos/{repo}/contents/{FILE}?ref={BRANCH}")
    if old is None:
        return {}
    seen = json.loads(base64.b64decode(old["content"]).decode("utf-8")).get("rivals", {})
    if not isinstance(seen, dict):
        raise ValueError("rivals is not a table")
    return seen


def monday(now):
    return (now - dt.timedelta(days=now.weekday())).date().isoformat()


def build(now, rivals, found, before):
    """(result, new, started). `new` lists the rivals whose tag changed since the last run, `started` the ones seen for
    the first time (remembered, never called new). A rival that GitHub showed nothing for keeps its old entry."""
    today = now.date().isoformat()
    seen, new, started = {}, [], []
    for r in rivals:
        repo, old, got = r["repo"], before.get(r["repo"]), found.get(r["repo"])
        if got is None:
            if old:
                seen[repo] = old
            continue
        tag, link = got
        if not old:
            first = None
            started.append(repo)
        elif old.get("tag") == tag:
            first = old.get("first_seen")
        else:
            first = today
            new.append(repo)
        seen[repo] = {"name": r["name"], "tag": tag, "url": link, "first_seen": first}
    return {"week": monday(now), "rivals": seen}, new, started


def summary(result, rivals, new, started):
    lines = [f"Rival watch, week of {result['week']}: new releases this run: {len(new)} of {len(rivals)}."]
    for r in rivals:
        entry = result["rivals"].get(r["repo"])
        if entry is None:
            lines.append(f"- {r['name']}: no release or tag found")
        elif r["repo"] in new:
            lines.append(f"- {r['name']}: {entry['tag']}, new since the last run ({entry['url']})")
        elif r["repo"] in started:
            lines.append(f"- {r['name']}: {entry['tag']} (first look, remembered but not called new)")
        else:
            lines.append(f"- {r['name']}: {entry['tag']}")
    if new:
        lines.append("Whether a new release gives a rival something Bite lacks is for a person to judge.")
    return "\n".join(lines) + "\n"


def make_branch(repo):
    """The `rival-watch` branch, with no history in common with main."""
    tree = gh(f"repos/{repo}/git/trees", data={"tree": [
        {"path": "README.md", "mode": "100644", "type": "blob",
         "content": "# Rival watch\n\nOne file, written weekly by .github/rival_watch.py "
                    "on main: the newest release of each rival.\n"}]})
    commit = gh(f"repos/{repo}/git/commits",
                data={"message": "Rival watch branch", "tree": tree["sha"], "parents": []})
    gh(f"repos/{repo}/git/refs", data={"ref": f"refs/heads/{BRANCH}", "sha": commit["sha"]})


def publish(repo, result):
    """Write the JSON to the `rival-watch` branch (an orphan branch, made on first use). The same text as the file
    already holds is not written again. Any failed step, a race included, starts over, at most three times in all."""
    path = f"repos/{repo}/contents/{FILE}"
    text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    for _ in range(3):
        try:
            old = gh_or_none(f"{path}?ref={BRANCH}")
            if old and base64.b64decode(old["content"]).decode("utf-8") == text:
                return True
            if old is None and gh_or_none(f"repos/{repo}/branches/{BRANCH}") is None:
                make_branch(repo)
            body = {"message": f"Rival watch: week of {result['week']}", "branch": BRANCH,
                    "content": base64.b64encode(text.encode("utf-8")).decode()}
            if old:
                body["sha"] = old["sha"]
            gh("-X", "PUT", path, data=body)
            return True
        except subprocess.CalledProcessError as err:
            print(f"Writing failed: {(err.stderr or '').strip()[:200]}")
    return False


def main():
    dry = "--dry-run" in sys.argv
    if os.environ.get("RIVAL_WATCH_OFF", "").strip().lower() == "true":
        print("RIVAL_WATCH_OFF is true: doing nothing.")
        return 0
    repo = os.environ["GITHUB_REPOSITORY"]
    now = dt.datetime.fromisoformat(os.environ["RIVAL_NOW"].replace("Z", "+00:00")) if os.environ.get(
        "RIVAL_NOW") else dt.datetime.now(dt.timezone.utc)
    rivals = load_rivals()
    try:
        before = read_state(repo)
    except ValueError:
        print(f"Couldn't read {FILE} on the {BRANCH} branch, so nothing was written.")
        return 1
    except subprocess.CalledProcessError as err:
        print(f"Couldn't read what was remembered, so nothing was written: {what_failed(err)}")
        return 1
    try:
        found = collect(rivals)
    except subprocess.CalledProcessError as err:
        # one answer missing would make the week look wrong, so write nothing and let the run go red
        print(f"Couldn't read everything from GitHub, so nothing was written: {what_failed(err)}")
        return 1
    result, new, started = build(now, rivals, found, before)
    text = summary(result, rivals, new, started)
    print(text, end="")
    out = os.environ.get("GITHUB_STEP_SUMMARY")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(text)
    if dry:
        print("(dry run: nothing written)")
        return 0
    if not publish(repo, result):
        print(f"Couldn't write {FILE} to the {BRANCH} branch.")
        return 1
    print(f"Wrote {FILE} to the {BRANCH} branch.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
