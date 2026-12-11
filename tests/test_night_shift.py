"""night_shift.py: while Claude's usage is out, Night Clerk merges only what Claude handed off, at the exact commit
Claude checked, and only when every box is checked. No key, no network: GitHub is faked."""
import json
import sys
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

import pytest

BOT = Path(__file__).resolve().parent.parent / "bot"
sys.path.insert(0, str(BOT))
import night_clerk  # noqa: E402
import night_shift as ns  # noqa: E402

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc).timestamp()
SHA = "a" * 40
ITEM = {"repo": "connabyss/bite", "pr": 375, "sha": SHA}


class GH:
    """A fake GitHub with one pull request, its checks and reviews, and doorbell issues."""

    def __init__(self, **over):
        self.pr = {"state": "open", "merged": False, "draft": False, "head": {"sha": SHA}, "base": {"ref": "main"},
                   "mergeable_state": "clean"}
        self.pr.update(over.pop("pr", {}))
        self.runs = over.pop("runs", [{"name": "tests", "status": "completed", "conclusion": "success"}])
        self.reviews = over.pop("reviews", [{"user": {"login": "coderabbitai[bot]"}, "commit_id": SHA}])
        self.doorbell = over.pop("doorbell", [])
        self.comments = over.pop("comments", {})
        self.calls = []

    def get(self, path):
        if "/check-runs" in path:
            return {"check_runs": self.runs}
        return self.pr

    def pages(self, path, limit=10):
        if path.endswith("/reviews"):
            return self.reviews
        if "labels=doorbell" in path:
            return self.doorbell
        if path.endswith("/comments"):
            return self.comments.get(int(path.split("/")[-2]), [])
        raise AssertionError(path)

    def call(self, method, path, data=None):
        self.calls.append((method, path, data))
        return {}


def handoff(tmp_path, items=(ITEM,), until=NOW + 3600, holds=()):
    (tmp_path / ns.HANDOFF_FILE).write_text(json.dumps({"until": ns.iso(until), "merge": list(items),
                                                         "holding_reply_repos": list(holds)}), encoding="utf-8")


def go(gh, tmp_path, monkeypatch, dry_run=False, state=None):
    monkeypatch.setattr(ns, "HERE", tmp_path)
    logs, state = [], {} if state is None else state
    ns.run({"jobs": {"night_shift": True}, "dry_run": dry_run}, state, NOW, logs.append, lambda repo: gh,
           clock=lambda: NOW)
    return logs, state


def merges(gh):
    return [c for c in gh.calls if c[0] == "PUT"]


def test_merges_a_handed_off_pull_request_when_every_box_is_checked(tmp_path, monkeypatch):
    handoff(tmp_path)
    gh = GH()
    logs, state = go(gh, tmp_path, monkeypatch)
    assert merges(gh) == [("PUT", "/repos/connabyss/bite/pulls/375/merge", {"merge_method": "squash", "sha": SHA})]
    # once only: the next pass doesn't try again
    go(gh, tmp_path, monkeypatch, state=state)
    assert len(merges(gh)) == 1


@pytest.mark.parametrize("over, why", [
    ({"pr": {"head": {"sha": "b" * 40}}}, "new commits"),
    ({"pr": {"mergeable_state": "blocked"}}, "not clean"),
    ({"pr": {"draft": True}}, "draft"),
    ({"pr": {"state": "closed"}}, "not open"),
    ({"runs": [{"name": "tests", "status": "in_progress", "conclusion": None}]}, "not green yet: tests"),
    ({"runs": [{"name": "tests", "status": "completed", "conclusion": "failure"}]}, "not green yet: tests"),
    ({"runs": []}, "no checks ran"),
    ({"reviews": [{"user": {"login": "coderabbitai[bot]"}, "commit_id": "c" * 40}]}, "no CodeRabbit review"),
    # CodeRabbit's newer layout: a finding in the review body, no thread, so GitHub still says "clean"
    ({"reviews": [{"user": {"login": "coderabbitai[bot]"}, "commit_id": SHA, "submitted_at": "2026-12-09T11:00:00Z",
                   "body": "<li><div><strong>Fix it.</strong></div><!-- cr-comment:v1:abc123 --></li>"}]},
     "1 note(s) nobody has answered"),
])
def test_any_unchecked_box_means_no_merge_and_says_why_once(tmp_path, monkeypatch, over, why):
    handoff(tmp_path)
    gh = GH(**over)
    logs, state = go(gh, tmp_path, monkeypatch)
    assert merges(gh) == []
    assert any(why in x for x in logs)
    logs2, _ = go(gh, tmp_path, monkeypatch, state=state)
    assert not any(why in x for x in logs2)  # said once, not every five minutes


