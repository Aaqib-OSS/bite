"""Offline checks for .github/contributor_scout.py: made-up GitHub answers, no network. Runs under pytest or on its own
(python3 tests/<this file>)."""
import datetime as dt
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("contributor_scout", ROOT / ".github" / "contributor_scout.py")
cs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cs)

FLOW = (ROOT / ".github" / "workflows" / "contributor-scout.yml").read_text(encoding="utf-8")


def failed(message):
    """The error gh raises, with its message the way gh prints it."""
    return subprocess.CalledProcessError(1, "gh", stderr=f"gh: {message}")


def user(login, kind="User"):
    return {"login": login, "type": kind}


def repo(language, fork=False):
    return {"language": language, "fork": fork}


def test_bots_and_organizations_are_not_people():
    assert cs.is_person(user("alice"))
    assert not cs.is_person(user("dependabot[bot]", "Bot"))
    assert not cs.is_person(user("some-company", "Organization"))
    assert not cs.is_person(user("odd[bot]"))
    assert not cs.is_person(None)


def test_a_person_counts_for_their_most_used_languages_and_forks_dont_count():
    repos = [repo("Python")] * 3 + [repo("Go")] * 2 + [repo("Rust"), repo("Ruby"), repo("Ruby"), repo("C", fork=True)]
    assert cs.person_languages(repos) == ["Python", "Go", "Ruby"]


def test_ties_are_settled_the_same_way_every_run():
    assert cs.person_languages([repo("Rust"), repo("Go"), repo("C"), repo("Ada")]) == ["Ada", "C", "Go"]


def test_repos_without_a_language_leave_the_person_out_not_in_an_unknown_bucket():
    assert cs.person_languages([repo(None), repo(None, fork=True), repo("Go", fork=True)]) == []
    people, languages = cs.tally([["Python"], [], ["Python", "Go"]])
    assert people == 2
    assert languages == {"Python": 2, "Go": 1}
    assert "unknown" not in json.dumps(languages).lower()


def test_totals_are_ordered_biggest_first_then_by_name():
    _, languages = cs.tally([["Go"], ["Python"], ["Python"], ["C"]])
    assert list(languages) == ["Python", "C", "Go"]


def test_the_week_is_the_monday_of_that_week():
    sunday = dt.datetime(2026, 12, 20, 12, tzinfo=dt.timezone.utc)
    assert cs.monday(sunday) == "2026-12-14"
    assert cs.monday(dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc)) == "2026-12-14"


def test_the_result_has_the_shape_the_starter_shelf_reads_and_no_names():
    now = dt.datetime(2026, 12, 15, tzinfo=dt.timezone.utc)
    result = cs.build(now, [["Python", "Go"], ["Python"]])
    assert result == {"week": "2026-12-14", "people": 2, "languages": {"Python": 2, "Go": 1}}
    assert cs.build(now, [["Go"]], partial=True)["partial"] is True


def test_stars_and_forks_of_one_person_are_found_once_and_bots_are_dropped(monkeypatch):
    answers = {
        "repos/connabyss/bite/stargazers": [user("alice"), user("robot[bot]", "Bot"), user("acme", "Organization")],
        "repos/connabyss/bite/forks": [{"owner": user("alice")}, {"owner": user("bob")}],
    }
    monkeypatch.setattr(cs, "pages", lambda path: answers[path])
    assert cs.who_starred_or_forked("connabyss/bite") == {"alice", "bob"}


def fake_gh(user_repos, calls):
    def run(*args, data=None):
        calls.append(args)
        path = args[0]
        if path.startswith("users/"):
            login = path.split("/")[1]
            if user_repos[login] is None:
                raise failed("Not Found (HTTP 404)")
            return user_repos[login]
        raise AssertionError(path)
    return run


def test_collect_counts_each_person_once_across_the_three_repos(monkeypatch):
    monkeypatch.setattr(cs, "who_starred_or_forked", lambda r: {"alice", "bob"} if r.endswith("bite") else {"alice"})
    calls = []
    monkeypatch.setattr(cs, "gh", fake_gh({"alice": [repo("Python")], "bob": [repo("Go")]}, calls))
    per_person, partial = cs.collect()
    assert sorted(per_person) == [["Go"], ["Python"]] and not partial
    assert len(calls) == 2  # alice was looked up once, not three times


