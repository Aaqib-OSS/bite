"""The welcome workflow comments on first issues and pull requests and thanks people on merge (2026-11-13).
Since 2026-12-02 pull requests are handled by an hourly check, because GitHub blocks pull_request_target on
public repos by default. It must never check out or run anyone's code. No key, no network: `gh` is faked."""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

FLOW_PATH = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "welcome.yml"
FLOW = FLOW_PATH.read_text(encoding="utf-8")
TRIGGERS = FLOW.split("\non:\n", 1)[1].split("\n\n", 1)[0]  # the `on:` block, up to the first blank line
ISSUE_JOB = FLOW.split("  first-issue:\n", 1)[1].split("\n  pull-requests:\n", 1)[0]
PR_SCRIPT = textwrap.dedent(FLOW.split("  pull-requests:\n", 1)[1].split("- run: |\n", 1)[1]
                            .split("\n      # A hand-started run also", 1)[0])


def test_it_never_runs_code_and_no_longer_needs_pull_request_target():
    lines = TRIGGERS.splitlines()
    top_level = {x.strip().rstrip(":") for x in lines if x.startswith("  ") and not x.startswith("   ")}
    # push (to main only) is a merge landing: the sweep runs main's own copy of this file, never a fork's
    assert top_level == {"issues", "push", "schedule", "workflow_dispatch", "workflow_run"}
    # workflow_run: a pull request's codeql run starting wakes the sweep, so the hello lands before any review
    assert "  workflow_run:\n    workflows: [codeql]" in TRIGGERS and "    types: [requested]\n" in TRIGGERS
    assert "  push:\n    branches: [main]" in TRIGGERS
    # the hello and thanks jobs never check anything out; the Greeter's other jobs check out only main's own copy
    hello = FLOW.split("\n  pr-desk:\n", 1)[0]
    assert "actions/checkout" not in hello and "uses:" not in hello
    assert "ref:" not in FLOW and FLOW.count("actions/checkout@") == FLOW.count("persist-credentials: false")


def test_the_greeter_runs_every_job_it_took_over_on_its_own_schedule():
    # 12-11 structure audit: welcome, pr-desk, seats, stale-claims and feedback-followup became one robot. A job
    # gated on a cron that isn't in the on: block would never run again, so each gate must name a real one.
    import re
    crons = set(re.findall(r'- cron: "([^"]+)"', TRIGGERS))
    jobs = dict(re.findall(r"\n  ([\w-]+):\n    if: ([^\n]+)", FLOW))
    assert set(jobs) == {"first-issue", "pull-requests", "pr-desk", "feedback-followup", "seats", "stale-claims"}
    for name, gate in jobs.items():
        named = set(re.findall(r"github\.event\.schedule == '([^']+)'", gate))
        assert named <= crons, name
        if name not in ("first-issue", "pr-desk"):
            assert named, name  # a scheduled job names its slot
        if name != "first-issue":  # a hand start can pick one job, so recovering one never runs the others
            assert "inputs.job == 'all'" in gate and re.search(r"inputs\.job == '(?!all')[\w-]+'", gate), name
    assert "vars.SEATS_OFF != 'all'" in jobs["seats"]  # off means no clock read and no report either
    # each off switch also stops its job before a runner starts, as when it had its own workflow file
    for job, var in (("pr-desk", "PR_DESK_OFF"), ("feedback-followup", "FEEDBACK_OFF"), ("stale-claims", "STARTER_SHELF_OFF")):
        assert f"vars.{var} != 'true'" in jobs[job], job
    # a hand start with no pick runs only the hello-and-thanks sweep, as welcome.yml did before it took the others over
    assert re.search(r"job:\n(?:        [^\n]*\n)*?        default: hello-and-thanks\n", FLOW)
    flows = FLOW_PATH.parent
    assert not [f for f in ("pr-desk.yml", "seats.yml", "stale-claims.yml", "feedback-followup.yml")
                if (flows / f).exists()]


def test_our_own_pull_requests_do_not_wake_the_sweep():
    # CH 12-10: every push to one of our own pull requests started codeql, which woke this sweep for nothing (it
    # skips the owner and bots). Only those branches are left out: a fork's pull request still wakes it right away.
    trig = FLOW.split("\non:\n", 1)[1].split("\n\n", 1)[0]
    run = trig.split("  workflow_run:\n", 1)[1].split("\n  schedule:", 1)[0]
    assert "workflows: [codeql]" in run and "types: [requested]" in run
    keys = [x.strip() for x in run.splitlines() if x.strip() and not x.strip().startswith("#")]  # live lines only
    assert 'branches-ignore: ["claude/**", "dependabot/**"]' in keys
    assert not any(k.startswith("branches:") for k in keys)  # an allow-list would drop forks' pull requests

def test_first_time_search_names_issues_and_pull_requests():
    # GitHub's search refuses a query without is:issue or is:pull-request (HTTP 422)
    assert 'author:$AUTHOR is:issue"' in FLOW and 'author:$AUTHOR is:pull-request"' in FLOW
    assert 'author:$author is:issue created:<$created"' in FLOW
    assert 'author:$author is:pull-request created:<$created"' in FLOW


