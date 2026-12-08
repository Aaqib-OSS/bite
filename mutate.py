"""
Small breaks on the lines a change touched: Bite's diff-only mutation check, free and with no AI in it.

Taking a whole change out tells you some test notices it. It doesn't tell you every line of it is tested: one
test can catch the change going missing while a `<` that should be `<=` on the next line goes unchecked. So after
a test noticed the change, Bite makes a few small breaks in just the lines that changed (`<` to `<=`, `and` to
`or`, `True` to `False`, `+` to `-`, `0` to `1`), one at a time, and runs the tests on each. A break the tests
still pass with is a line no test pins down.

It only ever touches the lines the change touched, never the rest of the code, so it stays quick: at most
`mutate_max` breaks (8 by default) and `mutate_seconds` (120 by default) per check, in .bite.ini. `mutate = off`
turns it off, and a line with a `no mutate` comment (`# pragma: no mutate`, mutmut's spelling) is never broken. A break that stops the code from loading at all (Python that no longer parses, a compile error)
says nothing about the tests, so it's dropped, not counted as caught.
"""

import difflib
import io
import os
import re
import time
import tokenize
from pathlib import Path

import bite
import recent
import repo

MAX = 8
SECONDS = 120
PY_MOST = 300  # breaks checked to parse per file: a 3,000-line rewrite shouldn't spend seconds compiling

# Python: operator tokens and the break each gets. Each break must still parse, or it's dropped (see python_breaks).
PY_OPS = {"==": "!=", "!=": "==", "<": "<=", "<=": "<", ">": ">=", ">=": ">",
          "+": "-", "-": "+", "*": "/", "/": "*", "+=": "-=", "-=": "+="}
PY_NAMES = {"True": "False", "False": "True", "and": "or", "or": "and", "break": "continue", "continue": "break"}
# Which breaks to try first on a line: a wrong comparison or condition is the classic fix bug.
RANK = {"==": 0, "!=": 0, "<": 0, "<=": 0, ">": 0, ">=": 0, "===": 0, "!==": 0, "and": 1, "or": 1, "&&": 1,
        "||": 1, "not": 1, "True": 1, "False": 1, "true": 1, "false": 1, "+": 2, "-": 2, "*": 2, "/": 2,
        "+=": 2, "-=": 2, "break": 2, "continue": 2}

# Other languages (JavaScript, TypeScript, Go, Rust, Java, C#, Kotlin...): a careful scan of each changed line, with
# strings and comments blanked out first. A lone < or + is only broken when it has a space on each side, so
# generics (Map<K, V>), arrows (=>, ->) and ++ are left alone. A break that won't compile is dropped.
C_OPS = [("===", "!=="), ("!==", "==="), ("==", "!="), ("!=", "=="), ("<=", "<"), (">=", ">"), ("&&", "||"),
         ("||", "&&"), (" < ", " <= "), (" > ", " >= "), (" + ", " - "), (" - ", " + ")]
C_WORDS = {"true": "false", "false": "true"}
# `# pragma: no mutate` (mutmut's spelling) or `// bite: no mutate`, in a comment (not a name like no_mutate_x)
SKIP_LINE = re.compile(r"(?:#|//|/\*).*\bno[ -]?mutate\b", re.I)
NUMBER = re.compile(r"(?<![\w.])\d+(?![\w.])")


def changed_lines(old, new: str) -> set:
    """The 1-based numbers of the lines in new that the change added or rewrote (all of them for a new file)."""
    b = new.splitlines()
    if old is None:
        return set(range(1, len(b) + 1))
    a = old.splitlines()
    out = set()
    for op, _, _, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op in ("replace", "insert"):
            out.update(range(j1 + 1, j2 + 1))
    return out


def python_breaks(text: str, lines: set) -> list:
    """(line, column, was, now) for each small break on the given lines of a Python file, each one checked to
    still parse."""
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return []
    rows = text.splitlines(keepends=True)
    out = []
    for i, t in enumerate(toks):
        row, col = t.start
        if row not in lines or t.start[0] != t.end[0]:
            continue
        now = None
        if t.type == tokenize.OP and t.string in PY_OPS:
            now = PY_OPS[t.string]
        elif t.type == tokenize.NAME and t.string in PY_NAMES:
            now = PY_NAMES[t.string]
        elif t.type == tokenize.NAME and t.string == "not":
            nxt = toks[i + 1] if i + 1 < len(toks) else None
            if nxt is not None and nxt.start[0] == row and nxt.string != "in":  # "not in" -> " in" reads oddly; plain "not x" -> "x"
                out.append((row, col, rows[row - 1][col:nxt.start[1]], ""))
            continue
        elif t.type == tokenize.NUMBER and t.string.isdigit():
            now = str(int(t.string) + 1)
        if now is not None:
            out.append((row, col, t.string, now))
    out.sort(key=lambda b: (RANK.get(b[2].strip(), 3), b[0], b[1]))
    good = []
    for b in out[:PY_MOST]:
        try:
            compile(apply(text, b), "<bite>", "exec", dont_inherit=True)
        except (SyntaxError, ValueError):
            continue
        good.append(b)
    return good


