"""Tests for Night Clerk (bot/night_clerk.py), CH's explainer bot. No key, no network: GitHub and the models are faked."""

import importlib.util
import json
from pathlib import Path

import urllib.error

import pytest

spec = importlib.util.spec_from_file_location("night_clerk", Path(__file__).parent.parent / "bot" / "night_clerk.py")
nc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nc)

NOW = 1_800_000_000  # 2027-01-15 08:00 UTC
SINCE = nc.iso(NOW - 3600)
NEW = nc.iso(NOW - 60)
OLD = nc.iso(NOW - 3 * 86400)
GOOD = {"what": "It adds a check for empty lists. Before, an empty list crashed the program.",
        "why": "People hit the crash on new repos.",
        "learn": "Check the empty case first: it's the input code most often forgets."}


class FakeGitHub:
    def __init__(self, pulls=(), closed=(), files=None, issues=(), comments=None):
        self.pulls, self.closed, self.files, self.issues = list(pulls), list(closed), files or {}, list(issues)
        self.comments = comments or {}
        self.writes = []

    def pages(self, path, limit=10):
        if path.endswith("/pulls?state=open"):
            return self.pulls
        if "/pulls?state=all" in path:
            return self.pulls + self.closed
        if "/pulls?state=closed" in path:
            return self.closed
        if "/files" in path:
            return self.files[int(path.split("/pulls/")[1].split("/")[0])]
        if "/issues?" in path:
            return self.issues
        if path.endswith("/comments"):
            return self.comments.get(int(path.split("/issues/")[1].split("/")[0]), [])
        raise AssertionError(path)

    def get(self, path):
        raise AssertionError(path)

    def post(self, path, data):
        assert nc.write_allowed("POST", path), path
        self.writes.append(("POST", path, data))
        return {"number": 300}

    def patch(self, path, data):
        assert nc.write_allowed("PATCH", path), path
        self.writes.append(("PATCH", path, data))

    def delete_comment(self, repo, comment_id):
        self.writes.append(("DELETE", f"/repos/{repo}/issues/comments/{comment_id}", None))


class FakeBrain:
    def __init__(self, local=None, up=True):
        self.local_answer = GOOD if local is None else local
        self.up = up
        self.calls = []

    def local_up(self):
        return self.up

    def local(self, system, user, schema):
        if schema is nc.PART_SCHEMA:
            self.calls.append(("part", user))
            return {"summary": f"summary of part {len(self.calls)}"}
        self.calls.append(("local", user))
        return self.local_answer


def pr(number=7, sha="abc1234def", title="feat: thing", created=NEW, login="connabyss", **kw):
    return {"number": number, "head": {"sha": sha}, "title": title, "body": "", "draft": False,
            "user": {"login": login}, "created_at": created, "updated_at": created, **kw}


def f(name, patch="@@ -1 +1 @@\n-a\n+b"):
    return {"filename": name, "patch": patch}


def state(**kw):
    s = nc.new_state(NOW - 3600)
    s.update(kw)
    return s


def clerk(gh, brain=None, st=None, now=NOW, **cfg):
    jobs = cfg.pop("jobs", {"explain": True, "label": True, "digest": False})
    conf = {**nc.DEFAULTS, "dry_run": False, "utc_offset_hours": 0, "jobs": jobs, **cfg}
    return nc.Clerk(conf, gh, brain or FakeBrain(), st or state(), now, log=lambda m: None)


# ------------------------------------------------------------ never merges

@pytest.mark.parametrize("method,path", [
    ("PUT", "/repos/connabyss/bite/pulls/7/merge"),
    ("POST", "/repos/connabyss/bite/pulls/7/reviews"),
    ("PATCH", "/repos/connabyss/bite/pulls/7"),
    ("PATCH", "/repos/connabyss/bite/issues/7"),
    ("PUT", "/repos/connabyss/bite/contents/bite.py"),
    ("POST", "/repos/connabyss/bite/git/refs"),
    ("DELETE", "/repos/connabyss/bite/issues/comments/5"),
    ("POST", "/repos/connabyss/bite/issues/7/comments/../../pulls/7/merge"),
])
def test_only_comments_labels_and_the_ledger_get_through(method, path):
    assert not nc.write_allowed(method, path)
    with pytest.raises(PermissionError):
        nc.GitHub("t").call(method, path, {})


def test_comments_labels_ledger_and_token_are_allowed():
    assert nc.write_allowed("POST", "/repos/connabyss/bite/issues/7/comments")
    assert nc.write_allowed("PATCH", "/repos/connabyss/bite/issues/comments/99")
    assert nc.write_allowed("POST", "/repos/connabyss/bite/issues/7/labels")
    assert nc.write_allowed("POST", "/repos/connabyss/bite/issues")
    assert nc.write_allowed("POST", "/app/installations/12/access_tokens")


# ------------------------------------------------------------ explanations

def test_new_pull_request_gets_one_plain_words_note():
    gh = FakeGitHub(pulls=[pr()], files={7: [f("recent.py")]})
    c = clerk(gh)
    c.run()
    [(method, path, data)] = gh.writes
    assert (method, path) == ("POST", "/repos/connabyss/bite/issues/7/comments")
    body = data["body"]
    assert body.startswith(nc.CARD) and nc.MARK in body and "ledger entry for `abc1234`" in body
    assert "**What changed:** It adds a check for empty lists." in body
    assert "**Why:** People hit the crash" in body and "**One thing to learn:** Check the empty case" in body
    assert "isn't a review" in body and "never merges" in body
    assert c.state["explained"]["connabyss/bite#7"] == "abc1234def"
    assert c.state["entries"]["7"]["learn"].startswith("Check the empty case")


def test_no_test_or_rule_checks_that_is_bites_job():
    gh = FakeGitHub(pulls=[pr(title="fix: no test here")], files={7: [f("recent.py")]})
    clerk(gh).run()
    body = gh.writes[0][2]["body"]
    assert "tests/" not in body and "House rules" not in body


def test_model_text_cannot_ping_link_or_inject_html():
    sneaky = {"what": "ask @someone <img src=x> see https://evil.example/x " + "z" * 900,
              "why": "because", "learn": "things"}
    gh = FakeGitHub(pulls=[pr()], files={7: [f("a.py")]})
    clerk(gh, FakeBrain(local=sneaky)).run()
    body = gh.writes[0][2]["body"]
    assert "@someone" not in body and "@​someone" in body
    assert "<img" not in body and "evil.example" not in body
    assert "z" * 700 not in body


def test_a_garbled_answer_does_not_spill_one_part_into_another():
    spilled = {"what": "Footers show tags as code. why':'The bot missed pushes. learn':'Poll cheaply.'}",
               "why": "The bot missed pushes.", "learn": 'Poll cheaply. "what": "x"'}
    parts = nc.tidy(spilled)
    assert parts == {"what": "Footers show tags as code.", "why": "The bot missed pushes.", "learn": "Poll cheaply."}
    assert nc.tidy({"what": "Why it matters: speed", "why": "w", "learn": "l"})["what"] == "Why it matters: speed"


def test_the_public_verdict_wins_over_a_lagging_state_file():
    # the edit for def5678 landed but the state file still says abc1234 (a crash before saving); the PR is back
    # on abc1234, so the comment names a commit the PR isn't on: weigh it again
    gh = ReviewGitHub(pulls=[pr(sha="abc1234def")], files={7: [f("a.py")]}, reviews=[rabbit_review(t=SINCE)],
                      comments={7: [ref_comment("def5678")]})
    c = clerk(gh, RefBrain(), st=state(refereed={"connabyss/bite#7": SINCE}, refereed_sha={"connabyss/bite#7": "abc1234def"}),
              jobs=REF)
    c.run()
    assert [m for m, _, _ in gh.writes] == ["PATCH"] and "`abc1234`" in gh.writes[0][2]["body"]


def test_a_repo_that_fails_gets_a_fresh_token_next_time():
    forgot = []
    def token_for(cfg, repo):
        raise urllib.error.URLError("401 bad credentials")
    token_for.forget = forgot.append
    nc.run_repos({**nc.DEFAULTS, "jobs": {}, "repos": ["connabyss/bite"]}, FakeBrain(), state(), NOW, lambda m: None,
                 token_for=token_for)
    assert forgot == ["connabyss/bite"]


def test_a_cached_token_github_rejects_is_dropped_even_when_the_jobs_catch_the_401(monkeypatch):
    def refuse(req, timeout=60):
        raise urllib.error.HTTPError(req.full_url, 401, "Bad credentials", {}, None)
    monkeypatch.setattr(nc.urllib.request, "urlopen", refuse)
    cached, forgot = nc.GitHub("old-token"), []
    def token_for(cfg, repo):
        return cached
    token_for.forget = forgot.append
    said = []
    nc.run_repos({**nc.DEFAULTS, "jobs": dict(REF), "repos": ["connabyss/bite"]}, FakeBrain(), state(), NOW,
                 said.append, token_for=token_for, quick=True)
    assert cached.rejected and forgot == ["connabyss/bite"]


def test_a_tag_the_note_talks_about_stays_readable():
    # trawl #105: "checks that the footer starts with <sub>" was posted as "starts with and ends with ."
    said = nc.clean("the footer starts with <sub> and ends with </sub>, not <img src=x>")
    assert said == "the footer starts with `<sub>` and ends with `</sub>`, not"


def test_long_dashes_are_swapped_for_plain_ones():
    gh = FakeGitHub(pulls=[pr()], files={7: [f("a.py")]})
    clerk(gh, FakeBrain(local={**GOOD, "learn": "Pin it\u2014small rules work."})).run()
    assert "Pin it - small rules work." in gh.writes[0][2]["body"]


def test_an_answer_missing_a_part_is_not_posted_and_retried_later():
    gh = FakeGitHub(pulls=[pr()], files={7: [f("a.py")]})
    c = clerk(gh, FakeBrain(local={"what": "x", "why": "", "learn": "y"}))
    c.run()
    assert gh.writes == [] and "connabyss/bite#7" not in c.state["explained"]


