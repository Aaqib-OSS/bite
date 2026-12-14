"""
Bite's end-of-turn check for coding AIs other than Claude Code: OpenAI Codex CLI, OpenCode and Pi.

    bite live --setup codex       add Bite to Codex's Stop hooks (~/.codex/hooks.json)
    bite live --setup opencode    add Bite's plugin to OpenCode (~/.config/opencode/plugins/bite.js)
    bite live --setup pi          add Bite's extension to Pi (~/.pi/agent/extensions/bite.js)
    ... --project                 for this project only (.codex/, .opencode/plugins/, .pi/extensions/)

Every host ends up asking the same `bite live --hook` as Claude Code's Stop hook: when the AI finishes a turn
that changed code, Bite takes the change back out of a copy of the project and runs the tests. If none notice,
the AI is sent back once to add a test that fails without its change; the next time, the person gets a warning.

- Codex CLI has Stop hooks in the same JSON shape as Claude Code, so it runs `bite live --hook` directly. Codex
  asks you to review a new hook once before it runs it.
- OpenCode runs plugins: OPENCODE_PLUGIN below, one file for OpenCode 2 and for OpenCode 1.18.29 and newer.
- Pi runs extensions: PI_EXTENSION below, for Pi 0.87.0 and newer (it needs the agent_before_settle event).
"""

import json
import os
from pathlib import Path

HOSTS = ("codex", "opencode", "pi")
HOOK_COMMAND = "bite live --hook"

OPENCODE_PLUGIN = r"""// Bite's end-of-turn check for OpenCode: when the AI finishes a turn, `bite live --hook` takes the turn's change back
// out of a copy of the project and runs the tests. If no test notices, the AI is sent back once to add one.
// Works in OpenCode 2 (setup) and OpenCode 1.18.29+ (server). If Bite isn't installed it stays quiet.
// Install: `bite live --setup opencode`, or copy this file to ~/.config/opencode/plugins/ (or .opencode/plugins/).
import { spawn } from "node:child_process"

const TRIES = [
  ["bite", ["live", "--hook"]],
  ["python3", ["-m", "bite_check", "live", "--hook"]],
  ["python", ["-m", "bite_check", "live", "--hook"]],
]

function run(cmd, args, input, cwd) {
  return new Promise((resolve) => {
    let out = ""
    let child
    try {
      child = spawn(cmd, args, { cwd, stdio: ["pipe", "pipe", "ignore"], windowsHide: true })
    } catch {
      return resolve({ missing: true })
    }
    child.on("error", () => resolve({ missing: true }))
    child.stdout.on("data", (d) => (out += d))
    child.on("close", (code) => resolve({ code, out }))
    child.stdin.end(input)
  })
}

// Bite's answer for a turn that just ended in `directory`: {} (quiet), {decision, reason} or {systemMessage}.
async function check(directory, sessionID) {
  const input = JSON.stringify({ hook_event_name: "Stop", cwd: directory, session_id: sessionID, host: "opencode" })
  for (const [cmd, args] of TRIES) {
    const r = await run(cmd, args, input, directory)
    if (r.missing) continue
    if (r.code !== 0) continue // bite live --hook always exits 0: an old or broken bite, or no bite_check in Python
    try {
      return JSON.parse(r.out.trim() || "{}")
    } catch {
      continue // not Bite's answer (an old or stand-in bite printing words): try the next way to start Bite
    }
  }
  return {}
}

const busy = new Set()

// One idle session: check it, then send the AI back or leave a note for the person.
async function onIdle(sessionID, directory, sendBack, note) {
  if (busy.has(sessionID)) return
  busy.add(sessionID)
  let answer
  try {
    answer = await check(directory, sessionID)
  } finally {
    busy.delete(sessionID) // before sending: OpenCode 1's prompt waits for the whole next turn
  }
  try {
    if (answer.decision === "block" && answer.reason) await sendBack("Bite: " + answer.reason)
    else if (answer.systemMessage) await note(answer.systemMessage)
  } catch {
    // the session went away, or OpenCode refused the message: never let that take OpenCode down
  }
}

export default {
  id: "bite",
  // OpenCode 2
  setup(ctx) {
    const controller = new AbortController()
    void (async () => {
      // a turn that finished on its own (not failed or stopped by the person)
      const types = ["session.execution.succeeded"]
      for await (const event of ctx.event.subscribe({ types, signal: controller.signal })) {
        const sessionID = event.data?.sessionID
        if (!sessionID) continue
        void onIdle(
          sessionID,
          ctx.location.directory,
          (text) => ctx.session.prompt({ sessionID, text }),
          (text) => ctx.session.synthetic({ sessionID, text, resume: false }),
        )
      }
    })().catch(() => {})
    return () => controller.abort()
  },
  // OpenCode 1
  async server({ client, directory }) {
    return {
      event: async ({ event }) => {
        if (event.type !== "session.idle") return
        const id = event.properties?.sessionID
        void onIdle(
          id,
          directory,
          (text) => client.session.prompt({ path: { id }, body: { parts: [{ type: "text", text }] } }),
          (message) => client.tui.showToast({ body: { message, variant: "warning" } }).catch(() => {}),
        )
      },
    }
  },
}
"""

