"""night_sort.py + night_fix.py: the night shift sorts every open pull request itself (merge / fix / wait / hold),
merges at most one per repo per pass pinned to the commit it checked, tries fixes on our own pull requests only in
a sandbox where the full test suite judges, and pings the owner once a day. No key, no network: GitHub is faked."""
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

BOT = Path(__file__).resolve().parent.parent / "bot"
sys.path.insert(0, str(BOT))
import night_clerk  # noqa: E402
import night_fix as nf  # noqa: E402
import night_shift as ns  # noqa: E402
import night_sort as so  # noqa: E402

NOW = datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc).timestamp()
SHA = "a" * 40
REPO = "connabyss/bite"
CFG = {"night_sort_repos": [REPO], "dry_run": False, "sort_every_minutes": 30}


def facts(**over):
    f = {"repo": REPO, "pr": 1, "sha": SHA, "title": "t", "url": "u", "author": "connabyss", "never": False,
         "draft": False, "labels": [], "files": [{"filename": "bite.py", "patch": "+x"}], "mergeable_state": "clean",
         "checks": ("green", []), "coderabbit": True, "threads": [], "suggestions": [], "behind": 0, "ours": True,
         "branch": "b", "base": "main", "testable": True}
    f.update(over)
    return f


# ---------------------------------------------------------------- the buckets

def test_a_green_clean_reviewed_pull_request_of_ours_is_merged():
    assert so.sort(facts(), CFG)["bucket"] == "merge"


@pytest.mark.parametrize("over, why", [
    ({"never": True}, "site repo"),
    ({"draft": True}, "draft"),
    ({"labels": ["hold"]}, "labeled"),
    ({"files": [{"filename": ".github/workflows/x.yml"}]}, ".github/"),
    ({"files": [{"filename": "CLAUDE.md"}]}, "CLAUDE.md"),
    ({"files": [{"filename": ".coderabbit.yaml"}]}, ".coderabbit.yaml"),
    ({"files": [{"filename": "releases/v1.md"}]}, "releases/"),
    ({"files": [{"filename": "pyproject.toml", "patch": '-version = "1.0.13"\n+version = "1.0.14"'}]}, "version"),
    ({"mergeable_state": "dirty"}, "conflict"),
    ({"checks": ("red", ["build docs"])}, "build docs is red"),
    ({"threads": [{"isResolved": False}]}, "open review comment"),
])
def test_what_a_person_must_decide_is_held_with_its_reason(over, why):
    v = so.sort(facts(**over), CFG)
    assert v["bucket"] == "hold" and why in v["why"]


def test_a_dependency_bump_in_pyproject_that_leaves_the_version_alone_is_not_held():
    f = facts(files=[{"filename": "pyproject.toml", "patch": '-  "pytest>=8"\n+  "pytest>=9"'}])
    assert so.sort(f, CFG)["bucket"] == "merge"


@pytest.mark.parametrize("over, kind", [
    ({"suggestions": [{"path": "bite.py", "start": 1, "end": 1, "text": "x\n"}], "threads": [{}]}, "suggest"),
    ({"checks": ("red", ["ruff lint"])}, "lint"),
    ({"checks": ("red", ["tests part 1 (macos-latest, 3.10)"])}, "test"),
    ({"behind": 3}, "update"),
])
def test_what_a_machine_can_fix_on_our_own_goes_to_fix(over, kind):
    v = so.sort(facts(**over), CFG)
    assert (v["bucket"], v["fix"]) == ("fix", kind)


def test_a_red_test_check_is_held_when_this_pc_has_no_test_command():
    v = so.sort(facts(checks=("red", ["tests part 1"]), testable=False), CFG)
    assert v["bucket"] == "hold"


@pytest.mark.parametrize("over", [{"checks": ("waiting", [])}, {"coderabbit": False}, {"mergeable_state": "unstable"}])
def test_running_ci_or_no_coderabbit_review_yet_waits(over):
    assert so.sort(facts(**over), CFG)["bucket"] == "wait"


def test_outside_pull_requests_are_held_for_a_review_even_when_green_unless_turned_on():
    f = facts(author="someone", ours=False)
    v = so.sort(f, CFG)
    assert v["bucket"] == "hold" and v["needs"] == "ch" and "outside" in v["why"]
    assert so.sort(f, {**CFG, "auto_merge_outside": True})["bucket"] == "merge"


def test_outside_pull_requests_are_never_sent_to_a_fix_and_ask_their_author():
    for over in ({"checks": ("red", ["ruff"])}, {"mergeable_state": "dirty"}, {"threads": [{}]}):
        v = so.sort(facts(author="someone", ours=False, **over), CFG)
        assert v["bucket"] == "hold" and v["needs"] == "author"


def test_only_same_repo_branches_by_the_owner_or_our_bots_count_as_ours():
    p = {"user": {"login": "connabyss"}, "head": {"repo": {"full_name": REPO}}}
    assert so.ours(p, REPO, "connabyss")
    assert not so.ours({**p, "head": {"repo": {"full_name": "connabyss2/bite"}}}, REPO, "connabyss")
    assert not so.ours({**p, "user": {"login": "someone"}}, REPO, "connabyss")
    assert so.ours({**p, "user": {"login": "night-clerk-bite[bot]"}}, REPO, "connabyss")


def test_a_check_list_it_could_not_read_to_the_end_is_waiting_never_green():
    ok = {"name": "t", "status": "completed", "conclusion": "success"}
    assert so.check_state([ok], 2) == ("waiting", [])
    assert so.check_state([ok, {**ok, "name": "x", "conclusion": "failure"}], 2) == ("red", ["x"])


# ---------------------------------------------------------------- a whole pass

class GH:
    """Fake GitHub: open pull requests on one repo, every one green and clean unless told otherwise."""

    def __init__(self, prs, threads=None, comments=None, token="tok"):
        self.prs, self.threads, self.comments, self.calls, self.token = prs, threads or {}, comments or {}, [], token
        self.reviewed = None

    def get(self, path):
        if "/check-runs" in path:
            return {"total_count": 1, "check_runs": [{"name": "t", "status": "completed", "conclusion": "success"}]}
        if "/compare/" in path:
            return {"behind_by": 0}
        n = int(path.split("/")[-1])
        return self.prs[n]

    def pages(self, path, limit=10):
        if "/pulls?state=open" in path:
            return list(self.prs.values())
        if path.endswith("/reviews"):
            return [{"user": {"login": "coderabbitai[bot]"}, "commit_id": self.reviewed or SHA}]
        if path.endswith("/files"):
            return [{"filename": "bite.py", "patch": "+x"}]
        if path.endswith("/comments"):
            return self.comments.get(int(path.split("/")[-2]), [])
        raise AssertionError(path)

    def graphql(self, query, variables):
        return {"repository": {"pullRequest": {"reviewThreads": {"nodes": self.threads.get(variables["pr"], [])}}}}

    def call(self, method, path, data=None):
        self.calls.append((method, path, data))
        return {}


