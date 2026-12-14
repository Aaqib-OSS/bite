"""Offline checks for .github/rival_watch.py: made-up GitHub answers, no network. Runs under pytest or on its own
(python3 tests/<this file>)."""
import base64
import datetime as dt
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("rival_watch", ROOT / ".github" / "rival_watch.py")
rw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rw)

FLOW = (ROOT / ".github" / "workflows" / "rival-watch.yml").read_text(encoding="utf-8")
NOW = dt.datetime(2026, 12, 14, 3, 17, tzinfo=dt.timezone.utc)
RIVALS = [{"name": "mutmut", "repo": "boxed/mutmut", "does": "x"},
          {"name": "PIT", "repo": "hcoles/pitest", "does": "y"}]


def failed(message):
    """The error gh raises, with its message the way gh prints it."""
    return subprocess.CalledProcessError(1, "gh", stderr=f"gh: {message}")


def release(tag, link=None):
    return {"tag_name": tag, "html_url": link or f"https://github.com/x/y/releases/tag/{tag}"}


def stored(result):
    """What GitHub's contents answer looks like for a file holding result."""
    text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    return {"sha": "old", "content": base64.b64encode(text.encode()).decode() + "\n"}


def test_the_list_is_the_four_mutation_testers_the_maintainer_named():
    rivals = rw.load_rivals()
    assert [r["repo"] for r in rivals] == ["boxed/mutmut", "sixty-north/cosmic-ray",
                                           "stryker-mutator/stryker-js", "hcoles/pitest"]
    assert all(r["name"] and r["does"] and r["repo"].count("/") == 1 for r in rivals)


def test_the_newest_release_is_used_when_there_is_one(monkeypatch):
    asked = []

    def run(path):
        asked.append(path)
        if path.endswith("/tags?per_page=100"):
            return [{"name": "v3.5.0"}, {"name": "v3.4.0"}]
        return release("v3.5.0", "https://github.com/boxed/mutmut/releases/tag/v3.5.0")
    monkeypatch.setattr(rw, "gh", run)
    assert rw.latest_of("boxed/mutmut") == ("v3.5.0", "https://github.com/boxed/mutmut/releases/tag/v3.5.0")
    assert asked == ["repos/boxed/mutmut/releases/latest", "repos/boxed/mutmut/tags?per_page=100"]


def answers(latest, *tags):
    return lambda path: [{"name": t} for t in tags] if "/tags?" in path else release(latest)


def test_a_tag_newer_than_the_last_release_wins(monkeypatch):
    # mutmut on 2026-12-14: the last GitHub release was 3.8.0, while 3.10.0 was tagged and on PyPI
    monkeypatch.setattr(rw, "gh", answers("3.8.0", "3.10.0", "3.9.0", "3.8.1", "3.8.0"))
    assert rw.latest_of("boxed/mutmut") == ("3.10.0", "https://github.com/boxed/mutmut/tree/3.10.0")


def test_a_tag_that_is_not_a_plain_version_never_beats_the_release(monkeypatch):
    monkeypatch.setattr(rw, "gh", answers("1.31.0", "build-number-3", "other-tool-9.0.0", "v2.0.0-rc1", "1.31.0"))
    assert rw.latest_of("hcoles/pitest")[0] == "1.31.0"


def test_a_version_tag_with_a_release_prefix_counts(monkeypatch):
    monkeypatch.setattr(rw, "gh", answers("release/v8.8.0", "v8.3.8", "release/v8.9.0", "release/v8.8.0"))
    assert rw.latest_of("sixty-north/cosmic-ray")[0] == "release/v8.9.0"


def test_a_release_without_a_plain_version_is_kept(monkeypatch):
    monkeypatch.setattr(rw, "gh", answers("winter-2026", "v1.0.0"))
    assert rw.latest_of("a/b")[0] == "winter-2026"


def test_a_project_with_only_tags_falls_back_to_the_newest_tag_by_number(monkeypatch):
    def run(path):
        if path.endswith("/releases/latest"):
            raise failed("Not Found (HTTP 404)")
        assert path == "repos/a/b/tags?per_page=100"
        return [{"name": "v9.2.0"}, {"name": "v10.0.1"}, {"name": "v10.0.0"}, {"name": "v2.0.0"}]
    monkeypatch.setattr(rw, "gh", run)
    assert rw.latest_of("a/b") == ("v10.0.1", "https://github.com/a/b/tree/v10.0.1")


def test_tags_that_look_like_pre_releases_are_left_out(monkeypatch):
    def run(path):
        if path.endswith("/releases/latest"):
            raise failed("Not Found (HTTP 404)")
        return [{"name": "v2.0.0-rc1"}, {"name": "v2.0.0-beta.3"}, {"name": "nightly"}, {"name": "v1.9.0"}]
    monkeypatch.setattr(rw, "gh", run)
    assert rw.latest_of("a/b")[0] == "v1.9.0"
    assert not rw.early("v1.9.0") and rw.early("v2.0.0-RC1") and rw.early("1.0.0.dev2")


