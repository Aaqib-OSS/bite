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
                             "points": [{"quote": "drag across any stretch of the day",
                                     "problem": "It doesn't say whether dragging also works on a phone screen.",
                                     "better": "Drag (or swipe on a phone) across any stretch of the day."}],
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


def test_posts_a_newcomers_read_once_per_commit_with_a_better_sentence_for_each_point():
    c = Clerk()
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    assert len(c.posted) == 1
    repo, n, body, mark = c.posted[0]
    assert (repo, n, mark) == ("connabyss/connabyss.github.io", 7, eb.MARK)
    assert body.startswith(eb.MARK) and "could trip up a newcomer" in body and "only partly" in body
    assert "- \u201cdrag across any stretch of the day\u201d: It doesn't say whether dragging" in body
    assert "  - Try: Drag (or swipe on a phone) across any stretch of the day." in body
    assert "Words that would lose" not in body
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
    c.brain = Brain(read={"new_part": "zoom", "points": [], "clear": True},
                    match={"match": "yes", "missing": "nothing"})
    c.comments.append({"body": eb.MARK + " old read"})
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    assert c.posted == [("connabyss/connabyss.github.io", 7, "", eb.MARK)]  # only the old read taken off
    assert c.state["explain_back"]["connabyss/connabyss.github.io#7"] == "abc1234def"


def test_unclear_with_no_reason_in_plain_words_is_not_a_verdict():
    c = Clerk()
    c.brain = Brain(read={"new_part": "zoom", "points": [], "clear": False},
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
    body = eb.body("abc1234", {"room": {"new_part": long, "clear": False, "points": [
        {"quote": "zoom", "problem": "word " * 60 + "end.", "better": "A fine sentence here."},
        {"quote": "zoom", "problem": "A fine problem sentence here.", "better": "word " * 70 + "end."}]}}, None,
                   lambda t, limit=600: " ".join(str(t).split())[:limit])
    assert "...." not in body and "…" not in body
    assert "reads it: The new part shows a timeline.\n" in body and "Try:" not in body
    assert "Explain it back" not in body

def test_a_page_the_model_left_blank_is_tried_again_next_pass():
    c = Clerk()
    c.brain = Brain(read={"new_part": "", "points": [], "clear": False})
    two = {**TEXT, "pages": {**TEXT["pages"], "home": TEXT["pages"]["room"]}}
    bad = {"new_part": "a page", "points": [{"quote": "drag across any stretch of the day",
                                     "problem": "It doesn't say whether dragging also works on a phone screen.",
                                     "better": "Drag (or swipe on a phone) across any stretch of the day."}], "clear": False}
    reads = iter([bad,
                  {"new_part": "", "points": [], "clear": False}])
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
    reads = [u for u in c.brain.calls if "The reader read" not in u]
    assert len(reads) == 1 and "home" not in reads[0].split("\n")[0]
    assert len(c.posted) == 1 and "connabyss/connabyss.github.io#7" not in c.state["explain_back"]


def test_reads_only_the_pages_the_pull_request_changed_and_compares_only_their_new_part():
    # trawl PR 153 (12-10): it touched README only, yet the playground got a read too, and the verdict said
    # "does not match" because it judged whole pages against a pull request about one new section
    c = Clerk()
    c.files[:] = c.files[:1] + [{"filename": "src/engine.py", "patch": "+x"}]  # room's file, and code
    two = {**TEXT, "pages": {**TEXT["pages"], "home": TEXT["pages"]["room"]}}
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(two))
    reads = [u for u in c.brain.calls if "The reader read" not in u]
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


def _p(quote, problem, better="Drag across the day to zoom in on any robot run."):
    return {"quote": quote, "problem": problem, "better": better}


def test_short_folded_and_only_points_about_the_changed_lines_hold_up():
    # 12-15 bite PR 512: it graded lines the pull request didn't touch, copied page lines, and only complained
    c = Clerk()
    c.brain = Brain(read={"new_part": "the timeline zooms", "clear": False, "points": [
        _p("38 robots", "I can't tell what the 38 robots do or who runs them at all."),  # not a changed line
        _p("quantum flux", "Nothing says what quantum flux means for the timeline here."),  # made up
        _p("drag across", "Every bot run as a thread."),  # copied off the page
        _p("drag across", "Too short."),
        _p("drag across", "quotes_exactly_appear_in_page':['Siege unbroken 18 days'] and more words here"),
        _p("drag across", "It never says how to get back out of the zoomed view.", "drag across"),  # no better
        _p("Drag across", "It never says how to get back out of the zoomed view again.",
           "Drag across any stretch of the day; double-click to zoom back out."),
        _p("a link to its log", "It doesn't say where the log lives or whether you need to sign in."),
        _p("how long it took", "A third honest point that should be cut because two is the most."),
        "not a point at all"]},
                    match={"match": "no", "missing": "that the timeline zooms"})
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    body = c.posted[0][2]
    top, folded = body.split("<details>", 1)
    assert "A newcomer would miss: that the timeline zooms" in top and "Try:" not in top
    assert folded.rstrip().endswith("</details>")
    assert body.count("  - Try:") == 2 and "third" not in body
    assert "double-click to zoom back out" in body and "where the log lives" in body
    assert "38 robots" not in body and "quantum" not in body and "Every bot run" not in body
    assert "Too short" not in body and "quotes_" not in body


