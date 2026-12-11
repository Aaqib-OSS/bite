"""Offline checks for bot/night_suggest.py: the night shift applies only CodeRabbit's exact suggestion blocks on our
own pull requests, and keeps them only if CI stays green."""
import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bot"))
import night_suggest as ns  # noqa: E402

SHA, NEW = "a" * 40, "b" * 40


def note(body, line=2, start=None, who="coderabbitai[bot]", sha=SHA, path="x.py"):
    return {"user": {"login": who}, "commit_id": sha, "path": path, "line": line, "start_line": start, "body": body,
            "side": "RIGHT"}


def test_only_an_exact_single_suggestion_block_on_that_commit_counts():
    good = note("Use a set.\n```suggestion\nseen = set()\n```")
    fuzzy = note("Consider renaming this.")
    two = note("```suggestion\na\n```\nor\n```suggestion\nb\n```")
    other = note("```suggestion\nx\n```", who="someone")
    old = note("```suggestion\nx\n```", sha="c" * 40)
    got = ns.suggestions([good, fuzzy, two, other, old], SHA)
    assert got == [{"path": "x.py", "start": 2, "end": 2, "text": "seen = set()\n"}]


def test_apply_replaces_the_lines_and_refuses_overlaps():
    text = "a\nb\nc\nd\n"
    assert ns.apply(text, [{"start": 2, "end": 3, "text": "B\n"}]) == "a\nB\nd\n"
    assert ns.apply(text, [{"start": 1, "end": 1, "text": "A\n"}, {"start": 4, "end": 4, "text": "D\n"}]) == "A\nb\nc\nD\n"
    assert ns.apply(text, [{"start": 1, "end": 2, "text": "x\n"}, {"start": 2, "end": 3, "text": "y\n"}]) is None
    assert ns.apply(text, [{"start": 9, "end": 9, "text": "x\n"}]) is None


class Fake:
    """A pull request on GitHub: one file, its checks, and every PUT the night shift makes."""

    def __init__(self, author="connabyss", head_repo="connabyss/bite", conclusion="success"):
        self.file = "a = 1\nb = []\n"
        self.head, self.puts, self.conclusion = SHA, [], conclusion
        self.author, self.head_repo = author, head_repo
        self.fail_put, self.pushed = False, None
        self.gh = self

    def get(self, path):
        if path.endswith("/pulls/7"):
            return {"state": "open", "user": {"login": self.author}, "base": {"ref": "main"},
                    "head": {"sha": self.head, "ref": "fix", "repo": {"full_name": self.head_repo}}}
        if "/contents/" in path:
            return {"content": base64.b64encode(self.file.encode()).decode(), "sha": "blob1"}
        if "/check-runs" in path:
            return {"check_runs": [{"name": "test", "status": "completed", "conclusion": self.conclusion}]}
        if "/status?" in path:
            st = getattr(self, "statuses", [])
            return {"statuses": st, "total_count": len(st)}
        raise AssertionError(path)

    def pages(self, path, limit=10):
        return [note("```suggestion\nb = set()\n```", line=2)]

    def call(self, method, path, data):
        assert method == "PUT" and path == "/repos/connabyss/bite/contents/x.py" and data["branch"] == "fix"
        if self.fail_put:
            raise OSError("GitHub said no")
        parent = self.pushed or self.head
        self.file = base64.b64decode(data["content"]).decode()
        self.puts.append(self.file)
        self.head = NEW if len(self.puts) == 1 else "d" * 40
        return {"commit": {"sha": self.head, "parents": [{"sha": parent}]}, "content": {"sha": f"blob{len(self.puts) + 1}"}}


def shift(gh, st, logs, dry_run=False, stopped=lambda: False):
    item = {"repo": "connabyss/bite", "pr": 7, "sha": SHA}
    return ns.run(lambda r: gh, [item], st, "connabyss", set(), dry_run, logs.append, stopped)


def test_applied_and_kept_when_ci_goes_green():
    gh, st, logs = Fake(), {}, []
    shift(gh, st, logs)
    assert gh.file == "a = 1\nb = set()\n" and st["suggest_watch"]
    lines = shift(gh, st, logs)
    assert "kept" in lines[0] and not st["suggest_watch"] and len(gh.puts) == 1


def test_put_back_with_a_note_for_claude_when_ci_goes_red():
    gh, st, logs = Fake(conclusion="failure"), {}, []
    shift(gh, st, logs)
    lines = shift(gh, st, logs)
    assert gh.file == "a = 1\nb = []\n", "the file must be exactly as before"
    assert "put back" in lines[0] and "Claude" in lines[0]


def test_never_touches_someone_elses_pull_request_or_a_fork():
    for gh in (Fake(author="stranger"), Fake(head_repo="stranger/bite")):
        st = {}
        shift(gh, st, [])
        assert gh.puts == [] and not st["suggest_watch"]


def test_never_touches_the_site_repo():
    gh, st = Fake(), {}
    item = {"repo": "connabyss/connabyss.github.io", "pr": 7, "sha": SHA}
    ns.run(lambda r: gh, [item], st, "connabyss", {"connabyss/connabyss.github.io"}, False, [].append, lambda: False)
    assert gh.puts == []


def test_the_handoff_carries_the_suggest_list():
    import night_shift
    h = night_shift.parse_handoff('```json\n{"until": "2030-01-01T00:00:00Z", "merge": [], '
                                  '"suggest": [{"repo": "connabyss/Bite", "pr": 7, "sha": "' + SHA + '"}, {"pr": "x"}]}\n```')
    assert h["suggest"] == [{"repo": "connabyss/bite", "pr": 7, "sha": SHA}]