def test_no_release_and_no_tag_is_not_an_error(monkeypatch):
    def run(path):
        if path.endswith("/releases/latest"):
            raise failed("Not Found (HTTP 404)")
        return []
    monkeypatch.setattr(rw, "gh", run)
    assert rw.latest_of("a/b") is None
    monkeypatch.setattr(rw, "gh", lambda path: (_ for _ in ()).throw(failed("Not Found (HTTP 404)")))
    assert rw.latest_of("a/b") is None


@pytest.mark.parametrize("message", ["API rate limit exceeded (HTTP 403)", "Bad gateway (HTTP 502)", ""])
def test_an_outage_is_not_taken_for_a_missing_release(monkeypatch, message):
    monkeypatch.setattr(rw, "gh", lambda path: (_ for _ in ()).throw(failed(message)))
    with pytest.raises(subprocess.CalledProcessError):
        rw.latest_of("a/b")


def found(**tags):
    return {repo: (tag, f"https://example.test/{tag}") if tag else None for repo, tag in tags.items()}


def test_the_first_look_only_remembers_and_calls_nothing_new():
    result, new, started = rw.build(NOW, RIVALS, found(**{"boxed/mutmut": "3.5.0", "hcoles/pitest": "1.17.4"}), {})
    assert new == [] and started == ["boxed/mutmut", "hcoles/pitest"]
    assert result["week"] == "2026-12-14"
    assert result["rivals"]["boxed/mutmut"] == {"name": "mutmut", "tag": "3.5.0",
                                                "url": "https://example.test/3.5.0", "first_seen": None}


def test_a_changed_tag_is_new_and_remembers_the_day_it_was_seen():
    before = {"boxed/mutmut": {"name": "mutmut", "tag": "3.4.0", "url": "u", "first_seen": None},
              "hcoles/pitest": {"name": "PIT", "tag": "1.17.4", "url": "u", "first_seen": None}}
    result, new, started = rw.build(NOW, RIVALS, found(**{"boxed/mutmut": "3.5.0", "hcoles/pitest": "1.17.4"}), before)
    assert new == ["boxed/mutmut"] and started == []
    assert result["rivals"]["boxed/mutmut"]["first_seen"] == "2026-12-14"
    assert result["rivals"]["hcoles/pitest"]["first_seen"] is None


def test_a_re_run_does_not_report_the_same_release_twice():
    before = {"boxed/mutmut": {"name": "mutmut", "tag": "3.4.0", "url": "u", "first_seen": None}}
    now_found = found(**{"boxed/mutmut": "3.5.0"})
    first, new, _ = rw.build(NOW, RIVALS[:1], now_found, before)
    assert new == ["boxed/mutmut"]
    later = NOW + dt.timedelta(days=3)
    again, new_again, _ = rw.build(later, RIVALS[:1], now_found, first["rivals"])
    assert new_again == []
    assert again["rivals"]["boxed/mutmut"]["first_seen"] == "2026-12-14"  # the day it was first seen, not today


def test_a_rival_github_shows_nothing_for_keeps_its_old_entry():
    old = {"name": "PIT", "tag": "1.17.4", "url": "u", "first_seen": "2026-12-07"}
    result, new, started = rw.build(NOW, RIVALS, found(**{"boxed/mutmut": "3.5.0", "hcoles/pitest": None}),
                                    {"hcoles/pitest": old})
    assert result["rivals"]["hcoles/pitest"] == old and new == [] and started == ["boxed/mutmut"]
    result, _, _ = rw.build(NOW, RIVALS, found(**{"boxed/mutmut": None, "hcoles/pitest": None}), {})
    assert result["rivals"] == {}


def test_a_rival_taken_off_the_list_is_dropped_from_what_is_remembered():
    before = {"gone/tool": {"name": "gone", "tag": "1", "url": "u", "first_seen": None}}
    result, _, _ = rw.build(NOW, RIVALS[:1], found(**{"boxed/mutmut": "3.5.0"}), before)
    assert list(result["rivals"]) == ["boxed/mutmut"]


def test_the_week_is_the_monday_of_that_week():
    assert rw.monday(dt.datetime(2026, 12, 20, 12, tzinfo=dt.timezone.utc)) == "2026-12-14"
    assert rw.monday(dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc)) == "2026-12-14"


