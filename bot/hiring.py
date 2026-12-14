"""The hiring job: once a month, Night Clerk "hires" the next robot for the company of robots.

The org chart is a public file, room/seats.json on connabyss.github.io (drawn in the Machine Room's "the company"
fold). Every seat has a rank. On the first pass on or after the 1st of each month (10 AM, PC time), this picks the
best-ranked EMPTY seat that runs for $0 (GitHub Actions or this PC) and has a public "help wanted: build this robot"
issue, then:
  - says so on that issue (one comment: "this is the month's hire"), and
  - posts the job on the Night Ledger: what the robot does, its exceptional move, the honest catch, the issue link,
    and the CH simulator's vote (only when it has earned one, see ch_sim.py).
Anyone can take the job, a person or a coding AI: when their robot merges, the seat lights up with their name.

No model needed for the pick (the ranks decide). Off switch: a file named HIRING_OFF next to this one, or jobs.hire
false.   python hiring.py   prints this month's pick from the live file (posts nothing).
"""

import json
import re
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch_sim  # noqa: E402

SEATS_URL = "https://raw.githubusercontent.com/connabyss/connabyss.github.io/main/room/seats.json"
OFF = "HIRING_OFF"
FREE = {"A", "PC"}  # GitHub Actions or the maintainer's PC: $0 forever
ISSUE = re.compile(r"^https://github\.com/(connabyss/[\w.-]+)/issues/(\d+)$")


def fetch(url=SEATS_URL):
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def pick(seats):
    """The best-ranked empty $0 seat with a help-wanted issue. Pure, for the tests."""
    open_ = [s for s in seats.get("seats", []) if s.get("status") == "empty" and s.get("runs_on") in FREE
             and ISSUE.match(s.get("issue") or "")]
    return min(open_, key=lambda s: s.get("rank", 999), default=None)


def facts(seat):
    """The seat's lines for the job post. Only the top seats in seats.json carry 'what' and 'catch'; the rest have
    'note' (the gap today) and 'move', so a line is left out when its field is missing, never posted empty."""
    rows = [("What it does", seat.get("what")), ("The gap today", None if seat.get("what") else seat.get("note")),
            ("The exceptional move", seat.get("move")), ("Honest catch", seat.get("catch"))]
    return "".join(f"- **{k}:** {v}\n" for k, v in rows if v and v != "nobody")


def ordinal(n):
    """11 -> "the 11th". Never "#11": GitHub links a bare #11 to issue 11 (CH caught it twice)."""
    if not isinstance(n, int):
        return "an open"
    suf = "th" if n % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"the {n}{suf}"


def post_body(month, seat, vote_line):
    return (f"<!-- night-clerk:hiring:{month} -->\n**Hiring this month: {seat['name']}** "
            f"({seat.get('dept', 'the company')}, {ordinal(seat.get('rank'))} seat on the [org chart]"
            "(https://connabyss.github.io/room/#f-seats))\n\n"
            + facts(seat) +
            f"- **Runs on:** {'GitHub Actions' if seat['runs_on'] == 'A' else 'the maintainer PC, with a local model'} "
            "($0 forever: no paid AI at runtime)\n\n"
            f"The job post: {seat['issue']}. Anyone can take it, a person or a coding AI. When the robot merges, "
            f"its seat lights up in the Machine Room with the builder's name.\n\n{vote_line}\n\n"
            "<sub>Night Clerk's hiring job: picked by rank from room/seats.json, no model in the pick.</sub>")


def comment_body(month):
    """The note on the issue itself, read by strangers: plain words, no in-house names (CH 12-14)."""
    return (f"<!-- night-clerk:hiring:{month} -->\n**This month's pick.** Of all the robots on this \"help wanted\" "
            "list, this one would help the project most right now. Want it? Comment to claim it, then open a pull "
            "request.\n\n<sub>Picked by a plain script on the maintainer's PC that ranks the open robot jobs.</sub>")


def run(clerk, repo):
    """One pass. The pick and the ledger post happen on the home repo, the first pass on or after the 1st of each
    month at or after 10 AM; the comment on the seat's issue happens on the pass for that issue's repo (each repo's
    client holds a token for that repo only). Each step is marked done only after its post succeeds, so a failed
    post is retried on the next pass without repeating the other one."""
    if (HERE / OFF).exists():
        return
    home = clerk.cfg.get("home_repo", "connabyss/bite")
    local = clerk.local_time()
    month = local.strftime("%Y-%m")
    st = clerk.state.setdefault("hire", {})
    if repo == home and st.get("month") != month and local.hour >= 10:
        try:
            seat = pick(fetch())
        except (OSError, ValueError) as e:
            clerk.log(f"~ hiring: couldn't read the org chart: {e}")
            return
        if not seat:
            st.update(month=month, seat=None)
            clerk.log("hiring: no empty $0 seat with a job post left")
            return
        st.update(month=month, seat=seat, issue=seat["issue"], ledger_done=False, comment_done=False)
    seat = st.get("seat") if st.get("month") == month else None
    if not seat:
        return
    if repo == home and not st.get("ledger_done"):
        _, line = ch_sim.vote(clerk.cfg, f"Build this robot next: {seat['name']}: {seat.get('what') or seat.get('note', '')} "
                                         f"Exceptional move: {seat.get('move', '')}")
        clerk.write(clerk.gh.post, f"/repos/{repo}/issues/{clerk.ledger(repo)}/comments",
                    {"body": post_body(month, seat, line)})
        st["ledger_done"] = True
    target, number = ISSUE.match(seat["issue"]).groups()
    if repo == target and not st.get("comment_done"):
        clerk.write(clerk.gh.post, f"/repos/{target}/issues/{number}/comments", {"body": comment_body(month)})
        st["comment_done"] = True


def main(argv):
    seat = pick(fetch(argv[0] if argv else SEATS_URL))
    print(json.dumps(seat, indent=1) if seat else "no empty $0 seat with a job post")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
