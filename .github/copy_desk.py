"""Copy Desk: the house copy editor for CH's repos. Plain code, no AI, no packages, no API key.

It runs on every new or edited issue, pull request, review and comment (.github/workflows/copy-desk.yml) and
only ever touches words written by CH's own account or his own bots (OWNERS). Outside contributors' words are
never edited or flagged.

Fixed in place, quietly (each fix is one line in the ledger, below):
- doubled sign-offs: two or more "Generated with/by Claude Code" footers become one (the connector's "by" one)
- UK spellings in prose become US ones (a short, safe word list; never inside code, links or quotes)
- a bare "#N" that isn't an issue or pull request here (or reads like a rank, "ranked #3") becomes "no. N",
  so GitHub doesn't link it to the wrong thing; "bite #395" written in another repo becomes
  "connabyss/bite#395", so the link goes to Bite's 395 and not this repo's

Flagged in ONE note per issue or pull request, edited in place and deleted once everything is fixed:
- a pull request with no 3-line lesson
- dead links (only a real 404 or 410 counts)
- robot leftovers: undefined, NaN, {{template}} bits, raw_field_name_leaks outside backticks, internal ids, TODO
- Claude-coded tics: "delve" and friends, three or more em-dashes, a wall of text

The ledger is caught.jsonl on the orphan `copy-desk` branch: one JSON line per fix, with a link to the text it
fixed. The Machine Room (connabyss/connabyss .github/scripts/room/live.py) counts the last 7 days from it.

    python copy_desk.py event          # what the workflow runs: reads GITHUB_EVENT_PATH, writes to GitHub
    python copy_desk.py check FILE     # try it on a text file: prints the fixed text and the flags, no network

Edits are made with the workflow's own GITHUB_TOKEN, and GitHub never starts a workflow from those, so the
desk can't set itself (or another bot) off in a loop.
"""
import json
import os
import ipaddress
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

OWNERS = {"connabyss", "night-clerk-bite[bot]", "connabyss-bots[bot]", "claude[bot]", "claude"}
MARK = "<!-- copy-desk -->"
STATE_RE = re.compile(r"<!-- copy-desk-state (.*?) -->", re.S)
LEDGER_BRANCH = "copy-desk"
LEDGER_FILE = "caught.jsonl"
API = os.environ.get("GITHUB_API_URL", "https://api.github.com")

# ---------------------------------------------------------------- text pieces: prose vs. things never touched

# Things the desk never rewrites: code, HTML comments and tags, quotes (a quoted line, or words in "quotes"),
# link targets and URLs.
PROTECTED = re.compile(
    r"(?ms:^[ ]{0,3}(`{3,}|~{3,})[^\n]*\n.*?(?:^[ ]{0,3}\1[`~]*[ \t]*$|\Z))"  # fenced code
    r"|<!--.*?-->"                                    # HTML comment
    r"|(`+)[^\n]*?\2"                                 # inline code
    r"|(?m:^[ ]{0,3}>.*$)"                            # quoted line
    r"|\"[^\"\n]{1,300}\"|“[^”\n]{1,300}”"         # words in quotes: someone's exact words
    r"|\]\([^)\n]*\)"                                 # link target
    r"|<[a-zA-Z][a-zA-Z+.-]*://[^>\n]*>"              # autolink
    r"|https?://[^\s<>()\]]+"                         # bare URL
    r"|</?[a-zA-Z][^>\n]*>"                           # HTML tag
    r"|(?<![\w`])@[\w-]+(?:\[bot\])?",                # @mention
    re.S)


def pieces(text):
    """Split text into (is_prose, str) pieces; joined back they are exactly the text."""
    out, at = [], 0
    for m in PROTECTED.finditer(text):
        if m.start() > at:
            out.append((True, text[at:m.start()]))
        out.append((False, m.group(0)))
        at = m.end()
    if at < len(text):
        out.append((True, text[at:]))
    return out


def prose_only(text):
    """The text with every protected piece blanked to spaces (same length), for checks that only read prose."""
    return "".join(p if ok else re.sub(r"[^\n]", " ", p) for ok, p in pieces(text))


def map_prose(text, fn):
    return "".join(fn(p) if ok else p for ok, p in pieces(text))


# ---------------------------------------------------------------- fix 1: doubled sign-offs