def test_a_repo_without_coderabbit_can_skip_that_box(tmp_path, monkeypatch):
    handoff(tmp_path, items=[{**ITEM, "coderabbit": False}])
    gh = GH(reviews=[])
    go(gh, tmp_path, monkeypatch)
    assert len(merges(gh)) == 1


def test_never_merges_the_site_even_when_listed(tmp_path, monkeypatch):
    handoff(tmp_path, items=[{**ITEM, "repo": "connabyss/connabyss.github.io"}])
    gh = GH()
    logs, _ = go(gh, tmp_path, monkeypatch)
    assert merges(gh) == [] and any("site repo" in x for x in logs)


def test_an_expired_or_missing_handoff_does_nothing(tmp_path, monkeypatch):
    gh = GH()
    go(gh, tmp_path, monkeypatch)  # no handoff at all
    handoff(tmp_path, until=NOW - 1)
    go(gh, tmp_path, monkeypatch)
    assert gh.calls == []


def test_the_off_switch_and_a_dry_run_merge_nothing(tmp_path, monkeypatch):
    handoff(tmp_path)
    gh = GH()
    logs, _ = go(gh, tmp_path, monkeypatch, dry_run=True)
    assert merges(gh) == [] and any("would merge" in x for x in logs)
    (tmp_path / ns.OFF).write_text("", encoding="utf-8")
    go(gh, tmp_path, monkeypatch)
    assert merges(gh) == []


def test_the_client_refuses_anything_not_handed_off():
    gh = GH()
    shift = ns.MergeOnly(gh, {("connabyss/bite", 375): SHA})
    with pytest.raises(PermissionError):
        shift.merge("connabyss/bite", 376, SHA)
    with pytest.raises(PermissionError):
        shift.merge("connabyss/bite", 375, "b" * 40)
    assert gh.calls == []


def test_night_clerks_own_client_still_refuses_merges_without_the_shifts_rule(monkeypatch):
    with pytest.raises(PermissionError):
        night_clerk.GitHub("t").call("PUT", "/repos/connabyss/bite/pulls/1/merge", {})
    assert not night_clerk.write_allowed("PUT", "/repos/connabyss/bite/pulls/1/merge")

    def offline(*a, **k):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(night_clerk.urllib.request, "urlopen", offline)
    shift = night_clerk.GitHub("t", extra_rules=(("PUT", r"/repos/[^/]+/[^/]+/pulls/\d+/merge"),))
    with pytest.raises(urllib.error.URLError):  # past the gate: it reached the (faked) network
        shift.call("PUT", "/repos/connabyss/bite/pulls/1/merge", {})
    with pytest.raises(PermissionError):  # the extra rule is merge only
        shift.call("DELETE", "/repos/connabyss/bite/git/refs/heads/main")


def test_the_shift_client_may_take_down_a_comment_and_no_other_delete(monkeypatch):
    seen = {}

    def fake_run(cfg, state, now, log, token_for, clock=None, issue_token_for=None, ask=None):
        seen["shift"] = token_for("connabyss/bite")

    def offline(*a, **k):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(night_clerk.night_shift, "run", fake_run)
    monkeypatch.setattr(night_clerk.urllib.request, "urlopen", offline)
    night_clerk.run_night_shift({}, {}, NOW, lambda m: None, {}, make=lambda cfg, repo, perms=None: night_clerk.GitHub("t"))
    with pytest.raises(urllib.error.URLError):  # past the gate: a spent CodeRabbit ask can come down
        seen["shift"].call("DELETE", "/repos/connabyss/bite/issues/comments/5")
    for path in ("/repos/connabyss/bite/git/refs/heads/main", "/repos/connabyss/bite/issues/5",
                 "/repos/connabyss/bite"):
        with pytest.raises(PermissionError):
            seen["shift"].call("DELETE", path)


def test_a_doorbell_item_gets_one_holding_reply(tmp_path, monkeypatch):
    handoff(tmp_path, items=[], holds=["connabyss/bite"])
    gh = GH(doorbell=[{"number": 7}, {"number": 8}, {"number": 9}],
            comments={8: [{"body": f"x {ns.HOLD_MARK}", "user": {"login": "night-clerk-bite[bot]", "type": "Bot"}}],
                      9: [{"body": "on it", "user": {"login": "connabyss"}}]})
    go(gh, tmp_path, monkeypatch)
    posts = [c for c in gh.calls if c[0] == "POST"]
    assert [p[1] for p in posts] == ["/repos/connabyss/bite/issues/7/comments"]
    assert ns.HOLD_MARK in posts[0][2]["body"] and "real reply" in posts[0][2]["body"]


