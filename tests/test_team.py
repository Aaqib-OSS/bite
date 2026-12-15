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
    # so is a bare file path (12-15, a Siege reply named siege/check.py), but the word on its own still counts
    assert team.jargon("The engine is forever.js; the second checker is siege/check.py, plain Python.") == []
    assert team.jargon("The second checker is in the siege folder.") == ["siege"]
    assert team.jargon("The siege/checker is broken.") == ["siege"]  # no file extension: still prose
    assert team.jargon("Run /siege/check.py or ~/siege/check.py.") == []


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
    assert len(notes) == 1 and notes[0].startswith(fd.NOTE_MARK) and "One thing needs you tonight" in notes[0]  # no @ in public (12-13)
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


def test_the_public_board_note_never_mentions_ch():
    # 12-13, CH's Mentioned list: bite 407's "@connabyss, one thing needs you tonight" sat among robot pings. A
    # public comment never @s him; the room note (its own issue, assigned to him) is what reaches his phone
    desk = Board()
    fd.run(desk, True, False, now=datetime(2026, 12, 12, 3, 30, tzinfo=timezone.utc), ping_on=True)
    (note,) = [p[2]["body"] for p in desk.posted if p[1].endswith("/comments")]
    assert "@connabyss" not in note and "One thing needs you tonight" in note and fd.NOTE_MARK in note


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
        fd.main(["--dry"])  # with no robot room, only a dry run reaches run() (CH 12-14: never fall back to public)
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



def test_a_hold_with_a_waits_until_date_is_parked_not_chs_until_that_day():
    # CH 12-12 "what is supposedly waiting on me": connabyss PR 81 waits on purpose until Dec 17, yet counted For CH
    body = "Waits for the kit repo. <!-- waits-until: 2026-12-17 -->"

    class Fake(fd.Desk):
        def search(self, q):
            return [{"number": n, "html_url": f"https://github.com/connabyss/bite/pull/{n}",
                     "repository_url": "https://api.github.com/repos/connabyss/bite"} for n in (1, 2)]

        def call(self, method, path, body_=None):
            n = int(re.search(r"/pulls/(\d+)", path).group(1)) if "/pulls/" in path else 0
            if path.endswith(f"/pulls/{n}"):
                return {"head": {"sha": f"s{n}"}, "user": {"login": "connabyss"}, "labels": [{"name": "hold"}],
                        "draft": False, "body": body if n == 1 else "no date here"}
            if "/check-runs" in path:
                return {"check_runs": []}
            return {"total_count": 0}

        def pages(self, path, cap=5, strict=False):
            return []

    rows = Fake(None).pr_ci(NOW)
    whose = {r[0]: fd.split_owner(r[2])[1] for r in rows}
    assert whose == {"bite PR 1": "nobody yet", "bite PR 2": "CH"}  # an undated hold still counts for CH
    assert "waits on purpose until 2026-12-17" in dict((r[0], r[2]) for r in rows)["bite PR 1"]
    head = next(ln for ln in fd.render({"ci": rows}, {}, NOW).splitlines() if "on the to-do list" in ln)
    assert "(1 for CH, 1 parked on purpose, the rest" in head  # a parked row is nobody's work, not Claude's
    named = [("trawl PR 3", "u", "red check: test. Owner: nobody123, with a hint from check-in")]
    assert "parked" not in fd.render({"ci": named}, {}, NOW)  # a contributor's name is never "parked"
    later = Fake(None).pr_ci(datetime(2026, 12, 17, 1, tzinfo=timezone.utc))
    assert {fd.split_owner(r[2])[1] for r in later} == {"CH"}  # on the day, it comes back to CH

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


def moved(public):
    """The public board after the first room pass: it says it moved (tonight's note waits for that)."""
    public.board_issue = lambda: {"number": 407, "html_url": "https://github.com/connabyss/bite/issues/407",
                                  "title": fd.TITLE, "state": "closed", "body": fd.MOVED}
    return public


