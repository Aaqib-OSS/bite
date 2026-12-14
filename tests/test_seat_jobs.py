"""Tests for the org chart's PC seats in Night Clerk: hiring.py, ch_sim.py and scout.py. No network, no model."""

import sys
from pathlib import Path

BOT = Path(__file__).parent.parent / "bot"
sys.path.insert(0, str(BOT))
import ch_sim  # noqa: E402
import hiring  # noqa: E402
import scout  # noqa: E402

ISSUE = "https://github.com/connabyss/bite/issues/9"


def seat(rank, status="empty", runs_on="A", issue=ISSUE, name=None):
    return {"rank": rank, "status": status, "runs_on": runs_on, "issue": issue, "name": name or f"seat {rank}"}


def test_hiring_picks_the_best_ranked_empty_free_seat_with_a_job_post():
    seats = {"seats": [seat(1, "filled"), seat(2, runs_on="C"), seat(3, issue=""), seat(5), seat(4, runs_on="PC")]}
    assert hiring.pick(seats)["rank"] == 4


def test_hiring_never_takes_an_issue_outside_connabyss():
    assert hiring.pick({"seats": [seat(1, issue="https://github.com/someone/else/issues/1")]}) is None


def test_hiring_post_links_the_job_and_shows_the_vote_line():
    s = dict(seat(7), what="does a thing", move="the bold part", dept="QA")
    body = hiring.post_body("2027-01", s, "CH simulator: not graded yet, so no vote")
    assert ISSUE in body and "the bold part" in body and "no vote" in body and "$0" in body


def test_ch_sim_split_is_fixed_and_holds_out_about_a_third():
    rows = [{"item": f"pitch {i}", "verdict": "yes"} for i in range(300)]
    learn, test = ch_sim.split(rows)
    assert 70 < len(test) < 130 and len(learn) + len(test) == 300
    assert ch_sim.split(list(reversed(rows)))[1] == list(reversed(test))  # order never changes who is held out


def test_ch_sim_is_graded_only_on_cases_it_never_saw():
    rows = [{"item": f"pitch {i}", "verdict": "yes" if i % 2 else "no"} for i in range(30)]
    learn, test = ch_sim.split(rows)
    seen = []

    def guess(examples, item):
        assert item not in {r["item"] for r in examples}, "a held-out case leaked into the examples"
        seen.append(item)
        return "yes"

    s = ch_sim.grade(rows, guess)
    assert s["cases"] == len(test) == len(seen)
    assert s["right"] == sum(r["verdict"] == "yes" for r in test)


def test_ch_sim_has_no_vote_under_80_percent():
    assert "no vote" in ch_sim.score_line({"accuracy": 0.79, "cases": 14, "right": 11})
    assert "has a vote" in ch_sim.score_line({"accuracy": 0.8, "cases": 15, "right": 12})
    assert "no vote" in ch_sim.score_line(None)


def test_ch_sim_counts_a_model_failure_as_wrong():
    rows = [{"item": f"pitch {i}", "verdict": "yes"} for i in range(30)]

    def broken(examples, item):
        raise ValueError("no yes/no")

    assert ch_sim.grade(rows, broken)["right"] == 0


ENTRY = {"number": 390001, "name": "Numbers k such that k and k+2 are both squarefree.", "offset": "1",
         "data": "1,2,3,5,11,13,15,17,19,21,29,31,33,35,37,39", "keyword": "nonn,new"}


def test_scout_candidates_skip_tables_constants_short_and_tried():
    table = dict(ENTRY, number=390002, keyword="nonn,tabl,new")
    short = dict(ENTRY, number=390003, data="1,2,3")
    got = scout.candidates([ENTRY, table, short, dict(ENTRY, number=390004)], {"A390004"})
    assert [scout.a_number(e) for e in got] == ["A390001"]


def test_scout_match_must_be_exact_and_in_order():
    want = scout.terms(ENTRY)
    assert scout.matches(" ".join(map(str, want)), want)
    assert scout.matches("\n".join(map(str, want)), want)
    assert not scout.matches(" ".join(map(str, want[:-1])), want)  # one short
    assert not scout.matches(" ".join(map(str, want + [41])), want)  # one extra


def test_scout_refuses_a_program_that_types_the_terms_in():
    want = [1, 2, 3, 101, 211, 307, 401, 503]
    assert scout.typed_in("101 . 211 . 307 . 401 .", want)
    assert not scout.typed_in("1 1000 sweep good?", want)


def test_scout_issue_never_claims_an_oeis_post():
    body = scout.issue_body(ENTRY, "1 2 3", "1 2 3", "a local model")
    assert "Nothing was posted to the OEIS" in body and "https://oeis.org/A390001" in body