def test_first_issue_hello_asks_the_optional_question_once():
    assert "$ASK\n" in ISSUE_JOB and "$ASK_MARK\"" in ISSUE_JOB
    assert "Skipping it is totally fine." in FLOW  # optional, never pushy
    # a re-run replays the same issues event: the marker already on the issue stops a second hello
    assert 'grep -qF "$ASK_MARK"' in ISSUE_JOB and ISSUE_JOB.index("$ASK_MARK") < ISSUE_JOB.index('body="Hi @')
    # only the bot's own comments count, and the lookup is a plain assignment so set -e stops a failed read
    assert 'said=$(gh api --paginate "repos/$REPO/issues/$NUMBER/comments' in ISSUE_JOB
    assert 'select(.user.login == "github-actions[bot]")' in ISSUE_JOB
    assert 'grep -qF "$ASK_MARK" <<<"$said"' in ISSUE_JOB


def test_the_owner_and_bots_are_never_welcomed_on_issues():
    assert "github.event.issue.user.login != 'connabyss'" in ISSUE_JOB
    assert "github.event.issue.user.type != 'Bot'" in ISSUE_JOB
    assert "github.actor" not in FLOW  # the merger is not the author


def test_pull_request_checks_never_overlap_and_read_every_page():
    pr_job = FLOW.split("  pull-requests:\n", 1)[1]
    assert "group: welcome-pull-requests" in pr_job and "cancel-in-progress: false" in pr_job
    assert pr_job.count("gh api --paginate") == 8  # the PR list, each PR's comments, a merged PR's files (shown, and all of them for the release line), its commits (co-authors), reviews, open PRs naming a starter, the hello to edit


def test_an_owner_comment_after_the_merge_counts_as_the_thank_you():
    pr_job = FLOW.split("  pull-requests:\n", 1)[1]
    assert '.user.login == \\"$OWNER_LOGIN\\" and .created_at >= \\"$merged\\"' in pr_job
    assert 'grep -qF "$owner_mark" <<<"$said"' in pr_job