def test_the_handoff_can_come_from_the_owners_comment_but_no_one_elses():
    body = f"{ns.HANDOFF_MARK}\n```json\n" + json.dumps({"until": ns.iso(NOW + 60), "merge": [ITEM]}) + "\n```"

    class Issue(GH):
        def pages(self, path, limit=10):
            return [{"user": {"login": "connabyss"}, "body": body},
                    {"user": {"login": "stranger"}, "body": body.replace(SHA, "d" * 40)}]

    got = ns.read_handoff({"night_shift_issue": {"repo": "connabyss/bite", "number": 5}}, lambda r: Issue())
    assert got["merge"][0]["sha"] == SHA  # the stranger's newer comment is ignored


def test_a_malformed_handoff_is_dropped_not_guessed():
    assert ns.parse_handoff("not json") is None
    assert ns.parse_handoff(json.dumps({"merge": [ITEM]})) is None  # no until
    got = ns.parse_handoff(json.dumps({"until": ns.iso(NOW), "merge": [{**ITEM, "sha": "short"}, ITEM]}))
    assert [i["sha"] for i in got["merge"]] == [SHA]


def test_a_handoff_with_the_wrong_shapes_is_dropped_not_crashed_on():
    for bad in ({"merge": 375}, {"merge": "x"}, {"merge": [], "holding_reply_repos": "connabyss/bite"}):
        assert ns.parse_handoff(json.dumps({"until": ns.iso(NOW + 60), **bad})) is None


def test_the_site_ban_holds_in_any_letter_case(tmp_path, monkeypatch):
    handoff(tmp_path, items=[{**ITEM, "repo": "ConnaByss/Connabyss.GitHub.io"}])
    gh = GH()
    logs, _ = go(gh, tmp_path, monkeypatch)
    assert merges(gh) == [] and any("site repo" in x for x in logs)
    with pytest.raises(PermissionError):
        ns.MergeOnly(gh, {("connabyss/connabyss.github.io", 375): SHA}).merge("CONNABYSS/connabyss.github.io", 375, SHA)


def test_it_stops_before_the_next_write_once_the_handoff_runs_out(tmp_path, monkeypatch):
    # two ready PRs; the clock passes `until` after the first merge: the second must wait for Claude
    handoff(tmp_path, items=[ITEM, {**ITEM, "pr": 376}], until=NOW + 60)
    gh = GH()
    monkeypatch.setattr(ns, "HERE", tmp_path)
    ticks = iter([NOW, NOW, NOW + 120, NOW + 120, NOW + 120])
    logs = []
    ns.run({"jobs": {"night_shift": True}, "dry_run": False}, {}, NOW, logs.append, lambda r: gh,
           clock=lambda: next(ticks, NOW + 120))
    assert len(merges(gh)) == 1 and any("stopped" in x for x in logs)


def test_every_page_of_checks_counts(tmp_path, monkeypatch):
    class Paged(GH):
        def get(self, path):
            if "/check-runs" in path:
                page = int(path.rsplit("page=", 1)[1])
                runs = ([{"name": f"ok{i}", "status": "completed", "conclusion": "success"} for i in range(100)]
                        if page == 1 else [{"name": "late", "status": "completed", "conclusion": "failure"}])
                return {"total_count": 101, "check_runs": runs}
            return self.pr

    handoff(tmp_path)
    gh = Paged()
    logs, _ = go(gh, tmp_path, monkeypatch)
    assert merges(gh) == [] and any("not green yet: late" in x for x in logs)


def test_a_pasted_marker_from_a_person_does_not_count_as_the_reply(tmp_path, monkeypatch):
    handoff(tmp_path, items=[], holds=["connabyss/bite"])
    gh = GH(doorbell=[{"number": 7}],
            comments={7: [{"body": f"sneaky {ns.HOLD_MARK}", "user": {"login": "stranger", "type": "User"}}]})
    go(gh, tmp_path, monkeypatch)
    assert [c[1] for c in gh.calls if c[0] == "POST"] == ["/repos/connabyss/bite/issues/7/comments"]


def test_one_failed_item_keeps_the_replies_already_posted():
    class Flaky(GH):
        def pages(self, path, limit=10):
            if path.endswith("/8/comments"):
                raise urllib.error.URLError("down")
            return super().pages(path, limit)

    gh = Flaky(doorbell=[{"number": 7}, {"number": 8}])
    done = ns.hold(ns.MergeOnly(gh, {}), "connabyss/bite", False, lambda m: None)
    assert done == ["holding reply on connabyss/bite#7"]