def test_an_account_that_disappeared_is_skipped(monkeypatch):
    monkeypatch.setattr(cs, "who_starred_or_forked", lambda r: {"alice", "gone"})
    monkeypatch.setattr(cs, "gh", fake_gh({"alice": [repo("Python")], "gone": None}, []))
    per_person, _ = cs.collect()
    assert cs.tally(per_person) == (1, {"Python": 1})


def paged_gh(pages_by_number, asked):
    """gh that answers a person's repo list one page at a time: a page that isn't in the dict is a 404."""
    def run(*args, data=None):
        path = args[0]
        asked.append(path)
        number = int(path.rsplit("page=", 1)[1])
        if number not in pages_by_number:
            raise failed("Not Found (HTTP 404)")
        return pages_by_number[number]
    return run


def test_a_repo_with_a_language_on_page_two_still_counts(monkeypatch):
    # 100 newer forks fill page one; the only repo that counts is the older one on page two
    first = [repo("Go", fork=True)] * 100
    asked = []
    monkeypatch.setattr(cs, "gh", paged_gh({1: first, 2: [repo("Python")]}, asked))
    assert cs.person_languages(cs.user_repos("alice")) == ["Python"]
    assert asked == [f"users/alice/repos?type=owner&sort=pushed&per_page=100&page={n}" for n in (1, 2)]


def test_collect_reads_every_page_of_a_persons_repos(monkeypatch):
    monkeypatch.setattr(cs, "who_starred_or_forked", lambda r: {"alice"})
    monkeypatch.setattr(cs, "gh", paged_gh({1: [repo(None)] * 100, 2: [repo("Python")]}, []))
    per_person, partial = cs.collect()
    assert cs.tally(per_person) == (1, {"Python": 1}) and not partial


def test_a_404_on_the_first_page_means_the_account_is_gone(monkeypatch):
    monkeypatch.setattr(cs, "gh", paged_gh({}, []))
    assert cs.user_repos("gone") is None


def test_a_404_on_a_later_page_is_an_error_not_a_gone_account(monkeypatch):
    monkeypatch.setattr(cs, "gh", paged_gh({1: [repo("Go")] * 100}, []))
    with pytest.raises(subprocess.CalledProcessError):
        cs.user_repos("alice")


def test_an_error_on_page_two_writes_nothing(monkeypatch, capsys):
    monkeypatch.delenv("CONTRIBUTOR_SCOUT_OFF", raising=False)
    monkeypatch.setenv("GITHUB_REPOSITORY", "connabyss/bite")
    monkeypatch.setattr(cs.sys, "argv", ["contributor_scout.py"])
    monkeypatch.setattr(cs, "who_starred_or_forked", lambda r: {"alice"})

    def run(path, data=None):
        if path.endswith("page=2"):
            raise failed("Bad gateway (HTTP 502)")
        return [repo("Go", fork=True)] * 100
    monkeypatch.setattr(cs, "gh", run)
    monkeypatch.setattr(cs, "publish", lambda *a: (_ for _ in ()).throw(AssertionError("must not write")))
    assert cs.main() == 1
    assert "nothing was written" in capsys.readouterr().out


@pytest.mark.parametrize("message", ["API rate limit exceeded (HTTP 403)", "Bad gateway (HTTP 502)", ""])
def test_an_error_on_one_person_writes_nothing_instead_of_a_short_count(monkeypatch, capsys, message):
    monkeypatch.delenv("CONTRIBUTOR_SCOUT_OFF", raising=False)
    monkeypatch.setenv("GITHUB_REPOSITORY", "connabyss/bite")
    monkeypatch.setattr(cs.sys, "argv", ["contributor_scout.py"])
    monkeypatch.setattr(cs, "who_starred_or_forked", lambda r: {"alice", "bob"})

    def run(path, data=None):
        if path.startswith("users/bob/"):
            raise failed(message)
        return [repo("Python")]
    monkeypatch.setattr(cs, "gh", run)
    monkeypatch.setattr(cs, "publish", lambda *a: (_ for _ in ()).throw(AssertionError("must not write")))
    assert cs.main() == 1
    assert "nothing was written" in capsys.readouterr().out