FOOTER = re.compile(
    r"^[ \t]*[_*]{0,2}[ \t]*(?:🤖[ \t]*)?Generated (with|by) \[?Claude Code\]?(?:\([^)\s]*\))?"
    r"(?:[ \t]*[(\[]https?://[^\s)\]]*[)\]])?[ \t]*[_*]{0,2}[ \t]*$", re.I)
RULE = re.compile(r"^[ \t]*(?:-{3,}|\*{3,}|_{3,})[ \t]*$")
FENCE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})")


def fix_footers(text):
    """Keep exactly one "Generated with/by Claude Code" footer: the last "by" one (the cloud connector stamps it
    on every post), else the last one. Each footer taken out takes its "---" line with it. Returns (text, n)."""
    lines = text.split("\n")
    fenced, fence, foot = set(), None, []
    for i, ln in enumerate(lines):
        m = FENCE.match(ln)
        if fence:
            fenced.add(i)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and \
                    not ln[m.end():].strip():  # "``` text" is content, not a closer
                fence = None
            continue
        if m:
            fence = m.group(1)
            fenced.add(i)
            continue
        f = FOOTER.match(ln)
        if f:
            foot.append((i, f.group(1).lower()))
    if len(foot) < 2:
        return text, 0
    by = [i for i, kind in foot if kind == "by"]
    keep = by[-1] if by else foot[-1][0]
    drop = set()
    for i, _ in foot:
        if i == keep:
            continue
        drop.add(i)
        j = i - 1
        while j >= 0 and not lines[j].strip() and j not in fenced:
            j -= 1
        if j >= 0 and j not in fenced and RULE.match(lines[j]):
            drop.add(j)
    kept, cut = [], False  # cut: a line was taken out since the last kept one
    for i, ln in enumerate(lines):
        if i in drop:
            cut = True
            continue
        # only where a footer came out: don't leave two blank lines in a row there (blank lines anywhere else,
        # say in a code example, stay as they are)
        if cut and not ln.strip() and kept and not kept[-1].strip():
            continue
        if ln.strip():
            cut = False
        kept.append(ln)
    out = "\n".join(kept)
    # a dropped footer at the very top or a "---" left hanging above the kept one by itself are both fine;
    # trailing blank lines are not
    if text.endswith("\n"):
        out = out.rstrip("\n") + "\n"
    else:
        out = out.rstrip("\n")
    return out, len(foot) - 1


# ---------------------------------------------------------------- fix 2: UK -> US spelling

# Only words that are always UK spellings in prose; no -ise word that is also US (promise, advise, raise...).
US = {
    "colour": "color", "colours": "colors", "coloured": "colored", "colouring": "coloring", "colourful": "colorful",
    "favour": "favor", "favours": "favors", "favourite": "favorite", "favourites": "favorites",
    "favoured": "favored", "behaviour": "behavior", "behaviours": "behaviors", "behavioural": "behavioral",
    "honour": "honor", "honours": "honors", "honoured": "honored", "humour": "humor", "rumour": "rumor",
    "labour": "labor", "neighbour": "neighbor", "neighbours": "neighbors", "flavour": "flavor",
    "flavours": "flavors", "endeavour": "endeavor", "armour": "armor", "harbour": "harbor", "vapour": "vapor",
    "centre": "center", "centres": "centers", "centred": "centered", "fibre": "fiber", "theatre": "theater",
    "metre": "meter", "metres": "meters", "litre": "liter", "litres": "liters",
    "defence": "defense", "offence": "offense", "licence": "license", "licences": "licenses",
    "grey": "gray", "greyed": "grayed", "catalogue": "catalog", "catalogues": "catalogs",
    "programme": "program", "programmes": "programs", "whilst": "while", "amongst": "among",
    "learnt": "learned", "spelt": "spelled", "judgement": "judgment", "manoeuvre": "maneuver",
    "maths": "math", "cheque": "check", "aluminium": "aluminum", "enrol": "enroll", "fulfil": "fulfill",
    "instalment": "installment",
    "travelled": "traveled", "travelling": "traveling", "traveller": "traveler", "labelled": "labeled",
    "labelling": "labeling", "modelled": "modeled", "modelling": "modeling", "signalled": "signaled",
    "signalling": "signaling", "levelled": "leveled", "fuelled": "fueled", "cancelling": "canceling",
    "analyse": "analyze", "analysed": "analyzed", "analysing": "analyzing",
    "paralyse": "paralyze", "catalyse": "catalyze",
}
for stem in ("organis", "realis", "recognis", "optimis", "prioritis", "summaris", "customis", "apologis",
             "minimis", "maximis", "normalis", "categoris", "emphasis", "finalis", "initialis", "visualis",
             "standardis", "memoris", "utilis", "authoris", "criticis", "specialis", "personalis", "synchronis",
             "serialis", "sanitis", "tokenis", "parallelis", "stabilis", "localis", "generalis", "capitalis",
             "characteris", "familiaris", "legitimis", "modernis", "penalis", "randomis", "harmonis"):
    us = stem[:-1] + "z"
    if stem == "emphasis":  # "emphasis" itself is US; only the verb changes
        for end in ("e", "ed", "es", "ing"):
            US[stem + end] = us + end
        continue
    for end in ("e", "ed", "es", "ing", "er", "ers", "ation", "ations"):
        US[stem + end] = us + end