class Room(Board):
    """The private robot room, reached with the bots app's token: its own board, no note yet tonight."""

    def __init__(self, board=None, notes=()):
        super().__init__()
        self.board, self.notes = board, list(notes)

    def room_board(self):
        return self.board

    def pages(self, path, cap=None, strict=False):
        return self.notes if path.startswith(f"/repos/{fd.ROOM}/issues?state=all&since=") else []


def test_the_board_and_tonights_note_move_to_the_private_room():
    # CH 12-12: robots stop talking in public; the board and his note live in a room only he and Claude can see
    public, room = Board(), Room()
    room.call = lambda method, path, body=None: (room.posted.append((method, path, body)) or {
        "number": 1, "html_url": "r", "assignees": [{"login": x} for x in (body or {}).get("assignees", [])]})
    body, _ = fd.run(public, True, False, now=datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc), ping_on=True, room=room)
    made = [(p, b) for m, p, b in room.posted if m == "POST"]
    assert (f"/repos/{fd.ROOM}/issues", {"title": fd.ROOM_TITLE, "body": body}) in made  # the board, left open
    assert not [b for p, b in made if b.get("assignees")]  # tonight's note waits until the public board says moved
    # the office picture is the one public write by design (CH 12-12: it loads on his phone), on the team branch
    assert [p for p in public.posted if p[0] != "GET" and "/contents/office/" not in p[1]] == [
        ("PATCH", "/repos/connabyss/bite/issues/407", {"body": fd.MOVED, "state": "closed"})]
    public, room = moved(Board()), Room()
    room.call = lambda method, path, body=None: (room.posted.append((method, path, body)) or {
        "number": 1, "html_url": "r", "assignees": [{"login": x} for x in (body or {}).get("assignees", [])]})
    fd.run(public, True, False, now=datetime(2026, 12, 12, 3, 15, tzinfo=timezone.utc), ping_on=True, room=room)
    made = [(p, b) for m, p, b in room.posted if m == "POST"]
    note = [b for p, b in made if b.get("assignees")]
    assert len(note) == 1 and not [p for p, b in made if p.endswith("/assignees")]  # GitHub took the assignee
    assert note[0]["assignees"] == ["connabyss"] and "@connabyss" not in note[0]["body"]
    assert note[0]["title"] == "Tonight: one thing needs you" and "bite issue 9" in note[0]["body"]
    assert "One thing needs you tonight" in note[0]["body"] and f"https://github.com/{fd.ROOM}/issues" in note[0]["body"]
    assert not [p for p in public.posted if p[0] != "GET" and "/contents/office/" not in p[1]]  # nothing new in public
    assert team.lint(BOT, fd.MOVED) == []


def test_tonights_note_in_the_room_is_never_sent_twice():
    day_note = {"body": fd.NOTE_MARK + " x", "user": {"login": fd.ROOM_BY}, "created_at": "2026-12-12T03:06:00Z"}
    room = Room(board={"number": 1, "html_url": "r", "title": fd.ROOM_TITLE, "state": "open", "body": fd.MARK},
                notes=[day_note])
    fd.run(Board(), True, False, now=datetime(2026, 12, 12, 3, 30, tzinfo=timezone.utc), ping_on=True, room=room)
    assert not [b for m, p, b in room.posted if m == "POST"]


def test_without_the_room_the_board_stays_where_it_was():
    desk = Board()
    fd.run(desk, True, False, now=datetime(2026, 12, 11, 20, 0, tzinfo=timezone.utc), ping_on=True, room=None)
    assert [p for m, p, b in desk.posted if m == "PATCH"] == ["/repos/connabyss/bite/issues/407"]


def test_a_note_github_left_unassigned_gets_ch_assigned_on_the_same_issue():
    public, room = moved(Board()), Room()
    room.call = lambda method, path, body=None: (room.posted.append((method, path, body)) or {
        "number": 5, "html_url": "r", "assignees": []})
    fd.run(public, True, False, now=datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc), ping_on=True, room=room)
    assert ("POST", f"/repos/{fd.ROOM}/issues/5/assignees", {"assignees": ["connabyss"]}) in room.posted
    assert len([p for m, p, b in room.posted if m == "POST" and p == f"/repos/{fd.ROOM}/issues"]) == 1  # the note


