"""CH simulator: a taste proxy on the maintainer's PC (LM Studio, $0). It guesses whether CH would say yes to a
pitch or a picture description, from CH's own recorded past verdicts.

It has to EARN its vote. Its verdicts file (ch_verdicts.jsonl, on the PC only, never in this repo) is split by a
fixed hash into examples it learns from and held-out cases it never sees. It is graded blind on the held-out ones,
and it only gets a vote while it gets at least 80% of them right. Every verdict it gives shows that score, and
every new CH decision added with `add` becomes another test case.

  python ch_sim.py eval                       grade it blind; writes ch_sim_score.json
  python ch_sim.py score "a pitch, in words"  its guess, with its score (and "no vote" under 80%)
  python ch_sim.py add "the pitch" yes|no "CH's reason, in his words"

Night Clerk job `taste`: re-grades it on the first pass of each month and after the verdicts file grows, and
puts the score on the Night Ledger. Other jobs (the hiring job) ask it through vote(). No key, no cloud.
"""

import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERDICTS = HERE / "ch_verdicts.jsonl"
SCORE = HERE / "ch_sim_score.json"
BAR = 0.80
HOLD_OUT = 3  # 1 in 3 cases is held out
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdict", "why"],
          "properties": {"verdict": {"type": "string", "enum": ["yes", "no"]}, "why": {"type": "string"}}}
SYSTEM = ("You predict how CH, a solo developer, reacts to a pitch, a plan or a picture. CH's taste, in short: "
          "bold and real over safe and generic; proof a stranger can try beats claims; real data and real "
          "evidence over decoration; terminal and 'Black Sun' looks; no cutesy, quirky or cheesy humor; no fake "
          "motion or cheap effects; nothing that costs paid AI at runtime; fewer, bigger moves; and anything a "
          "stranger can't get in 10 seconds loses. Here are his past verdicts:\n\n{examples}\n\n"
          "Answer only with JSON: {{\"verdict\": \"yes\" or \"no\", \"why\": one short sentence}}.")


def load(path=VERDICTS):
    if not Path(path).exists():
        return []
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def held_out(row):
    """Fixed split: the same case is always held out, whatever else is in the file. Pure, for the tests."""
    return int(hashlib.sha256(row["item"].encode("utf-8")).hexdigest(), 16) % HOLD_OUT == 0


def split(rows):
    return [r for r in rows if not held_out(r)], [r for r in rows if held_out(r)]


def examples_text(rows):
    return "\n".join(f"- {r['item']} -> CH said {r['verdict'].upper()}" + (f" ({r['why']})" if r.get("why") else "")
                     for r in rows)


def ask(cfg, learn, item, timeout=600):
    req = urllib.request.Request(cfg["lmstudio_url"] + "/chat/completions", method="POST",
                                 headers={"Content-Type": "application/json"}, data=json.dumps({
                                     "model": cfg["lmstudio_model"], "temperature": 0,
                                     "messages": [{"role": "system", "content": SYSTEM.format(examples=examples_text(learn))},
                                                  {"role": "user", "content": item}],
                                     "response_format": {"type": "json_schema", "json_schema": {
                                         "name": "verdict", "strict": True, "schema": SCHEMA}}}).encode())
    with urllib.request.urlopen(req, timeout=timeout) as r:
        content = json.loads(r.read().decode("utf-8"))["choices"][0]["message"]["content"] or "{}"
    start = content.find("{")
    answer = json.loads(content[start:content.rfind("}") + 1]) if start >= 0 else {}
    if answer.get("verdict") not in ("yes", "no"):
        raise ValueError("the model gave no yes/no")
    return answer


def grade(rows, guess):
    """Blind accuracy on the held-out cases: guess(learn, item) -> "yes"/"no". Pure apart from guess."""
    learn, test = split(rows)
    if not test:
        return {"accuracy": None, "right": 0, "cases": 0, "learned_from": len(learn)}
    right = 0
    for r in test:
        try:
            right += guess(learn, r["item"]) == r["verdict"]
        except (OSError, ValueError):
            pass  # an unanswered case counts as wrong
    return {"accuracy": round(right / len(test), 3), "right": right, "cases": len(test), "learned_from": len(learn)}


