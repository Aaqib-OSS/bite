"""
Bite live: checks a coding AI's "fixed" the moment it says it, before the person sees it.

    bite live             check the changes made since the last commit now (Claude Code's /bite runs this)
    bite live --since REF check the changes since REF (a commit or branch) instead
    bite live --hook      Claude Code's Stop hook: reads the hook's JSON on stdin, answers in JSON on stdout
    bite live --no-mutate skip the small breaks in the changed lines (mutate = off in .bite.ini does it always)
    bite live --setup codex|opencode|pi [--project]
                          add the same end-of-turn check to OpenAI Codex CLI, OpenCode or Pi (see hosts.py)

Exit codes: 0 a test noticed (or nothing to check), 1 no test noticed, 2 a usage error, 3 Bite couldn't check
(no test command, the tests already fail, pytest missing...), so a hook or script never reads "couldn't" as a pass.

The check is Bite's free one: the change is taken back out of a copy of the project and the tests are run. If
they still pass, no test shows the change does anything. It runs in a copy, so nothing of yours is touched, and
it needs no API key: when no test noticed, the coding AI already at work writes the missing test.

When a test noticed, Bite then makes a few small breaks in just the lines that changed (`<` to `<=`, `and` to
`or`, `+` to `-`), one at a time, and runs the tests on each. A break they still pass with is a changed line no
test pins down, and that counts like no test noticing. See mutate.py; at most 8 breaks or 120 seconds a check.

As a Stop hook it checks each time the AI finishes a turn that changed code (the same changes aren't checked
twice). When no test noticed, it sends the AI back once to add a test that fails without its change. If the
AI stops again and still no test notices, the person gets a warning instead, so it can never go round in circles.
"""

import contextlib
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bite  # noqa: E402
import mutate  # noqa: E402
import recent  # noqa: E402
import repo  # noqa: E402


CANT = 3  # the exit code for "Bite couldn't check this change" (from CodeRabbit on bite PR 430)


def changed(root: Path, base: str) -> list:
    """Files that differ from base in the working tree: committed since, staged, unstaged or new (not ignored)."""
    names = (repo.git(root, "diff", "--name-only", "--no-renames", base) or "").split("\n")
    names += (repo.git(root, "ls-files", "--others", "--exclude-standard") or "").split("\n")
    # A symbolic link holds a path, not code: copying it would write through the link in the copy. A submodule
    # (another repository inside this one) shows up as a folder.
    return list(dict.fromkeys(n for n in names if n and not (root / n).is_symlink() and not (root / n).is_dir()))


def policy(root: Path, cfg=None) -> str:
    """What the check does, as far as the answer goes: a new Bite version's check, or other mutate settings, give
    a new answer for the same changes. Pass the settings a check runs with, so its answer is saved under the
    command it really ran (a second read could guess another runner, if pytest got installed in between)."""
    if cfg is None:
        try:
            cfg = repo.load_cfg(root)
        except (repo.ConfigError, SystemExit, OSError):
            return CHECK_VERSION
    # the test command too: the guessed runner can change (pytest installed later), and so can the answer
    return f"{CHECK_VERSION}:{cfg.mutate}:{cfg.mutate_max}:{cfg.mutate_seconds}:{bite.tests_cmd(cfg)}"


CHECK_VERSION = "3"  # 2: small breaks in the changed lines (mutate.py); 3: no tests found with the change out is "cant"


def fingerprint(root: Path, base: str, names: list, how: str = "") -> str:
    """Same changes, same answer: a hash of what each changed file holds now (and how: see policy), so a turn that
    changed nothing new isn't checked again."""
    h = hashlib.sha256(base.encode() + b"\0" + how.encode())
    for n in sorted(names):
        p = root / n
        h.update(n.encode() + b"\0" + (p.read_bytes() if p.is_file() else b"<gone>") + b"\0")
    return h.hexdigest()[:16]


