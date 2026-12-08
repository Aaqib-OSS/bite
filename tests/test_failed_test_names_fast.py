"""Reading failing test names from test output must stay quick on any line (CodeQL alert #3: a pytest line full of
"::" made the old pattern backtrack for ever, so one odd line of output could hang Bite)."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import recent  # noqa: E402

KIT = Path(__file__).resolve().parent.parent


def test_a_line_full_of_colons_does_not_hang():
    # Run in its own process with a time limit, so a slow pattern fails the test instead of hanging the suite.
    code = "import recent; recent.caught_by('FAILED ' + '::' * 40 + ' ')"
    subprocess.run([sys.executable, "-c", code], cwd=KIT, timeout=10, check=True)


def test_pytest_names_still_read_the_last_part():
    assert recent.caught_by("FAILED tests/t.py::TestA::test_one - assert 1 == 2\n") == "`test_one`"
    assert recent.caught_by("FAILED tests/t.py::test_two[a-b]\n") == "`test_two[a-b]`"
    assert recent.caught_by("ERROR tests/t.py::TestA::TestB::test_three\n") == "`test_three`"


def test_node_test_names_the_failing_test_in_tap_and_spec_output():
    # node --test writes TAP when it isn't on a terminal (node 20-22), naming the failure on a "not ok" line.
    assert recent.caught_by("not ok 1 - total rounds to cents\n") == "`total rounds to cents`"
    assert recent.caught_by("    not ok 2 - a nested subtest fails\n") == "`a nested subtest fails`"
    # A SKIP or TODO directive is not a failure, with or without a reason after it.
    assert recent.caught_by("ok 3 - names things # SKIP\n") == ""
    assert recent.caught_by("not ok 4 - expected to flake # TODO\n") == ""
    assert recent.caught_by("not ok 5 - a todo test # TODO will write later\n") == ""
    assert recent.caught_by("ok 6 - a skipped test # SKIP not ready yet\n") == ""
    # node 24's default reporter (spec format) names the failure the same way, with a decimal duration.
    assert recent.caught_by("✖ a real failure (1.3139ms)\n") == "`a real failure`"
    assert recent.caught_by("✕ a jest failure (5 ms)\n") == "`a jest failure`"


def test_node_spec_summary_heading_and_todo_lines_are_not_failures():
    # node's spec reporter with one todo test and one real failure: the todo line carries "# reason" after its
    # duration, and the summary heading repeats every ✖ line. Only the real failure is a failing test.
    out = ("✖ todo thing (1.51ms) # later\n✖ real failure (0.25ms)\n✖ failing tests:\n\n"
           "✖ todo thing (1.51ms) # later\n✖ real failure (0.25ms)\n")
    assert recent.caught_by(out) == "`real failure`"
    assert recent.caught_by("✖ failing tests:\n") == ""
    # A real failure whose name holds duration-like text still ends in its own duration, so it keeps its full name.
    assert recent.caught_by("✖ parses (1ms) # comment (3.2ms)\n") == "`parses (1ms) # comment`"