def test_log_lines_wait_for_the_next_pass_when_the_issue_update_fails(tmp_path, monkeypatch):
    handoff(tmp_path)
    gh = GH()
    monkeypatch.setattr(ns, "HERE", tmp_path)
    cfg = {"jobs": {"night_shift": True}, "dry_run": False, "night_shift_issue": {"repo": "connabyss/bite", "number": 5}}
    state = {}

    def broken(*a, **k):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(ns, "write_log", broken)
    ns.run(cfg, state, NOW, lambda m: None, lambda r: gh, clock=lambda: NOW)
    assert state["night_shift"]["pending"] == [f"merged connabyss/bite#375 at `{SHA[:7]}`"]
    sent = []
    monkeypatch.setattr(ns, "write_log", lambda cfg, gh_for, lines, now, dry: sent.append(list(lines)))
    ns.run(cfg, state, NOW, lambda m: None, lambda r: gh, clock=lambda: NOW)
    assert sent == [[f"merged connabyss/bite#375 at `{SHA[:7]}`"]] and state["night_shift"]["pending"] == []


def test_checks_it_could_not_read_do_not_count_as_green(tmp_path, monkeypatch):
    class Endless(GH):
        def get(self, path):
            if "/check-runs" in path:
                ok = [{"name": "ok", "status": "completed", "conclusion": "success"}] * 100
                return {"total_count": 1001, "check_runs": ok}  # the 1001st, never read, could be red
            return self.pr

    handoff(tmp_path)
    gh = Endless()
    logs, _ = go(gh, tmp_path, monkeypatch)
    assert merges(gh) == [] and any("read 1000 of 1001 checks" in x for x in logs)


def _pending_cfg(number=5):
    return {"jobs": {"night_shift": True}, "dry_run": False,
            "night_shift_issue": {"repo": "connabyss/bite", "number": number}}


def _fail_once(monkeypatch, tmp_path, gh, state):
    def broken(*a, **k):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(ns, "HERE", tmp_path)
    monkeypatch.setattr(ns, "write_log", broken)
    ns.run(_pending_cfg(), state, NOW, lambda m: None, lambda r: gh, clock=lambda: NOW)
    assert state["night_shift"]["pending"]
    sent = []
    monkeypatch.setattr(ns, "write_log", lambda cfg, gh_for, lines, now, dry: sent.append(list(lines)))
    return sent


def test_left_over_log_lines_still_go_out_after_the_handoff_runs_out(tmp_path, monkeypatch):
    handoff(tmp_path)
    gh, state = GH(), {}
    sent = _fail_once(monkeypatch, tmp_path, gh, state)
    later = NOW + 7200  # past until
    ns.run(_pending_cfg(), state, later, lambda m: None, lambda r: gh, clock=lambda: later)
    assert sent == [[f"merged connabyss/bite#375 at `{SHA[:7]}`"]] and state["night_shift"]["pending"] == []
    assert len(merges(gh)) == 1  # and nothing new merged


def test_left_over_log_lines_never_land_on_a_different_issue(tmp_path, monkeypatch):
    handoff(tmp_path)
    gh, state = GH(), {}
    sent = _fail_once(monkeypatch, tmp_path, gh, state)
    logs = []
    ns.run(_pending_cfg(number=9), state, NOW, logs.append, lambda r: gh, clock=lambda: NOW)
    assert all("375" not in line for batch in sent for line in batch)
    assert state["night_shift"]["pending"] == [] and any("dropped 1 log line" in x for x in logs)


def test_a_retargeted_pull_request_waits(tmp_path, monkeypatch):
    # same head commit, different branch: not the diff Claude checked
    handoff(tmp_path)
    gh = GH(pr={"base": {"ref": "release"}})
    logs, _ = go(gh, tmp_path, monkeypatch)
    assert merges(gh) == [] and any("now targets 'release', not 'main'" in x for x in logs)


