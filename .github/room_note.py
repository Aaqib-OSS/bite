"""Room note: the one door into the private robot room for robots that live in a repo with no token for it
(connabyss/connabyss). They start this repo's room-note.yml with who the note is from, a title and a body, and this
opens, edits or closes ONE issue in the room titled "<title> (<repo>)". It never writes in a public repo: without
ROOM_TOKEN it fails, loudly, instead.

    ROOM_TOKEN=... python3 .github/room_note.py --from connabyss/connabyss --title "Findability report" \
        --state open --body-file body.md        # or --state closed to close it with a short note

Fixed text, no AI.
"""
import argparse
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import file_issue  # noqa: E402  the one door every robot issue goes through

BY = "connabyss-bots[bot]"  # the bots app writes the room; a look-alike issue from anyone else is never edited
FROM = re.compile(r"connabyss/[A-Za-z0-9._-]+")
CLOSING = "All clear now, closing."


def clean_title(title):
    """One plain line, short enough for a list of issues."""
    return re.sub(r"\s+", " ", title or "").strip()[:100]


def find(gh, title):
    """The open room issue the bots app wrote with this exact title, or None."""
    for page in range(1, 6):
        got = gh(f"repos/{file_issue.ROOM}/issues?state=open&creator={BY.replace('[', '%5B').replace(']', '%5D')}"
                 f"&per_page=100&page={page}") or []
        for i in got:
            if "pull_request" not in i and i.get("title") == title and (i.get("user") or {}).get("login") == BY:
                return i
        if len(got) < 100:
            return None
    return None


def note(source, title, body, state, gh=None):
    """Open, edit or close the one room issue. Returns what it did, in a few words."""
    if not FROM.fullmatch(source or ""):
        raise ValueError(f"a room note comes from one of connabyss's repos, not {source!r}")
    if state not in ("open", "closed"):
        raise ValueError(f"state is open or closed, not {state!r}")
    title = clean_title(title)
    if not title:
        raise ValueError("a room note needs a title")
    gh = gh or file_issue.room_gh
    full = file_issue.room_title(source, title)
    mine = find(gh, full)
    if state == "closed":
        if not mine:
            return "nothing open, nothing to close"
        gh(f"repos/{file_issue.ROOM}/issues/{mine['number']}/comments", "-X", "POST", data={"body": CLOSING})
        gh(f"repos/{file_issue.ROOM}/issues/{mine['number']}", "-X", "PATCH", data={"state": "closed"})
        return f"closed room issue {mine['number']}"
    text = file_issue.stamp(body or "", "maintainer")
    if mine:
        if (mine.get("body") or "") == text:
            return f"room issue {mine['number']} unchanged"
        gh(f"repos/{file_issue.ROOM}/issues/{mine['number']}", "-X", "PATCH", data={"body": text})
        return f"updated room issue {mine['number']}"
    get, post = file_issue.via(gh)  # gh api with a body is a POST
    made = file_issue.open_issue(file_issue.ROOM, full, body or "", (), who="maintainer", get=get, post=post)
    return f"opened room issue {made.get('number')}" if made else "not opened (see above)"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from", dest="source", default=os.environ.get("NOTE_FROM", ""))
    ap.add_argument("--title", default=os.environ.get("NOTE_TITLE", ""))
    ap.add_argument("--state", default=os.environ.get("NOTE_STATE", "open"))
    ap.add_argument("--body-file")
    a = ap.parse_args(argv)
    body = Path(a.body_file).read_text(encoding="utf-8") if a.body_file else os.environ.get("NOTE_BODY", "")
    print(note(a.source, a.title, body, a.state))
    return 0


if __name__ == "__main__":
    sys.exit(main())
