"""Tests for the starter shelf (bot/starter_shelf.py and Night Clerk's shelf job). No key, no network: the model,
GitHub and Past Forever's engine are faked, and the repos are tiny folders in tmp_path."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

BOT = Path(__file__).parent.parent / "bot"
sys.path.insert(0, str(BOT))
import starter_shelf as ss  # noqa: E402

spec = importlib.util.spec_from_file_location("night_clerk_shelf", BOT / "night_clerk.py")
nc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nc)

PERFECT = {"topic": "perfect numbers below 10,000", "slug": "perfect",
           "hook": "A perfect number is the sum of its proper divisors: 6 = 1 + 2 + 3.",
           "bonus": "Why do they all end in 6 or 8?", "program": "",
           # Divisors in pairs (d, n // d), so the check takes milliseconds even on a busy CI machine.
           "python": "[n for n in range(2, 10000) if sum(d + n // d for d in range(2, 100) if d * d < n and n % d == 0)"
                     " + 1 == n]",
           "expected": "6 28 496 8128"}
SEVENTHS = {"topic": "sevenths side by side", "slug": "sevenths", "hook": "1/7 runs to the left forever.",
            "bonus": "Why does each one end in the digit it does?",
            "program": "show 1 / 7\nshow 2 / 7", "python": "[k * pow(7, -1, 10**12) % 10**12 for k in range(1, 3)]",
            "expected": ""}
PF_OUT = "…857142857143  (this is 1/7)\n…714285714286  (this is 2/7)"


def repo(tmp_path, *files):
    for f in files:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("x", encoding="utf-8")
    (tmp_path / "examples").mkdir(parents=True, exist_ok=True)
    return tmp_path


def test_a_checked_trawl_idea_becomes_a_findable_issue(tmp_path):
    title, body, labels = ss.verify(ss.TRAWL, PERFECT, repo(tmp_path), [])
    assert title == "Add perfect numbers below 10,000 example (Trawl, beginner)"
    assert body.startswith("> **At a glance:**") and "```\n6 28 496 8128\n```" in body
    assert "good first issue" in labels and "trawl-language" in labels and ss.MARK in body


def test_a_wrong_expected_output_is_thrown_away(tmp_path):
    with pytest.raises(ValueError, match="doesn't match"):
        ss.verify(ss.TRAWL, {**PERFECT, "expected": "6 28 496 8128 33550336"}, repo(tmp_path), [])


def test_a_made_up_number_in_the_hook_is_thrown_away(tmp_path):
    with pytest.raises(ValueError, match="nobody checked: 1456"):
        ss.verify(ss.TRAWL, {**PERFECT, "hook": "The fifth was found in 1456."}, repo(tmp_path), [])


def test_a_file_path_in_the_hook_is_thrown_away(tmp_path):
    with pytest.raises(ValueError, match="file path"):
        ss.verify(ss.TRAWL, {**PERFECT, "hook": "See lib/perfect.trawl for help."}, repo(tmp_path), [])


def test_an_example_that_exists_or_an_issue_that_exists_is_thrown_away(tmp_path):
    with pytest.raises(ValueError, match="already exists"):
        ss.verify(ss.TRAWL, PERFECT, repo(tmp_path, "examples/perfect.trawl"), [])
    with pytest.raises(ValueError, match="already exists"):
        ss.verify(ss.TRAWL, PERFECT, repo(tmp_path / "fresh"),
                  ["Add perfect numbers below 10,000 example (Trawl, beginner)"])



@pytest.mark.parametrize("files, why", [
    ({"playground/examples/perfect_numbers.trawl": "x"}, "example named 'perfect_numbers'"),
    ({"benchmarks/vs/perfect.trawl": "x"}, "example named 'perfect'"),
    ({"trawl/lib/numbers.trawl": ": sigma 1 ;\n: perfect dup sigma = ;\n"}, "word 'perfect' already exists"),
    ({"docs/SPEC.md": "| `perfect` | ( n -- f ) | true for perfect numbers |"}, "SPEC.md already describes"),
    ({"tests/programs/divisors.out": "small ones: 6, 28, 496, 8128\n"}, "already prints these numbers"),
])
def test_an_idea_the_repo_already_has_is_thrown_away(tmp_path, files, why):
    clone = repo(tmp_path)
    for name, text in files.items():
        (clone / name).parent.mkdir(parents=True, exist_ok=True)
        (clone / name).write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=why):
        ss.verify(ss.TRAWL, PERFECT, clone, [])


def test_a_short_telling_word_in_an_example_name_still_counts(tmp_path):
    clone = repo(tmp_path, "examples/twin_primes.trawl")
    idea = {**PERFECT, "topic": "twin primes below 100", "slug": "twins"}
    with pytest.raises(ValueError, match="example named 'twin_primes'"):
        ss.already_covered(ss.TRAWL, clone, idea, [3, 5])


def test_a_shared_word_alone_does_not_make_a_match(tmp_path):
    clone = repo(tmp_path, "examples/twin_primes.trawl")
    idea = {**PERFECT, "topic": "twin composite numbers below 100", "slug": "twincomposites"}
    ss.already_covered(ss.TRAWL, clone, idea, [3, 5])


def test_a_leftover_untracked_file_in_a_git_checkout_does_not_block_an_idea(tmp_path):
    clone = repo(tmp_path)
    subprocess.run(["git", "init", "-q", str(clone)], check=True)
    (clone / "examples" / "kaprekar.trawl").write_text("x", encoding="utf-8")
    subprocess.run(["git", "-C", str(clone), "add", "examples/kaprekar.trawl"], check=True)
    (clone / "examples" / "perfect.trawl").write_text("leftover", encoding="utf-8")
    (clone / "notes.md").write_text("6 28 496 8128", encoding="utf-8")
    ss.already_covered(ss.TRAWL, clone, PERFECT, [6, 28, 496, 8128])
    assert ss.example_stems(clone) == ["kaprekar"]


def test_a_number_in_an_example_name_counts_as_a_word(tmp_path):
    clone = repo(tmp_path, "examples/multiples_of_3.trawl")
    ss.already_covered(ss.TRAWL, clone, {**PERFECT, "topic": "multiples of 5 below 30", "slug": "fives"}, [5, 10])
    with pytest.raises(ValueError, match="multiples_of_3"):
        ss.already_covered(ss.TRAWL, clone, {**PERFECT, "topic": "multiples of 3 below 30", "slug": "threes"}, [3, 6])


def test_a_nearby_but_different_repo_file_does_not_block_an_idea(tmp_path):
    clone = repo(tmp_path)
    (clone / "examples" / "abundant.trawl").write_text("# 12 18 20 24", encoding="utf-8")
    (clone / "examples" / "perfect_squares.trawl").write_text("# 1 4 9 16", encoding="utf-8")
    (clone / "examples" / "negatives.trawl").write_text("# -6 28 496 8128", encoding="utf-8")
    (clone / "docs").mkdir()
    (clone / "docs" / "SPEC.md").write_text("`sigma` sums divisors; 16 28 496 81280 are not it", encoding="utf-8")
    assert ss.verify(ss.TRAWL, PERFECT, clone, [])[0].startswith("Add perfect numbers")


def test_a_symlink_in_the_repo_is_never_followed(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("6 28 496 8128", encoding="utf-8")
    clone = repo(tmp_path / "clone")
    try:
        (clone / "docs.md").symlink_to(outside)
    except OSError:
        pytest.skip("this machine can't make symlinks")
    assert ss.verify(ss.TRAWL, PERFECT, clone, [])[0].startswith("Add perfect numbers")


def test_past_forever_rejects_fractions_an_example_already_shows(tmp_path):
    clone = repo(tmp_path)
    (clone / "tests").mkdir()
    (clone / "tests" / "run.js").write_text("eq(ex('x.txt'), '…857142857143\\n…714285714286')", encoding="utf-8")
    with pytest.raises(ValueError, match="tests/run.js already prints these numbers"):
        ss.verify(ss.PF, SEVENTHS, clone, [], pf_runner=lambda c, p: PF_OUT)


def test_the_model_is_shown_examples_from_every_examples_folder(tmp_path):
    clone = repo(tmp_path, "examples/kaprekar.trawl", "playground/examples/collatz.trawl")
    assert "collatz, kaprekar" in ss.prompt(ss.TRAWL, clone, [])[1]

@pytest.mark.parametrize("bad", ["__import__('os').system('x')", "open('f').read()", "(lambda: 1)()",
                                 "[].append(1)", "eval('1')", "[n for n in range(10**9999)]", "2 ** n",
                                 "['```']", "[1.5]", "[6, 28] # checked"])
def test_the_check_runs_only_plain_arithmetic(bad):
    with pytest.raises((ValueError, SyntaxError)):
        ss.safe_expression(bad)


def test_past_forever_needs_the_engine_and_the_check_to_agree(tmp_path):
    title, body, labels = ss.verify(ss.PF, SEVENTHS, repo(tmp_path), [], pf_runner=lambda c, p: PF_OUT)
    assert title == "Add sevenths side by side example (Past Forever, beginner)"
    assert PF_OUT in body and "past-forever-language" in labels
    wrong = PF_OUT.replace("857142857143", "857142857144")
    with pytest.raises(ValueError, match="disagree"):
        ss.verify(ss.PF, SEVENTHS, repo(tmp_path), [], pf_runner=lambda c, p: wrong)


def test_past_forever_starters_mention_pf_only_while_the_teammate_job_is_on(tmp_path):
    runner = lambda c, p: PF_OUT  # noqa: E731
    off = ss.verify(ss.PF, SEVENTHS, repo(tmp_path), [], pf_runner=runner)[1]
    on = ss.verify(ss.PF, SEVENTHS, repo(tmp_path), [], pf_runner=runner, teammate=True)[1]
    assert "/pf" not in off and "/pf" in on


def test_bite_offers_only_a_listed_language_that_is_not_done(tmp_path):
    idea = {"topic": "German", "slug": "de", "hook": "Speak German? Help people read Bite.",
            "bonus": "What is your favorite German word?"}
    assert ss.verify(ss.BITE, idea, repo(tmp_path), [])[0] == "Add the README in German (docs, beginner)"
    with pytest.raises(ValueError, match="already"):
        ss.verify(ss.BITE, idea, repo(tmp_path, "docs/i18n/README.de.md"), [])
    with pytest.raises(ValueError, match="list of languages"):
        ss.verify(ss.BITE, {**idea, "slug": "xx"}, repo(tmp_path), [])


def test_each_issue_signs_off_with_only_what_code_really_checked(tmp_path):
    # 12-14 sweep: bite issue 418 (Turkish README) said "every number above was recomputed by code" and had no numbers
    idea = {"topic": "German", "slug": "de", "hook": "Speak German? Help people read Bite.",
            "bonus": "What is your favorite German word?"}
    bite = ss.verify(ss.BITE, idea, repo(tmp_path), [])[1]
    assert "recomputed" not in bite and ss.LANGUAGE_CHECKED in bite
    with pytest.raises(ValueError, match="already"):  # ...and that claim holds: an issue for it already exists
        ss.verify(ss.BITE, idea, repo(tmp_path), ["Add the README in German (docs, beginner)"])
    pf = ss.verify(ss.PF, SEVENTHS, repo(tmp_path), [], pf_runner=lambda c, p: PF_OUT)[1]
    assert ss.NUMBERS_CHECKED in pf and ss.LANGUAGE_CHECKED not in pf
    for body in (bite, pf):
        assert body.count("<sub>Opened by night-clerk-bite[bot]") == 1


class FakeGitHub:
    def __init__(self, issues):
        self.issues, self.writes = issues, []

    def pages(self, path, limit=10):
        assert "/issues?state=all" in path
        return self.issues

    def post(self, path, data):
        assert nc.write_allowed("POST", path), path
        self.writes.append((path, data))


class FakeBrain:
    def __init__(self, answers):
        self.answers = list(answers)

    def local_up(self):
        return True

    def local(self, system, user, schema):
        return self.answers.pop(0)


def starter(n, assigned=False):
    return {"number": n, "title": f"issue {n}", "state": "open", "assignees": [{"login": "a"}] if assigned else [],
            "labels": [{"name": "good first issue"}]}


def clerk(tmp_path, issues, answers, **cfg):
    conf = {**nc.DEFAULTS, "repos": [ss.TRAWL], "dry_run": False, "utc_offset_hours": 0, "shelf_hour": 0, **cfg}
    logs = []
    c = nc.Clerk(conf, FakeGitHub(issues), FakeBrain(answers), nc.new_state(1_800_000_000), 1_800_000_000,
                 logs.append)
    return c, logs


def test_shelf_opens_one_checked_issue_when_the_shelf_runs_low(tmp_path):
    c, logs = clerk(tmp_path, [starter(1), starter(2, assigned=True)], [PERFECT])
    c.shelf_all(ss.TRAWL, clone_for=lambda r: repo(tmp_path))
    (path, data), = c.gh.writes
    assert path == "/repos/connabyss/trawl/issues" and data["title"].startswith("Add perfect numbers")


def test_shelf_stays_quiet_when_three_starters_are_free(tmp_path):
    c, _ = clerk(tmp_path, [starter(1), starter(2), starter(3)], [PERFECT])
    c.shelf_all(ss.TRAWL, clone_for=lambda r: repo(tmp_path))
    assert c.gh.writes == []


def test_shelf_logs_a_bad_idea_and_gives_up_after_its_tries(tmp_path):
    bad = {**PERFECT, "expected": "1 2 3"}
    c, logs = clerk(tmp_path, [], [bad, bad, bad, bad], shelf_tries=3)
    for _ in range(5):
        c.shelf_all(ss.TRAWL, clone_for=lambda r: repo(tmp_path))
    assert c.gh.writes == [] and len(logs) == 3 and "thrown away" in logs[0]


def test_shelf_never_opens_more_than_two_a_day(tmp_path):
    other = {**PERFECT, "slug": "perfectagain", "topic": "perfect numbers again"}
    c, _ = clerk(tmp_path, [], [PERFECT, other, PERFECT])
    for _ in range(3):
        c.shelf_all(ss.TRAWL, clone_for=lambda r: repo(tmp_path))
    assert len(c.gh.writes) == 2


def test_the_off_switch_file_stops_the_shelf(tmp_path, monkeypatch):
    monkeypatch.setattr(nc, "HERE", tmp_path)
    (tmp_path / "SHELF_OFF").write_text("", encoding="utf-8")
    c, _ = clerk(tmp_path, [], [PERFECT])
    c.shelf_all(ss.TRAWL, clone_for=lambda r: repo(tmp_path))
    assert c.gh.writes == []


def test_a_number_in_both_topic_and_hook_still_has_to_be_checked(tmp_path):
    idea = {**PERFECT, "topic": "perfect numbers, first listed in 1456", "hook": "Someone listed them in 1456."}
    with pytest.raises(ValueError, match="1456"):
        ss.verify(ss.TRAWL, idea, repo(tmp_path), [])


@pytest.mark.parametrize("title, blocked", [("Translate the README into German", True),
                                            ("Add the README in French (docs, beginner)", False)])
def test_a_translation_issue_with_other_wording_still_counts(tmp_path, title, blocked):
    idea = {"slug": "de", "topic": "German README", "hook": "Bite speaks German now.", "bonus": "Try it."}
    if blocked:
        with pytest.raises(ValueError, match="already exists"):
            ss.verify(ss.BITE, idea, tmp_path, [title])
    else:
        assert ss.verify(ss.BITE, idea, tmp_path, [title])[0].startswith("Add the README in German")


def test_a_git_timeout_ends_only_the_shelf_job(tmp_path, monkeypatch):
    def stuck(self, repo):
        raise subprocess.TimeoutExpired("git", 300)
    monkeypatch.setattr(nc.Clerk, "fresh_copy", stuck)
    c, logs = clerk(tmp_path, [], [PERFECT, PERFECT], repos=[ss.TRAWL, ss.PF],
                    jobs={"shelf": True})
    c.run()
    assert sum("shelf job failed" in line for line in logs) == 2


def test_a_repo_with_over_1000_issues_is_skipped_not_guessed(tmp_path):
    c, logs = clerk(tmp_path, [starter(n) for n in range(1000)], [PERFECT])
    c.gh.issues = [{**i, "state": "closed"} for i in c.gh.issues]
    c.shelf_all(ss.TRAWL, clone_for=lambda r: repo(tmp_path))
    assert c.gh.writes == [] and "over 1000" in logs[0]


def test_the_off_switch_made_during_a_run_stops_the_create(tmp_path, monkeypatch):
    monkeypatch.setattr(nc, "HERE", tmp_path)

    def clone(r):
        (tmp_path / "SHELF_OFF").write_text("", encoding="utf-8")
        return repo(tmp_path / "copy")
    c, _ = clerk(tmp_path, [], [PERFECT])
    c.shelf_all(ss.TRAWL, clone_for=clone)
    assert c.gh.writes == []


def test_shelf_waits_when_two_robot_starters_are_already_untaken(tmp_path):
    # the rule every robot shares (.github/file_issue.py): at most 2 robot starter issues waiting per repo
    robot = {"user": {"login": "night-clerk-bite[bot]", "type": "Bot"}}
    c, _ = clerk(tmp_path, [{**starter(1), **robot}, {**starter(2), **robot}], [PERFECT])
    c.shelf_all(ss.TRAWL, clone_for=lambda r: repo(tmp_path))
    assert c.gh.writes == []
    c, _ = clerk(tmp_path, [{**starter(1), **robot}, starter(2)], [PERFECT])  # a person's starter doesn't count
    c.shelf_all(ss.TRAWL, clone_for=lambda r: repo(tmp_path))
    (path, data), = c.gh.writes
    assert "**Who this is for:**" in data["body"]


def test_a_pc_copy_without_file_issue_keeps_running_and_only_the_shelf_waits(tmp_path, monkeypatch):
    monkeypatch.setattr(nc, "file_issue", None)
    c, logs = clerk(tmp_path, [starter(1)], [PERFECT])
    c.shelf_all(ss.TRAWL, clone_for=lambda r: repo(tmp_path))
    assert c.gh.writes == [] and any("file_issue.py" in line for line in logs)
