"""Offline checks for .github/welcome_keeper.py: made-up issues and pages, no network. Runs under pytest or on its own
(python3 tests/<this file>)."""
import importlib.util
import json
import tempfile
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "welcome_keeper", Path(__file__).resolve().parent.parent / ".github" / "welcome_keeper.py")
wk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wk)

REPO = "someone/thing"


def issue(n, *labels, assignees=(), state="open", pr=False):
    i = {"number": n, "title": f"Issue {n}", "html_url": f"https://github.com/{REPO}/issues/{n}", "state": state,
         "labels": [{"name": lb} for lb in labels], "assignees": [{"login": a} for a in assignees]}
    if pr:
        i["pull_request"] = {}
    return i


def test_grab_offers_only_open_untaken_starters_good_first_first():
    picked = wk.pick_grab([
        issue(1, "help wanted"),
        issue(2, "good first issue", "difficulty: easy"),
        issue(3, "good first issue", assignees=["alice"]),      # taken
        issue(4, "good first issue", state="closed"),           # done
        issue(5, "help wanted", "help wanted: robot"),          # a robot seat, not a starter
        issue(8, "good first issue", "help wanted: robot"),     # a robot seat even when also marked good first
        issue(6, "good first issue", pr=True),                   # a pull request
        issue(7, "enhancement"),                                 # not offered
    ])
    assert [i["number"] for i in picked] == [2, 1]
    text = wk.grab_lines(picked, REPO)
    assert "[Issue 2](https://github.com/someone/thing/issues/2) (easy)" in text


def test_a_claim_in_a_comment_or_an_open_pr_takes_an_issue_off_the_shelf():
    asks = [{"user": {"login": "mohamed", "type": "User"},
             "body": "Hi, I'd like to take this one if it's still free."}]
    chat = [{"user": {"login": "bob", "type": "User"}, "body": "Does this also cover negative numbers?"}]
    assert wk.claimed(asks, "owner") and not wk.claimed(chat, "owner")
    assert wk.claimed([{"user": {"login": "owner", "type": "User"}, "body": "It's yours, @sam."}], "owner")
    assert wk.pr_refs([{"title": "feat: trace", "body": "Fixes #5. Closes https://github.com/x/y/issues/9"}], "x/y") == {5, 9}
    assert wk.pr_refs([{"title": "t", "body": "Closes https://github.com/other/p/issues/9"}], "x/y") == set()
    assert wk.pr_refs([{"title": "t", "body": "Answers points 3 to 5 from #151"}], "x/y") == set()  # a mention only
    assert wk.pr_refs([{"title": "t", "body": "Fixes x/y#7"}], "x/y") == {7}             # the owner/repo#N form
    assert wk.pr_refs([{"title": "t", "body": "Fixes other/p#7"}], "x/y") == set()
    freed = asks + [{"user": {"login": "github-actions[bot]", "type": "Bot"},
                     "body": "No pull request here for 10 days, so this one is open to everyone again."}]
    assert not wk.claimed(freed, "owner")                       # handed back by the stale-claims robot
    assert wk.claimed(freed + asks, "owner")                     # and claimed again after that
    shelf = [issue(5, "good first issue"), issue(9, "good first issue"), issue(2, "good first issue")]
    assert [i["number"] for i in wk.pick_grab(shelf, taken=lambda i: i["number"] in {5, 9})] == [2]


def test_an_empty_shelf_asks_for_ideas_instead_of_showing_nothing():
    assert "Post it in Ideas" in wk.grab_lines([], REPO)


def test_a_template_asking_for_an_unknown_fact_fails_loudly():
    try:
        wk.render("hi {{nope}}", {})
    except KeyError as e:
        assert "nope" in str(e)
    else:
        raise AssertionError("an unknown placeholder must not be posted as is")
    assert wk.render("v{{ release }}", {"release": "1"}) == "v1"
    assert wk.wanted("{{a}} and {{ b }}") == {"a", "b"}


def test_stale_links_are_taken_out_lines_dropped_and_words_kept():
    md = ("Intro with [a closed thing](https://x.io/1) inside.\n"
          "- [Grab this](https://x.io/1) (easy)\n"
          "- [Still fine](https://x.io/2)\n"
          "Bare https://x.io/1 too.")
    out = wk.take_out(md, {"https://x.io/1"})
    assert "Grab this" not in out                       # a list line built on a dead link goes
    assert "Intro with a closed thing inside." in out   # a sentence keeps its words
    assert "[Still fine](https://x.io/2)" in out
    assert "https://x.io/1" not in out