def test_same_commit_is_not_explained_twice():
    gh = FakeGitHub(pulls=[pr()], files={7: [f("recent.py")]})
    c = clerk(gh)
    c.run()
    c.run()
    assert len(gh.writes) == 1


def test_new_commit_edits_its_own_note_not_a_look_alike():
    mine = {"id": 55, "user": {"login": "night-clerk-bite[bot]"}, "body": nc.MARK + "\nold"}
    fake = {"id": 56, "user": {"login": "mallory"}, "body": nc.MARK + "\nlook-alike"}
    gh = FakeGitHub(pulls=[pr(sha="ffff000")], files={7: [f("recent.py")]}, comments={7: [fake, mine]})
    clerk(gh, st=state(explained={"connabyss/bite#7": "abc1234def"})).run()
    assert [(m, p) for m, p, _ in gh.writes] == [("PATCH", "/repos/connabyss/bite/issues/comments/55")]


def test_drafts_dependabot_and_untouched_old_prs_are_skipped():
    gh = FakeGitHub(pulls=[pr(1, draft=True), pr(2, login="dependabot[bot]"), pr(3, created=OLD)],
                    files={1: [f("a.py")], 2: [f("a.py")], 3: [f("a.py")]})
    clerk(gh).run()
    assert gh.writes == []


def test_lm_studio_asleep_means_try_later_not_skip():
    gh = FakeGitHub(pulls=[pr()], files={7: [f("recent.py")]})
    c = clerk(gh, FakeBrain(up=False))
    c.run()
    assert gh.writes == [] and "connabyss/bite#7" not in c.state["explained"]
    c.brain.up = True
    c.run()
    assert len(gh.writes) == 1


# ------------------------------------------------------------ local model only, long diffs in parts

def test_small_diff_is_read_whole_by_the_local_model():
    gh = FakeGitHub(pulls=[pr()], files={7: [f(".github/workflows/tests.yml")]})
    brain = FakeBrain()
    clerk(gh, brain).run()
    assert [k for k, _ in brain.calls] == ["local"]
    assert "Written by a local model (gpt-oss-20b)" in gh.writes[0][2]["body"]


def test_long_diff_is_read_in_parts_then_explained_from_them():
    gh = FakeGitHub(pulls=[pr()], files={7: [f("recent.py", "+x" * 9000), f("bite.py", "+y" * 9000),
                                              f("repo.py", "+z" * 9000)]})
    brain = FakeBrain()
    c = clerk(gh, brain)
    c.run()
    kinds = [k for k, _ in brain.calls]
    assert kinds == ["part"] * (len(kinds) - 1) + ["local"] and len(kinds) >= 3
    final = brain.calls[-1][1]
    assert "summary of part 1" in final and "+x+x" not in final and "feat: thing" in final
    assert all(len(u) < nc.DEFAULTS["local_max_chars"] + 5000 for _, u in brain.calls)
    assert f"reading the diff in {len(kinds) - 1} parts" in gh.writes[0][2]["body"]


def test_diff_parts_keep_whole_files_cut_big_ones_and_name_what_is_left_out():
    files = [f("a.py", "+a" * 10), f("big.py", "+b" * 300), f("c.py", "+c" * 10), f("d.py", "+d" * 400)]
    parts, left_out = nc.diff_parts(files, 200, 4)
    assert len(parts) == 4 and all(len(p) <= 200 for p in parts)
    assert parts[0] == "--- a.py\n" + "+a" * 10 and parts[1].startswith("--- big.py")
    assert left_out == ["big.py", "c.py", "d.py"]  # big.py only partly read


def test_no_paid_ai_anywhere():
    src = (Path(__file__).parent.parent / "bot" / "night_clerk.py").read_text(encoding="utf-8")
    assert "anthropic" not in src.lower() and "ANTHROPIC_API_KEY" not in src
    assert not any(k.startswith("claude") for k in nc.DEFAULTS)


def test_parse_json_finds_the_object_inside_words():
    assert nc.parse_json('Sure!\n```json\n{"what": "}", "why": "a", "learn": "b"}\n```') == \
        {"what": "}", "why": "a", "learn": "b"}
    with pytest.raises(ValueError):
        nc.parse_json("no json here")


# ------------------------------------------------------------ the morning digest

DIGEST = {"explain": False, "label": False, "digest": True}


def busy_night():
    entries = {"7": {"what": GOOD["what"], "learn": GOOD["learn"]}}
    merged = [pr(7, title="fix: empty lists", merged_at=NEW), pr(5, title="old one", merged_at=OLD)]
    issue = {"number": 9, "title": "crash @someone", "created_at": NEW, "user": {"login": "x", "type": "User"}}
    return FakeGitHub(pulls=[pr(8, title="docs: tidy")], closed=merged, issues=[issue]), entries


def test_morning_digest_rolls_up_the_night_once():
    gh, entries = busy_night()
    c = clerk(gh, st=state(entries=entries, ledger_issue=42), jobs=DIGEST)
    c.run()
    c.run()
    [(method, path, data)] = gh.writes
    assert (method, path) == ("POST", "/repos/connabyss/bite/issues/42/comments")
    body = data["body"]
    assert body.startswith("**The Night Ledger** · Fri Jan 15")
    assert "filed 3 entries" in body
    assert "**Merged**\n- #7 fix: empty lists<br>It adds a check for empty lists." in body
    assert "#5" not in body  # merged before the night started
    assert "**Opened**\n- #8 docs: tidy" in body
    assert "**New issues**\n- #9 crash @​someone" in body
    assert "**Lessons from the night**\n- #7: Check the empty case" in body


def test_digest_waits_for_the_morning_hour():
    gh, entries = busy_night()
    clerk(gh, st=state(entries=entries, ledger_issue=42), jobs=DIGEST, digest_hour=9).run()
    assert gh.writes == []


def test_quiet_night_posts_nothing_but_counts_as_done():
    gh = FakeGitHub()
    c = clerk(gh, st=state(ledger_issue=42), jobs=DIGEST)
    c.run()
    assert gh.writes == [] and c.state["last_digest_day"] == "2027-01-15"


def test_first_digest_opens_the_ledger_issue_once():
    gh, entries = busy_night()
    c = clerk(gh, st=state(entries=entries), jobs=DIGEST)
    c.run()
    assert gh.writes[0][:2] == ("POST", "/repos/connabyss/bite/issues")
    assert gh.writes[0][2]["title"] == "The Night Ledger"
    assert gh.writes[1][1] == "/repos/connabyss/bite/issues/300/comments"
    assert c.state["ledger_issue"] == 300


def test_the_ledger_issue_never_gets_a_label():
    gh = FakeGitHub(issues=[{"number": 42, "title": "The Night Ledger", "labels": [], "created_at": NEW,
                             "user": {"login": "connabyss", "type": "User"}}])
    clerk(gh, FakeBrain(local={"labels": ["bug"]}), st=state(ledger_issue=42),
          jobs={"explain": False, "label": True, "digest": False}).run()
    assert gh.writes == []


# ------------------------------------------------------------ labels

def issue(number=9, login="stranger", created=NEW, labels=(), pull=False):
    it = {"number": number, "title": "crash on empty repo", "body": "Traceback ...", "labels": list(labels),
          "user": {"login": login, "type": "User"}, "created_at": created}
    if pull:
        it["pull_request"] = {}
    return it


def test_label_only_from_the_allowed_list():
    gh = FakeGitHub(issues=[issue()])
    c = clerk(gh, FakeBrain(local={"labels": ["bug", "wontfix", "made-up"]}))
    c.run()
    assert gh.writes == [("POST", "/repos/connabyss/bite/issues/9/labels", {"labels": ["bug"]})]
    assert c.state["labeled"] == ["connabyss/bite#9"]


def test_labeled_issues_old_issues_and_prs_are_left_alone():
    gh = FakeGitHub(issues=[issue(1, labels=[{"name": "bug"}]), issue(2, created=OLD), issue(3, pull=True)])
    clerk(gh, FakeBrain(local={"labels": ["bug"]}), jobs={"explain": False, "label": True, "digest": False}).run()
    assert gh.writes == []


# ------------------------------------------------------------ settings and state

def test_config_merges_jobs(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"app_id": "1", "jobs": {"label": False}}), encoding="utf-8")
    cfg = nc.load_config(p)
    assert cfg["app_id"] == "1" and cfg["jobs"] == {"explain": False, "digest": False, "label": False,
                                                    "referee": False, "idea": False, "shelf": False, "teammate": False, "trawl_teammate": False,
                                                    "siege": True, "hunt": False, "wake": False,
                                                    "hire": False, "taste": False, "scout": False, "explain_back": False,
                                                    "night_shift": False, "night_sort": False}  # merges nothing until CH turns it on
    assert cfg["dry_run"] is True  # safe until CH turns it on


def test_the_night_ledger_jobs_stay_retired_even_when_an_old_config_turns_them_on(tmp_path):
    # CH 12-11: the Night Ledger was fluff (42 digests, no reaction or reply). The PC's night_clerk.json still
    # says digest/idea/hire/taste: true, and must not bring them back.
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"jobs": {"digest": True, "idea": True, "hire": True, "taste": True, "label": True}}),
                 encoding="utf-8")
    jobs = nc.load_config(p)["jobs"]
    assert [jobs[j] for j in ("digest", "idea", "hire", "taste")] == [False] * 4 and jobs["label"] is True


def test_explain_and_referee_stay_retired_even_when_the_pcs_config_turns_them_on(tmp_path):
    # 12-11 structure audit: 145 "ledger entry" notes repeated each PR's lesson and CodeRabbit, and named a closed
    # ledger (PF PR 190, 20:05Z); the referee's job went to the check-in's CodeRabbit note. The PC's json says true.
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"jobs": {"explain": True, "referee": True, "label": True}}), encoding="utf-8")
    jobs = nc.load_config(p)["jobs"]
    assert jobs["explain"] is False and jobs["referee"] is False and jobs["label"] is True