def snapshot(root: Path, cfg) -> Path:
    """A copy of the project as it is right now: HEAD, plus every uncommitted change and new file on top."""
    folder = recent.export(root, "HEAD", cfg)
    for n in changed(root, "HEAD"):
        src, dst = root / n, folder / n
        if src.is_file():
            bite.safe_write(folder, dst, src.read_bytes())
        elif dst.is_file():
            dst.unlink()
    return folder


def turn_base(root: Path, started: float) -> str:
    """The commit the turn started from. A turn that committed its own change is checked against the commit
    before its first one, so committing doesn't hide the change."""
    base = "HEAD"
    for line in (repo.git(root, "log", "-n50", "--format=%H %ct") or "").splitlines():
        sha, ct = line.split()
        if started and int(ct) >= started:
            base = f"{sha}^"
        else:
            break
    if repo.git(root, "rev-parse", "--verify", "-q", f"{base}^{{commit}}") is None:
        return "HEAD"  # the turn made the repo's very first commit: nothing to compare with
    return base


def check(root: Path, base: str = "HEAD", breaks: bool = True, log=None) -> dict:
    """Take the change since base out of a copy and run the tests. status is one of: nothing (no code the tests
    run changed), cant (the tests can't say: see why), guarded, unguarded, tests_blind (the tests that came with
    the change still pass without it), or survivors (a test noticed the change, but some small breaks in its lines
    got past the tests: see mutate.py). breaks=False, or mutate = off in .bite.ini, skips the small breaks."""
    if repo.git(root, "rev-parse", "--verify", "-q", "HEAD") is None:
        return {"status": "cant", "why": "this repository has no commit yet, so there's nothing to compare with"}
    try:
        cfg = repo.load_cfg(root)
    except repo.ConfigError as e:
        return {"status": "cant", "why": str(e)}
    covers = recent.extras(root, cfg)
    if not cfg.test_cmd:
        return {"status": "cant", "why": "Bite found no test command; set test_command in .bite.ini"}
    names = changed(root, base)
    key = fingerprint(root, base, names, policy(root, cfg)) + ("" if breaks else "-")
    # The commit base names right now: the take-out and the small breaks both use it, even if a branch moves.
    base = (repo.git(root, "rev-parse", "--verify", "-q", f"{base}^{{commit}}") or base).strip() or base
    tests = [n for n in names if bite.is_test_file(n, cfg)]
    runs = repo.runs_language(cfg.test_cmd)[1]
    code = [n for n in names if n not in tests and Path(n).suffix.lower() in repo.CODE_SUFFIXES
            and not repo.is_setup(n, cfg) and (not runs or Path(n).suffix.lower() in runs)]
    if covers:
        import fnmatch
        code = [n for n in code if any(fnmatch.fnmatch(n, g) for g in covers)]
    r = {"code": code, "tests": tests, "key": key, "cmd": bite.tests_cmd(cfg)}
    if not code:
        return {**r, "status": "nothing"}
    missing = recent.preflight(cfg)
    if missing:
        return {**r, "status": "cant", "why": missing}
    folder = snapshot(root, cfg)
    fcfg = recent.at(cfg, folder)
    if cfg.free_cmd:  # the faster subset, as in the free pass
        fcfg.test_cmd, fcfg.box_test_cmd = cfg.free_cmd, ""
        r["cmd"] = cfg.free_cmd
    # the code as the tests get it, before any test runs in the copy, for the small breaks (only when they'll run)
    tested = mutate.snapshot(folder, code) if breaks and cfg.mutate and cfg.mutate_max > 0 else {}
    try:
        now = bite.run_tests(fcfg, folder)
        if not now["ok"] and now["out"].startswith("not run:"):
            return {**r, "status": "cant", "why": f"the tests couldn't start ({now['why']})", "retry": True}
        if not now["ok"]:
            return {**r, "status": "cant", "why": f"the tests fail with the change in ({now['why']})"}
        if recent.ran_nothing(bite.tests_cmd(fcfg), now["out"]):
            return {**r, "status": "cant", "why": "no tests ran"}
        bite.cap_hang(fcfg, now)
        recent.take_out(root, {"code": code, "before": base}, folder)
        out = bite.run_tests(fcfg, folder)
        if not out["ok"] and out["out"].startswith("not run:"):  # nothing ran with the change out: no answer yet
            return {**r, "status": "cant", "why": f"the tests couldn't start ({out['why']})", "retry": True}
        if recent.ran_none(bite.tests_cmd(fcfg), out):
            # with the change out the tests weren't found at all: that's no answer, not a test that failed
            # (a setUpClass that fails also says "Ran 0 tests", but with FAILED (errors=1): that one noticed;
            # a run that passes with every test skipped stays "no test noticed", as before)
            return {**r, "status": "cant", "why": "with the change taken out, no tests ran"}
        if out["ok"]:
            test_code = [n for n in tests if Path(n).suffix.lower() in repo.CODE_SUFFIXES]
            return {**r, "status": "tests_blind" if test_code else "unguarded", "test_code": test_code}
        caught = recent.caught_by(out["out"])
        r = {**r, "status": "guarded", "caught": caught, "hang": "" if caught else recent.hang_note(out, now)}
        if breaks and cfg.mutate and cfg.mutate_max > 0:
            if log:
                log("Bite: a test noticed. Now making small breaks in the lines you changed, one at a time...")
            m = mutate.run(root, base, code, folder, fcfg, out["out"], cfg.mutate_max, cfg.mutate_seconds,
                           log=log or (lambda s: None), sources=tested)
            r["mutants"] = m
            if m["survived"]:
                r["status"] = "survivors"
        return r
    finally:
        shutil.rmtree(folder.parent, ignore_errors=True)


