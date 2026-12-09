"""Explain it back: a stranger's first read of every page a pull request changes, by the local model on CH's PC.

The ship gate (.github/workflows/ship-gate.yml in each repo) opens the changed pages in a real browser and leaves
their text on the repo's gate-shots branch (pr-N/text.json). This job reads that text the way a stranger would, with
no idea what the pull request meant: what is this page, what should I do here, which words would lose a normal
person? Then, separately, it compares that blind read with what the pull request says it wanted. If the two don't
match, the page isn't clear yet. The answer goes in Night Clerk's one comment on the pull request.

Words the model calls jargon are kept only if they really are on the page (a 20B model makes things up).
Free: LM Studio only, no key. Off switch: a file named EXPLAIN_BACK_OFF next to this one, or jobs.explain_back false.
Which repos: explain_back_repos in night_clerk.json (the app must be installed there).

  python explain_back.py <text.json>     print the stranger's read of a local text.json (needs LM Studio)
"""

import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
OFF = "EXPLAIN_BACK_OFF"
MARK = "<!-- night-clerk:explain-back -->"
RAW = "https://raw.githubusercontent.com/{repo}/gate-shots/pr-{n}/text.json"
PAGE_CHARS = 9000  # per page: well inside gpt-oss 20B's 16k context, with room to answer

READ_SYSTEM = (
    "You are a smart person who does not code, seeing this web page for the very first time. You only see its text "
    "(and the descriptions of its pictures). Say plainly what you think the page is and what it wants you to do. "
    "List words or phrases a normal person would not understand (jargon, insider names, unexplained numbers) and "
    "anything that confused you. Quote words exactly as they appear on the page. Be honest: if it is unclear, say so."
)
READ_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["what_it_is", "what_to_do", "jargon", "confusing", "clear"],
    "properties": {
        "what_it_is": {"type": "string"},
        "what_to_do": {"type": "string"},
        "jargon": {"type": "array", "items": {"type": "string"}},
        "confusing": {"type": "array", "items": {"type": "string"}},
        "clear": {"type": "boolean"},
    },
}
MATCH_SYSTEM = (
    "A stranger read some web pages without knowing what their author meant. Compare the stranger's read with what "
    "the author says the change is for. Answer yes if the stranger got the point, partly if they missed something "
    "important, no if they got it wrong. Name in one sentence what a stranger still won't get."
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


def page_prompt(name, text):
    """What a stranger sees of one page, phone first (that's where most strangers are)."""
    t = text.get("phone") or text.get("desktop") or {}
    pics = "; ".join(i.get("alt", "") for i in t.get("images", []) if i.get("alt")) or "(none described)"
    rest = t.get("all_text", "")
    body = (f"Page title: {t.get('title', '')}\nHeadings: {' | '.join(t.get('headings', []))}\n"
            f"Pictures: {pics}\n\nWhat fits on the first phone screen:\n{t.get('first_screen_text', '')}\n\n"
            f"The whole page:\n{rest}")
    return f"Page '{name}'.\n{body}"[:PAGE_CHARS]


def real_words(words, text):
    """Only the words that really are on the page: a model that invents jargon gets no say."""
    hay = " ".join(str(v.get("all_text", "")) + " " + str(v.get("first_screen_text", "")) + " " + str(v.get("title", ""))
                   for v in text.values()).lower()
    seen, out = set(), []
    for w in words or []:
        w = " ".join(str(w).split()).strip(" \"'`")
        if 1 < len(w) <= 60 and w.lower() in hay and w.lower() not in seen:
            seen.add(w.lower())
            out.append(w)
    return out[:8]


def body(sha, reads, match, clean):
    lines = [MARK, f"**Explain it back** (a stranger's first read, by the local AI on the maintainer's PC; it can be "
             f"wrong) · `{sha[:7]}`", ""]
    for name, r in reads.items():
        lines.append(f"**{clean(name, 60)}**: {'clear' if r['clear'] else 'not clear yet'}")
        lines.append(f"- What it thinks this is: {clean(r['what_it_is'], 300)}")
        lines.append(f"- What it thinks you should do: {clean(r['what_to_do'], 300)}")
        if r["jargon"]:
            lines.append("- Words that would lose a normal person: " + ", ".join(f"`{clean(w, 60)}`" for w in r["jargon"]))
        for c in r["confusing"][:3]:
            lines.append(f"- Confusing: {clean(c, 200)}")
        lines.append("")
    if match:
        verdict = {"yes": "matches", "partly": "partly matches", "no": "does not match"}[match["match"]]
        lines.append(f"Compared with what this pull request says it's for: **{verdict}**."
                     + (f" Still missing: {clean(match['missing'], 300)}" if match["match"] != "yes" else ""))
    return "\n".join(lines).rstrip()


def explain(brain, text, title, intro):
    reads = {}
    for name, t in text["pages"].items():
        if t.get("error") or not (t.get("phone") or t.get("desktop")):
            continue  # the gate couldn't look at this page, so a read of nothing would be made up (tried next pass)
        a = brain.local(READ_SYSTEM, page_prompt(name, t), READ_SCHEMA)
        if not a or not str(a.get("what_it_is", "")).strip():
            continue
        reads[name] = {"what_it_is": a["what_it_is"], "what_to_do": a.get("what_to_do", ""),
                       "jargon": real_words(a.get("jargon"), t), "confusing": [str(c) for c in a.get("confusing", [])
                                                                               if str(c).strip()],
                       "clear": bool(a.get("clear"))}
    match = None
    if reads:
        summary = "\n".join(f"{n}: it is {r['what_it_is']} / do: {r['what_to_do']}" for n, r in reads.items())
        a = brain.local(MATCH_SYSTEM, f"The author says:\n{title}\n{intro[:1500]}\n\nThe stranger read:\n{summary}",
                        MATCH_SCHEMA)
        if a and a.get("match") in ("yes", "partly", "no"):
            match = a
    return reads, match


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
        intro = re.sub(r"<!--.*?-->", "", pr.get("body") or "", flags=re.S)
        reads, match = explain(clerk.brain, text, pr.get("title", ""), intro)
        if not reads:
            clerk.log(f"~ explain-back: no usable answer for {key}; next pass")
            continue
        clerk.post_or_edit(repo, n, body(sha, reads, match, clean), mark=MARK)
        if len(reads) == len(text["pages"]) and match:  # a page or the comparison that came back empty gets
            done[key] = sha                               # another try next pass
        clerk.log(f"explain-back: {key} at {sha[:7]}: " + ", ".join(
            f"{p} {'clear' if r['clear'] else 'unclear'}" for p, r in reads.items()))


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    import night_clerk as nc

    brain = nc.Brain(nc.load_config(HERE / "night_clerk.json"))
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    r, m = explain(brain, data, "", "")
    print(body(data.get("head_sha", "0000000"), r, m, nc.clean))
