# Night Clerk

CH's own bot for bite, trawl and past-forever. It runs on CH's PC (not in GitHub Actions) and posts as **night-clerk-bite[bot]** (the app is named night-clerk-bite).
Code: `night_clerk.py`. Tests: `tests/test_night_clerk.py`.

**One comment per pull request.** Every job (the plain-words note, the referee, the PF and Trawl bots) writes a section of the same comment, edited in place, so a pull request never gets a pile of Night Clerk comments.

It isn't a reviewer. Tests and code checks stay with Bite and Proof Gate. Night Clerk explains, in plain words, for
anyone learning to code, and since 12-02 it also does the jobs the paid helper workflows did (the bot referee, the
bot fixer and the weekly helper), for free, on the local model.

## What it does

| Job | What happens | Brain |
| --- | --- | --- |
| explain | **Retired 12-11** (structure audit): its note on every pull request repeated the PR's own 3-line lesson and CodeRabbit's summary. It stays off even if `night_clerk.json` turns it on. | - |
| digest | Each morning (8 AM PC time, or the first time the PC is on after that), one entry on the pinned **The Night Ledger** issue: what merged, what opened, new issues, and the night's lessons. Quiet nights post nothing. | None: plain code rolls up its own notes. |
| label | New issues with no label get one or two from a fixed list (bug, documentation, enhancement, question, accessibility, plus fool-bite on bite). No comment. | Local model |
| referee | **Retired 12-11** (structure audit): the check-in now posts one note per CodeRabbit round saying which findings need a change. It stays off even if `night_clerk.json` turns it on. | - |
| idea | Once a week (Monday 10 AM PC time, or the first pass after it that week, so a PC that was off on Monday posts it on the next day it's on), one small, concrete improvement for each repo on that repo's ledger issue, from its README, open issues and recent merges. A suggestion, not a pull request. | Local model |

Welcoming newcomers stays with `welcome.yml`. Each repo gets its own ledger issue.

## How it stays safe

- It never approves, pushes, closes or deletes, and its jobs never merge. `write_allowed()` lets only comments,
  comment edits, labels and opening the one ledger issue through, and their tokens ask GitHub for Contents: read.
  The one exception is the night shift below: it merges only what Claude handed off, at the exact commit Claude
  checked, through its own client and token, and it's off until CH turns it on.
- Model text is cleaned before it's posted: no @-pings, no links, no HTML, no runaway length.
- The app's private key, `night_clerk.json`, its memory and its log stay on the PC (they're in `.gitignore`).
- It starts in dry run: it prints what it would post and posts nothing until `"dry_run": false`.
- No paid AI: everything runs on the local model, with no API key.
- PC off = nothing runs. On the next start it catches up on everything since its first run. While it's off,
  CodeRabbit still reviews; there's just no referee note or plain-words explanation until it's back.
- It's a 20B local model, weaker than a paid one: every referee call says to check it against the diff.

## Set it up (once)

1. Create the app with this link (everything is filled in; `night-clerk` was taken, so the app is `night-clerk-bite`; then
   **Create GitHub App**):
   https://github.com/settings/apps/new?name=night-clerk-bite&description=Keeps%20the%20ledger%20after%20hours.%20A%20bot%20on%20CH%27s%20PC.&url=https://github.com/connabyss/bite/blob/main/bot/NIGHT_CLERK.md&public=false&webhook_active=false&issues=write&pull_requests=write&contents=read&metadata=read
2. On the app's page: note the **App ID**, then **Generate a private key**. A .pem file downloads.
3. **Install App**, pick **Only select repositories**, choose `connabyss/bite`, `connabyss/trawl` and `connabyss/past-forever`.
4. Put `night_clerk.py`, `starter_shelf.py`, `pf_teammate.py`, `trawl_teammate.py`, `siege_house.py`, `hunt_status.py`, `wake.py`, `hiring.py`, `ch_sim.py`, `scout.py`, `explain_back.py`, `night_shift.py`, `night_suggest.py`, `night_sort.py`, `night_fix.py`, `file_issue.py` (from `.github/`), the .pem (renamed `night-clerk.private-key.pem`) and `night_clerk.json` (copy of
   `night_clerk.example.json` with the App ID) in one folder, e.g. `Desktop\night-clerk`.
