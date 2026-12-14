"""Docs Keeper: finds lines in this repo's docs that no longer match the code, and fixes the ones it safely can.

No AI and no API key. Every check is plain and repeatable:

- versions: a doc line that pins this project's version (an install line, an Action tag) must name the current one.
- paths: a file a doc names (`examples/x.txt`, a relative link) must exist. When it was renamed to the same name with
  a new extension (x.txt -> x.forever), the doc line is fixed.
- flags: a `--flag` written after this project's command must exist in the command's own source.
- runs: a documented command (`node cli.js examples/graham.txt  # ...262464195387`) must still run, and the numbers
  and phrases in its comment, or the output lines under a `$ command`, must still be what it prints.
- links: relative links and #anchors must land, and (if turned on) outside links must still load.
- translations: each docs/i18n/README.<lang>.md names the English README commit it matches
  (`<!-- en-readme: <sha> -->`). When the English README has changed since, the keeper opens ONE beginner issue for
  that language listing the sections that changed (a few new ones per run at most), edits it in place, and closes it
  once the translation names the newest commit. A translation with no such line isn't tracked.

Two steps, so running doc commands never happens with a write token around (see .github/workflows/docs-keeper.yml):

    python .github/docs_keeper.py check  [--config .github/docs-keeper.json] [--out keeper.json]
    python .github/docs_keeper.py publish keeper.json      # needs GH_TOKEN; opens/updates ONE pull request + ONE issue

Fixes go into one pull request (branch docs-keeper/fixes), everything else into one report issue in the private
robot room (never the public repo), both edited in place.
A file that another open pull request is changing is left alone that run, so the keeper never fights a person.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import file_issue  # noqa: E402  every robot opens its issues through the same door

BRANCH = "docs-keeper/fixes"
PR_MARK = "<!-- docs-keeper-pr {} -->"
ISSUE_MARK = "<!-- docs-keeper-report {} -->"
LABEL = "docs-keeper"
I18N_DIR = "docs/i18n"
I18N_STAMP = re.compile(r"<!--\s*en-readme:\s*([0-9a-f]{7,40})\s*-->")
I18N_MARK = "<!-- docs-keeper-i18n {} {} -->"
I18N_LABEL = "translation"
I18N_NEW_PER_RUN = 2  # never a flood: at most this many new translation issues per run, the rest wait a week
LANGS = {"vi": "Vietnamese", "es": "Spanish", "zh-CN": "Chinese (Simplified)", "ja": "Japanese",
         "pt-BR": "Portuguese (Brazil)", "ko": "Korean", "id": "Indonesian", "tr": "Turkish", "fr": "French",
         "de": "German", "ru": "Russian", "hi": "Hindi", "ar": "Arabic", "it": "Italian"}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "bite_proof", "build", "dist"}

LESSON = """**3-line lesson:**
1. Docs go stale quietly: the code moves on and nobody re-reads the README.
2. A robot re-runs every documented command, re-checks every version, path, flag and link, and fixes the safe ones.
3. You only look over the diff and merge; anything it can't fix safely goes on the maintainer's own list instead."""


# ---------- reading docs ----------

CONFIG = ".github/docs-keeper.json"  # the publisher reads it from its own checkout, not from the check job


def load_config(path: Path) -> dict:
    cfg = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    cfg.setdefault("docs", ["**/*.md"])
    cfg.setdefault("skip", ["CHANGELOG.md", "releases/**"])
    cfg.setdefault("versions", [])
    cfg.setdefault("cli", [])
    cfg.setdefault("run", {})
    cfg.setdefault("external_links", False)
    return cfg


def doc_files(root: Path, cfg: dict) -> list[Path]:
    found = set()
    for pattern in cfg["docs"]:
        for p in root.glob(pattern):
            rel = p.relative_to(root)
            if p.is_file() and not (set(rel.parts) & SKIP_DIRS):
                found.add(rel)
    keep = [r for r in found if not any(fnmatch.fnmatch(r.as_posix(), s) for s in cfg["skip"])]
    return sorted(keep, key=lambda r: r.as_posix())


def scan(text: str):
    """Yields (line_no, line, in_code_block, block_id) for each line; fences themselves are skipped."""
    fence = None
    block = 0
    for i, line in enumerate(text.splitlines(), 1):
        m = re.match(r"^\s*(`{3,}|~{3,})", line)
        if m:
            mark = m.group(1)
            if fence is None:
                fence, block = mark, block + 1
                continue
            if mark[0] == fence[0] and len(mark) >= len(fence) and not line.strip()[len(mark):].strip():
                fence = None
                continue
        yield i, line, fence is not None, block if fence else 0


def code_bits(line: str, in_code: bool) -> list[tuple[int, str]]:
    """The parts of a line that are code: the whole line in a block, else each `inline span`, with their columns."""
    if in_code:
        return [(0, line)]
    return [(m.start(1), m.group(1)) for m in re.finditer(r"(?<!`)`([^`\n]+)`(?!`)", line)]


# ---------- versions ----------

def read_version(root: Path, source: str) -> str | None:
    p = root / source
    if not p.exists():
        return None
    text = p.read_text(encoding="utf-8")
    if p.suffix == ".json":
        return json.loads(text).get("version")
    m = re.search(r'(?ms)^\[project\].*?^version\s*=\s*"([^"]+)"', text)
    return m.group(1) if m else None


def check_versions(root, rel, lines, cfg, fixes, report):
    for rule in cfg["versions"]:
        current = read_version(root, rule["source"])
        if not current:
            report.append(item("versions", rel, 0, f"couldn't read a version from {rule['source']}"))
            continue
        for pat in rule["patterns"]:
            rx = re.compile(pat)
            for n, line in enumerate(lines, 1):
                for m in rx.finditer(line):
                    if m.group(1) != current:
                        fixes.append(fix(rel, n, m.start(1), m.group(1), current,
                                         f"names version {m.group(1)}; {rule['source']} says {current}"))


# ---------- paths and links ----------

PATH_RX = re.compile(r"(?<![\w./:@-])((?:\.{1,2}/)?[\w.-]+(?:/[\w.-]+)+\.[A-Za-z0-9]{1,8})(?![\w/-])")
LINK_RX = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)|(?:href|src)=\"([^\"]+)\"")


def renamed(root: Path, path: Path) -> Path | None:
    """A file with the same name and a different extension, when the named one is gone and exactly one such exists."""
    if not path.parent.is_dir():
        return None
    twins = [p for p in path.parent.iterdir() if p.is_file() and p.stem == path.stem and p.suffix != path.suffix]
    return twins[0] if len(twins) == 1 else None


def resolve(root: Path, rel: Path, target: str) -> list[Path]:
    """Where a path written in a doc could point: from the doc's own folder, then from the repo root."""
    target = target.split("#")[0].split("?")[0]
    if target.startswith("/"):
        return [root / target.lstrip("/")]
    return [root / rel.parent / target, root / target]


