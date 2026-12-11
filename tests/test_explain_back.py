"""Tests for Night Clerk's explain-it-back job (bot/explain_back.py). No network, no model: all faked."""

import io
import json
import sys
from pathlib import Path

BOT = Path(__file__).parent.parent / "bot"
sys.path.insert(0, str(BOT))
import explain_back as eb  # noqa: E402

TEXT = {"head_sha": "abc1234def", "pr": 7, "pages": {"room": {"phone": {
    "title": "Machine Room", "headings": ["Machine Room"], "images": [{"src": "a.png", "alt": "the art"}],
    "first_screen_text": "Every bot run as a thread. 38 robots. Siege unbroken 18 days.",
    "all_text": "Every bot run as a thread. 38 robots. Siege unbroken 18 days. workflow_run counts."}}}}


class Brain:
    def __init__(self, read=None, match=None):
        self.calls = []
        self.read = read or {"new_part": "the timeline can now be zoomed",
                             "jargon": ["Siege", "workflow_run", "quantum flux"],
                             "confusing": ["I don't know what a thread means on a page about robots."],
                             "clear": False}
        self.match = match or {"match": "partly", "missing": "what the Siege is"}

    def local_up(self):
        return True

    def local(self, system, user, schema):
        self.calls.append(user)
        return self.match if "match" in schema["properties"] else self.read


class Clerk:
    def __init__(self, repos=("connabyss/connabyss.github.io",)):
        self.cfg = {"explain_back_repos": list(repos)}
        self.state, self.logs, self.posted = {}, [], []
        self.brain = Brain()
        self.prs = [{"number": 7, "title": "Room: zoom", "body": "<!-- x -->Makes the timeline zoomable.",
                     "head": {"sha": "abc1234def", "repo": {"full_name": "connabyss/connabyss.github.io"}}}]
        self.files = [{"filename": "room.html", "patch": "@@ -1 +1 @@\n-old\n+<p>Zoom the **timeline**: drag across any stretch of the day to see each robot run up close, with its name, how long it took and a link to its log.</p>"},
                      {"filename": "README.md", "patch": "+A new line"}]
        prs, files = self.prs, self.files
        self.comments = []
        comments = self.comments
        self.gh = type("G", (), {"pages": lambda self, path, limit=10: files if path.endswith("/files") else
                                 comments if path.endswith("/comments") else prs})()

    def log(self, msg):
        self.logs.append(msg)

    def post_or_edit(self, repo, number, body, mark=None, comments=None):
        self.posted.append((repo, number, body, mark))

    def card_of(self, comments, mark):
        return (comments[0], {mark: comments[0]["body"]}) if comments else (None, {})


GATE = {"pages": [{"name": "room", "html": "room.html", "markdown": "room.md"},  # the gate renders html first
                  {"name": "home", "markdown": "./README.md"}]}


def opener_for(data, gate=GATE):
    def opener(url, timeout=30):
        return io.BytesIO(json.dumps(gate if url.endswith("ship-gate.json") else data).encode())
    return opener


def test_posts_a_strangers_read_once_per_commit_with_only_real_jargon():
    c = Clerk()
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    assert len(c.posted) == 1
    repo, n, body, mark = c.posted[0]
    assert (repo, n, mark) == ("connabyss/connabyss.github.io", 7, eb.MARK)
    assert body.startswith(eb.MARK) and "could trip up a newcomer" in body and "only partly" in body
    assert "`Siege`" in body and "`workflow_run`" in body
    assert "quantum flux" not in body  # the model made it up: it's not on the page
    assert "<!-- x -->" not in c.brain.calls[-1]  # the pull request's hidden comments never reach the model
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    assert len(c.posted) == 1  # same commit: nothing new to say


def test_waits_until_the_gate_has_looked_at_this_commit():
    c = Clerk()
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for({**TEXT, "head_sha": "old0000"}))
    assert c.posted == []
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(None))
    assert c.posted == []


