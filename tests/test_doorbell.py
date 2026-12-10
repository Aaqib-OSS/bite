"""Offline checks for .github/doorbell.py: made-up timelines, no network. Runs under pytest or on its own
(python3 tests/<this file>)."""
import datetime as dt
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "doorbell", Path(__file__).resolve().parent.parent / ".github" / "doorbell.py")
db = importlib.util.module_from_spec(spec)
spec.loader.exec_module(db)

ME = "connabyss"
NOW = dt.datetime(2026, 12, 9, 12, tzinfo=dt.timezone.utc)


def ts(hour, day=9):
    return f"2026-12-{day:02d}T{hour:02d}:00:00Z"


def item(by="alice", hour=1, day=9, labeled=False, state="open", closed=None):
    return {"user": {"login": by, "type": "Bot" if by.endswith("[bot]") else "User"}, "created_at": ts(hour, day),
            "labels": [{"name": db.LABEL}] if labeled else [], "state": state, "closed_at": closed}


def said(who, hour, day=9):
    return {"event": "commented", "user": {"login": who, "type": "Bot" if who.endswith("[bot]") else "User"},
            "created_at": ts(hour, day)}


def what(it, events=()):
    return db.decide(it, list(events), ME, NOW)


def test_a_new_outside_issue_rings_and_my_reply_clears_it():
    assert what(item()) == "ring"
    assert what(item(labeled=True)) is None  # already ringing: nothing to do
    assert what(item(labeled=True), [said(ME, 2)]) == "clear"


def test_their_answer_to_my_reply_rings_again():
    assert what(item(), [said(ME, 2), said("alice", 3)]) == "ring"


def test_bots_and_my_own_items_stay_quiet():
    assert what(item(by=ME)) is None
    assert what(item(by="dependabot[bot]")) is None
    assert what(item(by=ME), [said("coderabbitai[bot]", 3)]) is None
    assert what(item(by=ME), [said("bob", 3)]) == "ring"  # a person commenting on my own issue still rings


def test_old_outside_activity_does_not_ring_but_an_old_bell_keeps_ringing():
    assert what(item(day=1)) is None
    assert what(item(day=1, labeled=True)) is None


def test_closing_or_merging_answers_it_but_a_later_comment_rings():
    closed = item(labeled=True, state="closed", closed=ts(5))
    assert what(closed) == "clear"
    assert what(item(state="closed", closed=ts(5)), [said("alice", 6)]) == "ring"
    assert what(item(by=ME, labeled=True, state="closed", closed=ts(5))) == "clear"  # nobody outside at all


def test_a_force_push_or_a_review_by_them_counts_and_a_mention_of_me_does_not():
    push = {"event": "head_ref_force_pushed", "actor": {"login": "alice", "type": "User"}, "created_at": ts(4)}
    review = {"event": "reviewed", "user": {"login": "bob", "type": "User"}, "submitted_at": ts(4)}
    mention = {"event": "mentioned", "actor": {"login": ME}, "created_at": ts(5)}
    assert what(item(), [said(ME, 2), push]) == "ring"
    assert what(item(), [said(ME, 2), review]) == "ring"
    assert what(item(labeled=True), [mention]) is None


def test_the_bell_going_on_is_not_me_acting_but_me_taking_it_off_is():
    on = {"event": "labeled", "actor": {"login": ME}, "label": {"name": db.LABEL}, "created_at": ts(2)}
    off = {"event": "unlabeled", "actor": {"login": ME}, "label": {"name": db.LABEL}, "created_at": ts(2)}
    other = {"event": "labeled", "actor": {"login": ME}, "label": {"name": "bug"}, "created_at": ts(2)}
    assert what(item(), [on]) == "ring"
    assert what(item(labeled=True), [off]) == "clear"
    assert what(item(labeled=True), [other]) == "clear"


def test_a_commit_date_never_counts_on_any_sweep():
    # a commit dated 1:15 (any date the committer likes), my reply at 1:05: clear at 1:11, 1:41 and later
    future = {"event": "committed", "committer": {"date": "2026-12-09T01:15:00Z"}}
    reply = dict(said(ME, 1), created_at="2026-12-09T01:05:00Z")
    for later in ("01:11", "01:41", "11:00"):
        at = NOW.replace(hour=int(later[:2]), minute=int(later[3:]))
        assert db.decide(item(labeled=True), [future, reply], ME, at) == "clear"
    assert what(item(by=ME), [said(ME, 2), future]) is None  # a commit alone rings nothing


def test_a_comment_that_lands_just_before_the_clear_keeps_the_bell(monkeypatch):
    reads = []

    def pages(path):
        if "/timeline" in path:
            reads.append(path)
            return iter([said(ME, 2)] if len(reads) == 1 else [said(ME, 2), said("alice", 3)])
        return iter([dict(item(labeled=True), number=5)])

    calls = []

    def gh(*args, data=None):
        calls.append(args)
        if args[-1].endswith("/issues/5"):
            return dict(item(labeled=True), number=5)

    monkeypatch.setattr(db, "pages", pages)
    monkeypatch.setattr(db, "gh", gh)
    assert db.check("o/r", ME, NOW, dry=False) == []
    assert not [a for a in calls if "DELETE" in a]


