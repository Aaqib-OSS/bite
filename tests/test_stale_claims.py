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


if __name__ == "__main__":
    import inspect
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            mp = _Patch()
            fn(mp) if inspect.signature(fn).parameters else fn()
            for obj, attr, old in reversed(mp.undo):
                setattr(obj, attr, old)
            print("ok", name)


def test_the_footer_names_the_robot_a_stranger_can_find():
    # 12-11: the stale-claims workflow became the Greeter, so the old name would point at nothing
    assert "stale-claims workflow" not in sc.FOOTER and "greeter" in sc.FOOTER
