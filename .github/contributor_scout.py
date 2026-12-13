"""Contributor scout: once a week, counts which programming languages the people who star or fork bite, trawl and
past-forever work in, so the starter shelf knows which kinds of starter issues to write. It never contacts anyone and
never writes a name down: only totals. No AI involved, no keys: it reads public GitHub data and writes plain JSON.
Runs from .github/workflows/contributor-scout.yml. Set the repository variable CONTRIBUTOR_SCOUT_OFF to true to stop it.

What it counts: every person who starred or forked one of the three repos, once, however many repos they touched.
Bots and organizations are skipped. A person counts once for each of the (up to three) languages their own public
repos use most, forks left out. Someone with no public repo that has a language is left out of the count entirely,
there is no "unknown" bucket. So the language totals add up to more than "people".

Where the result goes: the job summary, and one file, contributor_scout.json, on the `scout` branch of the repo the
workflow runs in (a branch of its own, so a weekly run adds nothing to main's history). The starter shelf can read it
with a plain GET from raw.githubusercontent.com. The file looks like
{"week": "2026-12-14", "people": 57, "languages": {"Python": 41, "JavaScript": 23}}.

Local dry run (reads GitHub, writes nothing): GITHUB_REPOSITORY=connabyss/bite python .github/contributor_scout.py --dry-run
(SCOUT_NOW=2026-12-21T00:00:00Z pretends it is another day.)
"""
import base64
import collections
import datetime as dt
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

FAMILY = ("connabyss/bite", "connabyss/trawl", "connabyss/past-forever")
BRANCH = "scout"
FILE = "contributor_scout.json"
TOP_LANGUAGES = 3     # a person counts for the languages their repos use most, at most this many
MAX_PEOPLE = 600      # one run stays well under the token's hourly request limit; past this the result says "partial"


def gh(*args, data=None):
    """One GitHub API call. A read (no body, no -X) uses SCOUT_READ_TOKEN when the workflow set one: the workflow's
    own token is scoped to this repo, and GitHub answers 403 "Resource not accessible by integration" when it asks
    about the other two (seen on the first run, 2026-12-13). Writes always use this repo's own token."""
    cmd = ["gh", "api", *args]
    if data is not None:
        cmd += ["--input", "-"]
    env = None
    read_token = os.environ.get("SCOUT_READ_TOKEN", "").strip()
    if read_token and data is None and "-X" not in args:
        env = {**os.environ, "GH_TOKEN": read_token}
    try:
        out = subprocess.run(cmd, input=json.dumps(data) if data is not None else None, env=env,
                             capture_output=True, text=True, encoding="utf-8", check=True).stdout
    except subprocess.CalledProcessError as err:
        # GitHub won't list stargazers to an app or workflow token at all ("Resource not accessible by integration",
        # second run, 2026-12-13), though anyone may read them without one. So a refused read is asked again with no
        # token. Writes never are.
        if data is None and "-X" not in args and NOT_FOR_APPS in (err.stderr or ""):
            return public_get(args[0])
        raise
    return json.loads(out) if out.strip() else None


NOT_FOR_APPS = "Resource not accessible by integration"