def test_a_handoff_issue_too_long_to_read_merges_nothing(tmp_path, monkeypatch):
    class Long(GH):
        def pages(self, path, limit=10):
            if path.endswith("/5/comments"):
                old = {"body": f"{ns.HANDOFF_MARK}\n```json\n" + json.dumps(
                    {"until": ns.iso(NOW + 3600), "merge": [ITEM]}) + "\n```", "user": {"login": "connabyss"}}
                return [old] + [{"body": "chatter", "user": {"login": "someone"}}] * (limit * 100 - 1)
            return super().pages(path, limit)

    monkeypatch.setattr(ns, "HERE", tmp_path)
    gh, logs = Long(), []
    ns.run({"jobs": {"night_shift": True}, "dry_run": False, "night_shift_issue": {"repo": "connabyss/bite", "number": 5}},
           {}, NOW, logs.append, lambda r: gh, clock=lambda: NOW)
    assert merges(gh) == [] and any("more comments than night shift reads" in x for x in logs)


def test_issue_work_uses_the_normal_token_not_the_merge_one(tmp_path, monkeypatch):
    handoff(tmp_path, holds=["connabyss/bite"])
    merge_gh, issue_gh = GH(), GH(doorbell=[{"number": 7}])
    monkeypatch.setattr(ns, "HERE", tmp_path)
    cfg = {"jobs": {"night_shift": True}, "dry_run": False, "night_shift_issue": {"repo": "connabyss/bite", "number": 5}}
    ns.run(cfg, {}, NOW, lambda m: None, lambda r: merge_gh, clock=lambda: NOW, issue_token_for=lambda r: issue_gh)
    assert [c[0] for c in merge_gh.calls] == ["PUT"]
    assert merges(issue_gh) == [] and {c[1] for c in issue_gh.calls} == {
        "/repos/connabyss/bite/issues/7/comments", "/repos/connabyss/bite/issues/5/comments"}
    assert "issues" not in ns.PERMISSIONS


def test_the_log_is_only_ever_night_clerks_own_comment(tmp_path, monkeypatch):
    other = {"id": 99, "body": f"old\n\n{ns.LOG_MARK}", "user": {"login": "some-other-app[bot]", "type": "Bot"}}
    gh = GH(comments={5: [other]})
    ns.write_log({"night_shift_issue": {"repo": "connabyss/bite", "number": 5}}, lambda r: ns.MergeOnly(gh, {}),
                 ["merged x"], NOW, False)
    assert [(c[0], c[1]) for c in gh.calls] == [("POST", "/repos/connabyss/bite/issues/5/comments")]


def test_night_clerk_wires_the_normal_token_to_issue_work_and_renews_it_after_a_401(monkeypatch):
    made, seen = [], {}

    class Client:
        def __init__(self, perms):
            self.perms, self.rejected = perms, False

    def make(cfg, repo, permissions=None):
        made.append(permissions)
        return Client(permissions)

    def fake_run(cfg, state, now, log, token_for, clock=None, issue_token_for=None, ask=None):
        seen["merge"], seen["issues"] = token_for("connabyss/bite"), issue_token_for("connabyss/bite")
        seen["issue_for"] = issue_token_for

    monkeypatch.setattr(night_clerk.night_shift, "run", fake_run)
    tokens = {}
    night_clerk.run_night_shift({}, {}, NOW, lambda m: None, tokens, make=make)
    assert seen["merge"].perms == ns.PERMISSIONS and seen["merge"].extra_rules
    assert seen["issues"].perms is None and not hasattr(seen["issues"], "extra_rules")
    seen["issues"].rejected = True  # GitHub said 401
    assert seen["issue_for"]("connabyss/bite") is not seen["issues"] and len(made) == 3


def test_when_the_handoff_runs_out_waiting_suggestions_go_to_claude_in_the_log(tmp_path, monkeypatch):
    handoff(tmp_path, items=[], until=NOW - 1)
    monkeypatch.setattr(ns, "HERE", tmp_path)
    sent = []
    monkeypatch.setattr(ns, "write_log", lambda cfg, gh_for, lines, now, dry: sent.append(list(lines)))
    rec = {"repo": "connabyss/bite", "pr": 7, "branch": "fix", "head": SHA, "files": {"x.py": {}}}
    state = {"night_shift": {"suggest_watch": [rec]}}
    gh = GH()
    ns.run(_pending_cfg(), state, NOW, lambda m: None, lambda r: gh, clock=lambda: NOW)
    assert "shift ended" in sent[0][0] and state["night_shift"]["suggest_watch"] == [] and gh.calls == []



def test_a_handoff_never_merges_a_pr_whose_night_shift_fix_is_still_watched(tmp_path, monkeypatch):
    handoff(tmp_path)
    gh = GH()
    state = {"night_shift": {"fix_watch": [{"repo": "connabyss/bite", "pr": 375}]}}
    logs, _ = go(gh, tmp_path, monkeypatch, state=state)
    assert merges(gh) == [] and any("still waiting on CI" in x for x in logs)