FAKE_GH = r'''#!/usr/bin/env bash
args="$*"
case "$args" in
  *"pulls?state=all"*) printf '%s' "$FAKE_PULLS" ;;
  *"issues/8/comments?per_page"*) echo '<!-- welcome:first-pr -->' ;;
  *"issues/21/comments?per_page"*".id"*) echo 4242 ;;
  *"issues/21/comments?per_page"*) echo 'Hi @pia <!-- welcome:first-pr -->' ;;
  *"-X PATCH"*) printf '%s\n===\n' "$args" >> "$FAKE_LOG" ;;
  *"issues/9/comments?per_page"*) echo '<!-- welcome:merged -->' ;;
  *"issues/13/comments?per_page"*) echo "Hi @hal, thanks for your first pull request to Bite! 🎉" ;;
  *"issues/14/comments?per_page"*) echo "Merged! Thank you, @ivy 🙌" ;;
  *"issues/15/comments?per_page"*) echo '<!-- welcome:owner-thanked -->' ;;
  *"issues/18/comments?per_page"*) echo '<!-- welcome:owner-thanked -->' ;;
  *"pulls/19/reviews"*) echo 9001 ;;
  *"/reviews"*) ;;
  *"comments?per_page"*) echo "" ;;
  *"author:gina is:pull-request created:<"*) echo 1 ;;
  *"pulls/6/files"*) printf 'examples/armstrong.trawl\nplayground/index.html\ntests/test_trawl.py\n' ;;
  *"pulls/16/files"*) echo "README.md" ;;
  *"author:bob is:pull-request is:merged merged:<"*) echo 2 ;;
  *"author:lee is:pull-request is:merged merged:<"*) echo "HTTP 502" >&2; exit 1 ;;
  *"--jq .state"*) echo closed ;;
  *"art.json"*) echo '"https://github.com/connabyss/bite/pull/16"' ;;
  *"search/issues"*) echo 0 ;;
  *"/comments -f body="*) printf '%s\n===\n' "$args" >> "$FAKE_LOG" ;;
esac
'''


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="the workflow step is bash")
def test_hourly_check_greets_and_thanks_once_and_skips_the_owner(tmp_path):
    gh = tmp_path / "gh"
    gh.write_text(FAKE_GH, encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "posts.log"
    t = "\t2026-12-02T00:00:00Z\tfix: a thing\t\n"  # created_at, title, issues it closes
    pulls = ("5\talice\tUser\topen\t-" + t               # first PR (even if she opened another since): hello
             # merged (by anyone, even connabyss): a thank-you that names what it was, where it shows and what it closed
             + "6\tbob\tUser\tclosed\t2026-12-02T01:00:00Z\t2026-12-02T00:00:00Z\tdocs(examples): armstrong numbers\t84 90\n"
             + "16\tkim\tUser\tclosed\t2026-12-02T01:00:00Z\t2026-12-02T00:00:00Z\tTypo in the README\t\n"
             + "7\tconnabyss\tUser\topen\t-" + t           # the owner: nothing
             + "8\tcarol\tUser\topen\t-" + t               # already greeted: nothing
             + "9\tdave\tUser\tclosed\t2026-12-01T01:00:00Z" + t  # already thanked: nothing
             + "10\tdependabot[bot]\tBot\topen\t-" + t     # a bot: nothing
             + "11\terin\tUser\tclosed\t-" + t             # closed without merging: nothing
             + "12\tgina\tUser\topen\t-" + t               # opened a PR here before this one: nothing
             + "13\thal\tUser\topen\t-" + t                # greeted by the old workflow (no marker): nothing
             + "14\tivy\tUser\tclosed\t2026-12-02T01:00:00Z" + t  # thanked by the old workflow: nothing
             + "15\tjo\tUser\tclosed\t2026-12-02T01:00:00Z" + t  # the owner thanked them by hand: nothing
             # the merge count lookup failed: no wrong "first" thank-you, no marker, so the next run tries again
             + "17\tlee\tUser\tclosed\t2026-12-02T01:00:00Z" + t
             # first PRs the owner already commented on (18) or reviewed (19): a late hello would read backwards
             + "18\tmo\tUser\topen\t-" + t
             + "19\tned\tUser\topen\t-" + t
             # merged weeks ago and never thanked, but just got a comment so it's "recently updated": a thank-you
             # now would land weeks late, so nothing
             + "20\tola\tUser\tclosed\t2026-11-10T01:00:00Z" + t
             # merged after a hello: the hello itself becomes the thank-you, so it's one robot comment, not two
             + "21\tpia\tUser\tclosed\t2026-12-02T01:00:00Z" + t)
    env = dict(os.environ, PATH=f"{tmp_path}{os.pathsep}{os.environ['PATH']}", REPO="connabyss/bite",
               OWNER_LOGIN="connabyss", EASY="E", GUIDE="G", DISCUSS="D", AUTO="auto", ASK="what brought you here?", ASK_MARK="<!-- welcome:asked-door -->", NAME="Bite",
               RELEASE_NOTE="Next release.", PLAYGROUND="^playground/", PLAY_URL="P", TREE="T", SINCE="2026-12-01T12:00:00Z",
               FAKE_PULLS=pulls, FAKE_LOG=str(log))
    subprocess.run(["bash", "-c", PR_SCRIPT], env=env, check=True, capture_output=True, text=True)
    posts = log.read_text(encoding="utf-8").split("===\n")[:-1]
    assert len(posts) == 4
    edit = [p for p in posts if "-X PATCH" in p]
    assert len(edit) == 1 and "repos/connabyss/bite/issues/comments/4242" in edit[0]
    assert "Thanks @pia." in edit[0] and "<!-- welcome:merged -->" in edit[0]
    assert "<!-- welcome:first-pr -->" in edit[0] and "<!-- welcome:asked-door -->" in edit[0]  # marks kept
    assert not any("issues/21/comments -f" in p for p in posts)
    posts = [p for p in posts if "-X PATCH" not in p]
    assert "issues/5/comments" in posts[0] and "first pull request to Bite" in posts[0]
    assert "<!-- welcome:first-pr -->" in posts[0]
    # one optional question for first-timers, marked so the Insights run in connabyss/connabyss finds the answer
    assert "what brought you here?" in posts[0] and "<!-- welcome:asked-door -->" in posts[0]
    assert "asked-door" not in posts[1]  # never on a thank-you
    assert "issues/6/comments" in posts[1] and "<!-- welcome:merged -->" in posts[1]
    # CH 12-10: dry, specific, then "Thanks @them" (thank-you-comment-voice), with a link to try it. CH 12-11
    # (connabyss PR 88): never splice the title into our sentence; (PF PR 189) it goes on its own line instead
    assert ("Merged, your 3rd across these repos. Thanks @bob.\n\nWhat landed: armstrong numbers.\n\n"
            "Closes #84, #90. [Try it in the playground](P). Next release.") in posts[1]
    assert "made it in" not in posts[1] and "docs(examples)" not in posts[1]
    assert "issues/16/comments" in posts[2]
    assert ("Merged, your first one. Clean work. Thanks @kim.\n\nWhat landed: Typo in the README.\n\n"
            "It's in [README.md](T/blob/main/README.md) now.\n\n") in posts[2]
    assert "Next release." not in posts[2]  # docs are live the moment they merge (CH 12-13)
    assert "Closes" not in posts[2]
    # a first merge is a milestone: it points at the gene it earned in the profile art and the Machine Room
    assert "connabyss.github.io/room/" in posts[2] and "connabyss.github.io/room/" not in posts[1]
    # no starter issue could be read, so a newcomer gets the list; a regular (bob, 3rd merge) never gets pointed at
    # the beginner list (CH 12-13, bite 462)
    assert "[good first issues](E)" in posts[2]
    assert "good first issues" not in posts[1] and "Want another?" not in posts[1]
    assert not any("issues/17/comments" in p for p in posts)
    assert not any("issues/18/comments" in p or "issues/19/comments" in p for p in posts)


def test_a_maintainers_review_skips_the_first_pr_hello():
    # CH on bite #371: a cheerful hello after a review reads backwards. CodeRabbit was retired 12-14, so only the
    # owner's review counts now.
    line = next(x for x in PR_SCRIPT.splitlines() if "select(.user.login ==" in x and "| .id" in x)
    assert '.user.login == \\"$OWNER_LOGIN\\"' in line and "coderabbitai" not in line
    # its quick summary comment is not a review: only the owner's comments mark $said, so first-timers still get
    # the hello (and its one question) on almost every pull request
    said = PR_SCRIPT.split('said=$(gh api --paginate "repos/$REPO/issues/$number/comments', 1)[1].split('body=""', 1)[0]
    assert "coderabbitai" not in said


def test_the_hello_promises_no_reply_it_cannot_keep():
    # the doorbell answers at the next check-in, which can be hours away: "a real reply is on its way" overpromised
    assert 'AUTO: "<sub>This hello is automatic.</sub>"' in FLOW
    assert "on its way" not in FLOW


THANKS = FLOW.split("          thank_you() {\n", 1)[1].split("\n          }\n", 1)[0]
FN = "thank_you() {\n" + textwrap.dedent(THANKS) + "\n}\n"

FAKE_GH_ONE = r'''#!/usr/bin/env bash
args="$*"
case "$args" in
  *"is:open"*) echo "${FAKE_BUSY:-0}" ;;
  *"--jq .state"*) echo "${FAKE_STATE:-closed}" ;;
  *"issues/7 --jq"*) printf '%s' "$FAKE_LABELS" ;;
  *"art.json"*) printf '%s' "${FAKE_ART-\"https://github.com/connabyss/bite/pull/7\"}" ;;
  *"/commits"*) printf '%s' "$FAKE_COMMITS" ;;
  *"in:title Revert"*) p=${args##*page=}; p=${p%% *}; v="FAKE_REVERTS_$p"; printf '%s' "${!v}" ;;
  *"merged:<"*"page="*) p=${args##*page=}; p=${p%% *}; v="FAKE_MINE_$p"; printf '%s' "${!v}" ;;
  *"/files"*"select(.status"*) printf '%s\n' "${FAKE_FILES:-src/x.py}" ;;
  *"/files"*) printf '%s' "${FAKE_ALL-${FAKE_FILES:-src/x.py}}" ;;
  *"pulls/7 --jq"*) printf '%s' "$FAKE_BODY" ;;
  *"is:issue"*) echo "${FAKE_TALK:-0}" ;;
  *"is:merged merged:<"*) echo "$FAKE_BEFORE" ;;
  *"labels=good%20first%20issue"*) printf '%s' "$FAKE_OPEN" ;;
  *"labels=help%20wanted"*) printf '%s' "$FAKE_HELP" ;;
  *"pulls?state=open"*) [ "$FAKE_PRS" = FAIL ] && exit 1
    # one line per page: without --paginate only the first page comes back
    if [[ $* == *--paginate* ]]; then printf '%s' "$FAKE_PRS"; else printf '%s' "$FAKE_PRS" | head -n 1; fi ;;
  *"is:pull-request is:merged"*) printf 'fix(recent): skip a revert in the same run\nfeat: guess deno test\n' ;;
esac
'''


# the real patterns from the workflow's env, so the checks below test what runs
FLOW_ENV = {k: v for k, v in re.findall(r"^  (LIVE_NOW|NOT_SHIPPED|NOT_A_CHANGE): '([^']*)'", FLOW, re.M)}


def thank(tmp_path, title, before, open_issues, body="", talk=0, prs="", regular_at="99", help_issues="", files="",
          release="", all_files=None, merged="2026-12-02T01:00:00Z", check=True, **fake):
    gh = tmp_path / "gh"
    gh.write_text(FAKE_GH_ONE, encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, PATH=f"{tmp_path}{os.pathsep}{os.environ['PATH']}", REPO="connabyss/bite", NAME="Bite",
               OWNER_LOGIN="connabyss", **FLOW_ENV, EASY="E", RELEASE_NOTE=release, PLAYGROUND="", PLAY_URL="", TREE="T", FAKE_BEFORE=str(before),
               FAKE_OPEN=open_issues, FAKE_BODY=body, FAKE_TALK=str(talk), FAKE_PRS=prs, REGULAR_AT=regular_at,
               FAKE_HELP=help_issues, FAKE_FILES=files, **({} if all_files is None else {"FAKE_ALL": all_files}),
               **{"FAKE_" + k.upper(): v for k, v in fake.items()})
    script = FN + 'thanks_mark="<!-- welcome:merged -->"\nthank_you 7 amy "$2" "$1" "52"\n'
    done = subprocess.run(["bash", "-c", script, "x", title, merged], env=env, check=check, capture_output=True, text=True)
    return done.stdout if check else done


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="the workflow step is bash")
def test_the_thank_you_names_the_issue_once_and_suggests_one_matching_starter(tmp_path):
    # CH 12-10 (trawl #145): "Add lcm (#52) ... It closes #52" named the issue twice, and the generic list of good
    # first issues helped nobody. Now: the title loses its "(#52)", and ONE unclaimed starter issue that looks like
    # their past work is named (here the revert one, not the README one).
    out = thank(tmp_path, "feat(stdlib): add lcm (#52)", 4,
                "31\tTidy the README badges\thttps://x/31\n32\tSay which revert was skipped\thttps://x/32\n")
    assert "Closes #52." in out and out.count("#52") == 1 and "Add lcm" not in out
    assert out.startswith("Merged. Five here")  # 5th merge: milestone line and the art link
    assert "connabyss.github.io/room/" in out
    assert "[Say which revert was skipped](https://x/32) is close to what you've done here" in out
    assert "good first issues" not in out and out.rstrip().endswith("<!-- welcome:merged -->")


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="the workflow step is bash")
def test_no_match_still_names_one_open_starter_and_ordinary_merges_skip_the_milestone(tmp_path):
    out = thank(tmp_path, "fix: a thing", 2, "31\tTidy the README badges\thttps://x/31\n")
    assert out.startswith("Merged, your 3rd across these repos. Thanks @amy.") and "room/" not in out
    assert "[Tidy the README badges](https://x/31) is open, and nobody has picked it up yet." in out


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="the workflow step is bash")
def test_a_starter_an_open_pull_request_already_fixes_is_not_offered(tmp_path):
    # 12-11 (CH caught it on bite 417): the thank-you offered issue 415 as "nobody has picked it up yet" while
    # PR 416 ("Fixes #415") was open. A claim can be a pull request, not only a comment or an assignee.
    issues = "415\tAdd the README in Indonesian\thttps://x/415\n31\tTidy the README badges\thttps://x/31\n"
    out = thank(tmp_path, "fix: a thing", 2, issues, prs="docs(i18n): Indonesian README Fixes #415\n")
    assert "x/415" not in out and "[Tidy the README badges](https://x/31) is open" in out
    # #4150 is not #415: only the whole number counts
    out = thank(tmp_path, "fix: a thing", 2, issues, prs="something Fixes #4150\n")
    assert "x/415)" in out
    # a claim on a later page of open pull requests still counts
    out = thank(tmp_path, "fix: a thing", 2, issues, prs="docs: typo #9\ndocs: Indonesian README Fixes #415\n")
    assert "x/415" not in out and "x/31)" in out
    # every starter taken: the plain list, never a taken one
    out = thank(tmp_path, "fix: a thing", 2, issues, prs="Fixes #415 and #31\n")
    assert "x/415" not in out and "x/31" not in out and "[good first issues](E)" in out
    # pull requests unreadable: offer none rather than one that may be taken
    out = thank(tmp_path, "fix: a thing", 2, issues, prs="FAIL")
    assert "x/415" not in out and "x/31" not in out and "[good first issues](E)" in out


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="the workflow step is bash")
def test_a_starter_title_cannot_add_links_or_mentions(tmp_path):
    out = thank(tmp_path, "fix: a thing", 2, "31\tRevert [evil](https://x) for @someone\thttps://x/31\n")
    assert "[Revert (evil)(https://x) for @\u200bsomeone](https://x/31)" in out


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="the workflow step is bash")
def test_the_thank_you_names_what_landed_never_a_quote_and_knows_a_regular(tmp_path):
    # CH 12-11 on connabyss PR 88: the title pasted mid-sentence read as word salad ("A run GitHub never gave a
    # machine is not a broken robot made it in"), and "one more contributor" was wrong for someone who'd already
    # been helping for days. Then (PF PR 189) a quote of the description's first sentence quoted the OLD problem
    # as if it were the change. Now: their title, cleaned, on its own line, and never a word of the description.
    body = ("<!-- template -->\n## What this changes\n\nFixes #52.\n\nWhen a run never got a runner, the room "
            "keeps the robot running. If a job failed, it's still broken.\n\n- [x] tests pass\n")
    out = thank(tmp_path, "fix(room): a run GitHub never gave a machine is not a broken robot", 0, "", body, talk=2)
    assert out.startswith("Merged, your first code merge here after a bunch of great issues and comments. "
                          "Thanks @amy.\n\nWhat landed: a run GitHub never gave a machine is not a broken robot.\n")
    assert "made it in" not in out and "When a run" not in out and "fix(room)" not in out and "> " not in out
    assert "Merged, your first one. Clean work." in thank(tmp_path, "fix: x", 0, "", body, talk=0)
    # a mention in their title can't ping anyone from our comment
    assert "@\u200bbob" in thank(tmp_path, "fix: credit @bob's idea", 0, "")


