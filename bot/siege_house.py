"""Siege house models: free local models (LM Studio on CH's PC) attack Past Forever's Siege every night.

Once a day, at or after siege_hour (PC time), Night Clerk asks each model in siege_models for one loop it thinks
Past Forever will get wrong, and opens a Siege issue on connabyss/past-forever with the loop and the model's name.
The Siege's own workflow judges it like anyone else's attack (Past Forever against a separate Python checker), and
because the issue comes from night-clerk-bite[bot], the board marks the model's name as known ("run by the house").

Free to run: no paid AI, no key. A model's loop is only sent if it runs in Past Forever (node cli.js) and gives an
answer; otherwise that model sits the night out. At most one attack per model per day, and only siege_models.
Off switch: a file named SIEGE_OFF next to this one, or jobs.siege false. Night Clerk's write_allowed still refuses
anything but opening issues and comments.

  python siege_house.py            print tonight's attacks without opening anything (reads no GitHub)
"""

import datetime
import http.client
import re
import time
import sys
import urllib.request
import json
from pathlib import Path

import pf_teammate  # run_pf, EngineTrouble and the PF model's own system prompt

HERE = Path(__file__).resolve().parent
REPO = "connabyss/past-forever"
OFF = "SIEGE_OFF"
TRIES = 3  # answers per model per night before it sits the night out
MAX_CHARS = 600

PRIMER = (
    "Past Forever is a tiny language about loops that run forever, in the 10-adic numbers (numbers that go on "
    "forever to the left). A program is three lines: a start, one forever rule, and a show, for example\n\n"
    "x = 5\nforever: x = x * x\nshow x\n\n"
    "Operators: + - * / ^ and brackets, whole numbers, and the name x. Past Forever answers with the last digits it "
    "settles on (like ...918212890625), or 'never settles', or 'can't see the end', and it says it PROVES the first "
    "two. A second checker then checks its answer independently.")
DARE = (
    "Write ONE loop in this exact three-line form that you think Past Forever will answer WRONGLY: it says settles "
    "when it never does, never settles when it does, the wrong digits, or 'can't see the end' when the answer can be "
    "shown. Be clever: towers, powers of x, fractions, odd starts. Reply with only the program, in one code block.")


def model_name(model):
    """What the board shows: the model's own name, without LM Studio's publisher prefix."""
    return re.sub(r"[^A-Za-z0-9 ._+:()-]", "", model.split("/")[-1])[:40] or "a local model"


def unfence(text):
    """Drop code-fence lines a model left in: gpt-oss-20b often opens with "``` " (a space after the backticks),
    which pf_teammate.code_of doesn't take off."""
    return "\n".join(ln for ln in text.replace("\r", "").splitlines() if not re.fullmatch(r"\s*(```|~~~)[\w+-]*\s*", ln)).strip()


def looks_like_loop(src):
    """A start, one forever rule and a show, short enough for the Siege. Anything else isn't sent."""
    lines = [ln.strip() for ln in src.strip().splitlines() if ln.strip()]
    return (0 < len(src) <= MAX_CHARS and len(lines) == 3 and not lines[0].startswith(("show", "forever:"))
            and lines[1].startswith("forever:") and lines[2].startswith("show"))


def ask(url, model, timeout=180):
    """One loop from one model. The PF model was trained on its own short system prompt; the others get the primer."""
    system = pf_teammate.SYSTEM if model == pf_teammate.MODEL else PRIMER
    req = urllib.request.Request(url + "/chat/completions", method="POST",
                                 headers={"Content-Type": "application/json"}, data=json.dumps({
                                     "model": model, "temperature": 0.9, "max_tokens": 2000,
                                     "messages": [{"role": "system", "content": system},
                                                  {"role": "user", "content": DARE}]}).encode())
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8")
    try:
        return pf_teammate.code_of(json.loads(raw)["choices"][0]["message"]["content"] or "")
    except (KeyError, IndexError, TypeError) as e:
        raise ValueError(f"LM Studio's answer had no message ({type(e).__name__})") from None


def same(src):
    """A loop's shape for the no-repeats check: spacing and blank lines don't make a new attack."""
    return "\n".join(" ".join(line.split()) for line in src.strip().splitlines() if line.strip())


def attack(clone, url, model, asker=None, runner=None, seen=()):
    """(program, what Past Forever said) for one model, or (None, why it sits out). Only loops that run are kept,
    and never one the house already sent (12-11: the same x = x ^ x loop went out three nights running)."""
    asker, runner = asker or ask, runner or pf_teammate.run_pf
    why = "no answer"
    for _ in range(TRIES):
        src = unfence(asker(url, model))
        if not looks_like_loop(src):
            why = "its answer wasn't a three-line loop"
            continue
        if same(src) in seen:
            why = "it only came up with loops the house already sent"
            continue
        ok, out = runner(clone, src)
        if ok:
            return src, out.splitlines()[0] if out else ""
        why = "its loop didn't run: " + out.splitlines()[-1][:120] if out else "its loop didn't run"
    return None, why


def issue(model, src):
    """The same shape as the Siege form, so the Siege reads it like anyone's attack."""
    name = model_name(model)
    body = ("### Your loop\n\n```text\n" + src.replace("```", "'''") + "\n```\n\n"
            "### Which AI wrote it?\n\n" + name + "\n\n"
            "<sub>Opened by Night Clerk, a script on the maintainer's PC. It asked " + name + ", a free local model "
            "running in LM Studio, for a loop it thinks Past Forever gets wrong. The Siege judges it like any other "
            "attack.</sub>\n" + mark(model))
    return {"title": f"Siege: {name} attacks", "body": body, "labels": ["siege"]}


