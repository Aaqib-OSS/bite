"""Offline checks for .github/stale_claims.py: made-up timelines, no network. Runs under pytest or on its own
(python3 tests/<this file>)."""
import datetime as dt
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "stale_claims", Path(__file__).resolve().parent.parent / ".github" / "stale_claims.py")
sc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sc)

ASSIGNED = {"event": "assigned", "assignee": {"login": "alice"}, "created_at": "2026-12-01T00:00:00Z"}
MARKER = "<!-- stale-claims:nudge:alice:2026-12-01 -->"


def at(day):
    return dt.datetime(2026, 12, day, 1, tzinfo=dt.timezone.utc)


def comment(who, day, body=MARKER):
    return {"event": "commented", "user": {"login": who}, "body": body, "created_at": f"2026-12-{day:02d}T00:00:00Z"}


def what(events, day):
    return sc.decide([ASSIGNED, *events], "alice", at(day))[0]


def test_quiet_claims_get_a_nudge_on_day_seven():
    assert what([], 7) is None
    assert what([], 8) == "nudge"


def test_a_nudge_on_day_seven_frees_the_claim_on_day_ten():
    assert what([comment(sc.BOT, 8)], 10) is None
    assert what([comment(sc.BOT, 8)], 11) == "free"


def test_a_marker_pasted_by_someone_else_is_not_a_nudge():
    assert what([comment("mallory", 2)], 12) == "nudge"


def test_a_late_nudge_still_gets_its_three_days():
    late = [comment(sc.BOT, 12)]
    assert what(late, 13) is None
    assert what(late, 14) is None
    assert what(late, 15) == "free"


def test_their_own_comment_or_pull_request_counts_as_progress():
    assert what([], 9) == "nudge"
    assert what([comment("alice", 5, "still on it")], 9) is None
    assert what([pr_event("2026-12-02")], 20) is None


def pr_event(opened, referenced="2026-12-02"):
    """A cross-reference from alice's open pull request: opened and referenced are dates, either month."""
    return {"event": "cross-referenced", "created_at": f"{referenced}T00:00:00Z",
            "source": {"issue": {"pull_request": {"url": "pr"}, "user": {"login": "alice"}, "state": "open",
                                 "created_at": f"{opened}T00:00:00Z"}}}


def test_a_pull_request_opened_before_this_claim_does_not_count():
    # Opened Nov 25, claim Dec 1, mentioned Dec 2: still an old pull request.
    assert what([pr_event("2026-11-25")], 20) == "nudge"


def test_a_pull_request_the_pr_desk_claimed_for_them_counts():
    # The desk assigns alice after her pull request (no. 7) is opened; its own note says so. That open pull
    # request is her claim, so no nudge and no release (CodeRabbit on trawl PR 169).
    old = pr_event("2026-11-25")
    old["source"]["issue"]["number"] = 7
    note = comment(sc.BOT, 1, "<!-- pr-desk:claim:7 --><!-- pr-desk:assigned -->\nTaken: @alice is fixing this in #7.")
    assert what([old, note], 20) is None
    assert what([old, comment("mallory", 1, "<!-- pr-desk:claim:7 -->")], 20) == "nudge"  # a pasted mark is not ours
    closed = pr_event("2026-11-25")
    closed["source"]["issue"].update(number=7, state="closed")
    assert what([closed, note], 20) == "nudge"  # closed unmerged: back to the normal rules


def fake_github(monkeypatch, timelines, labels=("good first issue",), assignees=("alice",)):
    """First timeline read gets timelines[0], the re-read right before acting gets timelines[1]. Returns the
    list of gh calls as (args, data)."""
    calls, reads = [], iter(timelines)
    issue = {"number": 1, "state": "open", "assignees": [{"login": a} for a in assignees],
             "labels": [{"name": n} for n in labels]}
    monkeypatch.setattr(sc, "pages", lambda path: list(next(reads)) if "timeline" in path else [issue])

    def gh(*args, data=None):
        calls.append((args, data))
        return issue if args == ("repos/x/y/issues/1",) else None
    monkeypatch.setattr(sc, "gh", gh)
    return calls


def test_a_comment_that_lands_just_before_the_release_saves_the_claim(monkeypatch):
    stale = [ASSIGNED, comment(sc.BOT, 8)]
    calls = fake_github(monkeypatch, [stale, stale + [comment("alice", 11, "on it!")]])
    assert sc.check("x/y", at(11), dry=False) == []
    assert not any("DELETE" in a for a, _ in calls)


def test_an_unchanged_stale_claim_is_freed(monkeypatch):
    stale = [ASSIGNED, comment(sc.BOT, 8)]
    calls = fake_github(monkeypatch, [stale, stale])
    assert sc.check("x/y", at(11), dry=False) == [(1, "free", "alice")]
    assert any("DELETE" in a for a, _ in calls)


