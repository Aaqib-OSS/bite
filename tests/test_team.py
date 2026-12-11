"""Offline checks for .github/team.py (the robot team's shared rules and log) and the robot manager's use of them
(.github/front_desk.py). Each test starts from a real mistake in team/MISTAKES.md."""
import base64
import importlib.util
import json
import re
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / ".github" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


team = load("team")
fd = load("front_desk")
NOW = datetime(2026, 12, 11, 22, 30, tzinfo=timezone.utc)
BOT = "github-actions[bot]"


# ---- the post check ----

def test_a_blank_robot_comment_is_a_mistake():
    # connabyss PR 110, 12-11: Night Clerk "cleared" its card down to a hidden marker
    assert team.lint("night-clerk-bite[bot]", "<!-- night-clerk -->\n") == [
        "is blank: it says nothing (delete it instead)"]


def test_a_sentence_cut_off_is_a_mistake():
    # connabyss PR 110: "and cut a sentence off with '....'"
    got = team.lint(BOT, "The page reads fine. The newcomer would miss that the game is about....")
    assert got and got[0].startswith("cuts a sentence off")


def test_an_empty_field_and_a_raw_label_are_mistakes():
    # PF issue 179: "which welcome keeper." with the description missing; bite PR 414: "outside contributor: test"
    assert any("empty field" in p for p in team.lint(BOT, "The scheduled job named . failed on main."))
    assert any("raw label" in p for p in team.lint(BOT, "Quick heads-up: outside contributor: test is red."))
    assert any("empty field" in p for p in team.lint(BOT, "Assigned to None for now."))


def test_in_house_words_need_a_few_words_of_context():
    # CH 12-11: "stop using cute words that make sense to us and will trip up outside viewers"
    assert team.jargon("It also earned a permanent gene in the profile art.") == ["gene"]
    assert team.jargon("Open a Siege issue with one loop.") == ["siege"]
    assert team.jargon("The Siege is the break-it game: catch a wrong answer.") == []
    assert team.jargon("Try the Siege (a game where you try to break Past Forever).") == []
    # words inside code or a link are names, not prose
    assert team.jargon("Run `night shift` or see https://x.y/siege") == []


def test_people_and_other_robots_are_not_checked():
    assert team.lint("connabyss", "....") == []
    assert team.lint("coderabbitai[bot]", "<!-- x -->") == []


def test_a_good_robot_post_passes():
    good = ("<!-- welcome:merged -->\nMerged, thanks @mohamed! Your fix is in the next release. "
            "Want another? [Add a happy numbers example](https://github.com/connabyss/trawl/issues/9).")
    assert team.lint(BOT, good) == []


def test_the_same_words_twice_on_one_item_is_a_repeat():
    # PF issues 142, 160, 165: the same loop sent three nights running (there across items; here on one)
    posts = [(BOT, "a#1", "Hello there.", "l1"), (BOT, "a#1", "Hello  there.", "l2"), (BOT, "a#2", "Hello there.", "l3"),
             ("connabyss", "a#1", "Hello there.", "l4")]
    assert team.repeats(posts) == [(BOT, "a#1", "l2")]


# ---- the comment budget ----

def c(login, body="hi"):
    return {"user": {"login": login}, "body": body}


def test_a_strangers_pull_request_gets_at_most_two_robot_comments():
    # bite 413: two greetings within 25 minutes, plus Bite's check
    comments = [c(BOT, "<!-- welcome:first-pr -->"), c("night-clerk-bite[bot]"), c(BOT, "<!-- bite-check -->"),
                c("coderabbitai[bot]"), c("connabyss")]
    assert team.over_budget(comments) == 1
    assert team.over_budget(comments[1:]) == 0  # CodeRabbit and people don't count


# ---- the team log ----

class FakeGitHub:
    def __init__(self, text=None, branch=True, conflicts=0):
        self.text, self.branch, self.conflicts, self.calls = text, branch, conflicts, []

    def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and "/contents/" in path:
            if self.text is None:
                raise urllib.error.HTTPError(path, 404, "no", {}, None)
            return {"content": base64.b64encode(self.text.encode()).decode(), "sha": "s1"}
        if method == "GET" and "/branches/" in path:
            if not self.branch:
                raise urllib.error.HTTPError(path, 404, "no", {}, None)
            return {}
        if method == "PUT":
            if self.conflicts:
                self.conflicts -= 1
                raise urllib.error.HTTPError(path, 409, "conflict", {}, None)
            self.text = base64.b64decode(body["content"]).decode()
            return {}
        return {"sha": "new"}


