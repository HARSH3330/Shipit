"""Deterministic rules planner: Profile -> (Spec, PRText), offline (SPEC FR-5, NFR-8; DESIGN 3.6).

Lint/typecheck/test run in parallel, build needs all of them, docker needs everything else,
the version matrix applies to python test stages only. No LLM, no network.
"""
from __future__ import annotations

from shipit.errors import SpecError
from shipit.models import (
    DOCKER_CMD,
    HEALTH_CMD,
    Profile,
    PRText,
    Runtime,
    Spec,
    Stage,
    Triggers,
    cd_supported,
    graph_errors,
)

PY_MIN, PY_MAX = 9, 13
NODE_VERSIONS = (18, 20, 22)
DEFAULT_PY = (3, 11)
DEFAULT_NODE = 20

_STAGES = (
    ("lint", "Lint", "Static analysis"),
    ("typecheck", "Typecheck", "Type checking"),
    ("test", "Test", "Run the test suite"),
    ("build", "Build", "Production build"),
)


def _python_versions(version: str | None) -> list[str]:
    major_minor = DEFAULT_PY
    if version and version.count(".") == 1 and all(p.isdigit() for p in version.split(".")):
        major_minor = (int(version.split(".")[0]), int(version.split(".")[1]))
    minor = min(max(major_minor[1], PY_MIN), PY_MAX)
    if minor == PY_MAX:
        return [f"3.{PY_MAX - 1}", f"3.{PY_MAX}"]
    return [f"3.{minor}", f"3.{minor + 1}"]


def _node_version(version: str | None) -> str:
    major = int(version) if version and version.isdigit() else DEFAULT_NODE
    return str(max((v for v in NODE_VERSIONS if v <= major), default=NODE_VERSIONS[0]))


def _describe(kind: str, cmd: str) -> str:
    label = {k: d for k, _, d in _STAGES}.get(kind, "Docker image build")
    return f"{label}: {cmd}"[:120]


def add_deploy_stage(stages: list[Stage], profile: Profile, deploy: bool) -> None:
    """FR-29: append the CD stage after every CI check; Next.js only, others stay CI-only."""
    ci_ids = [s.id for s in stages if s.id in ("lint", "typecheck", "test", "build")]
    if (deploy and cd_supported(profile.stack, profile.framework) and "build" in ci_ids
            and not any(s.id == "deploy" for s in stages)):
        stages.append(Stage(id="deploy", name="Deploy", kind="deploy", needs=ci_ids, cd=True,
                            commands=[profile.commands.build or ""],
                            description="CD: deploy to GitHub Pages after merge"))


def rules_plan(profile: Profile, *, healthcheck: bool = False,
               deploy: bool = False) -> tuple[Spec, PRText]:
    """Never raises for a supported profile; SpecError only if no stage can be built.

    healthcheck=True opts in to the commented-out health-check stub stage (FR-27).
    """
    stages: list[Stage] = []
    commands = profile.commands.model_dump()
    is_py = profile.stack == "python"
    for kind, name, _ in _STAGES:
        cmd = commands.get(kind)
        if not cmd:
            continue
        needs = [s.id for s in stages] if kind == "build" else []
        stages.append(Stage(id=kind, name=name, kind=kind, needs=needs,
                            matrix=is_py and kind == "test", commands=[cmd],
                            description=_describe(kind, cmd)))
    if profile.has_dockerfile and stages:
        stages.append(Stage(id="docker", name="Docker build", kind="docker",
                            needs=[s.id for s in stages], commands=[DOCKER_CMD],
                            description=_describe("docker", DOCKER_CMD)))
    if healthcheck and stages:
        stages.append(Stage(id="healthcheck", name="Health check (stub)", kind="healthcheck",
                            needs=[s.id for s in stages], commands=[HEALTH_CMD],
                            description="Post-deploy health check placeholder (commented out)"))
    add_deploy_stage(stages, profile, deploy)
    if not stages:
        raise SpecError("Profile has no lint/test/build commands to plan.",
                        hint="Add a lint, test or build script and re-run detection.")

    versions = _python_versions(profile.language.version) if is_py \
        else [_node_version(profile.language.version)]
    spec = Spec(
        triggers=Triggers(push_branches=[profile.default_branch],
                          pull_request_branches=[profile.default_branch]),
        runtime=Runtime(stack=profile.stack, language_versions=versions,
                        package_manager=profile.package_manager,  # type: ignore[arg-type]
                        cache=profile.package_manager,  # type: ignore[arg-type]
                        install_cmd=profile.install_cmd),
        secrets_required=[s.name for s in profile.required_secrets],
        stages=stages,
        rationale=_rationale(profile, stages, versions),
    )
    errors = graph_errors(spec)
    if errors:
        raise SpecError("; ".join(errors))
    return spec, _pr_text(profile, spec)


def _rationale(profile: Profile, stages: list[Stage], versions: list[str]) -> str:
    ids = {s.id for s in stages}
    parallel = [i for i in ("lint", "typecheck", "test") if i in ids]
    parts = []
    if len(parallel) > 1:
        parts.append(f"{', '.join(parallel)} run in parallel")
    if "build" in ids:
        parts.append("build only runs when the checks pass")
    if "docker" in ids:
        parts.append("the Docker image builds last")
    if "deploy" in ids:
        parts.append("deploy to GitHub Pages runs only on push to the default branch")
    if profile.stack == "python":
        src = "from the detected version" if profile.language.version else "as the default"
        parts.append(f"tests run on {' and '.join(versions)} {src}")
    return ("Rules planner (offline): " + "; ".join(parts) + ".")[:400]


def _pr_text(profile: Profile, spec: Spec) -> PRText:
    lines = [
        "## Add CI",
        "",
        (f"ShipIt generated a GitHub Actions workflow for this {profile.stack} repo "
        f"({profile.framework if profile.framework != 'none' else 'no framework'}, "
        f"{profile.package_manager})."),
        "",
        "Planned with ShipIt's deterministic rules planner (offline; Copilot was not used).",
        "",
        "### Stages",
    ]
    for st in spec.stages:
        needs = f" (after {', '.join(st.needs)})" if st.needs else ""
        lines.append(f"- **{st.name}**{needs}: `{st.commands[0]}`")
    lines += ["", (f"Runs on: {', '.join(spec.runtime.language_versions)} "
                  f"({profile.stack}), triggers on push and pull request to "
                  f"`{profile.default_branch}`.")]
    if spec.secrets_required:
        lines += ["", "### Secrets to configure (names only)"]
        lines += [f"- `{n}`" for n in spec.secrets_required]
    return PRText(title="ci: add GitHub Actions CI pipeline", summary="\n".join(lines),
                  commit_subject="ci: add GitHub Actions workflow (ShipIt)")