def test_backticks_inside_the_suggested_code_dont_cut_the_block_short():
    body = 'Fix it.\n````suggestion\nFENCE = "```"\n````'
    assert ns.suggestions([note(body)], SHA)[0]["text"] == 'FENCE = "```"\n'
    assert ns.suggestions([note("```suggestion\nnever closed\n")], SHA) == []


def test_a_dry_run_writes_nothing_not_even_a_put_back():
    gh, st, logs = Fake(conclusion="failure"), {}, []
    shift(gh, st, logs)
    shift(gh, st, logs, dry_run=True)
    assert len(gh.puts) == 1 and st["suggest_watch"], "the watch waits for a live pass"
    shift(gh, st, logs)
    assert gh.file == "a = 1\nb = []\n" and not st["suggest_watch"]


def test_the_off_switch_stops_the_next_write():
    gh, st = Fake(), {}
    shift(gh, st, [], stopped=lambda: True)
    assert gh.puts == []
    gh, st = Fake(conclusion="failure"), {}
    shift(gh, st, [])
    shift(gh, st, [], stopped=lambda: True)  # CI is red, but the switch is on before the put-back
    assert len(gh.puts) == 1 and st["suggest_watch"][0]["phase"] == "restore", "picks up the put-back next pass"
    shift(gh, st, [])
    assert gh.file == "a = 1\nb = []\n" and not st["suggest_watch"]


def test_a_put_back_that_fails_halfway_resumes_instead_of_calling_it_a_stranger_push():
    gh, st = Fake(conclusion="failure"), {}
    shift(gh, st, [])
    gh.fail_put = True
    shift(gh, st, [])
    assert st["suggest_watch"] and st["suggest_watch"][0]["phase"] == "restore"
    gh.fail_put = False
    lines = shift(gh, st, [])
    assert gh.file == "a = 1\nb = []\n" and "put back" in lines[0]


def test_a_commit_that_lands_on_someone_elses_push_is_handed_to_claude():
    gh, st = Fake(), {}
    gh.pushed = "e" * 40
    shift(gh, st, [])
    rec = st["suggest_watch"][0]
    assert rec["moved"] and rec["files"], "the commit is recorded, not lost"
    lines = shift(gh, st, [])
    assert "someone pushed" in lines[0] and not st["suggest_watch"] and len(gh.puts) == 1


def test_checks_it_couldnt_read_to_the_end_are_never_green():
    class Paged:
        def get(self, path):
            return {"total_count": 150, "check_runs": [{"status": "completed", "conclusion": "success"}] * 100} \
                if "page=2" not in path else {"total_count": 150, "check_runs": []}
    assert ns.checks(Paged(), "connabyss/bite", SHA) == "waiting"


def test_when_the_shift_ends_a_waiting_suggestion_goes_to_claude_untouched():
    gh, st = Fake(), {}
    shift(gh, st, [])
    lines = ns.leftovers(st)
    assert "shift ended" in lines[0] and not st["suggest_watch"] and len(gh.puts) == 1


def test_a_closing_fence_indented_four_spaces_is_code_not_the_end():
    body = "```suggestion\nx = 1\n    ```\n  ```"
    assert ns.suggestions([note(body)], SHA)[0]["text"] == "x = 1\n    ```\n"


class TwoFiles(Fake):
    """Suggestions in two files; the second file's read can fail."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.files, self.break_y = {"x.py": "a = 1\nb = []\n", "y.py": "c = 1\n"}, True

    def get(self, path):
        if "/contents/" in path:
            name = path.split("/contents/")[1].split("?")[0]
            if name == "y.py" and self.break_y:
                raise OSError("GitHub hiccup")
            return {"content": base64.b64encode(self.files[name].encode()).decode(), "sha": "blob1"}
        return super().get(path)

    def pages(self, path, limit=10):
        return [note("```suggestion\nb = set()\n```", line=2), note("```suggestion\nc = 2\n```", line=1, path="y.py")]

    def call(self, method, path, data):
        got = super().call(method, "/repos/connabyss/bite/contents/x.py", {**data, "branch": "fix"})
        self.files[path.split("/contents/")[1]] = self.file
        return got


def test_a_file_that_landed_stays_watched_when_the_next_one_fails():
    gh, st = TwoFiles(conclusion="failure"), {}
    shift(gh, st, [])
    rec = st["suggest_watch"][0]
    assert list(rec["files"]) == ["x.py"], "the commit that landed must be recorded"
    shift(gh, st, [])
    assert gh.files["x.py"] == "a = 1\nb = []\n" and not st["suggest_watch"]


def test_a_shift_that_ends_mid_put_back_says_what_is_left_and_keeps_it():
    gh, st = Fake(conclusion="failure"), {}
    shift(gh, st, [])
    shift(gh, st, [], stopped=lambda: True)
    lines = ns.leftovers(st)
    assert "still to put back" in lines[0] and "x.py" in lines[0] and not st["suggest_watch"]
    assert st["suggest_unfinished"][0]["files"]["x.py"]["old"], "the old contents stay saved"


def test_green_check_runs_with_a_red_commit_status_read_red_like_the_sort():
    gh = Fake()
    gh.statuses = [{"context": "ci/legacy", "state": "failure"}]
    assert ns.checks(gh, "connabyss/bite", SHA) == "red"
    gh.statuses = [{"context": "ci/legacy", "state": "pending"}]
    assert ns.checks(gh, "connabyss/bite", SHA) == "waiting"