def r(link, when=NOW, robot=BOT, item=7, kind="welcome"):
    return {"when": team.stamp(when), "robot": robot, "repo": "connabyss/bite", "item": item, "kind": kind,
            "link": link}


def test_the_log_is_made_on_first_use_and_never_doubles_a_post():
    gh = FakeGitHub(text=None, branch=False)
    assert team.append(gh, [r("a"), r("b")], NOW) == 2
    assert any(p.endswith("/git/refs") for _m, p, _b in gh.calls)  # the orphan branch was made
    assert team.append(gh, [r("a"), r("c")], NOW) == 1
    assert [json.loads(ln)["link"] for ln in gh.text.splitlines()] == ["a", "b", "c"]


def test_the_log_keeps_a_week_and_retries_a_race():
    old = json.dumps(r("old", when=NOW - timedelta(days=8))) + "\n" + json.dumps(r("kept")) + "\n"
    gh = FakeGitHub(text=old, conflicts=1)
    team.append(gh, [r("new")], NOW)
    assert [json.loads(ln)["link"] for ln in gh.text.splitlines()] == ["kept", "new"]
    assert team.read_log(gh) == [json.loads(ln) for ln in gh.text.splitlines()]


def test_seen_is_the_read_before_a_robot_posts():
    rows = [r("a", when=NOW - timedelta(hours=2), robot="night-clerk-bite[bot]", kind="welcome")]
    assert team.seen(rows, "connabyss/bite", 7, "welcome", now=NOW, robot=BOT)  # someone else said hi already
    assert not team.seen(rows, "connabyss/bite", 7, "welcome", now=NOW, robot="night-clerk-bite[bot]")  # its own
    assert not team.seen(rows, "connabyss/bite", 7, "welcome", hours=1, now=NOW, robot=BOT)  # too long ago
    assert not team.seen(rows, "connabyss/bite", 8, "welcome", now=NOW, robot=BOT)
    assert team.kind("<!-- welcome:first-pr -->\nhi") == "welcome" and team.kind("hi") == "comment"


# ---- the manager ----

def comment(n, body, login=BOT, mins=90):
    return {"created_at": (NOW - timedelta(minutes=mins)).strftime("%Y-%m-%dT%H:%M:%SZ"), "user": {"login": login},
            "body": body, "html_url": f"https://github.com/connabyss/bite/pull/{n}#issuecomment-{n}{mins}",
            "issue_url": f"https://api.github.com/repos/connabyss/bite/issues/{n}"}


def test_the_manager_reads_every_robot_post_and_logs_it():
    posts = [comment(1, "<!-- night-clerk -->\n"), comment(2, "It earned a permanent gene in the art."),
             comment(3, "<!-- welcome:first-pr -->\nThanks for the PR!", mins=100),
             comment(3, "<!-- welcome:first-pr -->\nThanks for the PR!", mins=95), comment(4, "Nice!", login="mohamed")]

    class Fake(fd.Desk):
        def pages(self, path, cap=None, strict=False):
            return posts if "since=" in path else posts[2:4] + [comment(3, "x", "night-clerk-bite[bot]")]

        def issue_at(self, repo, n):
            return {"state": "open", "user": "mohamed", "assignees": [], "pull_request": True}

    desk = Fake(None)
    rows = desk.slips([{"name": "bite", "full_name": "connabyss/bite"}], NOW)
    text = "\n".join(f"{a} | {b} | {t}" for a, b, t in rows)
    assert "is blank" in text and "gene" in text  # the post check
    assert "said it twice" in text  # the repeat
    assert "3 comments from our robots on a newcomer's pull request; the most is 2" in text  # the budget
    assert {x["link"] for x in desk.team_rows} == {p["html_url"] for p in posts[:4]}  # people aren't logged