def test_the_summary_is_plain_words_and_says_who_is_new():
    before = {"boxed/mutmut": {"name": "mutmut", "tag": "3.4.0", "url": "u", "first_seen": None}}
    result, new, started = rw.build(NOW, RIVALS + [{"name": "Odd", "repo": "o/odd", "does": "z"}],
                                    found(**{"boxed/mutmut": "3.5.0", "hcoles/pitest": "1.17.4", "o/odd": None}),
                                    before)
    text = rw.summary(result, RIVALS + [{"name": "Odd", "repo": "o/odd", "does": "z"}], new, started)
    assert "new releases this run: 1 of 3" in text
    assert "- mutmut: 3.5.0, new since the last run (https://example.test/3.5.0)" in text
    assert "- PIT: 1.17.4 (first look, remembered but not called new)" in text
    assert "- Odd: no release or tag found" in text
    assert "for a person to judge" in text


def test_a_quiet_week_says_so_and_leaves_out_the_judging_line():
    before = {"boxed/mutmut": {"name": "mutmut", "tag": "3.5.0", "url": "u", "first_seen": None}}
    result, new, started = rw.build(NOW, RIVALS[:1], found(**{"boxed/mutmut": "3.5.0"}), before)
    text = rw.summary(result, RIVALS[:1], new, started)
    assert "new releases this run: 0 of 1" in text and "- mutmut: 3.5.0\n" in text
    assert "judge" not in text