WORD = re.compile(r"(?<![\w./\\#-])(" + "|".join(sorted(US, key=len, reverse=True)) + r")(?![\w/\\-])(?!\.\w)",
                  re.I)


def _case(src, dst):
    if src.isupper() and len(src) > 1:
        return dst.upper()
    if src[0].isupper():
        return dst[0].upper() + dst[1:]
    return dst


def fix_spelling(text):
    n = 0

    def one(piece):
        nonlocal n

        def sub(m):
            nonlocal n
            n += 1
            return _case(m.group(1), US[m.group(1).lower()])
        return WORD.sub(sub, piece)
    return map_prose(text, one), n


# ---------------------------------------------------------------- fix 3: bare "#N"

RANK_WORDS = {"ranked", "rank", "rated", "spot", "place", "placed", "top", "number", "no.", "position", "pick",
              "seed", "slot"}
# "bite #395" written in another repo links to THAT repo's 395. These words name a sibling repo, so the pair
# becomes "connabyss/bite#395", which GitHub links to the right place.
SIBLINGS = {"bite": "bite", "trawl": "trawl", "pf": "past-forever", "past-forever": "past-forever",
            "past forever": "past-forever", "profile": "connabyss", "connabyss": "connabyss",
            "site": "connabyss.github.io", "connabyss.github.io": "connabyss.github.io",
            "trading-desk": "trading-desk", "night-shift": "night-shift", "coroner": "coroner"}
_SIB = "|".join(re.escape(w) for w in sorted(SIBLINGS, key=len, reverse=True)).replace(r"\ ", r"[ \t]+")
HASH = re.compile(r"(?:(?<![\w/.-])(" + _SIB + r")[ \t]+)?(?<![\w&/#\[\]`])#(\d{1,7})(?![\w-])", re.I)


def fix_hashes(text, exists, repo="connabyss/none"):
    """exists(n) -> True/False/None (None: couldn't tell, leave it). Returns (text, n)."""
    n = 0
    owner, name = repo.split("/", 1)

    def one(piece):
        nonlocal n

        def sub(m):
            nonlocal n
            sib, num = m.group(1), m.group(2)
            if sib:
                other = SIBLINGS[re.sub(r"\s+", " ", sib.lower())]
                if other.lower() != name.lower():
                    n += 1
                    return f"{owner}/{other}#{num}"
                return m.group(0)
            before = piece[:m.start()]
            words = re.findall(r"[\w.]+", before[-24:])
            prev = words[-1].lower() if words and before.endswith((" ", "\t")) else ""
            if prev not in RANK_WORDS:
                ok = exists(int(num))
                if ok is None or ok:
                    return m.group(0)
            n += 1
            if prev in ("number", "no."):
                return num
            start = not before.strip() or re.search(r"(?:[.!?:]\s+|\n\s*(?:[-*+]\s+|\d+\.\s+)?)$", before)
            return ("No. " if start else "no. ") + num
        return HASH.sub(sub, piece)
    return map_prose(text, one), n


# ---------------------------------------------------------------- flags (never fixed by the desk)

# a lesson label: "**Lesson (3 lines):**", "## Lesson", "**3-line lesson**" (but not "No lesson yet.")
LESSON = re.compile(r"(?i)^\W*(?:#+\s*)?(?:\*\*|__)?(?:[\w-]+\s){0,2}lessons?\b[^:.\n]{0,30}(?::|\*\*|__|\)|$)")
ITEM = re.compile(r"^\s*(?:\d+[.)]|[-*+])\s+\S")