def landed(title, files=""):
    """Run the workflow's own "what landed" snippet on a PR title."""
    snip = FLOW.split('FILES="$files" python3 -c \'\n', 1)[1].split("\n          ' 2>/dev/null", 1)[0]
    # PYTHONIOENCODING: Windows prints with cp1252 otherwise, and the zero-width space after @ breaks it
    env = dict(os.environ, TITLE=title, FILES=files, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, "-c", textwrap.dedent(snip)], env=env, check=True,
                          capture_output=True, text=True, encoding="utf-8").stdout.strip()


def test_the_thank_you_says_what_landed_from_the_title_never_the_description():
    # CH 12-11 (PF PR 189): the quoted first sentence of the description named the old problem as the change
    assert landed("docs(page): say the Graham wonder answer in plain words (#172)") == (
        "What landed: say the Graham wonder answer in plain words.")
    assert landed("feat!: Add lcm (closes #52)") == "What landed: Add lcm."
    assert landed("[WIP] fix: wipe the cache on exit.") == "What landed: wipe the cache on exit."  # "wipe" keeps its w
    assert landed("Fix the [docs link](https://x) for gcd") == "What landed: Fix the docs link for gcd."
    assert landed("fix: credit @bob") == "What landed: credit @\u200bbob."
    assert landed("Update", "tests/test_x.py\ndocs/User Guide.md\n") == "It changes `User Guide.md`."  # one word: the file
    assert landed("fix: x", "tests/test_x.py\n") == ""  # nothing to name: say nothing