def ignored(target: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(target, p) or re.search(p, target) for p in patterns if p)


def check_paths(root, rel, text, fixes, report, ignore=()):
    top = {p.name for p in root.iterdir() if p.is_dir()}
    seen = set()
    for n, line, in_code, _ in scan(text):
        for col, bit in code_bits(line, in_code):
            for m in PATH_RX.finditer(bit):
                token = m.group(1)
                if any(c in token for c in "{}*<>$~") or token in seen:
                    continue
                if ignored(token, ignore):
                    continue
                if token.startswith(("./", "../")):  # relative to the doc itself; only paths inside this repo count
                    target = (root / rel.parent / token).resolve()
                    try:
                        inside = target.relative_to(root.resolve())
                    except ValueError:
                        continue
                    first = inside.parts[0] if inside.parts else ""
                    cands = [target]
                else:
                    first = token.split("/")[0]
                    cands = resolve(root, rel, token)
                if first == ".git" or (first not in top and not (token.startswith(("./", "../"))
                                                                  and len(inside.parts) == 1)):
                    continue  # a path of the reader's own project, or one a run makes, not this repo's
                if any(c.exists() for c in cands):
                    continue
                twin = next((t for t in (renamed(root, c) for c in cands) if t), None)
                if twin is not None:
                    new = token[: -len(Path(token).suffix)] + twin.suffix
                    fixes.append(fix(rel, n, col + m.start(1), token, new, f"{token} was renamed to {new}"))
                else:
                    seen.add(token)
                    report.append(item("paths", rel, n, f"names `{token}`, which doesn't exist"))


def slug(heading: str) -> str:
    h = re.sub(r"<[^>]+>", "", heading).strip().lower()
    h = re.sub(r"[^\w\- ]", "", h)
    return h.replace(" ", "-")


def anchors(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    out, counts = set(), {}
    for _, line, in_code, _ in scan(text):
        if in_code:
            continue
        m = re.match(r"^#{1,6}\s+(.*?)\s*#*\s*$", line)
        if m:
            s = slug(m.group(1))
            k = counts.get(s, 0)
            counts[s] = k + 1
            out.add(s if k == 0 else f"{s}-{k}")
        out.update(re.findall(r"<a\s+(?:id|name)=\"([^\"]+)\"", line))
    return out


def check_links(root, rel, text, cfg, report, outside):
    own = cfg.get("repo_url", "").rstrip("/")
    for n, line, in_code, _ in scan(text):
        if in_code:
            continue
        for m in LINK_RX.finditer(line):
            target = m.group(1) or m.group(2)
            if ignored(target, cfg.get("ignore", [])):
                continue
            if own and target.startswith(own + "/blob/") or own and target.startswith(own + "/tree/"):
                target = "/" + target.split("/", 7)[-1] if target.count("/") >= 7 else ""
                if not target:
                    continue
            if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I):
                if target.startswith(("http://", "https://")) and cfg["external_links"]:
                    outside.setdefault(target, []).append((rel, n))
                continue
            if target.startswith("#"):
                if slug_target(target) not in anchors(root / rel):
                    report.append(item("links", rel, n, f"links to `{target}`, which isn't a heading here"))
                continue
            clean = target.split("#")[0].split("?")[0]
            cands = [root / clean.lstrip("/")] if clean.startswith("/") else [root / rel.parent / clean]
            hit = next((c for c in cands if c.exists()), None)
            if hit is None:
                report.append(item("links", rel, n, f"links to `{target}`, which doesn't exist"))
            elif "#" in target and hit.suffix == ".md" and slug_target(target) not in anchors(hit):
                report.append(item("links", rel, n, f"links to `{target}`, but that heading isn't there"))