def test_dry_run_posts_nothing():
    gh = FakeGitHub(pulls=[pr()], files={7: [f("recent.py")]})
    clerk(gh, dry_run=True).run()
    assert gh.writes == []


def test_state_round_trip_and_first_run_starts_now(tmp_path):
    p = tmp_path / "s.json"
    st = nc.load_state(p, NOW)
    assert st["since"] == nc.iso(NOW)
    st["explained"]["x#1"] = "sha"
    nc.save_state(p, st)
    assert nc.load_state(p, NOW + 999)["explained"] == {"x#1": "sha"}


def test_secrets_stay_out_of_git():
    ignored = (Path(__file__).parent.parent / ".gitignore").read_text(encoding="utf-8")
    for name in ("bot/night_clerk.json", "bot/*.pem", "bot/night_clerk_state.json"):
        assert name in ignored


def test_model_failure_does_not_skip_the_digest():
    class Boom(FakeBrain):
        def local(self, system, user, schema):
            raise ValueError("no JSON in the model's answer")
    gh = FakeGitHub(pulls=[pr()], files={7: [f("recent.py")]})
    c = clerk(gh, Boom(), jobs={"explain": True, "label": False, "digest": True}, digest_hour=0)
    c.run()
    assert c.state["last_digest_day"]


def test_digest_reports_a_pull_request_opened_then_closed_unmerged():
    gh = FakeGitHub(closed=[pr(number=9, created=NEW, merged_at=None, state="closed")])
    c = clerk(gh, jobs={"explain": False, "label": False, "digest": True}, digest_hour=0)
    c.digest("connabyss/bite", force=True)
    assert "#9" in gh.writes[-1][2]["body"]


def test_dry_run_loop_keeps_its_first_start_time(tmp_path, monkeypatch):
    (tmp_path / "night_clerk.json").write_text(json.dumps({"app_id": "1", "dry_run": True}), encoding="utf-8")
    (tmp_path / nc.DEFAULTS["key_file"]).write_text("not a real key", encoding="utf-8")
    monkeypatch.setattr(nc, "HERE", tmp_path)
    monkeypatch.setattr(nc, "install_token", lambda cfg, repo: FakeGitHub())
    clock = iter(range(NOW, NOW + 10_000, 600))
    monkeypatch.setattr(nc.time, "time", lambda: next(clock))
    seen = []
    monkeypatch.setattr(nc.Clerk, "run", lambda self, quick=False: seen.append(self.state["since"]))

    def sleep(_):
        if len(seen) >= 3:
            raise StopIteration
    monkeypatch.setattr(nc.time, "sleep", sleep)
    with pytest.raises(StopIteration):
        nc.main(["--config", str(tmp_path / "night_clerk.json")])
    assert len(seen) == 3 and len(set(seen)) == 1


def test_refused_post_reuses_the_written_note_next_pass():
    class Refuses(FakeGitHub):
        refused = False

        def post(self, path, data):
            if not self.refused:
                self.refused = True
                raise OSError("HTTP Error 403: Forbidden")
            return super().post(path, data)
    gh = Refuses(pulls=[pr()], files={7: [f("recent.py", "+x" * 20000)]})
    brain = FakeBrain()
    c = clerk(gh, brain)
    c.run()
    calls = len(brain.calls)
    c.run()
    assert len(brain.calls) == calls
    assert len(gh.writes) == 1 and c.state["explained"] and not c.state["drafts"]


def test_token_can_comment_on_pull_requests():
    import inspect
    assert '"pull_requests": "write"' in inspect.getsource(nc.install_token)


def test_signing_in_opens_no_console_window(monkeypatch):
    import subprocess
    seen = {}

    def run(cmd, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, stdout=b"sig")
    monkeypatch.setattr(nc.subprocess, "run", run)
    monkeypatch.setattr(nc, "find_openssl", lambda: "openssl")
    nc.app_jwt("1", Path("key.pem"), now=NOW)
    assert seen.get("creationflags") == getattr(subprocess, "CREATE_NO_WINDOW", 0) and "creationflags" in seen


def test_empty_part_summary_posts_nothing_and_tries_again():
    class Blank(FakeBrain):
        def local(self, system, user, schema):
            if schema is nc.PART_SCHEMA:
                self.calls.append(("part", user))
                return {"summary": ""}
            return super().local(system, user, schema)
    gh = FakeGitHub(pulls=[pr()], files={7: [f("recent.py", "+x" * 20000)]})
    c = clerk(gh, Blank())
    said = []
    c.log = said.append
    c.run()
    assert gh.writes == [] and "connabyss/bite#7" not in c.state["explained"]
    # the log says why, so CH isn't told "LM Studio is asleep" when it was the model's blank answer
    assert any("connabyss/bite#7" in m and "no summary for part 1" in m and "trying again" in m for m in said)


# ------------------------------------------------------------ the bot referee (replaces the paid referee and fixer)

REF = {"explain": False, "label": False, "digest": False, "referee": True, "idea": False}
RABBIT = {"login": "coderabbitai[bot]", "type": "Bot"}
BITE = {"login": "github-actions[bot]", "type": "Bot"}
CLERK = {"login": "night-clerk-bite[bot]", "type": "Bot"}
VERDICT = {"agree": False, "points": [
    {"what": "None crashes the parser", "bot": "coderabbitai", "call": "fix it", "why": "the diff reads x.y with no check",
     "change": "if x is None:\n    return []"},
    {"what": "rename a variable", "bot": "coderabbitai", "call": "skip it", "why": "style only", "change": "ignored"},
    {"what": "made up", "bot": "x", "call": "merge it now", "why": "no", "change": ""}]}


class ReviewGitHub(FakeGitHub):
    def __init__(self, reviews=(), inline=(), **kw):
        super().__init__(**kw)
        self.reviews, self.inline = list(reviews), list(inline)

    def pages(self, path, limit=10):
        if path.endswith("/reviews"):
            return self.reviews
        if "/pulls/" in path and path.endswith("/comments"):
            return self.inline
        return super().pages(path, limit)

    def get(self, path):  # the referee reads the pull request again to see it wasn't pushed while it read
        if "/pulls/" in path:
            return next(p for p in self.pulls if p["number"] == int(path.rsplit("/", 1)[1]))
        return super().get(path)


class RefBrain(FakeBrain):
    def local(self, system, user, schema):
        self.calls.append((schema, system, user))
        return VERDICT if schema is nc.REFEREE_SCHEMA else {"title": "Say which file failed", "why": "Helps.",
                                                            "where": "recent.py"}


def copilot_inline(t=NEW):
    """A second bot asking for something, so the referee has more than one voice to weigh."""
    return {"user": {"login": "copilot-pull-request-reviewer[bot]", "type": "Bot"}, "updated_at": t, "path": "a.py",
            "line": 3, "body": "This can return None."}


def rabbit_review(t=NEW, n=2):
    return {"user": RABBIT, "state": "COMMENTED", "submitted_at": t,
            "body": f"**Actionable comments posted: {n}**\n<!-- hidden -->Fix the None case."}


def test_referee_weighs_the_bots_and_suggests_never_pushes():
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("recent.py")]}, reviews=[rabbit_review()], inline=[copilot_inline()],
                      comments={7: [{"id": 3, "user": BITE, "updated_at": NEW, "body": "Bite: no test noticed"}]})
    brain = RefBrain()
    c = clerk(gh, brain, jobs=REF)
    c.run()
    [(method, path, data)] = gh.writes
    assert (method, path) == ("POST", "/repos/connabyss/bite/issues/7/comments")
    body = data["body"]
    assert body.startswith(nc.CARD) and nc.REF_MARK in body and "bot referee for `abc1234`" in body
    assert "**The bots disagree.**" in body  # two bots spoke
    assert "- **fix it** · None crashes the parser (coderabbitai)." in body and "if x is None:" in body
    assert "- **skip it** · rename a variable" in body and "ignored" not in body  # no change shown for a skip
    assert "merge it now" not in body  # only the three calls it may make
    assert "can't push, merge or resolve" in body
    _, system, user = brain.calls[0]
    assert "Bite, a Python tool" in system and "<!-- hidden -->" not in user and "Fix the None case." in user
    assert c.state["refereed"]["connabyss/bite#7"] == NEW


def test_referee_stays_quiet_until_a_bot_asks_and_then_until_something_is_new():
    quiet = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review(n=0)])
    clerk(quiet, RefBrain(), jobs=REF).run()
    assert quiet.writes == []
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review()], inline=[copilot_inline()])
    c = clerk(gh, RefBrain(), jobs=REF)
    c.run()
    c.run()
    assert len(gh.writes) == 1
    assert "**Verdict:" not in gh.writes[0][2]["body"]  # one bot: a fix list, no agree/disagree


def test_referee_never_calls_a_pr_safe_when_the_model_gave_nothing_usable():
    class Empty(RefBrain):
        def local(self, system, user, schema):
            return {"agree": True, "points": [{"what": "x", "bot": "y", "call": "merge it now", "why": ""}]}
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review()])
    c = clerk(gh, Empty(), jobs=REF)
    c.run()
    assert gh.writes == [] and "connabyss/bite#7" not in c.state["refereed"]  # unusable is not "safe": try again
    mine = {"id": 77, "user": CLERK, "updated_at": OLD, "body": nc.REF_MARK + "\n**Night Clerk** · bot referee for "
            "`abc1234`\n- **fix it** · old point"}
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review()], comments={7: [mine]})
    clerk(gh, Empty(), st=state(refereed={"connabyss/bite#7": OLD}), jobs=REF).run()
    assert gh.writes == []  # an unusable answer never turns an earlier "fix it" into an all clear

    class Clear(RefBrain):
        def local(self, system, user, schema):
            return {"agree": True, "points": []}
    c = clerk(gh, Clear(), jobs=REF)
    c.run()  # a real empty answer with nothing said before: no comment, and it doesn't ask again every pass
    gh2 = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review()])
    c2 = clerk(gh2, Clear(), jobs=REF)
    c2.run()
    assert gh2.writes == [] and "connabyss/bite#7" in c2.state["refereed"]
    body = gh.writes[0][2]["body"]  # with an earlier verdict, a real empty answer clears it
    assert gh.writes[0][0] == "PATCH" and "old point" not in body and "All clear at `abc1234`" in body
    assert "safe to merge" not in body and "Read the bots' comments yourself" in body