def score_line(s):
    if not s or s.get("accuracy") is None:
        return "CH simulator: not graded yet, so no vote"
    pct = round(100 * s["accuracy"])
    vote = "has a vote" if s["accuracy"] >= BAR else f"no vote (needs {round(100 * BAR)}%)"
    return f"CH simulator: {pct}% right on {s['cases']} past CH calls it never saw, so it {vote}"


def current_score():
    try:
        return json.loads(SCORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def vote(cfg, item):
    """For other jobs: (verdict or None, line to show). None while it hasn't earned a vote, or LM Studio is off."""
    s = current_score()
    line = score_line(s)
    if not s or (s.get("accuracy") or 0) < BAR or (HERE / "TASTE_OFF").exists():
        return None, line
    if s.get("model") != cfg.get("lmstudio_model"):
        return None, line + f", but that grade was for {s.get('model')}, not the model loaded now, so no vote"
    learn, _ = split(load())
    try:
        a = ask(cfg, learn, item)
    except (OSError, ValueError):
        return None, line + " (it couldn't answer just now)"
    return a["verdict"], f"{line}. Its guess: CH would say **{a['verdict']}**, because {a['why'].rstrip('.')}."


def evaluate(cfg):
    rows = load()
    s = grade(rows, lambda learn, item: ask(cfg, learn, item)["verdict"])
    s.update(at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), verdicts=len(rows), model=cfg["lmstudio_model"])
    SCORE.write_text(json.dumps(s, indent=1), encoding="utf-8")
    return s


def run(clerk, repo):
    """Night Clerk job `taste`, on the home repo: re-grade monthly or when the verdicts file grew; post the score."""
    if repo != clerk.cfg.get("home_repo", "connabyss/bite") or (HERE / "TASTE_OFF").exists():
        return
    st = clerk.state.setdefault("taste", {})
    m = clerk.local_time().strftime("%Y-%m")
    n = len(load())
    if n < 6 or (st.get("month") == m and st.get("verdicts") == n) or not clerk.brain.local_up():
        return
    s = evaluate(clerk.cfg)
    clerk.write(clerk.gh.post, f"/repos/{repo}/issues/{clerk.ledger(repo)}/comments", {"body": (
        f"**Taste check, {m}.** {score_line(s)} ({s['right']} of {s['cases']}). It learned from "
        f"{s['learned_from']} other past calls. Under 80% it only filters obvious rejects and never votes.\n\n"
        "<sub>Night Clerk's CH simulator: a local model on the maintainer's PC, graded blind on held-out past "
        "decisions. No paid AI.</sub>")})
    st.update(month=m, verdicts=n)  # only after the post went through, so a failed post is tried again


def main(argv):
    cfg = {"lmstudio_url": "http://localhost:1234/v1", "lmstudio_model": "openai/gpt-oss-20b"}
    if (HERE / "night_clerk.json").exists():
        cfg.update({k: v for k, v in json.loads((HERE / "night_clerk.json").read_text(encoding="utf-8")).items()
                    if k in cfg})
    if argv[:1] == ["eval"]:
        print(score_line(evaluate(cfg)))
        return 0
    if argv[:1] == ["score"] and len(argv) > 1:
        verdict, line = vote(cfg, " ".join(argv[1:]))
        print(line)
        if verdict is None and (current_score() or {}).get("accuracy") is not None:
            learn, _ = split(load())
            a = ask(cfg, learn, " ".join(argv[1:]))
            print(f"(for the record, not a vote: {a['verdict']}, {a['why']})")
        return 0
    if argv[:1] == ["add"] and len(argv) >= 3 and argv[2] in ("yes", "no"):
        with VERDICTS.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"item": argv[1], "verdict": argv[2], "why": " ".join(argv[3:]),
                                "date": time.strftime("%Y-%m-%d")}) + "\n")
        print(f"added; {len(load())} verdicts now. Run `python ch_sim.py eval` to re-grade.")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
