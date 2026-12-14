"""The paid helper bots (referee, auto-fixer, weekly helper) moved to Night Clerk on CH's PC, which runs a local model
for free. Since 12-09 no workflow uses a paid key at all: the @claude workflow (never used) is gone and the
self-check no longer writes tests with the key (CH: zero running costs, the API credit ran out)."""

from pathlib import Path

FLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"


def test_no_workflow_spends_a_paid_ai_key():
    # 12-09, CH: "switch any api we possibly can to the free models". Nothing in Actions may call a paid AI.
    # One exception (12-13): Proof Gate may hold an OpenRouter key, because .github/proof_gate.py only ever calls
    # OpenRouter models whose id ends in ":free" (tests/test_proof_gate.py checks that), so it can't spend money.
    free_only = {"proof-gate.yml", "proof-gate-fork.yml", "proof-gate-replay.yml"}
    for w in sorted(FLOWS.glob("*.yml")):
        text = w.read_text(encoding="utf-8")
        for paid in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY", "anthropics/claude-code-action",
                     "claude-agent-sdk"):
            if paid == "OPENROUTER_API_KEY" and w.name in free_only:
                continue
            assert paid not in text, (w.name, paid)
    assert not (FLOWS / "claude.yml").exists()


def test_the_paid_helper_bots_moved_to_night_clerk():
    # 12-02, CH: no paid API calls for the helper bots ("more doing what the night clerk does"). The referee, the
    # fixer (now suggestions only) and the weekly idea run in bot/night_clerk.py on the local model.
    for gone in ("bot-referee.yml", "bot-autofix.yml", "weekly-helper.yml"):
        assert not (FLOWS / gone).exists()
    # and their scripts with them, so nothing half-wired is left for someone to start again by mistake
    scripts = FLOWS.parent / "scripts"
    for gone in ("referee_ask.py", "referee_gather.py", "autofix_gather.py", "autofix_reply.py"):
        assert not (scripts / gone).exists(), gone
    clerk = (FLOWS.parent.parent / "bot" / "night_clerk.py").read_text(encoding="utf-8")
    assert "def referee(" in clerk and "def idea_all(" in clerk


def test_a_crash_find_opens_an_issue_but_a_security_find_stays_private():
    # 12-09: the crash hunt found a real crash (fixed in #383), but the run only emailed the maintainer and the next
    # random run passed, so the find nearly vanished. A crash is a plain bug: it opens one public issue outside pull
    # requests. The security hunt (job "hunt") must never write its find anywhere public (SECURITY.md).
    text = (FLOWS / "fuzz.yml").read_text(encoding="utf-8")
    hunt, rest = text.split("\n  crashes:\n", 1)
    crashes, report = rest.split("\n  report:\n", 1)
    assert "gh issue create" not in hunt and "issues: write" not in hunt and "upload-artifact" not in hunt
    # only the report job, which runs none of Bite's code, may write issues
    assert "issues: write" not in crashes and "gh issue create" not in crashes and "name: crash" in crashes
    assert "needs: crashes" in report and "github.event_name != 'pull_request'" in report
    assert "issues: write" in report and "gh issue create" in report and "actions/checkout" not in report
    assert "--label fuzz --state open" in report  # one open issue at a time, not one per run
    assert "for t in 1 2 3" in report  # a failed lookup is retried, never read as "already open"