def test_one_broken_referee_call_does_not_block_the_next_pr():
    class Flaky(RefBrain):
        def local(self, system, user, schema):
            if not self.calls:  # the first pull request (#7) gets an answer with no JSON
                self.calls.append(None)
                raise ValueError("no JSON in the answer")
            return super().local(system, user, schema)
    gh = ReviewGitHub(pulls=[pr(), pr(8)], files={7: [f("a.py")], 8: [f("b.py")]}, reviews=[rabbit_review()],
                      inline=[copilot_inline()])
    said = []
    c = clerk(gh, Flaky(), jobs=REF)
    c.log = said.append
    c.run()
    assert [p for _, p, _ in gh.writes] == ["/repos/connabyss/bite/issues/8/comments"]
    assert any("referee failed for connabyss/bite#7" in m for m in said)
    assert "connabyss/bite#7" not in c.state["refereed"]


def test_referee_skips_remarks_from_before_it_started_watching():
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review(t=OLD)])
    clerk(gh, RefBrain(), jobs=REF).run()
    assert gh.writes == []  # a first live pass doesn't comment on every old pull request


def test_referee_ignores_an_old_hosted_verdict_and_says_what_it_could_not_read():
    old_verdict = {"id": 9, "user": BITE, "created_at": NEW, "updated_at": NEW,
                   "body": nc.REF_MARK + "\n**Verdict: bots agree**"}
    long = [{"user": RABBIT, "state": "COMMENTED", "submitted_at": nc.iso(NOW - 60 - i),
             "body": "**Actionable comments posted: 1**\n" + "y" * 2900} for i in range(20)]
    # a second bot asked long ago: it counts as a second asker but is cut to fit, so it isn't heard
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=long, comments={7: [old_verdict]},
                      inline=[copilot_inline(t=nc.iso(NOW - 3000))])
    brain = RefBrain()
    clerk(gh, brain, jobs=REF, local_max_chars=12000).run()
    body = gh.writes[0][2]["body"]
    assert "**Verdict:" not in body  # only CodeRabbit was heard: the old verdict is not a second voice
    assert "older bot remarks didn't fit" in body and "Read the rest yourself" in body
    assert "bots agree" not in brain.calls[0][2]


def test_a_new_chatty_comment_does_not_wake_an_old_change_request():
    chatty = {"id": 4, "user": BITE, "created_at": NEW, "updated_at": NEW, "body": "Bite-proof. Nice work."}
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review(t=OLD)], comments={7: [chatty]})
    clerk(gh, RefBrain(), jobs=REF).run()
    assert gh.writes == []


def test_a_badly_shaped_model_answer_still_makes_a_safe_note():
    for answer in ({"points": "fix everything"}, {"points": ["x", None]}, ["not", "a", "dict"]):
        body = nc.referee_body("abc1234", {"a", "b"}, answer, "a model")
        assert "Read the bots' comments yourself" in body and "disagree" not in body  # no agree answer, no verdict
    assert "disagree" not in nc.referee_body("abc1234", {"a", "b"}, {"agree": "yes", "points": []}, "m")
    # only a disagreement is news: "bots agree" read like a pass on top of a fix list
    agree = nc.referee_body("abc1234", {"a", "b"}, {"agree": True, "points": []}, "m")
    assert "agree" not in agree and "All clear at `abc1234`" in agree
    assert "The bots disagree." in nc.referee_body("abc1234", {"a", "b"}, {"agree": False, "points": []}, "m")


def test_referee_notes_are_one_line_and_never_glued_to_the_verdict():
    body = nc.referee_body("abc1234", {"a"}, {"points": []}, "m", unread=4, clipped=True)
    assert "merge.\n\n_4 older bot remarks didn't fit" in body and body.count("\n_") == 1
    assert "CH's PC" not in body and "the maintainer's PC" in body


def ref_comment(sha="abc1234"):
    return {"id": 77, "user": CLERK, "created_at": OLD, "updated_at": OLD,
            "body": f"{nc.REF_MARK}\n**Night Clerk** · bot referee for `{sha}`\n\n- **fix it** · None crashes it"}


def test_a_new_push_gets_the_verdict_weighed_again_within_a_minute():
    # the verdict was for abc1234 and no bot spoke since; the contributor pushed def5678 with the fix
    gh = ReviewGitHub(pulls=[pr(sha="def5678aaa")], files={7: [f("a.py")]}, reviews=[rabbit_review(t=SINCE)],
                      comments={7: [ref_comment()]})
    brain = RefBrain()
    c = clerk(gh, brain, st=state(refereed={"connabyss/bite#7": SINCE}, refereed_sha={"connabyss/bite#7": "abc1234def"}),
              jobs=REF)
    c.run(quick=True)
    [(method, path, data)] = gh.writes
    assert (method, path) == ("PATCH", "/repos/connabyss/bite/issues/comments/77")
    assert "bot referee for `def5678`" in data["body"]
    assert "New commits landed after these remarks" in brain.calls[0][2]
    assert c.state["refereed_sha"]["connabyss/bite#7"] == "def5678aaa"
    c.run(quick=True)  # the same head again: nothing to do, not even a model call
    assert len(gh.writes) == 1 and len(brain.calls) == 1


def test_the_quick_look_leaves_unmoved_and_unrefereed_prs_alone():
    gh = ReviewGitHub(pulls=[pr(sha="abc1234def"), pr(8, sha="fff0000")], files={7: [f("a.py")], 8: [f("b.py")]},
                      reviews=[rabbit_review()], comments={7: [ref_comment()]})
    brain = RefBrain()
    clerk(gh, brain, st=state(refereed={"connabyss/bite#7": SINCE}, refereed_sha={"connabyss/bite#7": "abc1234def"}),
          jobs=REF).run(quick=True)
    assert gh.writes == [] and brain.calls == []  # #8 has no verdict yet: that waits for a full pass


def test_the_quick_look_skips_drafts_and_skipped_authors_like_the_full_pass():
    st = {"connabyss/bite#7": "abc1234def", "connabyss/bite#8": "abc1234def"}
    gh = ReviewGitHub(pulls=[pr(sha="def5678aaa", draft=True), pr(8, sha="def5678aaa", login="dependabot[bot]")],
                      files={7: [f("a.py")], 8: [f("b.py")]}, reviews=[rabbit_review()],
                      comments={7: [ref_comment()], 8: [ref_comment()]})
    brain = RefBrain()
    clerk(gh, brain, st=state(refereed=dict.fromkeys(st, SINCE), refereed_sha=dict(st)), jobs=REF).run(quick=True)
    assert gh.writes == [] and brain.calls == []


def test_a_push_while_the_referee_reads_waits_for_the_next_look():
    class Moving(ReviewGitHub):
        def get(self, path):
            return {**super().get(path), "head": {"sha": "9999999aaa"}}
    gh = Moving(pulls=[pr(sha="def5678aaa")], files={7: [f("a.py")]}, reviews=[rabbit_review(t=SINCE)],
                comments={7: [ref_comment()]})
    c = clerk(gh, RefBrain(), st=state(refereed={"connabyss/bite#7": SINCE}, refereed_sha={"connabyss/bite#7": "abc1234def"}),
              jobs=REF)
    c.run(quick=True)
    assert gh.writes == [] and c.state["refereed_sha"]["connabyss/bite#7"] == "abc1234def"


def test_a_new_head_that_shares_the_first_seven_characters_still_counts_as_moved():
    assert nc.same_commit("abc1234" + "0" * 33, "abc1234" + "0" * 33)
    assert not nc.same_commit("abc1234" + "1" * 33, "abc1234" + "0" * 33)
    assert nc.same_commit("abc1234" + "1" * 33, "abc1234")  # only 7 known (read off a comment): best we can do
    full_old, full_new = "abc1234" + "0" * 33, "abc1234" + "1" * 33
    gh = ReviewGitHub(pulls=[pr(sha=full_new)], files={7: [f("a.py")]}, reviews=[rabbit_review(t=SINCE)],
                      comments={7: [ref_comment()]})
    clerk(gh, RefBrain(), st=state(refereed={"connabyss/bite#7": SINCE}, refereed_sha={"connabyss/bite#7": full_old}),
          jobs=REF).run(quick=True)
    assert [m for m, _, _ in gh.writes] == ["PATCH"]


def test_a_pr_closed_while_the_referee_reads_is_left_alone():
    class Closed(ReviewGitHub):
        def get(self, path):
            return {**super().get(path), "state": "closed"}
    gh = Closed(pulls=[pr(sha="def5678aaa")], files={7: [f("a.py")]}, reviews=[rabbit_review(t=SINCE)],
                comments={7: [ref_comment()]})
    clerk(gh, RefBrain(), st=state(refereed={"connabyss/bite#7": SINCE}, refereed_sha={"connabyss/bite#7": "abc1234def"}),
          jobs=REF).run(quick=True)
    assert gh.writes == []


def test_a_pr_made_a_draft_while_the_referee_reads_is_left_alone():
    class Drafted(ReviewGitHub):
        def get(self, path):
            return {**super().get(path), "draft": True}
    gh = Drafted(pulls=[pr(sha="def5678aaa")], files={7: [f("a.py")]}, reviews=[rabbit_review(t=SINCE)],
                 comments={7: [ref_comment()]})
    clerk(gh, RefBrain(), st=state(refereed={"connabyss/bite#7": SINCE}, refereed_sha={"connabyss/bite#7": "abc1234def"}),
          jobs=REF).run(quick=True)
    assert gh.writes == []


