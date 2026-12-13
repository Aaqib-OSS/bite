"""The a(13) hunt's counter: Night Clerk posts how far the Trawl a(13) hunt on CH's PC has got.

The hunt (Desktop\\trawl-a13, see hunt_dir) searches for the 13th term of OEIS A343507 in chunks and leaves a
receipt for every chunk it finishes. Every hunt_every_minutes, this reads those files (never the hunt's process) and
edits one comment on one issue in connabyss/trawl ("Hunting a(13): live log", label a13-hunt) with the count. The
Machine Room page (connabyss.github.io/room/) reads that comment, and it only trusts comments by Night Clerk.

It never says what a chunk found. If any chunk printed an answer, or ANSWER.txt exists, it stops posting for good and
logs why: a find is checked by hand (trawl verify, then the C program) and goes public only with CH's OK. Posting
starts again only when a person deletes "found" from the "hunt" part of night_clerk_state.json.
Off switch: a file named HUNT_POST_OFF next to this one, or jobs.hunt false. No model, no key.

  python hunt_status.py <hunt folder>     print what it would post (reads no GitHub)
"""

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = "connabyss/trawl"
LABEL = "a13-hunt"
OFF = "HUNT_POST_OFF"
MARK = "hunt-status:"
TITLE = "Hunting a(13): live log"
INTRO = ("Trawl is hunting the 13th term of [OEIS A343507](https://oeis.org/A343507) on the maintainer's PC: "
         "6 cores, chunks of 40 billion numbers, from a(12) = 1,490,709,825,264 up to 10^14. Every chunk keeps a "
         "receipt. The comment below is updated by a script about every half hour; the "
         "[Machine Room](https://connabyss.github.io/room/) draws it live.\n\n"
         "The program: [examples/a343507.trawl](https://github.com/connabyss/trawl/blob/main/examples/a343507.trawl)")


class Found(Exception):
    """A chunk printed an answer: nothing gets posted until a person has checked it."""


def read(folder, now=None):
    """The hunt's progress from its own files, or raises Found. Same reading as the hunt's status.py."""
    folder = Path(folder)
    now = time.time() if now is None else now
    cfg = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    base, chunk, cap = cfg["base"], cfg["chunk"], cfg["cap"]
    chunks = (cap - base + chunk - 1) // chunk
    if (folder / "ANSWER.txt").exists():
        raise Found("ANSWER.txt exists")
    done = {}
    for p in (folder / "done").glob("c*.json"):
        if p.with_suffix(".receipt").exists():
            r = json.loads(p.read_text(encoding="utf-8"))
            if r.get("output"):
                raise Found(f"chunk {r.get('k')} printed an answer")
            done[r["k"]] = r
    clear = 0
    while clear in done:
        clear += 1
    secs = [r["seconds"] for r in done.values() if r.get("seconds", 0) > 0]
    per_hour = int(cfg["workers"] * chunk * 3600 / (sum(secs) / len(secs))) if secs else None
    state = "stopped"
    st = folder / "status.json"
    if st.exists():
        s = json.loads(st.read_text(encoding="utf-8"))
        if s.get("finished"):
            state = "finished"
        elif now - s.get("time", 0) < 180 and not s.get("stop"):
            state = "running"
    if (folder / "HUNT_OFF").exists() and state != "finished":
        state = "paused"
    return {"chunks_done": len(done), "chunks": chunks, "cleared_to": base + clear * chunk, "base": base, "cap": cap,
            "workers": cfg["workers"], "per_hour": per_hour, "state": state,
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))}


def body(s):
    words = {"running": "hunting", "paused": "paused", "finished": "finished the whole window", "stopped": "PC asleep"}
    lines = [f"**{words.get(s['state'], s['state'])}** · {s['chunks_done']:,} of {s['chunks']:,} chunks done",
             f"No a(13) below **{s['cleared_to']:,}** ({s['cleared_to'] / s['base']:.2f} × a(12)).",
             ]
    if s.get("per_hour"):
        lines.append(f"About {s['per_hour'] / 1e12:.2f} trillion numbers an hour, {s['workers']} chunks at a time.")
    lines += ["", f"<sub>Updated {s['at']} by night-clerk-bite[bot], a script on the maintainer's PC that reads the "
                  "hunt's receipts. It never posts what a chunk found: a find is checked by hand first.</sub>",
              f"<!-- {MARK}{json.dumps(s, separators=(',', ':'))} -->"]
    return "\n".join(lines)


def every_page(gh, path, limit=20):
    """All pages of a GitHub list, or None if it has more than `limit` pages (a failed page raises)."""
    out = []
    for page in range(1, limit + 1):
        got = gh.get(f"{path}&per_page=100&page={page}")
        out += got
        if len(got) < 100:
            return out
    return None


def run(clerk, repo):
    """One pass: on connabyss/trawl, at most every hunt_every_minutes, edit the counter comment."""
    if repo != REPO or (HERE / OFF).exists() or not clerk.cfg.get("hunt_dir"):
        return
    st = clerk.state.setdefault("hunt", {})
    if st.get("found"):  # sticky: only a person clears it
        return
    every = clerk.cfg.get("hunt_every_minutes", 30) * 60
    if clerk.now - st.get("posted", 0) < every:
        return
    try:
        s = read(clerk.cfg["hunt_dir"], clerk.now)
    except Found as e:
        if not st.get("found"):
            clerk.log(f"a(13) hunt: {e}. Not posting anything until a person checks it.")
        st["found"] = True
        return
    except (OSError, ValueError, KeyError) as e:
        clerk.log(f"~ a(13) hunt: couldn't read {clerk.cfg['hunt_dir']}: {e}")
        return
    me = clerk.cfg.get("bot_login", "night-clerk-bite[bot]")
    if not st.get("issue"):  # a post whose answer got lost still made the issue: find it before making another
        listed = every_page(clerk.gh, f"/repos/{repo}/issues?labels={LABEL}&state=all")
        if listed is None:  # couldn't see them all: making another could double it
            return
        mine = [i for i in listed if (i.get("user") or {}).get("login") == me and "pull_request" not in i]
        if mine:
            st["issue"] = min(i["number"] for i in mine)
    if not st.get("issue"):
        if (HERE / OFF).exists():  # switched off while GitHub was answering: send nothing
            return
        made = clerk.write(clerk.gh.post, f"/repos/{repo}/issues", {"title": TITLE, "body": INTRO, "labels": [LABEL]})
        if not made:
            return
        st["issue"] = made["number"]
    if not st.get("comment"):
        listed = every_page(clerk.gh, f"/repos/{repo}/issues/{st['issue']}/comments?sort=created")
        if listed is None:
            return
        mine = [c for c in listed if (c.get("user") or {}).get("login") == me and "<!-- " + MARK in (c.get("body") or "")]
        if mine:
            st["comment"] = mine[0]["id"]
    if (HERE / OFF).exists():  # switched off while GitHub was answering: send nothing
        return
    text = body(s)
    if st.get("comment"):
        clerk.write(clerk.gh.patch, f"/repos/{repo}/issues/comments/{st['comment']}", {"body": text})
    else:
        made = clerk.write(clerk.gh.post, f"/repos/{repo}/issues/{st['issue']}/comments", {"body": text})
        if not made:
            return
        st["comment"] = made["id"]
    st["posted"] = clerk.now
    clerk.log(f"a(13) hunt: {s['chunks_done']} of {s['chunks']} chunks, clear to {s['cleared_to']:,}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    try:
        print(body(read(sys.argv[1])))
    except Found as e:
        print(f"Not posting: {e}")