def files(names: list, n: int = 3) -> str:
    shown = ", ".join(names[:n])
    return shown + (f" and {len(names) - n} more" if len(names) > n else "")


def say(r: dict) -> str:
    """One plain line for the person."""
    s = r["status"]
    if s == "nothing":
        return "Bite: no code your tests run has changed, so there's nothing to check."
    if s == "cant":
        return f"Bite couldn't check this change: {r['why']}."
    more = mutate.summary(r.get("mutants"))
    more = " " + more if more else ""
    if s == "survivors":
        return (f"Bite ⚠️ a test noticed the change to {files(r['code'])} as a whole (with it taken out, a test "
                f"failed).{more}")
    if s == "guarded" and r.get("hang"):
        return (f"Bite ✅ the tests noticed: with the change to {files(r['code'])} taken out, they hang "
                f"({r['hang']}).{more}")
    if s == "guarded":
        who = f" ({r['caught']})" if r.get("caught") else ""
        return (f"Bite ✅ a test noticed, good news: with the change to {files(r['code'])} taken out, a test "
                f"failed{who}. That failure is the good result: if this change ever breaks, that test will warn you."
                f"{more}")
    if s == "tests_blind":
        return (f"Bite ⚠️ the tests that came with this change ({files(r['test_code'])}) don't notice it: with the "
                f"change to {files(r['code'])} taken out, they still pass. The \"fixed\" isn't proven yet.")
    return (f"Bite ⚠️ no test noticed the change to {files(r['code'])}: with it taken out, the tests still pass. "
            "The \"fixed\" isn't proven yet.")


