"""Copilot client + planner integration with fakes (FR-4, FR-5, FR-22, NFR-3, NFR-4, NFR-2)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from shipit import config
from shipit.copilot_client import (
    AgentCall,
    CopilotClient,
    fixer_call,
    planner_call,
    resolve_copilot_exe,
)
from shipit.errors import CopilotTimeoutError, CopilotUnavailableError, SpecError
from shipit.planner import plan
from shipit.runner import CmdResult, FakeRunner, Runner
from test_planner import PROFILE, ROOT, reply

TOKEN = "ghp_" + "a" * 36


class Recording(FakeRunner):
    """Scripted outputs (str, tuple or Exception); records argv, cwd and timeout."""

    def __init__(self, outputs):
        super().__init__()
        self.outputs = list(outputs)
        self.meta: list[dict] = []

    def run(self, args, *, cwd=None, timeout=60, env_extra=None):
        self.calls.append(list(args))
        self.meta.append({"cwd": cwd, "timeout": timeout})
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        if isinstance(out, str):
            out = (0, out, "")
        return CmdResult(list(args), out[0], out[1], out[2], 0.0)


def _client(tmp_path, outputs):
    runner = Recording(outputs)
    return runner, CopilotClient(runner, tmp_path, ROOT, tmp_path / ".shipit", exe="copilot")


def test_argv_cwd_timeout_and_no_allow_all(tmp_path):
    runner, client = _client(tmp_path, ["ok"])
    client.run(fixer_call("p", 2, model="m1"))
    argv = runner.calls[0]
    assert runner.meta[0] == {"cwd": tmp_path, "timeout": config.COPILOT_TIMEOUT_S}
    assert argv[argv.index("-C") + 1] == str(tmp_path)
    assert argv[argv.index("--agent") + 1] == "ci-fixer"
    assert argv[argv.index("--model") + 1] == "m1"
    assert argv[argv.index("--usage-output-file") + 1].endswith("usage-heal-2.json")
    assert "--no-ask-user" in argv and "-s" in argv
    assert not any("allow-all" in a or "yolo" in a or a == "--allow-tool" for a in argv)
    assert any(a.startswith("--secret-env-vars=") for a in argv)


def test_model_unavailable_retries_without_model(tmp_path):
    runner, client = _client(tmp_path, [(1, "", "model x is not available"), "answer"])
    res = client.run(planner_call("p", "x"))
    assert res.text == "answer" and "--model" in runner.calls[0] and "--model" not in runner.calls[1]


def test_usage_file_parsed(tmp_path):
    class Writes(Recording):
        def run(self, args, **kw):
            usage = Path(args[args.index("--usage-output-file") + 1])
            usage.write_text(json.dumps({"modelMetrics": {"m": {
                "usage": {"inputTokens": 10, "outputTokens": 5, "cacheReadTokens": 2},
                "requests": {"count": 1}}}}), encoding="utf-8")
            return super().run(args, **kw)

    client = CopilotClient(Writes(["hi"]), tmp_path, ROOT, tmp_path / ".shipit", exe="copilot")
    u = client.run(planner_call("p")).usage
    assert (u.model, u.input_tokens, u.output_tokens, u.cache_read_tokens, u.calls) == (
        "m", 10, 5, 2, 1)


def test_corrupt_usage_file_degrades_to_unknown(tmp_path):
    class Writes(Recording):
        def run(self, args, **kw):
            Path(args[args.index("--usage-output-file") + 1]).write_text("{not json")
            return super().run(args, **kw)

    client = CopilotClient(Writes(["hi"]), tmp_path, ROOT, tmp_path / ".shipit", exe="copilot")
    assert client.run(planner_call("p")).usage.model == "unknown"


def test_nonzero_exit_without_output_is_unavailable(tmp_path):
    _, client = _client(tmp_path, [(1, "", "not logged in")])
    with pytest.raises(CopilotUnavailableError, match="exit 1"):
        client.run(planner_call("p"))


def test_unknown_agent_is_unavailable(tmp_path):
    _, client = _client(tmp_path, [(1, "No such agent: pipeline-architect", "")])
    with pytest.raises(CopilotUnavailableError, match="agent"):
        client.run(planner_call("p"))


def test_stderr_is_masked_in_error_message(tmp_path):
    _, client = _client(tmp_path, [(1, "", f"auth failed with {TOKEN}")])
    with pytest.raises(CopilotUnavailableError) as ei:
        client.run(planner_call("p"))
    assert TOKEN not in str(ei.value) and TOKEN not in (ei.value.hint or "")


def test_env_file_never_read_or_sent(tmp_path, monkeypatch):
    secret = "SUPERSECRETVALUE123"
    (tmp_path / ".env").write_text(f"API_KEY={secret}\n", encoding="utf-8")
    opened: list[str] = []
    real_open, real_text, real_bytes = Path.open, Path.read_text, Path.read_bytes
    monkeypatch.setattr(Path, "open", lambda s, *a, **k: (opened.append(s.name),
                                                           real_open(s, *a, **k))[1])
    monkeypatch.setattr(Path, "read_text", lambda s, *a, **k: (opened.append(s.name),
                                                                real_text(s, *a, **k))[1])
    monkeypatch.setattr(Path, "read_bytes", lambda s: (opened.append(s.name), real_bytes(s))[1])
    runner, client = _client(tmp_path, [reply(), "ok"])
    plan(PROFILE, client)
    client.run(fixer_call("p", 1))
    monkeypatch.undo()
    assert not [n for n in opened if n.startswith(".env")]
    assert all(secret not in a for argv in runner.calls for a in argv)
    for f in (tmp_path / ".shipit").rglob("*"):
        if f.is_file():
            assert secret not in f.read_text(encoding="utf-8")
    assert "--deny-tool=read(.env)" in runner.calls[-1]


def test_invalid_json_pr_block_retries_once_then_spec_error(tmp_path):
    bad = ("=====BEGIN SPEC=====\nschema: x\n=====END SPEC=====\n"
           "=====BEGIN PR=====\nnot json\n=====END PR=====")
    runner, client = _client(tmp_path, [bad, bad, reply()])
    with pytest.raises(SpecError):
        plan(PROFILE, client)
    assert len(runner.calls) == 2  # never a third call (NFR-4)
    assert (tmp_path / ".shipit" / "responses" / "plan-2.txt").is_file()


def test_schema_invalid_then_valid_recovers(tmp_path):
    runner, client = _client(tmp_path, ["garbage with no blocks", reply()])
    res = plan(PROFILE, client)
    assert res.source == "copilot" and len(runner.calls) == 2
    retry_prompt = runner.calls[1][runner.calls[1].index("-p") + 1]
    assert "missing SPEC block" in retry_prompt


def test_unavailable_falls_back_to_rules_with_reason(tmp_path):
    _, client = _client(tmp_path, [(1, "", "policy denied")])
    res = plan(PROFILE, client)
    assert res.source == "rules" and res.usage is None and "policy denied" in res.fallback_reason
    assert res.spec.stages


def test_timeout_retried_once_then_raised(tmp_path):
    exc = subprocess.TimeoutExpired("copilot", 1)
    runner, client = _client(tmp_path, [exc, exc, reply()])
    with pytest.raises(CopilotTimeoutError):
        plan(PROFILE, client)
    assert len(runner.calls) == 2


def test_copilot_missing_resolves_to_unavailable_and_plan_falls_back(tmp_path, monkeypatch):
    monkeypatch.delenv("SHIPIT_COPILOT_EXE", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(CopilotUnavailableError):
        resolve_copilot_exe()
    runner = Recording([])
    client = CopilotClient(runner, tmp_path, ROOT, tmp_path / ".shipit")
    res = plan(PROFILE, client)
    assert res.source == "rules" and runner.calls == []


def test_resolve_prefers_native_exe_over_shadowing_shim(tmp_path, monkeypatch):
    shim, npm = tmp_path / "shim", tmp_path / "npm"
    native = npm / "node_modules/@github/copilot/node_modules/@github/copilot-win32-x64"
    shim.mkdir()
    native.mkdir(parents=True)
    (shim / "copilot.exe").write_text("")
    (npm / "copilot.cmd").write_text("")
    (native / "copilot.exe").write_text("")
    monkeypatch.delenv("SHIPIT_COPILOT_EXE", raising=False)
    monkeypatch.setenv("PATH", os.pathsep.join([str(shim), str(npm)]))
    assert resolve_copilot_exe() == native / "copilot.exe"


def test_offline_never_invokes_copilot(tmp_path):
    runner, client = _client(tmp_path, [reply()])
    res = plan(PROFILE, client, offline=True)
    assert res.source == "rules" and runner.calls == []


@pytest.mark.skipif(sys.platform != "win32", reason="uses a .cmd shim")
def test_fake_copilot_executable_on_path(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "fake.py").write_text(
        "import sys, json, pathlib, os\n"
        "a = sys.argv[1:]\n"
        "pathlib.Path(a[a.index('--usage-output-file') + 1]).write_text(json.dumps("
        "{'modelMetrics': {'m': {'usage': {'inputTokens': 3}, 'requests': {'count': 1}}}}))\n"
        "print('cwd=' + os.getcwd())\n", encoding="utf-8")
    (bin_dir / "copilot.cmd").write_text(
        f'@"{sys.executable}" "%~dp0fake.py" %*\r\n', encoding="utf-8")
    monkeypatch.delenv("SHIPIT_COPILOT_EXE", raising=False)
    monkeypatch.setenv("PATH", str(bin_dir))
    repo = tmp_path / "repo"
    repo.mkdir()
    client = CopilotClient(Runner(), repo, ROOT, repo / ".shipit")
    res = client.run(AgentCall("ci-fixer", "hello", ("view",), deny_tools=("shell",)))
    assert res.returncode == 0 and f"cwd={repo}".lower() in res.text.lower()
    assert res.usage.input_tokens == 3 and res.usage.calls == 1
    assert (repo / ".shipit" / "prompts" / "plan.txt").read_text() == "hello"