def slug_target(target: str) -> str:
    return target.split("#", 1)[1].lower()


def fetch_status(url: str) -> str | None:
    """None when the page loads (or the site only refuses robots); else a short reason."""
    last = None
    for _ in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "docs-keeper (link check)"})
            with urllib.request.urlopen(req, timeout=20):
                return None
        except urllib.error.HTTPError as e:
            if e.code not in (404, 410):
                return None  # 401/403/429/5xx: the site blocks robots or is busy, not a dead link
            last = f"HTTP {e.code}"
        except Exception as e:  # DNS, refused, timeout
            last = type(e).__name__
    return last


def check_outside(outside: dict, report: list):
    urls = sorted(outside)
    with ThreadPoolExecutor(8) as pool:
        for url, bad in zip(urls, pool.map(fetch_status, urls)):
            if bad:
                rel, n = outside[url][0]
                k = len(outside[url]) - 1
                more = f" (and {k} more place{'s' * (k != 1)})" if k else ""
                report.append(item("links", rel, n, f"<{url}> is dead: {bad}{more}"))


# ---------- flags ----------

def cli_sources(root: Path, globs: list[str]) -> str:
    return "\n".join(p.read_text(encoding="utf-8", errors="replace") for g in globs for p in sorted(root.glob(g))
                     if p.is_file())


def check_flags(root, rel, text, cfg, report, cache):
    for tool in cfg["cli"]:
        key = tuple(tool["sources"])
        if key not in cache:
            cache[key] = cli_sources(root, tool["sources"])
        src = cache[key]
        starts = "|".join(re.escape(c) for c in tool["commands"])
        rx = re.compile(rf"(?:^|[\s`$(])(?:{starts})(?=\s)(.*)")
        for n, line, in_code, _ in scan(text):
            for _, bit in code_bits(line, in_code):
                m = rx.search(bit)
                if not m:
                    continue
                args = re.split(r"\s#|\s\||&&|;|\s>", m.group(1))[0]
                for flag in sorted(set(re.findall(r"(?<![\w-])(--[a-z][a-z0-9-]*)", args))):
                    if not re.search(rf"(?<![\w-]){re.escape(flag)}(?![\w-])", src):
                        report.append(item("flags", rel, n, f"`{flag}` isn't a flag `{tool['commands'][0]}` has"))


# ---------- runs ----------

OUTPUT_FLAGS = ("--receipt", "--save", "--out", "--output", "-o", "--wav")


def check_runs(root, rel, text, cfg, report):
    run = cfg["run"]
    prefixes = run.get("prefixes", [])
    if not prefixes:
        return
    phrases = run.get("phrases", [])
    skip_flags = set(run.get("skip_flags", []))
    lines = list(scan(text))
    i = 0
    while i < len(lines):
        n, line, in_code, block = lines[i]
        i += 1
        if not in_code:
            continue
        raw = line.strip()
        prompt = raw.startswith("$ ")
        cmd_text = raw[2:] if prompt else raw
        if not any(cmd_text.startswith(p) for p in prefixes):
            continue
        expected = []
        if prompt:  # the lines under a `$ command`, up to the next prompt or the end of the block
            while i < len(lines) and lines[i][3] == block and not lines[i][1].strip().startswith("$ "):
                expected.append(lines[i][1].rstrip())
                i += 1
            while expected and not expected[-1].strip():
                expected.pop()
        m = re.match(r"(.*?)\s+#\s(.*)$", cmd_text)
        cmd, comment = (m.group(1), m.group(2)) if m else (cmd_text, "")
        if re.search(r"[|&;><]", cmd):
            continue
        try:
            argv = shlex.split(cmd)
        except ValueError:
            continue
        if skip_flags & set(argv) or any("<" in a or "/path/" in a for a in argv):
            continue
        writes = set(run.get("output_flags", OUTPUT_FLAGS))  # --receipt new.receipt: a file the run writes, not reads
        files = [a for i, a in enumerate(argv[1:], 1)
                 if not a.startswith("-") and argv[i - 1] not in writes and re.search(r"\.[A-Za-z0-9]{1,8}$", a)]
        cwd = None
        for base in (root, root / rel.parent):
            if all((base / f).exists() for f in files):
                cwd = base
                break
        if cwd is None:
            continue  # it runs a file the reader writes, or one the paths check already reported
        try:
            res = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", timeout=run.get("timeout", 120))
        except subprocess.TimeoutExpired:
            report.append(item("runs", rel, n, f"`{cmd}` didn't finish in {run.get('timeout', 120)} seconds"))
            continue
        except OSError as e:
            report.append(item("runs", rel, n, f"`{cmd}` couldn't start: {e}"))
            continue
        out = res.stdout
        if res.returncode != 0 and not run.get("allow_fail"):
            err = (res.stderr or res.stdout).strip().splitlines()[-1:] or [""]
            report.append(item("runs", rel, n, f"`{cmd}` exits with {res.returncode}: {err[0][:200]}"))
            continue
        lead = re.match(r"(?:…|\.\.\.)?(\d{5,})\b", comment)  # "# …262464195387, the end of ...": the answer
        missing = [lead.group(1)] if lead and lead.group(1) not in out else []
        flat = " ".join(out.split())
        missing += [p for p in phrases if p in comment and p not in flat]
        missing += [p for e in run.get("expect", []) if " ".join(e["cmd"].split()) == " ".join(cmd.split())
                    for p in e["prints"] if not re.search(rf"(?<!\w){re.escape(' '.join(p.split()))}(?!\w)", flat)]
        if missing:
            report.append(item("runs", rel, n, f"`{cmd}` no longer prints {', '.join(missing)}"))
        if expected:
            got = [x.rstrip() for x in out.rstrip().splitlines()]
            if [x.strip() for x in got] != [x.strip() for x in expected]:
                k = next((j for j, (a, b) in enumerate(zip(got, expected)) if a.strip() != b.strip()),
                         min(len(got), len(expected)))
                want = expected[k].strip() if k < len(expected) else "(nothing)"
                have = got[k].strip() if k < len(got) else "(nothing)"
                report.append(item("runs", rel, n, f"`{cmd}` output line {k + 1}: doc says `{want}`, it prints "
                                                   f"`{have}`"))