def has_lesson(body):
    """A line naming the lesson, then three lines of it: "Lesson (3 lines):" + three numbered lines, or
    "**Lesson:** first line" + two more lines right under it, or three sentences after it."""
    lines = (body or "").split("\n")
    for i, ln in enumerate(lines):
        if not LESSON.search(ln):
            continue
        items = [x for x in lines[i + 1:i + 9] if ITEM.match(x)]
        inline = len(re.findall(r"(?:^|\s)\d[.)]\s", ln)) >= 3
        rest = re.sub(r"(?i)^.*?lesson[^:]*:[*_ ]*", "", ln).strip() if ":" in ln else ""
        block = [rest] if rest else []
        for x in lines[i + 1:]:
            if not x.strip():
                if block:
                    break
                continue
            if RULE.match(x) or FOOTER.match(x):
                break
            block.append(x)
        sentences = len(re.findall(r"[.!?](?:\s|$)", " ".join(block).strip() + " "))
        if len(items) >= 3 or inline or len(block) >= 3 or sentences >= 3:
            return True
    return False


LEFTOVERS = [
    (re.compile(r"\bundefined\b"), "undefined"),
    (re.compile(r"\bNaN\b"), "NaN"),
    (re.compile(r"\[object Object\]"), "[object Object]"),
    (re.compile(r"\{\{[^}\n]*\}\}|\$\{[^}\n]*\}"), "a template placeholder"),
    (re.compile(r"\b(?:cmsg|trig|session|cse)_[A-Za-z0-9]{8,}"), "an internal id"),
    (re.compile(r"\b(?:TODO|FIXME|XXX)\b"), "a TODO"),
    (re.compile(r"\blorem ipsum\b", re.I), "lorem ipsum"),
    (re.compile(r"\bas an AI(?: language model)?\b", re.I), "\"as an AI\""),
]
RAW_NAME = re.compile(r"(?<![\w@/.#-])[a-z][a-z0-9]*(?:_[a-z0-9]+){2,}(?![\w/(-])")  # two+ underscores
TICS = re.compile(r"\b(delve[sd]?|delving|tapestry|testament to|it'?s worth noting|i hope this helps|"
                  r"game[- ]changer|in today'?s (?:fast-paced|digital)|seamless(?:ly)?|navigat\w+ the complexit\w+|"
                  r"embark(?:s|ed|ing)? on|let'?s dive in|unleash\w*|supercharg\w+)\b", re.I)
WALL_WORDS = 150
CODE = re.compile(r"(?ms:^[ ]{0,3}(`{3,}|~{3,}).*?(?:^[ ]{0,3}\1[`~]*[ \t]*$|\Z))|`[^`\n]*`")  # code: no link checks
LINK_BUDGET = 60  # seconds for all link checks in one text; the job's limit is 5 minutes


def find_flags(text, *, is_pr=False, links=None):
    """Plain-word problems in one text. links(url) -> HTTP status or None. Returns a list of short strings."""
    flags = []
    prose = prose_only(text or "")
    if is_pr and not has_lesson(text):
        flags.append("no 3-line lesson (add **Lesson (3 lines):** and three numbered lines)")
    if links:
        dead, seen, start = [], set(), time.monotonic()
        for url in re.findall(r"https?://[^\s<>()\[\]`\"']+", CODE.sub(" ", text or "")):
            url = url.rstrip(".,;:!?*_")
            if url in seen or len(seen) >= 25 or time.monotonic() - start > LINK_BUDGET:
                continue  # out of time: unchecked links count as unknown, so the note still goes out
            seen.add(url)
            st = links(url)
            if st in (404, 410):
                dead.append(f"{url} ({st})")
        if dead:
            flags.append("dead link" + ("s" if len(dead) > 1 else "") + ": " + ", ".join(dead[:5]))
    left = []
    for rx, name in LEFTOVERS:
        if rx.search(prose) and name not in left:
            left.append(name)
    raw = sorted({m.group(0) for m in RAW_NAME.finditer(prose)})
    if raw:
        left.append("raw names outside backticks (" + ", ".join(raw[:4]) + ")")
    if left:
        flags.append("robot leftovers: " + ", ".join(left))
    tics = sorted({m.group(1).lower() for m in TICS.finditer(prose)})
    dashes = prose.count("—")
    walls = [p for p in re.split(r"\n\s*\n|\n(?=[ \t]*(?:[-*+]|\d+[.)]|#|\|))", prose)
             if len(p.split()) > WALL_WORDS]
    say = []
    if tics:
        say.append("\"" + "\", \"".join(tics[:4]) + "\"")
    if dashes >= 3:
        say.append(f"{dashes} em-dashes")
    if walls:
        say.append(f"a wall of text ({max(len(p.split()) for p in walls)} words in one paragraph)")
    if say:
        flags.append("sounds Claude-coded: " + ", ".join(say))
    return flags


