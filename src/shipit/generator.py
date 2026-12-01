"""Workflow generator: renders ci.yml from Jinja templates, never from an LLM (SPEC FR-8, NFR-8)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from shipit.errors import GenerationError
from shipit.models import Profile, Spec, cd_supported

TEMPLATE_DIR = Path(__file__).parent / "templates"
WORKFLOW_DIR = ".github/workflows"
DEFAULT_NODE_VERSION = "20"
NODE_VERSIONS = ("18", "20", "22")

ACTIONS = {
    "checkout": "actions/checkout@v4",
    "setup_python": "actions/setup-python@v5",
    "setup_node": "actions/setup-node@v4",
    "cache": "actions/cache@v4",
    "configure_pages": "actions/configure-pages@v5",
    "upload_pages": "actions/upload-pages-artifact@v3",
    "deploy_pages": "actions/deploy-pages@v4",
}

_PLAIN_RE = re.compile(r"^[A-Za-z0-9_./][A-Za-z0-9_./ =+@:${}()*-]*$")
_RESERVED = {"true", "false", "null", "yes", "no", "on", "off", "~"}


def _yq_str(value: object) -> str:
    """Always-quoted YAML scalar (JSON strings are valid YAML)."""
    return json.dumps(str(value))


def _yq(value: object) -> str:
    """YAML-safe scalar: plain when unambiguous, else double-quoted."""
    text = str(value)
    unsafe = (
        not _PLAIN_RE.match(text)
        or ": " in text
        or " #" in text
        or text.endswith((":", " "))
        or text.lower() in _RESERVED
        or re.fullmatch(r"[-+]?[0-9._]+", text) is not None
    )
    return _yq_str(text) if unsafe else text


def _env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        undefined=StrictUndefined,
        autoescape=False,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
        # GitHub expressions use ${{ }}, so Jinja uses <% %> and << >> instead.
        block_start_string="<%",
        block_end_string="%>",
        variable_start_string="<<",
        variable_end_string=">>",
        comment_start_string="<#",
        comment_end_string="#>",
    )
    env.filters.update(yq=_yq, yq_str=_yq_str, job_name=_job_name)
    return env


def _job_name(stage) -> str:
    if stage.matrix:
        return f"{stage.name} (py${{{{ matrix.python-version }}}})"
    return stage.name


def _node_major(version: str | None) -> str | None:
    match = re.match(r"^\D*(\d+)", version or "")
    return match.group(1) if match and match.group(1) in NODE_VERSIONS else None


def _versions(spec: Spec, profile: Profile) -> list[str]:
    if spec.runtime.stack == "node":
        major = _node_major(profile.language.version) or _node_major(
            spec.runtime.language_versions[0])
        return [major or DEFAULT_NODE_VERSION]
    return list(spec.runtime.language_versions)


def render_workflow(spec: Spec, profile: Profile, *, deploy: bool | None = None) -> str:
    """Render the workflow text; the same spec and profile give identical bytes (FR-8, NFR-8).

    CD stages (FR-29) are rendered when deploy is True or None (follow the spec) and the stack
    supports it; deploy=False or an unsupported stack drops them, leaving CI-only output."""
    rt = spec.runtime
    if rt.stack not in ("python", "node") or rt.package_manager not in ("pip", "npm"):
        raise GenerationError(
            f"unsupported stack/package manager: {rt.stack}/{rt.package_manager}",
            hint="ShipIt supports Python (pip) and Node (npm) projects.",
        )
    with_cd = deploy is not False and cd_supported(rt.stack, profile.framework)
    stages = [s for s in spec.stages if with_cd or not s.cd]
    try:
        return _env().get_template("ci.yml.j2").render(
            spec=spec,
            profile=profile,
            stages=stages,
            versions=_versions(spec, profile),
            matrix_key="python-version" if rt.stack == "python" else "node-version",
            dependency_files=profile.dependency_files if rt.stack == "python" else [],
            lockfile=profile.lockfile or "package-lock.json",
            is_next=profile.framework == "nextjs",
            actions=ACTIONS,
        )
    except GenerationError:
        raise
    except Exception as exc:
        raise GenerationError(f"template rendering failed: {exc}") from exc


def workflow_path(repo: Path, profile: Profile) -> Path:
    """ci.yml, or shipit-ci.yml when ci.yml already exists: never overwrite (FR-8)."""
    base = repo / WORKFLOW_DIR
    ci = base / "ci.yml"
    return base / "shipit-ci.yml" if ci.exists() else ci


def write_workflow(repo: Path, text: str, profile: Profile) -> Path:
    """Write the rendered workflow to the path chosen by workflow_path (FR-8)."""
    path = workflow_path(repo, profile)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path