def backfill():
    """The hand-started run's own code that takes the old quote out of past thank-yous, loaded without running it."""
    src = FLOW.split("python3 - <<'PY'\n", 1)[1].split("\n          PY\n", 1)[0]
    ns = {"__name__": "backfill"}
    exec(textwrap.dedent(src), ns)
    return ns


def test_a_hand_started_run_takes_the_old_quote_out_of_past_thank_yous():
    # CH 12-11 (PF PR 189): the live thank-yous with a quote get the "What landed" line instead, once, by the bot
    bf = backfill()
    old = ("Merged, your 15th across these repos. Thanks @200msEthan.\n\n> The Graham's number wonder answer said "
           "\"every new floor freezes one more digit on the right\".\n\nCloses #172. [Try it in the playground](P).\n"
           "<!-- welcome:merged -->")
    new = bf["fixed"](old, "docs(page): say the Graham wonder answer in plain words (#172)", "page/page.src.html\n")
    assert new == ("Merged, your 15th across these repos. Thanks @200msEthan.\n\nWhat landed: say the Graham wonder "
                   "answer in plain words.\n\nCloses #172. [Try it in the playground](P).\n<!-- welcome:merged -->")
    assert bf["fixed"](new, "x", "") is None  # already fixed: a second run leaves it alone
    two = "Merged. Thanks @a.\n\n> One line.\n> Two lines.\n\nCloses #3.\n<!-- welcome:merged -->"
    assert bf["fixed"](two, "fix: x", "tests/t.py\n") == "Merged. Thanks @a.\n\nCloses #3.\n<!-- welcome:merged -->"
    # the same words as a new thank-you, so old and new read alike
    for title, files in [("feat!: Add lcm (closes #52)", ""), ("[WIP] fix: wipe it.", ""), ("Update", "docs/A.md\n")]:
        assert bf["landed"](title, files) == landed(title, files)


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="the workflow step is bash")
def test_sharing_only_the_projects_name_is_not_close_and_short_readme_offers_are_skipped(tmp_path):
    # 12-12 (bite, after a pre-commit hook merged): "Translate Bite's short README ... is close to what you've done
    # here" because both titles said "Bite". The project's name says nothing about the work, and CH wants only
    # full translations, so a "short README" issue is never offered.
    issues = ("253\tTranslate Bite's short README into your language\thttps://x/253\n"
              "204\tTry a new trick on Bite and add it to TRICKS.md\thttps://x/204\n")
    out = thank(tmp_path, "feat: add Bite live pre-commit hook", 2, issues)
    assert "x/253" not in out and "close to what you've done" not in out
    assert "[Try a new trick on Bite and add it to TRICKS.md](https://x/204) is open, and nobody" in out
    hyphen = ("254\tTranslate the short-README into French\thttps://x/254\n"
              "204\tTry a new trick on Bite and add it to TRICKS.md\thttps://x/204\n")
    assert "x/254" not in thank(tmp_path, "feat: add Bite live pre-commit hook", 2, hyphen)


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="the workflow step is bash")
def test_a_regular_is_never_offered_a_beginner_issue(tmp_path):
    # CH 12-13 on bite 462: Mohamed's fifth merge was offered "Add the README in Turkish (docs, beginner)". Someone
    # with a few merges gets an open "help wanted" issue that isn't easy or beginner, or no offer at all.
    assert 'REGULAR_AT: "3"' in FLOW
    easy = "418\tAdd the README in Turkish (docs, beginner)\thttps://x/418\tdocumentation,good first issue,difficulty: easy\n"
    help_ = (easy + "419\tFix the beginner guide\thttps://x/419\thelp wanted\n"
             + "420\tAdd examples for Beginners\thttps://x/420\thelp wanted\n"
             + "369\tHelp wanted: build the Contributor scout robot\thttps://x/369\thelp wanted,help wanted: robot\n")
    out = thank(tmp_path, "feat(robots): restore drill", 4, easy, regular_at="3", help_issues=help_)
    assert "x/418" not in out and "x/419" not in out and "x/420" not in out and "eginner" not in out
    assert "[Help wanted: build the Contributor scout robot](https://x/369)" in out
    # nothing fit: no offer, and never the list of beginner issues either
    out = thank(tmp_path, "feat(robots): restore drill", 4, easy, regular_at="3", help_issues=easy)
    assert "Want another?" not in out and "good first issues" not in out
    # a newcomer still gets the starter issues, as before
    out = thank(tmp_path, "fix: a thing", 0, easy, regular_at="3", help_issues=help_)
    assert "[Add the README in Turkish (docs, beginner)](https://x/418)" in out


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="the workflow step is bash")
def test_a_robot_or_test_only_merge_gets_no_release_line(tmp_path):
    # CH 12-13 on bite 462: a new workflow under .github/ never goes out in a Bite release, so the thank-you
    # mustn't promise it does.
    out = thank(tmp_path, "feat(robots): restore drill", 2, "", files=".github/restore_drill.py\n.github/workflows/x.yml\ntests/test_x.py",
                release="Next release.")
    assert "Next release." not in out
    out = thank(tmp_path, "fix: a thing", 2, "", files=".github/x.py\nbite_check/recent.py", release="Next release.")
    assert "Next release." in out
    # removed files count too: deleting shipped code ships, and deleting only a robot doesn't
    out = thank(tmp_path, "fix: drop old code", 2, "", files="tests/test_x.py", all_files="tests/test_x.py\nbite_check/old.py",
                release="Next release.")
    assert "Next release." in out
    out = thank(tmp_path, "chore: drop a robot", 2, "", files="", all_files=".github/workflows/old.yml", release="Next release.")
    assert "Next release." not in out
    out = thank(tmp_path, "chore: nothing", 2, "", files="", all_files="", release="Next release.")
    assert "Next release." not in out