RUST_CHAR = re.compile(r"'(?:\\.[^']*|[^'\\])'")  # 'a', '\n', '\u{1F600}': not a lifetime like 'static


RUST_RAW = re.compile(r'b?r(#*)"')  # r"...", r#"..."#, br##"..."##


def masked(rows: list, hash_comments: bool, rust: bool = False) -> list:
    """Each line with string contents and comments blanked out (same length), so nothing in them is broken. One
    scan from the top of the file, so a quote inside a comment, a comment marker inside a string and a block
    comment (/* ... */) across lines are all read the way the language reads them."""
    out, block, quote, rclose = [], False, "", ""
    blanked = lambda t: "".join(c if c in "\r\n" else " " for c in t)  # noqa: E731
    for raw in rows:
        res, i, n = [], 0, len(raw)
        if quote != "`" and not (rust and quote == '"'):
            quote = ""  # ' and " strings end with their line; a ` template (or a Rust string) can go on
        if rclose:  # inside a Rust raw string that began on an earlier line
            end = raw.find(rclose)
            if end < 0:
                out.append(blanked(raw))
                continue
            res.append(blanked(raw[:end]) + rclose)
            i, rclose = end + len(rclose), ""
        while i < n:
            ch = raw[i]
            if block:
                if raw.startswith("*/", i):
                    res.append("  ")
                    i, block = i + 2, False
                else:
                    res.append(" " if ch not in "\r\n" else ch)
                    i += 1
            elif quote:
                if ch == "\\" and i + 1 < n and raw[i + 1] not in "\r\n":
                    res.append("  ")
                    i += 2
                    continue
                if ch == quote:
                    quote = ""
                    res.append(ch)
                else:
                    res.append(" " if ch not in "\r\n" else ch)
                i += 1
            elif hash_comments and ch == "#" or not hash_comments and raw.startswith("//", i):
                res.append(" " * (len(raw[i:].rstrip("\r\n"))) + raw[len(raw.rstrip("\r\n")):])
                break
            elif rust and (m := RUST_RAW.match(raw, i)) and not (i and (raw[i - 1].isalnum() or raw[i - 1] == "_")):
                close = '"' + m.group(1)  # a raw string ends only at " plus the same number of #
                end = raw.find(close, m.end())
                if end < 0:  # it goes on to a later line
                    res.append(raw[i:m.end()] + blanked(raw[m.end():]))
                    rclose = close
                    break
                res.append(raw[i:m.end()] + blanked(raw[m.end():end]) + close)
                i = end + len(close)
            elif not hash_comments and raw.startswith("/*", i):
                res.append("  ")
                i, block = i + 2, True
            else:
                if ch in "\"'`" and not (rust and (ch == "`" or ch == "'" and not RUST_CHAR.match(raw, i))):
                    quote = ch
                res.append(ch)
                i += 1
        out.append("".join(res))
    return out


def other_breaks(text: str, lines: set, suffix: str) -> list:
    rows = text.splitlines(keepends=True)
    out = []
    clean = masked(rows, suffix in bite.HASH_COMMENTS, rust=suffix == ".rs")
    skip = recent.rust_test_spans(rows) if suffix == ".rs" else []
    for n in sorted(lines):
        if n > len(rows) or any(s <= n - 1 <= e for s, e in skip):
            continue
        line = clean[n - 1]
        taken = set()
        for was, now in C_OPS:
            for m in re.finditer(re.escape(was), line):
                if not taken & set(range(m.start(), m.end())):
                    taken.update(range(m.start(), m.end()))
                    out.append((n, m.start(), was, now))
        for m in re.finditer(r"\b(true|false)\b", line):
            out.append((n, m.start(), m.group(1), C_WORDS[m.group(1)]))
        for m in NUMBER.finditer(line):
            out.append((n, m.start(), m.group(0), str(int(m.group(0)) + 1)))
    return out


def apply(text: str, b: tuple) -> str:
    """text with one break made: line b[0], column b[1], b[2] replaced by b[3]."""
    rows = text.splitlines(keepends=True)
    row, col, was, now = b
    line = rows[row - 1]
    assert line[col:col + len(was)] == was, (line, b)
    rows[row - 1] = line[:col] + now + line[col + len(was):]
    return "".join(rows)


