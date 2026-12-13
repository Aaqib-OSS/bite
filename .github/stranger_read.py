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
# "in 8 languages" counts English too; "translated into 7 languages" and "7 other/more languages" don't.
LANGS = re.compile(r"\b(translated\s+into\s+)?(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d+)"
                   r"\s+(other\s+|more\s+)?languages\b", re.I)
NUM = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
IMG_MD = re.compile(r"!\[\s*\]\(")
IMG_HTML = re.compile(r"<img\b([^>]*)>", re.I)


def no_alt(m):
    """True when an <img> tag has no alt attribute. alt = "x" counts; data-alt and src="?alt=x" don't."""
    attrs = re.sub(r"\"[^\"]*\"|'[^']*'", '""', m.group(1))  # look at attribute names, not values
    return not re.search(r"(?:^|\s)alt\s*=", attrs, re.I)


def config(root):
    p = Path(root) / ".github" / "stranger-read.json"
    cfg = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    return {"allow": [a.lower() for a in cfg.get("allow", [])], "retired": cfg.get("retired", []),
            "skip": cfg.get("skip", [])}


def languages(root):
    """How many languages the README is in: English plus each docs/i18n/README.<code>.md."""
    return 1 + len(list((Path(root) / "docs" / "i18n").glob("README.*.md")))


# Code inside a page is not words a stranger reads: <script>/<style> in HTML, fenced blocks in Markdown.
SCRIPT_BLOCK = re.compile(r"<(script|style)\b[^>]*>.*?(</\1\s*>|\Z)", re.I | re.S)
FENCE = re.compile(r"^(?: {0,3}>)* {0,3}(`{3,}|~{3,})(.*)$")  # also inside a > quote


def mask(path, text):
    """The file's text with code blanked out, line for line, so line numbers still match the diff."""
    if path.endswith(".html"):
        return SCRIPT_BLOCK.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    if not path.endswith(".md"):
        return text
    out, fence = [], None
    for line in text.split("\n"):
        m = FENCE.match(line)
        if fence is None and m:
            fence = m.group(1)
            out.append("")
        elif fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not m.group(2).strip():
                fence = None
            out.append("")
        else:
            out.append(line)
    return "\n".join(out)


def unquote(p):
    """git writes an odd path as "a/caf\\303\\251.md": undo that quoting (and the tab after a path with a space)."""
    p = p.rstrip("\t")
    if not (len(p) >= 2 and p[0] == p[-1] == '"'):
        return p
    raw, i, body = bytearray(), 0, p[1:-1]
    esc = {"n": 10, "t": 9, '"': 34, "\\": 92, "a": 7, "b": 8, "f": 12, "r": 13, "v": 11}
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            if body[i + 1] in "01234567":
                raw.append(int(body[i + 1:i + 4], 8))
                i += 4
                continue
            raw.append(esc.get(body[i + 1], ord(body[i + 1])))
            i += 2
            continue
        raw += c.encode("utf-8")
        i += 1
    return raw.decode("utf-8", "replace")


def problems(path, line, cfg, langs):
    """What a stranger would trip on in one added line."""
    out, low = [], line.lower()
    prose = CODE.sub(" ", line)
    for w in WORD.findall(prose):
        if w.lower() in UK and w.lower() not in cfg["allow"]:
            out.append(f'US English: "{w}" is "{UK[w.lower()]}"')
    plain = " " + re.sub(r"[^a-z' ]+", " | ", CODE.sub(" | ", low)) + " "  # punctuation breaks a phrase
    for j in JARGON:
        if f" {j} " in plain and j not in cfg["allow"]:
            out.append(f'in-house word "{j}": say what it does in plain words')
    for phrase in cfg["retired"]:
        if phrase["text"].lower() in prose.lower():  # not inside `code`
            out.append(f'promises something that was switched off: "{phrase["text"]}" ({phrase["why"]})')
    for m in LANGS.finditer(re.sub(r"[*_]+", "", prose)):  # **6 languages** is still 6
        n = m.group(2).lower()
        n = int(n) if n.isdigit() else NUM.get(n)
        extra = bool(m.group(1) or m.group(3))  # counts the translations only, not English
        want = langs - 1 if extra else langs
        if langs > 1 and n is not None and n != want and "readme" in low:  # a README also counts programming languages
            what = f"{langs - 1} translations in docs/i18n/" if extra else f"{langs} languages (English + docs/i18n/)"
            out.append(f'says "{m.group(0)}", but the README has {what}')
    bare = re.sub(r"`[^`]*`", " ", line)  # a picture shown as code isn't a picture
    if IMG_MD.search(bare) or any(no_alt(m) for m in IMG_HTML.finditer(bare)):
        out.append("a picture with no alt text: say what it shows")
    return out


