"""Inputs the fuzzer (tests/fuzz_parsers.py) once crashed Bite with, kept here so pytest holds them fixed without
Atheris. Each one was a stack trace where Bite should have answered or carried on."""

import io
import json
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
import bite_mcp  # noqa: E402
import live  # noqa: E402
import recent  # noqa: E402
import repo  # noqa: E402


def serve(*msgs):
    out = io.BytesIO()
    bite_mcp.serve([json.dumps(m).encode() for m in msgs], out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


@pytest.mark.parametrize("params", ["x", [1], 3, True])
def test_mcp_params_that_arent_an_object_get_an_error_not_a_dead_server(params):
    replies = serve({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params},
                    {"jsonrpc": "2.0", "id": 2, "method": "ping"})
    assert replies[0]["error"]["code"] == -32602 and replies[0]["id"] == 1
    assert replies[1] == {"jsonrpc": "2.0", "id": 2, "result": {}}  # still serving


def test_mcp_initialize_with_list_params_gets_an_error():
    reply, = serve({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": [1]})
    assert reply["error"]["code"] == -32602


@pytest.mark.parametrize("name", [[1], {"a": 1}, 5])
def test_mcp_a_tool_name_that_isnt_text_is_an_unknown_tool(name):
    reply, = serve({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name}})
    assert reply["error"]["code"] == -32602 and "Unknown tool" in reply["error"]["message"]


def test_mcp_arguments_that_arent_an_object_get_an_error():
    reply, = serve({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": "check_fix", "arguments": [1]}})
    assert reply["error"]["code"] == -32602 and "arguments" in reply["error"]["message"]


def test_mcp_an_unexpected_error_is_answered_and_the_server_stays_up(monkeypatch):
    def broken(msg):
        raise KeyError("x")
    monkeypatch.setattr(bite_mcp, "answer", broken)
    reply, = serve({"jsonrpc": "2.0", "id": 9, "method": "ping"})
    assert reply["id"] == 9 and reply["error"]["code"] == -32603


def test_live_hook_skips_transcript_lines_that_arent_records(tmp_path):
    t = tmp_path / "t.jsonl"
    lines = ['"x"', "3", "[1]", "null", '{"type": "user", "message": "hi"}',
             '{"type": "user", "message": {"content": "go"}, "timestamp": "2026-12-05T10:00:00Z"}']
    t.write_text("\n".join(lines), encoding="utf-8")
    assert live.turn_start({"transcript_path": str(t)}) == live.stamp("2026-12-05T10:00:00Z")


def test_live_hook_keeps_the_turn_start_when_a_broken_record_comes_after_it(tmp_path):
    t = tmp_path / "t.jsonl"
    lines = ['{"type": "user", "message": {"content": "go"}, "timestamp": "2026-12-05T10:00:00Z"}',
             '{"type": "user", "message": "hi"}', '{"type": "user", "message": [1], "timestamp": "nope"}',
             '{"type": "user", "message": ""}', '{"type": "user", "message": 0}']
    t.write_text("\n".join(lines), encoding="utf-8")
    assert live.turn_start({"transcript_path": str(t)}) == live.stamp("2026-12-05T10:00:00Z")


def test_a_folder_setting_no_system_can_open_is_a_config_error_not_a_traceback(tmp_path, monkeypatch):
    monkeypatch.delenv("BITE_CONFIG", raising=False)
    (tmp_path / ".bite.ini").write_text("[bite]\nproject_folder = " + "x" * 300 + "\n", encoding="utf-8")
    try:
        repo.load_cfg(tmp_path)
    except repo.ConfigError as e:
        assert "can't be opened" in str(e)


def test_the_crash_hunt_ignores_a_bite_config_set_outside(monkeypatch):
    # The harness needs Atheris, which only the fuzz job installs: a stand-in lets pytest import it.
    import contextlib
    import importlib
    import types
    stub = types.ModuleType("atheris")
    stub.instrument_imports = contextlib.nullcontext
    monkeypatch.setitem(sys.modules, "atheris", stub)
    monkeypatch.setenv("BITE_CONFIG", str(KIT / "no-such.ini"))
    monkeypatch.syspath_prepend(str(KIT / "tests"))
    monkeypatch.delitem(sys.modules, "fuzz_parsers", raising=False)
    saved = dict(bite_mcp.TOOLS)
    try:
        importlib.import_module("fuzz_parsers")
        import os
        assert "BITE_CONFIG" not in os.environ  # its config target reads its own .bite.ini
    finally:
        bite_mcp.TOOLS.clear()
        bite_mcp.TOOLS.update(saved)  # the harness stubs the tools out; put the real ones back
        sys.modules.pop("fuzz_parsers", None)


@pytest.mark.parametrize(
    "src",
    [
        b"[" * 200 + b"\n\xdd\xdd\xc1\xdd",  # the fuzz job's crash-0f00827: the parser answered MemoryError
        b"not " * 5000 + b"1",                   # a tree deep enough that building and dumping it recurses out
        b"-" * 5000 + b"1",
        b"x" + b".a" * 20000,
        b"1" + b"+1" * 20000,
    ],
)
def test_python_source_too_deep_to_read_is_no_tree_not_a_crash(src):
    """A Python file that nests too deeply is unreadable like one that won't parse: MemoryError from the parser,
    RecursionError while the tree is built or dumped. Bite must answer, not trace back."""
    assert recent.py_tree(src) is None
    assert recent.py_tree(src, reads=False) is None
    assert recent.doc_lines(src) == set()
