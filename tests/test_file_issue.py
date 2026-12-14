"""The one door every robot opens its issues through (.github/file_issue.py): never twice, at most 2 robot starter
issues waiting, and each issue says who it's for."""
import importlib.util
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("file_issue", ROOT / ".github" / "file_issue.py")
fi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fi)


def bot_starter(n, **kw):
    return {"number": n, "title": f"robot starter {n}", "state": "open", "assignees": [],
            "user": {"login": "github-actions[bot]", "type": "Bot"}, "labels": [{"name": "good first issue"}], **kw}


def test_each_issue_says_who_its_for_under_its_hidden_markers_and_stamping_twice_changes_nothing():
    body = "<!-- keeper:abc -->\nThe README changed."
    once = fi.stamp(body, "contributor")
    assert once.split("\n")[0] == "<!-- keeper:abc -->"  # robots that find their issue by its first line still do
    assert once.split("\n")[1] == fi.WHO["contributor"]
    assert once.rstrip().endswith(fi.MARK.format("contributor"))
    assert fi.stamp(once, "contributor") == once
    assert fi.stamp("Plain text.", "maintainer").startswith(fi.WHO["maintainer"])


def test_a_third_robot_starter_waits_but_a_persons_or_a_taken_one_does_not_count():
    two = [bot_starter(1), bot_starter(2)]
    ok, why = fi.decide(two, "A new one", "contributor")
    assert not ok and "limit is 2" in why
    taken = [bot_starter(1), bot_starter(2, assignees=[{"login": "someone"}])]
    person = [bot_starter(1), bot_starter(2, user={"login": "connabyss", "type": "User"})]
    game = [bot_starter(1), bot_starter(2, labels=[{"name": "fresh-catch"}])]
    pasted = [bot_starter(1), bot_starter(2, user={"login": "someone", "type": "User"},
                                         body=fi.MARK.format("contributor"))]  # a pasted mark isn't a robot
    for issues in (taken, person, game, pasted):
        assert fi.decide(issues, "A new one", "contributor") == (True, "")
    assert fi.decide(two, "A new one", "maintainer") == (True, "")  # a broken thing for the maintainer always goes in


def test_the_same_title_is_never_opened_twice_but_a_persons_look_alike_does_not_block_a_robot():
    ok, why = fi.decide([bot_starter(7, title="Fix the docs robot")], "fix the docs robot ", "maintainer")
    assert not ok and "number 7" in why
    person = bot_starter(7, title="Fix the docs robot", user={"login": "someone", "type": "User"})
    assert fi.decide([person], "Fix the docs robot", "maintainer") == (True, "")


def test_too_many_open_issues_to_count_files_nothing():
    posts = []
    full = [{"number": n, "title": f"t{n}", "state": "open"} for n in range(100)]
    assert fi.open_issue(fi.ROOM, "New", "b", (), "maintainer", get=lambda path: full,
                         post=lambda p, d: posts.append(d)) is None and posts == []