def clean(text, exists=lambda n: None, repo="connabyss/none"):
    """All three fixes. Returns (new_text, {"footer": n, "spelling": n, "hash": n})."""
    text, a = fix_footers(text or "")
    text, b = fix_spelling(text)
    text, c = fix_hashes(text, exists, repo)
    return text, {k: v for k, v in (("footer", a), ("spelling", b), ("hash", c)) if v}


# ---------------------------------------------------------------- GitHub

def public_host(host):
    """Only public names get a request: no bare names, no localhost, no private or local IP addresses."""
    host = host.split("@")[-1].split(":")[0].strip("[]")
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith((".local", ".internal", ".localhost", ".lan"))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        host = re.sub(r"^https?://", "", newurl).split("/")[0].lower()
        return super().redirect_request(req, fp, code, msg, headers, newurl) if public_host(host) else None


class GitHub:
    def __init__(self, token, repo):
        self.token, self.repo = token, repo

    def call(self, method, path, body=None):
        url = path if path.startswith("http") else f"{API}{path}"
        req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode())
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        req.add_header("User-Agent", "copy-desk")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return json.loads(raw) if raw else None

    def exists(self, n, _cache={}):
        if n not in _cache:
            try:
                self.call("GET", f"/repos/{self.repo}/issues/{n}")
                _cache[n] = True
            except urllib.error.HTTPError as e:
                _cache[n] = False if e.code in (404, 410) else None
            except (urllib.error.URLError, OSError):
                _cache[n] = None
        return _cache[n]

    def link_status(self, url, _cache={}):
        """HTTP status of a link, or None when it can't be told for sure. Links GitHub would only show to a
        signed-in person (other repos of this owner may be private), claude.ai pages and example hosts are skipped."""
        if url in _cache:
            return _cache[url]
        host = re.sub(r"^https?://", "", url).split("/")[0].lower()
        owner = self.repo.split("/")[0].lower()
        path = re.sub(r"^https?://[^/]+", "", url)
        st = None
        if host in ("claude.ai", "claude.com", "example.com", "www.example.com") or not public_host(host):
            pass
        elif host == "github.com" and path.lower().startswith(f"/{owner}/") and \
                not path.lower().startswith(f"/{self.repo.lower()}/") and path.lower() != f"/{self.repo.lower()}":
            pass
        else:
            for method in ("HEAD", "GET"):
                try:
                    req = urllib.request.Request(url, method=method, headers={"User-Agent": "Mozilla/5.0 copy-desk"})
                    with urllib.request.build_opener(NoRedirect).open(req, timeout=15) as r:
                        st = r.status
                    break
                except urllib.error.HTTPError as e:
                    st = e.code
                    if e.code in (404, 410) and method == "HEAD":
                        continue  # some hosts answer HEAD wrong; ask once more with GET
                    break
                except (urllib.error.URLError, OSError, ValueError):
                    st = None
                    break
            if st not in (404, 410):
                st = st if st and st < 400 else None
        _cache[url] = st
        return st


def target(event_name, ev):
    """What changed: (kind, number, author, text, html_url, api_path, field, is_pr) or None."""
    if event_name == "issues":
        it = ev["issue"]
        return ("issue", it["number"], it["user"]["login"], it.get("body") or "", it["html_url"],
                it["url"], "body", False)
    if event_name == "pull_request":
        it = ev["pull_request"]
        return ("pull request", it["number"], it["user"]["login"], it.get("body") or "", it["html_url"],
                it["url"], "body", True)
    if event_name == "issue_comment":
        c = ev["comment"]
        return ("comment", ev["issue"]["number"], c["user"]["login"], c.get("body") or "", c["html_url"],
                c["url"], "body", False)
    if event_name == "pull_request_review":
        r = ev["review"]
        if not (r.get("body") or "").strip() and ev.get("action") != "edited":
            return None  # an emptied review still runs, so its old flags get cleared
        n = ev["pull_request"]["number"]
        return ("review", n, r["user"]["login"], r["body"], r["html_url"],
                f"/repos/{os.environ.get('GITHUB_REPOSITORY')}/pulls/{n}/reviews/{r['id']}", "body", False)
    if event_name == "pull_request_review_comment":
        c = ev["comment"]
        return ("review comment", ev["pull_request"]["number"], c["user"]["login"], c.get("body") or "",
                c["html_url"], c["url"], "body", False)
    return None


