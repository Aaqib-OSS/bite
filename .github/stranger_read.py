"""The stranger read, the parts a script can do: checks the words a pull request ADDS to pages strangers read.

CH 12-13, after a slow line-by-line read found 30 problems and then 30 more: "surely there are more issues hiding
elsewhere and also in plain sight". People still do the slow read (headings next to the right thing, order, links
that keep their promise). This catches the mechanical part on every pull request, so it can't pile up again:

  - UK spellings (the projects write US English)
  - in-house words a stranger can't know ("seat", "shelf", "doorbell"...)
  - promises about robots that were switched off (the phrases are listed in .github/stranger-read.json)
  - "N languages" that doesn't match the translations in docs/i18n/
  - a picture with no alt text

Only lines this pull request adds are read, so older text never blocks anyone. Allow a word on purpose with
"allow" in .github/stranger-read.json, and leave out a page made from other people's words with "skip". Plain code, no AI, no key, no network.

  python .github/stranger_read.py BASE_SHA        # read what HEAD adds on top of BASE_SHA
  python .github/stranger_read.py --selftest
"""
import json
import re
import subprocess
import sys
from pathlib import Path

# The files strangers read. Robot docs (bot/, .github/ except the issue forms), changelogs, release notes and
# translations are left out: they are either written for the maintainer or translated from a page that's checked.
READ = re.compile(r"(\.md|\.html|ISSUE_TEMPLATE/.+\.ya?ml|pull_request_template\.md)$")
SKIP = re.compile(r"(^|/)(CHANGELOG\.md|CLAUDE\.md|releases/|evidence/|notes/|i18n/|bot/|team/|node_modules/)|^\.github/(?!ISSUE_TEMPLATE/|pull_request_template)")

UK = {"colour": "color", "colours": "colors", "coloured": "colored", "behaviour": "behavior", "honour": "honor",
      "favourite": "favorite", "organise": "organize", "organised": "organized", "recognise": "recognize",
      "realise": "realize", "realised": "realized", "analyse": "analyze", "analysed": "analyzed", "maths": "math",
      "centre": "center", "licence": "license", "programme": "program", "whilst": "while", "catalogue": "catalog",
      "grey": "gray", "travelling": "traveling", "cancelled": "canceled", "labelled": "labeled",
      "modelling": "modeling", "optimise": "optimize", "optimised": "optimized", "summarise": "summarize",
      "neighbour": "neighbor", "defence": "defense", "artefact": "artifact", "judgement": "judgment"}

# The same list the robots' own posts are checked against (.github/team.py, CH 12-11 "stop using cute words").
JARGON = ("overseer", "seat", "seats", "shelf", "doorbell", "night shift", "front desk", "copy desk",
          "robot room", "fast lane", "open doors")

WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")
CODE = re.compile(r"`[^`]*`|https?://\S+|<[^>]+>|\]\([^)]*\)")
LANGS = re.compile(r"\b(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d+)\s+languages\b", re.I)
NUM = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
IMG_MD = re.compile(r"!\[\s*\]\(")
IMG_HTML = re.compile(r"<img\b(?![^>]*\balt=)[^>]*>", re.I)


def config(root):
    p = Path(root) / ".github" / "stranger-read.json"
    cfg = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    return {"allow": [a.lower() for a in cfg.get("allow", [])], "retired": cfg.get("retired", []),
            "skip": cfg.get("skip", [])}


def languages(root):
    """How many languages the README is in: English plus each docs/i18n/README.<code>.md."""
    return 1 + len(list((Path(root) / "docs" / "i18n").glob("README.*.md")))


# A line of script or style inside a page: code, not words a stranger reads.
SCRIPT = re.compile(r"//|/\*|=>|\b(const|let|var|function|return)\b|[{};]\s*$")


