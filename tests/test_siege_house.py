"""Tests for the Siege house models (bot/siege_house.py). No network, no model, no Node: all faked."""

import datetime
import sys
from pathlib import Path

import pytest

BOT = Path(__file__).parent.parent / "bot"
sys.path.insert(0, str(BOT))
import siege_house as s  # noqa: E402

LOOP = "x = 3\nforever: x = x ^ x + 2\nshow x"


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    """The real clock reads the fake Clerk's day (Dec 8, 05:00), so no test depends on today's date."""
    monkeypatch.setattr(s.time, "time", lambda: datetime.datetime(2026, 12, 8, 5).timestamp())


class Clerk:
    def __init__(self, hour=5, models=("pf-qwen7b", "openai/gpt-oss-20b")):
        self.cfg = {"siege_hour": 4, "siege_models": list(models), "lmstudio_url": "http://lm"}
        self.state, self.logs, self.opened, self.hour = {}, [], [], hour
        self.brain = type("B", (), {"local_up": lambda self: True})()
        self.listed = []
        listed = self.listed
        self.gh = type("G", (), {"post": lambda self, path, data: None,
                                 "pages": lambda self, path, limit=10: listed})()

    def local_time(self):
        return datetime.datetime(2026, 12, 8, self.hour)

    def fresh_copy(self, repo):
        return Path("clone")

    def write(self, fn, path, data):
        self.opened.append((path, data))

    def log(self, line):
        self.logs.append(line)


def fake(monkeypatch, answers, runs=True):
    asked = []

    def ask(url, model):
        asked.append(model)
        # each model thinks up its own loop unless a test says otherwise (two equal loops are a repeat now)
        return answers.pop(0) if answers else (LOOP if len(asked) == 2 else LOOP.replace("x = 3", f"x = {len(asked) + 3}"))

    monkeypatch.setattr(s, "ask", ask)
    monkeypatch.setattr(s.pf_teammate, "run_pf", lambda clone, src: (runs, "can't see the end" if runs else "error: bad"))
    return asked


def test_each_model_opens_one_siege_issue_shaped_like_the_form(monkeypatch, tmp_path):
    monkeypatch.setattr(s, "HERE", tmp_path)
    fake(monkeypatch, [])
    c = Clerk()
    s.run(c, s.REPO)
    assert [d["title"] for _, d in c.opened] == ["Siege: pf-qwen7b attacks", "Siege: gpt-oss-20b attacks"]
    path, d = c.opened[1]
    assert path == "/repos/connabyss/past-forever/issues" and d["labels"] == ["siege"]
    assert "### Your loop\n\n```text\n" + LOOP + "\n```" in d["body"]
    assert "### Which AI wrote it?\n\ngpt-oss-20b\n" in d["body"]
    s.run(c, s.REPO)  # the same day again: nothing new
    assert len(c.opened) == 2


def test_nothing_before_the_hour_off_the_repo_or_with_the_off_switch(monkeypatch, tmp_path):
    monkeypatch.setattr(s, "HERE", tmp_path)
    fake(monkeypatch, [])
    early = Clerk(hour=3)
    s.run(early, s.REPO)
    other = Clerk()
    s.run(other, "connabyss/trawl")
    (tmp_path / s.OFF).write_text("")
    off = Clerk()
    s.run(off, s.REPO)
    assert not early.opened and not other.opened and not off.opened


def test_a_model_whose_loop_is_not_a_loop_or_does_not_run_sits_the_night_out(monkeypatch, tmp_path):
    monkeypatch.setattr(s, "HERE", tmp_path)
    asked = fake(monkeypatch, ["show 1/7", "a poem", "count n = 0   p = 1"])  # the last is pf-qwen7b's real first-night answer
    c = Clerk(models=("pf-qwen7b",))
    s.run(c, s.REPO)
    assert asked == ["pf-qwen7b"] * s.TRIES == ["pf-qwen7b"] * 3 and not c.opened
    assert "sits tonight out (its answer wasn't a three-line loop)" in c.logs[-1]
    fake(monkeypatch, [], runs=False)
    c2 = Clerk(models=("pf-qwen7b",))
    s.run(c2, s.REPO)
    assert not c2.opened and "didn't run" in c2.logs[-1]