def notes(gh, number):
    """Every Copy Desk note on this issue or PR, oldest first (two runs at once can each post one)."""
    out = []
    for page in range(1, 11):
        got = gh.call("GET", f"/repos/{gh.repo}/issues/{number}/comments?per_page=100&page={page}") or []
        out += [c for c in got if MARK in (c.get("body") or "") and c["user"]["login"] == "github-actions[bot]"]
        if len(got) < 100:
            break
    return sorted(out, key=lambda c: c["id"])


def note_state(c):
    m = STATE_RE.search(c.get("body") or "")
    try:
        got = json.loads(m.group(1)) if m else {}
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


def render(state):
    rows = []
    for v in state.values():
        for f in v["flags"]:
            rows.append(f"- [{v['label']}]({v['url']}): {f}")
    return (f"{MARK}\n**Copy Desk** (house rules, plain code, no AI) found {len(rows)} thing"
            f"{'' if len(rows) == 1 else 's'} to fix in our own words here:\n\n" + "\n".join(rows) +
            "\n\nFix the text and this note updates itself, then goes away. Doubled sign-offs, UK spellings and "
            "stray \"#N\" are fixed for you, no note needed.\n"
            f"<!-- copy-desk-state {json.dumps(state, separators=(',', ':'))} -->")


def update_note(gh, number, key, label, url, flags):
    """One note per issue or PR. If two runs at once each posted one, the oldest keeps both lists and the
    rest are deleted."""
    found = notes(gh, number)
    state = {}
    for c in found:
        state.update(note_state(c))
    if flags:
        state[key] = {"label": label, "url": url, "flags": flags}
    else:
        state.pop(key, None)
    keep, extra = (found[0], found[1:]) if found else (None, [])
    if not state:
        for c in found:
            gh.call("DELETE", f"/repos/{gh.repo}/issues/comments/{c['id']}")
        if found:
            print("note: all clear, deleted")
        return
    body = render(state)
    if keep and keep["body"] != body:
        gh.call("PATCH", f"/repos/{gh.repo}/issues/comments/{keep['id']}", {"body": body})
        print("note: updated")
    elif not keep:
        gh.call("POST", f"/repos/{gh.repo}/issues/{number}/comments", {"body": body})
        print("note: posted")
    for c in extra:  # only after the merged list is saved, so a failed write loses nothing
        gh.call("DELETE", f"/repos/{gh.repo}/issues/comments/{c['id']}")
    if not keep:
        again = notes(gh, number)
        if len(again) > 1:  # another run posted at the same moment: fold into the oldest
            merged = {}
            for c in again:
                merged.update(note_state(c))
            gh.call("PATCH", f"/repos/{gh.repo}/issues/comments/{again[0]['id']}", {"body": render(merged)})
            for c in again[1:]:
                gh.call("DELETE", f"/repos/{gh.repo}/issues/comments/{c['id']}")
            print("note: folded a twin into one")


def fix_live(gh, api_path, put, exists):
    """Fix the text as it is NOW, not as the event saw it: read it, fix it, read it again just before writing,
    and start over if it moved. That shrinks the window where an author's newer edit could be overwritten to one
    request (GitHub has no conditional edit). Returns (text, fixed)."""
    for _ in range(3):
        cur = (gh.call("GET", api_path) or {}).get("body") or ""
        new, fixed = clean(cur, exists, gh.repo)
        if not fixed:
            return cur, {}
        if ((gh.call("GET", api_path) or {}).get("body") or "") != cur:
            continue
        gh.call("PUT" if put else "PATCH", api_path, {"body": new})
        return new, fixed
    print("text kept changing under us; left it for the next edit's run")
    return cur, {}