class Board(fd.Desk):
    """run() with fixed rows: one thing only CH can do."""

    def __init__(self, rows_for_ch=True):
        super().__init__(None)
        self.posted, self.rows_for_ch = [], rows_for_ch

    def board_issue(self):
        return {"number": 407, "html_url": "https://github.com/connabyss/bite/issues/407", "title": fd.OLD_TITLES.copy().pop(),
                "state": "closed", "body": ""}

    def repos(self):
        return [{"full_name": "connabyss/bite", "name": "bite"}]

    def waiting(self, now, cache):
        return {}, {}

    def discussions_waiting(self, repos, now):
        return {}

    def pr_ci(self, now):
        return []

    def main_ci(self, repos):
        return []

    def robot_issues(self, fixer=None):
        return [("bite issue 9", "https://github.com/connabyss/bite/issues/9",
                 "the PC deploy waits for a typed OK. Owner: CH")] if self.rows_for_ch else []

    def slips(self, repos, now):
        return []

    def overdue(self, repos, now, crons, nudge=None):
        return [], [], crons

    def call(self, method, path, body=None):
        self.posted.append((method, path, body))
        return {}

    def pages(self, path, cap=None, strict=False):
        return []  # no note on the board yet tonight


def test_the_manager_notes_ch_once_a_day_after_10_pm_and_only_when_hes_needed():
    early = datetime(2026, 12, 11, 20, 0, tzinfo=timezone.utc)  # 3 PM in New York
    desk = Board()
    fd.run(desk, True, False, now=early, ping_on=True)
    assert not [p for p in desk.posted if p[1].endswith("/comments")]
    desk = Board()
    body, _ = fd.run(desk, True, False, now=datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc), ping_on=True)  # 10:05 PM
    notes = [b["body"] for m, p, b in desk.posted if p.endswith("/issues/407/comments")]
    assert len(notes) == 1 and notes[0].startswith(fd.NOTE_MARK) and "@connabyss, one thing needs you tonight" in notes[0]
    assert "bite issue 9" in notes[0] and team.lint(BOT, notes[0]) == []  # the note passes its own check
    # the next pass the same night sends nothing more
    state = fd.STATE_RE.search(body).group(1)
    again = Board()
    again.board_issue = lambda: {"number": 407, "html_url": "u", "title": fd.TITLE, "state": "closed",
                                 "body": f"<!-- front-desk-state {state} -->"}
    fd.run(again, True, False, now=datetime(2026, 12, 12, 4, 5, tzinfo=timezone.utc), ping_on=True)
    assert not [p for p in again.posted if p[1].endswith("/comments")]


def test_a_night_with_nothing_for_ch_sends_nothing():
    # bite 380, 12-11: "@connabyss Nothing needs you tonight" buzzed his phone for nothing
    desk = Board(rows_for_ch=False)
    fd.run(desk, True, False, now=datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc), ping_on=True)
    assert not [p for p in desk.posted if p[1].endswith("/comments")]


def test_until_manager_ping_is_on_the_note_only_shows_on_the_board():
    desk = Board()
    body, _ = fd.run(desk, True, False, now=datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc), ping_on=False)
    assert not [p for p in desk.posted if p[1].endswith("/comments")]
    assert "Tonight's note to CH (practice: not sent yet)" in body and "@connabyss" not in body
    patch = [b for m, p, b in desk.posted if m == "PATCH"][0]
    assert patch["title"] == fd.TITLE  # the old "Front desk" board is renamed in place


def test_every_check_in_the_mistakes_file_is_a_real_test():
    text = (ROOT / "team" / "MISTAKES.md").read_text(encoding="utf-8")
    named = set()
    for line in text.splitlines():
        if line.startswith("| 20"):
            named |= set(re_findall(r"`(test_\w+)`", line.rsplit("|", 2)[-2]))
    assert len(named) >= 10
    tests = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "tests").glob("test_*.py"))
    missing = sorted(n for n in named if f"def {n}(" not in tests)
    assert missing == []


def re_findall(pattern, text):
    import re
    return re.findall(pattern, text)


