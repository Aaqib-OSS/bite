"""Offline checks for .github/office.py, the pixel office at the top of the robot room's board."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("office", ROOT / ".github" / "office.py")
office = importlib.util.module_from_spec(spec)
spec.loader.exec_module(office)

# Every robot CH had on 12-12 (workflow files in bite, trawl, past-forever, connabyss and the site, plus Night
# Clerk's jobs on his PC). A new robot goes here and into office.JOBS together.
ROBOTS_1212 = """
bite.yml bot.yml codeql.yml copy-desk.yml dependabot-auto-merge.yml docs-keeper.yml doorbell.yml findability.yml
front-desk.yml fuzz.yml links.yml publish.yml readme-smoke.yml release-drafter.yml room-issue.yml scorecard.yml
self-check.yml ship-gate.yml stranger-sweep.yml tech-debt-scout.yml license-check.yml asset-librarian.yml backup-bundles.yml restore-drill.yml contributor-scout.yml rival-watch.yml tests.yml welcome-keeper.yml welcome.yml
flaky-hunter.yml fresh-catch.yml pages.yml playground.yml release.yml speed.yml test.yml
census.yml demos.yml rosetta.yml siege.yml sign.yml
art.yml desk.yml fan-radar.yml heartbeat.yml insights.yml lessons.yml refresh.yml room.yml wall.yml watchdog.yml
company.yml repairs.yml room-phone.yml sitemap.yml
clerk:label clerk:siege clerk:shelf clerk:teammate clerk:trawl_teammate clerk:hunt clerk:scout clerk:explain_back
clerk:night_shift clerk:night_sort clerk:wake
github:dependabot-updates github:update-graph github:codeql github:pages-build-deployment
""".split()


def test_every_robot_sits_at_exactly_one_desk():
    homeless = [job for job in ROBOTS_1212 if job not in office.DESK_OF]
    assert not homeless, f"robots with no desk: {homeless}"
    listed = [job for jobs in office.JOBS.values() for job in jobs.split()]
    assert len(listed) == len(set(listed)), "a robot is at two desks"
    assert set(office.JOBS) == set(office.DESKS)


def test_our_own_workflows_all_have_a_desk():
    for f in (ROOT / ".github" / "workflows").glob("*.yml"):
        assert f.name in office.DESK_OF, f"{f.name} has no desk in office.JOBS"


def test_one_broken_robot_turns_its_desk_red_and_is_named_with_its_run():
    rows = [("connabyss/trawl", "speed.yml", "busy", "u1"), ("connabyss/connabyss", "wall.yml", "broke", "run/9"),
            ("connabyss/bite", "tests.yml", "busy", "u3"), ("connabyss/bite", "front-desk.yml", "late", "run/4")]
    crews, boss, trouble = office.sort_robots(rows)
    assert dict(crews)["PAGES"] == "broke" and dict(crews)["CHECKS"] == "busy" and boss == "late"
    assert dict(crews)["RELEASES"] == "nodata" and "MANAGER" not in dict(crews)
    assert trouble[0] == ("PAGES", "connabyss/connabyss", "wall.yml", "broke", "run/9")
    assert ("MANAGER", "connabyss/bite", "front-desk.yml", "late", "run/4") in trouble


def test_a_robot_with_no_desk_is_still_watched_and_wakes_the_manager_when_it_breaks():
    crews, boss, trouble = office.sort_robots([("connabyss/bite", "brand-new.yml", "broke", "u")])
    assert trouble == [("MANAGER", "connabyss/bite", "brand-new.yml (not on a desk yet)", "broke", "u")]
    assert boss == "broke"


def test_a_state_word_we_dont_know_counts_as_broken_never_asleep():
    crews, _, trouble = office.sort_robots([("connabyss/bite", "tests.yml", "failure", "u")])
    assert dict(crews)["CHECKS"] == "broke" and trouble[0][3] == "broke"


def test_no_data_never_looks_like_a_calm_night():
    crews, boss, _ = office.sort_robots([])
    assert {s for _, s in crews} == {"nodata"} and boss == "nodata"
    calm = office.draw([(d, "asleep") for d, _ in crews]).px
    assert office.draw(crews).px != calm
    assert office.draw([(d, "asleep") for d, _ in crews], age=3).px != calm  # a stale picture says so
    assert office.draw([(d, "asleep") for d, _ in crews], age=None).px != calm  # so does a failed read


def test_githubs_own_robots_have_a_desk():
    for path in ("dynamic/dependabot/dependabot-updates", "dynamic/dependabot/update-graph",
                 "dynamic/github-code-scanning/codeql", "dynamic/pages/pages-build-deployment"):
        assert office.job_name(path) in office.DESK_OF, path
    assert office.job_name(".github/workflows/tests.yml") == "tests.yml"


def test_the_office_has_exactly_six_desks_and_refuses_a_seventh():
    crews, _, _ = office.sort_robots([])
    assert len(crews) == 6
    try:
        office.draw(crews + [("NEW", "busy")])
    except ValueError:
        return
    raise AssertionError("a seventh desk was dropped without a word")


def test_wait_tags_are_honest():
    assert [office.wait_tag(h) for h in (0.1, 23.9, 24, 25, 99 * 24, 10000, None)] == \
        ["0h", "23h", "1d", "1d", "99d", "99+", "?"]


def test_the_doorway_draws_or_counts_every_person():
    crews, _, _ = office.sort_robots([])

    def picture(guests):
        return office.draw(crews, guests).px
    sign = [(x, y) for y in range(3, 10) for x in range(120, 146)]  # the sign hangs inside the doorway
    empty = picture([(i, 1) for i in range(3)])  # 3 in the door: no sign, nobody outside (and no chalk line)
    four = picture([(i, 1) for i in range(4)])  # 3 in the door + 1 outside: no sign needed
    assert all(four[y][x] == empty[y][x] for x, y in sign)
    outside = [(x, y) for y in range(18, 26) for x in range(92, 99)]
    assert any(four[y][x] != empty[y][x] for x, y in outside)
    eight = picture([(i, 1) for i in range(8)])  # 3 + 1 + a "+4" sign
    assert any(eight[y][x] == office.AMBER for x, y in sign)
    between = [(x, y) for y in range(0, 30) for x in range(74, 91)]  # nothing of the line next to the manager
    assert all(eight[y][x] == empty[y][x] for x, y in between)
    tags = [(x, y) for y in range(20, 27) for x in range(100, 148)]
    assert any(picture([(1, 24)])[y][x] == office.AMBER for x, y in tags)  # a full day: amber
    assert any(picture([1])[y][x] == office.AMBER for x, y in tags)  # wait not known: amber "?", not "0h"
    assert not any(picture([(1, 23.9)])[y][x] == office.AMBER for x, y in tags)


def test_your_desk_label_fits_under_your_desk():
    for needs in (0, 1, 12):
        label = f"YOU: {needs}" if needs else "ALL CLEAR"
        assert office.text_width(label) <= 42, label  # wider runs into the manager's name


def test_a_failed_read_never_says_all_clear_or_nobody_waiting():
    crews, _, _ = office.sort_robots([])
    failed, clear = office.draw(crews, age=None).px, office.draw(crews).px
    you = [(x, y) for y in range(29, 35) for x in range(4, 46)]
    door = [(x, y) for y in range(31, 36) for x in range(100, 150)]
    assert any(failed[y][x] != clear[y][x] for x, y in you)
    assert any(failed[y][x] != clear[y][x] for x, y in door)


def test_day_and_hour_tags_use_shapes_that_cant_be_read_as_zero():
    assert office.FONT["d"] != office.FONT["0"] and office.FONT["d"] != office.FONT["D"]
    assert office.text_width("13d") == office.text_width("130")


def test_chs_coffee_only_steams_when_all_is_clear_on_fresh_data():
    crews, _, _ = office.sort_robots([])
    steam = [(4 + dx, 8 + dy) for dx, dy in ((2, 3), (3, 2), (2, 1), (3, 0))]

    def steaming(**k):
        px = office.draw(crews, **k).px
        return all(px[y][x] == (170, 180, 175) for x, y in steam)
    assert steaming(needs=0)
    assert not steaming(needs=2)  # work waiting: the coffee's gone cold
    assert not steaming(needs=0, age=5)  # an old picture never looks relaxed
    assert not steaming(needs=0, age=None)  # nor one the manager couldn't read


def test_a_working_crab_types_and_a_sleeping_one_has_a_fish_screensaver():
    busy = office.draw([(d, "busy") for d in list(office.DESKS)[:6]]).px
    asleep = office.draw([(d, "asleep") for d in list(office.DESKS)[:6]]).px
    keyboard = [(x, 58) for x in range(17, 31)]  # first desk at (4, 50): keys at y + 8
    assert sum(busy[y][x] in (office.CASE, office.CASE2) for x, y in keyboard) >= 12
    assert not any(asleep[y][x] in (office.CASE, office.CASE2) for x, y in keyboard)
    assert asleep[54][9] == (40, 96, 74) and busy[54][9] != (40, 96, 74)  # a fish fin on the dark screen


def test_side_projects_ch_isnt_working_on_never_stand_in_the_office():
    # CH 12-12 on above-your-pay-grade's hand-run robots listed as "not on a desk yet": "honestly dont really care"
    rows = [("connabyss/above-your-pay-grade", "screens.yml", "broke", "u"), ("connabyss/bite", "tests.yml", "busy", "t")]
    crews, boss, trouble = office.sort_robots(rows)
    assert trouble == [] and boss == "nodata" and dict(crews)["CHECKS"] == "busy"


def test_every_robot_counted_in_trouble_shows_in_the_picture():
    # CH 12-12 live board: "Robots in trouble: 4" over a picture with one alarmed desk; the other 3 had no desk
    rows = [("connabyss/site", "sitemap.yml", "late", "u"), ("connabyss/x", "new.yml", "busy", "n"),
            ("connabyss/bite", "tests.yml", "broke", "t")]
    crews, boss, trouble = office.sort_robots(rows)
    shown = dict(crews, MANAGER=boss)
    assert trouble and all(shown[d] in ("late", "broke") for d, *_ in trouble)


def test_an_empty_waiting_board_says_all_caught_up_in_chalk():
    crews = [(d, "busy") for d in office.DESKS if d != "MANAGER"]
    board = lambda pic: [pic.px[y][x] for y in range(8, 24) for x in range(102, 146)]
    empty, unknown = office.draw(crews, [], 0), office.draw(crews, [], 0, age=None)
    assert office.CHALK in board(empty) and office.CHALK not in board(unknown)
    assert office.CHALK not in board(office.draw(crews, [("5", 2)], 0))
