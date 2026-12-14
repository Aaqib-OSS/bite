"""Offline checks for .github/tech_debt_scout.py: made-up repos in a temp folder, no network. Runs under pytest or on
its own (python3 tests/<this file>)."""

import datetime as dt
import importlib.util
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def raises(expected_exception):
    try:
        yield
    except expected_exception:
        return
    raise AssertionError(f"Expected {expected_exception.__name__} to be raised")

spec = importlib.util.spec_from_file_location(
    "tech_debt_scout",
    Path(__file__).resolve().parent.parent / ".github" / "tech_debt_scout.py",
)
if spec is None or spec.loader is None:
    raise ImportError("Could not load tech_debt_scout module")
tds = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tds)


def test_it_finds_the_longest_function(tmp_path):
    (tmp_path / "short.py").write_text("def a():\n    return 1\n", encoding="utf-8")
    (tmp_path / "long.py").write_text(
        "def b():\n    x = 1\n    y = 2\n    return x + y\n", encoding="utf-8"
    )

    path, node, length = tds.longest_function(tmp_path)

    assert path == Path("long.py")
    assert node.name == "b"
    assert length == 4


def test_tests_and_github_folders_are_skipped(tmp_path):
    (tmp_path / "app.py").write_text("def small():\n    return 1\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "helper.py").write_text(
        "def big():\n" + "    x = 1\n" * 10, encoding="utf-8"
    )
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "robot.py").write_text(
        "def big():\n" + "    x = 1\n" * 20, encoding="utf-8"
    )
    path, node, length = tds.longest_function(tmp_path)

    assert path == Path("app.py")
    assert node.name == "small"
    assert length == 2


def test_marker_and_title(tmp_path):
    (tmp_path / "bot").mkdir()
    (tmp_path / "bot" / "scout.py").write_text(
        "def hunt():\n    return 1\n", encoding="utf-8"
    )
    path, node, length = tds.longest_function(tmp_path)

    assert tds.marker(path, node) == "<!-- tech-debt-scout:bot/scout.py:hunt -->"
    assert tds.title(path, node, length) == "Split hunt() in bot/scout.py (2 lines)"


def test_the_issue_says_where_it_is_and_how_to_start(tmp_path):
    (tmp_path / "bot").mkdir()
    (tmp_path / "bot" / "scout.py").write_text("def hunt():\n    a = 1\n    return a\n", encoding="utf-8")
    path, node, length = tds.longest_function(tmp_path)

    body = tds.issue_body(path, node, length, "connabyss/bite", sha="HEAD")

    assert body.startswith(tds.marker(path, node))
    assert "https://github.com/connabyss/bite/blob/HEAD/bot/scout.py#L1-L3" in body
    assert "is 3 lines long" in body
    assert "Comment here first" in body


def test_files_that_python_cannot_read_are_skipped(tmp_path):
    (tmp_path / "broken.py").write_text("def oops(:\n", encoding="utf-8")
    (tmp_path / "latin.py").write_bytes(b"# caf\xe9\ndef big():\n" + b"    x = 1\n" * 10)
    (tmp_path / "ok.py").write_text("async def fetch():\n    return 1\n", encoding="utf-8")

    path, node, length = tds.longest_function(tmp_path)

    assert (path, node.name, length) == (Path("ok.py"), "fetch", 2)

def test_a_py_path_that_cannot_be_read_is_skipped(tmp_path):
    (tmp_path / "odd.py").mkdir()  # rglob("*.py") finds it, but reading a folder raises OSError
    (tmp_path / "ok.py").write_text("def fine():\n    return 1\n", encoding="utf-8")

    path, node, length = tds.longest_function(tmp_path)

    assert path == Path("ok.py")


def test_no_functions_at_all(tmp_path):
    (tmp_path / "constants.py").write_text("X = 1\n", encoding="utf-8")
    assert tds.longest_function(tmp_path) is None
    assert tds.scout("x/y", tmp_path, dry=True) == ("none", None)


def fake_github(monkeypatch, issues=()):
    """GitHub with these open issues. Returns the list of gh calls as (args, data)."""
    calls = []
    monkeypatch.setattr(tds, "pages", lambda path: list(issues))

    def gh(*args, data=None):
        calls.append((args, data))
        return {"number": 99} if args == ("repos/x/y/issues",) else None
    monkeypatch.setattr(tds, "gh", gh)
    return calls


def one_long_function(tmp_path):
    (tmp_path / "app.py").write_text("def run():\n" + "    x = 1\n" * 5, encoding="utf-8")
    path, node, _ = tds.longest_function(tmp_path)
    return tds.marker(path, node)


def bot_issue(mark, number=7, user=tds.BOT):
    return {"number": number, "user": {"login": user}, "body": mark + "\nsplit it"}


def test_the_longest_function_gets_one_starter_issue(monkeypatch, tmp_path):
    one_long_function(tmp_path)
    calls = fake_github(monkeypatch)
    assert tds.scout("x/y", tmp_path, dry=False) == ("new", 99)
    [data] = [d for a, d in calls if a == ("repos/x/y/issues",)]
    assert data["title"] == "Split run() in app.py (6 lines)" and data["labels"] == ["good first issue"]


def test_an_open_issue_for_the_same_function_is_not_filed_twice(monkeypatch, tmp_path):
    mark = one_long_function(tmp_path)
    calls = fake_github(monkeypatch, [bot_issue(mark)])
    assert tds.scout("x/y", tmp_path, dry=False) == ("open", 7)
    assert not any(a == ("repos/x/y/issues",) for a, _ in calls)


