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
        self.read = read or {"what_it_is": "a status page for someone's bots", "what_to_do": "look around",
                             "jargon": ["Siege", "workflow_run", "quantum flux"], "confusing": ["what a thread is"],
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
        prs = self.prs
        self.gh = type("G", (), {"pages": lambda self, path, limit=10: prs})()

    def log(self, msg):
        self.logs.append(msg)

    def post_or_edit(self, repo, number, body, mark=None):
        self.posted.append((repo, number, body, mark))


def opener_for(data):
    def opener(url, timeout=30):
        return io.BytesIO(json.dumps(data).encode())
    return opener


def test_posts_a_strangers_read_once_per_commit_with_only_real_jargon():
    c = Clerk()
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    assert len(c.posted) == 1
    repo, n, body, mark = c.posted[0]
    assert (repo, n, mark) == ("connabyss/connabyss.github.io", 7, eb.MARK)
    assert body.startswith(eb.MARK) and "not clear yet" in body and "partly matches" in body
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


def test_a_clear_page_that_matches_says_so_without_a_missing_line():
    c = Clerk()
    c.brain = Brain(read={"what_it_is": "a page", "what_to_do": "zoom", "jargon": [], "confusing": [], "clear": True},
                    match={"match": "yes", "missing": "nothing"})
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    body = c.posted[0][2]
    assert "**room**: clear" in body and "**matches**." in body and "Still missing" not in body


def test_a_page_the_model_left_blank_is_tried_again_next_pass():
    c = Clerk()
    c.brain = Brain(read={"what_it_is": "", "what_to_do": "", "jargon": [], "confusing": [], "clear": False})
    two = {**TEXT, "pages": {**TEXT["pages"], "home": TEXT["pages"]["room"]}}
    reads = iter([{"what_it_is": "a page", "what_to_do": "look", "jargon": [], "confusing": [], "clear": True},
                  {"what_it_is": "", "what_to_do": "", "jargon": [], "confusing": [], "clear": False}])
    c.brain.local = lambda system, user, schema: ({"match": "yes", "missing": ""} if "match" in schema["properties"]
                                                  else next(reads, {"what_it_is": "a page", "what_to_do": "look",
                                                                    "jargon": [], "confusing": [], "clear": True}))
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