def test_only_the_exact_bad_link_goes_not_one_that_starts_the_same():
    md = "- [twelve](https://x.io/issues/12)\n- [one two three](https://x.io/issues/123)"
    assert wk.take_out(md, {"https://x.io/issues/12"}) == "- [one two three](https://x.io/issues/123)"


def test_titles_other_people_wrote_render_as_words_not_links_or_pings():
    t = wk.as_text("Fix [this](https://evil.example) for @bob <img src=x>")
    assert wk.links(t) == []
    assert "@bob" not in t and "\\<img" in t


def test_a_hiccup_never_brings_back_a_link_that_was_broken_last_time():
    url = "https://x.io/gone"
    assert wk.settle(wk.UNKNOWN, url, f"- Discussion 1: {url} (it answers 404)")   # stays out, report stays open
    assert wk.settle(wk.UNKNOWN, url, "") is None                                   # never seen broken: keep it
    assert wk.settle(None, url, f"{url}") is None                                   # checked fine: back it comes
    assert wk.settle("it answers 404", url, "") == "it answers 404"


def test_reading_past_the_page_limit_stops_instead_of_guessing():
    calls = []
    real = wk.gh
    wk.gh = lambda path: calls.append(path) or [{}] * 100
    try:
        list(wk.pages("repos/x/y/issues/1/comments", limit=2))
    except wk.Truncated:
        pass
    else:
        raise AssertionError("a full last page means there may be more: never treat it as the whole list")
    finally:
        wk.gh = real
    assert len(calls) == 2


class _Swap:
    """Swap module functions for fakes inside a with block (no network)."""
    def __init__(self, **fakes):
        self.fakes, self.old = fakes, {}

    def __enter__(self):
        for k, v in self.fakes.items():
            self.old[k] = getattr(wk, k)
            setattr(wk, k, v)

    def __exit__(self, *a):
        for k, v in self.old.items():
            setattr(wk, k, v)


def test_a_closed_issue_here_is_stale_but_a_closed_report_elsewhere_is_history():
    closed = {"state": "closed", "state_reason": "completed"}
    with _Swap(gh_or_none=lambda path: closed):
        assert "closed" in wk.check_link("https://github.com/x/y/issues/5", "x/y")
        assert wk.check_link("https://github.com/other/p/issues/335", "x/y") is None
        assert wk.check_link("https://github.com/x/y/issues/127", "x/y", frozenset({127})) is None  # a finished hunt
    with _Swap(gh_or_none=lambda path: None):
        assert "doesn't exist" in wk.check_link("https://github.com/other/p/issues/335", "x/y")


def test_outside_contributors_skip_the_owner_and_bots_and_read_deep():
    seen = {}

    def fake_pages(path, limit=10):
        seen["limit"] = limit
        return [{"merged_at": "2026-12-01T00:00:00Z", "user": {"login": "x", "type": "User"}},
                {"merged_at": "2026-12-02T00:00:00Z", "user": {"login": "bot[bot]", "type": "Bot"}},
                {"merged_at": None, "user": {"login": "carol", "type": "User"}},
                {"merged_at": "2026-12-03T00:00:00Z", "user": {"login": "dana", "type": "User"},
                 "title": "feat: a thing (#3)", "html_url": "u"}]
    with _Swap(pages=fake_pages):
        f = wk.Facts("x/y", {})
        assert f.f_contributors() == "1 person"
        assert "[dana]" in f.f_newest_contributor() and "a thing" in f.f_newest_contributor()
    assert seen["limit"] >= 30


def test_the_first_report_makes_its_label_then_the_issue_in_the_robot_room(monkeypatch):
    # 12-14 sweep: the report is for the maintainer, so it lives in the private robot room, never the public repo
    calls, public = [], []
    room = wk.file_issue.ROOM

    def fake_room(*args, data=None):
        calls.append((args, data))
        if args[0].endswith("/labels"):
            raise RuntimeError("already_exists")
        return {"number": 1} if data is not None else []
    monkeypatch.setattr(wk.file_issue, "room_gh", fake_room)
    with _Swap(gh=lambda *a, **k: public.append(a), pages=lambda *a, **k: public.append(a) or []):
        wk.report("x/y", ["Discussion 1: https://x.io/gone (it answers 404)"], dry=False)
    assert public == []                                                 # nothing read or written in the public repo
    calls[:] = [c for c in calls if "state=open" not in c[0][0]]   # the shared door reads the open issues first
    paths = [a[0] for a, _ in calls]
    assert paths == [f"repos/{room}/labels", f"repos/{room}/issues"]  # label first; "already there" is fine
    assert calls[1][1]["labels"] == ["welcome-keeper"] and "assignees" not in calls[1][1]  # robots fix it, no ping
    assert calls[1][1]["title"] == wk.REPORT_TITLE + " (y)" and "stale link" not in wk.REPORT_TITLE
    assert "a post it wouldn't show" in calls[1][1]["body"]  # a post the keeper couldn't touch still shows old links
    assert ".github/workflows/welcome-keeper.yml" in calls[1][1]["body"]  # so the Machine Room sees it's covered
    assert "**Who this is for:** the maintainer." in calls[1][1]["body"]  # opened through .github/file_issue.py
    assert wk.room_mark("x/y") in calls[1][1]["body"]
    calls.clear()
    wk.report("x/y", [], dry=False, unsure=True)
    assert [c for c in calls if c[1] is not None] == []                 # nothing to close, nothing posted