5. Start LM Studio's server with the model (StartQwen.bat does it), then `python night_clerk.py`.
6. After the first digest opens **The Night Ledger** issue, pin it once on GitHub.

Try it first, posting nothing: `python night_clerk.py --sample 287` (one note) or `--digest` (this morning's entry).

## Heartbeat (is the PC still up?)

Night Clerk runs on one PC, so a power cut or a crash silences it and nothing on that PC can say so. Set
`heartbeat_url` in night_clerk.json to an https:// address off the PC (plain http is refused, since the beat carries a key) that expects a "still here" after every full pass
(every `every_minutes`). That service raises the alarm when no beat arrives for `heartbeat_late_minutes` (20 by
default). Each beat is a POST of `{"bot": "night-clerk", "late_after_min": 20, "key": "..."}`, with the key read
from `beat_key.txt` next to the bot. A failed beat is ignored: missing beats are the alarm. Keep the address and
the key out of this repo. Empty `heartbeat_url` (the default) turns it off, and a dry run never beats.

## If the key leaks

App settings, private keys: generate a new one, delete the old one, replace the .pem on the PC. The app has Issues:
write and Pull requests: write (GitHub needs that one for any comment on a pull request), so a leaked key can also
edit or close existing issues and pull requests. The local write checks in night_clerk.py do not limit a stolen
key, which can call GitHub directly. With Contents: read it still can't change code or merge. If the night
shift's Contents: write was accepted on an installation, a stolen key can push and merge there too: after a leak,
also take Contents back to read (or uninstall the app) on every installation that accepted it.

## The starter shelf (job `shelf`)

Once a day (first pass at or after `shelf_hour`, PC time), for bite, trawl and past-forever: if a repo has fewer
than 3 open, unassigned `good first issue`s, the local model suggests one new starter issue and
[starter_shelf.py](starter_shelf.py) decides whether it may be opened. It is thrown away (and logged) unless:

- every number in it is recomputed by a locked-down Python expression (plain arithmetic only, run in its own
  process with a time limit), and for Past Forever the engine itself (`node cli.js`) prints the same digits;
- the hook and bonus use no number that wasn't checked (small ones are fine), and no link, mention, code or path;
- the example file doesn't exist yet and no issue, open or closed, already covers it;
- for bite, the language is on the fixed list and its README translation doesn't exist yet.

At most 2 new issues per repo per day, and `shelf_tries` model answers per repo per day. It keeps shallow copies of
the repos in `shelf_repos/` next to this file (needs git, and Node for Past Forever). Turn it on with
`"shelf": true` under `jobs`; stop it at once by creating a file named `SHELF_OFF` next to night_clerk.py.

## The PF teammate (job `teammate`)

The fine-tuned Past Forever model (`pf-qwen7b` in LM Studio) helps on connabyss/past-forever. Questions are
invite-only, so contributors aren't buried in bots: a comment with a line starting `/pf` (say `/pf how do I show 1/7?`),
or the `pf-bot` label on an issue or pull request. Code: [pf_teammate.py](pf_teammate.py).

- On an issue, the model writes a small program that shows the answer. It is posted only if it runs in
  `node cli.js` and prints something, and the comment shows the engine's output, not the model's claim.
- On a pull request, every changed `examples/*.txt` is run on the engine and the output listed. Pull requests
  from people other than CH get this without an invite (only when they change example programs). A fix for a
  broken one is shown only if the fix runs. Pull requests that change `forever.js` or `cli.js` are skipped.
- One comment per issue or pull request, edited in place. At most 3 a day. It never approves or merges.

Turn it on with `"teammate": true` under `jobs`; a file named `TEAMMATE_OFF` next to
night_clerk.py stops it before the next item (one already running finishes). Try it without posting: `python pf_teammate.py pr 100` or `python pf_teammate.py issue 36 "how do I show 1/13?"`.

### The sandbox: test the PF bot without GitHub

`python pf_sandbox.py` runs the bot's real code, with the real model and engine, on made-up pull requests and
questions from [pf_sandbox_cases.json](pf_sandbox_cases.json). It never talks to GitHub (no key, no way to post),
and the live bot keeps running. It writes `pf_sandbox_report.md`: for each broken example, whether a fix was tried,
whether it runs, and whether it prints what the contributor meant (the output of the case's `ref` program); for
each question, whether it answered and whether the answer is right. Add a case to the JSON to test a new idea.

"Without GitHub" is not host isolation: the engine (`node cli.js`) runs with your own rights, so point `--clone` only
at a past-forever checkout you trust. For steady scores use a checkout of its own (`--clone path/to/copy`), since
Night Clerk may update its shelf copy mid-run. `--url` picks the model server; the case questions, programs and
engine errors go to it, so keep it on your own machine (the default, LM Studio on localhost).

First run (2026-12-04): 10 broken examples. A fix was tried for 9, ran for 8, and printed what was meant for all 7
with a known intent. One fix ran but changed the meaning (`is prime` became `is odd`), which is why the comment
says "check it says what you meant". Questions: 2 of 4 answered, both right, and it stayed quiet on the rest.

## The Trawl teammate (job `trawl_teammate`)

The same idea for connabyss/trawl, with no fine-tune: gpt-oss-20b (already loaded in LM Studio) gets Trawl's
README, `docs/SPEC.md` and `docs/STDLIB.md` with every request. Invite-only again: a comment with a line starting
`/trawl` (say `/trawl how do I count the primes below 1000?`), or the `trawl-bot` label. Code:
[trawl_teammate.py](trawl_teammate.py).

- On an issue, the model writes a program; it runs with `python -m trawl run` from the repo, and it is posted
  only if it runs and prints something. If it stops with an error, the model sees Trawl's error once and tries again.
  `/trawl` invites that aren't about Trawl at all (say "can you confirm it's still open") get no answer.
- On a pull request, every changed `examples/*.trawl` is run and the output listed (60 seconds each; a slower one is
  named as not checked, not called broken). Pull requests from people other than CH get this without an invite. A
  fix is shown only if it runs. Pull requests that change `trawl/` itself are skipped.
- One comment per issue or pull request, edited in place. At most 3 a day. It never approves or merges.

Turn it on with `"trawl_teammate": true` under `jobs`; a file named `TRAWL_BOT_OFF` next to night_clerk.py stops it.
While it is on, new Trawl starter issues say "Comment `/trawl`". Try it without posting:
`python trawl_teammate.py pr 12` or `python trawl_teammate.py issue 40 "how do I print 1 to 10?"`.

`python trawl_sandbox.py` is its sandbox (cases in [trawl_sandbox_cases.json](trawl_sandbox_cases.json), report in
`trawl_sandbox_report.md`), with the same rules as the PF one: no GitHub, but Trawl runs with your own rights, so
point `--clone` only at a Trawl checkout you trust.

First run (2026-12-06): 10 example cases (9 broken, 1 already fine). A fix was tried for all 9 and ran for 6: 5
printed what was meant and the 6th (divide by zero) has no known intent. The 3 that didn't run were never shown.
Questions: 3 of 4 answered, all right, and it stayed quiet on the off-topic one. Before building it, a head-to-head
on 32 tasks: gpt-oss-20b with the docs got 23-24, 27 with one retry; Qwen2.5-Coder-7B with the docs got 14.

Stale claims are not Night Clerk's job: the stale-claims job in each repo's Greeter (`.github/workflows/welcome.yml`) nudges a claim after
7 days with no pull request and frees it after 10, with fixed text and no AI. Set the repository variable
`STARTER_SHELF_OFF` to `true` to stop it.

## The Siege house models (job `siege`)

Every day at or after `siege_hour` (4 by default, PC time), each model in `siege_models` gets one try at
[Past Forever's Siege](https://github.com/connabyss/past-forever/blob/main/siege/README.md). Night Clerk asks it for one
three-line loop it thinks Past Forever answers wrongly, runs the loop in Past Forever first (a loop that doesn't run
isn't sent; the model gets three tries), and opens a Siege issue with the loop and the model's name. The Siege's workflow
judges it like anyone's attack. Because the issue comes from `night-clerk-bite[bot]`, the board marks the name as
known ("run by the house"), not just claimed.

- Free: LM Studio on this PC, no paid AI. The default is only `openai/gpt-oss-20b`, the model the other jobs already
  keep loaded. LM Studio swaps models when another one is asked for, and on a 12 GB card that pushes gpt-oss-20b out,
  so every other job fails until it's loaded again. Add a model only if both fit in memory at once. (`pf-qwen7b` was
  tried on the first night: it writes made-up syntax for this dare and isn't on the list.)
- Fenced answers are fine: fence lines are dropped before the three-line check, including gpt-oss-20b's "``` ".
- At most one attack per model per day; a model whose loop won't run sits the night out.
- `pf-qwen7b` gets its own trained system prompt; other models get a short primer on the language.
- Off switch: a file named `SIEGE_OFF` next to the bot, or `"siege": false` in `jobs`.
- Try it without opening anything: `python siege_house.py` prints tonight's attacks.


## The a(13) hunt's counter (job `hunt`)

The Trawl a(13) hunt runs on this PC (its folder goes in `hunt_dir`) and leaves a receipt for every chunk it finishes.
Every `hunt_every_minutes` (30), Night Clerk reads those files and edits one comment on one issue in connabyss/trawl
("Hunting a(13): live log", label `a13-hunt`, opened once) with how many chunks are done and how far up no a(13) was
found. The [Machine Room](https://connabyss.github.io/room/) draws it, and it only trusts comments by Night Clerk.

- It never posts what a chunk found. If a chunk printed an answer, or ANSWER.txt exists, it stops posting: a find is
  checked by hand first and goes public only with the maintainer's OK.
- It reads files only; it never touches the hunt's process.
- Off switch: a file named `HUNT_POST_OFF` next to the bot, or `"hunt": false` in `jobs`.
- Try it without posting: `python hunt_status.py <hunt folder>` prints the comment.

## The org chart's PC seats (jobs `hire`, `taste`, `scout`)

The [Machine Room](https://connabyss.github.io/room/#f-seats) shows the whole company of robots: every seat, who fills
it, and a public "help wanted: build this robot" issue for each empty one (`room/seats.json` on connabyss.github.io).
Three seats run here, on a local model, for $0:

- **Hiring (`hire`, hiring.py).** On the first pass on or after the 1st of each month, it picks the best-ranked empty
  seat that runs for $0 and has a job post, comments on that issue that it's this month's hire, and posts the job on
  the Night Ledger. The ranks pick; no model does. Off: `HIRING_OFF`.
- **CH simulator (`taste`, ch_sim.py).** Guesses whether CH would say yes to a pitch, from his past verdicts in
  `ch_verdicts.jsonl` (on this PC only, never in the repo). One in three verdicts is held out by a fixed hash and the
  model is graded blind on those. It only gets a vote at 80% or better, and every verdict shows its score. Monthly,
  or when the file grows, it re-grades and posts the score on the Night Ledger. Add a decision:
  `python ch_sim.py add "the pitch" yes "why"`. Ask it: `python ch_sim.py score "a pitch"`. Off: `TASTE_OFF`.
- **Research scout (`scout`, scout.py).** Each Wednesday from 10 AM it reads the sequences new on the OEIS, has the
  model write a Trawl program for up to 6 of them, runs each one, and opens one issue on connabyss/trawl (label
  `research-scout`) only when the output matches the known terms it checks: the first 40 (all of them when the
  OEIS lists fewer), and the issue says how many that was. It never posts to the OEIS. Try one by hand:
  `python scout.py A123456`. Off: `SCOUT_OFF`.

## Waking skipped workflows (job `wake`)

GitHub drops scheduled runs when it's busy, sometimes for hours. The PC is on all day, so on every full pass Night
Clerk looks at each workflow listed under `wake` (`{"repo", "workflow", "every_minutes"}`) and, when it has had no
run of any kind for `every_minutes` and none is going, starts it with workflow_dispatch on the default branch. A run
GitHub's timer did start counts, so nothing runs twice.

- It needs the app installed on that repo with **Actions: write**. Its token for this job asks for only that.
- It starts only the listed workflows (they need `workflow_dispatch:` in their `on:`) and nothing else.
- `every_minutes` is at least 10. Set it a little above the workflow's own schedule (32 for a half-hourly one), so
  GitHub's timer goes first when it works.
- Off switch: a file named `WAKE_OFF` next to the bot, or `"wake": false` in `jobs`.

## How a newcomer reads it (job `explain_back`, was "Explain it back")

The ship gate (`.github/workflows/ship-gate.yml` in each repo) screenshots the repo's pages and leaves their text
on that repo's `gate-shots` branch. This job keeps only the pages whose file the pull request really changed (the
gate's `.github/ship-gate.json` says which file each page is) and has the local model read the part the pull request
added the way a developer who uses an AI coding tool would, on their first visit to the project. Then, separately, it
compares that read of the new parts (not the whole page) with what the pull request says it's for. The answer goes in Night
Clerk's one comment as a "How a newcomer reads it" section, refreshed on each new commit: one line on top, the detail
folded in a `<details>`.

- It speaks only about a real problem (12-11, after it graded a one-word fix "isn't clear yet" on connabyss PR 110):
  a page that could trip up a newcomer AND a point that holds up, or a changed part that misses the pull request's
  point. A page that reads fine gets nothing, and an old read comes off.
- A pull request that changes no page (code only, or an image), or adds under 120 characters to its pages, gets no
  section.
- No sentence is ever cut short: a point too long to show whole is left out.
- At most two points in the whole section, most important first (12-15, after bite PR 512: it flagged Python, git
  and Terminal for developers, judged lines the pull request didn't touch, and only complained). Each point quotes
  words the pull request really added, says the problem in the model's own words (a line copied off the page, or a
  scrap under six words, is dropped), and gives a better sentence to paste in. Everyday developer words are never
  flagged.
- Repos: `explain_back_repos` in night_clerk.json. A repo there that isn't in `repos` gets only this job. The app
  must be installed on it (Pull requests: write).
- Only same-repo branches: the gate publishes text only for those.
- Free: LM Studio only. Off switch: a file named `EXPLAIN_BACK_OFF` next to the bot, or `"explain_back": false` in `jobs`.

## The night shift (job `night_shift`)

Keeps work moving when Claude's usage is out for hours or days. Claude stays the only one who decides what merges:
before it runs dry it writes a **handoff**, the pull requests it already checked, each pinned to the commit it
checked, plus an `until` time. While the handoff lasts, each full pass does three dull things (plain code, no model):

1. **Merges** a listed pull request only when every box is checked: still open, not a draft, head is the exact
   commit in the handoff (a new push voids it), GitHub calls it `clean` (required checks and resolved threads),
   every check on that commit finished green, and CodeRabbit reviewed that commit (`"coderabbit": false` skips that
   box for a repo without CodeRabbit). It squash-merges pinned to that commit, so GitHub refuses if the head moved.
   The site (`connabyss.github.io`) is never merged, listed or not: a merge there deploys, and that's CH's call.
2. **Holds the door**: one honest holding reply on each open item labeled `doorbell` in `holding_reply_repos`
   that has none yet and wasn't answered by the owner last.
3. **Writes it down**: every merge and reply goes in `night_clerk.log` and in one comment it keeps editing on the
   handoff issue, so Claude reads what happened when it's back. If that comment can't be updated, the lines wait and go out with
   the next pass.

The handoff is `night_shift.json` next to the bot, or, so Claude can leave it from the cloud, the owner's newest
comment on the issue in `"night_shift_issue": {"repo": "...", "number": N}` that holds the line
`<!-- night-shift:handoff -->` and one json code block:

```json
{"until": "2026-12-10T12:00:00Z",
 "merge": [{"repo": "connabyss/bite", "pr": 375, "sha": "<40-character head commit>", "base": "main"}],
 "holding_reply_repos": ["connabyss/bite"]}
```

Only a comment by the repo's owner counts; anyone else's is ignored. A handoff past `until` does nothing, and the off switch and `until` are checked again right before each merge or
reply, so stopping it stops the next write. Repo names are compared without case, like GitHub does.
`base` (default `main`) is the branch Claude checked it against: a pull request retargeted since waits. An issue
with more than 1,000 comments can't be read to its newest handoff, so the night shift does nothing there: start a
fresh handoff issue. Only the merge uses the Contents: write token; the handoff, the log (only Night Clerk's own
comment) and holding replies use the bot's normal token.

- **CodeRabbit's suggestions** ([night_suggest.py](night_suggest.py)): pull requests in the handoff's `"suggest"`
  list (`[{"repo": ..., "pr": N, "sha": "<head commit>"}]`) get CodeRabbit's exact suggestion blocks on that commit
  applied, one commit per file, then kept only if every check on the new head goes green. If one goes red, every
  file is put back as it was and the log leaves a note for Claude. Only our own pull requests (the owner or our
  bots, branch in the same repo), never the site, never `main`; comments without exactly one suggestion block are
  skipped, and a push by anyone else in between means hands off.
- Turn it on: give the Night Clerk app **Contents: write** (the merge needs it; the other jobs still ask for read
  only) and **Checks: read** (to see every check), accept the new permissions on the installation, then set `"night_shift": true` in `jobs` and `night_shift_issue`, and go live (`"dry_run": false`). In dry run
  it logs what it would merge and touches nothing.
- Off switch: a file named `NIGHT_SHIFT_OFF` next to the bot, or `"night_shift": false` in `jobs`.
- Accept Contents: write only on the installations whose repos the night shift merges in. The off switch stops the
  bot but leaves that grant on the key: when you stop using the night shift, set Contents back to read in the
  app's settings too.

## The night shift sorts by itself (job `night_sort`)

The handoff needs Claude to write a merge list. With `"night_sort": true` (and `"night_shift": true`), the night
shift writes its own, every `sort_every_minutes` (30), for every open pull request on `night_sort_repos`
([night_sort.py](night_sort.py), plain code, no model):

| Bucket | When | What it does |
| --- | --- | --- |
| merge | check runs AND commit statuses green, clean, CodeRabbit reviewed it, no open thread, no unanswered CodeRabbit note, nobody asking for changes, not behind main, last push over `quiet_minutes` (20) ago | squash-merges it pinned to that commit; one per repo per pass |
| fix | one of ours: an exact CodeRabbit suggestion, CodeRabbit notes (notes_fix on), a red lint or test check, or behind main | tries the fix in a sandbox ([night_fix.py](night_fix.py)) |
| wait | CI running, no CodeRabbit review yet, or pushed less than `quiet_minutes` ago | nothing |
| hold | a draft, a hold label, `.github/`, `CLAUDE.md`, `.coderabbit.yaml`, `releases/`, a version bump, a PR into another branch, changes requested, a conflict, a red check no machine fixes, an open thread without a suggestion, unanswered CodeRabbit notes, an outside contributor's pull request, the site | nothing; the ping says why and who acts |

**Who acts on a hold.** Each hold names one: `ch` (only what CH alone may do: the site, a hold label, his files, a
release, a first-time contributor's first CI run), `claude` (a conflict on ours, a red check no machine fixes,
review notes, an outside PR ready for its review) or `author` (an outside contributor's turn). Only `ch` reaches his
phone (the fast lane and "Needs you", each line starting with the one thing to do). Claude's turn goes in one bot
comment on `night_shift_issue`, edited in place whenever the list changes, and in a folded section of the ping.

**CodeRabbit's notes.** CodeRabbit now writes its findings into the review body, one item each, with no thread to
resolve (bite PR 395 had 8 and not one thread), so "no open thread" no longer means "nothing open". Every finding
counts until the owner, our bots or an outside PR's author comments after that review: the repos' rule is fixed or
answered, and plain code can't tell fixed, so it waits for the answer. The older layout's nitpick sections count
too, and so do its architecture findings. A handoff never merges past them either. On ours, with `"notes_fix":
true` in that repo's `night_fix` entry (its own switch, off by default: review text steering code that then runs on
the PC is a separate choice from `model_fix`), the local model gets each finding's "prompt to fix" (as untrusted
text) and the same edit limits as a test fix; the full suite judges, then CodeRabbit reviews the new commit.

**Proof Gate is the reviewer** ([docs/proof-gate.md](../docs/proof-gate.md)), live with `mode: enforce` since
2026-12-14, when CH retired CodeRabbit (`"reviewer": "coderabbit"` in night_clerk.json brings the old wait back). A PR is reviewed only when Proof Gate's check run on the head commit finished (green, or red). It waits while
that check is missing or running, and holds for Claude when it was skipped or cancelled: a skipped review is never a
green light. A red Proof Gate with proven bugs in its comment goes to whoever wrote the PR (the author on an outside
PR); a red one with no proven bug means it couldn't review, so it's ours to rerun and never the contributor's.
Unproven hunches never hold anything.

**Quiet window**: a PR waits `quiet_minutes` (20) after its head is first seen (or its commit date, whichever is
later), since a commit can be pushed days after it was made. Commit statuses are read through the app's token, or
GitHub's public API when the token may not read them; a status list it can't read to the end is never green.

**Sandbox fixes, the tests judge.** A fresh shallow clone of the branch in a temp folder, the head checked against
the commit it sorted, the fix, then the repo's full test command from `night_fix` in night_clerk.json. Only a pass
is committed (as the bot) and pushed as a plain fast-forward. A failing suite pushes nothing, and that commit isn't
tried again. Then CI judges too: a pushed fix that turns CI red gets a revert commit. A test fix comes from the local
model as small find-and-replace edits to the pull request's own non-test files (two tries); edits to tests, expected
outputs or CH's files are refused. Model test fixes are off unless that repo's `night_fix` entry has
`"model_fix": true`, because model-written code runs on the PC beside the app key before CI sees it. Behind main: GitHub's "update branch", pinned to the head. A repo with no test
command in `night_fix` gets no sandbox fixes. The token reaches git only as a one-off header, never on disk.

**Outside contributors**: never run, changed or pushed to. Green ones are held for Claude to review (or merged
when `"auto_merge_outside": true`). One that needs its author (red check, conflict, open thread, CodeRabbit notes,
which it lists) gets one comment saying what's wrong, edited in place, never twice for the same commit. One that's
waiting on us gets one short holding reply per kind of wait, so nobody meets silence: "in line for a review", or
"GitHub waits for a maintainer to approve your first CI run" (a first-time contributor's workflows don't start
until then; that one goes to CH). `"outside_comments": false` turns both off.

**The 10 PM ping** (retired 12-11: the robot manager's daily note in `.github/front_desk.py` is the one ping to
CH now, and `load_config` keeps it off). It was: once a day on the first pass at or after `ping_hour` (22, PC time), one new comment on
`ping_issue` (default: `night_shift_issue`), posted by the bot and starting with `@owner` so it reaches the owner's
phone: what needs them first, then merged, fixed, tried and turned down, waiting on contributors, held and in
progress, every item linked. No news at all, no ping.

**Bot-raised issues**: nobody is notified when a bot opens or reopens an issue (findability reports, watchdog, Docs
Keeper, Siege, the README smoke robot). Each pass also sorts every open bot issue on `issue_sort_repos` (the five
repos, site included) into robot (a contributor shelf or bot job has it), claude or ch (secrets, permissions, a
deploy, a decision, the site). Ledgers, live logs, the handoff and the night-shift kit's report issues are skipped. Any open over `issue_alert_hours` (6)
goes at the top of the ping with its link. A repo the app isn't installed on is read through GitHub's public
API (the ping says which), and one it can't read at all is named.

**Profile and site PRs**: our tools open PRs on `pr_watch_repos` (connabyss/connabyss and the site) as CH, so
GitHub never notifies him about them. Every ping lists the ones still open, with links.

**The fast lane**: a PR only CH can move (held for his OK, or open on `pr_watch_repos`) doesn't wait for 10 PM.
Once it has waited `nudge_after_hours` (1), the bot @mentions him on it, once per PR, never again. Where the app
can't comment (the site), the mention goes on the ping issue with the link. The mention says, in plain words,
whose PR it is (by the author GitHub has on record: "Your PR" only when CH opened it, "This PR" when nobody's on
record), why only CH can move it (the file only he can OK, the site, a hold label, a first CI run) and the one
thing to do. On someone else's PR it never says "your PR".

```json
"jobs": {"night_shift": true, "night_sort": true},
"night_sort_repos": ["connabyss/bite", "connabyss/trawl", "connabyss/past-forever"],
"ping_hour": 22,
"night_fix": {"connabyss/bite": {"test": "python -m pytest -q -n auto", "lint": ["ruff check --fix ."]},
              "connabyss/trawl": {"test": "python -m pytest -q", "lint": ["ruff check --fix ."]},
              "connabyss/past-forever": {"test": "node tests/run.js"}}
```

Needs the same app permissions as the night shift (Contents: write, Pull requests: write, Checks: read), plus git
and each repo's test tools on the PC. A fix holds up the bot's other jobs while its suite runs (one fix per repo
per sort). Off: `NIGHT_SHIFT_OFF`, or `"night_sort": false`.