def test_the_off_switch_stops_everything_before_any_request(monkeypatch, capsys):
    monkeypatch.setenv("RIVAL_WATCH_OFF", "true")
    monkeypatch.setenv("GITHUB_REPOSITORY", "connabyss/bite")
    monkeypatch.setattr(rw, "gh", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no request when off")))
    assert rw.main() == 0
    assert "RIVAL_WATCH_OFF is true: doing nothing." in capsys.readouterr().out


def quiet(monkeypatch, *argv):
    monkeypatch.delenv("RIVAL_WATCH_OFF", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setenv("GITHUB_REPOSITORY", "connabyss/bite")
    monkeypatch.setattr(rw.sys, "argv", ["rival_watch.py", *argv])
    monkeypatch.setattr(rw, "load_rivals", lambda: RIVALS)


def test_a_dry_run_prints_but_writes_nothing(monkeypatch, capsys):
    quiet(monkeypatch, "--dry-run")
    monkeypatch.setattr(rw, "read_state", lambda repo: {})
    monkeypatch.setattr(rw, "collect", lambda rivals: found(**{"boxed/mutmut": "3.5.0", "hcoles/pitest": "1.17.4"}))
    monkeypatch.setattr(rw, "publish", lambda *a: (_ for _ in ()).throw(AssertionError("must not write")))
    assert rw.main() == 0
    assert "dry run" in capsys.readouterr().out


def test_a_normal_run_writes_what_it_built(monkeypatch, capsys):
    quiet(monkeypatch)
    monkeypatch.setenv("RIVAL_NOW", "2026-12-15T03:17:00Z")
    monkeypatch.setattr(rw, "read_state", lambda repo: {})
    monkeypatch.setattr(rw, "collect", lambda rivals: found(**{"boxed/mutmut": "3.5.0", "hcoles/pitest": "1.17.4"}))
    wrote = []
    monkeypatch.setattr(rw, "publish", lambda repo, result: wrote.append((repo, result)) or True)
    assert rw.main() == 0
    assert wrote[0][0] == "connabyss/bite" and wrote[0][1]["week"] == "2026-12-14"
    assert "Wrote rival_watch.json to the rival-watch branch." in capsys.readouterr().out


def test_a_failed_read_writes_nothing_and_goes_red(monkeypatch, capsys):
    quiet(monkeypatch)
    monkeypatch.setattr(rw, "read_state", lambda repo: {})

    def broken(rivals):
        raise subprocess.CalledProcessError(1, ["gh", "api", "repos/boxed/mutmut/releases/latest"],
                                            stderr="gh: Bad gateway (HTTP 502)")
    monkeypatch.setattr(rw, "collect", broken)
    monkeypatch.setattr(rw, "publish", lambda *a: (_ for _ in ()).throw(AssertionError("must not write")))
    assert rw.main() == 1
    out = capsys.readouterr().out
    assert "nothing was written" in out and "reading repos/boxed/mutmut/releases/latest" in out


def test_a_remembered_file_that_cannot_be_read_is_never_written_over(monkeypatch, capsys):
    quiet(monkeypatch)
    bad = {"sha": "s", "content": base64.b64encode(b"{not json").decode()}
    monkeypatch.setattr(rw, "gh", lambda path, data=None: bad)
    monkeypatch.setattr(rw, "collect", lambda rivals: (_ for _ in ()).throw(AssertionError("stop before reading")))
    monkeypatch.setattr(rw, "publish", lambda *a: (_ for _ in ()).throw(AssertionError("must not write")))
    assert rw.main() == 1
    assert "nothing was written" in capsys.readouterr().out


def test_the_remembered_file_is_read_from_the_rival_watch_branch(monkeypatch):
    asked = []
    previous = {"week": "2026-12-07", "rivals": {"boxed/mutmut": {"tag": "3.4.0"}}}
    monkeypatch.setattr(rw, "gh", lambda path: asked.append(path) or stored(previous))
    assert rw.read_state("connabyss/bite") == {"boxed/mutmut": {"tag": "3.4.0"}}
    assert asked == ["repos/connabyss/bite/contents/rival_watch.json?ref=rival-watch"]
    monkeypatch.setattr(rw, "gh", lambda path: (_ for _ in ()).throw(failed("Not Found (HTTP 404)")))
    assert rw.read_state("connabyss/bite") == {}


def test_publish_makes_the_branch_once_and_then_updates_the_file(monkeypatch):
    seen = []

    def run(*args, data=None):
        seen.append((args, data))
        path = args[0]
        if path.endswith("rival_watch.json?ref=rival-watch") or path.endswith("/branches/rival-watch"):
            raise failed("Not Found (HTTP 404)")
        if path.endswith("/git/trees"):
            return {"sha": "t1"}
        if path.endswith("/git/commits"):
            return {"sha": "c1"}
        return {}
    monkeypatch.setattr(rw, "gh", run)
    assert rw.publish("connabyss/bite", {"week": "2026-12-14", "rivals": {}})
    assert any(a[0][0].endswith("/git/refs") for a in seen)
    put = [a for a in seen if a[0][:2] == ("-X", "PUT")][0]
    assert put[1]["branch"] == "rival-watch" and "sha" not in put[1]

    seen.clear()

    def again(*args, data=None):
        seen.append((args, data))
        if args[0].endswith("rival_watch.json?ref=rival-watch"):
            return stored({"week": "2026-12-07", "rivals": {}})
        return {}
    monkeypatch.setattr(rw, "gh", again)
    assert rw.publish("connabyss/bite", {"week": "2026-12-14", "rivals": {}})
    assert [a for a in seen if a[0][:2] == ("-X", "PUT")][0][1]["sha"] == "old"
    assert not any(a[0][0].endswith("/git/refs") for a in seen)


def test_the_same_text_is_not_written_again(monkeypatch):
    result = {"week": "2026-12-14", "rivals": {"boxed/mutmut": {"tag": "3.5.0"}}}
    seen = []

    def run(*args, data=None):
        seen.append(args)
        return stored(result)
    monkeypatch.setattr(rw, "gh", run)
    assert rw.publish("connabyss/bite", result)
    assert not any(a[:2] == ("-X", "PUT") for a in seen)


def test_a_failed_step_while_making_the_branch_is_tried_again(monkeypatch):
    refs, puts = [], []

    def run(*args, data=None):
        path = args[0]
        if path.endswith("?ref=rival-watch") or path.endswith("/branches/rival-watch"):
            raise failed("Not Found (HTTP 404)")
        if path.endswith("/git/refs"):
            refs.append(data)
            if len(refs) == 1:
                raise failed("Bad gateway (HTTP 502)")
        if args[:2] == ("-X", "PUT"):
            puts.append(data)
        return {"sha": "s1"}
    monkeypatch.setattr(rw, "gh", run)
    assert rw.publish("connabyss/bite", {"week": "2026-12-14", "rivals": {}})
    assert len(refs) == 2 and len(puts) == 1


def test_an_outage_is_not_taken_for_a_missing_branch(monkeypatch):
    asked = []

    def run(*args, data=None):
        asked.append(args[0])
        raise failed("Bad gateway (HTTP 502)")
    monkeypatch.setattr(rw, "gh", run)
    assert not rw.publish("connabyss/bite", {"week": "2026-12-14", "rivals": {}})
    assert len(asked) == 3 and all(p.endswith("?ref=rival-watch") for p in asked)


def test_gh_output_is_read_as_utf8_on_every_system(monkeypatch):
    def run(cmd, **kw):
        assert kw.get("encoding") == "utf-8"
        return subprocess.CompletedProcess(cmd, 0, stdout='{"name": "م"}')
    monkeypatch.setattr(rw.subprocess, "run", run)
    assert rw.gh("repos/a/b/releases/latest") == {"name": "م"}


def test_the_workflow_is_weekly_has_the_off_switch_and_only_writes_to_its_own_branch():
    assert "cron:" in FLOW and "workflow_dispatch:" in FLOW
    assert "vars.RIVAL_WATCH_OFF != 'true'" in FLOW
    assert "rival_watch.py" in FLOW and "rivals.json" in FLOW
    assert "git push" not in FLOW
    assert FLOW.count("contents: write") == 1
    assert "secrets." not in FLOW


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