def breaks(root: Path, base: str, code: list, sources=None) -> list:
    """Every small break Bite could make on the changed lines, as (file, line, column, was, now), spread so each
    changed line gets one before any line gets a second, and the likeliest bugs (comparisons, conditions) go
    first on each line. sources: each file's bytes as the first check tested them (None for a file the change
    deleted); without it the files are read from root."""
    per_line = {}
    for rel in code:
        data = (sources or {}).get(rel) if sources is not None else (
            (root / rel).read_bytes() if (root / rel).is_file() else None)
        if data is None:
            continue  # a file the change deleted: nothing to break
        if b"\0" in data[:8000]:
            continue
        text = data.decode("utf-8", recent.BYTES)
        old = repo.git(root, "cat-file", "blob", f"{base}:{rel}", raw=True)
        lines = changed_lines(None if old is None else old.decode("utf-8", recent.BYTES), text)
        rows = text.splitlines()
        lines = {n for n in lines if n <= len(rows) and not SKIP_LINE.search(rows[n - 1])}
        suffix = Path(rel).suffix.lower()
        found = python_breaks(text, lines) if suffix in (".py", ".pyw") else other_breaks(text, lines, suffix)
        for b in found:
            per_line.setdefault((rel, b[0]), []).append((rel, *b))
    for v in per_line.values():
        v.sort(key=lambda x: (RANK.get(x[3].strip(), 3 if x[3].strip().isdigit() else 2), x[2]))
    out, depth = [], 0
    while any(len(v) > depth for v in per_line.values()):
        out += [v[depth] for _, v in sorted(per_line.items()) if len(v) > depth]
        depth += 1
    return out


def snapshot(folder: Path, code: list) -> dict:
    """The changed files' bytes in the copy, as the first check tests them (None for a deleted file). Taken before
    the change comes out, so an edit saved meanwhile can't swap in code the tests never ran against. A path the
    tests turned into a link (or that sits under one) is left out: it's never read, broken or written back."""
    return {rel: ((folder / rel).read_bytes() if (folder / rel).is_file() else None)
            for rel in code if not linked(folder, rel)}


def linked(folder: Path, rel: str) -> bool:
    """True when the path, or any folder above it inside folder, is a link."""
    cur = folder
    for part in Path(rel).parts:
        cur = cur / part
        if cur.is_symlink():
            return True
    return False


def put(folder: Path, rel: str, data: bytes):
    """Write a changed file back in the copy. A pipe, socket or other odd file a test left in its place is
    removed first, never opened (a write to a pipe could wait forever); a folder there is refused like a link."""
    target = folder / rel
    if not linked(folder, rel) and os.path.lexists(target) and not target.is_file():
        if target.is_dir():
            raise OSError(f"refused to write over a folder: {Path(rel).as_posix()}")
        target.unlink()
    bite.safe_write(folder, target, data)


def within(fcfg, left: float):
    """fcfg, but a test run and the wait for the test lane stop when the breaks' time is up. test_timeout itself is
    left alone: the lane lock also uses it to judge whether another run's hold has gone stale."""
    import copy
    c = copy.copy(fcfg)
    left = max(1, int(left))
    c.hang_cap = min(bite.run_limit(fcfg), left)
    c.lane_wait = left
    return c