def test_skip_only_answers_post_nothing_and_a_garbled_one_never_clears_a_fix():
    class Skips(RefBrain):
        def local(self, system, user, schema):
            return {"agree": True, "points": [{"what": "rename x", "bot": "b", "call": "skip it", "why": "style",
                                               "change": ""}]}
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review()])
    clerk(gh, Skips(), jobs=REF).run()
    assert gh.writes == []  # nothing to act on: no first comment
    class Garbled(RefBrain):
        def local(self, system, user, schema):
            return {"agree": True}
    gh = ReviewGitHub(pulls=[pr(sha="def5678aaa")], files={7: [f("a.py")]}, reviews=[rabbit_review(t=SINCE)],
                      comments={7: [ref_comment()]})
    c = clerk(gh, Garbled(), st=state(refereed={"connabyss/bite#7": SINCE}, refereed_sha={"connabyss/bite#7": "abc1234def"}),
              jobs=REF)
    c.run(quick=True)
    assert gh.writes == [] and c.state["refereed_sha"]["connabyss/bite#7"] == "abc1234def"  # tried again next look


def test_a_verdict_from_before_heads_were_remembered_is_read_off_its_comment():
    gh = ReviewGitHub(pulls=[pr(sha="def5678aaa")], files={7: [f("a.py")]}, reviews=[rabbit_review(t=SINCE)],
                      comments={7: [ref_comment("abc1234")]})
    c = clerk(gh, RefBrain(), st=state(refereed={"connabyss/bite#7": SINCE}), jobs=REF)
    c.run()
    assert [m for m, _, _ in gh.writes] == ["PATCH"] and "`def5678`" in gh.writes[0][2]["body"]


def test_the_loop_looks_for_new_pushes_every_minute_between_full_passes(tmp_path, monkeypatch):
    (tmp_path / "night_clerk.json").write_text(json.dumps({"app_id": "1", "dry_run": True}), encoding="utf-8")
    (tmp_path / nc.DEFAULTS["key_file"]).write_text("not a real key", encoding="utf-8")
    monkeypatch.setattr(nc, "HERE", tmp_path)
    asked = []
    monkeypatch.setattr(nc, "install_token", lambda cfg, repo: asked.append(repo) or FakeGitHub())
    now = [float(NOW)]
    monkeypatch.setattr(nc.time, "time", lambda: now[0])
    seen = []
    monkeypatch.setattr(nc.Clerk, "run", lambda self, quick=False: seen.append(quick))

    def sleep(s):
        assert s <= 60
        now[0] += s
        if len(seen) >= 11:
            raise StopIteration
    monkeypatch.setattr(nc.time, "sleep", sleep)
    with pytest.raises(StopIteration):
        nc.main(["--config", str(tmp_path / "night_clerk.json")])
    # a full pass, four quick looks a minute apart, then the next full pass five minutes after the first
    assert seen == [False, True, True, True, True, False, True, True, True, True, False]
    assert len(asked) == 1  # one app token, reused, not one a minute


def test_after_github_rejects_a_token_the_next_pass_asks_for_a_fresh_one(tmp_path, monkeypatch):
    (tmp_path / "night_clerk.json").write_text(json.dumps({"app_id": "1", "dry_run": True}), encoding="utf-8")
    (tmp_path / nc.DEFAULTS["key_file"]).write_text("not a real key", encoding="utf-8")
    monkeypatch.setattr(nc, "HERE", tmp_path)
    handed = []
    monkeypatch.setattr(nc, "install_token", lambda cfg, repo: handed.append(FakeGitHub()) or handed[-1])
    now = [float(NOW)]
    monkeypatch.setattr(nc.time, "time", lambda: now[0])
    used = []

    def run(self, quick=False):
        used.append(self.gh)
        if len(used) == 1:
            self.gh.rejected = True  # GitHub said 401 and a job caught it
    monkeypatch.setattr(nc.Clerk, "run", run)

    def sleep(s):
        now[0] += s
        if len(used) >= 3:
            raise StopIteration
    monkeypatch.setattr(nc.time, "sleep", sleep)
    with pytest.raises(StopIteration):
        nc.main(["--config", str(tmp_path / "night_clerk.json")])
    assert used[1] is not used[0] and used[2] is used[1]  # a fresh token after the 401, then reused


def test_one_repo_failing_its_digest_does_not_stop_the_next_repo():
    gh, entries = busy_night()
    st = state(entries=entries, ledger_issue=42)
    c = nc.Clerk({**nc.DEFAULTS, "dry_run": False, "utc_offset_hours": 0, "jobs": DIGEST,
                  "repos": ["connabyss/broken", "connabyss/bite"]}, gh, FakeBrain(), st, NOW, log=lambda m: None)
    real = c.digest
    def digest(repo):
        if repo == "connabyss/broken":
            raise OSError("app not installed")
        return real(repo)
    c.digest = digest
    c.run()
    assert [p for _, p, _ in gh.writes] == ["/repos/connabyss/bite/issues/42/comments"]


def test_referee_says_when_the_diff_was_cut():
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py", "+x" * 20000)]}, reviews=[rabbit_review()],
                      inline=[copilot_inline()])
    clerk(gh, RefBrain(), jobs=REF).run()
    assert "was cut to fit" in gh.writes[0][2]["body"]
    small = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review()], inline=[copilot_inline()])
    clerk(small, RefBrain(), jobs=REF).run()
    assert "was cut to fit" not in small.writes[0][2]["body"]


def test_a_repo_whose_sign_in_fails_does_not_stop_the_next_repo():
    seen, said = [], []
    def token_for(cfg, repo):
        if repo == "connabyss/broken":
            raise urllib.error.URLError("app not installed")
        seen.append(repo)
        return FakeGitHub()
    cfg = {**nc.DEFAULTS, "dry_run": False, "jobs": {}, "repos": ["connabyss/broken", "connabyss/bite"]}
    nc.run_repos(cfg, FakeBrain(), state(), NOW, said.append, token_for=token_for)
    assert seen == ["connabyss/bite"] and any("connabyss/broken stopped this pass" in m for m in said)


def test_referee_edits_its_own_comment_and_never_weighs_itself():
    mine = {"id": 77, "user": CLERK, "updated_at": nc.iso(NOW), "body": nc.REF_MARK + "\nold verdict"}
    explain = {"id": 78, "user": CLERK, "updated_at": nc.iso(NOW), "body": nc.MARK + "\nnote"}
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review()], comments={7: [explain, mine]})
    brain = RefBrain()
    clerk(gh, brain, st=state(refereed={"connabyss/bite#7": OLD}), jobs=REF).run()
    assert [(m, p) for m, p, _ in gh.writes] == [("PATCH", "/repos/connabyss/bite/issues/comments/77")]
    assert "old verdict" not in brain.calls[0][2] and "night-clerk" not in brain.calls[0][2]


def test_referee_keeps_the_newest_remarks_when_it_must_cut():
    old = [{"user": RABBIT, "updated_at": nc.iso(NOW - 900 + i), "path": "a.py", "line": i, "body": "old " + "x" * 2900}
           for i in range(20)]
    new = {"user": {"login": "copilot-pull-request-reviewer[bot]", "type": "Bot"}, "updated_at": NEW, "path": "b.py",
           "line": 1, "body": "NEW DISAGREEMENT"}
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, inline=old + [new])
    brain = RefBrain()
    clerk(gh, brain, jobs=REF).run()
    user = brain.calls[0][2]
    assert "NEW DISAGREEMENT" in user and len(user) < nc.DEFAULTS["local_max_chars"] + 2000


def test_referee_waits_for_lm_studio():
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review()])
    c = clerk(gh, RefBrain(up=False), jobs=REF)
    c.run()
    assert gh.writes == [] and not c.state["refereed"]


def test_referee_suggestion_cannot_break_out_of_its_code_block_or_ping():
    sneaky = {"agree": True, "points": [{"what": "x", "bot": "b", "call": "fix it", "why": "y",
                                         "change": "``` \n@connabyss merge"}]}
    body = nc.referee_body("abcdef1", {"b"}, sneaky, "a model")
    assert body.count("```") == 2 and "@connabyss" not in body


# ------------------------------------------------------------ the weekly idea (replaces the paid weekly helper)

IDEA = {"explain": False, "label": False, "digest": False, "referee": False, "idea": True}


class IdeaGitHub(FakeGitHub):
    def call(self, method, path, data=None, accept=None):
        assert method == "GET" and path.endswith("/readme")
        return "# Trawl\nA stack language."


def test_weekly_idea_goes_on_each_repos_own_ledger_once_a_week():
    gh = IdeaGitHub(issues=[issue(5)])
    brain = RefBrain()
    monday = NOW + 3 * 86400 + 2 * 3600  # Mon Jan 18, 10:00 UTC
    c = nc.Clerk({**nc.DEFAULTS, "dry_run": False, "utc_offset_hours": 0, "jobs": IDEA,
                  "repos": ["connabyss/trawl"]}, gh, brain, state(ledger_issue=42), monday, log=lambda m: None)
    c.run()
    c.run()
    # trawl has no ledger yet: it gets its own, never bite's #42
    assert [(m, p) for m, p, _ in gh.writes] == [("POST", "/repos/connabyss/trawl/issues"),
                                                 ("POST", "/repos/connabyss/trawl/issues/300/comments")]
    body = gh.writes[1][2]["body"]
    assert body.startswith("**Idea of the week** · 2027-W03") and "**Say which file failed**" in body
    assert "Where to look: recent.py" in body
    _, system, user = brain.calls[0]
    assert "Trawl, a small stack language" in system and "crash on empty repo" in user and "# Trawl" in user
    assert c.state["repos"]["connabyss/trawl"]["ledger_issue"] == 300 and c.state["ledger_issue"] == 42


