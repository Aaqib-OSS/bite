"""The PR desk (.github/pr_desk.py) with a fake GitHub: no network. Runs under pytest or on its own
(python3 tests/test_pr_desk.py). The same file lives in bite, trawl and Past Forever."""
import datetime as dt
import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("pr_desk", ROOT / ".github" / "pr_desk.py")
desk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(desk)

TEMPLATE = (ROOT / ".github" / "pull_request_template.md").read_text(encoding="utf-8")
NOW = dt.datetime(2026, 12, 20, tzinfo=dt.timezone.utc)
BOT = {"login": "github-actions[bot]", "type": "Bot"}


def filled(how="Ran `python -m pytest`: 12 passed.", fixes="Fixes #31"):
    return (TEMPLATE.replace("## What changed and why\n", "## What changed and why\n\nHandle an empty file.\n")
            .replace("## How you checked it\n", f"## How you checked it\n\n{how}\n")
            .replace("Fixes #\n", fixes + "\n"))


class FakeGH:
    def __init__(self, pulls=(), issues=None, can_assign=True):
        self.repo = "connabyss/x"
        self.open = [p for p in pulls if p["state"] == "open"]
        self.closed = [p for p in pulls if p["state"] == "closed"]
        self.issues = issues or {}
        self.said = {}
        self.can_assign = can_assign
        self.log = []
        self.next_id = 1

    def pulls(self, state):
        return self.open if state == "open" else self.closed

    def comments(self, n):
        return list(self.said.get(n, []))

    def issue(self, n):
        if n not in self.issues:
            raise subprocess.CalledProcessError(1, "gh", stderr="Not Found")
        return self.issues[n]

    def comment(self, cid):
        return next((c for cs in self.said.values() for c in cs if c["id"] == cid), None)

    def post(self, n, body):
        self.said.setdefault(n, []).append({"id": self.next_id, "user": BOT, "body": body})
        self.next_id += 1
        self.log.append(("post", n))

    def edit(self, cid, body):
        for cs in self.said.values():
            for c in cs:
                if c["id"] == cid:
                    c["body"] = body
        self.log.append(("edit", cid))

    def assign(self, n, who):
        if self.can_assign:
            self.issues[n]["assignees"].append({"login": who})
        return self.can_assign

    def unassign(self, n, who):
        self.issues[n]["assignees"] = [a for a in self.issues[n]["assignees"] if a["login"] != who]
        self.log.append(("unassign", n))


def pr(n=7, title="fix: handle an empty file", body=None, who="amy", state="open", merged=False,
       created="2026-12-19T00:00:00Z"):
    return {"number": n, "title": title, "body": filled() if body is None else body, "state": state,
            "user": {"login": who, "type": "User"}, "created_at": created,
            "closed_at": "2026-12-19T12:00:00Z" if state == "closed" else None,
            "merged_at": "2026-12-19T12:00:00Z" if merged else None}


def starter(n=31, label="good first issue", state="open"):
    return {"number": n, "state": state, "labels": [{"name": label}], "assignees": []}


def note(gh, n=7):
    return [c["body"] for c in gh.said.get(n, []) if desk.CHECK in c["body"]]


def test_the_template_has_two_boxes_and_the_two_parts():
    assert TEMPLATE.count("- [ ]") == 2
    assert "## What changed and why" in TEMPLATE and "## How you checked it" in TEMPLATE and "\nFixes #\n" in TEMPLATE


def test_the_template_as_opened_is_missing_how_you_checked_it():
    assert desk.how_you_checked(TEMPLATE) == ""  # its comment and the empty "Fixes #" don't count
    assert desk.how_you_checked(filled()) == "Ran `python -m pytest`: 12 passed."
    assert desk.how_you_checked("Fixed it.") is None  # no heading at all


def test_a_check_written_as_a_ticked_box_still_counts():
    assert desk.how_you_checked(filled(how="- [x] Ran `python -m pytest`: 12 passed.")) == \
        "Ran `python -m pytest`: 12 passed."
    assert not desk.how_you_checked(filled(how="- [ ]"))


