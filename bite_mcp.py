"""
Bite for any coding AI: `bite mcp` is a small MCP server with one tool, check_fix.

MCP is the plug most coding AIs share (Claude Code, Cursor, Copilot in VS Code, Windsurf, Codex, Gemini CLI).
Add `bite mcp` as a server in yours and the AI can ask Bite, right after it says "fixed", whether any test
notices its change. A second tool, ask_bite, answers a question in plain words about a fix already committed
("is last week's login fix guarded?"). It's the same free check as `bite live`: the change is taken back out of a copy of the
project and the tests are run. No API key, nothing of yours is touched.

    bite mcp     run the server (your coding AI starts it; it talks JSON on stdin and stdout)

Setup lines for each coding AI: docs/live.md, "Check the "fixed" live, in any coding AI".
Written by hand on purpose, so Bite still needs no packages: newline-delimited JSON-RPC over stdio.
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live  # noqa: E402
import repo  # noqa: E402

PROTOCOL = "2025-06-18"  # the newest MCP version this was written against; older clients get their own back

TOOL = {
    "name": "check_fix",
    "title": "Bite: does a test notice my fix?",
    "description": (
        "Call this after you change code to fix a bug, before you tell the user it's fixed. Bite takes your "
        "change back out of a copy of the project and runs the project's tests: once with the change in, once "
        "without. Free, needs no key, never changes the user's code itself (the tests run with the user's rights; Bite keeps its own settings in .git/bite/). Takes about twice as long as the tests do. "
        "When a test notices, Bite then makes up to 8 small breaks in just the lines you changed (2 minutes at "
        "most) and runs the tests on each: if some get past the tests, add or tighten a test until each break "
        "makes it fail. The answer is one of: a test noticed (done); no test noticed (add a test that fails "
        "without your change "
        "and passes with it, then call this again); couldn't check, with the reason, such as the tests already "
        "failing with your change in (not a pass: tell the user); or nothing to check (no code the tests run "
        "changed). To ask about an earlier fix in plain words, without knowing its commit, use ask_bite instead."),
    "inputSchema": {
        "type": "object",
        "properties": {
            "folder": {"type": "string",
                       "description": "Path to the project you changed: its top folder or any folder inside its git "
                                      "repository, for example \"/home/me/project\". Leave it out to use the folder "
                                      "Bite was started in."},
            "mutate": {"type": "boolean",
                       "description": "When a test notices your change, Bite also makes a few small breaks in just "
                                      "the lines you changed (like < to <=), one at a time, and reports any the tests "
                                      "still pass with. On unless you pass false; it adds a few test runs."},
            "since": {"type": "string",
                      "description": "A commit id or branch name, for example main to check a whole branch's "
                                     "changes. Bite checks everything that changed since then, committed or not. "
                                     "Leave it out to check only the changes since the last commit, including "
                                     "uncommitted ones."},
        },
    },
    "annotations": {"readOnlyHint": True, "openWorldHint": False},
}


ASK = {
    "name": "ask_bite",
    "title": "Bite: is this past fix guarded by a test?",
    "description": (
        "Ask in plain words about a fix already committed, like \"is last week's login fix guarded?\". Use "
        "check_fix instead for a change you just made. Bite finds up to 3 matching commits by their messages, "
        "the names they changed and the time named (today, yesterday, last week, the last 10 days...), takes each "
        "change back out of a copy and runs the tests twice (with and without it), so it takes up to six test "
        "runs. Free, needs no key, never changes the user's code itself (the tests run with the user's rights; Bite keeps its own settings in .git/bite/). The answer opens in a few words (Yes, No or "
        "Partly), then a short block per commit, with its id. If nothing matches, it says so: ask again with "
        "words from the commit message or a function or file name it changed. If Bite couldn't check, that "
        "isn't a pass: tell the user."),
    "inputSchema": {
        "type": "object",
        "properties": {
            "question": {"type": "string",
                         "description": "The question, in plain words. Name the fix (words from its commit "
                                        "message, or a function or file it changed) and, if you know it, when "
                                        "(\"yesterday\", \"last week\")."},
            "folder": TOOL["inputSchema"]["properties"]["folder"],
            "last": {"type": "integer", "minimum": 1,
                     "description": "How many recent commits to search, newest first (default 100). Raise it "
                                    "for an older fix."},
        },
        "required": ["question"],
    },
    "annotations": {"readOnlyHint": True, "openWorldHint": False},
}


def ask_bite(args: dict) -> tuple:
    """(text for the AI, True if it's an error the AI should know it caused)."""
    import ask
    root, err = project(args)
    if err:
        return (err, True)
    if not str(args.get("question") or "").strip():
        return ("Bite: pass question, for example \"is the login fix guarded?\".", True)
    try:
        last = max(1, int(args.get("last") or 100))
    except (TypeError, ValueError):
        last = 100
    # Free here: the coding AI asking is already an AI, so it can ask again in better words if nothing matches.
    r = ask.ask(root, str(args["question"]), last=last, free=True, log=lambda *a: None)
    text = r["text"]
    if r["status"] == "cant":
        text += " This isn't a pass: tell the user Bite couldn't check it, and why."
    return (text, False)


TOOLS = {}


def project(args: dict) -> tuple:
    """(the repository's top folder, "") for the folder the AI passed (or the one Bite started in), or (None, what
    to tell the AI) when that isn't a folder in a git repository."""
    folder = args.get("folder") or os.getcwd()
    if not isinstance(folder, str):
        return None, "Bite: folder must be a path, like \"/home/me/project\"."
    if not os.path.isdir(folder):
        return None, f"Bite: {folder} isn't a folder. Pass the project's folder as folder."
    root = repo.repo_root(folder)
    if root is None:
        return None, f"Bite: {folder} isn't inside a git repository. Pass the project's folder as folder."
    return root, ""


def check_fix(args: dict) -> tuple:
    """(text for the AI, True if it's an error the AI should know it caused)."""
    root, err = project(args)
    if err:
        return (err, True)
    since = args.get("since") or "HEAD"
    if repo.git(root, "rev-parse", "--verify", "-q", f"{since}^{{commit}}") is None:
        return (f"Bite: {since} isn't a commit or branch in {root}.", True)
    r = live.check(root, since, breaks=args.get("mutate") is not False)
    text = live.say(r)
    if r["status"] in ("unguarded", "tests_blind", "survivors"):
        text += "\n\n" + live.send_back(r) + " Then call check_fix again."
    elif r["status"] == "cant":
        text += " This isn't a pass: tell the user Bite couldn't check it, and why."
    return (text, False)


TOOLS.update({TOOL["name"]: check_fix, ASK["name"]: ask_bite})


def answer(msg: dict):
    """The reply to one JSON-RPC message, or None for a notification."""
    if not isinstance(msg, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    method, mid = msg.get("method"), msg.get("id")
    if "id" not in msg:
        return None  # notifications (initialized, cancelled) need no reply
    params = msg.get("params") or {}
    if not isinstance(params, dict):  # a list, a string or a number from a broken client: say so, stay up
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "Invalid params: expected an object"}}
    if method == "initialize":
        from recent import _installed_version
        result = {"protocolVersion": params.get("protocolVersion") or PROTOCOL,
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": "bite", "version": _installed_version()},
                  "instructions": "After you fix a bug, call check_fix before you tell the user it's fixed. "
                                  "To ask whether an earlier fix is guarded, call ask_bite."}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [TOOL, ASK]}
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        run = TOOLS.get(name) if isinstance(name, str) else None
        if run is not None and not isinstance(args, dict):
            return {"jsonrpc": "2.0", "id": mid,
                    "error": {"code": -32602, "message": "Invalid params: arguments must be an object"}}
        if run is None:
            return {"jsonrpc": "2.0", "id": mid,
                    "error": {"code": -32602, "message": f"Unknown tool: {params.get('name')}"}}
        try:
            text, err = run(args)
        except Exception as e:  # a broken check is reported to the AI, never a dead server
            text, err = f"Bite's check stopped with an error: {type(e).__name__}: {e}", True
        result = {"content": [{"type": "text", "text": text}], "isError": err}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def serve(inp, out) -> int:
    """Read one JSON message per line from inp (bytes), write each reply as one line to out (bytes)."""
    for line in inp:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line.decode("utf-8", errors="replace"))
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            try:
                reply = answer(msg)
            except Exception as e:  # one odd message must never take the server down for the rest of the session
                reply = {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                         "error": {"code": -32603, "message": f"Internal error: {type(e).__name__}"}}
        if reply is not None:
            out.write(json.dumps(reply, ensure_ascii=False).encode("utf-8") + b"\n")
            out.flush()
    return 0


def main(argv: list) -> int:
    if "-h" in argv or "--help" in argv:
        print(__doc__.strip())
        return 0
    for a in argv:
        if a.startswith("-"):
            print(f"Bite: unknown option '{a}'. Run bite mcp --help for the options.")
            return 2
    # stdout carries the JSON only. Keep a private handle on it, then point fd 1 at stderr, so nothing Bite or
    # the tests print (even from a child process) can get mixed into a reply.
    sys.stdout.flush()
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return serve(sys.stdin.buffer, out)