def test_names_and_loop_shape():
    assert s.model_name("openai/gpt-oss-20b") == "gpt-oss-20b"
    assert s.model_name("evil<script>") == "evilscript"
    assert s.looks_like_loop(LOOP)
    assert not s.looks_like_loop("x = 1\nshow x")
    assert not s.looks_like_loop("x = 1\nforever: x = x + 1\nforever: x = x\nshow x")
    assert not s.looks_like_loop(LOOP + "\n" + "x" * 700)
    assert not s.looks_like_loop("x = 1\nshow 7\nforever: x = x\nshow x")  # exactly three lines
    assert not s.looks_like_loop("show x\nforever: x = x\nshow x")  # in the right order


def test_a_model_listed_twice_attacks_once(monkeypatch, tmp_path):
    monkeypatch.setattr(s, "HERE", tmp_path)
    fake(monkeypatch, [])
    c = Clerk(models=("pf-qwen7b", "pf-qwen7b"))
    s.run(c, s.REPO)
    assert len(c.opened) == 1


def test_an_attack_github_already_has_from_today_is_not_opened_again(monkeypatch, tmp_path):
    monkeypatch.setattr(s, "HERE", tmp_path)
    fake(monkeypatch, [])
    c = Clerk(models=("pf-qwen7b",))
    made = c.local_time().astimezone(s.datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    c.listed.append({"title": "Siege: pf-qwen7b attacks", "created_at": made, "body": "...\n" + s.mark("pf-qwen7b")})
    s.run(c, s.REPO)
    assert not c.opened and "already attacked today" in c.logs[-1]


def test_last_nights_attack_west_of_utc_does_not_count_for_today():
    west = s.datetime.timezone(s.datetime.timedelta(hours=-8))
    start, end = s.day_in_utc(s.datetime.datetime(2026, 12, 8, 5, tzinfo=west))
    # 23:00 on Dec 7 at UTC-8 is Dec 8 07:00 UTC: GitHub dates it today, but it was last night's
    last_night = [{"created_at": "2026-12-08T07:00:00Z", "body": s.mark("pf-qwen7b")}]
    gh = type("G", (), {"pages": lambda self, path, limit=10: last_night})()
    assert not s.already_opened(gh, s.REPO, "me", "pf-qwen7b", start, end)
    last_night[0]["created_at"] = "2026-12-08T13:00:00Z"  # 05:00 local on Dec 8: today's
    assert s.already_opened(gh, s.REPO, "me", "pf-qwen7b", start, end)


def test_two_models_with_the_same_title_are_told_apart():
    a, b = "pf-qwen7b", "local/pf-qwen7b"
    assert s.issue(a, LOOP)["title"] == s.issue(b, LOOP)["title"]
    start, end = s.day_in_utc(s.datetime.datetime(2026, 12, 8, 5, tzinfo=s.datetime.timezone.utc))
    listed = [{"created_at": "2026-12-08T05:00:00Z", "body": s.issue(a, LOOP)["body"]}]
    gh = type("G", (), {"pages": lambda self, path, limit=10: listed})()
    assert s.already_opened(gh, s.REPO, "me", a, start, end)
    assert not s.already_opened(gh, s.REPO, "me", b, start, end)


def test_switched_off_while_github_answers_sends_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(s, "HERE", tmp_path)
    fake(monkeypatch, [])
    c = Clerk(models=("pf-qwen7b",))

    def pages(path, limit=10):
        (tmp_path / s.OFF).write_text("")
        return []

    c.gh.pages = pages
    s.run(c, s.REPO)
    assert not c.opened


def test_switched_off_while_the_model_thinks_sends_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(s, "HERE", tmp_path)

    def ask(url, model):
        (tmp_path / s.OFF).write_text("")
        return LOOP

    monkeypatch.setattr(s, "ask", ask)
    monkeypatch.setattr(s.pf_teammate, "run_pf", lambda clone, src: (True, "never settles"))
    c = Clerk(models=("pf-qwen7b",))
    s.run(c, s.REPO)
    assert not c.opened


def test_a_pass_that_crosses_midnight_waits_for_the_new_days_hour(monkeypatch, tmp_path):
    monkeypatch.setattr(s, "HERE", tmp_path)
    fake(monkeypatch, [])
    utc = s.datetime.timezone.utc
    c = Clerk(hour=23, models=("pf-qwen7b",))
    c.cfg["utc_offset_hours"] = 0
    c.local_time = lambda: s.datetime.datetime(2026, 12, 7, 23, 59, tzinfo=utc)  # the pass started here, and stays here
    monkeypatch.setattr(s.time, "time", lambda: s.datetime.datetime(2026, 12, 8, 0, 5, tzinfo=utc).timestamp())  # the real clock moved on
    s.run(c, s.REPO)
    assert not c.opened


def test_a_cut_off_reply_from_lm_studio_skips_the_model(monkeypatch, tmp_path):
    monkeypatch.setattr(s, "HERE", tmp_path)

    def ask(url, model):
        raise s.http.client.IncompleteRead(b"half")

    monkeypatch.setattr(s, "ask", ask)
    c = Clerk(models=("pf-qwen7b",))
    s.run(c, s.REPO)
    assert not c.opened and "skipped" in c.logs[-1]


def test_a_fenced_answer_with_a_space_after_the_backticks_is_still_a_loop():
    # what gpt-oss-20b really sent on its first night: "``` " kept the fences in, and the loop was thrown away
    fenced = "``` \nx = 0\nforever: x = x + 1 / x\nshow x\n```\n"
    src, said = s.attack(Path("clone"), "http://lm", "openai/gpt-oss-20b", asker=lambda url, model: fenced,
                         runner=lambda clone, src: (True, "can't see the end"))
    assert src == "x = 0\nforever: x = x + 1 / x\nshow x"


def test_by_default_only_the_model_the_other_jobs_keep_loaded_attacks():
    import night_clerk
    assert night_clerk.DEFAULTS["siege_models"] == ["openai/gpt-oss-20b"]


def test_a_loop_the_house_already_sent_is_never_sent_again(monkeypatch, tmp_path):
    # 12-11 structure audit: gpt-oss-20b sent "x = 2 / x = x ^ x" three nights running (PF issues 142, 160, 165)
    monkeypatch.setattr(s, "HERE", tmp_path)
    old = "x = 2\nforever: x = x ^ x\nshow x"
    fake(monkeypatch, [old, " x = 2\n\nforever:  x = x ^ x\nshow x ", old])
    c = Clerk(models=("openai/gpt-oss-20b",))
    c.listed.append({"body": "### Your loop\n\n```text\n" + old + "\n```\n\n### Which AI wrote it?\n\ngpt-oss-20b\n",
                     "created_at": "2026-12-07T09:00:00Z"})
    s.run(c, s.REPO)
    assert c.opened == [] and "already sent" in c.logs[-1]  # read from GitHub the first time, spacing ignored


def test_two_models_the_same_night_cannot_send_the_same_loop(monkeypatch, tmp_path):
    monkeypatch.setattr(s, "HERE", tmp_path)
    fake(monkeypatch, [LOOP, LOOP, LOOP, LOOP])
    c = Clerk()
    s.run(c, s.REPO)
    assert len(c.opened) == 1 and "already sent" in c.logs[-1]


def test_a_loop_github_took_is_not_resent_after_a_lost_reply(monkeypatch, tmp_path):
    # CodeRabbit on bite 422: GitHub can take the issue while its reply is lost, so nothing local remembers it.
    # The house re-reads its past attacks from GitHub every night, so tomorrow still knows.
    monkeypatch.setattr(s, "HERE", tmp_path)
    fake(monkeypatch, [LOOP])
    c = Clerk(models=("openai/gpt-oss-20b",))

    def lost(fn, path, data):
        c.listed.append({"body": data["body"], "created_at": "2026-12-08T09:00:00Z"})
        raise OSError("connection reset")
    c.write = lost
    s.run(c, s.REPO)
    tomorrow = Clerk(models=("openai/gpt-oss-20b",))
    tomorrow.listed.extend(c.listed)
    tomorrow.state = c.state  # the same saved state the PC keeps between nights
    tomorrow.local_time = lambda: datetime.datetime(2026, 12, 9, 5)
    fake(monkeypatch, [LOOP, LOOP, LOOP])
    s.run(tomorrow, s.REPO)
    assert tomorrow.opened == [] and "already sent" in tomorrow.logs[-1]


def test_the_house_reads_up_to_1000_past_attacks():
    asked = []
    c = Clerk()
    c.gh.pages = lambda path, limit=10: asked.append(limit) or []
    s.sent_before(c, s.REPO)
    assert asked == [10]