def test_conventional_titles():
    for ok in ["fix: x", "feat(recent): add --jobs", "docs!: rename", "fix(i18n): Indonesian", "i18n: add Indonesian"]:
        assert desk.title_ok(ok), ok
    for bad in ["Fix the thing", "fix:x", "fixed: x", "update README", "", None, "feat(): x"]:
        assert not desk.title_ok(bad), bad


def test_fix_refs_reads_closing_words_only():
    assert desk.fix_refs("fix: x (Fixes #4)", "Closes #12, resolves: #13\nsee #99\n<!-- Fixes #5 -->") == [4, 12, 13]
    assert desk.fix_refs("", "Fixes #\nFixes #4150") == [4150]


def test_one_friendly_note_then_a_check_mark_and_never_a_second_note():
    p = pr(title="Update the README", body=TEMPLATE)
    gh = FakeGH([p])
    desk.sweep(gh, "connabyss", NOW)
    [text] = note(gh)
    assert "Two small things" in text and "Conventional Commit" in text and "How you checked it" in text
    assert "Nothing here blocks" in text
    desk.sweep(gh, "connabyss", NOW)  # nothing changed: no second note, no edit
    assert [x for x in gh.log if x[0] == "post" and x[1] == 7] == [("post", 7)] and ("edit", 1) not in gh.log
    p["title"] = "docs: update the README"
    desk.sweep(gh, "connabyss", NOW)
    [text] = note(gh)
    assert "One small thing" in text and "Conventional Commit" not in text
    p["body"] = filled()
    desk.sweep(gh, "connabyss", NOW)
    [text] = note(gh)
    assert text.endswith("✅ Title and \"How you checked it\" both look good. Thanks!")


def test_on_a_first_pull_request_the_note_rides_inside_the_welcome_hello():
    p = pr(title="Update the README")
    gh = FakeGH([p])
    hello = "Hi @amy, thanks for your first pull request!\n\n<sub>This hello is automatic.</sub>\n" + desk.HELLO + "\n<!-- ask -->"
    gh.said[7] = [{"id": 5, "user": BOT, "body": hello}]
    desk.sweep(gh, "connabyss", NOW)
    [body] = [c["body"] for c in gh.said[7]]  # still one comment
    assert body.startswith("Hi @amy") and "Conventional Commit" in body and body.endswith(desk.HELLO + "\n<!-- ask -->")
    p["title"] = "docs: update the README"
    desk.sweep(gh, "connabyss", NOW)
    [body] = [c["body"] for c in gh.said[7]]
    assert "✅ Title" in body and "Conventional Commit" not in body and body.count(desk.CHECK) == 1
    assert body.startswith("Hi @amy") and body.endswith(desk.HELLO + "\n<!-- ask -->")


def test_a_brand_new_pull_request_waits_for_the_hello_first():
    gh = FakeGH([pr(title="Update", created="2026-12-19T23:55:00Z")])
    desk.sweep(gh, "connabyss", NOW)
    assert note(gh) == []


def test_a_good_pull_request_gets_no_note_at_all():
    gh = FakeGH([pr()])
    desk.sweep(gh, "connabyss", NOW)
    assert note(gh) == []


def test_no_note_for_the_owner_bots_or_pull_requests_from_before_the_desk():
    old = pr(n=8, title="Update", body="x", created="2026-12-01T00:00:00Z")
    mine = pr(n=9, title="Update", body="x", who="connabyss")
    bot = pr(n=10, title="Update", body="x")
    bot["user"]["type"] = "Bot"
    gh = FakeGH([old, mine, bot])
    desk.sweep(gh, "connabyss", NOW)
    assert note(gh, 8) == note(gh, 9) == note(gh, 10) == []