def test_every_page_of_a_long_list_is_read(monkeypatch):
    asked = []

    def run(path):
        asked.append(path)
        return list(range(100)) if path.endswith("&page=1") else [100]
    monkeypatch.setattr(cs, "gh", run)
    assert list(cs.pages("repos/connabyss/bite/forks")) == list(range(101))
    assert asked == [f"repos/connabyss/bite/forks?per_page=100&page={n}" for n in (1, 2)]


def test_gh_output_is_read_as_utf8_on_every_system(monkeypatch):
    def run(cmd, **kw):
        assert kw.get("encoding") == "utf-8"
        return subprocess.CompletedProcess(cmd, 0, stdout='[{"description": "\u0645"}]')
    monkeypatch.setattr(cs.subprocess, "run", run)
    assert cs.gh("users/alice/repos") == [{"description": "\u0645"}]


def test_a_huge_crowd_is_cut_off_and_says_so(monkeypatch):
    monkeypatch.setattr(cs, "MAX_PEOPLE", 2)
    monkeypatch.setattr(cs, "who_starred_or_forked", lambda r: {"a", "b", "c"})
    monkeypatch.setattr(cs, "gh", fake_gh({"a": [repo("Go")], "b": [repo("Go")], "c": [repo("Go")]}, []))
    per_person, partial = cs.collect()
    assert len(per_person) == 2 and partial


def test_the_summary_is_plain_words():
    text = cs.summary({"week": "2026-12-14", "people": 3, "languages": {"Python": 2, "Go": 1}})
    assert "3 people" in text and "- Python: 2" in text and "- Go: 1" in text