def test_the_notice_names_whoever_is_still_on_it(monkeypatch):
    stale = [ASSIGNED, comment(sc.BOT, 8)]
    calls = fake_github(monkeypatch, [stale, stale], assignees=("alice", "bob"))
    assert sc.check("x/y", at(11), dry=False) == [(1, "free", "alice")]
    notice = [d["body"] for a, d in calls if d and "body" in d][-1]
    assert "@bob" in notice and "open to everyone" not in notice
    calls = fake_github(monkeypatch, [stale, stale])
    sc.check("x/y", at(11), dry=False)
    assert "open to everyone" in [d["body"] for a, d in calls if d and "body" in d][-1]


def test_no_release_once_the_starter_label_is_gone(monkeypatch):
    stale = [ASSIGNED, comment(sc.BOT, 8)]
    calls = fake_github(monkeypatch, [stale, stale], labels=())
    assert sc.check("x/y", at(11), dry=False) == []
    assert not any("DELETE" in a for a, _ in calls)


def test_the_footer_is_small_print_like_the_other_bots():
    # the welcome bot and Night Clerk sign off in <sub> small print; a "---" rule and italics looked like another bot
    assert sc.FOOTER.strip().startswith("<sub>") and sc.FOOTER.strip().endswith("</sub>") and "---" not in sc.FOOTER

class _Patch:
    """Just enough of pytest's monkeypatch for running this file on its own."""
    def __init__(self):
        self.undo = []

    def setattr(self, obj, name, value):
        self.undo.append((obj, name, getattr(obj, name)))
        setattr(obj, name, value)

    def setenv(self, key, value):
        import os
        self.undo.append((os.environ, key, os.environ.get(key)))
        os.environ[key] = value

    def delenv(self, key, raising=True):
        import os
        self.undo.append((os.environ, key, os.environ.get(key)))
        os.environ.pop(key, None)


def test_the_footer_names_the_robot_a_stranger_can_find():
    # 12-11: the stale-claims workflow became the Greeter, so the old name would point at nothing
    assert "stale-claims workflow" not in sc.FOOTER and "greeter" in sc.FOOTER




def test_an_older_pull_request_a_maintainer_assigned_them_for_counts_while_it_moves():
    # trawl PR 173: the desk posts no "Taken" note when a maintainer already assigned them, so an open pull request
    # opened before that assignment counts while it's still being worked on (updated since the claim)
    moving = pr_event("2026-11-25")
    moving["source"]["issue"]["updated_at"] = "2026-12-15T00:00:00Z"
    assert what([moving], 20) is None
    idle = pr_event("2026-11-25")
    idle["source"]["issue"]["updated_at"] = "2026-11-26T00:00:00Z"
    assert what([idle], 20) == "nudge"  # nothing since the claim: the normal rules


def test_a_maintainers_word_restarts_the_robots_clock():
    # 12-12 rule for every robot: no robot talks over a person. A maintainer wrote on day 6, so no nudge on day 8
    said = {"event": "commented", "actor": {"login": "connabyss", "type": "User"}, "author_association": "OWNER",
            "body": "How's it going? Happy to help", "created_at": "2026-12-06T00:00:00Z"}
    assert what([said], 8) is None
    assert what([said], 14) == "nudge"  # a week after the maintainer's word, the normal rules again
    bot = {**said, "actor": {"login": "github-actions[bot]", "type": "Bot"}, "author_association": "NONE"}
    assert what([bot], 8) == "nudge"  # a robot's comment is never a maintainer's word


def test_muted_robots_post_nothing_to_contributors_and_hand_the_list_to_a_person(monkeypatch):
    # 12-14 sweep: muted, the robot only wrote its plan in a log, so bite issue 312 sat locked for 11 days
    acted, handed = [], []
    monkeypatch.setenv("ROBOTS_QUIET", "true")
    monkeypatch.setenv("GITHUB_REPOSITORY", "x/y")
    monkeypatch.delenv("STARTER_SHELF_OFF", raising=False)
    monkeypatch.delenv("ROOM_TOKEN", raising=False)
    monkeypatch.setattr(sc, "check", lambda repo, now, dry, found: acted.append(dry) or found.append((5, "free", "al", 11))
                        or [(5, "free", "al")])
    monkeypatch.setattr(sc, "room_report", lambda repo, found: handed.append((repo, list(found))))
    sc.main()
    assert acted == [True] and handed == [("x/y", [(5, "free", "al", 11)])]  # nothing posted; the room gets it