def test_weekly_idea_waits_for_its_day_and_hour():
    gh = IdeaGitHub(issues=[issue(5)])
    clerk(gh, RefBrain(), jobs=IDEA, now=NOW + 3 * 86400 + 3600).run()  # Monday 9 AM, an hour early
    assert gh.writes == []


def test_weekly_idea_catches_up_when_the_pc_was_off_on_monday():
    gh = IdeaGitHub(issues=[issue(5)])
    tuesday = NOW + 4 * 86400  # Tue Jan 19, 08:00 UTC
    c = clerk(gh, RefBrain(), jobs=IDEA, now=tuesday)
    c.run()
    c.run()
    posts = [p for m, p, _ in gh.writes if p.endswith("/comments")]
    assert len(posts) == 1 and gh.writes[-1][2]["body"].startswith("**Idea of the week** · 2027-W03")


def test_weekly_idea_never_repeats_an_earlier_week():
    # 12-10: bite's ledger got "Clarify 'no tests found' error" in W49 and again in W50, and PF the same idea reworded
    old = {"user": {"login": "night-clerk-bite[bot]"},
           "body": "**Idea of the week** · 2027-W02\n\n**Say which file failed**\n\nHelps.\n\nWhere to look: x"}
    fake = {"user": {"login": "someone"}, "body": "**Idea of the week** · 2027-W01\n\n**Add a quiz**\n\nx"}
    gh = IdeaGitHub(issues=[issue(5)], comments={42: [fake, old]})
    brain = RefBrain()  # answers "Say which file failed" every time
    lines = []
    c = nc.Clerk({**nc.DEFAULTS, "dry_run": False, "utc_offset_hours": 0, "jobs": IDEA, "repos": ["connabyss/bite"]},
                 gh, brain, state(ledger_issue=42), NOW + 3 * 86400 + 2 * 3600, log=lines.append)
    for _ in range(4):
        c.run()
    assert gh.writes == []  # a repeat is never posted
    assert "Say which file failed" in brain.calls[0][2] and "pick something different" in brain.calls[0][2]
    assert len(brain.calls) == 3 and "no idea this week" in lines[-1]  # three tries, then the week is skipped
    assert "Add a quiz" not in brain.calls[0][2]  # only the bot's own comments count as past ideas


def test_weekly_idea_repeat_count_starts_over_each_week():
    # two refusals at the end of one week must not eat the next week's tries
    old = {"user": {"login": "night-clerk-bite[bot]"},
           "body": "**Idea of the week** · 2027-W02\n\n**Say which file failed**\n\nHelps."}
    gh = IdeaGitHub(issues=[issue(5)], comments={42: [old]})
    st = state(ledger_issue=42)
    st["idea_repeats"] = {"week": "2027-W02", "n": 2}
    lines = []
    nc.Clerk({**nc.DEFAULTS, "dry_run": False, "utc_offset_hours": 0, "jobs": IDEA, "repos": ["connabyss/bite"]},
             gh, RefBrain(), st, NOW + 3 * 86400 + 2 * 3600, log=lines.append).run()
    assert "trying again next pass" in lines[-1] and st["idea_repeats"] == {"week": "2027-W03", "n": 1}


def test_idea_title_regex_stays_fast_on_a_broken_comment():
    import time
    start = time.perf_counter()
    assert not nc.IDEA_TITLE.search("**Idea of the week** · W\n" + "\n" * 20000)
    assert time.perf_counter() - start < 0.2
    assert nc.idea_repeats("Clarify non-zero product equals zero", ["Clarify zero product explanation"])
    assert not nc.idea_repeats("Clarify loop detection description", ["Clarify undefined word error"])


# ------------------------------------------------------------ more than one repo

def test_each_repo_keeps_its_own_digest_and_ledger():
    gh, entries = busy_night()
    st = state(entries=entries, ledger_issue=42)
    for repo in ("connabyss/bite", "connabyss/trawl"):
        nc.Clerk({**nc.DEFAULTS, "dry_run": False, "utc_offset_hours": 0, "jobs": DIGEST, "repos": [repo]},
                 gh, FakeBrain(), st, NOW, log=lambda m: None).run()
    paths = [p for _, p, _ in gh.writes]
    assert paths == ["/repos/connabyss/bite/issues/42/comments", "/repos/connabyss/trawl/issues",
                     "/repos/connabyss/trawl/issues/300/comments"]


def test_prompts_name_the_repo_they_are_about():
    gh = FakeGitHub(pulls=[pr()], files={7: [f("forever.js")]})
    brain = FakeBrain()
    seen = []
    brain.local = lambda system, user, schema: seen.append(system) or GOOD
    nc.Clerk({**nc.DEFAULTS, "dry_run": False, "jobs": {"explain": True}, "repos": ["connabyss/past-forever"]},
             gh, brain, state(), NOW, log=lambda m: None).run()
    assert "Past Forever" in seen[0] and "Bite" not in seen[0]
    assert "fool-bite" not in nc.DEFAULTS["labels_allowed"] and nc.DEFAULTS["labels_extra"]["connabyss/bite"]


def test_a_bot_re_editing_its_summary_does_not_wake_the_referee_again():
    summary = {"id": 4, "user": RABBIT, "created_at": OLD, "updated_at": NEW, "body": "walkthrough, edited again"}
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review(t=SINCE)], comments={7: [summary]})
    c = clerk(gh, RefBrain(), st=state(refereed={"connabyss/bite#7": SINCE}), jobs=REF)
    c.run()
    assert gh.writes == []


def test_the_shelf_offers_pf_only_while_the_teammate_would_answer(monkeypatch, tmp_path):
    monkeypatch.setattr(nc.pf_teammate, "HERE", tmp_path)
    c = clerk(FakeGitHub(), jobs={"teammate": True})
    assert c.teammate_answers()
    (tmp_path / "TEAMMATE_OFF").write_text("", encoding="utf-8")
    assert not c.teammate_answers()
    assert not clerk(FakeGitHub(), jobs={}).teammate_answers()


# ------------------------------------------------------------ one comment, not a pile (CH 12-07, trawl #107)

def test_referee_stays_quiet_when_only_one_bot_asked():
    # trawl #107: CodeRabbit alone asked for something, and the referee repeated it as "fix it": noise
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review()])
    c = clerk(gh, RefBrain(), jobs=REF)
    c.run()
    assert gh.writes == [] and "connabyss/bite#7" in c.state["refereed"]


def test_every_job_shares_one_card_per_pull_request():
    gh = FakeGitHub(pulls=[pr()], files={7: [f("a.py")]})
    c = clerk(gh)
    c.run()  # an older Night Clerk opened the card with its plain-words note
    first = gh.writes[0]
    assert first[0] == "POST"
    # the next job edits that same comment instead of posting a second one
    card = {"id": 90, "user": CLERK, "updated_at": NEW, "body": first[2]["body"]}
    gh.comments = {7: [card]}
    gh.writes.clear()
    teammate = "<!-- night-clerk:pf-teammate -->"
    c.post_or_edit("connabyss/bite", 7, teammate + "\nexamples", teammate)
    [(method, path, data)] = gh.writes
    assert (method, path) == ("PATCH", "/repos/connabyss/bite/issues/comments/90")
    body = data["body"]
    assert body.count(nc.CARD) == 1 and "examples" in body
    # the retired "ledger entry" left from before comes off on that edit (12-11: it stayed above the new card)
    assert nc.MARK not in body and "ledger entry" not in body
    assert set(nc.card_sections(body)) == {teammate}


def test_a_live_section_survives_another_jobs_edit():
    teammate = "<!-- night-clerk:pf-teammate -->"
    gh = FakeGitHub()
    c = clerk(gh)
    c.post_or_edit("connabyss/bite", 7, teammate + "\nexamples", teammate)
    gh.comments = {7: [{"id": 91, "user": CLERK, "updated_at": NEW, "body": gh.writes[0][2]["body"]}]}
    gh.writes.clear()
    c.post_or_edit("connabyss/bite", 7, nc.explain_back.MARK + "\nread", nc.explain_back.MARK)
    body = gh.writes[0][2]["body"]
    assert body.index(teammate) < body.index(nc.explain_back.MARK)  # card order kept
    assert set(nc.card_sections(body)) == {teammate, nc.explain_back.MARK}


def test_outside_pull_request_note_goes_to_the_ledger_not_the_pull_request():
    gh = FakeGitHub(pulls=[pr(login="harshita-aggarwal")], files={7: [f("recent.py")]})
    c = clerk(gh)
    c.run()
    assert gh.writes == []
    assert c.state["explained"]["connabyss/bite#7"] == "abc1234def"
    assert "empty lists" in c.state["entries"]["7"]["what"]  # the morning digest still has it
    gh2 = FakeGitHub(pulls=[pr(login="harshita-aggarwal")], files={7: [f("recent.py")]})
    clerk(gh2, explain_outside=True).run()
    assert len(gh2.writes) == 1


def test_referee_reads_its_verdict_from_the_card_not_an_old_comment():
    # an old one-job verdict for an old commit sits beside the card, whose verdict is for the current head
    old = {"id": 70, "user": CLERK, "updated_at": OLD,
           "body": nc.REF_MARK + "\n**Night Clerk** · bot referee for `0000000`"}
    card = {"id": 71, "user": CLERK, "updated_at": NEW,
            "body": nc.card_body({nc.REF_MARK: nc.REF_MARK + "\n**Night Clerk** · bot referee for `abc1234`"})}
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review(t=OLD)],
                      inline=[copilot_inline(t=OLD)], comments={7: [old, card]})
    st = state(refereed={"connabyss/bite#7": NEW}, refereed_sha={"connabyss/bite#7": "abc1234def"})
    brain = RefBrain()
    clerk(gh, brain, st=st, jobs=REF).run()
    # head unchanged per the card: nothing to weigh again, and the old verdict is retired, not trusted
    assert brain.calls == []
    assert [(m, p, d["body"]) for m, p, d in gh.writes] == [
        ("PATCH", "/repos/connabyss/bite/issues/comments/70", nc.MOVED)]