def run(root: Path, base: str, code: list, folder: Path, fcfg, noticed_out: str, most: int = MAX,
        seconds: float = SECONDS, log=lambda s: None, sources=None) -> dict:
    """Make up to most breaks in the copy (folder, the change still taken out from the first check), one at a time,
    and run the tests on each. noticed_out: the output of the run that noticed the change, whose failing tests
    are tried first on each break (seconds instead of a whole suite). sources: snapshot(folder, code) from before
    the change came out (read from root when missing). Returns tried, caught, survived (a list of
    {file, line, was, now, text}), left (breaks there was no time or room for) and broken (dropped because the
    code no longer loaded). The whole thing, test runs included, stops within seconds. The copy ends with the
    change back in."""
    start = time.monotonic()
    if sources is None:
        sources = {rel: (root / rel).read_bytes() if (root / rel).is_file() else None for rel in code}
    if any(rel not in sources or linked(folder, rel) for rel in code):
        # a changed path is (or sits under) a link: the copy can't be put back the way the tests saw it, so a
        # failing break would say nothing. No breaks this time.
        return {"tried": 0, "caught": 0, "survived": [], "left": 0, "broken": 0, "total": 0, "skipped": True}
    for rel, data in sources.items():  # the change back in, exactly as the first check tested it
        if data is None:
            (folder / rel).unlink(missing_ok=True)  # safe: linked() just checked every folder above it
        else:
            put(folder, rel, data)
    found = breaks(root, base, code, sources)
    r = {"tried": 0, "caught": 0, "survived": [], "left": 0, "broken": 0, "total": len(found)}
    if not found or most <= 0:
        r["left"] = len(found)
        return r

    def timed(cfg):
        """Run the tests within the time left. None when the time ran out before they finished, "busy" when the
        test lane refused them: either way that break says nothing."""
        left = seconds - (time.monotonic() - start)
        if left <= 0:
            return None
        cut = left < bite.run_limit(cfg)
        out = bite.run_tests(within(cfg, left), folder)
        if not out["ok"] and out["out"].startswith("not run:"):
            return "busy"  # the test lane was busy: nothing ran
        if out.get("hung") and cut or time.monotonic() - start > seconds + 1:
            return None  # stopped by (or finished after) the breaks' own clock, not a hang the break caused
        return out

    def quick(out: str):
        """Only the tests that failed in out, if they pass on their own with the change in (else None)."""
        sub = recent.failed_only(fcfg, folder, out)
        if sub is None:
            return None
        check = timed(sub)
        if check == "busy":
            busy[0] = True
        return sub if isinstance(check, dict) and check["ok"] and not recent.ran_nothing(bite.tests_cmd(sub), check["out"]) else None

    busy = [False]
    fast = quick(noticed_out)
    looked = fast is not None  # with the whole change out the code may not have loaded at all (a new file): then
    # the first break the whole suite catches names the tests to try first instead
    attempts = 0
    for i, (rel, row, col, was, now) in enumerate(found):
        # A break that doesn't load isn't counted, but it still costs a run: at most twice most runs in all.
        if r["tried"] >= most or attempts >= 2 * most or time.monotonic() - start >= seconds:
            r["left"] = len(found) - i
            if busy[0]:
                r["incomplete"] = True  # a busy lane ate some of the time: worth trying again (see live.hook)
            break
        attempts += 1
        text = sources[rel].decode("utf-8", recent.BYTES)
        broken = apply(text, (row, col, was, now)).encode("utf-8", recent.BYTES)
        put(folder, rel, broken)
        log(f"break {r['tried'] + 1}: {rel}:{row} {was.strip()} -> {now.strip() or 'nothing'}")
        try:
            out = timed(fast) if fast is not None else {"ok": True, "out": ""}
            if isinstance(out, dict) and (out["ok"] or bite.load_failure(out["out"])):
                put(folder, rel, broken)  # again, in case the first run rewrote the file
                out = timed(fcfg)
        finally:
            put(folder, rel, sources[rel])
        if not isinstance(out, dict):  # out of time mid-run, or the lane was busy: not counted
            r["left"] = len(found) - i
            if out == "busy" or busy[0]:
                r["incomplete"] = True  # worth trying again: see live.hook
            break
        if not out["ok"] and not out.get("hung") and bite.load_failure(out["out"]):
            r["broken"] += 1  # the code didn't load at all: that says nothing about the tests
            continue
        if out["ok"] and recent.ran_nothing(bite.tests_cmd(fcfg), out["out"]):
            r["broken"] += 1
            continue
        r["tried"] += 1
        if out["ok"]:
            r["survived"].append({"file": rel, "line": row, "was": was.strip() or was, "now": now.strip(),
                                  "text": text.splitlines()[row - 1].strip()[:120]})
        else:
            r["caught"] += 1
            if not looked and fast is None:
                looked = True
                fast = quick(out["out"])
    return r


def one(s: dict) -> str:
    now = f"`{s['now']}`" if s["now"] else "nothing (taken out)"
    return f"{s['file']}:{s['line']} `{s['was']}` to {now}"


def summary(m: dict, n: int = 3) -> str:
    """One plain sentence about the breaks, or "" when there were none to make."""
    if m and not m.get("tried") and m.get("left"):
        return ("It had no time left to make the small breaks in the lines you changed, so those weren't checked "
                "(raise mutate_seconds in .bite.ini).")
    if not m or not m.get("tried"):
        return ""
    t, s = m["tried"], m["survived"]
    word = "break" if t == 1 else "breaks"
    left = (f" ({m['left']} more it had no room or time for: raise mutate_max or mutate_seconds in .bite.ini to "
            "try them.)") if m.get("left") else ""
    if not s:
        return (f"Then it made {t} small {word} in the lines you changed (like `<` to `<=`), and the tests caught "
                f"every one.{left}")
    shown = "; ".join(one(x) for x in s[:n]) + (f"; and {len(s) - n} more" if len(s) > n else "")
    return (f"But {len(s)} of {t} small {word} in the lines you changed got past the tests: {shown}. "
            f"No test pins those lines down yet.{left}")
