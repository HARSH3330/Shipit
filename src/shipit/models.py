"""Pydantic models for project-profile.json and pipeline.spec.yaml (DESIGN Â§4; SPEC FR-2, FR-4)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from shipit import config

DOCKER_CMD = "docker build -t shipit-ci:test ."
HEALTH_CMD = "echo healthcheck-stub"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Language(_Strict):
    name: Literal["python", "node"]
    version: str | None = None
    version_source: str | None = None


class Commands(_Strict):
    lint: str | None = None
    test: str | None = None
    typecheck: str | None = None
    build: str | None = None


class SecretRef(_Strict):
    name: str
    source: str

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not config.SECRET_NAME_RE.match(v):
            raise ValueError(f"invalid secret name {v!r}")
        return v


class Profile(_Strict):
    schema_: Literal["shipit.profile/v1"] = Field("shipit.profile/v1", alias="schema")
    repo_name: str
    default_branch: str = "main"
    stack: Literal["python", "node"]
    framework: Literal["fastapi", "flask", "django", "nextjs", "react", "express", "none"] = "none"
    language: Language
    package_manager: Literal["pip", "poetry", "uv", "npm", "pnpm", "yarn"]
    lockfile: str | None = None
    dependency_files: list[str] = []
    install_cmd: str
    commands: Commands
    tools_detected: list[str] = []
    test_dirs: list[str] = []
    has_dockerfile: bool = False
    existing_workflows: list[str] = []
    required_secrets: list[SecretRef] = []
    warnings: list[str] = []

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    def to_json(self) -> str:
        """Compact, key-ordered JSON: identical input gives identical bytes (NFR-8)."""
        return json.dumps(self.model_dump(by_alias=True), separators=(",", ":"), sort_keys=False)

    def size_ok(self) -> bool:
        return len(self.to_json().encode()) <= config.PROFILE_MAX_BYTES


def cd_supported(stack: str, framework: str | None = None) -> bool:
    """FR-29: --deploy (GitHub Pages) is generated for Next.js/Node stacks only."""
    return stack == "node" and framework in (None, "nextjs")


def pages_url(owner: str, repo: str) -> str:
    """GitHub Pages project URL: https://<owner lower>.github.io/<repo>/ (FR-29)."""
    return f"https://{owner.lower()}.github.io/{repo}/"


class Triggers(_Strict):
    push_branches: list[str] = Field(min_length=1)
    pull_request_branches: list[str] = Field(min_length=1)


class Runtime(_Strict):
    stack: Literal["python", "node"]
    language_versions: list[str] = Field(min_length=1, max_length=3)
    package_manager: Literal["pip", "npm"]
    cache: Literal["pip", "npm"]
    install_cmd: str


class Stage(_Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,30}$")
    name: str = Field(max_length=30)
    kind: Literal["lint", "typecheck", "test", "build", "docker", "healthcheck", "deploy"]
    needs: list[str] = []
    matrix: bool = False
    commands: list[str] = Field(min_length=1, max_length=3)
    description: str = Field("", max_length=120)
    cd: bool = False  # continuous-delivery stage (FR-29), shown apart from CI


class Spec(_Strict):
    schema_: Literal["shipit.pipeline/v1"] = Field("shipit.pipeline/v1", alias="schema")
    name: str = Field("CI", pattern=r"^[A-Za-z0-9 _-]{1,40}$")
    triggers: Triggers
    runtime: Runtime
    secrets_required: list[str] = []
    stages: list[Stage] = Field(min_length=1, max_length=8)
    rationale: str = Field("", max_length=400)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class PRText(_Strict):
    title: str
    summary: str
    commit_subject: str


def graph_errors(spec: Spec) -> list[str]:
    """Graph level: unique ids, resolvable needs, no self-edge, acyclic (Kahn)."""
    errors: list[str] = []
    ids = [s.id for s in spec.stages]
    if len(set(ids)) != len(ids):
        errors.append("stages: duplicate ids")
    known = set(ids)
    for i, s in enumerate(spec.stages):
        for n in s.needs:
            if n == s.id:
                errors.append(f"stages[{i}].needs: {n!r} depends on itself")
            elif n not in known:
                errors.append(f"stages[{i}].needs: unknown stage {n!r}")
    if errors:
        return errors
    indeg = {s.id: len(s.needs) for s in spec.stages}
    ready = [k for k, v in indeg.items() if v == 0]
    seen = 0
    while ready:
        cur = ready.pop()
        seen += 1
        for s in spec.stages:
            if cur in s.needs:
                indeg[s.id] -= 1
                if indeg[s.id] == 0:
                    ready.append(s.id)
    if seen != len(ids):
        errors.append("stages: dependency cycle")
    return errors