def test_once_the_board_moved_a_run_without_the_room_writes_nothing_in_public(capsys):
    public = Board()
    public.board_issue = lambda: {"number": 407, "body": fd.MOVED, "state": "closed", "title": fd.TITLE}
    body, ring = fd.run(public, True, False, now=datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc), ping_on=True)
    assert (body, ring) == ("", []) and not [p for p in public.posted if p[0] != "GET"]
    assert "moved" in capsys.readouterr().out


def test_the_room_board_is_never_printed_in_the_public_log(capsys):
    public, room = Board(), Room()
    room.call = lambda method, path, body=None: (room.posted.append((method, path, body)) or {
        "number": 1, "html_url": "r", "assignees": [{"login": "connabyss"}]})
    body, _ = fd.run(public, True, False, now=datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc), ping_on=True, room=room)
    out = capsys.readouterr().out
    assert body and body not in out and "bite issue 9" not in out


def test_team_loads_on_its_own_with_a_clean_import_path():
    import subprocess
    import sys
    code = ("import importlib.util, sys; sys.path = [p for p in sys.path if not p.endswith('.github')]; "
            "s = importlib.util.spec_from_file_location('team', sys.argv[1]); m = importlib.util.module_from_spec(s); "
            "s.loader.exec_module(m); print('ok')")
    got = subprocess.run([sys.executable, "-I", "-c", code, str(ROOT / ".github" / "team.py")], capture_output=True,
                         text=True)
    assert got.stdout.strip() == "ok", got.stderr


def test_a_failed_assignment_on_tonights_note_is_retried_on_the_same_issue():
    # CodeRabbit on bite PR 437: the note went out unassigned, the assignment failed, and no later pass fixed it
    import urllib.error
    public, room = moved(Board()), Room()

    def flaky(method, path, body=None):
        room.posted.append((method, path, body))
        if path.endswith("/assignees"):
            raise urllib.error.URLError("HTTP 502")
        return {"number": 5, "html_url": "r", "assignees": []}
    room.call = flaky
    body, _ = fd.run(public, True, False, now=datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc), ping_on=True, room=room)
    assert '"note_assign": 5' in body
    again = Room(board={"number": 1, "html_url": "r", "title": fd.ROOM_TITLE, "state": "open", "body": body})
    again.call = lambda method, path, body=None: again.posted.append((method, path, body)) or {"number": 1}
    later, _ = fd.run(moved(Board()), True, False, now=datetime(2026, 12, 12, 3, 20, tzinfo=timezone.utc), ping_on=True,
                      room=again)
    assert ("POST", f"/repos/{fd.ROOM}/issues/5/assignees", {"assignees": ["connabyss"]}) in again.posted
    assert not [p for m, p, b in again.posted if m == "POST" and p == f"/repos/{fd.ROOM}/issues"]  # no second note
    assert "note_assign" not in later


def test_an_unreadable_public_board_holds_the_first_room_note():
    # CodeRabbit on bite PR 437: tonight's note may already be on the public board; a failed read isn't "no note"
    public, room = Board(), Room()

    def broken():
        raise OSError("HTTP 502")
    public.board_issue = broken
    room.call = lambda method, path, body=None: (room.posted.append((method, path, body)) or {
        "number": 1, "html_url": "r", "assignees": [{"login": "connabyss"}]})
    body, _ = fd.run(public, True, False, now=datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc), ping_on=True, room=room)
    assert not [b for m, p, b in room.posted if m == "POST" and (b or {}).get("assignees")]
    assert '"note_retry": true' in body


def test_a_missed_job_inside_a_busy_robot_stays_on_the_board_beside_the_office():
    # CodeRabbit on bite PR 437: the office lists late workflows, not a skipped job inside one that still runs
    class Late(Room):
        def overdue(self, repos, now, crons, nudge=None):
            return [("bite Greeter stale-claims", "u", f"the \"Greeter\" robot's stale-claims{fd.SLOT_MISS}1 day"),
                    ("bite Docs", "d", "the \"Docs\" robot last ran 3 days ago")], [], crons
    public, room = Late(), Room()
    room.call = lambda method, path, body=None: (room.posted.append((method, path, body)) or {
        "number": 1, "html_url": "r", "assignees": [{"login": "connabyss"}]})
    body, _ = fd.run(public, True, False, now=datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc), ping_on=True, room=room)
    table = body.split("<!-- front-desk-state")[0]
    assert "stale-claims job hasn't run" in table and "last ran 3 days ago" not in table


