"""Planner tests, offline via a fake runner (FR-4, FR-5, NFR-4)."""
import json
from pathlib import Path

import pytest

from shipit import config
from shipit.copilot_client import CopilotClient
from shipit.errors import CopilotTimeoutError, CopilotUnavailableError, SpecError
from shipit.models import Profile, PRText
from shipit.planner import build_plan_prompt, plan
from shipit.runner import CmdResult, FakeRunner

ROOT = Path(__file__).resolve().parent.parent
PROFILE = Profile.model_validate_json(
    (ROOT / "spikes" / "fixtures" / "profile.python.json").read_text(encoding="utf-8"))

GOOD_SPEC = """schema: shipit.pipeline/v1
name: CI
triggers: {push_branches: [main], pull_request_branches: [main]}
runtime:
  stack: python
  language_versions: ["3.11"]
  package_manager: pip
  cache: pip
  install_cmd: "python -m pip install -r requirements.txt -r requirements-dev.txt"
stages:
  - {id: lint, name: Lint, kind: lint, commands: ["ruff check ."]}
  - {id: test, name: Test, kind: test, needs: [lint], commands: ["pytest -q"]}
"""
PR = '{"commit_subject": "ci: add pipeline", "pr_title": "ci: add", "pr_summary": "s"}'


def reply(spec: str = GOOD_SPEC) -> str:
    return (f"=====BEGIN SPEC=====\n{spec}\n=====END SPEC=====\n"
            f"=====BEGIN PR=====\n{PR}\n=====END PR=====")


class Scripted(FakeRunner):
    def __init__(self, outputs):
        super().__init__()
        self.outputs = list(outputs)

    def run(self, args, *, cwd=None, timeout=60, env_extra=None):
        self.calls.append(list(args))
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return CmdResult(list(args), 0, out, "", 0.0)


def make(tmp_path, outputs):
    runner = Scripted(outputs)
    return runner, CopilotClient(runner, tmp_path, ROOT, tmp_path / ".shipit", exe="copilot")


def test_planner_ok_prompt_has_only_profile(tmp_path):
    runner, client = make(tmp_path, [reply()])
    res = plan(PROFILE, client)
    assert res.source == "copilot" and len(runner.calls) == 1
    prompt = runner.calls[0][runner.calls[0].index("-p") + 1]
    assert prompt == build_plan_prompt(PROFILE) and PROFILE.to_json() in prompt


def test_planner_retry_once(tmp_path):
    bad = GOOD_SPEC.replace("ruff check .", "ruff check . && rm -rf /")
    runner, client = make(tmp_path, [reply(bad), reply()])
    res = plan(PROFILE, client)
    assert res.source == "copilot" and len(runner.calls) == 2
    retry_prompt = runner.calls[1][runner.calls[1].index("-p") + 1]
    assert "FAILED VALIDATION" in retry_prompt and "not an allowed command" in retry_prompt


def test_planner_second_failure_saves_response_and_raises(tmp_path):
    runner, client = make(tmp_path, ["no blocks", "still none"])
    with pytest.raises(SpecError) as ei:
        plan(PROFILE, client)
    assert ei.value.exit_code == 1 and len(runner.calls) == 2
    assert (tmp_path / ".shipit" / "responses" / "plan-2.txt").read_text() == "still none"


def test_planner_rejects_cycle_and_unknown_need(tmp_path):
    cyc = GOOD_SPEC.replace("needs: [lint]", "needs: [test]")
    unk = GOOD_SPEC.replace("needs: [lint]", "needs: [nope]")
    for bad, msg in ((cyc, "itself"), (unk, "unknown stage")):
        _, client = make(tmp_path, [reply(bad), reply(bad)])
        with pytest.raises(SpecError, match=msg):
            plan(PROFILE, client)


def test_nfr4_loops_bounded_planner(tmp_path):
    assert config.PLANNER_RETRIES == 1
    runner, client = make(tmp_path, ["x"] * 10)
    with pytest.raises(SpecError):
        plan(PROFILE, client)
    assert len(runner.calls) == 2
    runner, client = make(tmp_path, [_timeout(), _timeout(), "x"])
    with pytest.raises(CopilotTimeoutError):
        plan(PROFILE, client)
    assert len(runner.calls) == 2


def _timeout():
    return CopilotTimeoutError("t")


def test_planner_offline_uses_injected_rules_without_copilot():
    sentinel = (object(), PRText(title="t", summary="s", commit_subject="ci: x y"))
    res = plan(PROFILE, None, offline=True, rules_fn=lambda p: sentinel)
    assert res.source == "rules" and res.usage is None and res.spec is sentinel[0]


def test_planner_falls_back_when_copilot_unavailable(tmp_path):
    class Gone(FakeRunner):
        def run(self, args, **kw):
            raise CopilotUnavailableError("no copilot")

    client = CopilotClient(Gone(), tmp_path, ROOT, tmp_path / ".shipit", exe="copilot")
    sentinel = (object(), PRText(title="t", summary="s", commit_subject="ci: x y"))
    res = plan(PROFILE, client, rules_fn=lambda p: sentinel)
    assert res.source == "rules" and "no copilot" in res.fallback_reason


def test_profile_fixture_roundtrip():
    assert json.loads(PROFILE.to_json())["stack"] == "python"


def test_fr5_nonzero_exit_empty_stdout_falls_back_to_rules(tmp_path):
    class AuthFail(FakeRunner):
        def run(self, args, **kw):
            return CmdResult(list(args), 1, "", "not logged in", 0.0)

    client = CopilotClient(AuthFail(), tmp_path, ROOT, tmp_path / ".shipit", exe="copilot")
    sentinel = (object(), PRText(title="t", summary="s", commit_subject="ci: x y"))
    res = plan(PROFILE, client, rules_fn=lambda p: sentinel)
    assert res.source == "rules" and "not logged in" in res.fallback_reason