def test_the_off_switch_stops_everything_before_any_request(monkeypatch, capsys):
    monkeypatch.setenv("CONTRIBUTOR_SCOUT_OFF", "true")
    monkeypatch.setenv("GITHUB_REPOSITORY", "connabyss/bite")
    monkeypatch.setattr(cs, "gh", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no request when off")))
    assert cs.main() == 0
    assert "CONTRIBUTOR_SCOUT_OFF is true: doing nothing." in capsys.readouterr().out


def test_a_failed_read_writes_nothing_and_goes_red(monkeypatch, capsys):
    monkeypatch.delenv("CONTRIBUTOR_SCOUT_OFF", raising=False)
    monkeypatch.setenv("GITHUB_REPOSITORY", "connabyss/bite")
    monkeypatch.setattr(cs.sys, "argv", ["contributor_scout.py"])

    def broken():
        raise subprocess.CalledProcessError(1, "gh", stderr="rate limit")
    monkeypatch.setattr(cs, "collect", broken)
    monkeypatch.setattr(cs, "publish", lambda *a: (_ for _ in ()).throw(AssertionError("must not write")))
    assert cs.main() == 1
    assert "nothing was written" in capsys.readouterr().out


def test_a_dry_run_prints_but_writes_nothing(monkeypatch, capsys):
    monkeypatch.delenv("CONTRIBUTOR_SCOUT_OFF", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setenv("GITHUB_REPOSITORY", "connabyss/bite")
    monkeypatch.setattr(cs.sys, "argv", ["contributor_scout.py", "--dry-run"])
    monkeypatch.setattr(cs, "collect", lambda: ([["Python"]], False))
    monkeypatch.setattr(cs, "publish", lambda *a: (_ for _ in ()).throw(AssertionError("must not write")))
    assert cs.main() == 0
    assert "dry run" in capsys.readouterr().out


def test_publish_makes_the_branch_once_and_then_updates_the_file(monkeypatch):
    seen = []

    def run(*args, data=None):
        seen.append((args, data))
        path = args[0]
        if path.endswith("contributor_scout.json?ref=scout") or path.endswith("/branches/scout"):
            raise failed("Not Found (HTTP 404)")
        if path.endswith("/git/trees"):
            return {"sha": "t1"}
        if path.endswith("/git/commits"):
            return {"sha": "c1"}
        return {}
    monkeypatch.setattr(cs, "gh", run)
    assert cs.publish("connabyss/bite", {"week": "2026-12-14", "people": 1, "languages": {"Go": 1}})
    paths = [a[0][0] for a in seen]
    assert any(p.endswith("/git/refs") for p in paths)
    put = [a for a in seen if a[0][:2] == ("-X", "PUT")][0]
    assert put[1]["branch"] == "scout" and "sha" not in put[1]

    seen.clear()

    def again(*args, data=None):
        seen.append((args, data))
        if args[0].endswith("contributor_scout.json?ref=scout"):
            return {"sha": "old"}
        return {}
    monkeypatch.setattr(cs, "gh", again)
    assert cs.publish("connabyss/bite", {"week": "2026-12-21", "people": 1, "languages": {"Go": 1}})
    assert [a for a in seen if a[0][:2] == ("-X", "PUT")][0][1]["sha"] == "old"
    assert not any(a[0][0].endswith("/git/refs") for a in seen)


def test_a_failed_step_while_making_the_branch_is_tried_again(monkeypatch):
    refs, puts = [], []

    def run(*args, data=None):
        path = args[0]
        if path.endswith("?ref=scout") or path.endswith("/branches/scout"):
            raise failed("Not Found (HTTP 404)")
        if path.endswith("/git/refs"):
            refs.append(data)
            if len(refs) == 1:
                raise failed("Bad gateway (HTTP 502)")
        if args[:2] == ("-X", "PUT"):
            puts.append(data)
        return {"sha": "s1"}
    monkeypatch.setattr(cs, "gh", run)
    assert cs.publish("connabyss/bite", {"week": "2026-12-14", "people": 0, "languages": {}})
    assert len(refs) == 2 and len(puts) == 1


def test_an_outage_is_not_taken_for_a_missing_branch(monkeypatch):
    asked = []

    def run(*args, data=None):
        asked.append(args[0])
        raise failed("Bad gateway (HTTP 502)")
    monkeypatch.setattr(cs, "gh", run)
    assert not cs.publish("connabyss/bite", {"week": "2026-12-14", "people": 0, "languages": {}})
    assert len(asked) == 3 and all(p.endswith("?ref=scout") for p in asked)


def test_the_workflow_is_weekly_has_the_off_switch_and_only_writes_to_the_scout_branch():
    assert "cron:" in FLOW and "workflow_dispatch:" in FLOW
    assert "vars.CONTRIBUTOR_SCOUT_OFF != 'true'" in FLOW
    assert "contributor_scout.py" in FLOW
    assert "git push" not in FLOW
    assert FLOW.count("contents: write") == 1


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))


def test_reads_use_the_read_token_and_writes_keep_the_repos_own(monkeypatch):
    # first real run, 2026-12-13: the workflow's own token got 403 reading the other repos, so reads take the app token
    seen = []

    def run(cmd, input=None, env=None, **kw):
        seen.append((cmd, (env or {}).get("GH_TOKEN")))
        return subprocess.CompletedProcess(cmd, 0, stdout="{}")
    monkeypatch.setattr(cs.subprocess, "run", run)
    monkeypatch.setenv("SCOUT_READ_TOKEN", "read-only")
    cs.gh("repos/connabyss/trawl/stargazers?per_page=100&page=1")
    cs.gh("-X", "PUT", "repos/connabyss/bite/contents/contributor_scout.json", data={"content": ""})
    cs.gh("repos/connabyss/bite/git/refs", data={"ref": "refs/heads/scout"})
    assert [token for _, token in seen] == ["read-only", None, None]


def test_without_a_read_token_reads_use_the_default_token(monkeypatch):
    seen = []
    monkeypatch.setattr(cs.subprocess, "run",
                        lambda cmd, input=None, env=None, **kw: seen.append(env) or
                        subprocess.CompletedProcess(cmd, 0, stdout="[]"))
    monkeypatch.delenv("SCOUT_READ_TOKEN", raising=False)
    cs.gh("repos/connabyss/bite/stargazers")
    assert seen == [None]