def pr(n, author="connabyss", head_repo=REPO, sha=SHA, **over):
    p = {"number": n, "state": "open", "title": f"pr {n}", "html_url": f"https://github.com/{REPO}/pull/{n}", "draft": False,
         "user": {"login": author}, "head": {"sha": sha, "ref": f"b{n}", "repo": {"full_name": head_repo}},
         "base": {"ref": "main"}, "labels": [], "mergeable_state": "clean"}
    p.update(over)
    return p


def sort_pass(gh, st=None, cfg=None, fixer=None, now=NOW):
    st = {} if st is None else st
    logs = []
    lines = so.run({**CFG, **(cfg or {})}, st, now, logs.append, lambda r: gh, fixer or (lambda f, v: None),
                   lambda: False, ns.NEVER, "connabyss", lambda r: True)
    return st, logs, lines


def test_merges_at_most_one_per_repo_per_pass_pinned_to_the_commit_it_checked():
    gh = GH({1: pr(1), 2: pr(2)})
    st, _, lines = sort_pass(gh)
    puts = [c for c in gh.calls if c[0] == "PUT"]
    assert puts == [("PUT", f"/repos/{REPO}/pulls/1/merge", {"merge_method": "squash", "sha": SHA})]
    assert [b["bucket"] for b in st["sorted"]["board"]] == ["merged", "merge"]
    assert st["events"][0]["kind"] == "merged" and lines


def test_sorts_only_every_sort_every_minutes():
    gh = GH({1: pr(1)})
    st, _, _ = sort_pass(gh)
    sort_pass(gh, st, now=NOW + 60)
    assert len([c for c in gh.calls if c[0] == "PUT"]) == 1


def test_a_dry_run_merges_and_fixes_nothing():
    gh = GH({1: pr(1), 2: pr(2, mergeable_state="clean")}, threads={})
    st, logs, _ = sort_pass(gh, cfg={"dry_run": True})
    assert gh.calls == [] and any("would merge" in x for x in logs)


def test_the_site_is_never_merged_by_the_sort():
    with pytest.raises(PermissionError):
        so.merge(GH({}), {**facts(never=True), "bucket": "merge"}, False, print, lambda: False)


def test_an_outside_pull_request_needing_its_author_gets_one_note_per_commit():
    red = {1: pr(1, author="someone", head_repo="someone/bite", mergeable_state="dirty")}
    gh = GH(red)
    st, _, _ = sort_pass(gh)
    posts = [c for c in gh.calls if c[0] == "POST"]
    assert len(posts) == 1 and "@someone" in posts[0][2]["body"] and "conflict" in posts[0][2]["body"]
    gh.comments = {1: [{"id": 9, "user": {"type": "Bot"}, "body": posts[0][2]["body"]}]}
    st["next_sort"] = 0
    sort_pass(gh, st)
    assert len([c for c in gh.calls if c[0] in ("POST", "PATCH")]) == 1  # same commit, same reason: quiet


def test_a_fix_the_tests_turned_down_is_not_retried_at_the_same_commit():
    gh = GH({1: pr(1)}, threads={1: [{"isResolved": False, "comments": {"nodes": []}}]})
    tries = []

    def fixer(f, v):
        tries.append(v["fix"])
        return {"kind": "fix_failed", "line": "nope"}

    # open thread, no suggestion: held, never sent to a fix
    st, _, _ = sort_pass(gh, fixer=fixer)
    assert tries == [] and st["sorted"]["board"][0]["bucket"] == "hold"
    gh.threads = {}
    gh.get = lambda path, old=gh.get: {"behind_by": 2} if "/compare/" in path else old(path)
    st, _, _ = sort_pass(gh, fixer=fixer)
    st["next_sort"] = 0
    sort_pass(gh, st, fixer=fixer)
    assert tries == ["update"]
    assert st["sorted"]["board"][0]["bucket"] == "hold" and "tests said no" in st["sorted"]["board"][0]["why"]


# ---------------------------------------------------------------- the 10 PM ping

BOARD = [{"repo": REPO, "pr": 382, "title": "fix(ci): mac", "url": "https://github.com/connabyss/bite/pull/382",
          "bucket": "hold", "why": "touches .github/workflows/readme-smoke.yml, which needs CH's OK in his own words",
          "needs": "ch"},
         {"repo": "connabyss/trawl", "pr": 150, "title": "feat", "url": "https://github.com/connabyss/trawl/pull/150",
          "bucket": "wait", "why": "CI still running", "needs": None}]
EVENTS = [{"t": NOW - 100, "kind": "merged", "repo": REPO, "pr": 383, "title": "fix(recent): nested Python",
           "url": "https://github.com/connabyss/bite/pull/383", "note": ""}]


def test_the_ping_mentions_the_owner_leads_with_what_needs_them_and_links_everything():
    body = so.ping_body("connabyss", "Wed Dec 9, 10 PM", BOARD, EVENTS)
    assert body.startswith("@connabyss **Where you're needed**")
    assert body.index("Needs you (1)") < body.index("Merged since last ping")
    assert "[bite #382](https://github.com/connabyss/bite/pull/382)" in body
    assert "[bite #383](https://github.com/connabyss/bite/pull/383)" in body
    assert "Merged 1 · fixed 0 · holding 1" in body and so.PING_MARK in body


def test_the_ping_goes_out_once_a_day_at_ping_hour_from_the_bot():
    gh = GH({})
    cfg = {**CFG, "utc_offset_hours": -5, "ping_hour": 22, "ping_issue": {"repo": REPO, "number": 380}}
    st = {"sorted": {"board": BOARD}, "events": EVENTS}
    nine_pm = datetime(2026, 12, 10, 2, 0, tzinfo=timezone.utc).timestamp()  # 9 PM ET
    assert so.ping(cfg, st, nine_pm, print, lambda r: gh, "connabyss", lambda: False) is None
    ten_pm = nine_pm + 3600
    assert so.ping(cfg, st, ten_pm, print, lambda r: gh, "connabyss", lambda: False)
    assert so.ping(cfg, st, ten_pm + 600, print, lambda r: gh, "connabyss", lambda: False) is None
    assert [c[1] for c in gh.calls] == [f"/repos/{REPO}/issues/380/comments"]


def test_no_ping_when_there_is_nothing_at_all_to_say():
    gh = GH({})
    cfg = {**CFG, "utc_offset_hours": -5, "ping_issue": {"repo": REPO, "number": 380}}
    assert so.ping(cfg, {}, NOW, print, lambda r: gh, "connabyss", lambda: False) is None and gh.calls == []


# ---------------------------------------------------------------- bot-raised issues