ONE_CHECK = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="the workflow step is bash")
FLOW_DIR = Path(__file__).resolve().parent.parent / ".github"


@ONE_CHECK
def test_the_release_line_is_only_said_when_the_change_really_ships(tmp_path):
    # CH 12-13: "goes out in the next release" is only true for code that ships. Docs and pages are live the moment
    # they merge, and a release PR, a version bump or a revert isn't a change the next release brings.
    def says(title="fix: a thing", all_files="bite_check/recent.py", **kw):
        return "Next release." in thank(tmp_path, title, 2, "", files=all_files, all_files=all_files, release="Next release.", **kw)
    assert says()
    assert not says(all_files="README.md\ndocs/live.md")  # docs: live already
    assert not says(all_files="playground/index.html\ndocs/index.html")  # pages: live already
    assert not says(all_files="pyproject.toml\nCHANGELOG.md\nserver.json")  # the release PR itself
    assert not says(title="chore(release): 1.0.14")
    assert not says(title="Bump the version to 1.0.14")
    assert not says(title='Revert "fix: a thing"')
    assert not says(labels="documentation,skip-changelog")  # Release Drafter leaves it out of the notes
    assert says(labels="bug")


def test_the_release_notes_really_thank_people_by_name():
    # the release line promises a thank-you by name in the notes: Release Drafter's template must have the
    # contributors in it, and leave out only the owner and bots
    assert "thanked by name in its notes" in FLOW
    drafter = (FLOW_DIR / "release-drafter.yml").read_text(encoding="utf-8")
    assert "$CONTRIBUTORS" in drafter.split("template: |", 1)[1]
    excluded = drafter.split("exclude-contributors:", 1)[1].split("\n\n", 1)[0].split(":", 1)[0]
    names = [x.strip("- ").strip() for x in excluded.split("\n") if x.strip().startswith("-")]
    # a plain name counts as a bot only when its [bot] account is listed too (2026-12-15: v1.0.14 thanked
    # connabyss-bots[bot], so every bot is now listed in both spellings)
    assert all(n.lower() in ("connabyss", "claude", "web-flow") or n.endswith("[bot]") or f"{n}[bot]" in names
               for n in names)


