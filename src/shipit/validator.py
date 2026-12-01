"""Workflow validator: actionlint plus static safety checks (SPEC FR-9, NFR-10)."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import yaml
from pydantic import BaseModel

from shipit.errors import PreflightError, WorkflowInvalidError
from shipit.runner import Runner

ACTIONLINT_FORMAT = "{{json .}}"

_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bpull_request_target\b"), "pull_request_target is forbidden"),
    (re.compile(r"permissions:\s*write-all\b"), "permissions: write-all is forbidden"),
    (re.compile(r"continue-on-error:\s*(?!false\b)\S"),
     "continue-on-error weakens CI and is forbidden"),
    (re.compile(r"\|\|\s*(true|exit\s+0|:)(\s|$)"), "'|| true' hides failures and is forbidden"),
    (re.compile(r"\b(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(ba|z|da)?sh\b"),
     "piping curl/wget into a shell is forbidden"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"),
     "literal GitHub token found"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "literal AWS access key found"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "literal private key found"),
)


class LintFinding(BaseModel):
    kind: str
    message: str
    line: int = 0
    column: int = 0
    snippet: str = ""


class LintResult(BaseModel):
    ok: bool
    findings: list[LintFinding]
    actionlint_version: str = ""


def _actionlint_version(runner: Runner) -> str:
    res = runner.run(["actionlint", "-version"])
    return res.stdout.strip().splitlines()[0] if res.returncode == 0 and res.stdout.strip() else ""


def run_actionlint(path: Path, runner: Runner) -> LintResult:
    """Run actionlint: exit 0 is clean, exit 1 carries JSON findings, anything else is
    reported as a missing/broken tool (FR-9, FR-1)."""
    hint = "Install actionlint (https://github.com/rhysd/actionlint) and put it on PATH."
    try:
        res = runner.run(["actionlint", "-no-color", "-format", ACTIONLINT_FORMAT, str(path)],
                         timeout=60)
    except subprocess.TimeoutExpired as exc:
        raise PreflightError("actionlint timed out after 60s",
                             hint="Re-run; if it persists, check actionlint is not hanging.") from exc
    if res.returncode == 127 or res.returncode not in (0, 1):
        raise PreflightError(
            f"actionlint unavailable or crashed (exit {res.returncode}): {res.stderr.strip()[:200]}",
            hint=hint)
    version = _actionlint_version(runner)
    if res.returncode == 0:
        return LintResult(ok=True, findings=[], actionlint_version=version)
    try:
        raw = json.loads(res.stdout or "[]") or []
        findings = [
            LintFinding(kind=str(f.get("kind", "")), message=str(f.get("message", "")),
                        line=int(f.get("line", 0)), column=int(f.get("column", 0)),
                        snippet=str(f.get("snippet", "")))
            for f in raw
        ]
    except (ValueError, TypeError, AttributeError):
        findings = [LintFinding(kind="actionlint", message=(res.stdout or res.stderr).strip())]
    return LintResult(ok=False, findings=findings, actionlint_version=version)


def static_safety_check(text: str) -> list[str]:
    """YAML parse plus safety rules; returns human-readable problems (FR-9)."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return [f"invalid YAML: {exc}"]
    if not isinstance(doc, dict) or not isinstance(doc.get("jobs"), dict):
        return ["workflow must be a mapping with a 'jobs' section"]
    problems: list[str] = []
    for no, line in enumerate(text.splitlines(), 1):
        code = line.lstrip()
        if code.startswith("#"):
            continue
        for rule, message in _RULES:
            if rule.search(line):
                problems.append(f"line {no}: {message}")
    jobs = doc["jobs"]
    if "permissions" not in doc and not all(
            isinstance(j, dict) and "permissions" in j for j in jobs.values()):
        problems.append("missing 'permissions' block (set least privilege, e.g. contents: read)")
    return problems


def validate_workflow(path: Path, runner: Runner) -> LintResult:
    """Static checks then actionlint; raises WorkflowInvalidError with a report on failure (FR-9)."""
    problems = static_safety_check(path.read_text(encoding="utf-8"))
    result = run_actionlint(path, runner)
    if problems or not result.ok:
        lines = [f"- {p}" for p in problems]
        lines += [f"- actionlint {f.kind}: {f.message} (line {f.line}:{f.column})"
                  for f in result.findings]
        raise WorkflowInvalidError(
            f"{path.name} failed validation:\n" + "\n".join(lines),
            hint="Fix the template or spec and re-run `shipit validate`; nothing was committed.")
    return result