def issue(n, title, login="github-actions[bot]", labels=(), created="2026-12-02T06:20:11Z", **over):
    return {"number": n, "title": title, "user": {"login": login, "type": "Bot"}, "created_at": created,
            "html_url": f"https://github.com/x/issues/{n}", "labels": [{"name": x} for x in labels], **over}


class Issues:
    def __init__(self, by_repo):
        self.by_repo = by_repo

    def pages(self, path, limit=10):
        repo = "/".join(path.split("/")[2:4])
        if repo not in self.by_repo:
            raise OSError("404: not installed")
        return self.by_repo[repo]


def test_bot_issues_are_sorted_robot_claude_or_ch_and_people_and_standing_issues_are_skipped():
    st, cfg = {}, {**CFG, "issue_sort_repos": ["connabyss/connabyss", REPO, "connabyss/connabyss.github.io"],
                   "night_shift_issue": {"repo": REPO, "number": 380}}
    gh = Issues({"connabyss/connabyss": [issue(36, "Findability report")],
                 REPO: [issue(386, "Fix the README smoke robot", labels=["good first issue"]),
                        issue(289, "The Night Ledger", login="night-clerk-bite[bot]"),
                        issue(380, "Night shift", login="night-clerk-bite[bot]"),
                        issue(5, "a person's bug", login="someone", user={"login": "someone", "type": "User"}),
                        issue(6, "pr", pull_request={}),
                        issue(7, "Watchdog: the app token expired")]})
    so.issues(cfg, st, NOW, print, lambda r: gh, public=Issues({}))  # no app, no public read either
    got = {(b["repo"].split("/")[1], b["pr"]): b["bucket"] for b in st["issues"]["board"]}
    assert got == {("connabyss", 36): "claude", ("bite", 386): "robot", ("bite", 7): "ch"}
    assert st["issues"]["unread"] == ["connabyss/connabyss.github.io"]  # named, not skipped quietly
    so.issues(cfg, st, NOW + 60, print, lambda r: Issues({}))  # waits sort_every_minutes: no re-read
    assert st["issues"]["unread"] == ["connabyss/connabyss.github.io"]


def test_a_site_issue_always_needs_ch():
    assert so.sort_issue("connabyss/connabyss.github.io", issue(1, "broken link"), {})[0] == "ch"


def test_the_ping_lists_bot_issues_open_over_6_hours_first_with_links_and_names_unreadable_repos():
    board = [{"repo": "connabyss/connabyss", "pr": 36, "title": "Findability report", "bucket": "claude",
              "why": "needs a Claude session", "url": "https://github.com/connabyss/connabyss/issues/36",
              "opened": NOW - 18 * 3600},
             {"repo": REPO, "pr": 386, "title": "fresh", "bucket": "robot", "why": "x", "url": "u",
              "opened": NOW - 3600}]
    body = so.ping_body("connabyss", "Wed Dec 9, 10 PM", BOARD, EVENTS, board, ["connabyss/connabyss.github.io"], NOW)
    assert "Bot issues open over 6 h (1)" in body and "open 18 h" in body
    assert "[connabyss #36](https://github.com/connabyss/connabyss/issues/36)" in body and "fresh" not in body
    assert "couldn't read connabyss/connabyss.github.io" in body
    assert body.index("Bot issues open") < body.index("Merged since last ping")


def test_an_old_bot_issue_alone_is_enough_to_send_the_ping():
    gh = GH({})
    cfg = {**CFG, "utc_offset_hours": -5, "ping_issue": {"repo": REPO, "number": 380}}
    old = {"repo": REPO, "pr": 9, "title": "t", "bucket": "claude", "why": "w", "url": "u", "opened": NOW - 86400}
    assert so.ping(cfg, {"issues": {"board": [old], "unread": []}}, NOW, print, lambda r: gh, "connabyss",
                   lambda: False)
    assert len(gh.calls) == 1


# ---------------------------------------------------------------- the sandbox

def test_a_fix_may_never_touch_tests_expected_outputs_or_ch_files():
    pr_files = {"bite.py", "tests/test_x.py"}
    assert nf.allowed(["bite.py"], "test", pr_files) is None
    assert nf.allowed(["tests/test_x.py"], "test", pr_files) == "tests/test_x.py"
    assert nf.allowed(["other.py"], "test", pr_files) == "other.py"  # not in the pull request
    assert nf.allowed(["tests/programs/a.out"], "suggest", pr_files) == "tests/programs/a.out"
    assert nf.allowed([".github/workflows/t.yml"], "lint", pr_files) == ".github/workflows/t.yml"
    assert nf.allowed(["tests/test_x.py"], "suggest", pr_files) is None  # CodeRabbit's own text, judged by the suite


class Runner:
    """Fakes git and the test command. suite: exit codes the test command returns, in order."""

    def __init__(self, sha=SHA, suite=(0,), files=None):
        self.sha, self.suite, self.files, self.cmds = sha, list(suite), files or {}, []

    def __call__(self, cmd, cwd, timeout, env=None):
        self.cmds.append(cmd)
        if isinstance(cmd, str) or cmd[0] != "git":
            if cmd == "TESTS":
                return self.suite.pop(0), "FAILED tests/test_x.py::t - assert 1 == 2"
            return 0, ""
        args = [a for a in cmd[1:] if not a.startswith(("http.extraheader", "core.autocrlf", "user."))
                and a != "-c"]
        if args[0] == "clone":
            for name, text in self.files.items():
                (Path(cwd) / name).write_text(text, encoding="utf-8")
            return 0, ""
        if args[0] == "rev-parse":
            return 0, self.sha + "\n" if not any(a == "commit" for c in self.cmds for a in c) else "f" * 40 + "\n"
        if args[0] == "status":
            return 0, "".join(f" M {n}\0" for n in self.files if (Path(cwd) / n).read_text(encoding="utf-8") != self.files[n])
        return 0, ""


def fix_facts(**over):
    return facts(files=[{"filename": "bite.py"}], **over)


FIXCFG = {"night_fix": {REPO: {"test": "TESTS", "lint": ["ruff check --fix ."], "model_fix": True}}}
SUG = [{"path": "bite.py", "start": 1, "end": 1, "text": "y = 2\n"}]


def pushes(runner):
    return [c for c in runner.cmds if isinstance(c, list) and "push" in c]


def test_a_suggestion_that_passes_the_full_suite_is_pushed_and_watched(tmp_path):
    r = Runner(files={"bite.py": "y = 1\n"})
    st = {}
    got = nf.fix(fix_facts(suggestions=SUG), {"fix": "suggest"}, GH({}), "tok", {**FIXCFG, "night_fix_dir": tmp_path},
                 None, print, lambda: False, st, r)
    assert got["kind"] == "pushed" and len(pushes(r)) == 1
    assert pushes(r)[0][-1] == "HEAD:refs/heads/b" and st["fix_watch"][0]["before"] == SHA
    assert not any("tok" in a for c in r.cmds if isinstance(c, list) for a in c)  # token only as a header