def test_only_listed_repos_and_never_a_fork():
    c = Clerk(repos=())
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    assert c.posted == []
    c = Clerk()
    c.prs[0]["head"]["repo"] = {"full_name": "someone/fork"}
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    assert c.posted == []


def test_a_page_that_reads_fine_gets_no_comment_and_an_old_one_comes_off():
    # CH 12-11: a second robot voice on a pull request is only worth it when there's a real problem
    c = Clerk()
    c.brain = Brain(read={"new_part": "zoom", "jargon": [], "confusing": [], "clear": True},
                    match={"match": "yes", "missing": "nothing"})
    c.comments.append({"body": eb.MARK + " old read"})
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    assert c.posted == [("connabyss/connabyss.github.io", 7, "", eb.MARK)]  # only the old read taken off
    assert c.state["explain_back"]["connabyss/connabyss.github.io#7"] == "abc1234def"


def test_unclear_with_no_reason_in_plain_words_is_not_a_verdict():
    c = Clerk()
    c.brain = Brain(read={"new_part": "zoom", "jargon": [], "confusing": [], "clear": False},
                    match={"match": "partly", "missing": "x"})
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    assert c.posted == []


def test_a_small_wording_fix_is_never_graded():
    # connabyss PR 110: a one-word change got "isn't clear yet"
    c = Clerk()
    c.files[0]["patch"] = "@@ -1 +1 @@\n-every wiggle\n+every spike"
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    assert c.posted == [] and c.brain.calls == []


def test_no_sentence_is_ever_cut_short():
    long = "The new part shows a timeline. " + "It goes on and on about robots " * 12 + "and ends here."
    body = eb.body("abc1234", {"room": {"new_part": long, "jargon": [], "clear": False,
                                        "confusing": ["word " * 60 + "end."]}}, None,
                   lambda t, limit=600: " ".join(str(t).split())[:limit])
    assert "...." not in body and "…" not in body
    assert "reads it: The new part shows a timeline.\n" in body and "Confusing" not in body
    assert "Explain it back" not in body

def test_a_page_the_model_left_blank_is_tried_again_next_pass():
    c = Clerk()
    c.brain = Brain(read={"new_part": "", "jargon": [], "confusing": [], "clear": False})
    two = {**TEXT, "pages": {**TEXT["pages"], "home": TEXT["pages"]["room"]}}
    bad = {"new_part": "a page", "jargon": ["Siege"], "confusing": [], "clear": False}
    reads = iter([bad,
                  {"new_part": "", "jargon": [], "confusing": [], "clear": False}])
    c.brain.local = lambda system, user, schema: ({"match": "yes", "missing": ""} if "match" in schema["properties"]
                                                  else next(reads, bad))
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(two))
    assert len(c.posted) == 1 and "connabyss/connabyss.github.io#7" not in c.state["explain_back"]
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(two))
    assert len(c.posted) == 2 and c.state["explain_back"]["connabyss/connabyss.github.io#7"] == "abc1234def"


def test_a_page_the_gate_could_not_check_is_never_read_and_the_commit_stays_open():
    c = Clerk()
    broken = {**TEXT, "pages": {**TEXT["pages"], "home": {"error": "could not check it: TimeoutError"}}}
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(broken))
    reads = [u for u in c.brain.calls if "The stranger read" not in u]
    assert len(reads) == 1 and "home" not in reads[0].split("\n")[0]
    assert len(c.posted) == 1 and "connabyss/connabyss.github.io#7" not in c.state["explain_back"]


def test_reads_only_the_pages_the_pull_request_changed_and_compares_only_their_new_part():
    # trawl PR 153 (12-10): it touched README only, yet the playground got a read too, and the verdict said
    # "does not match" because it judged whole pages against a pull request about one new section
    c = Clerk()
    c.files[:] = c.files[:1] + [{"filename": "src/engine.py", "patch": "+x"}]  # room's file, and code
    two = {**TEXT, "pages": {**TEXT["pages"], "home": TEXT["pages"]["room"]}}
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(two))
    reads = [u for u in c.brain.calls if "The stranger read" not in u]
    assert len(reads) == 1 and reads[0].startswith("Page 'room'")
    assert "Zoom the timeline" in reads[0]  # the new part, without its markup
    body = c.posted[0][2]
    assert "**home**" not in body and c.state["explain_back"]["connabyss/connabyss.github.io#7"] == "abc1234def"