def test_a_pasted_mark_from_a_person_is_not_our_note():
    gh = FakeGH([pr(title="Update")])
    gh.said[7] = [{"id": 99, "user": {"login": "eve", "type": "User"}, "body": desk.CHECK + " fake"}]
    desk.sweep(gh, "connabyss", NOW)
    assert len(note(gh)) == 2 and ("post", 7) in gh.log


def test_a_fix_claims_its_starter_once_and_assigns_them():
    gh = FakeGH([pr()], {31: starter()})
    desk.sweep(gh, "connabyss", NOW)
    desk.sweep(gh, "connabyss", NOW)
    [claim] = [c["body"] for c in gh.said[31]]
    assert "Taken: @amy is fixing this in #7." in claim and desk.ASSIGNED in claim
    assert gh.issues[31]["assignees"] == [{"login": "amy"}]


def test_a_claim_without_assignment_still_says_taken():
    gh = FakeGH([pr()], {31: starter()}, can_assign=False)  # GitHub won't assign someone who never commented there
    desk.sweep(gh, "connabyss", NOW)
    [claim] = [c["body"] for c in gh.said[31]]
    assert "Taken: @amy" in claim and desk.ASSIGNED not in claim


def test_only_open_starter_issues_get_a_claim():
    p = pr(body=filled(fixes="Fixes #31, fixes #32, fixes #33, fixes #34, fixes #7"))
    gh = FakeGH([p], {31: starter(label="bug"), 32: starter(n=32, state="closed"), 34: starter(n=34, label="help wanted")})
    gh.issues[33] = dict(starter(n=33), pull_request={})
    desk.sweep(gh, "connabyss", NOW)
    assert 31 not in gh.said and 32 not in gh.said and 33 not in gh.said and 34 in gh.said


def test_closed_unmerged_frees_the_issue_and_takes_back_only_our_assignment():
    p = pr()
    gh = FakeGH([p], {31: starter()})
    desk.sweep(gh, "connabyss", NOW)
    p["state"], p["closed_at"] = "closed", "2026-12-19T12:00:00Z"
    gh.open, gh.closed = [], [p]
    desk.sweep(gh, "connabyss", NOW)
    desk.sweep(gh, "connabyss", NOW)
    bodies = [c["body"] for c in gh.said[31]]
    assert len(bodies) == 2 and "closed without merging, so its claim on this issue is lifted" in bodies[1]
    assert gh.issues[31]["assignees"] == [] and gh.log.count(("unassign", 31)) == 1


def test_a_fix_landed_another_way_frees_nothing_and_says_nothing():
    # CH 12-11: we sometimes close a pull request unmerged, take its fix another way and close the issue. The desk
    # waits UNCLAIM_AFTER after the close, then speaks only if the issue is still open.
    p = pr()
    gh = FakeGH([p], {31: starter()})
    desk.sweep(gh, "connabyss", NOW)
    p["state"], p["closed_at"] = "closed", "2026-12-19T23:30:00Z"  # 30 minutes before NOW
    gh.open, gh.closed = [], [p]
    desk.sweep(gh, "connabyss", NOW)
    assert len(gh.said[31]) == 1 and ("unassign", 31) not in gh.log  # too soon: nothing yet
    gh.issues[31]["state"] = "closed"  # the maintainer landed the fix and closed the issue
    desk.sweep(gh, "connabyss", NOW + dt.timedelta(hours=3))
    assert len(gh.said[31]) == 1 and ("unassign", 31) not in gh.log  # closed issue: no "open to everyone again"
    gh.issues[31]["state"] = "open"  # the same close with the issue still open does free it, once the wait is over
    desk.sweep(gh, "connabyss", NOW + dt.timedelta(hours=3))
    assert len(gh.said[31]) == 2 and "its claim on this issue is lifted" in gh.said[31][1]["body"]


