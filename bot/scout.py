"""Research scout: once a week, Night Clerk reads the sequences newly added to the OEIS, has the local model write a
Trawl program for a few of them, and RUNS each program. Only a program whose output matches the OEIS's own known
terms gets posted: one issue on connabyss/trawl (label research-scout) with the program and what Trawl printed.

It never posts to the OEIS and never writes to an OEIS entry. OEIS posts stay facts-only and CH words them.
The fetch happens on the PC (the cloud and GitHub's runners can't reach oeis.org reliably); the model can't
browse. Off switch: a file named SCOUT_OFF next to this one, or jobs.scout false. At most one issue a week.

  python scout.py A123456 [--clone path/to/trawl]   try one sequence and print the result (posts nothing)
"""

import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import trawl_teammate as t  # noqa: E402

REPO = "connabyss/trawl"
LABEL = "research-scout"
OFF = "SCOUT_OFF"
STATE = "scout"
TRIES = 6          # model attempts a week (each one is a full program write + run)
MIN_TERMS = 8      # a match needs at least this many known terms, all of them reproduced in order
NEW = "https://oeis.org/search?q=keyword:new&fmt=json&sort=created&start={start}"
ONE = "https://oeis.org/search?q=id:{a}&fmt=json"
MARK = "<!-- night-clerk:scout:{a} -->"
SKIP_KEYWORDS = {"cons", "frac", "word", "tabl", "tabf", "dead", "dumb", "uned", "obsc", "fini", "full"}


def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "trawl-research-scout (github.com/connabyss/trawl)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data.get("results") or [] if isinstance(data, dict) else data or []


def a_number(entry):
    return "A%06d" % int(entry["number"])


def terms(entry):
    return [int(x) for x in str(entry.get("data", "")).split(",") if x.strip().lstrip("-").isdigit()]


def candidates(entries, tried):
    """New sequences worth a try: plain integer lists with enough known terms, not tables, constants or words,
    not tried before. Pure, for the tests."""
    out = []
    for e in entries:
        kw = set(str(e.get("keyword", "")).split(","))
        a = a_number(e)
        if a in tried or kw & SKIP_KEYWORDS or len(terms(e)) < MIN_TERMS:
            continue
        out.append(e)
    return out


def task_text(entry, k):
    first = terms(entry)[:4]
    return (f"Write a Trawl program that prints the first {k} terms of this integer sequence, separated by spaces, "
            f"on one line, and nothing else.\n\nOEIS {a_number(entry)}: {entry.get('name', '')}\n"
            f"Offset: {entry.get('offset', '1')}. It starts {', '.join(map(str, first))}, ...\n"
            "Compute the terms from the definition. Never type the terms in by hand.")


def matches(out, want):
    """True when Trawl printed exactly the known terms, in order (spaces, commas or newlines between them)."""
    got = [x for x in re.split(r"[\s,]+", (out or "").strip()) if x]
    return got == [str(x) for x in want]


def typed_in(program, want):
    """A program that just prints the known terms isn't a find: flag any program naming 4+ of the later terms."""
    big = [str(x) for x in want[3:] if abs(x) > 99]
    return sum(1 for x in big if re.search(r"(?<!\d)" + x + r"(?!\d)", program)) >= 4


def attempt(clone, url, model, entry):
    """(program, ok, output) for one sequence. ok is True only for an honest, exact match."""
    want = terms(entry)[:40]
    program, ok, out = t.write_and_check(clone, url, model, task_text(entry, len(want)), folder="examples")
    if ok and matches(out, want) and not typed_in(program, want):
        return program, True, out
    return program, False, out


def fence(text):
    """A code fence longer than any run of backticks in the text, so model-written text can't close it early."""
    return "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", text or "")), default=0))


def match_words(entry):
    """How many terms were checked, said honestly: the scout asks for at most 40."""
    listed, checked = len(terms(entry)), len(terms(entry)[:40])
    return f"all {listed} terms" if checked == listed else f"the first {checked} of the {listed} terms"