def problems(path, line, cfg, langs):
    """What a stranger would trip on in one added line."""
    out, low = [], line.lower()
    if path.endswith(".html") and SCRIPT.search(CODE.sub(" ", line)):
        return out
    prose = CODE.sub(" ", line)
    for w in WORD.findall(prose):
        if w.lower() in UK and w.lower() not in cfg["allow"]:
            out.append(f'US English: "{w}" is "{UK[w.lower()]}"')
    plain = " " + re.sub(r"[^a-z' ]+", " | ", CODE.sub(" | ", low)) + " "  # punctuation breaks a phrase
    for j in JARGON:
        if f" {j} " in plain and j not in cfg["allow"]:
            out.append(f'in-house word "{j}": say what it does in plain words')
    for phrase in cfg["retired"]:
        if phrase["text"].lower() in low:
            out.append(f'promises something that was switched off: "{phrase["text"]}" ({phrase["why"]})')
    for m in LANGS.finditer(prose):
        n = m.group(1).lower()
        n = int(n) if n.isdigit() else NUM.get(n)
        if langs > 1 and n is not None and "readme" in low and n != langs and n != langs - 1:
            out.append(f'says "{m.group(0)}", but the README is in {langs} languages (English + docs/i18n/)')
    if IMG_MD.search(line) or IMG_HTML.search(line):
        out.append("a picture with no alt text: say what it shows")
    return out


def added_lines(base, root="."):
    """(path, line number, text) for every line the pull request adds to a page strangers read."""
    diff = subprocess.run(["git", "diff", "--unified=0", "--no-color", base, "HEAD"], cwd=root,
                          capture_output=True, text=True, encoding="utf-8", check=True).stdout
    path, n = None, 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            p = raw[6:] if raw.startswith("+++ b/") else None
            path = p if p and READ.search(p) and not SKIP.search(p) else None
        elif raw.startswith("@@"):
            n = int(re.search(r"\+(\d+)", raw).group(1))
        elif path and raw.startswith("+"):
            yield path, n, raw[1:]
            n += 1


def read(base, root="."):
    cfg, langs = config(root), languages(root)
    return [(p, n, msg) for p, n, text in added_lines(base, root) if p not in cfg["skip"]
            for msg in problems(p, text, cfg, langs)]


def selftest():
    cfg = {"allow": [], "retired": [{"text": "PR desk note", "why": "the PR desk is muted"}]}
    say = lambda s, langs=8: problems("README.md", s, cfg, langs)  # noqa: E731
    assert say("No maths degree needed.") == ['US English: "maths" is "math"']
    assert say("Run `colour.py` or see https://x.org/colour") == []  # code and links are left alone
    assert say("The org chart's seat lights up.")[0].startswith('in-house word "seat"')
    assert say("Read the PR desk note first.")[0].startswith("promises something that was switched off")
    assert say("Bite's README is in six languages.")[0].startswith('says "six languages"')
    assert say("Bite's README is in eight languages.") == []
    assert say('<img src="a.png">') == ["a picture with no alt text: say what it shows"]
    assert say('<img src="a.png" alt="A cat">') == [] and say("![](a.png)") != []
    assert say("A plain, clear sentence.") == []
    assert say("the robot. Room for more") == []  # punctuation between words is not the phrase "robot room"
    assert problems("room/index.html", "  // every seat lights up", cfg, 8) == []  # script inside a page
    assert problems("a.html", '<td><a href="https://x.org">The colour</a></td>', cfg, 8) != []  # a link isn't script
    print("stranger_read selftest: ok")


def main(argv):
    if argv[1:] == ["--selftest"]:
        selftest()
        return 0
    if len(argv) != 2:
        print(__doc__)
        return 2
    found = read(argv[1])
    for p, n, msg in found:
        print(f"::error file={p},line={n}::{msg}")
        print(f"{p}:{n}: {msg}")
    print(f"stranger read: {len(found)} problem{'' if len(found) == 1 else 's'} in the lines this pull request adds")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
