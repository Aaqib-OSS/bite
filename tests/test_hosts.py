"""Bite's end-of-turn check in other coding AIs: OpenAI Codex CLI (Stop hooks, the same JSON as Claude Code),
OpenCode (a plugin) and Pi (an extension). No key, no network: the hook JSON is written the way each host sends it,
and the plugin and extension run in Node against a stand-in for the host and a stand-in `bite`."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hosts  # noqa: E402
import live  # noqa: E402
from test_live import FIXED, git, make  # noqa: E402


def codex_stop(root, again=False, session="c1", transcript=None):
    """A Stop hook's input exactly as Codex sends it (codex-rs/hooks/schema/generated/stop.command.input)."""
    return live.hook({"cwd": str(root), "hook_event_name": "Stop", "last_assistant_message": "Fixed it.",
                      "model": "gpt-5.5-codex", "permission_mode": "default", "session_id": session,
                      "stop_hook_active": again, "transcript_path": transcript, "turn_id": "turn-1"})


def test_codex_stop_hook_sends_back_once_then_warns_with_a_tip_codex_can_follow(tmp_path):
    root = make(tmp_path)
    (root / "cart.py").write_text(FIXED)
    first = codex_stop(root)
    assert first.get("decision") == "block" and "cart.py" in first["reason"]
    second = codex_stop(root, again=True)
    assert "no test noticed" in second["systemMessage"]
    # Codex has no /bite command: the tip names the command it can run
    assert "Run bite live" in second["systemMessage"] and "/bite" not in second["systemMessage"]


def test_claude_code_keeps_its_slash_bite_tip(tmp_path):
    root = make(tmp_path)
    (root / "cart.py").write_text(FIXED)
    live.hook({"session_id": "s", "cwd": str(root), "stop_hook_active": False})
    warn = live.hook({"session_id": "s", "cwd": str(root), "stop_hook_active": True})
    assert "Run /bite" in warn["systemMessage"]


def test_a_change_codex_committed_during_the_turn_is_still_checked(tmp_path):
    root = make(tmp_path)
    (root / "cart.py").write_text(FIXED)
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "Fix discount",
        env={**os.environ, "GIT_COMMITTER_DATE": "2030-01-01T12:00:00Z"})
    tr = tmp_path / "rollout.jsonl"  # Codex's transcript: the turn starts at its task_started event
    tr.write_text("\n".join(json.dumps(r) for r in [
        {"timestamp": "2030-01-01T11:59:00.000Z", "type": "session_meta", "payload": {"id": "c1"}},
        {"timestamp": "2030-01-01T11:59:00.100Z", "type": "event_msg", "payload": {"type": "task_started"}},
        {"timestamp": "2030-01-01T11:59:00.200Z", "type": "response_item",
         "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "fix it"}]}},
    ]) + "\n")
    out = codex_stop(root, transcript=str(tr))
    assert out.get("decision") == "block" and "cart.py" in out["reason"]


# ---- bite live --setup ------------------------------------------------------------

def test_setup_codex_adds_one_stop_hook_and_keeps_the_others(tmp_path):
    home = tmp_path / "home"
    path = hosts.target("codex", home=home, env={})
    assert path == home / ".codex" / "hooks.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "guard"}]}]}}))
    _, said = hosts.setup("codex", home=home, env={})
    assert "Added" in said and "review" in said
    data = json.loads(path.read_text())
    assert data["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == "guard"
    assert [h["command"] for g in data["hooks"]["Stop"] for h in g["hooks"]] == ["bite live --hook"]
    _, said = hosts.setup("codex", home=home, env={})  # twice is still one hook
    assert "already" in said
    assert len(json.loads(path.read_text())["hooks"]["Stop"]) == 1


def test_setup_codex_never_overwrites_a_hooks_file_it_cant_read(tmp_path):
    home = tmp_path / "home"
    path = hosts.target("codex", home=home, env={})
    path.parent.mkdir(parents=True)
    path.write_text("{ not json")
    with pytest.raises(ValueError):
        hosts.setup("codex", home=home, env={})
    assert path.read_text() == "{ not json"


def test_setup_follows_each_hosts_own_folder_settings(tmp_path):
    env = {"CODEX_HOME": str(tmp_path / "cx"), "XDG_CONFIG_HOME": str(tmp_path / "xdg"),
           "PI_CODING_AGENT_DIR": str(tmp_path / "piagent")}
    assert hosts.target("codex", env=env) == tmp_path / "cx" / "hooks.json"
    assert hosts.target("opencode", env=env) == tmp_path / "xdg" / "opencode" / "plugins" / "bite.js"
    assert hosts.target("pi", env=env) == tmp_path / "piagent" / "extensions" / "bite.js"
    home = tmp_path / "h"
    assert hosts.target("opencode", home=home, env={}) == home / ".config" / "opencode" / "plugins" / "bite.js"
    assert hosts.target("pi", home=home, env={}) == home / ".pi" / "agent" / "extensions" / "bite.js"
    proj = tmp_path / "p"
    assert hosts.target("codex", proj) == proj / ".codex" / "hooks.json"
    assert hosts.target("opencode", proj) == proj / ".opencode" / "plugins" / "bite.js"
    assert hosts.target("pi", proj) == proj / ".pi" / "extensions" / "bite.js"


def test_setup_writes_the_plugin_and_the_extension(tmp_path):
    for host, text in (("opencode", hosts.OPENCODE_PLUGIN), ("pi", hosts.PI_EXTENSION)):
        path, said = hosts.setup(host, project=tmp_path)
        assert path.read_text(encoding="utf-8") == text and "Restart" in said
        assert "already up to date" in hosts.setup(host, project=tmp_path)[1]


def test_setup_project_runs_from_the_command_line(tmp_path, monkeypatch, capsys):
    root = make(tmp_path)
    monkeypatch.chdir(root)
    assert live.main(["--setup", "pi", "--project"]) == 0
    assert (root / ".pi" / "extensions" / "bite.js").exists() and "Wrote" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["--setup"], ["--setup", "cursor"]])