def ledger_add(gh, rows, now):
    """Append rows to caught.jsonl on the orphan copy-desk branch (made on first use). A race with another run
    just retries."""
    import base64
    path = f"/repos/{gh.repo}/contents/{LEDGER_FILE}"
    for _ in range(5):
        try:
            try:
                cur = gh.call("GET", f"{path}?ref={LEDGER_BRANCH}")
                old, sha = base64.b64decode(cur["content"]).decode("utf-8"), cur["sha"]
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                old, sha = "", None
                try:
                    gh.call("GET", f"/repos/{gh.repo}/branches/{LEDGER_BRANCH}")
                except urllib.error.HTTPError as e2:
                    if e2.code != 404:
                        raise
                    tree = gh.call("POST", f"/repos/{gh.repo}/git/trees", {"tree": [
                        {"path": "README.md", "mode": "100644", "type": "blob",
                         "content": "# Copy Desk ledger\n\nOne line per slip Copy Desk fixed in our own words "
                                    "(.github/copy_desk.py). Written by the robot; the Machine Room counts it.\n"}]})
                    com = gh.call("POST", f"/repos/{gh.repo}/git/commits",
                                  {"message": "Copy Desk ledger", "tree": tree["sha"], "parents": []})
                    gh.call("POST", f"/repos/{gh.repo}/git/refs",
                            {"ref": f"refs/heads/{LEDGER_BRANCH}", "sha": com["sha"]})
            cutoff = now - timedelta(days=1)
            fresh = []
            recent = set()
            for ln in old.splitlines():
                try:
                    o = json.loads(ln)
                except ValueError:
                    continue
                if o.get("at", "") >= f"{cutoff:%Y-%m-%dT%H:%M:%SZ}":
                    recent.add((o.get("url"), o.get("kind")))
            for r in rows:  # the same text fixed again within a day (a bot rewriting its note) counts once
                if (r["url"], r["kind"]) not in recent:
                    fresh.append(json.dumps(r, separators=(",", ":")))
            if not fresh:
                return
            new = old + "".join(x + "\n" for x in fresh)
            body = {"message": f"Copy Desk: {len(fresh)} fixed", "branch": LEDGER_BRANCH,
                    "content": base64.b64encode(new.encode("utf-8")).decode()}
            if sha:
                body["sha"] = sha
            gh.call("PUT", path, body)
            print(f"ledger: +{len(fresh)}")
            return
        except urllib.error.HTTPError as e:
            if e.code not in (409, 422):
                print(f"ledger: couldn't write ({e.code})")
                return
    print("ledger: gave up after 5 tries")


def run_event():
    name = os.environ["GITHUB_EVENT_NAME"]
    ev = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    if ev.get("action") == "deleted":
        return 0
    t = target(name, ev)
    if not t:
        print("nothing to read")
        return 0
    kind, number, author, text, url, api_path, field, is_pr = t
    if author not in OWNERS:
        print(f"{author} isn't CH or one of his bots: hands off")
        return 0
    if MARK in text:
        return 0
    gh = GitHub(os.environ.get("GITHUB_TOKEN"), os.environ["GITHUB_REPOSITORY"])
    now = datetime.now(timezone.utc)
    try:
        new, fixed = fix_live(gh, api_path, name == "pull_request_review", gh.exists)
    except urllib.error.HTTPError as e:
        if e.code != 403:
            raise
        # events on a fork's pull request (e.g. CH reviewing it) only get a read-only token: nothing to do
        print("read-only token here (a fork's pull request?): can't fix or note, leaving it")
        return 0
    if fixed:
        print("fixed:", fixed)
        ledger_add(gh, [{"at": f"{now:%Y-%m-%dT%H:%M:%SZ}", "kind": k, "n": v, "url": url, "author": author}
                        for k, v in fixed.items()], now)
    owner = gh.repo.split("/")[0]
    flags = find_flags(new, is_pr=is_pr and author in (owner, "claude[bot]") and
                       not (ev.get("pull_request") or {}).get("draft"), links=gh.link_status)
    key = f"{kind}:{url.rsplit('#', 1)[-1] if '#' in url else number}"
    label = {"pull request": "PR description", "issue": "issue text"}.get(kind, kind)
    try:
        update_note(gh, number, key, label, url, flags)
    except urllib.error.HTTPError as e:
        if e.code != 403:
            raise
        print("read-only token here: couldn't keep the note")
    return 0


def main(argv):
    if argv[:1] == ["event"]:
        return run_event()
    if len(argv) == 2 and argv[0] == "check":
        text = Path(argv[1]).read_text(encoding="utf-8")
        new, fixed = clean(text)
        sys.stdout.write(new)
        print("\n---\nfixed:", fixed or "nothing", "\nflags:", find_flags(new, is_pr=True) or "none")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