def test_many_posts_with_one_mistake_are_one_row_with_a_count():
    # first live read, 12-11: 25 old Night Clerk notes all said "ledger"
    posts = [comment(n, "**Night Clerk** · ledger entry for `abc`", login="night-clerk-bite[bot]", mins=60 + n)
             for n in range(25)]

    class Fake(fd.Desk):
        def pages(self, path, cap=None, strict=False):
            return posts if "since=" in path else []

        def issue_at(self, repo, n):
            return {"state": "open", "user": "connabyss", "assignees": [], "pull_request": True}

    rows = Fake(None).slips([{"name": "bite", "full_name": "connabyss/bite"}], NOW)
    assert len(rows) == 1 and rows[0][0] == "night-clerk-bite posts"
    assert rows[0][2].startswith("25 posts in the last day use words a stranger can't know") and "ledger" in rows[0][2]
    assert rows[0][1].endswith("/pull/0#issuecomment-060")  # the newest


def test_the_log_counts_new_rows_not_the_net_change():
    old = "".join(json.dumps(r(f"old{i}", when=NOW - timedelta(days=8))) + "\n" for i in range(2))
    assert team.append(FakeGitHub(text=old), [r("new")], NOW) == 1


def test_real_rows_that_only_ch_can_do_reach_the_note_and_claudes_work_does_not():
    # CodeRabbit on bite 424: the note must come from the real producers, not a made-up row
    class Fake(fd.Desk):
        def search(self, q):
            if "is:pr" in q:
                return [{"number": 5, "html_url": "https://github.com/connabyss/trawl/pull/5",
                         "repository_url": "https://api.github.com/repos/connabyss/trawl"}]
            return [{"number": 9, "title": "Approve the PC deploy", "html_url": "https://github.com/connabyss/bite/issues/9",
                     "repository_url": "https://api.github.com/repos/connabyss/bite", "user": {"login": BOT},
                     "assignees": [{"login": "connabyss"}], "labels": [], "created_at": "2026-12-11T20:00:00Z",
                     "body": "The PC copy needs CH: only you can type the OK on the PC."}]

        def call(self, method, path, body=None):
            if path.endswith("/pulls/5"):
                return {"head": {"sha": "abc"}, "user": {"login": "newcomer"}}
            if "/check-runs" in path:
                return {"check_runs": []}
            if "action_required" in path:
                return {"total_count": 1}
            return {}

    desk = Fake(None)
    rows = {"ci": desk.pr_ci(NOW), "robots": desk.robot_issues()}
    note = fd.daily_note(rows, "board")
    assert "trawl PR 5" in note and "bite issue 9" in note
    assert fd.daily_note({"ci": [("bite PR 1", "u", "red check: test. Owner: check-in")]}, "board") is None


def test_a_note_already_on_the_board_tonight_is_never_sent_twice():
    asked = []

    class Sent(Board):
        def pages(self, path, cap=None, strict=False):
            asked.append((path, strict))
            return [{"created_at": "2026-12-12T03:06:00Z", "body": fd.NOTE_MARK + "\nsent", "user": {"login": fd.NOTE_BY}}]

    desk = Sent()
    fd.run(desk, True, False, now=datetime(2026, 12, 12, 3, 30, tzinfo=timezone.utc), ping_on=True)
    assert not [p for p in desk.posted if p[1].endswith("/comments")]
    # tonight's comments only (a long board lists oldest first), and a cut-off list is "can't tell", not "not sent"
    assert asked == [("/repos/connabyss/bite/issues/407/comments?since=2026-12-11T05:00:00Z", True)]  # midnight in New York


def test_someone_elses_marker_on_the_board_doesnt_stop_the_note():
    # CodeRabbit on bite 424: anyone can comment on the board, so only the manager's own note counts
    class Fake(Board):
        def pages(self, path, cap=None, strict=False):
            return [{"created_at": "2026-12-12T03:06:00Z", "body": fd.NOTE_MARK, "user": {"login": "stranger"}}]

    desk = Fake()
    fd.run(desk, True, False, now=datetime(2026, 12, 12, 3, 30, tzinfo=timezone.utc), ping_on=True)
    assert len([p for p in desk.posted if p[1].endswith("/comments")]) == 1