def test_each_repo_closes_only_its_own_report_in_the_room(monkeypatch):
    calls = []
    theirs = {"number": 4, "body": wk.REPORT_MARK + "\n" + wk.room_mark("x/other")}
    mine = {"number": 5, "body": wk.REPORT_MARK + "\n" + wk.room_mark("x/y")}
    monkeypatch.setattr(wk.file_issue, "room_gh",
                        lambda *a, data=None: calls.append((a, data)) or ([theirs, mine] if data is None else {}))
    wk.report("x/y", [], dry=False)
    closed = [a[0] for a, d in calls if d and d.get("state") == "closed"]
    assert closed == [f"repos/{wk.file_issue.ROOM}/issues/5"]


def test_a_dry_run_touches_nothing_and_no_room_token_never_files_in_public(monkeypatch, capsys):
    monkeypatch.delenv("ROOM_TOKEN", raising=False)
    public = []
    with _Swap(gh=lambda *a, **k: public.append(a), pages=lambda *a, **k: public.append(a) or []):
        wk.report("x/y", ["Discussion 1: gone"], dry=True)              # a pull request's preview: no token needed
        assert "would go to the robot room" in capsys.readouterr().out
        assert wk.open_report_text("x/y") == ""                         # nothing to read without the room
        with pytest.raises(RuntimeError, match="never filed in a public repo"):
            wk.report("x/y", ["Discussion 1: gone"], dry=False)         # the real run goes red instead
    assert public == []


def test_a_refused_call_carries_githubs_own_words():
    class R:
        def __init__(self, code, out, err=""):
            self.returncode, self.stdout, self.stderr = code, out, err
    answers = [R(1, "", "gh: Resource not accessible by integration (HTTP 403)"),
               R(0, '{"errors": [{"message": "Could not resolve to a node"}]}')]
    real = wk.subprocess.run
    wk.subprocess.run = lambda *a, **k: answers.pop(0)
    try:
        for want in ("Resource not accessible", "Could not resolve"):
            try:
                wk.gh("graphql", data={"query": "q"})
            except wk.subprocess.CalledProcessError as e:
                assert want in (e.stderr or "") + (e.output or "")
            else:
                raise AssertionError("a refused call, or a GraphQL error inside a 200, must fail loudly")
    finally:
        wk.subprocess.run = real


def test_a_page_that_only_mentions_not_found_is_not_a_missing_page():
    class R:
        returncode, stdout, stderr = 1, '{"message": "Not Found in cache"}', "gh: Server Error (HTTP 500)"
    real = wk.subprocess.run
    wk.subprocess.run = lambda *a, **k: R()
    try:
        wk.gh_or_none("repos/o/r/contents/x")
    except wk.subprocess.CalledProcessError:
        pass  # an outage stays an outage, so the link check says "couldn't check it"
    else:
        raise AssertionError("a 500 whose body says 'Not Found' must not read as a gone page")
    finally:
        wk.subprocess.run = real