PI_EXTENSION = r"""// Bite's end-of-turn check for Pi: before Pi settles after a run, `bite live --hook` takes the run's change back out
// of a copy of the project and runs the tests. If no test notices, Pi is asked to continue once and add one.
// Needs Pi 0.87.0+ (the agent_before_settle event). If Bite isn't installed it stays quiet.
// Install: `bite live --setup pi`, or copy this file to ~/.pi/agent/extensions/ (or .pi/extensions/ in a project).
import { spawn } from "node:child_process"

const TRIES = [
  ["bite", ["live", "--hook"]],
  ["python3", ["-m", "bite_check", "live", "--hook"]],
  ["python", ["-m", "bite_check", "live", "--hook"]],
]

function run(cmd, args, input, cwd, signal) {
  return new Promise((resolve) => {
    let out = ""
    let child
    try {
      child = spawn(cmd, args, { cwd, signal, stdio: ["pipe", "pipe", "ignore"], windowsHide: true })
    } catch {
      return resolve({ missing: true })
    }
    child.on("error", () => resolve({ missing: true }))
    child.stdout.on("data", (d) => (out += d))
    child.on("close", (code) => resolve({ code, out }))
    child.stdin.end(input)
  })
}

// Bite's answer for a run that just ended in `cwd`: {} (quiet), {decision, reason} or {systemMessage}.
async function check(cwd, sessionID, signal) {
  const input = JSON.stringify({ hook_event_name: "Stop", cwd, session_id: sessionID, host: "pi" })
  for (const [cmd, args] of TRIES) {
    const r = await run(cmd, args, input, cwd, signal)
    if (r.missing) continue
    if (r.code !== 0) continue // bite live --hook always exits 0: an old or broken bite, or no bite_check in Python
    try {
      return JSON.parse(r.out.trim() || "{}")
    } catch {
      continue // not Bite's answer (an old or stand-in bite printing words): try the next way to start Bite
    }
  }
  return {}
}

export default function (pi) {
  pi.on("agent_before_settle", async (event, ctx) => {
    const answer = await check(ctx.cwd, ctx.sessionManager.getSessionId(), ctx.signal)
    if (answer.decision === "block" && answer.reason) {
      const note = { type: "custom_message", customType: "bite", content: "Bite: " + answer.reason, display: true }
      return { entries: [...(event.entries ?? []), note], continue: true }
    }
    if (answer.systemMessage) ctx.ui.notify(answer.systemMessage, "warning")
  })
}
"""


def target(host: str, project: Path | None = None, home: Path | None = None, env=None) -> Path:
    """The file `bite live --setup <host>` writes: in the project with --project, else in the host's own folder."""
    env = os.environ if env is None else env
    home = Path.home() if home is None else home
    if host == "codex":
        if project is not None:
            return project / ".codex" / "hooks.json"
        return Path(env["CODEX_HOME"]) / "hooks.json" if env.get("CODEX_HOME") else home / ".codex" / "hooks.json"
    if host == "opencode":
        if project is not None:
            return project / ".opencode" / "plugins" / "bite.js"
        config = Path(env["XDG_CONFIG_HOME"]) if env.get("XDG_CONFIG_HOME") else home / ".config"
        return config / "opencode" / "plugins" / "bite.js"
    if host == "pi":
        if project is not None:
            return project / ".pi" / "extensions" / "bite.js"
        agent = Path(env["PI_CODING_AGENT_DIR"]) if env.get("PI_CODING_AGENT_DIR") else home / ".pi" / "agent"
        return agent / "extensions" / "bite.js"
    raise ValueError(host)


def codex_hooks(text: str) -> tuple[str, bool]:
    """Codex's hooks.json with Bite's Stop hook added: (new text, changed). Other hooks are kept as they are.
    Raises ValueError when the file isn't a JSON object, so a file we can't read is never overwritten."""
    data = json.loads(text) if text.strip() else {}
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise ValueError("it isn't a JSON object with a \"hooks\" object in it")
    stop = data.setdefault("hooks", {}).setdefault("Stop", [])
    if not isinstance(stop, list):
        raise ValueError("its \"Stop\" entry isn't a list")
    for group in stop:
        for h in (group.get("hooks") or []) if isinstance(group, dict) else []:
            if isinstance(h, dict) and "bite live --hook" in str(h.get("command", "")):
                return text, False
    stop.append({"hooks": [{"type": "command", "command": HOOK_COMMAND, "timeout": 600,
                            "statusMessage": "Bite: checking the change"}]})
    return json.dumps(data, indent=2) + "\n", True


def setup(host: str, project: Path | None = None, home: Path | None = None, env=None) -> tuple[Path, str]:
    """Write Bite's hook for one host. Returns (the file, what happened, in a line for the person)."""
    path = target(host, project, home, env)
    if host == "codex":
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        try:
            new, changed = codex_hooks(old)
        except ValueError as e:
            raise ValueError(f"Bite didn't change {path}: {e}. Add Bite's Stop hook by hand (docs/live.md).")
        if not changed:
            return path, f"Bite's Stop hook is already in {path}."
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(new, encoding="utf-8")
        return path, (f"Added Bite's Stop hook to {path}. Codex asks you to review a new hook once: "
                      "start Codex and trust it (or open /hooks).")
    text = OPENCODE_PLUGIN if host == "opencode" else PI_EXTENSION
    path.parent.mkdir(parents=True, exist_ok=True)
    same = path.exists() and path.read_text(encoding="utf-8") == text
    path.write_text(text, encoding="utf-8")
    name = "OpenCode" if host == "opencode" else "Pi"
    if same:
        return path, f"Bite's {name} {'plugin' if host == 'opencode' else 'extension'} is already up to date in {path}."
    return path, f"Wrote Bite's {name} {'plugin' if host == 'opencode' else 'extension'} to {path}. Restart {name} to load it."
