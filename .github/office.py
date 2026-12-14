"""The robot room's live office: one small pixel picture of every robot crew, redrawn by the Robot manager.

Each crew is a hermit crab at a desk (Tube's family, Black Sun colors). Busy = typing at a mint screen, asleep =
dark screen and a Z, late = amber screen and sweat, broke something = red screen, crab ducked behind the desk.
The manager stands up front with a clipboard; anyone waiting on a reply from us stands in the doorway.
Plain code, no dependencies: it writes the PNG itself, so the Action needs nothing installed.
"""
import struct
import zlib

W, H = 150, 112
BG, BG2, GRID = (8, 22, 16), (12, 44, 31), (22, 66, 48)
FLOOR, FLOOR2 = (18, 30, 24), (24, 40, 32)
OUT = (6, 10, 8)
CASE, CASE2, CASE3 = (216, 206, 178), (170, 158, 128), (236, 230, 210)
DESK, DESK2 = (92, 70, 52), (64, 48, 36)
SWEAT = (120, 190, 240)
WEB = (200, 205, 200)
SCR, MINT, AMBER, RED = (10, 30, 22), (126, 230, 182), (236, 178, 74), (240, 72, 92)
CRAB, CRAB2, CRAB3, LEG = (132, 64, 146), (88, 40, 100), (180, 112, 192), (104, 46, 116)
EYE, WHITE, DIM, SWEAT = (22, 14, 26), (255, 255, 255), (127, 174, 152), (150, 210, 255)
VISIT, VISIT2 = (120, 150, 170), (80, 104, 122)
INK = (196, 214, 205)

STATES = ("busy", "asleep", "late", "broke", "nodata")
COLS = (4, 46, 88, 130)      # desk x, two rows of four
ROWS = (38, 72)

# 3x5 capitals, enough for the crew names
FONT = {
    "A": "010101111101101", "B": "110101110101110", "C": "011100100100011", "D": "110101101101110", "?": "110001010000010", "d": "001001111101111", "h": "100100111101101", "-": "000000111000000",
    "E": "111100110100111", "F": "111100110100100", "G": "011100101101011", "H": "101101111101101",
    "I": "111010010010111", "K": "101101110101101", "L": "100100100100111", "M": "1000111011101011000110001",
    "N": "110101101101101", "O": "010101101101010", "P": "110101110100100", "R": "110101110101101",
    "S": "011100010001110", "T": "111010010010010", "U": "101101101101111", "V": "101101101101010",
    "W": "1000110001101011010101010", "Y": "101101010010010", " ": "000000000000000", "+": "000010111010000",
    ":": "000010000010000", "0": "111101101101111", "1": "010110010010111", "2": "110001010100111", "3": "110001010001110",
    "4": "101101111001001", "5": "111100110001110", "6": "011100111101111", "7": "111001010010010",
    "8": "111101111101111", "9": "111101111001110",
}


