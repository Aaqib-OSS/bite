# Check the "fixed" live

[← Back to the README](https://github.com/connabyss/bite#readme)

## Check Claude's "fixed" live, in Claude Code

Bite can also check the moment Claude says it fixed something, before you read "fixed!". Each time Claude finishes
a turn that changed code, Bite takes the change back out of a copy of your project and runs your tests. If none of
them notice, Claude is sent back once to add a test that fails without its change. If it stops again and still no
test notices, you get a warning instead, so it never goes round in circles. It's the free check: no API key.

In Claude Code, type:

```
/plugin marketplace add connabyss/bite
/plugin install bite-check@bite
/plugin install fixed-or-not@bite
```

and install Bite itself if you haven't:

```
pipx install bite-check
```

`/bite` checks the changes since your last commit whenever you like. In a trial, Claude fixed a discount and then
wrote `assert total([50, 50], 10) == 90`. That passes with or without the fix (100 - 10 and 100 × 90% are both
90), and Bite said so:

```
Bite ⚠️ the tests that came with this change (test_cart.py) don't notice it: with the change to cart.py taken out,
they still pass. The "fixed" isn't proven yet.
```

### Small breaks in the lines that changed

A test noticing the whole change going missing doesn't mean every line of it is tested. So when a test noticed,
Bite goes one step further, free and with no AI: it makes a few small breaks in just the lines the change touched
(`<` to `<=`, `and` to `or`, `True` to `False`, `+` to `-`, `0` to `1`), one at a time, and runs your tests on each.
This is mutation testing, but only on the diff, so it takes seconds, not hours. A break your tests still pass with
is a changed line no test pins down, and Claude is sent back once to tighten a test, the same as when no test
noticed:

```
Bite ⚠️ a test noticed the change to cart.py as a whole (with it taken out, a test failed). But 1 of 7 small
breaks in the lines you changed got past the tests: cart.py:2 `0` to `1`. No test pins those lines down yet.
```

The tests that noticed the whole change run first on each break, so most breaks take a second or two. The
time limit covers the test runs too: a run still going when time is up is stopped and not counted. Settings in
`.bite.ini`: `mutate_max = 8` (breaks per check), `mutate_seconds = 120` (time per check), `mutate = off` (none).
`bite live --no-mutate` skips them once. A break that can't change what the code does (the two versions are the
same for every input) can be kept out with a `no mutate` comment on its line (`# pragma: no mutate`, the spelling
mutmut uses, works too). The comment keeps every break on that line out, not just one, so put it only on a
line where none of them matter. A break that stops the code from loading (Python that won't parse, a compile error)
isn't counted. It works on Python (from its real tokens) and, more carefully, on JavaScript, TypeScript, Go, Rust,
Java, C# and Kotlin lines, with strings and comments left alone.

Without the plugin, run `bite live` yourself after a change, or `bite live --hook` from any tool that runs a
command when the AI stops (it reads Claude Code's Stop hook JSON).

## The same end-of-turn check in Codex CLI, OpenCode and Pi

One command adds it, with no API key, in the same way: when the AI finishes a turn that changed code, Bite takes
the change back out of a copy and runs your tests. If none notice, the AI is sent back once to add a test that
fails without its change; if it stops again without one, you get a warning (run `bite live` after adding a test to
check again).

| Coding AI | Command | What it adds |
|---|---|---|
| OpenAI Codex CLI | `bite live --setup codex` | a Stop hook in `~/.codex/hooks.json` (Codex's hooks take the same JSON as Claude Code's). Codex asks you to review a new hook once: trust it when Codex starts, or in `/hooks`. |
| OpenCode (1.18.29+ or 2) | `bite live --setup opencode` | a plugin, `~/.config/opencode/plugins/bite.js`. Restart OpenCode. |
| Pi 0.87.0+ | `bite live --setup pi` | an extension, `~/.pi/agent/extensions/bite.js` (it uses Pi's `agent_before_settle` event). Restart Pi. |

Add `--project` to put it in this project only (`.codex/hooks.json`, `.opencode/plugins/bite.js`,
`.pi/extensions/bite.js`), for example to commit it for your team. Codex and Pi load a project's own hooks and
extensions only once you've trusted the project. Running the command again never adds a second hook. If Bite isn't
installed, the plugin and the extension stay quiet and never get in the AI's way.

How we checked: each one ran a real turn (Codex CLI 0.177.4, OpenCode 2.5.1 and 1.19.6, Pi 1.10.0) against a fake
local model in a practice project with a change no test noticed. Each one sent the AI back with Bite's message
once, then gave the warning. Gemini CLI isn't covered yet; use `bite mcp` there.

## Check the "fixed" live, in any coding AI

`bite mcp` gives your coding AI the same free check as a tool it can call, `check_fix`, through MCP, the plug most
coding AIs share. Its description tells the AI to call it after fixing a bug and before saying "fixed". If no test
notices the change, the AI is told to add one that fails without it. No API key; it works in a copy, so Bite itself
never changes your code (your tests still run with your rights; Bite keeps its own settings in `.git/bite/`). It needs Bite 0.8.0 or newer ([Updating Bite](install.md#updating-bite)).

Add it once, in the place your coding AI keeps its MCP servers:

| Coding AI | Where | What to add |
|---|---|---|
| Claude Code | a terminal | `claude mcp add bite -- bite mcp` |
| Cursor | `.cursor/mcp.json` in the project (or `~/.cursor/mcp.json` for all) | `{"mcpServers": {"bite": {"command": "bite", "args": ["mcp"]}}}` |
| Copilot in VS Code | `.vscode/mcp.json` in the project | `{"servers": {"bite": {"type": "stdio", "command": "bite", "args": ["mcp"]}}}` |
| Windsurf | `~/.codeium/windsurf/mcp_config.json` | `{"mcpServers": {"bite": {"command": "bite", "args": ["mcp"]}}}` |
| Codex CLI | a terminal | `codex mcp add bite -- bite mcp` |
| Gemini CLI | `.gemini/settings.json` in the project (or `~/.gemini/settings.json`) | `{"mcpServers": {"bite": {"command": "bite", "args": ["mcp"]}}}` |

Any other AI that takes MCP servers: the command is `bite`, the argument is `mcp`. If yours says it can't start
`bite` (apps opened from the Dock or Start menu don't always see the folder pipx put it in), use the full path
instead: `~/.local/bin/bite` on Mac and Linux, `C:\Users\<you>\.local\bin\bite.exe` on Windows (`pipx list`
shows it). The tool checks the folder Bite was started in; the AI can pass `folder` for another one, and `since`
(for example `main`) to check a whole branch, not just what changed since the last commit.

An AI that can run commands but takes no MCP servers can run `bite live` itself: it prints the same answer and
exits with 1 when no test noticed the change or a small break got past the tests, and with 3 when it couldn't check
(no test command, or the tests already fail), which is never a pass. Put a line like "After you fix a bug, run `bite live` before you
say it's fixed" in its rules file (AGENTS.md, .cursorrules, .github/copilot-instructions.md).