def send_back(r: dict) -> str:
    """What the coding AI is told when it's sent back to add the test."""
    if r["status"] == "survivors":
        got = "; ".join(mutate.one(x) for x in r["mutants"]["survived"][:5])
        n = len(r["mutants"]["survived"])
        got += f"; and {n - 5} more" if n > 5 else ""
        return (f"Bite checked your fix before the user sees it. A test noticed your change to {files(r['code'], 5)} as a "
                "whole, but then Bite made small breaks in the lines you changed, one at a time, and the tests "
                f"({r['cmd']}) still passed with each of these: {got}. Before you say it's fixed, add or tighten a "
                "test so that each of these breaks makes it fail, and check it does. If a break can't change what the "
                "code does for any input (the two versions are the same), tell the user that instead, or mark the "
                "line with a `no mutate` comment.")
    if r["status"] == "tests_blind":
        what = (f"including the tests you added or changed ({files(r['test_code'], 5)}). Those tests pass without your "
                "change, so they don't test it")
    else:
        what = "so no test shows your fix does anything"
    return (f"Bite checked your fix before the user sees it. It took your change to {files(r['code'], 5)} back out of a "
            f"copy of the project and ran the tests ({r['cmd']}): they all still passed, {what}. Before you say it's "
            "fixed, add a test that fails without your change and passes with it, and run it both ways to be sure. "
            "If this change isn't meant to change what the code does (a rename or a tidy-up), tell the user that "
            "instead of adding a test.")


# ---- the Stop hook --------------------------------------------------------------

def turn_start(data: dict) -> float:
    """When the person sent the message this turn answers (0 when the transcript can't say)."""
    started = 0.0
    path = data.get("transcript_path")
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines() if path else []
    except OSError:
        lines = []
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue  # a line that's JSON but not a record ("x", 3, [...]) says nothing about who wrote
        payload = rec.get("payload")
        if rec.get("type") == "event_msg" and isinstance(payload, dict) and payload.get("type") == "task_started":
            started = stamp(rec.get("timestamp"))  # Codex's transcript: the person started a turn
            continue
        message = rec.get("message")
        if message is None:
            message = {}
        if not isinstance(message, dict):
            continue  # a record whose message is a string or a list can't be told apart from a tool result
        content = message.get("content")
        blocks = content if isinstance(content, list) else []
        if rec.get("type") == "user" and not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in blocks):
            started = stamp(rec.get("timestamp"))  # the person wrote (tool results are logged as "user" too)
    return started


def stamp(ts) -> float:
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def again_tip(data: dict) -> str:
    """How to check again: /bite is a Claude Code command; Codex (it sends a turn_id), OpenCode and Pi run bite live."""
    if data.get("host") or "turn_id" in data:
        return " Run bite live after adding a test to check again."
    return " Run /bite after adding a test to check again."


def hook(data: dict) -> dict:
    """The Stop hook's answer: {} to stay quiet, a block that sends the AI back, or a note for the person."""
    root = repo.repo_root(data.get("cwd") or os.getcwd())
    if root is None:
        return {}
    base = turn_base(root, turn_start(data))
    state_file = repo.state_dir(root) / "live.json"
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    names = changed(root, base)
    key = fingerprint(root, base, names, policy(root))
    last = state.get("last") or {}
    # same changes as last time: same answer, unless a busy test lane cut the small breaks short last time
    same = (last.get("key") == key and not last.get("retry")
            and not (last.get("mutants") or {}).get("incomplete"))
    r = last if same else check(root, base)
    session = data.get("session_id", "")
    sent = state.get("sent_back") or {}
    out = {}
    if r["status"] in ("unguarded", "tests_blind", "survivors"):
        if not data.get("stop_hook_active") and sent.get(session) != key:
            sent[session] = key  # once per session and change: the next stop gets the warning instead
            out = {"decision": "block", "reason": send_back(r)}
        elif last.get("key") != key or not last.get("warned"):
            out = {"systemMessage": say(r) + again_tip(data)}
            r["warned"] = True
    elif r["status"] == "guarded" and last.get("key") != key:
        out = {"systemMessage": say(r)}
    elif r["status"] == "cant" and last.get("key") != key:
        out = {"systemMessage": say(r)}
    state.update(last=r, sent_back=dict(list(sent.items())[-20:]))
    state_file.write_text(json.dumps(state), encoding="utf-8")
    return out