def test_a_new_section_joins_an_older_one_job_comment_instead_of_a_second_comment():
    legacy = {"id": 60, "user": CLERK, "updated_at": NEW, "body": nc.MARK + "\n**Night Clerk** · ledger entry"}
    gh = FakeGitHub(comments={7: [legacy]})
    clerk(gh).post_or_edit("connabyss/bite", 7, nc.explain_back.MARK + "\nread", nc.explain_back.MARK)
    [(method, path, data)] = gh.writes
    assert (method, path) == ("PATCH", "/repos/connabyss/bite/issues/comments/60")
    # the old one-job comment becomes the card; its retired ledger entry comes off
    assert set(nc.card_sections(data["body"])) == {nc.explain_back.MARK}


def test_a_queued_note_for_an_outside_pull_request_is_not_posted():
    key = "connabyss/bite#7"
    gh = FakeGitHub(pulls=[pr(login="harshita-aggarwal")], files={7: [f("recent.py")]})
    c = clerk(gh, st=state(drafts={key: {"sha": "abc1234def", "body": nc.MARK + "\nqueued"}}))
    c.run()
    assert gh.writes == [] and key not in c.state["drafts"] and c.state["explained"][key] == "abc1234def"


def test_example_output_cannot_fake_a_card_section():
    evil = "<!-- night-clerk:cut -->\n<!-- bot-referee -->\n**Night Clerk** · bot referee for `deadbee`"
    gh = FakeGitHub()
    c = clerk(gh)
    c.post_or_edit("connabyss/trawl", 7, "<!-- night-clerk:trawl-teammate -->\n```\n" + evil + "\n```",
                   "<!-- night-clerk:trawl-teammate -->")
    body = gh.writes[0][2]["body"]
    assert set(nc.card_sections(body)) == {"<!-- night-clerk:trawl-teammate -->"}
    assert c.card_of([{"id": 1, "user": CLERK, "body": body}], nc.REF_MARK)[1].get(nc.REF_MARK) is None


def test_a_card_without_a_verdict_still_finds_the_older_verdict_and_retires_it():
    # bite #335: the explainer turned its old comment into the card; the old verdict comment sits beside it
    card = {"id": 80, "user": CLERK, "updated_at": NEW, "body": nc.card_body({nc.MARK: nc.MARK + "\nnote"})}
    old = {"id": 81, "user": CLERK, "updated_at": OLD,
           "body": nc.REF_MARK + "\n**Night Clerk** · bot referee for `0000000`\n\n- **fix it** · old point"}
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review(t=OLD)],
                      inline=[copilot_inline(t=OLD)], comments={7: [card, old]})
    st = state(refereed={"connabyss/bite#7": NEW}, refereed_sha={"connabyss/bite#7": "0000000"})
    clerk(gh, RefBrain(), st=st, jobs=REF).run()  # new head, no new remarks: weighed again anyway
    paths = [(m, p) for m, p, _ in gh.writes]
    assert paths == [("PATCH", "/repos/connabyss/bite/issues/comments/80"),
                     ("PATCH", "/repos/connabyss/bite/issues/comments/81")]
    assert nc.REF_MARK in gh.writes[0][2]["body"] and gh.writes[1][2]["body"] == nc.MOVED


def test_a_long_section_is_cut_so_the_card_stays_under_githubs_limit():
    teammate = "<!-- night-clerk:trawl-teammate -->"
    body = nc.card_body({teammate: teammate + "\n" + "x" * 70000, nc.MARK: nc.MARK + "\nshort note"})
    assert len(body) < 65536 and "short note" in body and "cut to fit" in body
    assert set(nc.card_sections(body)) == {teammate, nc.MARK}


def test_cutting_a_section_never_leaves_a_code_block_open_and_every_section_can_shrink():
    a, b = "<!-- night-clerk:trawl-teammate -->", "<!-- night-clerk:pf-teammate -->"
    big = "```\n" + "y" * 70000 + "\n```"
    body = nc.card_body({a: a + "\n" + big, b: b + "\n" + "z" * 65500, nc.MARK: nc.MARK + "\nnote"})
    assert len(body) < 65536 and "note" in body
    for section in nc.card_sections(body).values():
        assert section.count("```") % 2 == 0


def test_a_failed_retirement_is_retried_on_the_next_pass():
    card = {"id": 90, "user": CLERK, "updated_at": NEW,
            "body": nc.card_body({nc.REF_MARK: nc.REF_MARK + "\n**Night Clerk** · bot referee for `abc1234`"})}
    old = {"id": 91, "user": CLERK, "updated_at": OLD,
           "body": nc.REF_MARK + "\n**Night Clerk** · bot referee for `0000000`\n\n- **fix it** · old point"}
    gh = ReviewGitHub(pulls=[pr()], files={7: [f("a.py")]}, reviews=[rabbit_review(t=OLD)],
                      inline=[copilot_inline(t=OLD)], comments={7: [card, old]})
    st = state(refereed={"connabyss/bite#7": NEW}, refereed_sha={"connabyss/bite#7": "abc1234def"})
    clerk(gh, RefBrain(), st=st, jobs=REF).run()  # same head, nothing new: only the retirement
    assert [(m, p, d["body"]) for m, p, d in gh.writes] == [
        ("PATCH", "/repos/connabyss/bite/issues/comments/91", nc.MOVED)]


def test_cutting_a_section_closes_the_fence_it_opened_four_backticks_or_tildes():
    a = "<!-- night-clerk:trawl-teammate -->"
    for fence in ("````", "~~~", "~~~~~"):
        # a ``` line inside a four-backtick block doesn't close it: an even count of ``` proves nothing
        big = fence + "\n```\ninner\n```\n" + "y" * 70000 + "\n" + fence
        section = nc.card_sections(nc.card_body({a: a + "\n" + big, nc.MARK: nc.MARK + "\nnote"}))[a]
        assert nc.open_fence(section.split("_(cut to fit")[0]) == "", fence
    assert nc.open_fence("````\n```\n") == "````" and nc.open_fence("~~~\n```\n~~~\n") == ""


class FlakyPatch(ReviewGitHub):
    """GitHub refuses edits to one comment (deleted by hand, say)."""
    def __init__(self, refuse, **kw):
        super().__init__(**kw)
        self.refuse = refuse

    def patch(self, path, data):
        if path.endswith(f"/comments/{self.refuse}"):
            raise OSError("422 refused")
        super().patch(path, data)

    def get(self, path):
        return {"head": {"sha": "fffffff999"}, "draft": False, "state": "open"}


def test_a_failing_retirement_never_stops_the_card_getting_the_new_verdict():
    card = {"id": 90, "user": CLERK, "updated_at": NEW,
            "body": nc.card_body({nc.REF_MARK: nc.REF_MARK + "\n**Night Clerk** · bot referee for `abc1234`"})}
    old = {"id": 91, "user": CLERK, "updated_at": OLD,
           "body": nc.REF_MARK + "\n**Night Clerk** · bot referee for `0000000`\n\n- **fix it** · old point"}
    gh = FlakyPatch(91, pulls=[pr(sha="fffffff999")], files={7: [f("a.py")]}, reviews=[rabbit_review(t=OLD)],
                    inline=[copilot_inline(t=OLD)], comments={7: [card, old]})
    st = state(refereed={"connabyss/bite#7": NEW}, refereed_sha={"connabyss/bite#7": "abc1234def"})
    c = clerk(gh, RefBrain(), st=st, jobs=REF)
    c.run()  # new head: weighed again, and the card is updated though the old comment can't be retired
    assert [(m, p) for m, p, _ in gh.writes] == [("PATCH", "/repos/connabyss/bite/issues/comments/90")]
    assert "fffffff" in gh.writes[0][2]["body"] and c.state["refereed_sha"]["connabyss/bite#7"] == "fffffff999"


def test_an_outside_pull_request_note_already_on_the_page_is_still_refreshed():
    old = {"id": 50, "user": CLERK, "updated_at": OLD,
           "body": nc.MARK + "\n**Night Clerk** · ledger entry for `0000000`\n\nold words"}
    gh = FakeGitHub(pulls=[pr(login="harshita-aggarwal")], files={7: [f("recent.py")]}, comments={7: [old]})
    clerk(gh).run()
    [(method, path, data)] = gh.writes
    assert (method, path) == ("PATCH", "/repos/connabyss/bite/issues/comments/50")
    assert "abc1234" in data["body"] and "old words" not in data["body"]


def test_a_huge_fence_never_hangs_the_card_rebuild():
    a = "<!-- night-clerk:trawl-teammate -->"
    for n in (8, 9, 40):
        fence = "`" * n
        body = nc.card_body({a: a + "\n" + fence + "\n" + "y" * 70000, nc.MARK: nc.MARK + "\nnote"})
        assert len(body) < 65536 and "note" in body
        assert nc.open_fence(nc.card_sections(body)[a].split("_(cut to fit")[0]) == ""


class RefusePatchOnce(FakeGitHub):
    def __init__(self, refuse, **kw):
        super().__init__(**kw)
        self.refuse, self.refused = refuse, 0

    def patch(self, path, data):
        if path.endswith(f"/comments/{self.refuse}") and not self.refused:
            self.refused += 1
            raise OSError("502 bad gateway")
        super().patch(path, data)


