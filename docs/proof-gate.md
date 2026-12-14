# Proof Gate: a reviewer that has to prove it

Proof Gate is the pull request reviewer on Bite, Trawl and Past Forever. We built it ourselves. It follows the same
rule as Bite: **a claim counts only when a test proves it.**

## What it does on every pull request

1. **Find.** A free AI model reads the pull request's diff and lists real bugs, skipping style and taste. For each
   bug it writes one small test that should fail because of that bug. The diff is fetched from GitHub's API, so the
   pull request's code never runs in this step.
2. **Prove.** A second job runs each test, with no secrets and no write access: twice on the pull request, once on
   the base branch. A finding is **proven** when its test fails on the pull request with an assertion both times,
   and on the base it passes, or can't run because the code it tests is new.
3. **Fair check.** Another model call reads each proven test and checks that it asks only for what the finding
   claims. A test that asks for more becomes a note.
4. **Comment.** It posts one comment, edited in place on every push. Proven bugs come with the test, its output,
   and the command to rerun it. Everything else goes in a folded list of notes.

**Only a proven bug fails the check.** A note never blocks a merge, however sure the model sounds.

| What the test does | Result |
|---|---|
| Fails on the pull request, passes on the base (or the code is new) | **Proven**: blocks |
| Fails on the pull request and on the base | A real bug, but older than this pull request: a note |
| Passes on the pull request | Not a bug here: a note |
| Breaks for another reason (typo, wrong import), or fails only sometimes | Not proven: a note |

## Models, all free

It uses free models only, trying each in order until one answers:

1. OpenRouter's free models (an `OPENROUTER_API_KEY` secret). It only ever calls model ids ending in `:free`, so the
   key can't spend money. Free accounts get 50 calls a day, so a pull request is read in one to three big parts.
2. Groq's free tier (a `GROQ_API_KEY` secret), tried first when it's set.

GitHub Models was tried too, but every call to it answered a plain "OK", so it's left out. If none answers, the check fails with "Couldn't review this pull request". **No review never means a green check.**

## Using it in a repo

The workflow lives in Bite: `.github/workflows/proof-gate.yml`, with the script in `.github/proof_gate.py`. Other
repos call it:

```yaml
jobs:
  review:
    uses: connabyss/bite/.github/workflows/proof-gate.yml@main
    with:
      mode: enforce   # or "shadow": practice, writes only to the run summary
    secrets: inherit
    permissions: {contents: read, pull-requests: write, issues: write}
```

Each repo says how to set up and run a test in `.github/proof-gate.json` (`setup`, `test_file`, `test_cmd`,
`language`, `skip`). The review reads that file and `AGENTS.md` from the base branch, never from the pull request.

- **Replay an old pull request without commenting:** Actions > Proof Gate replay > Run workflow, then enter the repo and
  the pull request number. A replay lists findings and their tests but never runs pull request code: it would run
  with `main`'s cache, where a bad test could poison what `main`'s own workflows read.
- **Off switch:** set the repository variable `PROOF_GATE_OFF` to `true`.

## Limits, plainly

- **Pull requests from forks are skipped for now.** GitHub gives a fork's pull request no secrets, so no model can
  read it. The check shows as skipped, never as a pass, and our merge robot holds the pull request for a person. A
  trusted stage that reads forks safely is next.
- **A bug counts as proven only with a clean comparison.** The test has to fail on an assertion (not a crash) on the
  pull request, twice, and pass on the base (or the base can't import the new code). A second model call has to say
  the test is fair, in so many words. Anything short of that is a hunch, and hunches never block.

- Free models miss things a paid reviewer might catch. That's why nothing a model says can block on its own.
- Proof only works where a test can show the problem. Typos, unclear docs and design questions can only be notes.
- A very big pull request gets its first files read, and the comment names the files it skipped.
