"""The robot doors (.github/robot_doors.py): every file that can write to GitHub is on a short list with the public
kind of post it makes, so a new robot can't start posting in public unseen (CH 12-14 "we keep fixing but things keep
leaking"). Plus the doors themselves: room_note.py, the Robot manager with no room, Bite's self-check. No network."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rd = load("robot_doors", ".github/robot_doors.py")
sys.path.insert(0, str(ROOT / ".github"))
rn = load("room_note", ".github/room_note.py")


def repo(tmp_path, files):
    for p, text in files.items():
        (tmp_path / p).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / p).write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    return tmp_path


POSTS = {
    "gh issue create": 'gh issue create --title "x" --body-file b.md\n',
    "gh api with a field": 'gh api "repos/$R/issues/$N/comments" -f body="hi"\n',
    "a python call": 'call("POST", f"/repos/{r}/issues", {"title": t})\n',
    "a data keyword": 'gh(f"repos/{r}/issues/{n}/comments", data={"body": b})\n',
    "urllib": 'urllib.request.Request(f"{API}/repos/{r}/issues", method="PATCH", data=d)\n',
    "gh pr comment": 'gh pr comment 5 --body hi  # on /pulls\n',
    "a graphql mutation": 'q = "mutation { addDiscussionComment(input: {}) { x } }"\n',
}


@pytest.mark.parametrize("how", sorted(POSTS))
def test_every_way_of_posting_is_seen_and_must_be_on_the_list(tmp_path, how):
    root = repo(tmp_path, {".github/robot.py": POSTS[how]})
    bad = rd.problems(root, {})
    assert len(bad) == 1 and bad[0].startswith(".github/robot.py ") and "private robot room" in bad[0]
    assert rd.problems(root, {".github/robot.py": {"kind": "starter", "why": "a starter offer"}}) == []


def test_a_search_or_a_plain_read_is_not_a_post(tmp_path):
    root = repo(tmp_path, {
        "a.sh": 'n=$(gh api -X GET search/issues -f q="repo:$R is:open" --jq .total_count)\n',
        "b.py": 'got = gh(f"repos/{r}/issues?state=open")\nreport = {"data": 1}\n',
        "c.py": 'data = {"lanes": 3}  # a mutation of the art, not of GitHub\nfetch(f"{API}/repos/{r}/pulls")\n'})
    assert rd.problems(root, {}) == []


def test_a_report_kind_or_a_missing_reason_is_refused(tmp_path):
    root = repo(tmp_path, {"r.py": POSTS["a python call"]})
    bad = rd.problems(root, {"r.py": {"kind": "report", "why": "for the maintainer"}})
    assert len(bad) == 1 and '"report" isn\'t a kind' in bad[0]
    assert any("say why" in b for b in rd.problems(root, {"r.py": {"kind": ["room"], "why": " "}}))
    assert any('"None"' in b for b in rd.problems(root, {"r.py": {"why": "no kind"}}))


def test_a_list_entry_for_a_file_that_no_longer_posts_must_come_off(tmp_path):
    root = repo(tmp_path, {"quiet.py": "print('hi')\n"})
    bad = rd.problems(root, {"quiet.py": {"kind": "tidy", "why": "x"}, "gone.py": {"kind": "tidy", "why": "x"}})
    assert len(bad) == 2 and all("take it off" in b for b in bad)


def test_tests_and_the_guard_itself_are_not_robots(tmp_path):
    root = repo(tmp_path, {"tests/test_x.py": POSTS["a python call"], "pkg/test_y.py": POSTS["a python call"],
                           "web/a.test.js": POSTS["a python call"], ".github/robot_doors.py": POSTS["a python call"]})
    assert rd.problems(root, {}) == []


def test_the_kinds_are_fixed_in_code_and_none_is_a_report():
    for word in ("report", "maintainer", "board", "log"):
        assert word not in rd.KINDS
    listed = json.loads((ROOT / rd.LIST).read_text(encoding="utf-8"))
    assert "kinds" not in listed  # the list can't add a kind


def test_this_repos_own_list_is_complete_and_true(capsys):
    assert rd.main() == 0, capsys.readouterr().out


# ---------------------------------------------------------------- room_note.py, the door for connabyss/connabyss

class FakeRoom:
    def __init__(self, issues=()):
        self.issues, self.calls = list(issues), []

    def __call__(self, path, *args, data=None):
        self.calls.append((path, args, data))
        assert path.startswith(f"repos/{rn.file_issue.ROOM}/"), path  # never anywhere but the room
        if data is None:
            return [i for i in self.issues if i.get("state", "open") == "open"]
        if path.endswith("/issues"):
            return {"number": 50, **data}
        return {}


def mine(n, title, body="old"):
    return {"number": n, "title": title, "body": body, "state": "open", "user": {"login": rn.BY, "type": "Bot"}}


def test_a_room_note_opens_once_then_edits_then_closes():
    title = "Findability report (connabyss)"
    gh = FakeRoom()
    assert rn.note("connabyss/connabyss", "Findability report", "two problems", "open", gh) == "opened room issue 50"
    made = [d for p, a, d in gh.calls if d and p.endswith("/issues")][0]
    assert made["title"] == title and made["body"].startswith(rn.file_issue.WHO["maintainer"])
    gh = FakeRoom([mine(9, title)])
    assert rn.note("connabyss/connabyss", "Findability report", "one problem", "open", gh) == "updated room issue 9"
    gh = FakeRoom([mine(9, title, rn.file_issue.stamp("same", "maintainer"))])
    assert rn.note("connabyss/connabyss", "Findability report", "same", "open", gh) == "room issue 9 unchanged"
    gh = FakeRoom([mine(9, title)])
    assert rn.note("connabyss/connabyss", "Findability report", "", "closed", gh) == "closed room issue 9"
    assert gh.calls[-1][2] == {"state": "closed"}
    assert rn.note("connabyss/connabyss", "Findability report", "", "closed", FakeRoom()) == \
        "nothing open, nothing to close"


def test_a_look_alike_issue_by_someone_else_is_never_edited():
    fake = dict(mine(9, "Findability report (connabyss)"), user={"login": "stranger", "type": "User"})
    gh = FakeRoom([fake])
    assert rn.note("connabyss/connabyss", "Findability report", "b", "open", gh) == "opened room issue 50"


@pytest.mark.parametrize("source,title,state", [("someone/else", "t", "open"), ("connabyss/x y", "t", "open"),
                                                ("connabyss/connabyss", "  ", "open"),
                                                ("connabyss/connabyss", "t", "public")])
def test_a_room_note_from_anywhere_else_or_without_a_title_is_refused(source, title, state):
    gh = FakeRoom()
    with pytest.raises(ValueError):
        rn.note(source, title, "b", state, gh)
    assert gh.calls == []


def test_without_the_room_token_a_note_fails_and_never_goes_public(monkeypatch):
    calls = []
    monkeypatch.delenv("ROOM_TOKEN", raising=False)
    monkeypatch.setattr(rn.file_issue.subprocess, "run", lambda *a, **k: calls.append(a))
    with pytest.raises(RuntimeError, match="ROOM_TOKEN"):
        rn.note("connabyss/connabyss", "Findability report", "b", "open")
    assert calls == []


# ---------------------------------------------------------------- the Robot manager with no room

def test_the_robot_manager_writes_nothing_when_it_cant_reach_the_room(monkeypatch, capsys):
    fd = load("front_desk_doors", ".github/front_desk.py")
    ran = []
    monkeypatch.setattr(fd, "run", lambda *a, **k: ran.append(k))
    for k in ("ROOM_TOKEN", "FIX_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    assert fd.main([]) == 1 and ran == []
    assert "never go in a public repo" in capsys.readouterr().out
    assert fd.main(["--dry"]) == 0 and len(ran) == 1  # a dry run (pull requests) still prints the board


def test_a_copy_without_git_still_finds_every_poster(tmp_path):
    # Bite runs the tests on a plain copy of the repo with no .git folder.
    (tmp_path / "post.py").write_text(POSTS["a python call"], encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "hook.py").write_text(POSTS["a python call"], encoding="utf-8")
    assert rd.files(tmp_path) == ["post.py"]
    assert any("post.py" in p for p in rd.problems(tmp_path, {}))
