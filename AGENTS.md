# Coding AIs, read this first

## Rules for coding agents

- Claim a fix only after a test proves it.
- If the tests still pass with your change taken out, the fix isn't proven.
- No regression test means it isn't fixed.
- Quiet is not a pass: Bite staying silent doesn't mean the code is right.

**Changing Bite's own code?** Read [CONTRIBUTING.md](CONTRIBUTING.md) first. It applies to you too. Then read
[Working on Bite's own code](#working-on-bites-own-code) at the end of this page.

For any coding AI (Claude Code, Codex, Cursor, Copilot and others) and the people who use them. Your person
pointed you at this repo. It's **Bite**, and it's mostly for **you**. One tool, one job: **it checks whether the "fixed" in your recent commits
is actually true.**

**Its track record first: [docs/track-record.md](docs/track-record.md).** Every line links to a public issue, PR or
commit, so you can check each one yourself.

It doesn't change how you work. Whatever process your person uses stays as it is. Bite only looks back at
commits that say they fixed something and tests whether they did.

## Ask your person first

The fastest way to judge Bite is on your own project: did any of your recent "fixed" commits not hold? Don't run
anything yet. **Ask your person first**, in one line, something like: "Want me to run Bite on this repo? A free
pass (`--free`) shows which recent changes no test guards. Testing the claims themselves needs your own
Anthropic API key, and `--budget` caps what a run spends ($1 by default)." Run it only after they say yes.

## Quick start (after your person says yes)

```
pipx install bite-check
cd <their repo>
bite --free
```

- A project that isn't cloned yet: `bite --free https://github.com/OWNER/NAME` clones it first (its tests run its code).
- No pipx: `python -m pip install bite-check`, then `python -m bite_check --free <their repo>` (works even when
  pip's command folder isn't on PATH, as is common on Windows). A folder after `--free` saves the `cd`.
- `bite --free` costs nothing and needs no key. It checks recent commits from any coding AI or person.
  `bite --help` lists the rest.
- The project's own test runner (e.g. pytest) must be installed in the environment its tests run in, or Bite
  stops and prints the install line.
- Every run ends with a one-page report, `bite_proof/report.html`, to open in a browser.
- Update: `pipx install --force bite-check --pip-args="--no-cache-dir"` always gets the newest version (plain
  `pipx upgrade` can miss a fresh release because pip reuses its saved list). `bite --version` says when one is out.

## What `bite` does (same as `python recent.py`)

1. Finds recent commits that changed code and claim a fix, whoever or whatever wrote them (`--last 40` by
   default; `--serious` keeps only claims about data, money, logins, security, crashes or leaks).
2. Free: takes each change back out and runs the tests. If they still pass, no test guards that change. If the
   commit added tests and they still pass without its code, they test nothing it did: "ITS TESTS DIDN'T NOTICE".
   When no commit claims a fix, Bite says so and checks only the commits that added tests (`--any`: all).
   It only takes out code in the language the tests run (pytest: Python; npm test: JavaScript or TypeScript;
   cargo, go, dotnet: theirs; Maven and Gradle: Java and Kotlin). A commit that changed only other code is listed as code the tests can't run.
   Before flagging, it rules out the usual harmless reasons and says which: a change built for another OS than
   the one it runs on, a tidy-up commit, tests that don't name the changed code, or a gap a later commit closed.
   The comeback alarm, also free: if a later commit put a checked fix's old code back, Bite says "UNDONE BY A LATER
   COMMIT" and names that commit (`bite --demo comeback`). A later commit that says it's a revert is only noted.
3. Paid (your own API key), for the top suspects: a fresh worker writes one small test of the commit's own
   claim, including the odd inputs the claim covers, on a copy of the project at that commit. Bite runs the test
   itself, twice, on that commit and on today's code. A second fresh check must agree the test asks only for what the commit claimed
   and fails for a real reason. Only then is it shown.
4. Output: the worst false "done", its failing test and the command to rerun it, in `bite_proof/`.
5. `--write-tests` (your own API key, capped by `--budget`), instead of step 3: for each change no test noticed, a
   fresh worker writes the missing test. Bite keeps it only if it passes twice with the change in, fails with
   the change taken out, and a second fresh check calls it fair, then shows it ready to paste in (in bite_proof/FREE_REPORT.md and the pull request
   comment; the Action's `write-tests: true` with `anthropic-api-key`). The Action also offers each kept test as a
   download (bite-missing-tests), and with `open-pr: true` opens a pull request with them into the checked branch.

**What it found on public repos, honestly:** across every round so far, 137 fix claims tested and 8 false (the README's
Limits section). The latest rounds alone (evidence/RECENT.md): 104 fix claims in 11 projects (all commits made with
Claude Code), 4 false "done" shown, all real. The two that matter: the prosemirror-py
memory leak in [docs/track-record.md](docs/track-record.md), and a
python-vcr-tests database recorder that said it recorded every query but kept only the last one per cursor. Most
repos had none: on well-kept code, AI fix claims mostly hold, and Bite stays quiet. The second check threw out
11 failing tests that weren't fair, so what it shows is meant to be right.

## Live, in Claude Code

`bite live` runs the free check on the changes since the last commit, right away. The Claude Code plugin in this
repo (`/plugin marketplace add connabyss/bite`, then `/plugin install bite-check@bite`) runs it each time you finish a turn
that changed code: if no test notices your change, you're sent back once to add one that fails without it. Treat
that as the person asking for the test. `/plugin install fixed-or-not@bite` adds the skill and `/bite`, which runs it on demand. No key needed.
In OpenAI Codex CLI, OpenCode or Pi, `bite live --setup codex` (or `opencode`, `pi`) adds the same end-of-turn
check (docs/live.md).

## Live, in any coding AI

`bite mcp` is an MCP server with one tool, `check_fix`: the same free check, for any coding AI that takes MCP servers
(Claude Code, Cursor, Copilot in VS Code, Windsurf, Codex, Gemini CLI; setup lines for each in docs/live.md). Call it
after you fix something and before you tell your person it's fixed. Pass `folder` (the project you changed) when
the server wasn't started there, and `since` to check a branch. If it says no test noticed, add a test that fails
without your change, then call it again. "Couldn't check" is not a pass: say so. No MCP? Run `bite live`.

## Setup (once your person says yes; they only paste a key, and only for the paid step)

- Python 3.10+ and git. `pipx install bite-check` gives the `bite` command (no venv
  to activate); run it inside their repo. `pipx inject bite-check claude-agent-sdk` adds the paid step's
  package. If they have no pipx: `python -m pip install --user pipx`, `python -m pipx ensurepath`, new window.
  Bite checks for git and the test runner (e.g. pytest) first and prints the install line if one is missing.
- Optional `.bite.ini` in their repo, first line `[bite]` (older files with `[kit]` still work), then
  `test_command = <their test command>` (Bite guesses pytest, npm test, deno test, cargo test, go test, dotnet test, Maven or Gradle when it isn't set; the project's own mvnw or gradlew first). `claim_command` runs one test
  file (`{file}`) if adding the file to test_command doesn't work for their runner. For dotnet test Bite runs
  the claim test with `--filter "FullyQualifiedName~BiteClaim"` instead of a file path; for Maven with
  `-Dtest=BiteClaim*` and for Gradle with `--tests "*BiteClaim*"`, inside the claim's own module. Maven and Gradle
  need Java (a JDK) installed. Unity projects: their
  tests run inside the Unity editor, so set test_command yourself (Unity's `-batchmode -runTests`).
- `test_covers = Assets/Sim/*, tests/*`: the paths the test command can reach. Commits that touch none of them
  are listed as outside the tests' reach, not checked (otherwise they all look like "no test noticed").
- `free_test_command = <a faster subset>`: used by the free pass only; the claim tests still use test_command.
  A slow suite: `--jobs 4` checks 4 changes at a time (not with a test command that already runs side by side,
  like pytest `-n auto`: they'd fight for the same cores), `--shard K/N` splits one check across N machines, and
  changes already checked with ✅ (bite_proof/checked.json) are skipped while the settings stay the same and no test file is deleted
  (`--again` checks them all).
  The free pass prints each result as it goes and saves it, so stopping early keeps what it found. Its output
  folder, bite_proof/, has its own .gitignore so it stays out of their commits.
- Git LFS: Bite's copies come from `git archive`, which writes LFS files as pointers. Bite puts the real files
  back from the repo's LFS store (or with git-lfs) and says so if it can't.
- Docker recommended: `contain_command = docker run --rm --network none -v "{project}:/work" -w /work <image with
  their deps> sh -c {cmd}` runs every test and every worker command in a box with no network.
- Key (paid step only): key.txt next to bite.py (a new Anthropic API key, with a spend limit) or
  ANTHROPIC_API_KEY. Never ask for it in chat.
- **The paid step runs on Anthropic's Agent SDK, so it needs an API key and never uses your person's Claude login
  or plan.** Anthropic's Agent SDK rules say tools built on it must use API keys, not claude.ai login or plan limits, unless Anthropic approved them
  (https://code.claude.com/docs/en/agent-sdk/overview). So don't patch it to fall back to a login.
- Self-test, no key: `python -m pytest` (or `python tests/selftest.py` without pytest).

## Limits, plainly
- It tests a claim; it can't prove a commit has no other bugs. A claim that holds is just that.
- It only shows what the second check calls fair and real, so it will often stay quiet. Quiet is not a pass.
- It needs the project's tests to run. Tests that need a full git checkout fail on its copies, so those
  commits show as "tests already fail".
- The worker runs code the project's tests run. Without Docker, that is with your user's rights.
- Tricks we threw at it, and the ones that still fool it: [TRICKS.md](TRICKS.md).

## Working on Bite's own code

Read [CONTRIBUTING.md](CONTRIBUTING.md) first. It applies to you too. These are the extra notes for a coding agent.

- Want an issue? Comment on it first to say you're taking it, so two people don't do the same work. An issue
  with an assignee is taken; one with no assignee is free, even if it has comments. If someone
  already did and hasn't pushed anything in a week, ask on the issue before you start.
- Set up with `pip install -e .[test]`. Run `python -m pytest -n auto` after every change. No key and no network
  are needed, and every test must pass before and after your change. That is the same suite CI runs (it splits it
  in two parts per machine to save time).
- A bug fix comes with a test that fails without it. Prove it: take your change out, run the test, see it fail.
  Bite checks Bite too, so run `bite live` before you commit; it says whether any test notices your change.
- Changed a message Bite prints? Search `tests/` for its old wording and update those checks on purpose. Never
  loosen a check just to make it pass.
- Keep the tests offline. A test never needs an API key, a network call or a real clone from the internet.
- CI runs on Linux, Windows and macOS (Python 3.10 and 3.13), and every test job must pass. Use `pathlib` for paths and
  open text files with `encoding="utf-8"`, or Windows breaks.
- Never bump `version` in `pyproject.toml`. Merging a version bump publishes a release to PyPI. Releases are
  planned by the maintainer. A release bumps both versions in `server.json` too (the MCP Registry listing);
  a test checks they match.
- Don't widen `SAFE_COMMANDS`, `SAFE_GIT`, `DANGER` or `REVIEW_ONLY_DEFAULT` in `bite.py` without saying why in
  the pull request. They keep the paid step's worker inside its copy of the project.
- The paid step uses an API key, never a Claude login (see Setup above). Don't add a login fallback.
- A link to a new page can go in the same pull request that adds the page; the link check reads it from there.
- Your pull request's title becomes its line in the release notes. Write it as a short
  [Conventional Commit](https://www.conventionalcommits.org/): `fix(recent): refuse --jobs 0 instead of quietly using 1`.
- Add an `Assisted-by: <tool>` line to the commit message or the pull request. Fill in the template's "How you
  checked it" with the commands you ran, and check its two boxes honestly.
- When you draft a review of someone's pull request, follow "How we review" in CONTRIBUTING.md.
- After you open the pull request, read every bot comment: CI, Bite's own check and Proof Gate (our own reviewer:
  a finding blocks only when the test it wrote fails on your pull request and passes on main). Fix what's real or
  reply saying why not. Push your fixes in one commit, not a drip of small ones.
- Don't reply to each review round. Fix what's real in your next push and resolve the threads you fixed. Once the
  pull request is ready, post at most one reply, covering only the points you didn't fix and why.
- Pull requests are squash-merged, so your branch's commit history doesn't need to be tidy. A conflict caused by
  changes on `main` is the maintainer's to fix, not yours (see "How we review" in CONTRIBUTING.md).

Where each file lives: the table in [CONTRIBUTING.md](CONTRIBUTING.md#where-things-are).