def semantic_errors(spec: Spec, profile: Profile, *, allow_healthcheck: bool = False) -> list[str]:
    """Semantic level (DESIGN Â§4.5 step 4). Returns a flat list so it can be sent back in a retry.
    The healthcheck stub stage is rejected unless `allow_healthcheck` opts in (FR-27)."""
    errors = graph_errors(spec)
    rt = spec.runtime
    for field in ("stack", "package_manager", "install_cmd"):
        if getattr(rt, field) != getattr(profile, field):
            errors.append(f"runtime.{field}: must equal profile value {getattr(profile, field)!r}")
    if rt.cache != profile.package_manager:
        errors.append("runtime.cache: must equal the package manager")
    allowed = {c for c in profile.commands.model_dump().values() if c}
    if profile.has_dockerfile:
        allowed.add(DOCKER_CMD)
    allowed.add(HEALTH_CMD)
    support = {"lint": profile.commands.lint, "test": profile.commands.test,
               "build": profile.commands.build, "typecheck": profile.commands.typecheck,
               "docker": DOCKER_CMD if profile.has_dockerfile else None,
               "healthcheck": HEALTH_CMD,
               "deploy": (profile.commands.build
                          if cd_supported(profile.stack, profile.framework) else None)}
    for i, st in enumerate(spec.stages):
        if st.kind == "healthcheck" and not allow_healthcheck:
            errors.append(f"stages[{i}].kind: healthcheck stage is opt-in only")
        if not support[st.kind]:
            errors.append(f"stages[{i}].kind: profile has no {st.kind} support")
        if st.matrix and not (st.kind == "test" and profile.stack == "python"):
            errors.append(f"stages[{i}].matrix: only allowed on python test stages")
        for j, cmd in enumerate(st.commands):
            if not config.COMMAND_RE.match(cmd) or cmd not in allowed:
                errors.append(f"stages[{i}].commands[{j}]: {cmd!r} is not an allowed command")
    secret_names = {s.name for s in profile.required_secrets}
    for name in spec.secrets_required:
        if name not in secret_names or not config.SECRET_NAME_RE.match(name):
            errors.append(f"secrets_required: {name!r} not in profile")
    for field in ("push_branches", "pull_request_branches"):
        if profile.default_branch not in getattr(spec.triggers, field):
            errors.append(f"triggers.{field}: must contain {profile.default_branch!r}")
    version_re = {"python": r"^3\.(9|1[0-3])$", "node": r"^(18|20|22)$"}[rt.stack]
    for v in rt.language_versions:
        if not re.match(version_re, v):
            errors.append(f"runtime.language_versions: {v!r} unsupported for {rt.stack}")
    return errors


# --- Wave 2: ship and heal models (DESIGN 3.11, 3.12, 3.17) -------------------------------

class ShipResult(BaseModel):
    branch: str
    commit_sha: str = ""
    pr_url: str = ""
    pr_number: int = 0
    base: str = "main"
    workflow_file: str = ""
    existing: bool = False
    commands: list[str] = []


class JobInfo(BaseModel):
    name: str
    status: str = ""
    conclusion: str | None = None
    job_id: int = 0


class RunInfo(BaseModel):
    run_id: int
    head_sha: str = ""
    status: str = ""
    conclusion: str | None = None
    url: str = ""
    jobs: list[JobInfo] = []


class Diagnosis(BaseModel):
    category: str = "unknown"
    summary: str = ""
    root_cause: str = ""
    fixable: bool = False
    touches_app_code: bool = False
    suggested_app_change: str | None = None
    confidence: str = "low"
    commit_subject: str = ""


class FixProposal(BaseModel):
    diagnosis: Diagnosis
    files: dict[str, str] = {}

    @property
    def touches_app_code(self) -> bool:
        return self.diagnosis.touches_app_code


class AppliedFix(BaseModel):
    n: int
    files: list[str] = []
    result: str
    sha: str = ""


class HealContext(BaseModel):
    repo: Path
    branch: str
    default_branch: str
    pr_number: int
    profile: Profile
    run: RunInfo
    max_attempts: int = config.MAX_HEAL
    artifacts: Path = Path(config.SHIPIT_DIR)
    fix_models: tuple[str | None, str | None] = (None, None)


class HealOutcome(BaseModel):
    green: bool
    attempts: int = 0
    fixes: list[AppliedFix] = []
    last_diagnosis: Diagnosis | None = None
    run_url: str = ""
    needs_human: bool = False
    guard_rejected: bool = False
    reason: str = ""
    log_excerpt: str = ""
    infra_cause: str = ""  # masked annotation text when CI failed for a non-CI-fixable reason