@ONE_CHECK
def test_it_only_says_it_is_in_the_examples_when_an_example_changed(tmp_path):
    assert "examples" not in thank(tmp_path, "fix: a thing", 2, "", files="src/x.py")
    assert "It's in the [examples](T/examples) now." in thank(tmp_path, "docs: armstrong", 2, "", files="examples/a.trawl")


@ONE_CHECK
def test_closes_names_only_issues_that_really_closed(tmp_path):
    # a PR that says "Fixes #52" may fix only part of it, and the issue stays open: never say it closed
    assert "Closes #52." in thank(tmp_path, "fix: a thing", 2, "")
    assert "Closes" not in thank(tmp_path, "fix: a thing", 2, "", state="open")


@ONE_CHECK
def test_no_new_offer_while_they_already_have_one_going(tmp_path):
    # one starter at a time: an assigned issue or an open pull request of theirs means no offer, and no list either
    issues = "31\tTidy the README badges\thttps://x/31\n"
    assert "x/31" in thank(tmp_path, "fix: a thing", 2, issues)
    out = thank(tmp_path, "fix: a thing", 2, issues, busy="1")
    assert "Want another?" not in out and "good first issues" not in out
    out = thank(tmp_path, "fix: a thing", 2, issues, busy="HTTP 502")  # unreadable counts as busy
    assert "Want another?" not in out


def commit_lines(*commits):
    return "".join(json.dumps({"a": a, "m": m}) + "\n" for a, m in commits)


@ONE_CHECK
def test_co_authors_are_thanked_too_but_never_bots_or_the_owner(tmp_path):
    commits = commit_lines(
        ("amy", "fix: a thing\n\nCo-authored-by: Cy Dee <123+cyd@users.noreply.github.com>\n"
                "Co-authored-by: Claude <noreply@anthropic.com>"),
        ("bob", "more"), ("dependabot[bot]", "bump"), ("connabyss", "tidy"),
        ("", "Co-authored-by: bob <bob@users.noreply.github.com>"))
    out = thank(tmp_path, "fix: a thing", 2, "", commits=commits)
    assert "Thanks @amy, @cyd and @bob." in out
    assert "Thanks @amy." in thank(tmp_path, "fix: a thing", 2, "")