def test_the_doorbell_rings_in_the_room_and_links_the_rooms_board(capsys):
    # 12-12 (CH: "when would those have been addressed"): the bell never rang (no doorbell, FRONT_DESK_RING unset).
    # It lives in the private room now, so a ring adds nothing public and may link the room's own board.
    now = datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc)

    class Ringing(Board):
        def waiting(self, now_, cache):
            return {"bite PR 5": (("bite PR 5", "u", "amy has waited 2 h"), now - timedelta(hours=2))}, {}

        def doorbell(self, home=fd.HOME):
            self.public_bell = True
            return None  # no public doorbell: the ring stays due

    class RoomBell(Room):
        def doorbell(self, home=fd.HOME):
            self.bell_home = home
            return 3

        def ring(self, pr, lines, board_url, home=fd.HOME):
            self.rang = (home, pr, board_url, lines)
    public, room = moved(Ringing()), RoomBell(board={"number": 1, "html_url": f"https://github.com/{fd.ROOM}/issues/1",
                                                     "title": fd.ROOM_TITLE, "state": "open", "body": ""})
    room.call = lambda method, path, body=None: room.posted.append((method, path, body)) or {"number": 1}
    fd.run(public, True, False, now=now, ring_on=True, ping_on=False, room=room, bell=room)
    assert room.bell_home == fd.ROOM and room.rang[:3] == (fd.ROOM, 3, f"https://github.com/{fd.ROOM}/issues/1")
    assert "bite PR 5" in room.rang[3][0] and not getattr(public, "public_bell", False)
    out = capsys.readouterr().out  # the job log is public: a room ring prints a count, never who waits
    assert "rang the room's doorbell for 1 wait(s)" in out and "bite PR 5" not in out
    # CodeRabbit on PRs 448-450: without the bell's own token a room run never rings in public (the board's token
    # can't read pull requests either), and a ring that went nowhere stays due for the next pass
    public2, room2 = moved(Ringing()), RoomBell(board={"number": 1, "html_url": f"https://github.com/{fd.ROOM}/issues/1",
                                                       "title": fd.ROOM_TITLE, "state": "open", "body": ""})
    room2.call = lambda method, path, body=None: room2.posted.append((method, path, body)) or {"number": 1}
    fd.run(public2, True, False, now=now, ring_on=True, ping_on=False, room=room2)
    assert not getattr(public2, "public_bell", False) and not hasattr(room2, "rang")
    board = [b for m, p, b in room2.posted if m == "PATCH" and p.endswith("/issues/1")]
    state = fd.unpack_state(fd.STATE_RE.findall(board[-1]["body"])[0]) if board else {}
    assert all(times == [] for times in state.get("rung", {}).values())  # not counted as rung
    # and a bell whose own lookup fails says so on the board, not just in its own client
    class BrokenBell(RoomBell):
        def doorbell(self, home=fd.HOME):
            raise OSError("pull list unreadable")
    public3, room3 = moved(Ringing()), RoomBell(board={"number": 1, "html_url": f"https://github.com/{fd.ROOM}/issues/1",
                                                       "title": fd.ROOM_TITLE, "state": "open", "body": ""})
    room3.call = lambda method, path, body=None: room3.posted.append((method, path, body)) or {"number": 1}
    bell3 = BrokenBell(board=None)
    bell3.errors = []
    fd.run(public3, True, False, now=now, ring_on=True, ping_on=False, room=room3, bell=bell3)
    board3 = [b for m, p, b in room3.posted if m == "PATCH" and p.endswith("/issues/1")]
    assert "couldn't read everything" in board3[-1]["body"]