class Pic:
    def __init__(self, w=W, h=H):
        self.w, self.h = w, h
        self.px = [[BG] * w for _ in range(h)]

    def set(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            self.px[y][x] = c

    def rect(self, x0, y0, x1, y1, c):
        for y in range(max(0, y0), min(self.h - 1, y1) + 1):
            for x in range(max(0, x0), min(self.w - 1, x1) + 1):
                self.px[y][x] = c

    def text(self, x, y, s, c=INK):
        for ch in s:
            bits = FONT.get(ch) or FONT.get(ch.upper(), FONT[" "])  # "d" and "h" have their own shapes
            w = len(bits) // 5  # 3 wide, or 5 for W and M
            for i, b in enumerate(bits):
                if b == "1":
                    self.set(x + i % w, y + i // w, c)
            x += w + 1

    def sprite(self, x0, y0, rows, pal):
        for yy, row in enumerate(rows):
            for xx, ch in enumerate(row):
                if ch != ".":
                    self.set(x0 + xx, y0 + yy, pal[ch])

    def png(self, scale=5):
        raw = b"".join(b"\x00" + b"".join(bytes(self.px[y][x]) * scale for x in range(self.w)) * 1
                       for y in range(self.h) for _ in range(scale))

        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
        head = struct.pack(">IIBBBBB", self.w * scale, self.h * scale, 8, 2, 0, 0, 0)
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def text_width(s):
    return sum(len(FONT.get(ch) or FONT.get(ch.upper(), FONT[" "])) // 5 + 1 for ch in s) - 1


PAL = {"o": OUT, "p": CRAB, "P": CRAB2, "q": CRAB3, "r": LEG, "k": EYE, "w": WHITE, "c": CASE, "C": CASE2}
CRAB_UP = [  # claws up (late: waving for attention)
    "oo............oo",
    "qqo..o....o..oqq",
    "qqqo.ow..ow.oqqq",
    "oqqo.ok..ok.oqqo",
    ".oqooppppppooqo.",
    "..oqppqqqqppqo..",
    "...oppppppppo...",
    "..oPpppppppppPo.",
    "..oPPPPPPPPPPPo.",
]
CRAB_TYPE = [  # working: claws down on a tiny keyboard
    "................",
    ".....o....o.....",
    ".....ow..ow.....",
    ".....ok..ok.....",
    "..oopppppppppoo.",
    ".oqoppqqqqppoqo.",
    ".oqopppppppopqo.",
    "oqqoPpppppppoqqo",
    "oqqPPPPPPPPPPqqo",
]
CRAB_SLEEP = [
    "................",
    "................",
    "................",
    "....o......o....",
    "...okko..okko...",
    "..oooppppppooo..",
    ".oqqppqqqqppqqo.",
    ".oqopppppppopqo.",
    "..oPPPPPPPPPPo..",
]
CRAB_HIDE = [  # claws over its head, eyes peeking over the desk edge
    ".oo..........oo.",
    "oqqo.oo..oo.oqqo",
    "oqqoowko.owkoqqo",
    ".ooookko.okkooo.",
]
Z = ["11111", "00010", "00100", "01000", "11111"]


def bubble(p, x, y, mark, c):
    """A speech bubble with a big pixel mark: "!" for late or broke, "Z" for asleep."""
    p.rect(x, y, x + 6, y + 7, c)
    p.rect(x + 1, y + 8, x + 2, y + 8, c)
    p.set(x + 1, y + 9, c)
    ink = (20, 14, 10)
    if mark == "!":
        p.rect(x + 3, y + 1, x + 3, y + 4, ink)
        p.set(x + 3, y + 6, ink)
    elif mark == "?":
        p.text(x + 2, y + 1, "?", ink)
    else:
        for yy, row in enumerate(Z):
            for xx, b in enumerate(row):
                if b == "1":
                    p.set(x + 1 + xx, y + 1 + yy, ink)


SHELLS = [  # each crew's crab gets its own shell color, so the office isn't one crab copied six times
    ((132, 64, 146), (88, 40, 100), (180, 112, 192)),   # purple
    ((52, 120, 150), (30, 78, 102), (98, 170, 196)),    # blue
    ((176, 92, 60), (120, 58, 36), (220, 140, 100)),    # rust
    ((64, 136, 92), (38, 90, 60), (112, 186, 136)),     # green
    ((170, 140, 60), (116, 92, 34), (214, 188, 104)),   # brass
    ((150, 70, 96), (100, 42, 64), (196, 118, 142)),    # rose
]


def desk(p, x, y, name, state, shell=0):
    """One crew: crab behind a desk with a monitor; the name under it."""
    body, dark, light = SHELLS[shell % len(SHELLS)]
    pal = {**PAL, "p": body, "P": dark, "q": light}
    if state not in STATES:
        state = "broke"  # a state word we don't know is never shown as fine
    if state == "nodata":
        bubble(p, x + 30, y - 4, "?", DIM)  # nobody at the desk: the manager couldn't read these robots
    elif state == "broke":
        p.sprite(x + 12, y + 4, CRAB_HIDE, pal)
        bubble(p, x + 30, y - 4, "!", RED)
    elif state == "asleep":
        p.sprite(x + 12, y - 1, CRAB_SLEEP, pal)
        bubble(p, x + 30, y - 4, "Z", DIM)
        p.set(x + 17, y + 8, SWEAT)  # a little drool
        p.set(x + 17, y + 9, SWEAT)
    elif state == "busy":
        p.sprite(x + 12, y - 1, CRAB_TYPE, pal)
        p.rect(x + 13, y + 8, x + 26, y + 9, CASE2)  # the keyboard
        for k in range(x + 14, x + 26, 2):
            p.set(k, y + 8, CASE)
    else:
        p.sprite(x + 12, y - 1, CRAB_UP, pal)
    if state == "late":
        bubble(p, x + 30, y - 4, "!", AMBER)
    # desk top and front
    p.rect(x, y + 10, x + 31, y + 10, CASE3)
    p.rect(x, y + 11, x + 31, y + 11, DESK)
    p.rect(x + 1, y + 12, x + 30, y + 16, DESK2)
    p.rect(x + 2, y + 17, x + 3, y + 19, DESK2)
    p.rect(x + 28, y + 17, x + 29, y + 19, DESK2)
    # monitor on the left of the desk, screen toward us
    p.rect(x + 1, y + 1, x + 9, y + 8, CASE)
    p.rect(x + 9, y + 2, x + 9, y + 8, CASE2)
    p.rect(x + 4, y + 9, x + 6, y + 9, CASE2)
    screen = {"busy": MINT, "asleep": SCR, "late": AMBER, "broke": RED, "nodata": SCR}[state]
    p.rect(x + 2, y + 2, x + 8, y + 7, SCR if state != "broke" else (90, 20, 32))
    if state == "busy":
        for i, ln in enumerate((5, 3, 6, 2)):
            p.rect(x + 3, y + 3 + i, x + 2 + ln, y + 3 + i, MINT)
    elif state == "late":
        p.rect(x + 5, y + 3, x + 5, y + 5, AMBER)
        p.rect(x + 5, y + 5, x + 7, y + 5, AMBER)
        p.set(x + 4, y + 2, AMBER)
        p.set(x + 6, y + 2, AMBER)
    elif state == "asleep":  # fish screensaver
        fish = (40, 96, 74)
        for fx, fy in ((3, 3), (3, 5), (4, 4), (5, 3), (6, 3), (5, 4), (6, 4), (7, 4), (5, 5), (6, 5)):
            p.set(x + fx, y + fy, fish)
    elif state == "broke":
        for k in range(5):
            p.set(x + 3 + k, y + 3 + k * 4 // 5, screen)
            p.set(x + 7 - k, y + 3 + k * 4 // 5, screen)
    p.set(x + 8, y + 8, {"busy": MINT, "asleep": (40, 70, 56), "late": AMBER, "broke": RED, "nodata": OUT}[state])  # power light
    p.text(x + (32 - text_width(name)) // 2, y + 21, name, {"broke": RED, "late": AMBER, "nodata": DIM}.get(state, INK))


MANAGER = [
    ".oo..........",
    "oqqo.oo.oo...",
    "oqqo.ow.ow...",
    ".oqookookoo..",
    "..oqpppppppo.",
    "..opqqqqqqpo.",
    "..oPpppppPpo.",
    "...r.r..r.r..",
    "..r..r..r..r.",
]


def manager(p, x, y, state="busy", age=0.0):
    """The manager. state: the worst of its own robots. age: hours since it last read everything; over half an
    hour it's asleep at its desk and its label says how old the picture is. age None: it couldn't read at all."""
    p.sprite(x, y, MANAGER, PAL)
    if age is None:
        bubble(p, x + 18, y - 6, "?", RED)
    elif age > 0.5:
        bubble(p, x + 18, y - 6, "Z", DIM)
    elif state == "nodata":  # some reads failed this pass: the picture may be missing something
        bubble(p, x + 18, y - 6, "?", AMBER)
    elif state in ("late", "broke") or state not in STATES:  # one of the manager's own robots is in trouble
        bubble(p, x + 18, y - 6, "!", AMBER if state == "late" else RED)
    p.rect(x + 11, y + 2, x + 16, y + 9, CASE)  # clipboard
    p.rect(x + 13, y + 1, x + 14, y + 2, CASE2)
    for i in range(3):
        p.rect(x + 12, y + 4 + i * 2, x + 15, y + 4 + i * 2, CASE2)
    if age is None:
        p.text(x - 7, y + 12, "NO DATA", RED)
    elif age > 0.5:
        old = f"{int(age)}H OLD" if age < 48 else f"{min(int(age // 24), 99)}D OLD"
        p.text(x + 8 - text_width(old) // 2, y + 12, old, AMBER)
    elif state == "nodata":
        p.text(x - 7, y + 12, "PARTIAL", AMBER)
    else:
        p.text(x - 7, y + 12, "MANAGER", INK)


GUEST = ["..ooo..", ".ohhho.", "ohwhwho", "ohhhhho", ".ohhho.", "..ooo..", ".ovvvo.", "ovvvvvo"]
GPAL = {"o": OUT, "v": VISIT, "V": VISIT2, "w": EYE, "h": (232, 196, 160)}


def your_desk(p, x, y, needs):
    """CH's own desk: a glowing ticket for each thing that needs him, or a green tick when nothing does."""
    p.rect(x, y + 10, x + 41, y + 10, CASE3)
    p.rect(x, y + 11, x + 41, y + 11, DESK)
    p.rect(x + 1, y + 12, x + 40, y + 16, DESK2)
    p.rect(x + 2, y + 17, x + 3, y + 19, DESK2)
    p.rect(x + 38, y + 17, x + 39, y + 19, DESK2)
    p.rect(x + 1, y + 5, x + 4, y + 9, CASE)  # CH's coffee mug
    p.rect(x + 2, y + 6, x + 3, y + 6, (80, 50, 30))
    p.set(x, y + 6, CASE)
    p.set(x, y + 7, CASE)
    if needs == 0:  # steams only when everything's clear on fresh data (old or partial data passes None)
        for sx, sy in ((2, 3), (3, 2), (2, 1), (3, 0)):
            p.set(x + sx, y + sy, (170, 180, 175))
    if needs is None:  # the manager couldn't read: never say "all clear"
        p.text(x + (42 - text_width("YOU: ?")) // 2, y + 21, "YOU: ?", RED)
        return
    needs = max(0, needs)
    if needs:
        for k in range(min(needs, 3)):  # a short stack of glowing tickets
            tx, ty = x + 8 + k * 9, y + 1 - (k % 2)
            p.rect(tx - 2, ty - 2, tx + 8, ty + 10, (60, 48, 22))  # the glow
            p.rect(tx - 1, ty - 1, tx + 7, ty + 9, (120, 86, 28))
            p.rect(tx, ty, tx + 6, ty + 8, AMBER)
            for r in (2, 4, 6):
                p.rect(tx + 1, ty + r, tx + 5, ty + r, (150, 100, 30))
        if needs > 3:
            p.text(x + 36, y + 3, "+", AMBER)
    else:
        for dx, dy in ((14, 5), (15, 6), (16, 7), (17, 6), (18, 5), (19, 4), (20, 3), (21, 2)):
            p.rect(x + dx, y + dy, x + dx, y + dy + 1, MINT)
    label = f"YOU: {needs}" if needs else "ALL CLEAR"
    p.text(x + (42 - text_width(label)) // 2, y + 21, label, AMBER if needs else MINT)


CHALK = (150, 170, 150)


def doorway(p, x0, guests, known=True):
    """Whoever is waiting on a reply from us. guests: [(number, hours waited)]; hours None = not known. The three
    who waited longest stand in the doorway, oldest first (not known counts as oldest), each with how long on a
    tag ("5h", "2d", "?"; amber from a day). Past three, one more stands just outside, against the door post,
    and a "+N" sign hung inside the doorway counts the rest, so every person is either drawn or in N, and the
    whole line reads as the doorway's, not the manager's. Numbers and links are in the text under it."""
    guests = [g if isinstance(g, (tuple, list)) else (g, None) for g in guests]
    guests.sort(key=lambda g: -(1e9 if g[1] is None else g[1]))
    p.rect(x0, 2, x0 + 47, 29, (14, 20, 16))
    p.rect(x0, 0, x0 + 47, 1, CASE2)
    p.rect(x0, 0, x0 + 1, 29, CASE2)
    p.rect(x0 + 46, 0, x0 + 47, 29, CASE2)
    for i, (_, hours) in enumerate(guests[:3]):
        tag = wait_tag(hours)
        gx = x0 + 3 + i * 15 + (13 - text_width(tag)) // 2
        p.sprite(x0 + 6 + i * 15, 10, GUEST, GPAL)
        if hours is not None and hours >= 168:  # a week or more: they've grown a cobweb
            for wx, wy in ((0, 0), (1, 1), (2, 0), (1, 2), (0, 2), (2, 2)):
                p.set(x0 + 4 + i * 15 + wx, 8 + wy, WEB)
        late = hours is None or hours >= 24
        p.rect(gx - 1, 20, gx + text_width(tag), 26, AMBER if late else CASE3)
        p.text(gx, 21, tag, OUT if late else EYE)
    outside = guests[3:4]
    if outside:  # the line spills out of the door
        p.sprite(x0 - 8, 18, GUEST, GPAL)
    rest = len(guests) - 3 - len(outside)
    if rest > 0:
        sign = f"+{rest}"
        sx = x0 + 44 - text_width(sign)
        p.rect(sx - 1, 3, sx + text_width(sign), 9, AMBER)
        p.text(sx, 4, sign, OUT)
    if known and not guests:  # an empty blackboard reads unfinished: say so in chalk
        for line, y in (("ALL", 9), ("CAUGHT UP", 17)):
            p.text(x0 + (48 - text_width(line)) // 2, y, line, CHALK)
    label = f"WAITING: {len(guests)}" if known else "WAITING: ?"
    p.text(x0 + (48 - text_width(label)) // 2, 31, label, INK if guests else DIM)


def wait_tag(hours):
    """How long someone has waited, in 3 letters at most: "5h", "2d", "?" when not known, "99+" past 99 days."""
    if hours is None:
        return "?"
    if hours < 24:
        return f"{int(hours)}h"
    days = int(hours // 24)
    return f"{days}d" if days < 100 else "99+"


# Every robot job sits at exactly one desk (CH 12-12: "what if one breaks that isn't there"). A workflow file name
# counts in every repo it's in; Night Clerk's jobs on the PC are "clerk:<job>". A job that isn't listed here still
# gets watched: it lands on the manager's desk as "not on a desk yet", so nothing goes unseen.
DESKS = {
    "GREETER": "Talks to people: hellos, thanks, labels, outreach (muted for outside contributors)",
    "CHECKS": "Tests, safety scans, code starter issues and the checks on every pull request",
    "DOCS": "Keeps READMEs, docs and listings readable and right",
    "PAGES": "Builds the pictures, pages and games people look at",
    "RELEASES": "Ships new versions",
    "CLERK": "Night Clerk's night shift on CH's PC: sorts pull requests, files starter issues",
    "MANAGER": "Watches every other robot, restarts missed ones and writes the board",
}
# GitHub's own robots (no workflow file) are "github:<name>", from their dynamic/... path; see job_name().
JOBS = {
    "GREETER": "welcome.yml welcome-keeper.yml doorbell.yml bot.yml clerk:label clerk:teammate clerk:trawl_teammate",
    "CHECKS": "tests.yml test.yml proof-gate.yml proof-gate-fork.yml proof-gate-replay.yml codeql.yml scorecard.yml ship-gate.yml dependabot-auto-merge.yml links.yml "
              "fuzz.yml self-check.yml bite.yml readme-smoke.yml flaky-hunter.yml room-phone.yml lessons.yml "
              "tech-debt-scout.yml license-check.yml asset-librarian.yml backup-bundles.yml restore-drill.yml contributor-scout.yml rival-watch.yml robot-doors.yml "
              "github:dependabot-updates github:update-graph github:codeql",
    "DOCS": "docs-keeper.yml copy-desk.yml findability.yml stranger-sweep.yml stranger-read.yml desk.yml clerk:explain_back",
    "PAGES": "pages.yml playground.yml speed.yml fresh-catch.yml demos.yml rosetta.yml census.yml siege.yml art.yml "
             "fan-radar.yml insights.yml refresh.yml room.yml wall.yml company.yml repairs.yml sitemap.yml "
             "clerk:siege clerk:hunt github:pages-build-deployment",
    "RELEASES": "publish.yml release.yml release-drafter.yml sign.yml",
    "CLERK": "clerk:night_shift clerk:night_sort clerk:shelf clerk:scout",
    "MANAGER": "front-desk.yml watchdog.yml heartbeat.yml room-issue.yml room-note.yml clerk:wake",
}
DESK_OF = {job: desk for desk, jobs in JOBS.items() for job in jobs.split()}
WORST = {"broke": 4, "late": 3, "busy": 1, "asleep": 0}


def job_name(path):
    """A workflow's job name for JOBS: ".github/workflows/x.yml" -> "x.yml"; GitHub's own
    "dynamic/dependabot/dependabot-updates" -> "github:dependabot-updates"."""
    name = path.rstrip("/").split("/")[-1]
    return f"github:{name}" if path.startswith("dynamic/") else name


# side projects CH isn't working on (12-12: "honestly dont really care very much about these"): their robots run
# only by hand, so they're left off the office instead of standing in "not on a desk yet"
IGNORED_REPOS = {"connabyss/above-your-pay-grade"}


def sort_robots(rows):
    """rows: [(repo, job, state, url)] for EVERY robot the manager read this pass, not just the ones shown.
    Returns (crews, boss, trouble):
    - crews = [(desk, worst state of its jobs)] for draw(), 6 desks; a desk with no rows is "nodata";
    - boss = the worst state of the manager's own desk (where jobs not in JOBS land too);
    - trouble = [(desk, repo, job, state, url)] for each late or broken job, any state word we don't know
      (counted as broke), and any job not on a desk, worst first, to list under the picture by name with a link."""
    worst, trouble = {d: "nodata" for d in DESKS}, []
    for repo, job, state, url in rows:
        if repo in IGNORED_REPOS:
            continue
        desk = DESK_OF.get(job, "MANAGER")
        if state not in WORST:
            state = "broke"
        shown = state if job in DESK_OF or WORST[state] >= WORST["late"] else "late"  # a robot with no desk is the
        # manager's to sort out, so it raises the manager's hand: every robot counted in trouble shows in the picture
        if worst[desk] == "nodata" or WORST[shown] > WORST[worst[desk]]:
            worst[desk] = shown
        if state in ("late", "broke") or job not in DESK_OF:
            trouble.append((desk, repo, job if job in DESK_OF else f"{job} (not on a desk yet)", state, url))
    trouble.sort(key=lambda t: -WORST[t[3]])
    return [(d, worst[d]) for d in DESKS if d != "MANAGER"], worst["MANAGER"], trouble


def draw(crews, guests=(), needs=0, boss="busy", age=0.0, partial=False):
    """crews: [(desk, state)] from sort_robots(), 6 desks. guests: see doorway(). needs: how many things only CH
    can do. boss: the worst state of the manager's own robots. age: hours since the manager last read
    everything (None: it couldn't). partial: some reads failed this pass, so the counts aren't known. Exactly 6
    desks."""
    if len(crews) != 6:
        raise ValueError(f"the office has 6 desks, got {len(crews)}")
    p = Pic()
    for y in range(H):
        for x in range(W):
            p.px[y][x] = FLOOR2 if ((x // 8) + (y // 8)) % 2 else FLOOR
    old = age is None or age > 2  # an old picture never claims "all clear"
    your_desk(p, 4, 8, None if old or partial else needs)
    manager(p, 56, 16, boss, age)
    doorway(p, 100, list(guests), known=age is not None and not partial)
    for i, (name, state) in enumerate(crews):
        desk(p, 4 + (i % 3) * 49, 50 + (i // 3) * 31, name, state, i)
    if sum(state == "broke" for _n, state in crews) >= 3:  # a bad night: the manager sweats
        p.rect(54, 17, 54, 18, SWEAT)
        p.set(54, 16, SWEAT)
    return p
