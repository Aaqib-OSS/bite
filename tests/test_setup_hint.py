"""A project whose tests read its own installed version (click, via importlib.metadata) fails on a fresh clone
until it is installed itself. `bite --free https://github.com/pallets/click` stopped with "Fix the tests first",
which sends a newcomer to fix tests that aren't broken. Bite names the real first step instead."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import recent  # noqa: E402


def test_missing_package_metadata_asks_to_install_the_project():
    why = "tests/test_basic.py::test_version failed: PackageNotFoundError: No package metadata was found for click"
    hint = recent.setup_hint(why)
    assert "pip install -e ." in hint and "(click isn't)" in hint
    assert "Fix the tests first" not in hint
    cut = recent.setup_hint("test_shop failed: importlib.metadata.PackageNotFoundError: No ...")
    assert "pip install -e ." in cut and "isn't)" not in cut


def test_a_missing_tool_and_a_real_failure_keep_their_old_hints():
    assert recent.setup_hint("pytest-xdist isn't installed: python -m pip install pytest-xdist").startswith("Install")
    assert recent.setup_hint("test_total failed: AssertionError: 3 != 4") == "Fix the tests first. "