# ---------- results ----------

def fix(rel, line, col, old, new, why):
    return {"file": rel.as_posix(), "line": line, "col": col, "old": old, "new": new, "why": why}


def item(kind, rel, line, text):
    return {"kind": kind, "file": rel.as_posix(), "line": line, "text": text}


def check(root: Path, cfg: dict) -> dict:
    fixes, report, outside, cache = [], [], {}, {}
    for rel in doc_files(root, cfg):
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        check_versions(root, rel, text.splitlines(), cfg, fixes, report)
        check_paths(root, rel, text, fixes, report, cfg.get("ignore", []))
        check_links(root, rel, text, cfg, report, outside)
        check_flags(root, rel, text, cfg, report, cache)
    for rel in doc_files(root, cfg):  # runs go last: a file a run writes must not pass for a renamed one
        check_runs(root, rel, (root / rel).read_text(encoding="utf-8", errors="replace"), cfg, report)
    if outside:
        check_outside(outside, report)
    uniq = {(f["file"], f["line"], f["col"]): f for f in fixes}
    return {"fixes": sorted(uniq.values(), key=lambda f: (f["file"], f["line"], f["col"])),
            "report": sorted(report, key=lambda r: (r["file"], r["line"], r["kind"], r["text"])),
            "translations": check_translations(root)}


# ---------- translations ----------

def sections(text: str) -> dict[str, str]:
    """A Markdown text as {heading: body}, split at #, ## and ### headings outside code blocks. The part before the
    first heading is under ""; a heading used twice gets " (2)" added."""
    out, name, body, fence = {}, "", [], None
    for line in text.splitlines():
        m = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if m and fence is None:  # the whole opening fence: ```` is closed only by ```` or longer, nothing after it
            fence = m.group(1)
        elif m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not m.group(2).strip():
            fence = None
        h = None if fence else re.match(r"^ {0,3}#{1,3}\s+(.+?)\s*#*\s*$", line)
        if h:
            out[name] = "\n".join(body).strip()
            name, body = h.group(1), []
            n = 2
            while name in out:
                name = f"{h.group(1)} ({n})"
                n += 1
        else:
            body.append(line)
    out[name] = "\n".join(body).strip()
    return out


def changed_sections(old: str, new: str) -> list[str]:
    """The English sections that are new or different, then the ones taken out, in the order a reader meets them."""
    a, b = sections(old), sections(new)
    out = [(k or "(the top, before the first heading)") for k in b if a.get(k) != b[k]]
    return out + [f"{k} (taken out)" for k in a if k not in b]


def check_translations(root: Path) -> list[dict]:
    """Each stamped translation whose English README changed since the commit it names."""
    out, english = [], root / "README.md"
    folder = root / I18N_DIR
    if not english.exists() or not folder.is_dir():
        return out
    now = english.read_text(encoding="utf-8", errors="replace")
    for path in sorted(folder.glob("README.*.md")):
        code = path.name[len("README."):-len(".md")]
        stamp = I18N_STAMP.search(path.read_text(encoding="utf-8", errors="replace"))
        if not stamp:
            continue
        item = {"code": code, "file": path.relative_to(root).as_posix(), "since": stamp.group(1)}
        res = subprocess.run(["git", "show", f"{stamp.group(1)}:README.md"], cwd=root, capture_output=True,
                             text=True, encoding="utf-8", errors="replace")
        if res.returncode != 0:
            item["sections"] = ["(the English version this translation names can't be found, so check the whole file)"]
            item["lost"] = True
        else:
            item["sections"] = changed_sections(res.stdout, now)
        if item["sections"]:
            out.append(item)
    return out