def test_unmuted_robots_close_the_room_list_and_without_a_token_skip_it_only_when_nothing_waits(monkeypatch):
    handed = []
    monkeypatch.setenv("GITHUB_REPOSITORY", "x/y")
    monkeypatch.delenv("STARTER_SHELF_OFF", raising=False)
    monkeypatch.setattr(sc, "room_report", lambda repo, found: handed.append(list(found)))
    monkeypatch.setattr(sc, "check", lambda repo, now, dry, found: found.append((5, "nudge", "al", 8)) or [])
    monkeypatch.setenv("ROBOTS_QUIET", "false")
    monkeypatch.setenv("ROOM_TOKEN", "t")
    sc.main()
    assert handed == [[]]  # unmuted: the robot posted it itself, so the room list closes
    monkeypatch.delenv("ROOM_TOKEN")
    sc.main()
    assert handed == [[]]  # no token and nothing waits on a person: nothing to do, nothing goes red


def _room(issues=()):
    calls = []

    def call(*args, data=None):
        calls.append((args, data))
        if args[0].endswith("/labels"):
            raise RuntimeError("already_exists")
        return list(issues) if data is None and "-X" not in args else {"number": 9}
    return call, calls


def test_the_room_list_links_each_claim_and_never_pings_anyone():
    call, calls = _room()
    sc.room_report("x/y", [(312, "free", "ashwin", 11), (204, "nudge", "ashwin", 7)], call)
    made = [d for a, d in calls if a[0] == f"repos/{sc.file_issue.ROOM}/issues" and d]
    assert len(made) == 1 and made[0]["title"] == sc.REPORT_TITLE + " (y)"
    body = made[0]["body"]
    assert "https://github.com/x/y/issues/204" in body and "https://github.com/x/y/issues/312" in body
    assert "@" not in body and "`ashwin`" in body  # a private room can't reach them, and robots never ping
    assert "11 days" in body and sc.report_mark("x/y") in body
    assert sc.file_issue.WHO["maintainer"] in body
    assert not [a for a, d in calls if a[0].startswith("repos/x/y")]  # nothing touches the public repo


def test_the_room_list_is_rewritten_in_place_and_closes_only_its_own_repos_list():
    mine = {"number": 3, "body": sc.report_mark("x/y")}
    theirs = {"number": 4, "body": sc.report_mark("x/other")}
    call, calls = _room([theirs, mine])
    sc.room_report("x/y", [(1, "nudge", "al", 8)], call)
    assert [a[0] for a, d in calls if d] == [f"repos/{sc.file_issue.ROOM}/issues/3"]  # edited, not a second one
    call, calls = _room([theirs, mine])
    sc.room_report("x/y", [], call)
    closed = [a[0] for a, d in calls if d and d.get("state") == "closed"]
    assert closed == [f"repos/{sc.file_issue.ROOM}/issues/3"]


def test_with_something_to_report_and_no_room_token_the_run_goes_red(monkeypatch):
    monkeypatch.delenv("ROOM_TOKEN", raising=False)
    try:
        sc.room_report("x/y", [(1, "nudge", "al", 8)])
        raise AssertionError("must not pass quietly")
    except RuntimeError as e:
        assert "never filed in a public repo" in str(e)


def test_an_older_pull_request_counts_only_if_it_says_it_fixes_the_issue():
    # CodeRabbit on trawl PR 173: an old open pull request that only mentions the issue isn't working on it
    mention = pr_event("2026-11-25")
    mention["source"]["issue"].update(updated_at="2026-12-15T00:00:00Z", body="see #31 for context")
    fixing = pr_event("2026-11-25")
    fixing["source"]["issue"].update(updated_at="2026-12-15T00:00:00Z", body="Fixes #31")
    assert sc.decide([ASSIGNED, mention], "alice", at(20), number=31)[0] == "nudge"
    assert sc.decide([ASSIGNED, fixing], "alice", at(20), number=31)[0] is None



def test_the_release_pass_checks_the_fixing_reference_against_its_own_issue(monkeypatch):
    # check() must pass the issue's number on, or an old pull request that only mentions issue 1 keeps the claim
    mention = pr_event("2026-11-25")
    mention["source"]["issue"].update(updated_at="2026-12-10T00:00:00Z", body="see #1 for context")
    stale = [ASSIGNED, mention, comment(sc.BOT, 8)]
    calls = fake_github(monkeypatch, [stale, stale])
    assert sc.check("x/y", at(11), dry=False) == [(1, "free", "alice")]
    assert any("DELETE" in a for a, _ in calls)

if __name__ == "__main__":  # at the very end, so every test is collected
    import inspect
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            mp = _Patch()
            fn(mp) if inspect.signature(fn).parameters else fn()
            for obj, attr, old in reversed(mp.undo):
                if isinstance(obj, dict):  # an environment variable
                    obj.pop(attr, None) if old is None else obj.__setitem__(attr, old)
                else:
                    setattr(obj, attr, old)
            print("ok", name)