def setup_cmd(argv: list) -> int:
    import hosts
    i = argv.index("--setup")
    host = argv[i + 1].lower() if i + 1 < len(argv) else ""
    extra = [a for j, a in enumerate(argv) if j not in (i, i + 1) and a != "--project"]
    if extra:
        print(f"Bite: --setup takes one coding AI and, if you like, --project; '{extra[0]}' isn't one of them.")
        return 2
    if host not in hosts.HOSTS:
        print("Bite: --setup needs the coding AI after it: bite live --setup codex, opencode or pi. "
              "(Claude Code: /plugin install bite-check@bite.)")
        return 2
    project = None
    if "--project" in argv:
        project = repo.repo_root(os.getcwd())
        if project is None:
            print("Bite: --project needs to run inside a git repository.")
            return 2
    try:
        path, said = hosts.setup(host, project)
    except (ValueError, OSError) as e:
        print(f"Bite: {e}")
        return 1
    print(said)
    return 0


def main(argv: list) -> int:
    if "-h" in argv or "--help" in argv:
        print(__doc__.strip())
        return 0
    # Unknown options must fail loudly, never be silently ignored: an
    # ignored typo (e.g. --sinse) would otherwise run the check on the
    # wrong base while looking like it succeeded. Usage errors exit 2,
    # like the rest of the CLI (see recent.py).
    known = {"--hook", "--since", "--no-mutate", "--setup", "--project"}
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--since":
            if i + 1 >= len(argv):
                print("Bite: --since needs a commit or branch after it, like bite live --since main.")
                return 2
            i += 2
            continue
        if arg == "--setup":
            i += 2
            continue
        if arg.startswith("-") and arg not in known:
            print(f"Bite: unknown option '{arg}'. Run bite live --help for the options.")
            return 2
        i += 1
    if "--setup" in argv:
        return setup_cmd(argv)
    if "--project" in argv:
        print("Bite: --project goes with --setup, like bite live --setup codex --project.")
        return 2
    if "--hook" in argv:
        try:
            with contextlib.redirect_stdout(sys.stderr):  # stdout is for the hook's JSON only
                data = json.loads(sys.stdin.read() or "{}")
                out = hook(data)
        except Exception as e:  # a broken check must never get in the way of the person's session
            out = {"systemMessage": f"Bite's live check stopped with an error: {type(e).__name__}: {e}"}
        if out:
            print(json.dumps(out))
        return 0
    root = repo.repo_root(os.getcwd())
    if root is None:
        print("Bite: not inside a git repository.")
        return 1
    has_since = "--since" in argv
    base = argv[argv.index("--since") + 1] if has_since and argv.index("--since") + 1 < len(argv) else "HEAD"
    if repo.git(root, "rev-parse", "--verify", "-q", f"{base}^{{commit}}") is None:
        if not has_since and repo.git(root, "rev-parse", "--verify", "-q", "HEAD") is None:
            print("Bite: this repository has no commits yet, so there's nothing to compare your changes with. "
                  "Make a first commit, then run bite live again.")
            return 0
        print(f"Bite: --since {base} isn't a commit or branch in this repository.")
        return 1
    print("Bite: taking the changes since " + ("the last commit" if base == "HEAD" else base)
          + " out of a copy and running the tests...", flush=True)
    r = check(root, base, breaks="--no-mutate" not in argv, log=lambda s: print(s, flush=True))
    print(say(r))
    if r["status"] == "cant":  # not a pass: a hook or script must never let it through as checked
        return CANT
    if r["status"] in ("unguarded", "tests_blind"):
        print("To fix it: add a test that fails without the change and passes with it, then run bite live again.")
        return 1
    if r["status"] == "survivors":
        print("To fix it: add or tighten a test so each of those breaks makes it fail, then run bite live again. "
              "A break that can't change what the code does: mark its line with a `no mutate` comment.")
        return 1
    return 0