@ONE_CHECK
def test_commit_message_text_cannot_make_up_a_co_author(tmp_path):
    # CodeRabbit on bite 465: a commit message is the contributor's own words, not an account record. Only GitHub's
    # author field and a whole Co-authored-by trailer line with a no-reply address count.
    commits = commit_lines(("amy", 'fix\n@@author mallory\n{"a": "eve", "m": ""}\n'
                                   "see Co-authored-by: x <zed@users.noreply.github.com> in prose\n"
                                   "Co-authored-by: [x](y) <rob@evil.example>"))
    assert "Thanks @amy." in thank(tmp_path, "fix: a thing", 2, "", commits=commits)
    # a long list stays short
    many = commit_lines(*[(f"p{i}", "x") for i in range(9)])
    assert "Thanks @amy, @p0, @p1, @p2, @p3, @p4 and 4 more." in thank(tmp_path, "fix: a thing", 2, "", commits=many)


@ONE_CHECK
def test_a_reverted_merge_is_not_counted(tmp_path):
    # 5th merge here by count, but one of the earlier ones was reverted: it's the 4th, no milestone yet
    here = "https://api.github.com/repos/connabyss/bite"
    out = thank(tmp_path, "fix: a thing", 4, "", mine_1=f"{here}\t3\tfix: an old thing (#3)\n{here}\t4\tfeat: kept\n",
                reverts_1=f'{here}\tRevert "fix: an old thing (#3)" (#9)\tReverts connabyss/bite#3\n')
    assert out.startswith("Merged, your 4th across these repos.") and "room/" not in out
    # a revert in another repo of a different title changes nothing
    out = thank(tmp_path, "fix: a thing", 4, "", mine_1=f"{here}\t3\tfix: an old thing (#3)\n",
                reverts_1='https://api.github.com/repos/connabyss/trawl\tRevert "something else"\t\n')
    assert out.startswith("Merged. Five here")


@ONE_CHECK
def test_a_revert_takes_off_only_the_one_merge_it_names(tmp_path):
    # CodeRabbit on bite 465: two merges with the same title, one reverted, is one fewer, not two
    here = "https://api.github.com/repos/connabyss/bite"
    same = f"{here}\t3\tdocs: typo\n{here}\t5\tdocs: typo\n"
    out = thank(tmp_path, "fix: a thing", 5, "", mine_1=same,
                reverts_1=f'{here}\tRevert "docs: typo"\tReverts connabyss/bite#5\n')
    assert out.startswith("Merged. Five here")
    # a hand-made revert whose title fits both can't say which: nothing comes off
    out = thank(tmp_path, "fix: a thing", 4, "", mine_1=same, reverts_1=f'{here}\tRevert "docs: typo"\t\n')
    assert out.startswith("Merged. Five here")
    # a revert of a merge on page two still counts
    filler = "".join(f"{here}\t{100 + i}\tfeat: thing {i}\n" for i in range(100))
    out = thank(tmp_path, "fix: a thing", 4, "", mine_1=filler, mine_2=f"{here}\t3\tfix: old\n",
                reverts_1=f'{here}\tRevert "fix: old"\tReverts connabyss/bite#3\n')
    assert out.startswith("Merged, your 4th across these repos.")


@ONE_CHECK
def test_the_art_line_only_once_the_gift_is_really_painted(tmp_path):
    assert "connabyss.github.io/room/" in thank(tmp_path, "fix: a thing", 4, "")  # art.json names pull/7
    # not painted and merged long ago: thank them, without the line
    out = thank(tmp_path, "fix: a thing", 4, "", art='"https://github.com/connabyss/bite/pull/70"')
    assert out.startswith("Merged. Five here") and "room/" not in out and "profile art" not in out
    # not painted yet and just merged: post nothing now, so the next run tries again
    import datetime as dt
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    done = thank(tmp_path, "fix: a thing", 4, "", art="", merged=now, check=False)
    assert done.returncode != 0 and "<!-- welcome:merged -->" not in done.stdout


def test_a_revert_keeps_only_the_line_that_names_its_pr():
    # CodeRabbit on PF 208: whole revert bodies in one environment variable can pass Linux's 128 KiB limit, and
    # then nothing is taken off. The workflow's own jq keeps only "Reverts owner/repo#N" from each body.
    import json, re, shutil, subprocess
    if not shutil.which("jq"):
        import pytest
        pytest.skip("needs jq")
    jq = re.search(r"in:title Revert\" '([^']*)'", FLOW).group(1)
    page = {"items": [{"repository_url": "u", "title": 'Revert "x"', "body": "Reverts connabyss/bite#3\n\n" + "y" * 200000},
                      {"repository_url": "u", "title": "t", "body": None}]}
    out = subprocess.run(["jq", "-r", jq], input=json.dumps(page), capture_output=True, text=True, check=True).stdout
    assert out == 'u\tRevert "x"\tReverts connabyss/bite#3\nu\tt\t\n'