def test_a_held_issue_posts_nothing_and_says_why_in_the_run_summary(tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    posts = []
    got = fi.open_issue("o/r", "A third", "body", ["good first issue"], "contributor",
                        get=lambda path: [bot_starter(1), bot_starter(2)], post=lambda p, d: posts.append(d))
    assert got is None and posts == []
    assert "A third" in summary.read_text(encoding="utf-8")


def test_an_opened_issue_carries_the_stamp_and_a_missing_answer_is_an_error():
    sent = {}
    made = fi.open_issue(fi.ROOM, "New", "body", ["x"], "maintainer", get=lambda path: [],
                         post=lambda p, d: sent.update(d) or {"number": 9}, assignees=["connabyss"])
    assert made == {"number": 9} and sent["body"].startswith(fi.WHO["maintainer"]) and sent["assignees"] == ["connabyss"]
    with pytest.raises(RuntimeError):
        fi.open_issue(fi.ROOM, "New", "body", (), "maintainer", get=lambda path: [], post=lambda p, d: None)


def test_the_tech_debt_scout_holds_its_issue_when_two_robot_starters_wait(monkeypatch, tmp_path):
    sys.path.insert(0, str(ROOT / ".github"))
    import tech_debt_scout as tds
    (tmp_path / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    posts = []

    def gh(path, *args, data=None):
        if data is not None:
            posts.append(path)
            return {"number": 1}
        return [bot_starter(1), bot_starter(2)] if "state=open" in path else []
    monkeypatch.setattr(tds, "gh", gh)
    monkeypatch.setattr(tds, "pages", lambda path: [])
    assert tds.scout("o/r", tmp_path, dry=False) == ("held", None)
    assert not [p for p in posts if p.endswith("/issues")]


# Every robot here that opens an issue goes through file_issue.py, or (a shell step for the maintainer) prints its
# who-it's-for line itself. Robots that open something other than a finding are listed with the reason.
NOT_FINDINGS = {
    ".github/front_desk.py": "the robot manager's own board issue",
    ".github/night-shift/night_shift.py": "a copy of the night-shift kit, kept as its upstream wrote it",
    ".github/stranger_sweep.py": "folded into the robot manager's board",
    "bot/hunt_status.py": "the a(13) hunt's live log, a showcase",
    "bot/scout.py": "a weekly OEIS showcase post",
    "bot/siege_house.py": "a game post",
    "bot/welcome.py": "a one-time hello on someone else's repo that installed the Bite app",
}
CREATES = re.compile(r"""(POST|post)\b[^\n]{0,60}/issues["'`]|/issues["'`], *(data=|\{|"-X", *"POST")|gh issue create""")
# Shell steps that open a maintainer issue with gh directly. Each already finds its own open issue first and
# prints the who-it's-for line; a new one must be added here on purpose, with its reason.
# "public" ones say why a stranger should see them; every other one files in the private robot room.
DIRECT = {
    ".github/workflows/fuzz.yml": "public: a crash is a real bug anyone can fix (bite PR 388); one at a time, by label",
    ".github/workflows/findability.yml": "one README issue in the robot room, found by its label and marker",
}


def test_every_robot_that_files_an_issue_goes_through_the_one_door():
    loose = []
    for path in [*ROOT.glob(".github/**/*.py"), *ROOT.glob("bot/*.py"), *ROOT.glob(".github/workflows/*.yml")]:
        rel = path.relative_to(ROOT).as_posix()
        if rel in NOT_FINDINGS or rel == ".github/file_issue.py":
            continue
        text = path.read_text(encoding="utf-8")
        if not CREATES.search(text):
            continue
        if "file_issue" in text or (rel in DIRECT and fi.WHO["maintainer"] in text):
            continue
        loose.append(rel)
    assert loose == []


def test_a_shell_step_that_files_for_the_maintainer_files_in_the_robot_room():
    # 12-14 sweep: maintainer reports (findability, Welcome Keeper, Docs Keeper) were public issues a stranger
    # can't act on. Only a step that says why it's public may skip the room.
    for rel, why in DIRECT.items():
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert why.startswith("public:") or "/robot-room" in text, rel


def test_a_report_for_the_maintainer_never_opens_in_a_public_repo():
    posts = []
    for repo in ("connabyss/bite", "o/r", fi.ROOM + "x", " "):
        with pytest.raises(ValueError, match="private robot room"):
            fi.open_issue(repo, "Docs Keeper: lines", "b", (), "maintainer", get=lambda path: [],
                          post=lambda p, d: posts.append(d) or {"number": 1})
    assert posts == []  # refused before reading or posting anything
    with pytest.raises(ValueError):  # the default is the maintainer too, so a call that forgets `who` can't go public
        fi.open_issue("o/r", "t", "b", get=lambda path: [], post=lambda p, d: posts.append(d))
    assert fi.open_issue(fi.ROOM.upper(), "t", "b", (), "maintainer", get=lambda path: [],
                         post=lambda p, d: posts.append(d) or {"number": 2}) == {"number": 2}  # case doesn't matter
    # a starter issue for a contributor is the one kind that still opens in the public repo
    assert fi.open_issue("o/r", "Starter", "b", ["good first issue"], "contributor", get=lambda path: [],
                         post=lambda p, d: {"number": 3}) == {"number": 3}


def test_the_room_door_needs_its_own_token_and_never_borrows_the_public_one(monkeypatch):
    calls = []
    monkeypatch.setattr(fi.subprocess, "run", lambda *a, **k: calls.append((a, k)))
    monkeypatch.delenv("ROOM_TOKEN", raising=False)
    monkeypatch.setenv("GH_TOKEN", "public-token")
    for empty in (None, "", "  "):
        if empty is not None:
            monkeypatch.setenv("ROOM_TOKEN", empty)
        with pytest.raises(RuntimeError, match="never filed in a public repo"):
            fi.room_gh(f"repos/{fi.ROOM}/issues")
    assert calls == []

    class Done:
        returncode, stdout, stderr = 0, '[{"number": 4}]', ""
    monkeypatch.setenv("ROOM_TOKEN", "room-token")
    monkeypatch.setattr(fi.subprocess, "run", lambda cmd, **k: calls.append((cmd, k)) or Done())
    assert fi.room_gh(f"repos/{fi.ROOM}/issues", data={"title": "t"}) == [{"number": 4}]
    cmd, k = calls[-1]
    assert k["env"]["GH_TOKEN"] == "room-token" and cmd[-2:] == ["--input", "-"]

    class Refused:
        returncode, stdout, stderr = 1, "", "gh: Not Found (HTTP 404)"
    monkeypatch.setattr(fi.subprocess, "run", lambda cmd, **k: Refused())
    with pytest.raises(RuntimeError, match="HTTP 404"):
        fi.room_gh(f"repos/{fi.ROOM}/issues")
    assert fi.room_title("connabyss/trawl", "Docs Keeper: x") == "Docs Keeper: x (trawl)"


def test_a_broken_robot_is_a_note_in_the_robot_room_never_a_public_starter():
    # CH 12-13 called "Fix the X robot" starter issues plumbing (bite 441, 464; PF 179): ours to fix, in private
    flow = (ROOT / ".github" / "workflows" / "room-issue.yml").read_text(encoding="utf-8")
    assert "python3 .github/file_issue.py --repo connabyss/robot-room" in flow and "--who maintainer" in flow
    assert 'GH_TOKEN="$ROOM_TOKEN" python3 .github/file_issue.py' in flow  # the room's token, never the public one
    assert "--who contributor" not in flow and "good first issue" not in flow and "gh label create" not in flow
    assert "gh issue create" not in flow and "sparse-checkout: .github/file_issue.py" in flow
    assert "      issues: read\n" in flow and "      issues: write\n" not in flow  # no writing in this public repo


def test_the_robots_that_run_the_room_never_get_a_public_issue(tmp_path):
    # 12-12: the Machine Room filed "Fix the Robot manager robot" as a public starter issue (bite issue 441); the
    # room's own board already tracks it, and a stranger can't fix it
    import os
    import shutil
    import subprocess
    if os.name == "nt" or not shutil.which("bash"):  # the workflow runs on Linux; Windows has no shebang PATH tools
        return
    flow = (ROOT / ".github" / "workflows" / "room-issue.yml").read_text(encoding="utf-8")
    script = flow.split("        run: |\n", 1)[1]
    script = "\n".join(line[10:] for line in script.splitlines())
    (tmp_path / "gh").write_text("#!/bin/sh\necho called >> \"$(dirname \"$0\")/calls\"\necho 0\n", encoding="utf-8")
    (tmp_path / "gh").chmod(0o755)

    def run(base):
        env = dict(os.environ, PATH=f"{tmp_path}{os.pathsep}{os.environ['PATH']}", REPO="connabyss/bite",
                   ROBOT=f"connabyss/bite/.github/workflows/{base}", NAME="Robot", WHAT="", RUN="")
        return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, cwd=tmp_path)
    got = run("front-desk.yml")
    assert got.returncode == 0 and "robot room" in got.stdout and not (tmp_path / "calls").exists()
    run("fuzz.yml")  # any other robot still goes on to look for an issue that covers it
    assert (tmp_path / "calls").exists()