def test_a_failed_label_change_is_reported_not_counted_as_done(monkeypatch):
    import subprocess
    fresh = dict(item(), number=7)
    gone = dict(item(labeled=True), number=8)
    stuck = dict(item(labeled=True), number=9)
    reply = [said(ME, 2)]
    timelines = {7: [], 8: reply, 9: reply}

    def pages(path):
        if "/timeline" in path:
            return iter(timelines[int(path.split("/issues/")[1].split("/")[0])])
        return iter([fresh, gone, stuck])

    def gh(*args, data=None):
        path = args[-1]
        if path.endswith(("/8", "/9")):
            return stuck
        if path.endswith("/7/labels"):
            raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 403: Resource not accessible")
        if "/8/labels/" in path:
            raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 404: Label does not exist")
        if "/9/labels/" in path:
            raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 502: Bad gateway")

    monkeypatch.setattr(db, "pages", pages)
    monkeypatch.setattr(db, "gh", gh)
    done = {n: w for n, w, _ in db.check("o/r", ME, NOW, dry=False)}
    assert done == {7: "failed to ring", 8: "clear", 9: "failed to clear"}


def test_one_item_that_cannot_be_read_does_not_stop_the_sweep(monkeypatch):
    import subprocess
    broken, fine = dict(item(), number=3), dict(item(), number=4)

    def pages(path):
        if "/3/timeline" in path:
            raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 502")
        return iter([] if "/timeline" in path else [broken, fine])

    rang = []
    monkeypatch.setattr(db, "pages", pages)
    monkeypatch.setattr(db, "gh", lambda *a, data=None: rang.append(a[-1]))
    done = {n: w for n, w, _ in db.check("o/r", ME, NOW, dry=False)}
    assert done == {3: "failed to read", 4: "ring"}
    assert rang == ["repos/o/r/issues/4/labels"]


def test_a_title_cannot_add_its_own_links_to_the_summary():
    assert db.plain("[click](https://evil) <b>hi</b>") == "\\[click\\]\\(https://evil\\) \\<b\\>hi\\</b\\>"



def test_a_sweep_reads_only_the_timeline_so_a_later_workflow_run_is_not_a_push(monkeypatch):
    pr = dict(item(labeled=True), number=6, pull_request={"url": "pr"}, updated_at=ts(9))
    asked = []

    def gh(*args, data=None):
        asked.append(args[-1])
        if "actions/runs" in args[-1]:  # a run by alice after my reply: must never be read as her push
            return {"workflow_runs": [{"event": "pull_request", "actor": {"login": "alice", "type": "User"},
                                       "created_at": ts(5)}]}
        if args[-1].endswith("/pulls/6"):
            return {"head": {"sha": "abc"}}
        if args[-1].endswith("/issues/6"):
            return pr

    def pages(path):
        return iter([said(ME, 2)] if "/timeline" in path else [pr])

    monkeypatch.setattr(db, "pages", pages)
    monkeypatch.setattr(db, "gh", gh)
    assert [w for _, w, _ in db.check("o/r", ME, NOW, dry=False)] == ["clear"]
    assert not [a for a in asked if "actions/runs" in a or "/pulls/" in a]


def test_the_newest_activity_is_handled_first():
    seen = []

    def pages(path):
        if "/timeline" in path:
            seen.append(int(path.split("/issues/")[1].split("/")[0]))
            return iter([])
        return iter([dict(item(), number=1, updated_at=ts(1)), dict(item(), number=2, updated_at=ts(5))])

    db_pages = db.pages
    db.pages = pages
    try:
        db.check("o/r", ME, NOW, dry=True)
    finally:
        db.pages = db_pages
    assert seen == [2, 1]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and "monkeypatch" not in fn.__code__.co_varnames:
            fn()
    print("ok")


def test_our_own_pull_requests_do_not_wake_the_doorbell():
    # CH 12-10: every push to one of our own pull requests started codeql, which rang this for nothing (our own
    # items never ring). Only those branches are left out: a fork's pull request still rings right away.
    flow = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "doorbell.yml").read_text(encoding="utf-8")
    run = flow.split("  workflow_run:\n", 1)[1].split("\n  schedule:", 1)[0]
    assert "workflows: [codeql]" in run and "types: [requested]" in run
    keys = [x.strip() for x in run.splitlines() if x.strip() and not x.strip().startswith("#")]  # live lines only
    assert 'branches-ignore: ["claude/**", "dependabot/**"]' in keys
    assert not any(k.startswith("branches:") for k in keys)  # an allow-list would drop forks' pull requests