def added_lines(base, root="."):
    """(path, line number, text) for every line the pull request adds to a page strangers read."""
    diff = subprocess.run(["git", "-c", "core.quotePath=false", "diff", "--unified=0", "--no-color", base, "HEAD"],
                          cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          check=True).stdout  # a non-UTF-8 file elsewhere in the diff mustn't stop the read
    path, n, in_hunk, lines = None, 0, False, None
    for raw in diff.split("\n"):
        if raw.startswith("diff --git "):
            path, in_hunk = None, False
        elif not in_hunk and raw.startswith("+++ "):
            p = unquote(raw[4:])
            p = p[2:] if p.startswith("b/") else None  # "+++ /dev/null": the file was deleted
            path = p if p and READ.search(p) and not SKIP.search(p) else None
            lines = head_lines(path, root) if path else None
        elif raw.startswith("@@"):
            in_hunk = True
            n = int(re.search(r"\+(\d+)", raw).group(1))
        elif in_hunk and path and raw.startswith("+"):
            text = lines[n - 1] if lines is not None and n <= len(lines) else raw[1:]
            yield path, n, text
            n += 1


def head_lines(path, root="."):
    """The file as HEAD has it, with code blanked out (None if git can't show it)."""
    got = subprocess.run(["git", "show", f"HEAD:{path}"], cwd=root, capture_output=True)
    if got.returncode:
        return None
    return mask(path, got.stdout.decode("utf-8", "replace").replace("\r\n", "\n")).split("\n")


def split_images(path, lines, added):
    """<img> tags written across several lines that touch an added line (one-line tags are checked per line)."""
    text = re.sub(r"`[^`]*`", lambda m: re.sub(r"[^\n]", " ", m.group(0)), "\n".join(lines))
    for m in filter(no_alt, IMG_HTML.finditer(text)):
        first = text.count("\n", 0, m.start()) + 1
        last = first + m.group(0).count("\n")
        if last > first and any(first <= n <= last for n in added):
            yield path, first, "a picture with no alt text: say what it shows"


def read(base, root="."):
    cfg, langs = config(root), languages(root)
    rows = [(p, n, text) for p, n, text in added_lines(base, root) if p not in cfg["skip"]]
    found = [(p, n, msg) for p, n, text in rows for msg in problems(p, text, cfg, langs)]
    for path in dict.fromkeys(p for p, _, _ in rows):
        lines = head_lines(path, root)
        if lines is not None:
            found += list(split_images(path, lines, {n for p, n, _ in rows if p == path}))
    return found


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
    assert say("The README is translated into seven languages.") == [] and say("README: 7 other languages") == []
    assert say("The README is in seven languages.")[0].startswith('says "seven languages"')
    assert say("README, translated into eight languages")[0].endswith("7 translations in docs/i18n/")
    assert say('<img src="a.png" alt = "A cat">') == [] and say('<img data-alt="x" src="a.png">') != []
    page = "<p>let it run</p>\n<script>\nlet seat = 1; // colour\n</script>\n<style>.grey{}</style>\n<p>end</p>"
    assert mask("a.html", page).split("\n") == ["<p>let it run</p>", "", "", "", "", "<p>end</p>"]
    md = "Text\n```py\ncolour = 1\n~~~\n```\nAfter\n~~~\nmaths\n~~~"
    assert mask("a.md", md).split("\n") == ["Text", "", "", "", "", "After", "", "", ""]
    assert problems("a.html", "<p>Then let it return the colour</p>", cfg, 8) != []  # prose with let/return
    assert mask("a.md", "> ```\n> colour\n> ```\nafter").split("\n") == ["", "", "", "after"]  # quoted fence
    assert say("README, translated into **seven languages**.") == [] and say("README in **7 languages**.") != []
    assert say("Write `![](a.png)` or `<img src=a.png>`.") == []  # pictures shown as code
    assert list(split_images("a.html", ["<p>", "<img", ' src="a.png">'], {2})) == [
        ("a.html", 2, "a picture with no alt text: say what it shows")]
    assert say('<img src="/i?alt=cat">') != [] and say('<img alt="" src="a.png">') == []  # alt inside a value
    assert say("(20 projects, 5 languages)") == []  # programming languages: only a line naming the README counts
    assert say("The old name was `PR desk note`.") == []  # retired phrase inside code
    assert unquote('"docs/caf\\303\\251 page.md"') == "docs/café page.md" and unquote("b/my page.md\t") == "b/my page.md"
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