def test_a_refused_edit_still_files_the_report_and_fails_the_run():
    saved = {n: getattr(wk, n) for n in ("Facts", "open_report_text", "build", "links", "gh", "update_discussion",
                                          "report")}
    edits, reports = [], []
    real_cfg = wk.CONFIG

    def update(node, body):
        edits.append(node)
        if node == "N2":
            raise wk.subprocess.CalledProcessError(1, ["gh"], output="", stderr="Resource not accessible")
    try:
        wk.Facts = lambda repo, cfg: None
        wk.open_report_text = lambda repo: ""
        wk.build = lambda repo, cfg, facts, t: "new " + t
        wk.links = lambda body: []
        wk.gh = lambda path: {"body": "old", "node_id": "N" + path[-1]}
        wk.update_discussion = update
        wk.report = lambda repo, problems, dry, unsure: reports.append(problems)
        tmp = Path(tempfile.mkdtemp()) / "config.json"
        tmp.write_text(json.dumps({"repo": "o/r", "posts": [{"discussion": 1, "template": "a.md"},
                                                            {"discussion": 2, "template": "b.md"}]}),
                       encoding="utf-8")
        wk.CONFIG = tmp
        assert wk.main([]) == 1
        assert edits == ["N1", "N2"]
        assert len(reports) == 1 and "Resource not accessible" in reports[0][0]
    finally:
        wk.CONFIG = real_cfg
        for n, v in saved.items():
            setattr(wk, n, v)


def test_githubs_reason_comes_out_as_one_short_line():
    out = '{"data":{"updateDiscussion":null},"errors":[{"type":"FORBIDDEN","message":"Resource not accessible by integration"}]}'
    e = wk.subprocess.CalledProcessError(1, ["gh"], output=out, stderr="gh: Resource not accessible by integration")
    assert wk.github_said(e) == "Resource not accessible by integration"
    e = wk.subprocess.CalledProcessError(1, ["gh"], output="", stderr="gh: Server Error\n(HTTP 502)")
    assert wk.github_said(e) == "gh: Server Error (HTTP 502)"
    e = wk.subprocess.CalledProcessError(1, ["gh"], output='{"errors":[{"message":"Permission denied\\nAsk an admin"}]}')
    assert wk.github_said(e) == "Permission denied Ask an admin"


def test_links_finds_markdown_and_bare_urls_once():
    md = "See [a](https://a.io/x). Also https://b.io/y, and [a again](https://a.io/x)."
    assert wk.links(md) == ["https://a.io/x", "https://b.io/y"]


def test_pr_titles_read_as_plain_words():
    assert wk.plain_title("feat(lib): add lcm to stdlib (#52)") == "add lcm to stdlib"
    assert wk.plain_title("Fix detection of skipped Node.js tests") == "fix detection of skipped Node.js tests"
    assert wk.plain_title("README in French") == "README in French"


def test_cases_tally_and_breakers_come_from_the_repo_files():
    assert wk.cases_tally("x\n**Open 2 · Reproduced 1 · Resolved 0 · Confirmed 0**\n") == \
        "Open 2 · Reproduced 1 · Resolved 0 · Confirmed 0"
    hall = ("## Finds\n([fix](u))\n## Breakers\n1. A ([fix](u1))\n2. Not a break ([the record](u2))\n"
            "3. B ([fix](u3))\n## Later\n([fix](u4))")
    assert wk.breakers(hall) == 2
    assert wk.word(8) == "eight"


def test_fresh_catch_line_shows_the_record_to_beat_or_the_winner():
    body = ("<!-- fresh-catch: 2026-12-11-1 -->\n**9, 18, 27, 36, 45, 54, 63, 71, 72, 81, 90, 99, ...**\n"
            "in fewer than **37 tokens**, the length")
    i = {"title": "Fresh Catch 2026-12-11-1", "html_url": "https://github.com/x/y/issues/155", "body": body}
    line = wk.fresh_catch_line(i, {}, REPO)
    assert "9, 18, 27, 36, 45, 54, 63, 71, 72, 81, ..." in line and "90" not in line
    assert "the robot's 37 tokens" in line and "Be the first" in line
    won = wk.fresh_catch_line(i, {"2026-12-11-1": {"tokens": 30, "login": "bob", "url": "u"}}, REPO)
    assert "30 tokens, by [bob](u)" in won and "Be the first" not in won
    assert "no challenge is open" in wk.fresh_catch_line(None, {}, REPO)


def test_a13_line_reads_the_newest_hunt_status():
    bot = {"login": "night-clerk-bite[bot]", "type": "Bot"}
    old = {"user": bot, "body": '<!-- hunt-status:{"chunks_done":1,"chunks":10,"cleared_to":5,"state":"running"} -->'}
    new = {"user": bot, "body": '<!-- hunt-status:{"chunks_done":438,"chunks":2463,"cleared_to":19010709825264,"state":"running"} -->'}
    fake = {"user": {"login": "mallory", "type": "User"},
            "body": '<!-- hunt-status:{"chunks_done":2463,"chunks":2463,"cleared_to":1,"state":"done"} -->'}
    broken = {"user": bot, "body": "<!-- hunt-status:{} -->"}
    line = wk.a13_line([old, new, fake, broken], "https://github.com/x/y/issues/127")
    assert "438 of 2,463 chunks done, no a(13) below 19,010,709,825,264 yet" in line   # only the hunt's own robot
    assert "live log" in wk.a13_line([fake, broken], "u")                               # nothing trusted: plain link