def test_a_note_that_couldnt_go_out_is_tried_on_the_next_quick_pass():
    # CodeRabbit on bite 424: without this, a failed board read at 11 PM waited a whole day
    class Down(Board):
        def pages(self, path, cap=None, strict=False):
            raise fd.Incomplete("cut off")

    body, _ = fd.run(Down(), True, False, now=datetime(2026, 12, 12, 4, 0, tzinfo=timezone.utc), ping_on=True)
    state = fd.STATE_RE.search(body).group(1)
    assert '"note_retry": true' in state and '"noted"' not in state
    again = Board()
    again.board_issue = lambda: {"number": 407, "html_url": "u", "title": fd.TITLE, "state": "closed",
                                 "body": f"<!-- front-desk-state {state} -->"}
    fd.run(again, False, False, now=datetime(2026, 12, 12, 4, 10, tzinfo=timezone.utc), ping_on=True)  # a quick pass
    assert len([p for p in again.posted if p[1].endswith("/comments")]) == 1


def test_a_broken_line_in_the_log_never_stops_new_rows():
    old = "{broken\nnull\n[]\n" + json.dumps(r("old")) + "\n"
    gh = FakeGitHub(text=old)
    assert [x["link"] for x in team.read_log(gh)] == ["old"]
    assert team.append(gh, [r("new")], NOW) == 1
    assert [x["link"] for x in team.read_log(gh)] == ["old", "new"]


def test_a_failed_read_on_a_quiet_night_is_read_again_not_called_quiet():
    # CodeRabbit on bite 424: a failed read can hide the one row for CH
    class Patchy(Board):
        def robot_issues(self, fixer=None):
            self.errors.append("robot issues: HTTP 502")
            return []

    body, _ = fd.run(Patchy(), True, False, now=datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc), ping_on=True)
    state = fd.STATE_RE.search(body).group(1)
    assert '"note_retry": true' in state and '"noted"' not in state


def test_the_stranger_sweep_finds_the_renamed_board():
    sweep = load("stranger_sweep")
    assert fd.TITLE in sweep.BOARD_TITLES and fd.OLD_TITLES <= sweep.BOARD_TITLES


def test_the_note_is_live_unless_manager_ping_says_false(monkeypatch):
    # CH 12-11 "go live": the note goes out by default; MANAGER_PING=false is the way back to practice
    got = []
    monkeypatch.setattr(fd, "run", lambda *a, **k: got.append(k["ping_on"]))
    for value, live in ((None, True), ("", True), ("true", True), ("false", False), (" False ", False)):
        if value is None:
            monkeypatch.delenv("MANAGER_PING", raising=False)
        else:
            monkeypatch.setenv("MANAGER_PING", value)
        fd.main([])
        assert got[-1] is live, value


def test_the_boards_own_words_pass_the_post_check():
    # 12-11 live read: the board's last line still said "night shift ping", one of our in-house words
    line = fd.ch_load([("night-clerk-bite[bot]", "u")] * 2)
    assert team.jargon(line) == [] and "daily note" in line