def mark(model):
    """A hidden line with the full model id: two models can clean down to the same title, never to the same mark."""
    return "<!-- siege-model: " + re.sub(r"[^A-Za-z0-9._/:@+-]", "_", model) + " -->"


def local_now(clerk, clock=None):
    """The real time now in Night Clerk's zone: clerk.local_time() is the time the pass started, which can be stale
    after a slow model."""
    off = clerk.cfg.get("utc_offset_hours")
    t = (clock or time.time)()
    if off is None:
        return datetime.datetime.fromtimestamp(t)
    return datetime.datetime.fromtimestamp(t, datetime.timezone(datetime.timedelta(hours=off)))


def day_in_utc(now):
    """The start and end of now's local day, in UTC: a 23:00 attack west of UTC is dated tomorrow by GitHub."""
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(datetime.timezone.utc), (start + datetime.timedelta(days=1)).astimezone(datetime.timezone.utc)


def already_opened(gh, repo, me, model, start, end):
    """True if Night Clerk already opened this model's attack between start and end (UTC): the local record can miss
    one (a lost reply, a pass that stopped before saving), and GitHub's own list is the truth."""
    since = start.strftime("%Y-%m-%dT%H:%M:%SZ")
    for it in gh.pages(f"/repos/{repo}/issues?creator={me}&state=all&since={since}", limit=1):
        try:
            made = datetime.datetime.strptime(str(it.get("created_at", "")), "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            continue
        made = made.replace(tzinfo=datetime.timezone.utc)
        if start <= made < end and mark(model) in str(it.get("body") or ""):
            return True
    return False


def sent_before(clerk, repo, pages=10):
    """The loops the house has sent, read fresh from its own past attack issues on GitHub every night (the newest
    1,000). GitHub is the record, so a reply lost after GitHub took an attack can't make the house forget it."""
    me = clerk.cfg.get("bot_login", "night-clerk-bite[bot]")
    old = []
    for it in clerk.gh.pages(f"/repos/{repo}/issues?creator={me}&state=all&labels=siege", limit=pages):
        m = re.search(r"### Your loop\s*```text\n(.*?)\n```", str(it.get("body") or ""), re.S)
        if m:
            old.append(same(m.group(1)))
    return old


def run(clerk, repo):
    """One pass for Night Clerk: on past-forever, once a day at or after siege_hour, one attack per model."""
    if repo != REPO or (HERE / OFF).exists():
        return
    now = clerk.local_time()
    if now.hour < clerk.cfg.get("siege_hour", 4):
        return
    st = clerk.state.setdefault("siege", {})
    day = now.strftime("%Y-%m-%d")
    if st.get("day") != day:
        st.update(day=day, done=[])
    todo = [m for m in dict.fromkeys(clerk.cfg.get("siege_models", [])) if m not in st["done"]]  # each model once
    if not todo or not clerk.brain.local_up():
        return
    try:
        sent = sent_before(clerk, repo)
    except OSError as e:  # can't read past attacks: send nothing rather than risk a repeat
        clerk.log(f"~ Siege house: couldn't read past attacks ({e})")
        return
    clone = clerk.fresh_copy(repo)
    for model in todo:
        if (HERE / OFF).exists():
            return
        try:
            src, said = attack(clone, clerk.cfg["lmstudio_url"], model, seen=set(sent))
        except pf_teammate.EngineTrouble as e:  # this PC's problem: stop, try again next pass
            clerk.log(f"~ Siege house stopped this pass: {e}")
            return
        except (OSError, ValueError, http.client.HTTPException) as e:  # LM Studio hiccup (a cut-off reply too) or a model that isn't there: next pass tries again
            clerk.log(f"Siege house: {model} skipped ({e})")
            continue
        if src is None:
            st["done"].append(model)
            clerk.log(f"Siege house: {model} sits tonight out ({said})")
            continue
        if (HERE / OFF).exists():  # switched off while the model was thinking: send nothing
            return
        data = issue(model, src)
        try:
            if already_opened(clerk.gh, repo, clerk.cfg.get("bot_login", "night-clerk-bite[bot]"), model,
                              *day_in_utc(now)):
                st["done"].append(model)
                clerk.log(f"Siege house: {model} already attacked today")
                continue
            if (HERE / OFF).exists():  # switched off while GitHub was answering: still send nothing
                return
            later = local_now(clerk)  # a slow pass can cross midnight: the next day waits for its own hour
            if later.strftime("%Y-%m-%d") != day or later.hour < clerk.cfg.get("siege_hour", 4):
                return
            clerk.write(clerk.gh.post, f"/repos/{repo}/issues", data)
        except OSError as e:  # GitHub didn't take it: not done, so the next pass tries again
            clerk.log(f"Siege house: couldn't open {model}'s attack ({e})")
            continue
        st["done"].append(model)
        sent.append(same(src))  # the next model tonight can't send it either
        clerk.log(f"Siege house: {model} attacked ({said})")


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    import night_clerk  # noqa: E402
    cfg = night_clerk.load_config(HERE / "night_clerk.json")
    clone = HERE / cfg["shelf_dir"] / "past-forever"
    for m in cfg.get("siege_models", []):
        got, said = attack(clone, cfg["lmstudio_url"], m)
        print(f"--- {model_name(m)}: {said}\n{issue(m, got)['body'] if got else '(sits out)'}\n")
