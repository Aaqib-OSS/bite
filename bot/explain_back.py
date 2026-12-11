"""How a newcomer reads it (was "Explain it back"): a stranger's first read of the pages a pull request changes, by the local model on CH's PC.

The ship gate (.github/workflows/ship-gate.yml in each repo) opens the repo's pages in a real browser and leaves
their text on the repo's gate-shots branch (pr-N/text.json). This job keeps only the pages whose file the pull
request really changed (the gate's .github/ship-gate.json says which file each page is), and reads each one the way
a stranger would, with no idea what the pull request meant, paying most attention to the part the pull request added.
Then, separately, it compares the stranger's read of those new parts with what the pull request says it wanted.
A pull request that changes no page gets no section at all.

The answer is short (CH 12-10: "so long lol"): one line on top, the detail folded in a <details>, at most three
confusing points in the model's own words (a line copied off the page isn't an explanation, so it's dropped), and
only jargon that really is on the page (a 20B model makes things up).
It speaks only when there's a real problem (CH 12-11, connabyss PR 110: it graded a one-word fix "isn't clear yet"
and cut a sentence off with "...."): a page a stranger finds unclear AND a reason in plain words (a confusing point
or a word that's really on the page), or a changed part that doesn't get the pull request's point across at all.
Small text fixes (under SMALL characters added to the pages) get nothing, and no sentence is ever cut short: a
point too long to show whole is left out, never trimmed.
Free: LM Studio only, no key. Off switch: a file named EXPLAIN_BACK_OFF next to this one, or jobs.explain_back false.
Which repos: explain_back_repos in night_clerk.json (the app must be installed there).

  python explain_back.py <text.json>     print the stranger's read of a local text.json (needs LM Studio)
"""

import json
import posixpath
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
OFF = "EXPLAIN_BACK_OFF"
MARK = "<!-- night-clerk:explain-back -->"
RAW = "https://raw.githubusercontent.com/{repo}/gate-shots/pr-{n}/text.json"
GATE_CFG = "https://raw.githubusercontent.com/{repo}/{sha}/.github/ship-gate.json"
PAGE_CHARS = 9000  # per page: well inside gpt-oss 20B's 16k context, with room to answer
NEW_CHARS = 2500   # of that, the part the pull request added
MAX_CONFUSING = 3  # in the whole section, not per page
MAX_JARGON = 5
SMALL = 120        # characters the pull request added to its pages; less is a small fix, nothing to grade

READ_SYSTEM = (
    "You are a smart person who does not code, seeing this web page for the very first time. You only see its text "
    "(and the descriptions of its pictures). You are also shown the part of the page that was just added or "
    "rewritten. In one or two plain sentences, say what you think that new part tells you or asks you to do. List "
    "words a normal person would not understand (jargon, insider names, unexplained numbers), quoted exactly as they "
    "appear on the page, new part first. For anything that confused you, write one full sentence in your own words "
    "saying what confused you and why; never just copy a line from the page. Only the three things that would "
    "confuse a stranger most. Be honest: if it is unclear, say so."
)
READ_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["new_part", "jargon", "confusing", "clear"],
    "properties": {
        "new_part": {"type": "string"},
        "jargon": {"type": "array", "items": {"type": "string"}},
        "confusing": {"type": "array", "items": {"type": "string"}},
        "clear": {"type": "boolean"},
    },
}
MATCH_SYSTEM = (
    "An author changed some web pages. A stranger read only the parts that changed, without knowing what the author "
    "meant. Compare the stranger's read of those changed parts with what the author says the change is for. Judge "
    "only the changed parts: the rest of the page is not part of this change. Answer yes if the stranger got the "
    "point, partly if they missed something important, no if they got it wrong. Name in one short sentence what a "
    "stranger still won't get."
)
MATCH_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["match", "missing"],
    "properties": {"match": {"type": "string", "enum": ["yes", "partly", "no"]}, "missing": {"type": "string"}},
}