def test_the_duplicate_check_does_not_depend_on_labels(monkeypatch, tmp_path):
    # someone took "good first issue" off the bot's issue: it is still the scout's, so no twin
    mark = one_long_function(tmp_path)
    paths = []
    fake_github(monkeypatch)
    monkeypatch.setattr(tds, "pages", lambda path: paths.append(path) or [bot_issue(mark)])
    assert tds.scout("x/y", tmp_path, dry=False) == ("open", 7)
    assert "labels=" not in paths[0]


def test_a_marker_pasted_by_someone_else_does_not_count(monkeypatch, tmp_path):
    mark = one_long_function(tmp_path)
    fake_github(monkeypatch, [bot_issue(mark, user="mallory")])
    assert tds.scout("x/y", tmp_path, dry=False) == ("new", 99)


def test_another_function_s_issue_does_not_block_this_one(monkeypatch, tmp_path):
    one_long_function(tmp_path)
    fake_github(monkeypatch, [bot_issue("<!-- tech-debt-scout:app.py:other -->")])
    assert tds.scout("x/y", tmp_path, dry=False) == ("new", 99)


def test_a_dry_run_files_nothing(monkeypatch, tmp_path):
    one_long_function(tmp_path)
    calls = fake_github(monkeypatch)
    assert tds.scout("x/y", tmp_path, dry=True) == ("dry", None)
    assert calls == []


def test_the_off_switch(monkeypatch):
    calls = fake_github(monkeypatch)
    monkeypatch.setenv("TECH_DEBT_OFF", "true")
    assert tds.main([]) == 0
    assert calls == []


def test_the_footer_is_small_print_like_the_other_bots():
    assert tds.FOOTER.strip().startswith("<sub>") and tds.FOOTER.strip().endswith("</sub>")


def test_pages_stops_when_gh_returns_none(monkeypatch):
    monkeypatch.setattr(tds, "gh", lambda *args, **kwargs: None)
    assert list(tds.pages("repos/x/y/issues")) == []


def test_scout_raises_when_issue_creation_returns_none(monkeypatch, tmp_path):
    (tmp_path / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    monkeypatch.setattr(tds, "pages", lambda path: [])
    monkeypatch.setattr(tds, "gh", lambda *args, **kwargs: None)
    with raises(RuntimeError):
        tds.scout("x/y", tmp_path, dry=False)


def fake_issues(monkeypatch, opened=(), closed=()):
    """fake_github, but pages() answers differently for open and closed issues."""
    calls = fake_github(monkeypatch)
    monkeypatch.setattr(tds, "pages", lambda path: list(closed if "state=closed" in path else opened))
    return calls


def closed_issue(mark, days_ago, number=7, user=tds.BOT):
    when = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_ago)
    return {**bot_issue(mark, number, user), "closed_at": when.strftime("%Y-%m-%dT%H:%M:%SZ")}


def test_a_function_closed_recently_is_not_filed_again(monkeypatch, tmp_path):
    mark = one_long_function(tmp_path)
    calls = fake_issues(monkeypatch, closed=[closed_issue(mark, 1)])
    assert tds.scout("x/y", tmp_path, dry=False) == ("closed", 7)
    assert not any(a == ("repos/x/y/issues",) for a, _ in calls)


def test_a_function_closed_long_ago_can_be_filed_again(monkeypatch, tmp_path):
    mark = one_long_function(tmp_path)
    fake_issues(monkeypatch, closed=[closed_issue(mark, 90)])
    assert tds.scout("x/y", tmp_path, dry=False) == ("new", 99)


def test_main_has_a_message_for_every_status_scout_returns(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "x/y")
    for status in ("none", "open", "closed", "dry", "new"):
        monkeypatch.setattr(tds, "scout", lambda repo, root, dry, status=status: (status, 7))
        assert tds.main([]) == 0


class _Patch:
    """Just enough of pytest's monkeypatch for running this file on its own."""
    def __init__(self):
        self.undo, self.env = [], {}

    def setattr(self, obj, name, value):
        self.undo.append((obj, name, getattr(obj, name)))
        setattr(obj, name, value)

    def setenv(self, name, value):
        import os
        self.env.setdefault(name, os.environ.get(name))
        os.environ[name] = value


if __name__ == "__main__":
    import inspect
    import os
    import tempfile
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            mp = _Patch()
            with tempfile.TemporaryDirectory() as tmp:
                given = {"monkeypatch": mp, "tmp_path": Path(tmp)}
                fn(*[given[p] for p in inspect.signature(fn).parameters])
            for obj, attr, old in reversed(mp.undo):
                setattr(obj, attr, old)
            for k, v in mp.env.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
            print("ok", name)


def test_the_issue_links_the_exact_commit_the_line_numbers_came_from(tmp_path):
    # a /blob/HEAD/ link drifts to other lines once the file changes, so "line N" stops being true
    (tmp_path / "bot").mkdir()
    (tmp_path / "bot" / "scout.py").write_text("def hunt():\n    a = 1\n    return a\n", encoding="utf-8")
    path, node, length = tds.longest_function(tmp_path)
    body = tds.issue_body(path, node, length, "connabyss/bite", sha="c" * 40)
    assert "https://github.com/connabyss/bite/blob/" + "c" * 40 + "/bot/scout.py#L1-L3" in body
    assert "/blob/HEAD/" not in body