def test_pull_requests_held_for_chs_ok_reach_the_note():
    # coordinator 12-11: one robot pings CH, so the note must also carry what Night Clerk's 10 PM ping held for him
    prs = {5: ("newcomer", [{"filename": ".github/workflows/x.yml"}], []),  # a newcomer's change to the robots
           6: ("connabyss", [{"filename": ".github/workflows/x.yml"}], []),  # ours: check-in merges it
           7: ("connabyss", [{"filename": "pyproject.toml", "patch": '-version = "1.0.13"\n+version = "1.0.14"'}], []),
           8: ("newcomer", [{"filename": "README.md"}], [{"name": "do not merge"}]),
           9: ("newcomer", [{"filename": "README.md"}], []),
           10: ("connabyss", [{"filename": ".github/x.yml"},  # ours, but a release: the version still counts
                              {"filename": "pyproject.toml", "patch": '+version = "2.0.0"'}], []),
           11: ("newcomer", [{"filename": ".github/[click](https://x.test)@someone.yml"}], [])}

    class Fake(fd.Desk):
        def search(self, q):
            return [{"number": n, "html_url": f"https://github.com/connabyss/bite/pull/{n}",
                     "repository_url": "https://api.github.com/repos/connabyss/bite"} for n in prs]

        def call(self, method, path, body=None):
            n = int(re.search(r"/pulls/(\d+)", path).group(1)) if "/pulls/" in path else 0
            if path.endswith(f"/pulls/{n}"):
                who, _files, labels = prs[n]
                return {"head": {"sha": f"s{n}"}, "user": {"login": who}, "labels": labels, "draft": False}
            if "/check-runs" in path:
                return {"check_runs": []}
            return {"total_count": 0}

        def pages(self, path, cap=5, strict=False):
            return prs[int(re.search(r"/pulls/(\d+)/files", path).group(1))][1]

    rows = Fake(None).pr_ci(NOW)
    held = {r[0] for r in rows if r[2].endswith("Owner: CH (only he can OK it)")}
    assert held == {"bite PR 5", "bite PR 7", "bite PR 8", "bite PR 10", "bite PR 11"}
    eleven = next(r[2] for r in rows if r[0] == "bite PR 11")
    assert "@" not in eleven.replace("Owner", "") and "](" not in eleven  # a file name is never a link or a mention
    note = fd.daily_note({"ci": rows}, "board")
    assert "bite PR 5" in note and "bite PR 6" not in note and "bite PR 9" not in note
    assert team.lint(BOT, note) == []


def test_a_failed_file_read_keeps_the_checks_already_read():
    # CodeRabbit on bite 426: the new file lookup must not drop a CI approval it already found
    class Fake(fd.Desk):
        def search(self, q):
            return [{"number": 5, "html_url": "https://github.com/connabyss/bite/pull/5",
                     "repository_url": "https://api.github.com/repos/connabyss/bite"}]

        def call(self, method, path, body=None):
            if path.endswith("/pulls/5"):
                return {"head": {"sha": "s"}, "user": {"login": "newcomer"}, "labels": []}
            if "/check-runs" in path:
                return {"check_runs": []}
            return {"total_count": 1}

        def pages(self, path, cap=5, strict=False):
            raise urllib.error.URLError("down")

    desk = Fake(None)
    rows = desk.pr_ci(NOW)
    assert [r[0] for r in rows] == ["bite PR 5"] and "approve the run" in rows[0][2]
    assert desk.errors and "files" in desk.errors[0]


def test_a_robot_issue_only_ch_can_decide_reaches_the_note_after_6_hours():
    # CodeRabbit on bite 426: Night Clerk's retired ping also brought old robot issues about deploys or secrets
    def issue(n, title, hours):
        return {"number": n, "title": title, "html_url": f"https://github.com/connabyss/bite/issues/{n}",
                "repository_url": "https://api.github.com/repos/connabyss/bite", "user": {"login": BOT},
                "assignees": [], "labels": [], "body": "",
                "created_at": team.stamp(datetime.now(timezone.utc) - timedelta(hours=hours))}

    class Fake(fd.Desk):
        def search(self, q):
            return [issue(1, "Deploy needs permission", 7), issue(2, "Deploy needs permission", 2),
                    issue(3, "Fix the flaky test", 30)]

    note = fd.daily_note({"robots": Fake(None).robot_issues()}, "board")
    assert "bite issue 1" in note and "bite issue 2" not in note and "bite issue 3" not in note
    assert team.lint(BOT, note) == []


def test_a_newcomers_website_pull_request_is_chs():
    # the website goes live on merge, so Night Clerk always held a stranger's site PR for CH
    class Fake(fd.Desk):
        def search(self, q):
            return [{"number": 50, "html_url": "https://github.com/connabyss/connabyss.github.io/pull/50",
                     "repository_url": "https://api.github.com/repos/connabyss/connabyss.github.io"}]

        def call(self, method, path, body=None):
            if path.endswith("/pulls/50"):
                return {"head": {"sha": "s"}, "user": {"login": "newcomer"}, "labels": []}
            return {"check_runs": []} if "/check-runs" in path else {"total_count": 0}

        def pages(self, path, cap=5, strict=False):
            return [{"filename": "index.html"}]

    rows = Fake(None).pr_ci(NOW)
    assert rows and "website repo" in rows[0][2] and rows[0][2].endswith("Owner: CH (only he can OK it)")
