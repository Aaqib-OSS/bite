# Contributing to Bite

Welcome, and thanks for helping. First open-source PR? You're in the right place: each
[good first issue](https://github.com/connabyss/bite/labels/good%20first%20issue) says where to look and when
it's done, and if you get stuck we'll help you finish. Bite is small on purpose, so the best PRs are small too.

Questions, ideas, or not sure where to start? Ask in [Discussions](https://github.com/connabyss/bite/discussions).

## Your first PR in 10 minutes

Never opened a pull request before? This is the whole trip, start to finish.

1. **Pick an issue.** Open the [good first issues](https://github.com/connabyss/bite/labels/good%20first%20issue)
   and choose one with no assignee (an assignee means it's taken; comments alone don't). Comment "I'll take
   this" so nobody else starts it. We'll assign it to you.
2. **Fork and clone.** Press **Fork** on GitHub, then:
   ```
   git clone https://github.com/YOUR-NAME/bite && cd bite
   git switch -c my-fix
   pip install -e '.[test]'
   ```
3. **Make the change.** The issue says which file to open and what "done" looks like. A bug fix gets a test
   that fails without your change: take the change out, run the test, see it fail, put it back.
4. **Check it.** `python -m pytest -n auto` should pass. `bite live` tells you whether any test notices your
   change (Bite checks Bite too).
5. **Push and open the PR.**
   ```
   git add -A        # picks up the new test file too
   git commit -m "fix(recent): say so when a repo has no commits yet"
   git push -u origin my-fix
   ```
   GitHub prints a link to open the pull request. Write `Fixes #123` in it and tick the checklist honestly.
6. **What happens next.** CI runs on Linux, Windows and macOS. If your branch is in this repo, Proof Gate, our own
   reviewer, reads it too, and a finding only blocks when the test it wrote fails on your pull request and
   passes on main. A maintainer answers within a day, says in one note what matters, and once it's green
   and the comments are handled, we squash-merge it. Your name goes in CONTRIBUTORS.md.

Stuck at any step? Say so on the issue. That's normal, and we'll help you finish.

## Set up (one minute)

```
git clone https://github.com/connabyss/bite && cd bite
pip install -e .[test]
python -m pytest -n auto
```

`-n auto` runs the tests several at a time (pytest-xdist, in `[test]`): about a minute instead of three, and
much faster on Windows. Plain `python -m pytest` runs them one at a time.

The tests need no key and no network. They should all pass before and after your change.

## What helps most

- **Bite was wrong about your repo.** It flagged a fix that holds, or stayed quiet about one that doesn't. Open
  an issue with the commit link and what Bite printed. These reports make Bite better than anything else.
- **Fixes.** Something crashes, a message is confusing, a test runner isn't guessed right, a path breaks on
  Windows. Issues labeled "good first issue" are a good place to start.
- Bite's scope is deliberately narrow: it checks "fixed" claims in commits. Please open an issue before
  building something bigger, so we can talk first.

## Your pull request

Opening a PR fills in a short template: what changed and why, and how you checked it. If the title isn't a
Conventional Commit or "How you checked it" is empty, the maintainer will ask you about it in a review. It never
blocks your PR on its own. The one real ask:

- **For a bug fix, a test that fails without your change.** That's Bite's whole point, so we hold ourselves to
  it too. Not sure your test catches it? Run `bite live` before you commit: it tells you whether any test
  notices your change.
- **For a new feature, tests for it** (a new command, option, language or message): added to `tests/` in the same
  PR. CI also fails if the tests cover less than 80% of Bite's code.
- `python -m pytest` passes, and CI is green (those checks do block the merge).
- One fix per PR, with plain words in the description: what was wrong, what you changed, how you checked.
- A short title in the [Conventional Commit](https://www.conventionalcommits.org/) style, like
  `fix(recent): refuse --jobs 0 instead of quietly using 1`. The title becomes your line in the release notes, so
  make it say what changed. The maintainer writes CHANGELOG.md; you don't need to.

Nice to have, never required: light and dark screenshots if it changes how something looks (we can take them).
If a small piece is left over, a maintainer may finish it for you and keep you as co-author.
Once it's merged, you're credited by name in [CONTRIBUTORS.md](CONTRIBUTORS.md) and in the next release's notes.

## Code style

- Python follows [PEP 8](https://peps.python.org/pep-0008/) naming and layout, with lines kept near 120
  characters. The rules we enforce are ruff's (`[tool.ruff]` in pyproject.toml): `ruff check .` must pass, and CI
  runs it. It catches unused and undefined names and syntax Python 3.10 can't read.
- Standard library only: Bite has no runtime dependencies, so don't add one.
- Use `pathlib` for paths and open text files with `encoding="utf-8"` (CI runs on Windows too).
- Messages users read are plain words, in US English (a test checks the spelling).
- How the code fits together: [docs/architecture.md](docs/architecture.md). Who decides what:
  [GOVERNANCE.md](GOVERNANCE.md). What's planned: [ROADMAP.md](ROADMAP.md).

## Where things are

| | |
|---|---|
| `recent.py` | the `bite` command: finds fix claims, the free pass, the report |
| `live.py` | `bite live` and the Claude Code plugin's hook |
| `hosts.py` | `bite live --setup`: the same hook for Codex CLI, OpenCode (a plugin) and Pi (an extension) |
| `bite_mcp.py` | `bite mcp`, the live check as an MCP tool |
| `bite.py` | the engine: settings, running tests, safe copies, the command filter for the paid step's worker |
| `repo.py` | git and settings helpers |
| `ask.py` | `bite ask`, questions about a fix in plain words |
| `open_pr.py`, `action.yml`, `bot/` | the GitHub Action and the repo's own bots (like the welcome bot) |
| `tests/` | the tests; `tests/selftest.py` is the big one and runs inside `python -m pytest` |
| `plugin/`, `plugin-live/`, `skills/` | the Claude Code plugins and the agent skill |
| `docs/` | the longer guides |

## How we review

You should never have to guess when you're done. So a review of your PR follows these rules:

1. **The first review is complete.** It names every change that blocks the merge, in one comment. Anything not in
   it doesn't block.
2. **Later rounds check only those changes**, plus anything the new code itself breaks. A new idea after the first
   review is not a new condition: the maintainer opens an issue for it or does it after the merge. The one
   exception is a real problem the first review missed, like a wrong verdict. It may still block, and the review
   says plainly that it should have come up the first time.
3. **A conflict caused by changes on `main` is ours to fix**, not yours.
4. **Optional suggestions say "optional"**, and they never hold up a merge.

## AI-assisted PRs

Welcome. Bite exists to check AI-written fixes, so it would be odd to turn them away. Please add an
`Assisted-by: <tool>` line (for example `Assisted-by: Claude Code`) to the commit message or the PR
description, and make sure you've read and run the change yourself. Bite will probably be run on your PR.

Coding agents: read [AGENTS.md](AGENTS.md#working-on-bites-own-code) too. It has the extra rules for working on
Bite's own code.

## Try Bite by hand

`bite --demo` shows Bite on a made-up project in a few seconds. To build one yourself, step by step, with a
fix no test covers and then the test that catches it (Linux, macOS and Windows PowerShell):
[docs/try-it-by-hand.md](docs/try-it-by-hand.md).
