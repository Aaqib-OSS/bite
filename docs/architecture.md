# How Bite is built

A map of Bite's code for people who want to change it. What each file is for is also in the table in
[CONTRIBUTING.md](../CONTRIBUTING.md#where-things-are); this page shows how the pieces work together. The
security side of the same design is in [security-design.md](security-design.md).

## The big picture

Bite is plain Python (3.10+) with no runtime dependencies. Its own steps never edit your project's code or git
history: tests run on throwaway copies. It writes its output in your project's `bite_proof/` folder, and a
JavaScript project's `node_modules/` is linked into each copy rather than copied. The tests themselves are your
project's code and run with your user's rights. Details: [security-design.md](security-design.md).

```
           you, a coding AI, or the GitHub Action
                          |
   bite / bite ask / bite live / bite mcp / python -m bite_check
                          |
                      recent.py  --- finds fix claims, runs the free check, writes the report
                     /    |    \
              repo.py  bite.py  (paid step) Claude Agent SDK worker
          git, settings  engine:            writes one test of a claim,
                         copies, test runs, inside a copy, behind
                         command filter     bite.py's permission check
                          |
                 your project's own test command
                 (optionally inside contain_command, for example Docker, no network)
```

## One run of the free check (`bite --free`)

1. **Read the settings** (`repo.py`, `bite.py`): `.bite.ini` if there is one, otherwise a guessed test command
   (pytest, npm test, cargo, go, dotnet, Maven, Gradle).
2. **Find the commits** (`recent.commits`): the last 40 that changed code and claim a fix, or all of them with
   `--any`.
3. **Copy the project** (`recent.export`): `git archive` of each commit into a fresh folder, with submodules
   and LFS files put back. Bite's own steps never change your code (your tests run with your rights); Bite's own files go in `bite_proof/` and `.git/bite/`.
4. **Take the change out** (`recent.take_out`) in the copy, only in the language the tests run, and run the tests
   (`bite.run_tests`). If they still pass, no test guards the change. Failed tests are rerun alone first when
   their names can be read safely (`recent.only_these`), which saves whole-suite runs.
5. **Rule out harmless reasons** (other OS, tidy-up, a later fix) and look for a later commit that put the old
   code back (the comeback alarm).
6. **Report** (`recent.write_free`, `write_html`, `write_comment`): `bite_proof/report.html`, `FREE_REPORT.md`,
   `--json`, and for the Action a pull request comment with every @mention broken (`recent.no_pings`).

## The paid step

For the top suspects, `recent.try_claim` starts a worker through the Claude Agent SDK on a copy of the project at
that commit. The worker writes one small test of the commit's claim. Every tool call goes through
`bite.make_permission`: reads and writes must stay inside the copy (`read_ok`, `edit_ok`), shell commands must
pass the command filter (`command_ok`), and files that can run code or steer agents are held for a person to
review (`REVIEW_ONLY_DEFAULT`). Bite then runs the test itself, twice, on that commit and on today's code, and a
second fresh worker must agree the test is fair before it is shown. It needs an Anthropic API key (never a
Claude login) and stops at `--budget`.

## The other front doors

- `live.py`: `bite live` checks the changes since the last commit; `--hook` is the Claude Code Stop hook in
  `plugin-live/`.
- `hosts.py`: `bite live --setup codex|opencode|pi` adds the same check to Codex CLI (a Stop hook), OpenCode (a
  plugin) and Pi (an extension); each one asks `bite live --hook`.
- `bite_mcp.py`: an MCP server (JSON-RPC on stdin/stdout) with `check_fix` and `ask_bite`.
- `ask.py`: `bite ask "..."` finds the commits a question means and runs the free check on them.
- `action.yml`, `open_pr.py`, `publish_badge.py`: the GitHub Action, which runs the free check on a pull request,
  comments, and can open a pull request with the tests Bite wrote or publish a score badge.
- `bot/`: the repo's own helpers (welcome, self-check, Night Clerk). They are not shipped on PyPI.

## Tests

`tests/` holds about 670 tests, all offline. Most build a small practice repo, run `recent.py` on it in a
subprocess, and check what it prints. CI runs them on Linux, macOS and Windows with Python 3.10 and 3.13, measures
statement coverage (80% or more, counting those subprocess runs), and runs the Atheris fuzzer
(`tests/fuzz_atheris.py`) against the security checks. See [CONTRIBUTING.md](../CONTRIBUTING.md).