def test_setup_without_a_known_host_is_a_usage_error(argv, capsys):
    assert live.main(argv) == 2
    assert "codex, opencode or pi" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["--project"], ["--setup", "pi", "extra"], ["--setup", "pi", "--hook"]])
def test_setup_options_that_dont_fit_are_usage_errors(argv, tmp_path, monkeypatch, capsys):
    # from Proof Gate on PR 501: never quietly do something else than what was typed
    root = make(tmp_path)
    monkeypatch.chdir(root)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi"))
    assert live.main(argv) == 2
    assert not (tmp_path / "pi").exists()


# ---- the plugin and the extension, run in Node --------------------------------------

NODE = shutil.which("node")
node_only = pytest.mark.skipif(NODE is None or sys.platform == "win32",
                               reason="needs Node.js and a POSIX stand-in for `bite`")


def stand_in(tmp_path, answer):
    """A folder with a fake `bite` that saves what it was given and prints `answer`, like `bite live --hook`."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "bite"
    fake.write_text(f"#!/bin/sh\n/bin/cat > '{tmp_path}/got.json'\nprintf '%s' '{json.dumps(answer)}'\n")
    fake.chmod(0o755)
    return bin_dir


def run_node(tmp_path, source, script, bin_dir):
    (tmp_path / "plugin.mjs").write_text(source, encoding="utf-8")
    (tmp_path / "drive.mjs").write_text(script, encoding="utf-8")
    r = subprocess.run([NODE, str(tmp_path / "drive.mjs")], cwd=tmp_path, capture_output=True, text=True,
                       timeout=60, env={"PATH": str(bin_dir), "HOME": str(tmp_path)})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


OPENCODE_2 = """
import plugin from "./plugin.mjs"
const calls = []
async function* events() { yield { type: "session.execution.succeeded", data: { sessionID: "ses_1" } } }
const ctx = {
  location: { directory: process.cwd() },
  event: { subscribe: (opts) => { calls.push(["subscribe", opts.types]); return events() } },
  session: {
    prompt: async (input) => calls.push(["prompt", input]),
    synthetic: async (input) => calls.push(["synthetic", input]),
  },
}
plugin.setup(ctx)
await new Promise((r) => setTimeout(r, 1500))
console.log(JSON.stringify({ id: plugin.id, calls }))
"""

OPENCODE_1 = """
import plugin from "./plugin.mjs"
const calls = []
const client = {
  session: { prompt: async (input) => calls.push(["prompt", input]) },
  tui: { showToast: async (input) => calls.push(["toast", input]) },
}
const hooks = await plugin.server({ client, directory: process.cwd() })
await hooks.event({ event: { type: "session.updated", properties: { sessionID: "ses_9" } } })
await hooks.event({ event: { type: "session.idle", properties: { sessionID: "ses_1" } } })
await new Promise((r) => setTimeout(r, 1500))
console.log(JSON.stringify({ calls }))
"""

PI = """
import extension from "./plugin.mjs"
const handlers = {}
extension({ on: (name, fn) => { handlers[name] = fn } })
const notes = []
const ctx = { cwd: process.cwd(), signal: undefined, sessionManager: { getSessionId: () => "pi-1" },
              ui: { notify: (text, kind) => notes.push([text, kind]) } }
