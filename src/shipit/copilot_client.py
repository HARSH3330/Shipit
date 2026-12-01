"""Copilot CLI client: argv construction, bounded execution, marker-block parsing.

Implements the Copilot side of SPEC FR-4 (marker blocks), NFR-3 (minimal tools, nothing
auto-approving) and NFR-4 (call timeout <= config.COPILOT_TIMEOUT_S). DESIGN sections 3.4, 5.6.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from shipit import config
from shipit.errors import CopilotOutputError, CopilotTimeoutError, CopilotUnavailableError
from shipit.masking import mask
from shipit.runner import Runner
from shipit.tokens import UsageRecord, parse_usage_file

# NFR-3: the tool surface of each runtime agent.
PLANNER_TOOLS = ("skill",)
FIXER_TOOLS = ("view", "grep", "glob", "skill")
FIXER_DENY = ("read(.env)", "read(.env.*)", "shell", "write")
SECRET_ENV_VARS = "GH_TOKEN,GITHUB_TOKEN"


@dataclass(frozen=True)
class AgentCall:
    agent: str
    prompt: str
    available_tools: tuple[str, ...]
    deny_tools: tuple[str, ...] = ()
    model: str | None = None
    timeout_s: int = config.COPILOT_TIMEOUT_S
    max_ai_credits: int | None = None
    label: str = "plan"


@dataclass
class CopilotResult:
    text: str
    usage: UsageRecord
    duration_s: float
    model: str | None
    returncode: int
    stderr: str = field(default="", repr=False)


def planner_call(prompt: str, model: str | None = None) -> AgentCall:
    """pipeline-architect: skill tool only (NFR-3)."""
    return AgentCall("pipeline-architect", prompt, PLANNER_TOOLS, model=model,
                     max_ai_credits=30, label="plan")


def fixer_call(prompt: str, attempt: int, model: str | None = None) -> AgentCall:
    """ci-fixer: read-only tools, shell/write and .env* reads denied (NFR-3)."""
    return AgentCall("ci-fixer", prompt, FIXER_TOOLS, deny_tools=FIXER_DENY, model=model,
                     max_ai_credits=40, label=f"heal-{attempt}")


def resolve_copilot_exe() -> Path:
    """SHIPIT_COPILOT_EXE, else the native copilot.exe next to the npm shim, else PATH."""
    override = os.environ.get("SHIPIT_COPILOT_EXE")
    if override and Path(override).exists():
        return Path(override)
    found = shutil.which("copilot")
    # every PATH dir is checked: an IDE shim (VS Code copilot-shim) can shadow the npm install
    # and fails on multi-line prompts
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        base = Path(entry)
        for hit in sorted(base.glob("node_modules/@github/copilot/node_modules/@github/"
                                    "copilot-*-*/copilot*")):
            if hit.stem == "copilot" and hit.is_file():
                return hit
    if found:
        return Path(found)
    raise CopilotUnavailableError(
        "GitHub Copilot CLI not found",
        hint="install it (npm i -g @github/copilot), or re-run with --offline-agent")


def build_argv(exe: Path | str, repo: Path, assets_root: Path, call: AgentCall,
               usage_file: Path, *, with_model: bool = True) -> list[str]:
    """argv for one agent call (DESIGN 5.6). Only explicitly listed tools; deny rules on top."""
    argv = [str(exe), "-C", str(repo), "-p", call.prompt, "--agent", call.agent,
            "--add-dir", str(assets_root), "-s", "--no-ask-user", "--no-custom-instructions",
            "--disable-builtin-mcps", "--available-tools", *call.available_tools]
    argv += [f"--deny-tool={d}" for d in call.deny_tools]
    argv.append(f"--secret-env-vars={SECRET_ENV_VARS}")
    if with_model and call.model:
        argv += ["--model", call.model]
    if call.max_ai_credits:
        argv += ["--max-ai-credits", str(call.max_ai_credits)]
    argv += ["--usage-output-file", str(usage_file)]
    return argv


class CopilotClient:
    def __init__(self, runner: Runner, repo: Path, assets_root: Path, artifacts: Path,
                 exe: Path | str | None = None) -> None:
        self.runner = runner
        self.repo = repo
        self.assets_root = assets_root
        self.artifacts = artifacts
        self._exe = exe

    def run(self, call: AgentCall) -> CopilotResult:
        """Run one agent call, save prompt and response under artifacts. Exit 0 does not prove
        success: callers must parse and validate the text (FR-4)."""
        exe = self._exe or resolve_copilot_exe()
        self.artifacts.mkdir(parents=True, exist_ok=True)
        (self.artifacts / "prompts").mkdir(exist_ok=True)
        (self.artifacts / "prompts" / f"{call.label}.txt").write_text(call.prompt, encoding="utf-8")
        usage_file = self.artifacts / f"usage-{call.label}.json"
        timeout = min(call.timeout_s, config.COPILOT_TIMEOUT_S)
        start = time.monotonic()
        res = self._exec(exe, call, usage_file, timeout, True)
        if res.returncode != 0 and "is not available" in res.stderr and call.model:
            res = self._exec(exe, call, usage_file, timeout, False)
        if res.returncode == 127:
            raise CopilotUnavailableError("Copilot CLI could not be started",
                                          hint="re-run with --offline-agent")
        if res.returncode != 0 and "No such agent" in (res.stderr + res.stdout):
            raise CopilotUnavailableError(
                f"Copilot does not know agent {call.agent!r}",
                hint=f"check that {self.assets_root / '.github' / 'agents'} exists")
        if res.returncode != 0 and not res.stdout.strip():
            # auth/policy failure: nothing to parse or retry, so let the planner fall back (FR-5)
            raise CopilotUnavailableError(
                f"Copilot failed (exit {res.returncode}): {mask(res.stderr.strip()[:200]) or 'no output'}",
                hint="run `copilot login` / check your Copilot policy, or re-run with --offline-agent")
        return CopilotResult(res.stdout, _read_usage(usage_file, call.label), time.monotonic() - start,
                             call.model, res.returncode, res.stderr)

    def _exec(self, exe, call: AgentCall, usage_file: Path, timeout: int, with_model: bool):
        argv = build_argv(exe, self.repo, self.assets_root, call, usage_file,
                          with_model=with_model)
        try:
            return self.runner.run(argv, cwd=self.repo, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise CopilotTimeoutError(
                f"Copilot call timed out after {timeout}s",
                hint="retry, or re-run with --offline-agent") from exc


def _read_usage(path: Path, label: str) -> UsageRecord:
    try:
        return parse_usage_file(path, label)
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return UsageRecord(label=label, model="unknown")


def extract_block(text: str, name: str) -> str | None:
    """Content between =====BEGIN name===== and =====END name===== (first match), stripped."""
    m = re.search(rf"=====BEGIN {re.escape(name)}=====[ \t]*\r?\n(.*?)\r?\n[ \t]*"
                  rf"=====END {re.escape(name)}=====", text, re.DOTALL)
    return m.group(1).strip() if m else None


def extract_files(text: str) -> dict[str, str]:
    """Parse FILE blocks to {path: content}. Rejects duplicate, absolute, '..' or backslash paths."""
    files: dict[str, str] = {}
    pattern = (r"=====BEGIN FILE path=([^\r\n=]+?)=====[ \t]*\r?\n(.*?)\r?\n=====END FILE=====")
    for m in re.finditer(pattern, text, re.DOTALL):
        path, content = m.group(1).strip(), m.group(2)
        if (not path or "\\" in path or path.startswith("/") or re.match(r"^[A-Za-z]:", path)
                or ".." in path.split("/")):
            raise CopilotOutputError(f"forbidden file path in response: {path!r}")
        if path in files:
            raise CopilotOutputError(f"duplicate file block for {path!r}")
        files[path] = content + "\n"
    return files