class FakeGH:
    def __init__(self, fail=()):
        self.posts, self.fail = [], set(fail)

    def post(self, path, data):
        if any(f in path for f in self.fail):
            raise OSError("GitHub said no")
        self.posts.append(path)
        return {}


class FakeClerk:
    def __init__(self, gh, hour=11):
        import datetime
        self.gh, self.state, self.logs = gh, {}, []
        self.cfg = {"home_repo": "connabyss/bite", "dry_run": False, "lmstudio_model": "m"}
        self._now = datetime.datetime(2027, 1, 1, hour)

    def local_time(self):
        return self._now

    def ledger(self, repo):
        return 1

    def log(self, msg):
        self.logs.append(msg)

    def write(self, fn, path, data):
        return fn(path, data)


def test_hiring_comments_with_the_seat_repos_own_client_and_retries_only_what_failed(monkeypatch):
    trawl_seat = seat(3, issue="https://github.com/connabyss/trawl/issues/136")
    monkeypatch.setattr(hiring, "fetch", lambda *a: {"seats": [trawl_seat]})
    monkeypatch.setattr(hiring.ch_sim, "current_score", lambda: None)
    bite_gh, trawl_gh = FakeGH(fail=["/issues/1/comments"]), FakeGH()
    clerk = FakeClerk(bite_gh)
    try:
        hiring.run(clerk, "connabyss/bite")  # the ledger post fails
    except OSError:
        pass
    clerk.gh = trawl_gh
    hiring.run(clerk, "connabyss/trawl")
    assert trawl_gh.posts == ["/repos/connabyss/trawl/issues/136/comments"]  # the trawl client posts on trawl
    clerk.gh = bite_gh
    bite_gh.fail.clear()
    hiring.run(clerk, "connabyss/bite")
    assert bite_gh.posts == ["/repos/connabyss/bite/issues/1/comments"]  # the ledger post, retried once
    clerk.gh = trawl_gh
    hiring.run(clerk, "connabyss/trawl")
    assert len(trawl_gh.posts) == 1, "the seat comment must not be posted twice"


def test_ch_sim_grade_reports_what_it_learned_from_even_with_nothing_held_out(monkeypatch):
    monkeypatch.setattr(ch_sim, "split", lambda rows: (rows, []))
    assert ch_sim.grade([{"item": "a", "verdict": "yes"}] * 6, lambda l, i: "yes")["learned_from"] == 6


def test_ch_sim_never_votes_with_a_grade_from_another_model(monkeypatch):
    monkeypatch.setattr(ch_sim, "current_score", lambda: {"accuracy": 0.9, "cases": 10, "model": "old"})
    verdict, line = ch_sim.vote({"lmstudio_model": "new"}, "an idea")
    assert verdict is None and "not the model loaded now" in line


def test_scout_says_how_many_terms_it_checked():
    entry = dict(ENTRY, data=",".join(str(i) for i in range(1, 42)))
    assert "the first 40 of the 41 terms" in scout.issue_body(entry, "p", "o", "m")


def test_scout_keeps_a_match_whose_post_failed_and_posts_it_next_time():
    gh = FakeGH(fail=["/issues"])
    clerk = FakeClerk(gh)
    st = {"pending": {"a": "A390001", "entry": ENTRY, "program": "p", "out": "o", "who": "m"}}
    try:
        scout.post(clerk, "connabyss/trawl", st)
    except OSError:
        pass
    assert "pending" in st
    gh.fail.clear()
    scout.post(clerk, "connabyss/trawl", st)
    assert "pending" not in st and st["posted"] == "A390001" and gh.posts == ["/repos/connabyss/trawl/issues"]


def test_scout_keeps_model_text_inside_its_code_block():
    body = scout.issue_body(ENTRY, "1 2 3\n```\n# not code anymore", "1 2 3", "m")
    assert "````\n1 2 3\n```\n# not code anymore\n````" in body


class Brain:
    def local_up(self):
        return True


def test_taste_is_marked_done_only_after_its_post_goes_through(monkeypatch):
    monkeypatch.setattr(ch_sim, "load", lambda: [{"item": "x", "verdict": "yes"}] * 6)
    monkeypatch.setattr(ch_sim, "evaluate", lambda cfg: {"accuracy": 0.5, "right": 1, "cases": 2, "learned_from": 4})
    gh = FakeGH(fail=["/issues/1/comments"])
    clerk = FakeClerk(gh)
    clerk.brain = Brain()
    try:
        ch_sim.run(clerk, "connabyss/bite")
    except OSError:
        pass
    assert "month" not in clerk.state["taste"], "a failed post must be tried again"
    gh.fail.clear()
    ch_sim.run(clerk, "connabyss/bite")
    assert gh.posts == ["/repos/connabyss/bite/issues/1/comments"] and clerk.state["taste"]["verdicts"] == 6