def test_a_fix_that_fails_the_full_suite_is_never_pushed(tmp_path):
    r = Runner(suite=(1,), files={"bite.py": "y = 1\n"})
    got = nf.fix(fix_facts(suggestions=SUG), {"fix": "suggest"}, GH({}), "tok", {**FIXCFG, "night_fix_dir": tmp_path},
                 None, print, lambda: False, {}, r)
    assert got["kind"] == "fix_failed" and "nothing pushed" in got["line"] and pushes(r) == []


def test_a_branch_someone_pushed_to_is_left_alone(tmp_path):
    r = Runner(sha="b" * 40, files={"bite.py": "y = 1\n"})
    with pytest.raises(nf.Moved):
        nf.fix(fix_facts(suggestions=SUG), {"fix": "suggest"}, GH({}), "tok", {**FIXCFG, "night_fix_dir": tmp_path},
               None, print, lambda: False, {}, r)
    assert pushes(r) == []


def test_no_test_command_means_no_sandbox_fix_and_outside_code_is_never_run(tmp_path):
    r = Runner()
    assert nf.fix(fix_facts(suggestions=SUG), {"fix": "suggest"}, GH({}), "tok", {}, None, print,
                  lambda: False, {}, r) is None
    assert nf.fix(fix_facts(ours=False), {"fix": "lint"}, GH({}), "tok", FIXCFG, None, print, lambda: False, {},
                  r) is None
    assert r.cmds == []


def test_the_model_proposes_and_the_tests_judge(tmp_path):
    def ask(system, user, schema):
        assert "FAILED tests/test_x.py" in user and "bite.py" in user
        return {"why": "off by one", "edits": [{"path": "bite.py", "find": "y = 1", "replace": "y = 2"},
                                               {"path": "tests/test_x.py", "find": "1 == 2", "replace": "2 == 2"}]}
    r = Runner(suite=(1, 0), files={"bite.py": "y = 1\n"})
    got = nf.fix(fix_facts(checks=("red", ["tests"])), {"fix": "test"}, GH({}), "tok",
                 {**FIXCFG, "night_fix_dir": tmp_path}, ask, print, lambda: False, {}, r)
    assert got["kind"] == "pushed" and len(pushes(r)) == 1  # the edit to the test was refused, the fix kept


def test_the_model_cannot_get_a_fix_pushed_past_failing_tests(tmp_path):
    r = Runner(suite=(1, 1, 1), files={"bite.py": "y = 1\n"})
    got = nf.fix(fix_facts(checks=("red", ["tests"])), {"fix": "test"}, GH({}), "tok",
                 {**FIXCFG, "night_fix_dir": tmp_path},
                 lambda *a: {"why": "w", "edits": [{"path": "bite.py", "find": "y =", "replace": "y  ="}]},
                 print, lambda: False, {}, r)
    assert got["kind"] == "fix_failed" and pushes(r) == []


def test_behind_main_is_brought_up_to_date_pinned_to_the_head():
    gh = GH({})
    got = nf.fix(facts(behind=2), {"fix": "update"}, gh, "tok", {}, None, print, lambda: False, {}, Runner())
    assert got["kind"] == "fixed"
    assert gh.calls == [("PUT", f"/repos/{REPO}/pulls/1/update-branch", {"expected_head_sha": SHA})]


def test_a_pushed_fix_that_turns_ci_red_is_reverted(tmp_path):
    after = "f" * 40
    st = {"fix_watch": [{"repo": REPO, "pr": 1, "branch": "b", "before": SHA, "after": after, "kind": "lint",
                         "why": "w", "title": "t", "url": "u"}]}
    gh = GH({1: pr(1, sha=after)})
    gh.get = lambda path, old=gh.get: ({"total_count": 1, "check_runs": [{"name": "tests", "status": "completed",
                                                                           "conclusion": "failure"}]}
                                       if "/check-runs" in path else old(path))
    r = Runner(sha=after)
    lines = nf.watch(gh, lambda repo: "tok", st, NOW, print, lambda: False, {"dry_run": False, "night_fix_dir": tmp_path}, r)
    assert any("revert" in c for c in r.cmds if isinstance(c, list)) and len(pushes(r)) == 1
    assert f"--force-with-lease=refs/heads/b:{after}" in pushes(r)[0]  # the undo lands only on our own fix
    assert "undone" in lines[0] and st["events"][0]["kind"] == "fix_failed" and st["fix_watch"] == []


def test_graphql_is_read_only():
    with pytest.raises(PermissionError):
        night_clerk.GitHub("t").graphql("mutation { resolveReviewThread(input: {}) { clientMutationId } }", {})


def test_the_night_shift_sorts_and_merges_by_itself_with_no_handoff(tmp_path, monkeypatch):
    monkeypatch.setattr(ns, "HERE", tmp_path)
    gh = GH({1: pr(1)})
    cfg = {**CFG, "jobs": {"night_shift": True, "night_sort": True}}
    lines = ns.run(cfg, {}, NOW, print, lambda r: gh, clock=lambda: NOW)
    assert [c[1] for c in gh.calls if c[0] == "PUT"] == [f"/repos/{REPO}/pulls/1/merge"] and lines
    (tmp_path / ns.OFF).write_text("", encoding="utf-8")  # the off switch stops the sort too
    gh2 = GH({1: pr(1)})
    ns.run(cfg, {}, NOW, print, lambda r: gh2, clock=lambda: NOW)
    assert gh2.calls == []


def test_a_rename_out_of_a_protected_path_is_still_held():
    f = facts(files=[{"filename": "notes.md", "previous_filename": "CLAUDE.md"}])
    assert so.sort(f, CFG)["bucket"] == "hold"


def test_a_coderabbit_review_of_an_older_commit_does_not_count_and_it_asks_once_for_the_new_one():
    gh = GH({1: pr(1)})
    gh.reviewed = "c" * 40
    st, _, _ = sort_pass(gh)
    assert not [c for c in gh.calls if c[0] == "PUT"]
    asks = [c for c in gh.calls if c[0] == "POST"]
    assert len(asks) == 1 and asks[0][2]["body"].startswith("@coderabbitai review")
    assert "newest commit" in st["sorted"]["board"][0]["why"]
    gh.comments = {1: [{"body": asks[0][2]["body"]}]}
    st["next_sort"] = 0
    sort_pass(gh, st)
    assert len([c for c in gh.calls if c[0] == "POST"]) == 1