def test_the_release_never_reads_like_the_whole_issue_is_free():
    # CodeRabbit on trawl PR 169: "open to everyone again" is the stale-claims robot's words, and the welcome keeper
    # reads them as "every claim here is over", so someone else's "I'll take this" would be dropped too
    p = pr()
    gh = FakeGH([p], {31: starter()})
    desk.sweep(gh, "connabyss", NOW)
    p["state"], p["closed_at"] = "closed", "2026-12-19T12:00:00Z"
    gh.open, gh.closed = [], [p]
    desk.sweep(gh, "connabyss", NOW)
    assert not desk_freed(gh.said[31][-1]["body"])


def desk_freed(text):
    keeper = (ROOT / ".github" / "welcome_keeper.py").read_text(encoding="utf-8")
    import re
    return bool(re.search(re.search(r'FREED = re.compile\(r"([^"]+)"\)', keeper).group(1), text))


def test_a_reopened_pull_request_claims_its_issue_again_once():
    p = pr()
    gh = FakeGH([p], {31: starter()})
    desk.sweep(gh, "connabyss", NOW)
    p["state"], p["closed_at"] = "closed", "2026-12-19T12:00:00Z"
    gh.open, gh.closed = [], [p]
    desk.sweep(gh, "connabyss", NOW)  # lifted
    p["state"], p["closed_at"] = "open", None
    gh.open, gh.closed = [p], []
    desk.sweep(gh, "connabyss", NOW)
    desk.sweep(gh, "connabyss", NOW)
    bodies = [c["body"] for c in gh.said[31]]
    assert len(bodies) == 3 and bodies[2].startswith(desk.claim_mark(7)) and gh.issues[31]["assignees"] == [{"login": "amy"}]
    p["state"], p["closed_at"] = "closed", "2026-12-19T12:00:00Z"
    gh.open, gh.closed = [], [p]
    desk.sweep(gh, "connabyss", NOW)  # the renewed claim is lifted again on the next close
    assert len(gh.said[31]) == 4 and gh.issues[31]["assignees"] == []


def test_an_assignment_with_no_note_to_record_it_is_undone():
    # CodeRabbit on trawl PR 169: assigned, then the note failed; the retry would post a note without the mark,
    # and a later close would leave the desk's own assignment behind
    class NoPost(FakeGH):
        def post(self, n, body):
            raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 502")
    gh = NoPost([pr()], {31: starter()})
    desk.sweep(gh, "connabyss", NOW)
    assert gh.issues[31]["assignees"] == [] and ("unassign", 31) in gh.log


def test_a_hello_the_welcome_bot_just_turned_into_a_thank_you_is_left_alone():
    # CodeRabbit on trawl PR 169: the desk read the hello, the PR merged, the welcome bot wrote the thank-you, and
    # the desk's edit put the old hello back. It reads the comment again right before editing.
    p = pr(title="Update", created="2026-12-19T00:00:00Z")
    gh = FakeGH([p])
    gh.said[7] = [{"id": 90, "user": BOT, "body": "Hi @amy " + desk.HELLO}]
    real = gh.comment
    gh.comment = lambda cid: dict(real(cid), body="Merged. Thanks @amy. " + desk.THANKED + desk.HELLO)
    desk.sweep(gh, "connabyss", NOW)
    assert ("edit", 90) not in gh.log and ("post", 7) not in gh.log


def test_a_maintainers_assignment_stays_when_the_pull_request_closes():
    p = pr()
    issue = starter()
    issue["assignees"] = [{"login": "amy"}]  # assigned when she claimed it in a comment
    gh = FakeGH([p], {31: issue})
    desk.sweep(gh, "connabyss", NOW)
    p["state"], p["closed_at"] = "closed", "2026-12-19T12:00:00Z"
    gh.open, gh.closed = [], [p]
    desk.sweep(gh, "connabyss", NOW)
    assert issue["assignees"] == [{"login": "amy"}] and ("unassign", 31) not in gh.log


def test_a_merge_or_an_old_close_says_nothing():
    merged = pr(state="closed", merged=True)
    old = pr(n=8, state="closed")
    old["closed_at"] = "2026-12-01T00:00:00Z"
    gh = FakeGH([merged, old], {31: starter()})
    gh.said[31] = [{"id": 50, "user": BOT, "body": desk.claim_mark(7) + "\nTaken"},
                   {"id": 51, "user": BOT, "body": desk.claim_mark(8) + "\nTaken"}]
    desk.sweep(gh, "connabyss", NOW)
    assert len(gh.said[31]) == 2


