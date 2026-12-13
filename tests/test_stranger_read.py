"""The script half of the stranger read (.github/stranger_read.py): only words a pull request adds are judged."""
import importlib.util
import subprocess
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("stranger_read", Path(__file__).parents[1] / ".github" / "stranger_read.py")
sr = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sr)


def git(root, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True,
                   capture_output=True)


def test_selftest_passes():
    sr.selftest()


def test_only_added_lines_on_stranger_pages_count(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "README.md").write_text("Old text with a colour in it.\n", encoding="utf-8")
    (tmp_path / "bot").mkdir()
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()
    (tmp_path / "README.md").write_text("Old text with a colour in it.\nNo maths needed.\n", encoding="utf-8")
    (tmp_path / "bot" / "NOTES.md").write_text("The shelf job in maths.\n", encoding="utf-8")  # robot docs: skipped
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "head")
    assert sr.read(base, str(tmp_path)) == [("README.md", 2, 'US English: "maths" is "math"')]