def test_taste_off_takes_away_the_vote(monkeypatch, tmp_path):
    monkeypatch.setattr(ch_sim, "HERE", tmp_path)
    monkeypatch.setattr(ch_sim, "current_score", lambda: {"accuracy": 0.9, "cases": 10, "model": "m"})
    monkeypatch.setattr(ch_sim, "load", lambda: [])
    monkeypatch.setattr(ch_sim, "ask", lambda *a: {"verdict": "yes", "why": "fits"})
    assert ch_sim.vote({"lmstudio_model": "m"}, "idea")[0] == "yes"
    (tmp_path / "TASTE_OFF").write_text("", encoding="utf-8")
    assert ch_sim.vote({"lmstudio_model": "m"}, "idea")[0] is None


def test_scout_tries_again_when_the_copy_fails(monkeypatch):
    monkeypatch.setattr(scout, "fetch", lambda url: [])
    clerk = FakeClerk(FakeGH())
    clerk.brain = Brain()
    clerk._now = clerk._now.replace(day=6)  # a Wednesday
    clerk.cfg.update(lmstudio_url="u")

    def broken(repo):
        raise OSError("git said no")
    clerk.fresh_copy = broken
    try:
        scout.run(clerk, scout.REPO)
    except OSError:
        pass
    assert "week" not in clerk.state.get(scout.STATE, {}), "a failed copy must not use up the week"


def test_a_late_retry_counts_as_the_new_weeks_issue():
    clerk = FakeClerk(FakeGH())
    st = {"week": "2027-W01", "pending": {"a": "A390001", "entry": ENTRY, "program": "p", "out": "o", "who": "m"}}
    scout.post(clerk, "connabyss/trawl", st, "2027-W02")
    assert st["week"] == "2027-W02"


def test_hiring_post_never_shows_an_empty_line_for_a_seat_without_what_or_catch():
    # 12-09: the first live hire (Asset librarian) posted "What it does:" empty and "Honest catch: none known".
    seat = {"name": "Asset librarian", "dept": "Design", "rank": 11, "runs_on": "A",
            "note": "no record of where each image/sound came from", "move": "One CREDITS page.",
            "issue": "https://github.com/connabyss/bite/issues/365"}
    body = hiring.post_body("2026-12", seat, "")
    assert "**The gap today:** no record of where each image/sound came from" in body
    assert "What it does:** \n" not in body and "What it does" not in body and "none known" not in body
    assert "**The exceptional move:** One CREDITS page." in body


def test_hiring_vote_prompt_falls_back_to_the_note_when_a_seat_has_no_what(monkeypatch):
    s = dict(seat(11), note="no record of where each image/sound came from", move="One CREDITS page.")
    s.pop("what", None)
    monkeypatch.setattr(hiring, "fetch", lambda *a: {"seats": [s]})
    asked = []
    monkeypatch.setattr(hiring.ch_sim, "vote", lambda cfg, text: (asked.append(text), (None, ""))[1])
    hiring.run(FakeClerk(FakeGH()), "connabyss/bite")
    assert asked and "no record of where each image/sound came from" in asked[0], asked


def test_job_posts_never_write_a_bare_number_github_would_link_to_an_issue():
    # "seat #11" linked to bite's old "Test issue #11" (CH caught it twice). Only the seat's own issue link may
    # carry a number; ranks are written as words.
    import re
    seat = {"name": "Asset librarian", "rank": 11, "runs_on": "A", "issue": "https://github.com/connabyss/bite/issues/365",
            "note": "no license receipts", "move": "one receipt per asset"}
    for rank, word in ((11, "the 11th seat"), (1, "the 1st seat"), (22, "the 22nd seat"), (103, "the 103rd seat")):
        body = hiring.post_body("2026-12", dict(seat, rank=rank), "")
        assert word in body
        assert not re.search(r"(?<![\w/&])#\d", body), body
    assert not re.search(r"(?<![\w/&])#\d", hiring.comment_body("2026-12"))


def test_the_hiring_note_strangers_read_has_no_in_house_words():
    # CH 12-14: robot text must be followable by a stranger; "seat", "org chart", "the ranks did" meant nothing to one
    body = hiring.comment_body("2026-12")
    for word in ("seat", "org chart", "the company", "ranks did", "Night Clerk", "hire"):
        assert word not in body, word
    assert "Comment to claim it" in body