def test_siege_line_says_plainly_when_only_the_house_robot_attacked():
    bot = {"login": "night-clerk-bite[bot]", "type": "Bot"}
    issues = [{"user": bot, "labels": [{"name": "siege"}, {"name": "siege: held"}]},
              {"user": bot, "labels": [{"name": "siege"}, {"name": "siege: needs a look"}]}]
    assert "2 attacks so far (1 held, 1 needed a look), all from my own robot" in wk.siege_line(issues, REPO)
    issues.append({"user": {"login": "alice", "type": "User"}, "labels": [{"name": "siege: held"}]})
    assert "from 1 person and my robot" in wk.siege_line(issues, REPO)


def _run_main(cfg_posts, **swaps):
    saved = {n: getattr(wk, n) for n in ("Facts", "open_report_text", "build", "links", "gh", "update_discussion",
                                          "report")}
    reports, real_cfg = [], wk.CONFIG
    try:
        wk.Facts = lambda repo, cfg: None
        wk.open_report_text = lambda repo: ""
        wk.build = lambda repo, cfg, facts, t: "new " + t
        wk.links = lambda body: []
        wk.gh = lambda path: {"body": "old", "node_id": "N" + path[-1]}
        wk.update_discussion = lambda node, body: None
        wk.report = lambda repo, problems, dry, unsure: reports.append(problems)
        for k, v in swaps.items():
            setattr(wk, k, v)
        tmp = Path(tempfile.mkdtemp()) / "config.json"
        tmp.write_text(json.dumps({"repo": "o/r", "posts": cfg_posts}), encoding="utf-8")
        wk.CONFIG = tmp
        return wk.main([]), reports
    finally:
        wk.CONFIG = real_cfg
        for n, v in saved.items():
            setattr(wk, n, v)


def test_a_post_github_wont_show_doesnt_stop_the_others_or_the_report():
    edits = []

    def gh(path):
        if path.endswith("/1"):
            raise wk.subprocess.CalledProcessError(1, ["gh"], output="", stderr="Not Found (HTTP 404)")
        return {"body": "old", "node_id": "N" + path[-1]}
    code, reports = _run_main([{"discussion": 1, "template": "a.md"}, {"discussion": 2, "template": "b.md"}],
                              gh=gh, update_discussion=lambda node, body: edits.append(node))
    assert code == 1 and edits == ["N2"]
    assert len(reports) == 1 and "wouldn't show it" in reports[0][0]
    old = "- Discussion 1 (`a.md`): https://github.com/o/r/issues/5 (issue 5 is closed (completed))"
    code, reports = _run_main([{"discussion": 1, "template": "a.md"}, {"discussion": 2, "template": "b.md"}],
                              gh=gh, open_report_text=lambda repo: old, links=wk.links)
    assert any("issues/5" in p for p in reports[0])  # an unreadable post keeps its record too


def test_a_refused_edit_keeps_last_reports_bad_links():
    old = "- Discussion 1 (`a.md`): https://github.com/o/r/issues/5 (issue 5 is closed (completed))"

    def refuse(node, body):
        raise wk.subprocess.CalledProcessError(1, ["gh"], output="", stderr="Resource not accessible")
    code, reports = _run_main([{"discussion": 1, "template": "a.md"}], update_discussion=refuse,
                              open_report_text=lambda repo: old, links=wk.links)
    assert code == 1 and any("issues/5" in p for p in reports[0])


def test_a_post_that_cant_build_keeps_last_reports_bad_links():
    old = ("- Discussion 1 (`a.md`): https://github.com/o/r/issues/5 (issue 5 is closed (completed))\n"
           "- Discussion 2 (`b.md`): https://github.com/o/r/issues/6 (issue 6 is closed (completed))")

    def build(repo, cfg, facts, t):
        if t == "a.md":
            raise KeyError("fact")
        return "new " + t
    code, reports = _run_main([{"discussion": 1, "template": "a.md"}, {"discussion": 2, "template": "b.md"}],
                              build=build, open_report_text=lambda repo: old, links=wk.links)
    assert code == 0
    assert any("issues/5" in p for p in reports[0]) and not any("issues/6" in p for p in reports[0])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
