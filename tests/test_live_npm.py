"""bite live on a JavaScript project: the check a coding AI gets the moment it says "fixed", but on an npm
project whose change isn't committed yet. Every other live test here uses Python and pytest; this one runs
Node's built-in runner (`node --test`: nothing to install, no network) and edits shop.js without committing,
the way a live session leaves the working tree. The project is the one in test_npm_project.py; the two ways
to run the check are the ones in test_live.py."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
import live  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("npm") is None, reason="needs Node.js")

PACKAGE = '{\n  "name": "shop",\n  "version": "1.0.0",\n  "scripts": {"test": "node --test"}\n}\n'
START = {
    "package.json": PACKAGE,
    "shop.js": "exports.total = (xs) => xs.reduce((a, b) => a + b, 0);\n"
               "exports.label = (name) => name;\n",
    "test/shop.test.js": "const test = require('node:test');\nconst assert = require('node:assert');\n"
                         "const { total } = require('../shop');\n\n"
                         "test('total of one', () => assert.strictEqual(total([1]), 1));\n",
}
# Nothing tests labels, so trimming one changes no test result.
UNNOTICED = START["shop.js"].replace("(name) => name;", "(name) => name.trim();")
# Rounds the total, and comes with the test that guards it: 0.1 + 0.2 isn't 0.3 until it rounds.
NOTICED = ("exports.total = (xs) => Math.round(xs.reduce((a, b) => a + b, 0) * 100) / 100;\n"
           "exports.label = (name) => name;\n")
NOTICED_TEST = ("const test = require('node:test');\nconst assert = require('node:assert');\n"
                "const { total } = require('../shop');\n\n"
                "test('total rounds to cents', () => assert.strictEqual(total([0.1, 0.2]), 0.3));\n")


def write(root, name, text):
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8", newline="\n")


def make(root):
    """The starting project, committed. The change comes after, and stays uncommitted."""
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    for name, text in START.items():
        write(root, name, text)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                    "commit", "-q", "-m", "Start"], cwd=root, check=True)
    return root


def stop(root):
    return live.hook({"session_id": "s1", "cwd": str(root), "stop_hook_active": False, "transcript_path": ""})


def test_a_change_no_test_notices_is_named(tmp_path):
    root = make(tmp_path / "shop")
    write(root, "shop.js", UNNOTICED)  # not committed
    r = live.check(root)
    assert r["status"] == "unguarded" and r["code"] == ["shop.js"], r
    assert "no test noticed the change to shop.js" in live.say(r)
    out = stop(root)
    assert out.get("decision") == "block" and "shop.js" in out["reason"], out


def test_a_change_a_new_test_fails_without_gets_a_tick(tmp_path):
    root = make(tmp_path / "shop")
    write(root, "shop.js", NOTICED)
    write(root, "test/rounding.test.js", NOTICED_TEST)  # both not committed
    r = live.check(root)
    assert r["status"] == "guarded" and r["code"] == ["shop.js"], r
    # node names the test that noticed (TAP on node 20-22, spec format on node 24): the message repeats it.
    assert "`total rounds to cents`" in live.say(r), r
    out = stop(root)
    assert ("decision" not in out and "✅" in out["systemMessage"]
            and "total rounds to cents" in out["systemMessage"]), out