def test_a_point_needs_a_real_changed_phrase_and_a_new_sentence():
    # Proof Gate on bite PR 513: a stopword like "the" matched every diff, and a "better" sentence could repeat the
    # problem word for word
    problem = "It never says how to get back out of the zoomed view."
    new = "Zoom the timeline : drag across any stretch of the day to see each robot run up close"
    keep = _p("drag across", problem, "Drag across the day; double-click to zoom back out.")
    assert eb.points([keep], TEXT["pages"]["room"], new) == [keep]
    for quote in ("the", "Zoom", "to see", "rag acros"):  # a stopword, one word, too short, half a word
        assert eb.points([{**keep, "quote": quote}], TEXT["pages"]["room"], new) == [], quote
    assert eb.points([{**keep, "better": problem}], TEXT["pages"]["room"], new) == []
    assert eb.points([{**keep, "better": problem.rstrip(".") + "!"}], TEXT["pages"]["room"], new) == []
    # a real run on past-forever (12-15): a fragment with a stray quote mark went out as the "better" sentence
    for broken in ('write a checker program that validates a given answer"', "Drag across the day and zoom in",
                   'Drag across "any stretch of the day to zoom in.'):
        assert eb.points([{**keep, "better": broken}], TEXT["pages"]["room"], new) == [], broken
    assert eb.points([{**keep, "better": "Copy and paste the following two commands into your terminal:"}],
                     TEXT["pages"]["room"], new)


def test_the_instructions_leaking_into_the_read_are_never_shown():
    body = eb.body("abc1234", {"room": {"new_part": "clear is true", "clear": False, "points": [
        _p("drag across", "It never says how to get back out of the zoomed view.",
           "Drag across the day; double-click to zoom back out.")]}}, None, lambda t, limit=600: t[:limit])
    assert "clear is true" not in body and "  - Try: Drag across the day" in body
    assert "keep everything" not in eb.READ_SYSTEM and "still says everything the original promised" in eb.READ_SYSTEM
    assert "never say a command or snippet is missing" in eb.READ_SYSTEM


def test_the_model_reads_as_a_developer_and_judges_only_the_new_part():
    assert "AI coding tool" in eb.READ_SYSTEM and "Never flag everyday developer words" in eb.READ_SYSTEM
    assert "Judge ONLY the new part" in eb.READ_SYSTEM and "at most two points" in eb.READ_SYSTEM
    assert eb.READ_SCHEMA["properties"]["points"]["items"]["required"] == ["quote", "problem", "better"]
    assert "jargon" not in eb.READ_SCHEMA["properties"] and eb.MAX_POINTS == 2


def test_a_read_left_from_an_earlier_commit_comes_off_when_no_page_changes_any_more():
    c = Clerk()
    c.files[:] = [{"filename": "art.png"}, {"filename": "room.md", "patch": "+not the page the gate renders"}]
    c.comments.append({"id": 1, "body": eb.MARK + " an old read"})
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(TEXT))
    assert c.posted == [("connabyss/connabyss.github.io", 7, "", eb.MARK)] and c.brain.calls == []
    assert c.state["explain_back"]["connabyss/connabyss.github.io#7"] == "abc1234def"


def test_two_points_at_most_across_the_whole_section_and_a_trailing_ellipsis_is_dropped():
    c = Clerk()  # room.html and ./README.md both changed
    c.files[1]["patch"] = "+Run the robots from the home page, and each one tells you what it did with a short note."
    two = {**TEXT, "pages": {"room": TEXT["pages"]["room"], "home": {"phone": {
        "title": "Home", "all_text": "a1 a2 a3 a4 a5 robots Siege thread"}}}}
    reads = iter([{"new_part": "zoom", "clear": False, "points": [
                      _p("drag across", "I cannot tell what this new drag gesture does on a phone...")]},
                  {"new_part": "home", "clear": False, "points": [
                      _p("Run the robots", "Nothing on the home page says how you run the robots from here."),
                      _p("a short note", "It doesn't say where the short note shows up after a run."),
                      _p("each one tells you", "A third point that the two-point limit should leave out.")]}])
    c.brain.local = lambda system, user, schema: ({"match": "yes", "missing": ""} if "match" in schema["properties"]
                                                  else next(reads))
    eb.run(c, "connabyss/connabyss.github.io", opener=opener_for(two))
    body = c.posted[0][2]
    assert body.count("  - Try:") == 2 and "gesture" not in body and "third point" not in body
    assert "**home** could trip up a newcomer" in body


def test_a_quote_the_model_cut_short_keeps_only_its_whole_sentences():
    # 12-12 trawl PR 176: "...prints its first 30 terms (only 20 are shown) in fewer tokens…" went out cut mid-sentence
    clean = lambda t, n: t
    assert eb.whole(clean, "Write a short program. It prints its first 30 terms in fewer tokens…", 240) == \
        "Write a short program."
    assert eb.whole(clean, "It prints its first 30 terms in fewer tokens...", 240) == ""
    assert eb.whole(clean, "A whole sentence.", 240) == "A whole sentence."
