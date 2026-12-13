"""Offline checks for .github/backup_bundles.py: tiny repos made on the spot, no network, no keys."""
import importlib.util
import re
import subprocess
from pathlib import Path

import pytest  # type: ignore[import-not-found]

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("backup_bundles", ROOT / ".github" / "backup_bundles.py")
assert spec is not None and spec.loader is not None
bb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bb)

DAY = "2026-12-20"


def run(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd,
                   check=True, capture_output=True, text=True)


def make_repo(path, branches=("main",), tags=()):
    path.mkdir(parents=True)
    run("init", "-q", "-b", "main", cwd=path)
    (path / "a.txt").write_text("one\n")
    run("add", ".", cwd=path)
    run("commit", "-q", "-m", "first", cwd=path)
    for name in branches:
        if name != "main":
            run("switch", "-q", "-c", name, cwd=path)
            (path / f"{name.replace('/', '-')}.txt").write_text(name)
            run("add", ".", cwd=path)
            run("commit", "-q", "-m", f"on {name}", cwd=path)
    run("switch", "-q", "main", cwd=path)
    for tag in tags:
        run("tag", "-a", tag, "-m", f"release {tag}", cwd=path)
    return path


@pytest.fixture(autouse=True)
def plain_environment(monkeypatch):
    monkeypatch.delenv("BACKUP_BUNDLES_OFF", raising=False)
    monkeypatch.setenv("BACKUP_DAY", DAY)


def test_names_come_from_the_repo_not_the_owner_or_the_address():
    assert bb.short_name("connabyss/bite") == "bite"
    assert bb.short_name("https://github.com/connabyss/past-forever.git") == "past-forever"
    assert bb.short_name("C:\\work\\trawl\\") == "trawl"
    assert bb.bundle_name("connabyss/trawl", DAY) == "trawl-2026-12-20.bundle"


def test_owner_slash_name_is_read_from_github_and_a_folder_is_read_as_it_is(tmp_path):
    assert bb.clone_source("connabyss/bite") == "https://github.com/connabyss/bite"
    here = make_repo(tmp_path / "bite")
    assert bb.clone_source(here) == str(here.resolve())


def test_every_branch_and_tag_comes_back_from_the_bundle(tmp_path):
    repo = make_repo(tmp_path / "bite", branches=("main", "fix-a", "feature/b"), tags=("v1", "v2"))
    item = bb.make_bundle(repo, tmp_path / "out", DAY)
    assert (item["branches"], item["tags"]) == (3, 2)
    bundle = tmp_path / "out" / "bite-2026-12-20.bundle"
    assert bundle.exists() and item["bytes"] == bundle.stat().st_size
    # restore it for real, the way MANIFEST.txt tells you to, and compare with the original
    run("clone", "-q", str(bundle), str(tmp_path / "back"), cwd=tmp_path)
    back = tmp_path / "back"
    assert (back / "a.txt").exists()  # a plain clone checks out the default branch
    assert bb.restore_matches(bundle, bb.refs(repo))
    remote_branches = subprocess.run(["git", "branch", "-r"], cwd=back, capture_output=True, text=True).stdout
    assert "origin/fix-a" in remote_branches and "origin/feature/b" in remote_branches


def test_work_that_isnt_on_a_branch_or_tag_isnt_in_the_bundle(tmp_path):
    repo = make_repo(tmp_path / "bite")
    (repo / "wip.txt").write_text("not committed")
    item = bb.make_bundle(repo, tmp_path / "out", DAY)
    assert item["branches"] == 1


def test_a_branch_added_later_is_in_the_next_bundle(tmp_path):
    repo = make_repo(tmp_path / "bite")
    assert bb.make_bundle(repo, tmp_path / "out", "2026-12-13")["branches"] == 1
    run("switch", "-q", "-c", "new-work", cwd=repo)
    (repo / "n.txt").write_text("n")
    run("add", ".", cwd=repo)
    run("commit", "-q", "-m", "n", cwd=repo)
    assert bb.make_bundle(repo, tmp_path / "out", "2026-12-20")["branches"] == 2
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["bite-2026-12-13.bundle", "bite-2026-12-20.bundle"]