def test_a_pull_request_that_changes_no_page_gets_no_section():
    c = Clerk()
    c.files[:] = [{"filename": ".github/fresh_catch.py", "patch": "+x = 1"}]
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    assert c.posted == [] and c.brain.calls == []
    assert c.state["explain_back"]["connabyss/connabyss.github.io#7"] == "abc1234def"


def test_no_gate_config_means_no_guessing():
    c = Clerk()
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT, gate="not json {"))
    assert c.posted == [] and "connabyss/connabyss.github.io#7" not in c.state.get("explain_back", {})


def test_short_folded_and_no_raw_page_lines():
    c = Clerk()
    c.brain = Brain(read={"new_part": "the timeline zooms", "jargon": [f"w{i}" for i in range(9)] + ["Siege"],
                          "confusing": ["Every bot run as a thread.", "Siege",  # copied off the page / a scrap
                                        "quotes_exactly_appear_in_page':['Siege unbroken 18 days', 'robots'] and more",
                                        "I can't tell what the 38 robots do or who runs them at all.",
                                        "It never says what unbroken means for a siege that has no attacker.",
                                        "Nothing tells me why workflow_run counts would matter to a visitor here.",
                                        "A fourth honest point that should be cut because three is the most."],
                          "clear": False},
                    match={"match": "no", "missing": "that the timeline zooms"})
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    body = c.posted[0][2]
    top, folded = body.split("<details>", 1)
    assert "A stranger would miss: that the timeline zooms" in top and "Confusing" not in top
    assert folded.rstrip().endswith("</details>")
    assert body.count("- Confusing:") == 3 and "fourth" not in body
    assert "Every bot run as a thread" not in body and "- Confusing: Siege" not in body and "quotes_" not in body


def test_a_read_left_from_an_earlier_commit_comes_off_when_no_page_changes_any_more():
    c = Clerk()
    c.files[:] = [{"filename": "art.png"}, {"filename": "room.md", "patch": "+not the page the gate renders"}]
    c.comments.append({"id": 1, "body": eb.MARK + " an old read"})
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    assert c.posted == [("connabyss/connabyss.github.io", 7, "", eb.MARK)] and c.brain.calls == []
    assert c.state["explain_back"]["connabyss/connabyss.github.io#7"] == "abc1234def"


def test_both_limits_hold_across_the_whole_section_and_a_trailing_ellipsis_is_dropped():
    c = Clerk()  # room.html and ./README.md both changed
    two = {**TEXT, "pages": {"room": TEXT["pages"]["room"], "home": {"phone": {
        "title": "Home", "all_text": "a1 a2 a3 a4 a5 robots Siege thread"}}}}
    reads = iter([{"new_part": "zoom", "jargon": ["Every", "bot", "run", "38", "robots"], "clear": False,
                   "confusing": ["The page never says who the robots work for at all.",
                                 "It is not clear why a siege would last eighteen days.",
                                 "I cannot tell what this new button does..."]},
                  {"new_part": "home", "jargon": ["a1", "a2", "a3", "a4", "a5"], "clear": False,
                   "confusing": ["Nothing on the home page says what a thread is here.",
                                 "The robots appear with no word on what they actually do."]}])
    c.brain.local = lambda system, user, schema: ({"match": "yes", "missing": ""} if "match" in schema["properties"]
                                                  else next(reads))
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(two))
    body = c.posted[0][2]
    assert body.count("- Confusing:") == 3 and "button" not in body
    assert "`a1`" not in body and body.split("<details>")[1].count("`") == 2 * eb.MAX_JARGON
    assert "**room**, **home** could trip up a newcomer" in body
