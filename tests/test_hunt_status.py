"""Tests for the a(13) hunt's counter (bot/hunt_status.py). No network: the hunt's files are made in a temp folder."""

import json
import sys
from pathlib import Path

import pytest

BOT = Path(__file__).parent.parent / "bot"
sys.path.insert(0, str(BOT))
import hunt_status as h  # noqa: E402

NOW = 1_800_000_000.0


def hunt(tmp_path, outputs, beat=NOW - 30, extra=()):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "config.json").write_text(json.dumps(
        {"m": 13, "base": 1000, "chunk": 100, "cap": 2000, "workers": 6}), encoding="utf-8")
    (tmp_path / "done").mkdir()
    for k, out in outputs.items():
        (tmp_path / "done" / f"c{k:04d}.json").write_text(json.dumps({"k": k, "output": out, "seconds": 600}),
                                                          encoding="utf-8")
        (tmp_path / "done" / f"c{k:04d}.receipt").write_text("receipt", encoding="utf-8")
    (tmp_path / "status.json").write_text(json.dumps({"time": beat, "pid": 1, "failures": 0, "running": {}}),
                                          encoding="utf-8")
    for name in extra:
        (tmp_path / name).write_text("x", encoding="utf-8")
    return tmp_path


def test_counts_chunks_and_the_clear_stretch(tmp_path):
    s = h.read(hunt(tmp_path, {0: 0, 1: 0, 3: 0}), NOW)
    assert (s["chunks_done"], s["chunks"], s["cleared_to"], s["state"]) == (3, 10, 1200, "running")
    assert s["per_hour"] == 6 * 100 * 3600 // 600


def test_a_chunk_without_its_receipt_does_not_count(tmp_path):
    f = hunt(tmp_path, {0: 0})
    (f / "done" / "c0001.json").write_text(json.dumps({"k": 1, "output": 0, "seconds": 600}), encoding="utf-8")
    assert h.read(f, NOW)["chunks_done"] == 1


def test_an_old_heartbeat_reads_as_asleep_and_hunt_off_as_paused(tmp_path):
    assert h.read(hunt(tmp_path / "a", {}, beat=NOW - 3600), NOW)["state"] == "stopped"
    assert h.read(hunt(tmp_path / "b", {}, extra=["HUNT_OFF"]), NOW)["state"] == "paused"


@pytest.mark.parametrize("outputs,extra", [({0: 0, 1: 1490709825265}, ()), ({0: 0}, ("ANSWER.txt",))])
def test_a_find_is_never_posted(tmp_path, outputs, extra):
    with pytest.raises(h.Found):
        h.read(hunt(tmp_path, outputs, extra=extra), NOW)


def test_the_comment_carries_the_status_for_the_machine_room(tmp_path):
    s = h.read(hunt(tmp_path, {0: 0}), NOW)
    text = h.body(s)
    assert "1 of 10 chunks done" in text and "1,100" in text
    got = json.loads(text.split("<!-- " + h.MARK)[1].split(" -->")[0])
    assert got == s


def test_the_speed_line_counts_chunks_at_a_time_not_cores(tmp_path):
    # The PC has 6 cores and runs 10 chunks at once on its 12 threads: "on 10 cores" was wrong (CH, 12-13).
    text = h.body(h.read(hunt(tmp_path, {0: 0}), NOW))
    assert "6 chunks at a time" in text and "cores" not in text


class FakeGH:
    def __init__(self):
        self.listed = {}

    def get(self, path):
        return next((v for k, v in self.listed.items() if path.startswith(k)), [])

    def post(self, path, data):
        return None

    def patch(self, path, data):
        return None


class Clerk:
    def __init__(self, folder, now=NOW):
        self.cfg = {"hunt_dir": str(folder), "hunt_every_minutes": 30}
        self.state, self.now, self.logs, self.calls = {}, now, [], []
        self.gh = FakeGH()

    def write(self, fn, path, data):
        self.calls.append((fn.__name__, path, data))
        return {"number": 9, "id": 77}

    def log(self, line):
        self.logs.append(line)


def test_opens_the_issue_once_then_edits_one_comment(tmp_path, monkeypatch):
    monkeypatch.setattr(h, "HERE", tmp_path / "bot")
    c = Clerk(hunt(tmp_path, {0: 0}))
    h.run(c, "connabyss/trawl")
    assert [(n, p) for n, p, _ in c.calls] == [("post", "/repos/connabyss/trawl/issues"),
                                               ("post", "/repos/connabyss/trawl/issues/9/comments")]
    assert c.calls[0][2]["labels"] == ["a13-hunt"]
    h.run(c, "connabyss/trawl")  # too soon: nothing
    assert len(c.calls) == 2
    c.now += 31 * 60
    h.run(c, "connabyss/trawl")
    assert c.calls[-1][:2] == ("patch", "/repos/connabyss/trawl/issues/comments/77")