def test_a_failed_call_is_a_warning_not_a_crash(capsys=None):
    class Broken(FakeGH):
        def comments(self, n):
            raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 502")
    gh = Broken([pr(title="Update"), pr(n=8, title="Update")])
    desk.sweep(gh, "connabyss", NOW)  # no exception: both pull requests were tried


def test_a_huge_issue_number_is_ignored_not_a_crash():
    assert desk.fix_refs("fix: x", "Fixes #" + "9" * 5000) == []
    assert desk.fix_refs("fix: x", "Fixes #31") == [31]


def test_an_issue_someone_else_has_gets_no_second_taken():
    taken = starter()
    taken["assignees"] = [{"login": "bo"}]
    gh = FakeGH([pr()], {31: taken})
    desk.sweep(gh, "connabyss", NOW)
    assert gh.said.get(31, []) == [] and taken["assignees"] == [{"login": "bo"}]


def test_a_claim_is_still_lifted_after_the_starter_label_comes_off():
    p = pr()
    gh = FakeGH([p], {31: starter()})
    desk.sweep(gh, "connabyss", NOW)
    gh.issues[31]["labels"] = []
    p["state"], p["closed_at"] = "closed", "2026-12-19T12:00:00Z"
    gh.open, gh.closed = [], [p]
    desk.sweep(gh, "connabyss", NOW)
    assert gh.issues[31]["assignees"] == [] and "is lifted" in gh.said[31][-1]["body"]


def test_a_second_pull_request_for_the_same_issue_keeps_the_assignment_until_the_last_one_closes():
    a, b = pr(n=7), pr(n=8)
    gh = FakeGH([a, b], {31: starter()})
    desk.sweep(gh, "connabyss", NOW)
    assert gh.issues[31]["assignees"] == [{"login": "amy"}] and len(gh.said[31]) == 2
    a["state"], a["closed_at"] = "closed", "2026-12-19T12:00:00Z"
    gh.open, gh.closed = [b], [a]
    desk.sweep(gh, "connabyss", NOW)
    assert gh.issues[31]["assignees"] == [{"login": "amy"}]  # pull request 8 is still open
    b["state"], b["closed_at"] = "closed", "2026-12-19T12:00:00Z"
    gh.open, gh.closed = [], [a, b]
    desk.sweep(gh, "connabyss", NOW)
    assert gh.issues[31]["assignees"] == [] and gh.log.count(("unassign", 31)) == 1


def test_the_real_github_calls_read_the_right_places():
    calls = []

    class Spy(desk.GH):
        def _api(self, *args, data=None):
            calls.append((args, data))
            return {"id": 9, "body": "hi"}

    gh = Spy("connabyss/x")
    assert gh.comment(77) == {"id": 9, "body": "hi"}
    assert gh.issue(31) == {"id": 9, "body": "hi"}
    assert calls == [(("repos/connabyss/x/issues/comments/77",), None),
                     (("repos/connabyss/x/issues/31",), None)]
    calls.clear()
    Spy("connabyss/x", dry=True).post(31, "Taken")
    assert calls == []  # a dry run only prints


def test_the_workflow_never_runs_pull_request_code():
    flow = (ROOT / ".github" / "workflows" / "welcome.yml").read_text(encoding="utf-8")  # the Greeter runs it
    assert "pull_request_target" not in flow.split("\non:", 1)[1].split("\njobs:", 1)[0]
    job = flow.split("\n  pr-desk:\n", 1)[1].split("\n\n  ", 1)[0]
    assert "ref:" not in job and "persist-credentials: false" in job and "pr_desk.py" in job


if __name__ == "__main__":
    tests = [f for name, f in sorted(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"ok: pr desk, {len(tests)} checks")