def test_tonights_public_comments_count_even_after_the_board_moved():
    # CodeRabbit on bite PR 437: a note sent in public before the move, then a failed read, then the move: the
    # retry must still see it and not send a second note in the room
    public, room = moved(Board()), Room()
    public.sent_today = lambda number, day: True
    room.call = lambda method, path, body=None: (room.posted.append((method, path, body)) or {
        "number": 1, "html_url": "r", "assignees": [{"login": "connabyss"}]})
    fd.run(public, True, False, now=datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc), ping_on=True, room=room)
    assert not [b for m, p, b in room.posted if m == "POST" and (b or {}).get("assignees")]


def test_a_quick_pass_keeps_the_last_full_pass_unsure_when_it_couldnt_read_everything():
    # CodeRabbit on bite PR 437: a failed robot-issues read at noon, then a quick pass reusing its empty list,
    # showed For CH: 0 and an all-clear picture
    class Broken(Board):
        def robot_issues(self, fixer=None):
            raise OSError("HTTP 502")
    room = Room()
    room.call = lambda method, path, body=None: room.posted.append((method, path, body)) or {"number": 1}
    noon = datetime(2026, 12, 11, 17, 0, tzinfo=timezone.utc)
    body, _ = fd.run(moved(Broken()), True, False, now=noon, ping_on=False, room=room)
    assert "**For CH: ?**" in body
    again = Room(board={"number": 1, "html_url": "r", "title": fd.ROOM_TITLE, "state": "open", "body": body})
    again.call = lambda method, path, body=None: again.posted.append((method, path, body)) or {"number": 1}
    quick, _ = fd.run(moved(Board(rows_for_ch=False)), False, False, now=noon + timedelta(minutes=10), ping_on=False,
                      room=again)
    assert "**For CH: ?**" in quick


def test_main_uses_the_room_token_for_the_room_and_falls_back_to_the_bots_token(monkeypatch):
    # CodeRabbit on bite PR 437: only the room token may store the office picture; nothing tested main() picks it
    made = []

    class Fake:
        def __init__(self, token, repo=None):
            made.append((token, repo))

        def safely(self, what, fn, default):
            return default
    monkeypatch.setattr(fd, "Desk", Fake)
    monkeypatch.setattr(fd, "run", lambda *a, **k: None)
    monkeypatch.setattr(fd.cd, "GitHub", lambda *a: None)
    for room_token, want in (("room-t", "room-t"), ("", "fix-t")):
        made.clear()
        monkeypatch.setenv("FIX_TOKEN", "fix-t")
        monkeypatch.setenv("ROOM_TOKEN", room_token)
        fd.main([])
        assert (want, fd.ROOM) in made


def test_a_failed_open_pr_search_clears_on_the_next_quick_pass():
    # CodeRabbit on bite PR 437: the open-PR search runs every pass, so its failure isn't carried to quick passes
    class Flaky(Board):
        def pr_ci(self, now):
            raise OSError("HTTP 502")
    room = Room()
    room.call = lambda method, path, body=None: room.posted.append((method, path, body)) or {"number": 1}
    noon = datetime(2026, 12, 11, 17, 0, tzinfo=timezone.utc)
    body, _ = fd.run(moved(Flaky(rows_for_ch=False)), True, False, now=noon, ping_on=False, room=room)
    assert "**For CH: ?**" in body
    again = Room(board={"number": 1, "html_url": "r", "title": fd.ROOM_TITLE, "state": "open", "body": body})
    again.call = lambda method, path, body=None: again.posted.append((method, path, body)) or {"number": 1}
    quick, _ = fd.run(moved(Board(rows_for_ch=False)), False, False, now=noon + timedelta(minutes=10), ping_on=False, room=again)
    assert "**For CH: ?**" not in quick and "couldn't read" not in quick.split("<!-- front-desk-state")[0]


