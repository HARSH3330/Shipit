"""Copilot client tests: parsing (FR-4), argv minimal tools (NFR-3), timeout bound (NFR-4)."""
import subprocess
from pathlib import Path

import pytest

from shipit import config
from shipit.copilot_client import (
    AgentCall,
    CopilotClient,
    build_argv,
    extract_block,
    extract_files,
    fixer_call,
    planner_call,
)
from shipit.errors import CopilotOutputError, CopilotTimeoutError
from shipit.runner import FakeRunner

ROOT = Path(__file__).resolve().parent.parent


def test_copilot_parse_block_with_preface():
    text = "Sure!\n=====BEGIN SPEC=====\na: 1\n=====END SPEC=====\ntrailing"
    assert extract_block(text, "SPEC") == "a: 1"
    assert extract_block(text, "PR") is None


def test_copilot_parse_files_ok_and_rejects_bad_paths():
    ok = "=====BEGIN FILE path=requirements.txt=====\nPyYAML\n=====END FILE====="
    assert extract_files(ok) == {"requirements.txt": "PyYAML\n"}
    for bad in ("../x", "/etc/x", "a\\b", "C:/x"):
        with pytest.raises(CopilotOutputError):
            extract_files(f"=====BEGIN FILE path={bad}=====\nx\n=====END FILE=====")
    dup = ok + "\n" + ok
    with pytest.raises(CopilotOutputError):
        extract_files(dup)


def _argv(call: AgentCall) -> list[str]:
    return build_argv("copilot", Path("repo"), Path("assets"), call, Path("u.json"))


def test_nfr3_copilot_argv_minimal_tools():
    plan = _argv(planner_call("p", "m"))
    i = plan.index("--available-tools")
    assert plan[i + 1:i + 2] == ["skill"] and plan[i + 2].startswith("--")
    assert not any(a.startswith("--deny-tool") for a in plan)

    fix = _argv(fixer_call("p", 1))
    i = fix.index("--available-tools")
    assert fix[i + 1:i + 5] == ["view", "grep", "glob", "skill"]
    for deny in ("read(.env)", "read(.env.*)", "shell", "write"):
        assert f"--deny-tool={deny}" in fix
    for argv in (plan, fix):
        assert not any("allow" in a or "yolo" in a for a in argv)


def test_nfr3_no_allow_all_in_src():
    for f in (ROOT / "src").rglob("*.py"):
        text = f.read_text(encoding="utf-8")
        for word in ("allow-all", "yolo", "allow-all-tools"):
            assert word not in text, f"{word} in {f}"


def test_nfr4_copilot_timeout_capped_and_translated(tmp_path):
    seen = {}

    class Slow(FakeRunner):
        def run(self, args, *, cwd=None, timeout=60, env_extra=None):
            seen["t"] = timeout
            raise subprocess.TimeoutExpired(args, timeout)

    client = CopilotClient(Slow(), tmp_path, ROOT, tmp_path / ".shipit", exe="copilot")
    call = AgentCall("pipeline-architect", "p", ("skill",), timeout_s=9999)
    with pytest.raises(CopilotTimeoutError):
        client.run(call)
    assert seen["t"] == config.COPILOT_TIMEOUT_S <= 180


def test_usage_record_is_tokens_record(tmp_path):
    from shipit import tokens
    from shipit.copilot_client import UsageRecord, _read_usage

    assert UsageRecord is tokens.UsageRecord
    rec = _read_usage(tmp_path / "missing.json", "plan")
    assert rec.label == "plan" and rec.calls == 0
