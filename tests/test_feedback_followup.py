"""Offline checks for .github/feedback_followup.py: made-up issues, no network."""
import datetime as dt
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "feedback_followup", Path(__file__).resolve().parent.parent / ".github" / "feedback_followup.py")
ff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ff)

BODY = ("Intro.\n\n**Who I'm asking.** Anyone is welcome. Pinging @alice, @bob-2 and @connabyss, "
        "plus @alice again.\n\nLonger write-ups welcome, mail me@example.com or @carol.")
ISSUE = {"created_at": "2026-12-10T00:00:00Z", "body": BODY}
LATER = dt.datetime(2026, 12, 17, 1, tzinfo=dt.timezone.utc)


def c(login, body="report", kind="User"):
    return {"user": {"login": login, "type": kind}, "body": body}


def test_asked_reads_only_the_who_paragraph():
    assert ff.asked(BODY) == ["alice", "bob-2"]


def test_no_reminder_before_seven_days():
    assert ff.reminder(ISSUE, [], dt.datetime(2026, 12, 16, 23, tzinfo=dt.timezone.utc)) is None


def test_reminder_pings_only_people_who_have_not_written():
    text = ff.reminder(ISSUE, [c("Alice"), c("connabyss", "thanks!"), c("github-actions[bot]", kind="Bot")], LATER)
    assert ff.MARK in text and "@bob-2" in text and "@alice" not in text
    assert "One person has written in" in text


def test_reminder_posts_only_once():
    assert ff.reminder(ISSUE, [c("github-actions[bot]", ff.MARK + " hi", "Bot")], LATER) is None


def test_a_pasted_marker_does_not_silence_the_reminder():
    assert ff.reminder(ISSUE, [c("mallory", ff.MARK)], LATER) is not None


def test_two_notes_from_one_person_count_once():
    assert "One person has written in" in ff.reminder(ISSUE, [c("alice"), c("alice", "more")], LATER)


def test_only_the_bots_own_eyes_count_as_seen():
    assert ff.needs_eyes([])
    assert ff.needs_eyes([{"user": {"login": "mallory"}, "content": "eyes"}, {"user": {"login": ff.BOT}, "content": "+1"}])
    assert not ff.needs_eyes([{"user": {"login": ff.BOT}, "content": "eyes"}])


def test_reminder_with_no_reports_and_everyone_written():
    assert "Nobody has written in yet" in ff.reminder(ISSUE, [], LATER)
    text = ff.reminder(ISSUE, [c("alice"), c("bob-2")], LATER)
    assert "2 people have written in" in text and "@" not in text.split(ff.MARK)[1]


def test_main_reacts_even_when_someone_else_already_put_eyes_on_a_report():
    # the sweep itself, with GitHub faked: mallory's eyes on alice's report must not stand in for the bot's
    import os
    calls = []
    issue = dict(ISSUE, number=7, user={"login": "connabyss"}, created_at="2026-12-16T00:00:00Z")
    report = dict(c("alice"), id=99, html_url="u", reactions={"eyes": 1})
    data = {"repos/r/issues?state=open&labels=feedback": [issue], "repos/r/issues/7/comments": [report],
            "repos/r/issues/comments/99/reactions": [{"user": {"login": "mallory"}, "content": "eyes"}]}
    old = (ff.pages, ff.gh, dict(os.environ))
    ff.pages = lambda path: iter(data[path])
    ff.gh = lambda *a, data=None: calls.append((a, data))
    os.environ.update(GITHUB_REPOSITORY="r", FEEDBACK_NOW="2026-12-17T00:00:00Z")
    os.environ.pop("FEEDBACK_OFF", None)
    try:
        ff.main()
    finally:
        ff.pages, ff.gh = old[0], old[1]
        os.environ.clear()
        os.environ.update(old[2])
    assert calls == [(("-X", "POST", "repos/r/issues/comments/99/reactions"), {"content": "eyes"})]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("feedback follow-up checks: all passed")
