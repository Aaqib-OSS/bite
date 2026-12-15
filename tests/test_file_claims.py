"""Bite writes its own files in the project (`.git/bite/` settings and state, `bite_proof/` reports), so the docs,
the skill and the MCP tool descriptions must never promise it "never touches" the user's files. A reviewer caught
that promise in a listing copied from the skill (naodeng/awesome-qa-skills PR 64)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# What strangers and coding AIs read: docs, READMEs, the skill, the plugins, and the MCP server's tool descriptions.
READ_BY_USERS = ["README.md", "AGENTS.md", "bite_mcp.py", *[str(p.relative_to(ROOT)) for p in sorted(
    [*ROOT.glob("docs/**/*.md"), *ROOT.glob("skills/**/*.md"), *ROOT.glob("plugin*/**/*.md")])]]
TOUCH = re.compile(r"never touch\w*\s+(?:the user's|your)\s+(?:files|working tree|project)"
                   r"|(?:files|working tree|project)\s+(?:are|is)\s+never\s+touched"
                   # The copy isn't a sandbox: the project's tests run with the user's rights and can write outside
                   # it. Only Bite's own steps never change the user's code, so say "Bite itself" / "Bite's own steps".
                   r"|(?:code|files)\s+(?:are|is)\s+never\s+changed|\bit never changes (?:your|the user's) files", re.I)


def test_nothing_promises_bite_never_touches_the_users_files():
    found = [f"{name}: {m.group(0)!r}" for name in READ_BY_USERS
             for m in TOUCH.finditer((ROOT / name).read_text(encoding="utf-8"))]
    assert not found, "Bite writes .git/bite/ and bite_proof/, so say what it writes instead: " + "; ".join(found)


def test_the_skill_says_what_bite_writes():
    text = (ROOT / "skills" / "bite-verify-fix" / "SKILL.md").read_text(encoding="utf-8")
    assert ".git/bite/" in text and "bite_proof/" in text


def test_the_skill_says_the_tests_run_with_the_users_rights():
    text = (ROOT / "skills" / "bite-verify-fix" / "SKILL.md").read_text(encoding="utf-8")
    assert "Bite\nitself never changes" in text or "Bite itself never changes" in text
    assert "user's rights" in text