def fetch(repo, n, opener=urllib.request.urlopen):
    """The gate's text.json for this pull request, or None (no gate run yet, or not a page change)."""
    try:
        with opener(RAW.format(repo=repo, n=n), timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None


def page_files(repo, sha, opener=urllib.request.urlopen):
    """{page name: its file} from the gate's .github/ship-gate.json at this commit, or None if it can't be read."""
    try:
        with opener(GATE_CFG.format(repo=repo, sha=sha), timeout=30) as r:
            cfg = json.loads(r.read().decode("utf-8"))
        # the gate renders html first when a page names both (.github/ship-gate/gate.py)
        return {p["name"]: posixpath.normpath(p.get("html") or p.get("markdown")).lstrip("/")
                for p in cfg.get("pages", []) if p.get("name") and (p.get("html") or p.get("markdown"))}
    except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def added_text(patch):
    """The lines a diff adds, as plain words (markup stripped). '' when GitHub left the patch out (too big)."""
    out = []
    for line in str(patch or "").splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            t = re.sub(r"<[^>]*>", " ", line[1:])
            t = re.sub(r"[#*_`>|\[\]]+|\]\([^)]*\)", " ", t)
            t = " ".join(t.split())
            if t:
                out.append(t)
    return "\n".join(out)[:NEW_CHARS]


def changed_pages(clerk, repo, n, sha, opener=urllib.request.urlopen):
    """{page name: what the pull request added to it} for the pages it changed, or None when that can't be told."""
    files = page_files(repo, sha, opener)
    if files is None:
        return None
    patches = {f["filename"]: f.get("patch", "") for f in clerk.gh.pages(f"/repos/{repo}/pulls/{n}/files")}
    return {name: added_text(patches[path]) for name, path in files.items() if path in patches}


def page_prompt(name, text, new=""):
    """What a stranger sees of one page, phone first (that's where most strangers are), new part up top."""
    t = text.get("phone") or text.get("desktop") or {}
    pics = "; ".join(i.get("alt", "") for i in t.get("images", []) if i.get("alt")) or "(none described)"
    new = new or "(too big to show here: read the whole page)"
    body = (f"Page title: {t.get('title', '')}\nHeadings: {' | '.join(t.get('headings', []))}\n"
            f"Pictures: {pics}\n\nThe part that was just added or rewritten:\n{new}\n\n"
            f"The whole page, for context:\n{t.get('all_text', '')}")
    return f"Page '{name}'.\n{body}"[:PAGE_CHARS]


def page_hay(text):
    return " ".join(str(v.get("all_text", "")) + " " + str(v.get("first_screen_text", "")) + " " + str(v.get("title", ""))
                    for v in text.values() if isinstance(v, dict)).lower()


def real_words(words, text):
    """Only the words that really are on the page: a model that invents jargon gets no say."""
    hay = page_hay(text)
    seen, out = set(), []
    for w in words or []:
        w = " ".join(str(w).split()).strip(" \"'`")
        if 1 < len(w) <= 60 and w.lower() in hay and w.lower() not in seen:
            seen.add(w.lower())
            out.append(w)
    return out[:MAX_JARGON]


def explained(points, text):
    """Confusing points the model put in its own words: a short scrap or a line copied off the page says nothing."""
    hay = " ".join(page_hay(text).split())
    out = []
    for c in points or []:
        c = " ".join(str(c).split()).strip(" \"'`")
        bare = c.lower().rstrip(".…").strip()
        if len(c.split()) < 6 or bare in hay or c.endswith(("...", "…")) \
                or re.search(r"[a-z]+_[a-z]+_[a-z]+|'\s*:\s*\[", c):  # the model's own field names leaking out
            continue
        out.append(c)
    return out


def whole(clean, text, limit):
    """The text whole, or cut after its last full sentence that fits, or nothing: never a sentence cut short."""
    t = clean(text, 100000)
    if len(t) <= limit:
        return t
    cut = max(t.rfind(". ", 0, limit), t.rfind("? ", 0, limit), t.rfind("! ", 0, limit))
    return t[:cut + 1] if cut > 0 else ""


def worth_saying(reads, match):
    """Only a real problem earns a comment: an unclear page with a plain reason, or a point that doesn't get across."""
    return any(not r["clear"] and (r["confusing"] or r["jargon"]) for r in reads.values()) or \
        bool(match and match["match"] == "no")


def body(sha, reads, match, clean):
    names = list(reads)
    unclear = [n for n in names if not reads[n]["clear"]]
    pages = ", ".join(f"**{clean(n, 60)}**" for n in names)
    head = f"{pages} reads clear" if not unclear else \
        f"{', '.join(f'**{clean(n, 60)}**' for n in unclear)} could trip up a newcomer"
    if match:
        if match["match"] == "yes":
            head += ", and the changed part says what this pull request says it's for."
        else:
            missing = whole(clean, match["missing"], 200)
            head += ("; the changed part only partly gets" if match["match"] == "partly" else
                     "; the changed part doesn't get") + " across what this pull request is for." + \
                (f" A stranger would miss: {missing.rstrip('.')}." if missing else "")
    else:
        head += "."
    lines = [MARK, f"**How a newcomer reads it** · `{sha[:7]}`: {head}", "",
             "<details><summary>What a newcomer got from the changed page"
             f"{'s' if len(names) > 1 else ''} (local AI on the maintainer's PC; it can be wrong)</summary>", ""]
    left, words = MAX_CONFUSING, MAX_JARGON  # both limits are for the whole section, not per page
    for name, r in reads.items():
        lines.append(f"**{clean(name, 60)}**: {'clear' if r['clear'] else 'could trip up a newcomer'}")
        new = whole(clean, r["new_part"], 240)
        if new:
            lines.append(f"- The new part, as a newcomer reads it: {new}")
        if r["jargon"][:words]:
            lines.append("- Words that would lose a normal person: "
                         + ", ".join(f"`{clean(w, 40)}`" for w in r["jargon"][:words]))
        words -= min(words, len(r["jargon"]))
        shown = [w for w in (whole(clean, c, 200) for c in r["confusing"]) if w][:left]
        lines += [f"- Confusing: {c}" for c in shown]
        left -= len(shown)
        lines.append("")
    lines.append("</details>")
    return "\n".join(lines)


def explain(brain, text, title, intro, changed=None):
    """changed: {page: what the pull request added}; pages not in it are skipped. None reads every page."""
    reads = {}
    for name, t in text["pages"].items():
        if changed is not None and name not in changed:
            continue  # this pull request didn't touch it: a read of it says nothing about this change
        if t.get("error") or not (t.get("phone") or t.get("desktop")):
            continue  # the gate couldn't look at this page, so a read of nothing would be made up (tried next pass)
        a = brain.local(READ_SYSTEM, page_prompt(name, t, (changed or {}).get(name, "")), READ_SCHEMA)
        if not a or not str(a.get("new_part", "")).strip():
            continue
        reads[name] = {"new_part": a["new_part"], "jargon": real_words(a.get("jargon"), t),
                       "confusing": explained(a.get("confusing"), t), "clear": bool(a.get("clear"))}
    match = None
    if reads:
        summary = "\n".join(f"{n}: the new part {r['new_part']}" for n, r in reads.items())
        a = brain.local(MATCH_SYSTEM, f"The author says:\n{title}\n{intro[:1500]}\n\nThe stranger read:\n{summary}",
                        MATCH_SCHEMA)
        if a and a.get("match") in ("yes", "partly", "no"):
            match = a
    return reads, match


def clear_card(clerk, repo, n, key):
    """Take an earlier read off the pull request, if there is one. False when GitHub didn't answer."""
    try:
        comments = clerk.gh.pages(f"/repos/{repo}/issues/{n}/comments")
        if clerk.card_of(comments, MARK)[1].get(MARK):
            clerk.post_or_edit(repo, n, "", mark=MARK, comments=comments)
    except (OSError, ValueError) as e:
        clerk.log(f"~ explain-back: couldn't clear the old read on {key} ({e}); next pass")
        return False
    return True


def run(clerk, repo, opener=urllib.request.urlopen, clean=None):
    if (HERE / OFF).exists() or repo not in clerk.cfg.get("explain_back_repos", []):
        return
    clean = clean or (lambda t, limit=600: " ".join(str(t).split())[:limit])
    if not clerk.brain.local_up():
        clerk.log("~ explain-back: LM Studio isn't answering; next pass")
        return
    done = clerk.state.setdefault("explain_back", {})
    for pr in clerk.gh.pages(f"/repos/{repo}/pulls?state=open"):
        n, sha = pr["number"], pr["head"]["sha"]
        key = f"{repo}#{n}"
        if pr.get("draft") or done.get(key) == sha or pr["head"]["repo"] is None \
                or pr["head"]["repo"]["full_name"] != repo:  # the gate only publishes text for same-repo branches
            continue
        text = fetch(repo, n, opener)
        if not text or text.get("head_sha") != sha or not text.get("pages"):
            continue  # the gate hasn't looked at this commit yet (or the pull request changes no page)
        changed = changed_pages(clerk, repo, n, sha, opener)
        if changed is None:
            clerk.log(f"~ explain-back: couldn't tell which pages {key} changes; next pass")
            continue
        added = sum(len(v) for p, v in changed.items() if p in text["pages"])
        if not any(p in changed for p in text["pages"]) or added < SMALL:
            # it touches no page a stranger reads (an image or the gate's own files), or only fixes a few words:
            # nothing to say, and a read left from an earlier commit comes off (a failed edit is tried next pass)
            if clear_card(clerk, repo, n, key):
                done[key] = sha
            continue
        intro = re.sub(r"<!--.*?-->", "", pr.get("body") or "", flags=re.S)
        reads, match = explain(clerk.brain, text, pr.get("title", ""), intro, changed)
        if not reads:
            clerk.log(f"~ explain-back: no usable answer for {key}; next pass")
            continue
        complete = len(reads) == sum(p in changed for p in text["pages"]) and match
        if not worth_saying(reads, match):  # reads fine: a second robot voice on the PR says nothing new
            if clear_card(clerk, repo, n, key) and complete:
                done[key] = sha
            clerk.log(f"explain-back: {key} at {sha[:7]} reads fine, nothing posted")
            continue
        clerk.post_or_edit(repo, n, body(sha, reads, match, clean), mark=MARK)
        if complete:  # a page or the comparison that came back empty gets another try
            done[key] = sha
        clerk.log(f"explain-back: {key} at {sha[:7]}: " + ", ".join(
            f"{p} {'clear' if r['clear'] else 'unclear'}" for p, r in reads.items()))


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    import night_clerk as nc

    brain = nc.Brain(nc.load_config(HERE / "night_clerk.json"))
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    r, m = explain(brain, data, "", "")
    print(body(data.get("head_sha", "0000000"), r, m, nc.clean))