def test_after_a_find_nothing_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(h, "HERE", tmp_path / "bot")
    c = Clerk(hunt(tmp_path, {0: 5}))
    h.run(c, "connabyss/trawl")
    assert c.calls == [] and "Not posting" in c.logs[0]


def test_other_repos_and_the_off_switch(tmp_path, monkeypatch):
    monkeypatch.setattr(h, "HERE", tmp_path)
    c = Clerk(hunt(tmp_path / "hunt", {0: 0}))
    h.run(c, "connabyss/bite")
    (tmp_path / "HUNT_POST_OFF").write_text("", encoding="utf-8")
    h.run(c, "connabyss/trawl")
    assert c.calls == []


def test_a_lost_answer_does_not_make_a_second_issue_or_comment(tmp_path, monkeypatch):
    monkeypatch.setattr(h, "HERE", tmp_path / "bot")
    c = Clerk(hunt(tmp_path, {0: 0}))
    c.gh.listed = {"/repos/connabyss/trawl/issues?": [{"number": 5, "user": {"login": "someone"}},
                                                     {"number": 9, "user": {"login": "night-clerk-bite[bot]"}}],
                   "/repos/connabyss/trawl/issues/9/comments": [
                       {"id": 70, "user": {"login": "someone"}, "body": "<!-- hunt-status:{} -->"},
                       {"id": 77, "user": {"login": "night-clerk-bite[bot]"}, "body": "x <!-- hunt-status:{} -->"}]}
    h.run(c, "connabyss/trawl")
    assert [(n, p) for n, p, _ in c.calls] == [("patch", "/repos/connabyss/trawl/issues/comments/77")]


def test_a_find_stays_a_find_even_if_the_file_goes_away(tmp_path, monkeypatch):
    monkeypatch.setattr(h, "HERE", tmp_path / "bot")
    f = hunt(tmp_path, {0: 0}, extra=["ANSWER.txt"])
    c = Clerk(f)
    h.run(c, "connabyss/trawl")
    (f / "ANSWER.txt").unlink()
    c.now += 3600
    h.run(c, "connabyss/trawl")
    assert c.calls == []


def test_switched_off_during_the_lookup_makes_no_issue(tmp_path, monkeypatch):
    monkeypatch.setattr(h, "HERE", tmp_path / "bot")
    (tmp_path / "bot").mkdir()
    c = Clerk(hunt(tmp_path, {0: 0}))

    def lookup(path):  # the operator drops the off switch while GitHub is answering
        (tmp_path / "bot" / "HUNT_POST_OFF").write_text("", encoding="utf-8")
        return []

    c.gh.get = lookup
    h.run(c, "connabyss/trawl")
    assert c.calls == []


def test_recovery_reads_every_page_before_making_anything(tmp_path, monkeypatch):
    monkeypatch.setattr(h, "HERE", tmp_path / "bot")
    c = Clerk(hunt(tmp_path, {0: 0}))
    other = {"user": {"login": "someone"}, "body": ""}
    pages = {"/repos/connabyss/trawl/issues?labels=a13-hunt&state=all&per_page=100&page=1":
             [dict(other, number=i) for i in range(100, 200)],
             "/repos/connabyss/trawl/issues?labels=a13-hunt&state=all&per_page=100&page=2":
             [{"number": 9, "user": {"login": "night-clerk-bite[bot]"}}],
             "/repos/connabyss/trawl/issues/9/comments?sort=created&per_page=100&page=1":
             [dict(other, id=i) for i in range(100)],
             "/repos/connabyss/trawl/issues/9/comments?sort=created&per_page=100&page=2":
             [{"id": 777, "user": {"login": "night-clerk-bite[bot]"}, "body": "<!-- hunt-status:{} -->"}]}
    c.gh.get = lambda path: pages.get(path, [])
    h.run(c, "connabyss/trawl")
    assert [(n, p) for n, p, _ in c.calls] == [("patch", "/repos/connabyss/trawl/issues/comments/777")]


def test_too_many_pages_makes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(h, "HERE", tmp_path / "bot")
    c = Clerk(hunt(tmp_path, {0: 0}))
    c.gh.get = lambda path: [{"number": 1, "user": {"login": "someone"}}] * 100
    h.run(c, "connabyss/trawl")
    assert c.calls == []