def post(clerk, repo, st, week=None):
    """Posts the pending match. It stays pending until the post goes through, so a failed post is tried again."""
    p = st["pending"]
    clerk.write(clerk.gh.post, f"/repos/{repo}/issues", {
        "title": f"Trawl reproduces {p['a']}, new on the OEIS this week", "labels": [LABEL],
        "body": issue_body(p["entry"], p["program"], p["out"], p["who"])})
    st["posted"] = p["a"]
    del st["pending"]
    if week:
        st["week"] = week  # a retry that lands counts as this week's one issue


def issue_body(entry, program, out, who):
    a = a_number(entry)
    return (MARK.format(a=a) + f"\n[{a}](https://oeis.org/{a}) was added to the OEIS this week: "
            f"*{entry.get('name', '')}*\n\nThe research scout had {who} write a Trawl program for it, then ran it. "
            f"Its output matches {match_words(entry)} the OEIS lists, in order.\n\n"
            f"{fence(program)}\n{program.strip()}\n{fence(program)}\n\nWhat `python -m trawl run` printed:\n\n"
            f"{fence(out)}\n{out.strip()[:3000]}\n{fence(out)}\n\n"
            "Want it in `examples/`? Check that the program follows the definition (not just the numbers), tidy it, "
            "and open a pull request. Nothing was posted to the OEIS: any note there is a person's call."
            "\n\n<sub>Posted by Night Clerk's research scout on the maintainer's PC. A local model wrote the "
            "program; Trawl ran it; a plain script compared the output to the OEIS. It only posts exact matches, "
            "at most one a week.</sub>")


def run(clerk, repo):
    """One pass, for connabyss/trawl only: the first pass at or after Wednesday 10 AM, PC time, each week."""
    if repo != REPO or (HERE / OFF).exists():
        return
    local = clerk.local_time()
    week = "%d-W%02d" % tuple(local.isocalendar()[:2])
    st = clerk.state.setdefault(STATE, {})
    if st.get("pending"):  # last time's match whose post failed
        post(clerk, repo, st, week)
        return
    if st.get("week") == week or (local.weekday(), local.hour) < (2, 10):
        return
    if not clerk.brain.local_up():
        return
    try:
        entries = fetch(NEW.format(start=0)) + fetch(NEW.format(start=10))
    except (OSError, ValueError) as e:
        clerk.log(f"~ research scout: couldn't read the OEIS: {e}")
        return
    clone = clerk.fresh_copy(repo)
    st["week"] = week  # one go a week, found or not (marked once the copy is ready, so a failed copy is retried)
    tried = st.setdefault("tried", [])
    url, model = clerk.cfg["lmstudio_url"], clerk.cfg["lmstudio_model"]
    for entry in candidates(entries, set(tried))[:TRIES]:
        a = a_number(entry)
        tried.append(a)
        try:
            program, ok, out = attempt(clone, url, model, entry)
        except (OSError, ValueError, t.EngineTrouble) as e:
            clerk.log(f"~ research scout: {a}: {e}")
            continue
        clerk.log(f"research scout: {a} {'MATCH' if ok else 'no match'}")
        if not ok:
            continue
        st["pending"] = {"a": a, "entry": entry, "program": program, "out": out,
                         "who": f"a local model ({model.split('/')[-1]})"}
        break
    del tried[:-500]
    if st.get("pending"):
        post(clerk, repo, st)


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    clone = argv[argv.index("--clone") + 1] if "--clone" in argv else str(HERE / "shelf_repos" / "trawl")
    entry = fetch(ONE.format(a=urllib.parse.quote(argv[0])))[0]
    cfg = json.loads((HERE / "night_clerk.json").read_text(encoding="utf-8")) if (HERE / "night_clerk.json").exists() else {}
    program, ok, out = attempt(clone, cfg.get("lmstudio_url", "http://localhost:1234/v1"),
                               cfg.get("lmstudio_model", "openai/gpt-oss-20b"), entry)
    print(program, "\n---\n", out, "\n---\n", "MATCH" if ok else "no match")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