def test_a_fixer_that_does_nothing_does_not_block_the_next_fix_in_the_repo():
    gh = GH({1: pr(1), 2: pr(2)})
    gh.get = lambda path, old=gh.get: {"behind_by": 1} if "/compare/" in path else old(path)
    seen = []

    def fixer(f, v):
        seen.append(f["pr"])
        return None if f["pr"] == 1 else {"kind": "fixed", "line": "ok"}
    sort_pass(gh, fixer=fixer)
    assert seen == [1, 2]


def test_a_dry_run_leaves_pending_fix_watches_alone():
    st = {"fix_watch": [{"repo": REPO, "pr": 1}]}
    assert nf.watch(None, None, st, NOW, print, lambda: False, {"dry_run": True}) == []
    assert st["fix_watch"] == [{"repo": REPO, "pr": 1}]


def test_a_failed_undo_keeps_the_watch_and_the_off_switch_stops_the_undo_push(tmp_path):
    after = "f" * 40
    rec = {"repo": REPO, "pr": 1, "branch": "b", "before": SHA, "after": after, "kind": "lint", "why": "w",
           "title": "t", "url": "u"}
    gh = GH({1: pr(1, sha=after)})
    gh.get = lambda path, old=gh.get: ({"total_count": 1, "check_runs": [{"name": "tests", "status": "completed",
                                                                           "conclusion": "failure"}]}
                                       if "/check-runs" in path else old(path))

    class Refused(Runner):
        def __call__(self, cmd, cwd, timeout, env=None):
            if isinstance(cmd, list) and "push" in cmd:
                self.cmds.append(cmd)
                return 1, "rejected"
            return super().__call__(cmd, cwd, timeout, env)
    st = {"fix_watch": [dict(rec)]}
    nf.watch(gh, lambda r: "tok", st, NOW, print, lambda: False, {"dry_run": False, "night_fix_dir": tmp_path},
             Refused(sha=after))
    assert len(st["fix_watch"]) == 1 and st["fix_watch"][0]["undo_tries"] == 1  # kept, retried next pass
    flips = iter([False, True])  # off switch goes on during the clone
    r = Runner(sha=after)
    st = {"fix_watch": [dict(rec)]}
    nf.watch(gh, lambda r: "tok", st, NOW, print, lambda: next(flips), {"dry_run": False, "night_fix_dir": tmp_path}, r)
    assert pushes(r) == [] and len(st["fix_watch"]) == 1


def test_a_failed_clone_leaves_no_sandbox_behind(tmp_path):
    with pytest.raises(nf.Moved):
        with nf.Sandbox(REPO, "b", SHA, "tok", tmp_path, Runner(sha="b" * 40)):
            pass
    assert list(tmp_path.iterdir()) == []


def test_a_test_fix_may_not_touch_what_steers_the_test_run():
    assert nf.allowed(["conftest.py"], "test", {"conftest.py"}) == "conftest.py"
    assert nf.allowed(["pyproject.toml"], "test", {"pyproject.toml"}) == "pyproject.toml"


def test_a_command_that_runs_too_long_is_stopped_with_its_children(tmp_path):
    started, late = tmp_path / "started.txt", tmp_path / "late.txt"
    child = tmp_path / "child.py"
    child.write_text(f"import os, time\nopen({str(started)!r}, 'w').write(str(os.getpid()))\ntime.sleep(4)\n"
                     f"open({str(late)!r}, 'w').write('x')\n", encoding="utf-8")
    parent = tmp_path / "parent.py"
    parent.write_text(f"import os, subprocess, sys, time\nsubprocess.Popen([sys.executable, {str(child)!r}])\n"
                      f"while not os.path.exists({str(started)!r}): time.sleep(0.02)\ntime.sleep(10)\n",
                      encoding="utf-8")
    code, _ = nf.run([sys.executable, str(parent)], tmp_path, 2)
    assert started.exists(), "the child never started, so this proves nothing"
    time.sleep(3)
    assert code == 124 and not late.exists()  # the child was stopped with its parent, before it could write


