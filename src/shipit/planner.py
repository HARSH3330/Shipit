"""Planner: profile -> validated pipeline spec (SPEC FR-4, FR-5, NFR-4; DESIGN 3.5, 5.7).

Copilot receives only the profile. Invalid output is retried once with the error; a second
failure saves the response and raises SpecError (exit 1).
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Literal, NamedTuple

import yaml
from pydantic import ValidationError

from shipit import config
from shipit.copilot_client import (
    CopilotClient,
    extract_block,
    planner_call,
)
from shipit.errors import (
    CopilotOutputError,
    CopilotTimeoutError,
    CopilotUnavailableError,
    SpecError,
)
from shipit.models import Profile, PRText, Spec, semantic_errors
from shipit.tokens import UsageRecord

COMMIT_RE = re.compile(r"^(ci|fix\(ci\)|chore)(\([a-z-]+\))?: .{3,72}$")
SKILLS = {"python": "python-ci", "node": "node-ci"}

RulesFn = Callable[[Profile], "tuple[Spec, PRText]"]


class PlanResult(NamedTuple):
    spec: Spec
    pr: PRText
    usage: UsageRecord | None
    source: Literal["copilot", "rules"]
    payload_tokens: int
    fallback_reason: str | None = None


def build_plan_prompt(profile: Profile, retry_error: str | None = None,
                      previous: str | None = None) -> str:
    """Pure. Only the compact profile goes to Copilot (FR-4)."""
    prompt = (
        f"Plan the CI pipeline for this project. Load the skill `{SKILLS[profile.stack]}` first.\n"
        f"PROJECT PROFILE:\n{profile.to_json()}\n"
        "Return only the output contract blocks."
    )
    if retry_error:
        prompt = prompt.rsplit("\n", 1)[0] + (
            f"\nYOUR PREVIOUS ANSWER FAILED VALIDATION:\n{retry_error}\n"
            f"PREVIOUS ANSWER (truncated):\n{(previous or '')[:2000]}\n"
            "Fix the problems and return only the output contract blocks.")
    return prompt


def parse_plan_response(text: str) -> tuple[Spec, PRText]:
    """Extract SPEC/PR blocks and validate them against the models (FR-4)."""
    spec_text = extract_block(text, "SPEC")
    if spec_text is None:
        raise CopilotOutputError("missing SPEC block")
    pr_text = extract_block(text, "PR")
    if pr_text is None:
        raise CopilotOutputError("missing PR block")
    try:
        data = yaml.safe_load(spec_text)
    except yaml.YAMLError as exc:
        raise CopilotOutputError(f"SPEC is not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise CopilotOutputError("SPEC is not a YAML mapping")
    try:
        spec = Spec.model_validate(data)
    except ValidationError as exc:
        raise CopilotOutputError("SPEC schema errors: " + _flatten(exc)) from exc
    try:
        pr = json.loads(pr_text)
        subject = str(pr["commit_subject"])
        result = PRText(title=str(pr["pr_title"]), summary=str(pr["pr_summary"]),
                        commit_subject=subject)
    except (ValueError, KeyError, TypeError) as exc:
        raise CopilotOutputError(f"PR block invalid: {exc!r}") from exc
    if not COMMIT_RE.match(subject):
        raise CopilotOutputError(f"PR.commit_subject is not a Conventional Commit: {subject!r}")
    return spec, result


def semantic_check(spec: Spec, profile: Profile) -> list[str]:
    """Acyclic DAG, needs resolve, commands verbatim from profile, no metacharacters (FR-4)."""
    return semantic_errors(spec, profile)


def _flatten(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors())


def _default_rules(profile: Profile) -> tuple[Spec, PRText]:
    from shipit import rules_planner  # lazy: written independently (FR-5)

    fn = getattr(rules_planner, "rules_plan", None) or rules_planner.plan
    return fn(profile)


def _rules_result(profile: Profile, rules_fn: RulesFn | None,
                  reason: str | None) -> PlanResult:
    spec, pr = (rules_fn or _default_rules)(profile)
    return PlanResult(spec, pr, None, "rules", 0, reason)


def plan(profile: Profile, client: CopilotClient | None, *, offline: bool = False,
         model: str | None = None, rules_fn: RulesFn | None = None,
         deploy: bool = False) -> PlanResult:
    """CI plan, plus the CD `deploy` stage when deploy=True on a supported stack (FR-29)."""
    result = _plan_ci(profile, client, offline=offline, model=model, rules_fn=rules_fn)
    if deploy:
        from shipit.rules_planner import add_deploy_stage

        add_deploy_stage(result.spec.stages, profile, True)
    return result


def _plan_ci(profile: Profile, client: CopilotClient | None, *, offline: bool = False,
             model: str | None = None, rules_fn: RulesFn | None = None) -> PlanResult:
    """offline or no client -> rules planner (FR-5). Copilot unavailable -> rules fallback with
    a reason. Otherwise at most 1 + PLANNER_RETRIES calls (NFR-4); the second failure saves the
    response and raises SpecError."""
    if offline or client is None:
        return _rules_result(profile, rules_fn, None)
    retry_error: str | None = None
    previous: str | None = None
    for attempt in range(1 + config.PLANNER_RETRIES):
        prompt = build_plan_prompt(profile, retry_error, previous)
        try:
            res = client.run(planner_call(prompt, model or config.PLAN_MODEL))
        except CopilotUnavailableError as exc:
            return _rules_result(profile, rules_fn, str(exc))
        except CopilotTimeoutError:
            if attempt == config.PLANNER_RETRIES:
                raise
            continue
        try:
            spec, pr = parse_plan_response(res.text)
            errors = semantic_check(spec, profile)
            if errors:
                raise CopilotOutputError("; ".join(errors))
            return PlanResult(spec, pr, res.usage, "copilot", len(prompt) // 4)
        except CopilotOutputError as exc:
            retry_error, previous = str(exc), res.text
            saved = _save_response(client, attempt + 1, res.text)
            if attempt == config.PLANNER_RETRIES:
                raise SpecError(
                    f"Copilot returned an invalid pipeline twice: {exc}",
                    hint=f"response saved to {saved}; re-run with --offline-agent") from exc
    raise SpecError("planner exhausted")  # pragma: no cover


def _save_response(client: CopilotClient, n: int, text: str):
    out = client.artifacts / "responses"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"plan-{n}.txt"
    path.write_text(text, encoding="utf-8")
    return path