def test_a_repo_with_nothing_in_it_is_said_out_loud(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    run("init", "-q", "-b", "main", cwd=empty)
    with pytest.raises(bb.BackupError, match="empty: it has no branches"):
        bb.make_bundle(empty, tmp_path / "out", DAY)


def test_a_repo_that_cant_be_read_is_said_out_loud(tmp_path):
    with pytest.raises(bb.BackupError, match=r"missing: couldn't read it"):
        bb.make_bundle(tmp_path / "missing", tmp_path / "out", DAY)


def test_a_bundle_that_doesnt_restore_the_same_is_thrown_away(tmp_path, monkeypatch):
    repo = make_repo(tmp_path / "bite")
    monkeypatch.setattr(bb, "restore_matches", lambda bundle, expected: False)
    with pytest.raises(bb.BackupError, match="didn't restore to the same branches and tags"):
        bb.make_bundle(repo, tmp_path / "out", DAY)
    assert list((tmp_path / "out").glob("*.bundle")) == []


@pytest.mark.parametrize("step", ["create", "verify", "fetch"])
def test_a_bundle_that_fails_a_git_step_is_thrown_away_and_the_repo_is_named(tmp_path, monkeypatch, step):
    repo = make_repo(tmp_path / "bite")
    real = bb.git

    def failing(*args, cwd=None):
        out = real(*args, cwd=cwd)
        if step in args[:2]:
            raise bb.BackupError("git said no")
        return out

    monkeypatch.setattr(bb, "git", failing)
    with pytest.raises(bb.BackupError, match=r"^bite: the bundle couldn't be made or checked \(git said no\)"):
        bb.make_bundle(repo, tmp_path / "out", DAY)
    assert list((tmp_path / "out").glob("*.bundle")) == []


def test_the_bundle_reaches_the_out_folder_only_after_its_restore_check(tmp_path, monkeypatch):
    # a bundle still being made or checked must never sit where the upload picks files up
    repo = make_repo(tmp_path / "bite")
    out, real = tmp_path / "out", bb.restore_matches
    seen = []

    def check(bundle, expected):
        seen.append((Path(bundle).parent == out.resolve(), sorted(p.name for p in out.iterdir())))
        return real(bundle, expected)

    monkeypatch.setattr(bb, "restore_matches", check)
    bb.make_bundle(repo, out, DAY)
    assert seen == [(False, [])]
    assert [p.name for p in out.iterdir()] == ["bite-2026-12-20.bundle"]


def test_the_restore_check_notices_a_missing_branch(tmp_path):
    repo = make_repo(tmp_path / "bite", branches=("main", "side"))
    bundle = tmp_path / "side-only.bundle"
    run("bundle", "create", "-q", str(bundle), "main", cwd=repo)
    assert bb.restore_matches(bundle, {"refs/heads/main": bb.refs(repo)["refs/heads/main"]})
    assert not bb.restore_matches(bundle, bb.refs(repo))


def test_main_saves_everyone_and_writes_the_manifest(tmp_path, capsys):
    one = make_repo(tmp_path / "bite", branches=("main", "x"), tags=("v1",))
    two = make_repo(tmp_path / "trawl")
    assert bb.main(["--out", str(tmp_path / "out"), str(one), str(two)]) == 0
    text = (tmp_path / "out" / "MANIFEST.txt").read_text()
    assert "Backup bundles from 2026-12-20" in text
    assert "- bite-2026-12-20.bundle: 2 branches, 1 tags," in text
    assert "- trawl-2026-12-20.bundle: 1 branches, 0 tags," in text
    assert "restore checked" in text and "NOT SAVED" not in text
    assert "2 saved, 0 not saved." in capsys.readouterr().out


def test_a_relative_out_folder_works_the_way_the_workflow_uses_it(tmp_path, monkeypatch):
    make_repo(tmp_path / "bite")
    monkeypatch.chdir(tmp_path)
    assert bb.main(["--out", "bundles", "bite"]) == 0
    assert sorted(p.name for p in (tmp_path / "bundles").iterdir()) == ["MANIFEST.txt", "bite-2026-12-20.bundle"]


def test_out_without_a_folder_is_said_in_plain_words(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert bb.main(["--out"]) == 2
    assert "--out needs a folder" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


def test_one_failure_turns_the_run_red_but_the_others_are_still_saved(tmp_path, capsys):
    good = make_repo(tmp_path / "bite")
    assert bb.main(["--out", str(tmp_path / "out"), str(tmp_path / "gone"), str(good)]) == 1
    assert (tmp_path / "out" / "bite-2026-12-20.bundle").exists()
    text = (tmp_path / "out" / "MANIFEST.txt").read_text()
    assert "NOT SAVED, gone: couldn't read it" in text and "bite-2026-12-20.bundle" in text
    assert "1 saved, 1 not saved." in capsys.readouterr().out


def test_a_surprise_error_on_one_repo_still_saves_the_others_and_the_manifest(tmp_path, monkeypatch, capsys):
    good = make_repo(tmp_path / "bite")
    real = bb.make_bundle

    def flaky(source, out_dir, day):
        if bb.short_name(source) == "odd":
            raise OSError("disk hiccup")
        return real(source, out_dir, day)

    monkeypatch.setattr(bb, "make_bundle", flaky)
    assert bb.main(["--out", str(tmp_path / "out"), "connabyss/odd", str(good)]) == 1
    assert (tmp_path / "out" / "bite-2026-12-20.bundle").exists()
    text = (tmp_path / "out" / "MANIFEST.txt").read_text()
    assert "NOT SAVED, odd: something unexpected went wrong (OSError: disk hiccup)" in text
    assert "1 saved, 1 not saved." in capsys.readouterr().out


def test_the_off_switch_does_nothing(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path / "bite")
    monkeypatch.setenv("BACKUP_BUNDLES_OFF", "true")
    assert bb.main(["--out", str(tmp_path / "out"), str(repo)]) == 0
    assert not (tmp_path / "out").exists()
    assert "BACKUP_BUNDLES_OFF is true: doing nothing." in capsys.readouterr().out


def test_by_default_it_backs_up_all_three_repos():
    assert bb.FAMILY == ("connabyss/bite", "connabyss/trawl", "connabyss/past-forever")


def test_the_manifest_says_how_to_get_a_repo_back():
    text = bb.manifest(DAY, [], ["bite: it has no branches, so there is nothing to back up"])
    assert "git clone NAME-DATE.bundle NAME" in text
    assert "issues, pull requests and settings are not" in text


FLOW = (ROOT / ".github" / "workflows" / "backup-bundles.yml").read_text(encoding="utf-8")


def test_the_workflow_runs_weekly_and_by_hand_and_has_an_off_switch():
    assert re.search(r'cron: "\d+ \d+ \* \* \d"', FLOW) and "workflow_dispatch:" in FLOW
    assert "vars.BACKUP_BUNDLES_OFF != 'true'" in FLOW
    assert "github.repository_owner == 'connabyss'" in FLOW


def test_the_workflow_only_reads_the_repo_and_keeps_the_bundles_for_four_weeks():
    assert re.search(r"^permissions: \{\}", FLOW, re.M)
    assert re.search(r"^    permissions:\n      contents: read\n", FLOW, re.M)
    assert "write" not in re.findall(r"^\s+[\w-]+: (\w+)$", FLOW, re.M)
    assert "retention-days: 28" in FLOW and "path: bundles" in FLOW
    assert FLOW.count("upload-artifact@") == 1 and "name: repo-backups" in FLOW  # one artifact per run
    assert "persist-credentials: false" in FLOW
    # the files are kept even when one repo failed, but never when the script didn't run
    assert "steps.bundle.outcome == 'success' || steps.bundle.outcome == 'failure'" in FLOW


def test_the_workflow_says_plainly_what_the_copy_does_and_doesnt_cover():
    assert "90 days at most" in FLOW and "bad force-push" in FLOW and "not losing the account" in FLOW


def test_nothing_here_needs_a_key():
    text = (ROOT / ".github" / "backup_bundles.py").read_text(encoding="utf-8") + FLOW
    for secret in ("secrets.", "TOKEN", "API_KEY"):
        assert secret not in text