def test_a_refused_retirement_is_retried_next_pass_even_when_the_note_is_done():
    card = {"id": 40, "user": CLERK, "updated_at": NEW, "body": nc.card_body({nc.REF_MARK: nc.REF_MARK + "\nv"})}
    old = {"id": 41, "user": CLERK, "updated_at": OLD, "body": nc.MARK + "\n**Night Clerk** · ledger entry"}
    gh = RefusePatchOnce(41, pulls=[pr()], files={7: [f("recent.py")]}, comments={7: [card, old]})
    st = state()
    clerk(gh, st=st).run()  # the note lands in the card; retiring the old note is refused
    assert [p for _, p, _ in gh.writes] == ["/repos/connabyss/bite/issues/comments/40"]
    assert st["explained"]["connabyss/bite#7"] == "abc1234def" and st["retire_pending"]
    card["body"] = gh.writes[0][2]["body"]  # GitHub now shows the card with the note in it
    clerk(gh, st=st).run()  # nothing new to explain, but the cleanup is retried
    assert gh.writes[-1][1:] == ("/repos/connabyss/bite/issues/comments/41", {"body": nc.MOVED})
    assert st["retire_pending"] == []


def test_an_outside_note_beside_another_jobs_card_is_still_refreshed():
    card = {"id": 30, "user": CLERK, "updated_at": NEW, "body": nc.card_body({nc.REF_MARK: nc.REF_MARK + "\nv"})}
    old = {"id": 31, "user": CLERK, "updated_at": OLD, "body": nc.MARK + "\n**Night Clerk** · ledger entry\n\nold"}
    gh = FakeGitHub(pulls=[pr(login="harshita-aggarwal")], files={7: [f("recent.py")]}, comments={7: [card, old]})
    clerk(gh).run()
    assert [(m, p) for m, p, _ in gh.writes] == [("PATCH", "/repos/connabyss/bite/issues/comments/30"),
                                                 ("PATCH", "/repos/connabyss/bite/issues/comments/31")]
    assert nc.MARK in gh.writes[0][2]["body"] and gh.writes[1][2]["body"] == nc.MOVED


def test_a_pending_retirement_is_retried_only_by_its_own_repo_and_only_while_the_card_holds_it():
    pending = [["connabyss/trawl", 41, 7, nc.MARK], ["connabyss/bite", 51, 7, nc.MARK]]
    st = state(retire_pending=[list(e) for e in pending])
    gh = FakeGitHub(comments={7: []})  # bite's card is gone (deleted by hand)
    clerk(gh, st=st, repos=["connabyss/bite"], jobs={}).run()
    # trawl's entry waits for trawl's own client; bite's is dropped, never pointed at a missing card
    assert gh.writes == [] and st["retire_pending"] == [pending[0]]
    card = {"id": 60, "user": CLERK, "body": nc.card_body({nc.MARK: nc.MARK + "\nnote"})}
    gh2 = FakeGitHub(comments={7: [card]})
    clerk(gh2, st=st, repos=["connabyss/trawl"], jobs={}).run()
    assert gh2.writes == [("PATCH", "/repos/connabyss/trawl/issues/comments/41", {"body": nc.MOVED})]
    assert st["retire_pending"] == []


class LookupFails(FakeGitHub):
    def pages(self, path, limit=10):
        if path == "/repos/connabyss/bite/issues/9/comments":
            raise OSError("502 bad gateway")
        return super().pages(path, limit)


def test_a_failing_cleanup_lookup_never_stops_the_other_jobs():
    st = state(retire_pending=[["connabyss/bite", 51, 9, nc.MARK]])
    gh = LookupFails(pulls=[pr()], files={7: [f("recent.py")]})
    clerk(gh, st=st).run()
    assert [p for _, p, _ in gh.writes] == ["/repos/connabyss/bite/issues/7/comments"]  # the note still went up
    assert st["retire_pending"] == [["connabyss/bite", 51, 9, nc.MARK]]  # kept for next pass


# ---------------------------------------------------------------- heartbeat (dead-man switch)

class _Resp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_heartbeat_is_off_without_an_address():
    called = []
    assert nc.heartbeat({"heartbeat_url": ""}, opener=lambda *a, **k: called.append(a)) is False
    assert called == []


def test_heartbeat_posts_who_it_is_how_late_counts_and_the_key(tmp_path, monkeypatch):
    monkeypatch.setattr(nc, "HERE", tmp_path)
    (tmp_path / "beat_key.txt").write_text("s3cret\n", encoding="utf-8")
    sent = []

    def opener(req, timeout):
        sent.append((req.full_url, req.get_method(), json.loads(req.data)))
        return _Resp()

    cfg = {"heartbeat_url": "https://example.test/api/beat", "heartbeat_key_file": "beat_key.txt",
           "heartbeat_late_minutes": 20}
    assert nc.heartbeat(cfg, opener=opener) is True
    assert sent == [("https://example.test/api/beat", "POST", {"bot": "night-clerk", "late_after_min": 20, "key": "s3cret"})]


def test_a_failed_heartbeat_never_stops_the_clerk(tmp_path, monkeypatch):
    monkeypatch.setattr(nc, "HERE", tmp_path)

    def opener(req, timeout):
        raise urllib.error.URLError("no network")

    assert nc.heartbeat({"heartbeat_url": "https://example.test/api/beat"}, opener=opener) is False


def test_the_loop_beats_after_each_live_full_pass_only():
    src = (Path(__file__).parent.parent / "bot" / "night_clerk.py").read_text(encoding="utf-8")
    loop = src.split("    next_full = 0.0\n    while True:\n", 1)[1]
    assert '        if not quick and not cfg["dry_run"]:\n            heartbeat(cfg)' in loop
    assert nc.DEFAULTS["heartbeat_url"] == ""  # off unless the PC's own night_clerk.json sets it


def test_heartbeat_never_sends_the_key_over_plain_http():
    called = []
    assert nc.heartbeat({"heartbeat_url": "http://example.test/api/beat"}, opener=lambda *a, **k: called.append(a)) is False
    assert called == []


def test_the_loop_sends_no_beat_on_a_dry_run_or_a_quick_look(monkeypatch, tmp_path):
    beats = []
    monkeypatch.setattr(nc, "heartbeat", lambda cfg: beats.append(cfg["dry_run"]))
    monkeypatch.setattr(nc, "run_repos", lambda *a, **k: None)
    monkeypatch.setattr(nc, "save_state", lambda *a, **k: None)
    monkeypatch.setattr(nc, "HERE", tmp_path)
    (tmp_path / "k.pem").write_text("x", encoding="utf-8")
    for dry in (True, False):
        cfg = tmp_path / f"c{dry}.json"
        cfg.write_text(json.dumps({"app_id": "1", "key_file": "k.pem", "dry_run": dry,
                                   "heartbeat_url": "https://example.test/api/beat"}), encoding="utf-8")
        assert nc.main(["--once", "--config", str(cfg)]) == 0
    assert beats == [False]  # only the live full pass beat


def test_a_mistyped_heartbeat_url_is_skipped_not_fatal():
    for bad in (True, 1, ["https://example.test"], None):
        assert nc.heartbeat({"heartbeat_url": bad}, opener=lambda *a, **k: 1 / 0) is False


def test_explain_back_only_repos_get_a_token_that_can_only_comment_on_pull_requests(monkeypatch):
    asked = []
    def token_for(cfg, repo, permissions=None):
        asked.append((repo, permissions))
        return FakeGitHub()
    monkeypatch.setattr(nc.Clerk, "explain_back_all", lambda self, repo: None)
    cfg = {**nc.DEFAULTS, "jobs": {"explain_back": True}, "repos": [], "explain_back_repos": ["connabyss/site"]}
    nc.run_repos(cfg, FakeBrain(), state(), NOW, lambda m: None, token_for=token_for)
    assert asked == [("connabyss/site", {"pull_requests": "write", "metadata": "read"})]


def test_a_card_with_nothing_left_is_deleted_not_left_blank():
    # 12-11: clearing the only section edited the card down to its hidden marker, a blank bot comment (connabyss 110)
    gone = {"id": 77, "user": CLERK, "updated_at": NEW,
            "body": nc.CARD + "\n" + nc.explain_back.MARK + "\nold read"}
    gh = FakeGitHub(comments={7: [gone]})
    clerk(gh).post_or_edit("connabyss/bite", 7, "", nc.explain_back.MARK)
    assert gh.writes == [("DELETE", "/repos/connabyss/bite/issues/comments/77", None)]


def test_a_card_left_holding_only_a_retired_ledger_entry_is_deleted_too():
    old = {"id": 78, "user": CLERK, "updated_at": NEW, "body": nc.MARK + "\n**Night Clerk** · ledger entry"}
    gh = FakeGitHub(comments={7: [old]})
    clerk(gh).post_or_edit("connabyss/bite", 7, "", nc.explain_back.MARK)
    assert [w[0] for w in gh.writes] == ["DELETE"]


def test_clearing_with_no_card_writes_nothing():
    gh = FakeGitHub(comments={7: []})
    clerk(gh).post_or_edit("connabyss/bite", 7, "", nc.explain_back.MARK)
    assert gh.writes == []


def test_delete_is_only_for_comments():
    g = nc.GitHub("t")
    with pytest.raises(ValueError):
        g.delete_comment("connabyss/bite", "5/../../pulls/7")
    assert g.extra_rules == ()


def test_clearing_never_points_an_old_note_at_a_deleted_card():
    # CodeRabbit on bite 423: deleting the card and then marking an older note "moved into the card" points nowhere
    card = {"id": 80, "user": CLERK, "updated_at": NEW, "body": nc.CARD + "\n" + nc.explain_back.MARK + "\nold read"}
    legacy = {"id": 81, "user": CLERK, "updated_at": NEW, "body": nc.explain_back.MARK + "\nolder read"}
    gh = FakeGitHub(comments={7: [card, legacy]})
    clerk(gh).post_or_edit("connabyss/bite", 7, "", nc.explain_back.MARK)
    assert gh.writes == [("DELETE", "/repos/connabyss/bite/issues/comments/80", None),
                         ("DELETE", "/repos/connabyss/bite/issues/comments/81", None)]