def test_a_test_run_never_sees_credential_variables(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "t1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "t2")
    monkeypatch.setenv("NIGHT_TEST_PLAIN", "ok")
    seen = {}

    def runner(cmd, cwd, timeout, env=None):
        seen.update(env or {})
        return 0, ""
    box = nf.Sandbox.__new__(nf.Sandbox)
    box.dir, box.runner = tmp_path, runner
    nf.suite(box, {"test": "TESTS"})
    assert "GH_TOKEN" not in seen and "ANTHROPIC_API_KEY" not in seen
    assert seen["NIGHT_TEST_PLAIN"] == "ok" and seen["PYTHONPATH"] == str(tmp_path)


def test_a_suite_that_rewrites_an_expected_output_gets_nothing_pushed(tmp_path):
    class Regenerates(Runner):
        def __call__(self, cmd, cwd, timeout, env=None):
            if cmd == "TESTS":
                (Path(cwd) / "tests").mkdir(exist_ok=True)
                (Path(cwd) / "tests" / "a.out").write_text("new", encoding="utf-8")
                self.files.setdefault("tests/a.out", "old")
            return super().__call__(cmd, cwd, timeout, env)
    r = Regenerates(files={"bite.py": "y = 1\n"})
    got = nf.fix(fix_facts(suggestions=SUG), {"fix": "suggest"}, GH({}), "tok", {**FIXCFG, "night_fix_dir": tmp_path},
                 None, print, lambda: False, {}, r)
    assert got["kind"] == "fix_failed" and "a.out" in got["line"] and pushes(r) == []


def test_the_watch_is_written_before_the_push_and_kept_if_the_push_blows_up(tmp_path):
    st = {}

    class Push(Runner):
        def __call__(self, cmd, cwd, timeout, env=None):
            if isinstance(cmd, list) and "push" in cmd:
                assert st["fix_watch"] and st["fix_watch"][0]["before"] == SHA  # already saved
                assert f"--force-with-lease=refs/heads/b:{SHA}" in cmd  # lands only on the exact head
                raise OSError("network gone")
            return super().__call__(cmd, cwd, timeout, env)
    with pytest.raises(OSError):
        nf.fix(fix_facts(suggestions=SUG), {"fix": "suggest"}, GH({}), "tok", {**FIXCFG, "night_fix_dir": tmp_path},
               None, print, lambda: False, st, Push(files={"bite.py": "y = 1\n"}))
    assert len(st["fix_watch"]) == 1  # the next pass reconciles it


def test_never_writes_to_main_even_as_a_pull_requests_head(tmp_path):
    r = Runner()
    for branch in ("main", "master"):
        assert nf.fix(facts(branch=branch, behind=1), {"fix": "update"}, GH({}), "tok", FIXCFG, None, print,
                      lambda: False, {}, r) is None
    with pytest.raises(PermissionError):
        nf.push_args("main", SHA)
    assert r.cmds == []


def test_the_off_switch_flipped_during_the_comment_read_stops_the_outside_note():
    switch = {"off": False}

    class Flipping(GH):
        def pages(self, path, limit=10):
            switch["off"] = True  # the switch goes on while the comments are being read
            return super().pages(path, limit)
    gh = Flipping({})
    f = {**facts(author="someone", ours=False), "sha": SHA}
    v = {"why": "merge conflict with main"}
    assert so.outside_note(gh, f, v, False, print, lambda: switch["off"]) is False and gh.calls == []
    assert so.outside_note(GH({}), f, v, False, print, lambda: False) is True  # control: switch stays off


def test_a_graphql_401_marks_the_client_rejected(monkeypatch):
    import io
    import urllib.error

    def refuse(req, timeout=60):
        raise urllib.error.HTTPError(req.full_url, 401, "Bad credentials", {}, io.BytesIO(b""))
    monkeypatch.setattr(night_clerk.urllib.request, "urlopen", refuse)
    gh = night_clerk.GitHub("t")
    with pytest.raises(urllib.error.HTTPError):
        gh.graphql(so.THREADS, {"owner": "a", "name": "b", "pr": 1})
    assert gh.rejected


def test_a_failed_push_keeps_the_watch_and_the_off_switch_right_before_the_push_stops_it(tmp_path):
    class Refused(Runner):
        def __call__(self, cmd, cwd, timeout, env=None):
            if isinstance(cmd, list) and "push" in cmd:
                self.cmds.append(cmd)
                return 1, "error: secret-looking output ghp_x"
            return super().__call__(cmd, cwd, timeout, env)
    st = {}
    got = nf.fix(fix_facts(suggestions=SUG), {"fix": "suggest"}, GH({}), "tok", {**FIXCFG, "night_fix_dir": tmp_path},
                 None, print, lambda: False, st, Refused(files={"bite.py": "y = 1\n"}))
    assert got["kind"] == "fix_failed" and len(st["fix_watch"]) == 1  # the push may have landed: watch decides
    assert "ghp_x" not in got["line"]  # git's output stays in the PC's log, never in a GitHub post
    calls = {"n": 0}

    def flips():  # off only at the third look (after the commit): the last check before the push must catch it
        calls["n"] += 1
        return calls["n"] > 2
    r, st2 = Runner(files={"bite.py": "y = 1\n"}), {}
    assert nf.fix(fix_facts(suggestions=SUG), {"fix": "suggest"}, GH({}), "tok", {**FIXCFG, "night_fix_dir": tmp_path},
                  None, print, flips, st2, r) is None
    assert pushes(r) == [] and not st2.get("fix_watch")


def test_failed_suite_output_stays_off_github(tmp_path):
    r = Runner(suite=(1,), files={"bite.py": "y = 1\n"})
    got = nf.fix(fix_facts(suggestions=SUG), {"fix": "suggest"}, GH({}), "tok", {**FIXCFG, "night_fix_dir": tmp_path},
                 None, print, lambda: False, {}, r)
    assert "assert 1 == 2" not in got["line"] and "PC's log" in got["line"]


def test_a_fresh_bot_issue_alone_sends_no_ping():
    gh = GH({})
    cfg = {**CFG, "utc_offset_hours": -5, "ping_issue": {"repo": REPO, "number": 380}}
    fresh = {"repo": REPO, "pr": 9, "title": "t", "bucket": "claude", "why": "w", "url": "u", "opened": NOW - 3600}
    st = {"issues": {"board": [fresh], "unread": []}}
    assert so.ping(cfg, st, NOW, print, lambda r: gh, "connabyss", lambda: False) is None and gh.calls == []


def test_a_cut_short_issue_list_is_named_in_the_ping_not_hidden():
    st = {}
    so.issues({**CFG, "issue_sort_repos": [REPO]}, st, NOW, print,
              lambda r: Issues({REPO: [issue(n, "x", login="someone", user={"login": "p", "type": "User"})
                                       for n in range(so.ISSUE_PAGES * 100)]}))
    assert st["issues"]["unread"] == [f"{REPO} (past the first {so.ISSUE_PAGES * 100})"]


def test_no_new_fix_on_a_pull_request_whose_last_fix_is_still_watched():
    gh = GH({1: pr(1)})
    gh.get = lambda path, old=gh.get: {"behind_by": 2} if "/compare/" in path else old(path)
    tries = []

    def fixer(f, v):
        tries.append(v["fix"])
        return {"kind": "pushed", "line": "x"}
    st, _, _ = sort_pass(gh, {"fix_watch": [{"repo": REPO, "pr": 1}]}, fixer=fixer)
    assert tries == [] and st["sorted"]["board"][0]["bucket"] == "wait"
    sort_pass(gh, fixer=fixer)  # control: no watch, the fix goes ahead
    assert tries == ["update"]


def test_model_test_fixes_stay_off_unless_the_repo_turns_them_on(tmp_path):
    r = Runner(suite=(1, 0), files={"bite.py": "y = 1\n"})
    cfg = {"night_fix": {REPO: {"test": "TESTS"}}, "night_fix_dir": tmp_path}
    asked = []
    assert nf.fix(fix_facts(checks=("red", ["tests"])), {"fix": "test"}, GH({}), "tok", cfg,
                  lambda *a: asked.append(a), print, lambda: False, {}, r) is None
    assert r.cmds == [] and asked == []  # nothing cloned, nothing run, no model asked
    assert nf.allowed([".pytest.ini"], "test", {".pytest.ini"})  # the hidden pytest config is the judge's too


def test_issue_sort_asks_for_all_ten_pages():
    asked = []

    class Counting(Issues):
        def pages(self, path, limit=10):
            asked.append(limit)
            return super().pages(path, limit)
    so.issues({**CFG, "issue_sort_repos": [REPO]}, {}, NOW, print, lambda r: Counting({REPO: []}))
    assert asked == [10]


def test_git_commit_output_stays_in_the_pc_log(tmp_path):
    class NoCommit(Runner):
        def __call__(self, cmd, cwd, timeout, env=None):
            if isinstance(cmd, list) and "commit" in cmd:
                self.cmds.append(cmd)
                return 1, "MARKER-commit-output"
            return super().__call__(cmd, cwd, timeout, env)
    logs = []
    got = nf.fix(fix_facts(suggestions=SUG), {"fix": "suggest"}, GH({}), "tok", {**FIXCFG, "night_fix_dir": tmp_path},
                 None, logs.append, lambda: False, {}, NoCommit(files={"bite.py": "y = 1\n"}))
    assert got["kind"] == "fix_failed" and "MARKER" not in got["line"] and any("MARKER" in x for x in logs)


def test_the_last_failed_undo_keeps_git_output_off_github(tmp_path):
    after = "f" * 40
    rec = {"repo": REPO, "pr": 1, "branch": "b", "before": SHA, "after": after, "kind": "lint", "why": "w",
           "title": "t", "url": "u", "undo_tries": nf.UNDO_TRIES - 1}
    gh = GH({1: pr(1, sha=after)})
    gh.get = lambda path, old=gh.get: ({"total_count": 1, "check_runs": [{"name": "tests", "status": "completed",
                                                                           "conclusion": "failure"}]}
                                       if "/check-runs" in path else old(path))

    class Refused(Runner):
        def __call__(self, cmd, cwd, timeout, env=None):
            if isinstance(cmd, list) and "push" in cmd:
                self.cmds.append(cmd)
                return 1, "MARKER-push-output"
            return super().__call__(cmd, cwd, timeout, env)
    st = {"fix_watch": [rec]}
    lines = nf.watch(gh, lambda r: "tok", st, NOW, print, lambda: False, {"dry_run": False, "night_fix_dir": tmp_path},
                     Refused(sha=after))
    assert st["fix_watch"] == [] and "revert it" in lines[0]
    assert "MARKER" not in str(lines) and "MARKER" not in str(st.get("events"))


def test_a_failed_or_cut_short_change_list_pushes_nothing(tmp_path):
    for status in ((1, ""), (0, " M a.py\0" * 1000)):
        class Status(Runner):
            def __call__(self, cmd, cwd, timeout, env=None, status=status):
                if isinstance(cmd, list) and "status" in cmd:
                    self.cmds.append(cmd)
                    return status
                return super().__call__(cmd, cwd, timeout, env)
        r = Status(files={"bite.py": "y = 1\n"})
        with pytest.raises(OSError):
            nf.fix(fix_facts(suggestions=SUG), {"fix": "suggest"}, GH({}), "tok",
                   {**FIXCFG, "night_fix_dir": tmp_path}, None, print, lambda: False, {}, r)
        assert pushes(r) == []


def test_the_models_own_words_never_reach_the_commit_message(tmp_path):
    r = Runner(suite=(1, 0), files={"bite.py": "y = 1\n"})
    got = nf.fix(fix_facts(checks=("red", ["tests"])), {"fix": "test"}, GH({}), "tok",
                 {**FIXCFG, "night_fix_dir": tmp_path},
                 lambda *a: {"why": "MARKER-model", "edits": [{"path": "bite.py", "find": "y = 1", "replace": "y = 2"}]},
                 print, lambda: False, {}, r)
    assert got["kind"] == "pushed" and "MARKER" not in got["line"] and "MARKER" not in str(r.cmds)


def test_a_pull_request_retargeted_after_the_sort_is_not_merged():
    gh = GH({1: pr(1, base={"ref": "release"})})
    f = {**facts(), "bucket": "merge"}
    assert so.merge(gh, f, False, print, lambda: False) is False and gh.calls == []
    assert so.merge(GH({1: pr(1)}), f, False, print, lambda: False) is True  # control: same base and head


def test_the_off_switch_flipped_during_the_merge_reread_stops_the_merge():
    switch = {"off": False}

    class Flipping(GH):
        def get(self, path):
            switch["off"] = True
            return super().get(path)
    gh = Flipping({1: pr(1)})
    assert so.merge(gh, {**facts(), "bucket": "merge"}, False, print, lambda: switch["off"]) is False
    assert gh.calls == []


def test_a_non_ascii_or_renamed_file_is_staged_by_its_real_name(tmp_path):
    class Status(Runner):
        def __call__(self, cmd, cwd, timeout, env=None):
            if isinstance(cmd, list) and "status" in cmd:
                return 0, " M caf\u00e9.py\0R  new.py\0old.py\0"
            return super().__call__(cmd, cwd, timeout, env)
    box = nf.Sandbox.__new__(nf.Sandbox)
    box.runner, box.token, box.dir = Status(), "tok", tmp_path
    assert box.changed() == ["caf\u00e9.py", "new.py", "old.py"]
    assert box.changed(staging=True) == ["caf\u00e9.py", "new.py"]  # old.py already left the index


def test_the_watch_reads_every_page_of_check_runs(tmp_path):
    after = "f" * 40
    st = {"fix_watch": [{"repo": REPO, "pr": 1, "branch": "b", "before": SHA, "after": after, "kind": "lint",
                         "why": "w", "title": "t", "url": "u"}]}
    gh = GH({1: pr(1, sha=after)})
    ok = {"name": "x", "status": "completed", "conclusion": "success"}
    bad = {"name": "tests", "status": "completed", "conclusion": "failure"}

    def get(path, old=gh.get):
        if "/check-runs" in path:
            return {"total_count": 101, "check_runs": [ok] * 100 if path.endswith("&page=1") else [bad]}
        return old(path)
    gh.get = get
    r = Runner(sha=after)
    lines = nf.watch(gh, lambda repo: "tok", st, NOW, print, lambda: False, {"dry_run": False, "night_fix_dir": tmp_path}, r)
    assert len(pushes(r)) == 1 and "undone" in lines[0]  # the red run on page 2 counts


def test_profile_and_site_prs_are_listed_in_the_ping_read_publicly_when_the_app_is_missing():
    st = {}
    site = "connabyss/connabyss.github.io"
    cfg = {**CFG, "issue_sort_repos": [REPO], "pr_watch_repos": ["connabyss/connabyss", site]}
    app = Issues({REPO: [issue(5, "a bite pr", pull_request={})],
                  "connabyss/connabyss": [issue(80, "sun v4", login="connabyss", pull_request={},
                                                user={"login": "connabyss", "type": "User"})]})
    public = Issues({site: [issue(31, "seat links", pull_request={}, created="2026-12-09T03:00:00Z", draft=True)]})
    so.issues(cfg, st, NOW, print, lambda r: app, public=public)
    got = st["issues"]
    assert [(p["repo"], p["pr"]) for p in got["prs"]] == [("connabyss/connabyss", 80), (site, 31)]  # not bite's PR
    assert got["public"] == [site] and got["unread"] == [] and got["board"] == []
    body = so.ping_body("connabyss", "Wed Dec 9, 10 PM", [], [], [], [], NOW, 6, got["prs"], got["public"])
    assert "Open on profile and site (2)" in body and "[connabyss.github.io #31]" in body and "(draft)" in body
    assert "public API" in body and site in body


def test_open_profile_prs_alone_are_enough_to_send_the_ping():
    gh = GH({})
    cfg = {**CFG, "utc_offset_hours": -5, "ping_issue": {"repo": REPO, "number": 380}}
    p = {"repo": "connabyss/connabyss", "pr": 80, "title": "t", "url": "u", "opened": NOW - 60, "draft": False}
    assert so.ping(cfg, {"issues": {"board": [], "prs": [p], "unread": [], "public": []}}, NOW, print,
                   lambda r: gh, "connabyss", lambda: False)


def test_the_fast_lane_nudges_once_on_a_pr_only_ch_can_move_after_an_hour():
    gh = GH({})
    held = {"repo": REPO, "pr": 382, "title": "ci", "url": "u", "bucket": "hold", "needs": "ch",
            "why": "touches .github/", "opened": NOW - 2 * 3600}
    fresh = {**held, "pr": 383, "opened": NOW - 600}
    wait = {**held, "pr": 384, "bucket": "wait", "needs": None}
    site = {"repo": "connabyss/connabyss.github.io", "pr": 31, "title": "seat links", "url": "s",
            "opened": NOW - 3 * 3600, "draft": False}
    st = {"sorted": {"board": [held, fresh, wait]}, "issues": {"prs": [site]}}
    cfg = {**CFG, "ping_issue": {"repo": REPO, "number": 380}}

    def gh_for(repo):
        if repo == "connabyss/connabyss.github.io":
            raise OSError("404: app not installed")
        return gh
    assert so.nudge(cfg, st, NOW, print, gh_for, "connabyss", lambda: False) == [
        f"{REPO}#382", "connabyss/connabyss.github.io#31"]
    paths = [c[1] for c in gh.calls]
    assert paths == [f"/repos/{REPO}/issues/382/comments", f"/repos/{REPO}/issues/380/comments"]  # site -> ping issue
    assert all(c[2]["body"].startswith("@connabyss") for c in gh.calls) and "[connabyss.github.io #31](s)" in gh.calls[1][2]["body"]
    assert so.nudge(cfg, st, NOW + 7200, print, gh_for, "connabyss", lambda: False) == [f"{REPO}#383"]  # never again


def test_the_fast_lane_respects_the_off_switch_and_dry_run():
    held = {"repo": REPO, "pr": 1, "title": "t", "url": "u", "bucket": "hold", "needs": "ch", "why": "w",
            "opened": NOW - 7200}
    gh = GH({})
    st = {"sorted": {"board": [held]}}
    assert so.nudge(CFG, st, NOW, print, lambda r: gh, "connabyss", lambda: True) == [] and gh.calls == []
    assert so.nudge({**CFG, "dry_run": True}, st, NOW, print, lambda r: gh, "connabyss") == [f"{REPO}#1"]
    assert gh.calls == []


def test_staging_is_literal_and_a_failed_stage_stops_before_commit_and_push(tmp_path):
    class Stage(Runner):
        code = 0

        def __call__(self, cmd, cwd, timeout, env=None):
            if isinstance(cmd, list) and "add" in cmd:
                self.cmds.append(cmd)
                return self.code, "fatal: MARKER"
            return super().__call__(cmd, cwd, timeout, env)
    r = Stage(files={"a[1].py": "y = 1\n"})
    sug = [{"path": "a[1].py", "start": 1, "end": 1, "text": "y = 2\n"}]
    f = facts(files=[{"filename": "a[1].py"}], suggestions=sug)
    got = nf.fix(f, {"fix": "suggest"}, GH({}), "tok", {**FIXCFG, "night_fix_dir": tmp_path}, None, print,
                 lambda: False, {}, r)
    add = next(c for c in r.cmds if isinstance(c, list) and "add" in c)
    assert got["kind"] == "pushed" and add.index("--literal-pathspecs") < add.index("add") and add[-1] == "a[1].py"
    r = Stage(files={"a[1].py": "y = 1\n"})
    r.code = 128
    got = nf.fix(f, {"fix": "suggest"}, GH({}), "tok", {**FIXCFG, "night_fix_dir": tmp_path}, None, print,
                 lambda: False, {}, r)
    assert got["kind"] == "fix_failed" and "MARKER" not in got["line"]
    assert pushes(r) == [] and not any("commit" in c for c in r.cmds if isinstance(c, list))


def test_the_fast_lane_fallback_respects_the_off_switch_and_records_last_beyond_500():
    switch = {"off": False}

    def gh_for(repo):
        class Fails(GH):
            def call(self, method, path, data=None):
                switch["off"] = True
                raise OSError("404")
        return Fails({})
    held = {"repo": REPO, "pr": 1, "title": "t", "url": "u", "bucket": "hold", "needs": "ch", "why": "w",
            "opened": NOW - 7200}
    cfg = {**CFG, "ping_issue": {"repo": REPO, "number": 380}}
    assert so.nudge(cfg, {"sorted": {"board": [held]}}, NOW, print, gh_for, "connabyss",
                    lambda: switch["off"]) == []
    many = [{**held, "pr": n} for n in range(600)]
    st = {"sorted": {"board": many}}
    gh = GH({})
    assert len(so.nudge(cfg, st, NOW, print, lambda r: gh, "connabyss", lambda: False)) == 600
    assert so.nudge(cfg, st, NOW + 3600, print, lambda r: gh, "connabyss", lambda: False) == []  # none repeated
    assert len(gh.calls) == 600


def test_the_sort_and_the_handoff_suggestions_never_write_over_each_others_watch():
    gh = GH({1: pr(1)})
    gh.get = lambda path, old=gh.get: {"behind_by": 2} if "/compare/" in path else old(path)
    tries = []
    st, _, _ = sort_pass(gh, {"suggest_watch": [{"repo": REPO, "pr": 1}]},
                         fixer=lambda f, v: tries.append(v) or {"kind": "pushed", "line": "x"})
    assert tries == [] and st["sorted"]["board"][0]["bucket"] == "wait"
    import night_suggest
    started = []
    orig = night_suggest.start
    night_suggest.start = lambda *a: started.append(a)
    try:
        night_suggest.run(lambda r: gh, [{"repo": REPO, "pr": 1, "sha": SHA}], {"fix_watch": [{"repo": REPO, "pr": 1}]},
                          "connabyss", set(), False, print, lambda: False)
    finally:
        night_suggest.start = orig
    assert started == []


def test_a_fix_that_renames_a_file_stages_only_the_new_name(tmp_path):
    class Renamed(Runner):
        def __call__(self, cmd, cwd, timeout, env=None):
            if isinstance(cmd, list) and "status" in cmd:
                self.cmds.append(cmd)
                return 0, "R  new.py\0bite.py\0"
            return super().__call__(cmd, cwd, timeout, env)
    r = Renamed(files={"bite.py": "y = 1\n"})
    f = facts(files=[{"filename": "bite.py"}, {"filename": "new.py"}], suggestions=SUG)
    got = nf.fix(f, {"fix": "suggest"}, GH({}), "tok", {**FIXCFG, "night_fix_dir": tmp_path}, None, print,
                 lambda: False, {}, r)
    add = next(c for c in r.cmds if isinstance(c, list) and "add" in c)
    assert got["kind"] == "pushed" and add[add.index("--") + 1:] == ["new.py"]  # bite.py already left the index