def public_get(path):
    """A read with no token, for public data GitHub won't give an app token. A failure is raised the same way a gh
    failure is (with "HTTP <code>" in it), so a 404 still means "not there" and anything else still writes nothing."""
    req = urllib.request.Request(f"https://api.github.com/{path}", headers={
        "Accept": "application/vnd.github+json", "User-Agent": "contributor-scout"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as err:
        raise subprocess.CalledProcessError(1, ["gh", "api", path], stderr=f"public read: HTTP {err.code} {err.reason}")
    except OSError as err:
        raise subprocess.CalledProcessError(1, ["gh", "api", path], stderr=f"public read: {err}")
    return json.loads(body) if body.strip() else None


def what_failed(err):
    """The failed call's path and GitHub's answer, so a red run says which read broke."""
    cmd = err.cmd if isinstance(err.cmd, (list, tuple)) else []
    paths = [a for a in cmd[2:] if a not in ("-X", "PUT", "POST", "--input", "-")]
    where = f" (reading {paths[0]})" if paths else ""
    return f"{(err.stderr or '').strip()[:200]}{where}"


def gh_or_none(path):
    """What GitHub has at path, or None when it says 404 (not there). Any other error is raised: a rate limit or an
    outage doesn't mean the thing is gone."""
    try:
        return gh(path)
    except subprocess.CalledProcessError as err:
        if "HTTP 404" in (err.stderr or ""):
            return None
        raise


def pages(path):
    page = 1
    while True:
        sep = "&" if "?" in path else "?"
        batch = gh(f"{path}{sep}per_page=100&page={page}") or []
        yield from batch
        if len(batch) < 100:
            return
        page += 1


def is_person(user):
    """A real person's account: not an organization, not a bot."""
    login = (user or {}).get("login") or ""
    return bool(login) and user.get("type") == "User" and not login.lower().endswith("[bot]")


def who_starred_or_forked(repo):
    """Logins of the people who starred or forked repo."""
    found = set()
    for star in pages(f"repos/{repo}/stargazers"):
        if is_person(star):
            found.add(star["login"])
    for fork in pages(f"repos/{repo}/forks"):
        if is_person(fork.get("owner")):
            found.add(fork["owner"]["login"])
    return found


def person_languages(repos):
    """The languages one person's own repos use most, from their repo list: forks and repos with no language are
    ignored. Ties go to the language that comes first alphabetically, so the answer never changes between runs."""
    count = collections.Counter(r["language"] for r in repos if r.get("language") and not r.get("fork"))
    ranked = sorted(count.items(), key=lambda kv: (-kv[1], kv[0]))
    return [name for name, _ in ranked[:TOP_LANGUAGES]]


def tally(per_person):
    """(people, languages) from a list with one list of languages per person. Nobody without a language counts."""
    counted = [langs for langs in per_person if langs]
    totals = collections.Counter(lang for langs in counted for lang in langs)
    ordered = dict(sorted(totals.items(), key=lambda kv: (-kv[1], kv[0])))
    return len(counted), ordered


def monday(now):
    return (now - dt.timedelta(days=now.weekday())).date().isoformat()


def build(now, per_person, partial=False):
    people, languages = tally(per_person)
    result = {"week": monday(now), "people": people, "languages": languages}
    if partial:
        result["partial"] = True
    return result


def summary(result):
    lines = [f"Contributor scout, week of {result['week']}: {result['people']} people with a public language."]
    if result.get("partial"):
        lines.append(f"(Only the first {MAX_PEOPLE} people were looked at this week.)")
    lines += [f"- {lang}: {n}" for lang, n in result["languages"].items()] or ["Nothing to count yet."]
    return "\n".join(lines) + "\n"


def user_repos(login):
    """Every repo a person owns, page by page, newest push first. None when the account is gone (a 404 on the very
    first page): it went away between the two reads, so it is simply not counted. Any other error, on any page, is
    raised, because a short list would quietly drop the person from the totals."""
    got = []
    try:
        for repo in pages(f"users/{login}/repos?type=owner&sort=pushed"):
            got.append(repo)
    except subprocess.CalledProcessError as err:
        if not got and "HTTP 404" in (err.stderr or ""):
            return None
        raise
    return got


def collect():
    """Every distinct person across the family and their languages: (list of language lists, partial)."""
    people = set()
    for repo in FAMILY:
        people |= who_starred_or_forked(repo)
    names = sorted(people, key=str.lower)
    partial = len(names) > MAX_PEOPLE
    per_person = []
    for login in names[:MAX_PEOPLE]:
        repos = user_repos(login)
        if repos is not None:
            per_person.append(person_languages(repos))
    return per_person, partial


def make_branch(repo):
    """The `scout` branch, with no history in common with main."""
    tree = gh(f"repos/{repo}/git/trees", data={"tree": [
        {"path": "README.md", "mode": "100644", "type": "blob",
         "content": "# Contributor scout\n\nOne file, written weekly by .github/contributor_scout.py "
                    "on main: language totals, no names.\n"}]})
    commit = gh(f"repos/{repo}/git/commits",
                data={"message": "Contributor scout branch", "tree": tree["sha"], "parents": []})
    gh(f"repos/{repo}/git/refs", data={"ref": f"refs/heads/{BRANCH}", "sha": commit["sha"]})


def publish(repo, result):
    """Write the JSON to the `scout` branch (an orphan branch, made on first use). Any failed step, a race included,
    starts over, at most three times in all."""
    path = f"repos/{repo}/contents/{FILE}"
    text = json.dumps(result, separators=(", ", ": ")) + "\n"
    for _ in range(3):
        try:
            old = gh_or_none(f"{path}?ref={BRANCH}")
            if old is None and gh_or_none(f"repos/{repo}/branches/{BRANCH}") is None:
                make_branch(repo)
            body = {"message": f"Contributor scout: week of {result['week']}", "branch": BRANCH,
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
    if os.environ.get("CONTRIBUTOR_SCOUT_OFF", "").strip().lower() == "true":
        print("CONTRIBUTOR_SCOUT_OFF is true: doing nothing.")
        return 0
    repo = os.environ["GITHUB_REPOSITORY"]
    now = dt.datetime.fromisoformat(os.environ["SCOUT_NOW"].replace("Z", "+00:00")) if os.environ.get(
        "SCOUT_NOW") else dt.datetime.now(dt.timezone.utc)
    try:
        per_person, partial = collect()
    except subprocess.CalledProcessError as err:
        # one list failing (a repo's or a person's) would give a lopsided count, so write nothing and let the run go red
        print(f"Couldn't read everything from GitHub, so nothing was written: {what_failed(err)}")
        return 1
    result = build(now, per_person, partial)
    text = summary(result)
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