def test_a_failed_read_says_which_path_broke(monkeypatch, capsys):
    monkeypatch.delenv("CONTRIBUTOR_SCOUT_OFF", raising=False)
    monkeypatch.setenv("GITHUB_REPOSITORY", "connabyss/bite")
    monkeypatch.setattr(cs.sys, "argv", ["contributor_scout.py"])

    def run(path, data=None):
        raise subprocess.CalledProcessError(1, ["gh", "api", path],
                                            stderr="gh: Resource not accessible by integration (HTTP 403)")
    monkeypatch.setattr(cs, "gh", run)
    assert cs.main() == 1
    out = capsys.readouterr().out
    assert "HTTP 403" in out and "reading repos/connabyss/bite/stargazers" in out


def test_the_workflow_hands_the_script_a_read_only_app_token():
    assert "permission-metadata: read" in FLOW and "repositories: bite,trawl,past-forever" in FLOW
    assert "SCOUT_READ_TOKEN: ${{ steps.app.outputs.token }}" in FLOW


def refused(*a, **k):
    raise subprocess.CalledProcessError(1, a[0], stderr="gh: Resource not accessible by integration (HTTP 403)")


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.body.encode("utf-8")


def test_a_read_github_refuses_to_an_app_token_is_asked_again_with_no_token(monkeypatch):
    # second run, 2026-12-13: the app token got 403 "not accessible by integration" on bite's own stargazers
    monkeypatch.setattr(cs.subprocess, "run", refused)
    asked = []

    def urlopen(req, timeout=None):
        asked.append((req.full_url, req.get_header("Authorization")))
        return FakeResponse('[{"login": "alice", "type": "User"}]')
    monkeypatch.setattr(cs.urllib.request, "urlopen", urlopen)
    assert cs.gh("repos/connabyss/bite/stargazers?per_page=100&page=1") == [{"login": "alice", "type": "User"}]
    assert asked == [("https://api.github.com/repos/connabyss/bite/stargazers?per_page=100&page=1", None)]


def test_a_refused_write_is_never_retried_without_a_token(monkeypatch):
    monkeypatch.setattr(cs.subprocess, "run", refused)
    monkeypatch.setattr(cs.urllib.request, "urlopen", lambda *a, **k: pytest.fail("a write must not go out tokenless"))
    with pytest.raises(subprocess.CalledProcessError):
        cs.gh("-X", "PUT", "repos/connabyss/bite/contents/x", data={"a": 1})
    with pytest.raises(subprocess.CalledProcessError):
        cs.gh("repos/connabyss/bite/git/refs", data={"a": 1})


def test_other_errors_are_not_retried_without_a_token(monkeypatch):
    def outage(*a, **k):
        raise subprocess.CalledProcessError(1, a[0], stderr="gh: Server Error (HTTP 502)")
    monkeypatch.setattr(cs.subprocess, "run", outage)
    monkeypatch.setattr(cs.urllib.request, "urlopen", lambda *a, **k: pytest.fail("only a refusal is retried"))
    with pytest.raises(subprocess.CalledProcessError):
        cs.gh("repos/connabyss/bite/stargazers")


def test_a_tokenless_404_still_means_gone_and_other_failures_still_name_the_path(monkeypatch):
    monkeypatch.setattr(cs.subprocess, "run", refused)

    def urlopen(req, timeout=None):
        code = 404 if "gone" in req.full_url else 403
        raise cs.urllib.error.HTTPError(req.full_url, code, "nope", {}, None)
    monkeypatch.setattr(cs.urllib.request, "urlopen", urlopen)
    assert cs.gh_or_none("users/gone/repos") is None
    with pytest.raises(subprocess.CalledProcessError) as err:
        cs.gh("repos/connabyss/bite/stargazers")
    assert "HTTP 403" in err.value.stderr
    assert cs.what_failed(err.value).endswith("(reading repos/connabyss/bite/stargazers)")