const out = await handlers.agent_before_settle({ entries: [{ type: "custom", id: "x" }] }, ctx)
console.log(JSON.stringify({ names: Object.keys(handlers), out: out ?? null, notes }))
"""

BLOCK = {"decision": "block", "reason": "No test noticed your change to cart.py."}
WARN = {"systemMessage": "Bite: no test noticed the change to cart.py."}


@node_only
def test_opencode_2_plugin_sends_the_ai_back_when_a_turn_ends(tmp_path):
    out = run_node(tmp_path, hosts.OPENCODE_PLUGIN, OPENCODE_2, stand_in(tmp_path, BLOCK))
    assert out["id"] == "bite"
    assert out["calls"][0] == ["subscribe", ["session.execution.succeeded"]]
    assert out["calls"][1] == ["prompt", {"sessionID": "ses_1", "text": "Bite: " + BLOCK["reason"]}]
    got = json.loads((tmp_path / "got.json").read_text())
    assert got == {"hook_event_name": "Stop", "cwd": str(tmp_path), "session_id": "ses_1", "host": "opencode"}


@node_only
def test_opencode_2_plugin_leaves_a_warning_as_a_note_that_starts_no_turn(tmp_path):
    out = run_node(tmp_path, hosts.OPENCODE_PLUGIN, OPENCODE_2, stand_in(tmp_path, WARN))
    assert out["calls"][1] == ["synthetic", {"sessionID": "ses_1", "text": WARN["systemMessage"], "resume": False}]


@node_only
def test_opencode_1_plugin_checks_only_when_a_session_goes_idle(tmp_path):
    out = run_node(tmp_path, hosts.OPENCODE_PLUGIN, OPENCODE_1, stand_in(tmp_path, BLOCK))
    assert out["calls"] == [["prompt", {"path": {"id": "ses_1"},
                                        "body": {"parts": [{"type": "text", "text": "Bite: " + BLOCK["reason"]}]}}]]


OPENCODE_1_NESTED = """
import plugin from "./plugin.mjs"
const calls = []
let hooks
const client = {
  session: { prompt: async (input) => {  // OpenCode 1 answers only after the whole next turn, idle event included
    calls.push(["prompt", input.path.id])
    await hooks.event({ event: { type: "session.idle", properties: { sessionID: input.path.id } } })
    await new Promise((r) => setTimeout(r, 1500))
  } },
  tui: { showToast: async (input) => calls.push(["toast", input.body.message]) },
}
hooks = await plugin.server({ client, directory: process.cwd() })
await hooks.event({ event: { type: "session.idle", properties: { sessionID: "ses_1" } } })
await new Promise((r) => setTimeout(r, 4000))
console.log(JSON.stringify({ calls }))
"""


@node_only
def test_opencode_1_checks_the_turn_it_sent_back_while_its_prompt_still_waits(tmp_path):
    bin_dir = stand_in(tmp_path, BLOCK)
    # the stand-in answers "send back" the first time and "warn" after, like bite live --hook does
    (bin_dir / "bite").write_text(
        f"#!/bin/sh\n/bin/cat > /dev/null\nif [ -e '{tmp_path}/once' ]; then printf '%s' '{json.dumps(WARN)}'; "
        f"else : > '{tmp_path}/once'; printf '%s' '{json.dumps(BLOCK)}'; fi\n")
    out = run_node(tmp_path, hosts.OPENCODE_PLUGIN, OPENCODE_1_NESTED, bin_dir)
    assert out["calls"] == [["prompt", "ses_1"], ["toast", WARN["systemMessage"]]]


@node_only
def test_pi_extension_asks_pi_to_continue_once_with_bites_reason(tmp_path):
    out = run_node(tmp_path, hosts.PI_EXTENSION, PI, stand_in(tmp_path, BLOCK))
    assert out["names"] == ["agent_before_settle"]
    assert out["out"]["continue"] is True
    assert out["out"]["entries"][0] == {"type": "custom", "id": "x"}  # earlier proposals are kept
    assert out["out"]["entries"][1] == {"type": "custom_message", "customType": "bite",
                                        "content": "Bite: " + BLOCK["reason"], "display": True}
    assert json.loads((tmp_path / "got.json").read_text())["session_id"] == "pi-1"


@node_only
def test_pi_extension_shows_a_warning_and_lets_pi_settle(tmp_path):
    out = run_node(tmp_path, hosts.PI_EXTENSION, PI, stand_in(tmp_path, WARN))
    assert out["out"] is None and out["notes"] == [[WARN["systemMessage"], "warning"]]


@node_only
def test_plugin_and_extension_stay_quiet_when_bite_isnt_installed(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    out = run_node(tmp_path, hosts.PI_EXTENSION, PI, empty)
    assert out["out"] is None and out["notes"] == []
    out = run_node(tmp_path, hosts.OPENCODE_PLUGIN, OPENCODE_2, empty)
    assert len(out["calls"]) == 1  # subscribed, then nothing: no prompt, no note


DRIVE_FAILING_PROMPT = OPENCODE_2.replace(
    "prompt: async (input) => calls.push([\"prompt\", input]),",
    "prompt: async (input) => { calls.push([\"prompt\", input]); throw new Error(\"session gone\") },")


@node_only
def test_opencode_plugin_survives_a_prompt_that_fails(tmp_path):
    # from Proof Gate on PR 501: a rejected session.prompt must never crash OpenCode
    assert DRIVE_FAILING_PROMPT != OPENCODE_2
    out = run_node(tmp_path, hosts.OPENCODE_PLUGIN, DRIVE_FAILING_PROMPT, stand_in(tmp_path, BLOCK))
    assert out["calls"][1][0] == "prompt"


@node_only
@pytest.mark.parametrize("source, script", [(hosts.OPENCODE_PLUGIN, OPENCODE_2), (hosts.PI_EXTENSION, PI)],
                         ids=["opencode", "pi"])
@pytest.mark.parametrize("broken", ["exit 1", "printf 'old bite warning'"], ids=["fails", "prints-words"])
def test_a_broken_bite_on_path_falls_back_to_python(tmp_path, source, script, broken):
    # from Proof Gate on PR 501: bite live --hook always exits 0 and prints JSON, so anything else is an old or
    # broken bite, and the next way to start Bite gets its turn
    bin_dir = stand_in(tmp_path, BLOCK)
    (bin_dir / "python3").write_text((bin_dir / "bite").read_text())
    (bin_dir / "python3").chmod(0o755)
    (bin_dir / "bite").write_text(f"#!/bin/sh\n/bin/cat > /dev/null\n{broken}\n")
    out = run_node(tmp_path, source, script, bin_dir)
    if "calls" in out:
        assert out["calls"][1] == ["prompt", {"sessionID": "ses_1", "text": "Bite: " + BLOCK["reason"]}]
    else:
        assert out["out"]["continue"] is True


@node_only
@pytest.mark.parametrize("source", [hosts.OPENCODE_PLUGIN, hosts.PI_EXTENSION], ids=["opencode", "pi"])
def test_the_plugin_exports_only_its_default(tmp_path, source):
    # a host that calls every export as a plugin (OpenCode 1 can) must find nothing else to call
    script = 'import * as m from "./plugin.mjs"\nconsole.log(JSON.stringify(Object.keys(m)))\n'
    assert run_node(tmp_path, source, script, tmp_path) == ["default"]
