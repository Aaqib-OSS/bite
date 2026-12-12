"""The pre-commit hook is part of Bite's public interface."""

import re
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent


def test_bite_live_pre_commit_hook_is_registered():
    manifest = (KIT / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")

    assert re.search(r"(?m)^- id: bite-live$", manifest)
    assert re.search(r"(?m)^  entry: bite live$", manifest)
    assert re.search(r"(?m)^  pass_filenames: false$", manifest)
    assert re.search(r"(?m)^  language: python$", manifest)
    assert re.search(r"(?m)^  always_run: true$", manifest)