def apply_fixes(root: Path, fixes: list[dict]) -> list[dict]:
    """Applies fixes whose text is still where it was; returns the ones applied."""
    done = []
    by_file: dict[str, list[dict]] = {}
    for f in fixes:
        by_file.setdefault(f["file"], []).append(f)
    for name, fs in by_file.items():
        p = root / name
        lines = p.read_text(encoding="utf-8").split("\n")
        for f in sorted(fs, key=lambda f: (f["line"], -f["col"])):
            if f["line"] > len(lines):
                continue
            ln = lines[f["line"] - 1]
            if ln[f["col"]: f["col"] + len(f["old"])] != f["old"]:
                continue
            lines[f["line"] - 1] = ln[: f["col"]] + f["new"] + ln[f["col"] + len(f["old"]):]
            done.append(f)
        if any(f in done for f in fs):
            with open(p, "w", encoding="utf-8", newline="") as fh:
                fh.write("\n".join(lines))
    return done


def digest(things: list[dict], keys: tuple[str, ...]) -> str:
    blob = json.dumps([[t[k] for k in keys] for t in things], sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def fixes_md(fixes, repo, sha):
    rows = [f"| [{f['file']}:{f['line']}](https://github.com/{repo}/blob/{sha}/{f['file']}#L{f['line']}) | "
            f"`{f['old']}` → `{f['new']}` | {f['why']} |" for f in fixes]
    return "| Where | Change | Why |\n|---|---|---|\n" + "\n".join(rows)


def report_md(report, repo, sha):
    out = []
    for kind in ("runs", "versions", "paths", "flags", "links", "waiting"):
        rows = [r for r in report if r["kind"] == kind]
        if rows:
            out.append(f"**{kind}**\n")
            out += [f"- [ ] [{r['file']}:{r['line']}](https://github.com/{repo}/blob/{sha}/{r['file']}#L{r['line']}) "
                    f"{r['text']}" for r in rows]
            out.append("")
    return "\n".join(out)


# ---------- publishing (the only part with a token) ----------

def gh(*args, data: dict | None = None) -> object:
    cmd = ["gh", "api", *args]
    if data is not None:
        cmd += ["--input", "-"]
    res = subprocess.run(cmd, input=json.dumps(data) if data is not None else None, capture_output=True,
                         text=True, encoding="utf-8")
    if res.returncode != 0:
        raise RuntimeError(f"gh api {' '.join(args)}: {res.stderr.strip()}")
    return json.loads(res.stdout) if res.stdout.strip() else None


def git(*args, cwd="."):
    subprocess.run(["git", *args], cwd=cwd, check=True)


def busy_files(repo: str) -> dict[str, int]:
    """Files that someone else's open pull request is changing, so the keeper leaves them alone this run."""
    busy, pulls = {}, []
    for page in range(1, 11):
        got = gh(f"repos/{repo}/pulls?state=open&per_page=100&page={page}")
        pulls += got
        if len(got) < 100:
            break
    for pr in pulls:
        if pr["head"]["ref"] == BRANCH and (pr["head"].get("repo") or {}).get("full_name") == repo:
            continue  # the keeper's own pull request
        for page in range(1, 11):
            files = gh(f"repos/{repo}/pulls/{pr['number']}/files?per_page=100&page={page}")
            for f in files:
                busy.setdefault(f["filename"], pr["number"])
                if f.get("previous_filename"):  # a move touches the old path too
                    busy.setdefault(f["previous_filename"], pr["number"])
            if len(files) < 100:
                break
    return busy


def publish(result: dict, root: Path, dry: bool = False):
    repo, sha = os.environ["GITHUB_REPOSITORY"], os.environ["KEEPER_SHA"]
    base = os.environ.get("KEEPER_BASE", "main")
    owner = os.environ.get("KEEPER_ASSIGNEE", "connabyss")
    docs = {r.as_posix() for r in doc_files(root, load_config(root / CONFIG))}
    for f in result["fixes"]:
        if f["file"] not in docs or "\n" in f["old"] + f["new"]:
            print(f"::warning::dropped a fix outside the checked docs: {f['file']}:{f['line']}")
    result = dict(result, fixes=[f for f in result["fixes"] if f["file"] in docs and "\n" not in f["old"] + f["new"]])
    busy = busy_files(repo)
    fixes = [f for f in result["fixes"] if f["file"] not in busy]
    report = list(result["report"])
    for name, num in sorted(busy.items()):
        if any(f["file"] == name for f in result["fixes"]):
            report.append({"kind": "waiting", "file": name, "line": 0,
                           "text": f"has fixes waiting; left alone while {repo}#{num} changes this file"})
    applied = apply_fixes(root, fixes)
    print(f"{len(applied)} fixes to make, {len(report)} things to report")
    if dry:
        print(json.dumps({"fixes": applied, "report": report}, indent=2))
        return
    failed = None
    try:  # a refused branch push or PR write must not stop the report issue
        publish_pr(repo, sha, base, owner, applied, root)
    except (RuntimeError, subprocess.CalledProcessError) as e:
        failed = e
        print(f"::error::couldn't publish the fix PR: {e}")
    publish_issue(repo, sha, owner, report)
    try:  # translation issues are their own small thing: trouble there never hides the fixes or the report
        publish_translations(repo, sha, result.get("translations"), root)
    except RuntimeError as e:
        print(f"::warning::couldn't keep the translation issues: {e}")
    if failed:
        raise SystemExit(1)


def publish_pr(repo, sha, base, owner, fixes, root):
    pulls = gh(f"repos/{repo}/pulls?state=all&head={repo.split('/')[0]}:{BRANCH}&per_page=20")
    open_pr = next((p for p in pulls if p["state"] == "open"), None)
    tag = digest(fixes, ("file", "old", "new"))  # stays the same when lines move: a person's "no" sticks
    exact = digest(fixes, ("file", "line", "old", "new"))  # the head must carry these very lines to be kept
    if not fixes:
        if open_pr:  # the keeper closes it itself, so it drops its mark: this isn't a person saying no
            now = gh(f"repos/{repo}/pulls/{open_pr['number']}")
            if now.get("state") != "open":
                return  # a person closed it meanwhile: keep their "no" (and its mark) as it is
            gh(f"repos/{repo}/issues/{open_pr['number']}/comments", data={"body": "Nothing left to fix, closing."})
            gh(f"repos/{repo}/pulls/{open_pr['number']}", "-X", "PATCH",
               data={"state": "closed", "body": unmark(now.get("body"))})
        return
    for p in pulls:  # a person closed this exact set without merging: don't offer it again
        if p["state"] == "closed" and not p.get("merged_at") and PR_MARK.format(tag) in (p.get("body") or ""):
            print(f"#{p['number']} with these same fixes was closed unmerged; not reopening them.")
            return
    if open_pr and PR_MARK.format(tag) in (open_pr.get("body") or ""):
        state = gh(f"repos/{repo}/pulls/{open_pr['number']}")
        for _ in range(5):  # GitHub answers null while it works mergeability out
            if state.get("mergeable") is not None:
                break
            time.sleep(3)
            state = gh(f"repos/{repo}/pulls/{open_pr['number']}")
        head = gh(f"repos/{repo}/commits/{state['head']['sha']}")
        msg = (head.get("commit") or {}).get("message") or ""
        carries = f"Docs-Keeper-Fixes: {tag}" in msg and f"Docs-Keeper-Lines: {exact}" in msg
        if os.environ.get("KEEPER_BOT_LOGIN") and f"Docs-Keeper-By: {os.environ['KEEPER_BOT_LOGIN']}" not in msg:
            carries = False  # pushed before the bots' app was set up: its checks never start, so the app pushes it again
        if carries and state.get("mergeable") is True:  # the head has these fixes and no conflict: keep it
            ensure_checks(repo, state["head"]["sha"])
            print(f"#{open_pr['number']} already has these fixes.")
            return
    files = sorted({f["file"] for f in fixes})
    bot = os.environ.get("KEEPER_BOT_LOGIN", "")
    git("config", "user.name", bot or "github-actions[bot]", cwd=root)
    git("config", "user.email", f"{bot}@users.noreply.github.com" if bot
        else "41898282+github-actions[bot]@users.noreply.github.com", cwd=root)
    git("checkout", "-B", BRANCH, cwd=root)
    git("add", "--", *files, cwd=root)
    git("commit", "-m", f"docs: fix {len(fixes)} stale line{'s' * (len(fixes) != 1)} (Docs Keeper)",
        "-m", f"Docs-Keeper-Fixes: {tag}\nDocs-Keeper-Lines: {exact}" + (f"\nDocs-Keeper-By: {bot}" if bot else ""),
        cwd=root)  # ties the branch head to the fix set it carries
    git("push", "--force", "origin", BRANCH, cwd=root)  # the keeper's own branch; it is rebuilt from main each run
    title = f"docs: fix {len(fixes)} stale doc line{'s' * (len(fixes) != 1)} (Docs Keeper)"
    body = (f"{PR_MARK.format(tag)}\nThe Docs Keeper re-checked the docs against the code on `{sha[:7]}` and fixed "
            f"these lines. Every change is mechanical (a version or a renamed file); merge if it looks right.\n\n"
            f"{fixes_md(fixes, repo, sha)}\n\n{LESSON}\n")
    if open_pr:
        gh(f"repos/{repo}/pulls/{open_pr['number']}", "-X", "PATCH", data={"title": title, "body": body})
        num = open_pr["number"]
    else:
        num = gh(f"repos/{repo}/pulls", data={"title": title, "body": body, "head": BRANCH, "base": base})["number"]
        try:
            gh(f"repos/{repo}/issues/{num}/assignees", data={"assignees": [owner]})
        except RuntimeError as e:
            print(f"::warning::couldn't assign: {e}")
    start_checks(repo)
    print(f"Pull request #{num} has the fixes.")


def unmark(body: str | None) -> str:
    """The body without the keeper's marks, for things the keeper closed itself (only a person's close blocks)."""
    return re.sub(r"<!-- docs-keeper-(pr|report) [0-9a-f]+ -->", "<!-- docs-keeper closed by the keeper -->",
                  body or "")


def start_checks(repo):
    for wf in os.environ.get("KEEPER_CHECKS", "").split():
        try:  # checks don't start by themselves on a pull request a workflow token opens; start them by name
            gh(f"repos/{repo}/actions/workflows/{wf}/dispatches", data={"ref": BRANCH})
        except RuntimeError as e:
            print(f"::warning::couldn't start {wf}: {e}")


def ensure_checks(repo, head_sha):
    """A dispatch that failed on an earlier run is retried: start each test workflow with no run on the PR's head."""
    for wf in os.environ.get("KEEPER_CHECKS", "").split():
        runs = gh(f"repos/{repo}/actions/workflows/{wf}/runs?head_sha={head_sha}&per_page=1")
        if not runs.get("total_count"):
            try:
                gh(f"repos/{repo}/actions/workflows/{wf}/dispatches", data={"ref": BRANCH})
            except RuntimeError as e:
                print(f"::warning::couldn't start {wf}: {e}")


def keeper_logins() -> set[str]:
    """Who the keeper posts as: the workflow's own token, or the bots' app when it's set up (KEEPER_BOT_LOGIN)."""
    return {"github-actions[bot]"} | ({os.environ["KEEPER_BOT_LOGIN"]} if os.environ.get("KEEPER_BOT_LOGIN") else set())


# Every call about the report goes through here: the bots app in the private robot room, never the public repo.
room_gh = file_issue.room_gh


def repo_mark(repo):
    return f"<!-- docs-keeper-repo {repo} -->"


def publish_issue(repo, sha, owner, report):
    """The one report for the maintainer about doc lines it can't fix, kept in the private robot room (CH 12-12
    "keep public repos clean"; a stranger can't act on it). Each public repo has its own, told apart by repo_mark."""
    room = file_issue.ROOM
    issues = room_gh(f"repos/{room}/issues?state=all&labels={LABEL}&per_page=50&sort=created&direction=desc") or []
    bots = keeper_logins()
    issues = [i for i in issues if "pull_request" not in i and "<!-- docs-keeper-" in (i.get("body") or "")
              and ("<!-- docs-keeper-repo " not in (i.get("body") or "") or repo_mark(repo) in i["body"])
              and ((i.get("user") or {}).get("login") in bots  # only the keeper's own; any bot account counts, so a
                   or (i.get("user") or {}).get("type") == "Bot")]  # report the app opened stays its own without the app
    open_issue = next((i for i in issues if i["state"] == "open"), None)
    tag = digest(report, ("file", "kind", "text"))
    if not report:
        if open_issue:
            now = room_gh(f"repos/{room}/issues/{open_issue['number']}")
            if now.get("state") != "open":
                return  # a person closed it meanwhile: keep their close (and its mark) as it is
            room_gh(f"repos/{room}/issues/{open_issue['number']}/comments", data={"body": "All clear now, closing."})
            room_gh(f"repos/{room}/issues/{open_issue['number']}", "-X", "PATCH",
                    data={"state": "closed", "body": unmark(now.get("body"))})
        return
    body = file_issue.stamp(f"{ISSUE_MARK.format(tag)}\n{repo_mark(repo)}\nThe Docs Keeper found these doc lines in "
            f"{repo} that don't match the code on `{sha[:7]}` and can't fix them safely by itself. Each needs a person "
            f"(or an agent) to pick the right words. This issue is rewritten on every run and closes itself when the "
            f"list is empty.\n\n{report_md(report, repo, sha)}", "maintainer")
    if open_issue:
        if ISSUE_MARK.format(tag) not in (open_issue.get("body") or ""):
            room_gh(f"repos/{room}/issues/{open_issue['number']}", "-X", "PATCH", data={"body": body})
        return
    if issues and ISSUE_MARK.format(tag) in (issues[0].get("body") or ""):
        print("The same report was closed by a person; not opening it again.")
        return
    try:
        room_gh(f"repos/{room}/labels", data={"name": LABEL, "color": "c5def5", "description": "Docs that don't match"})
    except RuntimeError:
        pass  # it exists
    file_issue.open_issue(room, file_issue.room_title(repo, "Docs Keeper: doc lines that don't match the code"), body,
                          [LABEL], "maintainer", *file_issue.via(room_gh), assignees=[owner])


def translation_title(code: str, n: int) -> str:
    """The payoff first, in plain words (CH 12-14: the old "N sections changed" title read like a robot log)."""
    return f"Bring the {LANGS.get(code, code)} README up to date ({n} section{'s' if n != 1 else ''})"


def translation_body(item: dict, repo: str, sha: str) -> str:
    lang = LANGS.get(item["code"], item["code"])
    n = len(item["sections"])
    listed = "\n".join(f"- {s}" for s in item["sections"])
    tag = hashlib.sha1("|".join(item["sections"]).encode("utf-8")).hexdigest()[:12]
    english = f"[README.md](https://github.com/{repo}/blob/main/README.md)"
    step2 = (f"2. Read {english} and update `{item['file']}` to match it. " if item.get("lost") else
             f"2. Open [the old English version](https://github.com/{repo}/blob/{item['since']}/README.md) "
             f"(compare it with {english} to see what changed) and update those sections of `{item['file']}` "
             f"to match. ")
    return file_issue.stamp((f"{I18N_MARK.format(item['code'], tag)}\n"
            f"The English README changed since the {lang} translation was last brought up to date, so "
            f"[{item['file']}](https://github.com/{repo}/blob/main/{item['file']}) is behind in "
            f"{n} section{'s' if n != 1 else ''}:\n\n{listed}\n\n"
            f"**A good first issue if you read {lang}.** How to help:\n\n"
            f"1. Comment here first so nobody else takes it.\n"
            f"{step2}Keep every code block exactly as it is in English.\n"
            f"3. Near the top of the file, replace the line that starts with `<!-- en-readme:` with this line: "
            f"`<!-- en-readme: {sha} -->`\n"
            f"4. Open a pull request. The tests check the code blocks and links.\n\n"
            f"This issue updates itself and closes on its own once the translation is caught up."), "contributor")


def publish_translations(repo: str, sha: str, items: list[dict] | None, root: Path | None = None):
    """One issue per language that's behind: opened (a few per run at most), edited when the list changes, closed
    when the language is up to date. A person's close of the same list is kept."""
    items = items or []
    found = []
    for page in range(1, 21):  # every page: a missed old issue would mean a duplicate or a missed close
        got = gh(f"repos/{repo}/issues?state=all&labels={I18N_LABEL}&per_page=100&page={page}&sort=created&direction=desc")
        found += got or []
        if len(got or []) < 100:
            break
    bots = keeper_logins()
    mine = [i for i in found if "pull_request" not in i and "<!-- docs-keeper-i18n " in (i.get("body") or "")
            and ((i.get("user") or {}).get("login") in bots or (i.get("user") or {}).get("type") == "Bot")]

    def lang_of(i):
        m = re.search(r"<!-- docs-keeper-i18n (\S+) ", i.get("body") or "")
        return m.group(1) if m else None
    behind = {it["code"]: it for it in items}
    for i in mine:  # up to date now: close what's still open, and drop its list mark so only a person's close
        if i["state"] == "open" and lang_of(i) not in behind:  # ever keeps the same list from coming back
            now = gh(f"repos/{repo}/issues/{i['number']}") or {}
            if now.get("state") != "open":
                continue  # a person closed it since the list was read: their close and its mark stay
            gh(f"repos/{repo}/issues/{i['number']}/comments", data={"body": "Up to date now, closing. Thank you!"})
            body = re.sub(r"<!-- docs-keeper-i18n (\S+) [0-9a-f]+ -->", r"<!-- docs-keeper-i18n \1 closed-by-keeper -->",
                          i.get("body") or "")
            gh(f"repos/{repo}/issues/{i['number']}", "-X", "PATCH", data={"state": "closed", "body": body})
    new = 0
    for code, it in behind.items():
        body = translation_body(it, repo, sha)
        mark = body.split("\n", 1)[0]
        same = [i for i in mine if lang_of(i) == code]
        open_one = next((i for i in same if i["state"] == "open"), None)
        if open_one:
            title = translation_title(code, len(it["sections"]))
            if body != (open_one.get("body") or "") or title != open_one.get("title"):  # a new list or wording
                gh(f"repos/{repo}/issues/{open_one['number']}", "-X", "PATCH", data={"title": title, "body": body})
            continue
        if same and mark in (same[0].get("body") or ""):
            continue  # a person closed this same list: don't open it again
        if new >= I18N_NEW_PER_RUN:
            print(f"{code}: behind, waits for the next run (at most {I18N_NEW_PER_RUN} new issues a run)")
            continue
        try:
            gh(f"repos/{repo}/labels", data={"name": I18N_LABEL, "color": "bfd4f2",
                                             "description": "A translated README to bring up to date"})
        except RuntimeError:
            pass  # it exists
        if file_issue.open_issue(
                repo, translation_title(code, len(it["sections"])),
                body, [I18N_LABEL, "good first issue"], "contributor", *file_issue.via(gh)):
            new += 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--config", default=".github/docs-keeper.json")
    c.add_argument("--out", default="keeper.json")
    c.add_argument("--root", default=".")
    p = sub.add_parser("publish")
    p.add_argument("result")
    p.add_argument("--root", default=".")
    p.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    if a.cmd == "check":
        result = check(root, load_config(root / a.config))
        Path(a.out).write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"{len(result['fixes'])} fixable, {len(result['report'])} to report")
        for f in result["fixes"]:
            print(f"  fix  {f['file']}:{f['line']}  {f['old']} -> {f['new']}  ({f['why']})")
        for r in result["report"]:
            print(f"  {r['kind']:<8} {r['file']}:{r['line']}  {r['text']}")
    else:
        publish(json.loads(Path(a.result).read_text(encoding="utf-8")), root, a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