def test_no_ring_when_the_board_that_remembers_rings_cant_be_read():
    # CodeRabbit on bite PR 437: a failed room board read looked like "never rung", so each pass could ring again
    now = datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc)

    class Ringing(Board):
        rang = None

        def waiting(self, now_, cache):
            return {"bite PR 5": (("bite PR 5", "u", "amy has waited 2 h"), now - timedelta(hours=2))}, {}

        def doorbell(self):
            return 77

        def ring(self, pr, lines, board_url):
            self.rang = board_url
    room = Room()

    def broken():
        raise OSError("HTTP 502")
    room.room_board = broken
    room.call = lambda method, path, body=None: room.posted.append((method, path, body)) or {"number": 1}
    public = moved(Ringing())
    fd.run(public, True, False, now=now, ring_on=True, ping_on=False, room=room)
    assert public.rang is None


def test_a_board_that_couldnt_be_looked_up_is_never_printed_in_the_public_log(capsys):
    # CodeRabbit on bite PR 437: after the move, no room and a failed public lookup printed the board in public
    public = Board()

    def broken():
        raise OSError("HTTP 502")
    public.board_issue = broken
    body, _ = fd.run(public, True, False, now=datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc), ping_on=False)
    out = capsys.readouterr().out
    assert body and "bite issue 9" in body and "bite issue 9" not in out and fd.STATE_RE.search(out) is None


def test_the_rooms_first_board_waits_for_the_public_boards_history():
    # CodeRabbit on bite PR 437: no room board yet and an unread public board made a room board with no history
    public, room = Board(), Room()

    def broken():
        raise OSError("HTTP 502")
    public.board_issue = broken
    room.call = lambda method, path, body=None: room.posted.append((method, path, body)) or {"number": 1}
    fd.run(public, True, False, now=datetime(2026, 12, 11, 17, 0, tzinfo=timezone.utc), ping_on=False, room=room)
    assert not [p for m, p, b in room.posted if m == "POST" and p == f"/repos/{fd.ROOM}/issues"]


def test_a_missed_room_board_never_becomes_a_second_board_or_a_ring():
    # CodeRabbit on bite PR 437: the public board already points to the room, so a lookup that missed the room's
    # board must not open a second one; and with no board to remember rings, no ring either
    now = datetime(2026, 12, 12, 3, 5, tzinfo=timezone.utc)

    class Ringing(Board):
        rang = None

        def waiting(self, now_, cache):
            return {"bite PR 5": (("bite PR 5", "u", "amy has waited 2 h"), now - timedelta(hours=2))}, {}

        def doorbell(self):
            return 77

        def ring(self, pr, lines, board_url):
            self.rang = board_url
    public, room = moved(Ringing()), Room()
    room.call = lambda method, path, body=None: room.posted.append((method, path, body)) or {"number": 1}
    fd.run(public, True, False, now=now, ring_on=True, ping_on=False, room=room)
    assert not [p for m, p, b in room.posted if m == "POST" and p == f"/repos/{fd.ROOM}/issues"]
    assert public.rang is None
    gone = Ringing()  # and the same with the public board unreadable on a first move

    def broken():
        raise OSError("HTTP 502")
    gone.board_issue = broken
    fd.run(gone, True, False, now=now, ring_on=True, ping_on=False, room=Room())
    assert gone.rang is None


def test_the_room_board_is_looked_up_oldest_first_on_one_page():
    seen = []

    class Look(fd.Desk):
        def pages(self, path, cap=5, strict=False):
            seen.append((path, cap))
            return []
    Look(None, fd.ROOM).room_board()
    assert "sort=created&direction=asc" in seen[0][0] and seen[0][1] == 1


def test_the_doorbell_rings_unless_switched_off(monkeypatch):
    # 12-12: FRONT_DESK_RING was never set, so every ring was only logged; now it rings unless set to false
    got = []
    monkeypatch.setattr(fd, "run", lambda *a, **k: got.append(k["ring_on"]))
    for name in ("GITHUB_TOKEN", "FIX_TOKEN", "ROOM_TOKEN", "BELL_TOKEN", "NUDGE_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("FRONT_DESK_RING", raising=False)
    fd.main(["--dry"])  # with no robot room, only a dry run reaches run() (CH 12-14: never fall back to public)
    monkeypatch.setenv("FRONT_DESK_RING", "false")
    fd.main(["--dry"])
    assert got == [True, False]
