"""Deterministic stack detector: repo -> Profile (SPEC FR-2, FR-3, FR-13, NFR-8; DESIGN 3.3, 4.3).

No LLM, no network, no subprocess. Reads at most 300 files of at most 100 KB each,
never reads `.env*` files, lists secrets by NAME only, and writes nothing
(except `write_profile`, which only touches `.shipit/project-profile.json`).
Unsupported repos raise UnsupportedRepoError (exit 4).
"""
from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from pathlib import Path
from typing import Literal

from shipit import config
from shipit.errors import UnsupportedRepoError
from shipit.models import Commands, Language, Profile, SecretRef

MAX_FILES = 300
MAX_FILE_BYTES = 100 * 1024
MAX_SECRETS = 10

SKIP_DIRS = frozenset({
    "node_modules", "venv", "env", "__pycache__", "dist", "build", "site-packages",
    "htmlcov", "coverage", "target", "vendor",
})
SOURCE_EXTS = frozenset({".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"})
NON_SECRETS = frozenset({
    "PATH", "HOME", "PORT", "HOST", "NODE_ENV", "CI", "PWD", "USER", "DEBUG", "LOG_LEVEL",
    "GITHUB_TOKEN", "GITHUB_ACTIONS", "GITHUB_SHA", "GITHUB_REF", "GITHUB_REPOSITORY",
    "NEXT_PHASE", "TERM", "SHELL", "LANG", "TZ", "TMPDIR", "TEMP", "TMP",
})
PY_ENV_RE = re.compile(
    r"""os\.environ(?:\.get)?\s*[\[(]\s*['"]([A-Za-z_][A-Za-z0-9_]*)['"]"""
    r"""|os\.getenv\s*\(\s*['"]([A-Za-z_][A-Za-z0-9_]*)['"]""")
JS_ENV_RE = re.compile(r"process\.env\.([A-Za-z_][A-Za-z0-9_]*)|process\.env\[\s*['\"]([A-Za-z_]\w*)['\"]")
WF_SECRET_RE = re.compile(r"secrets\.([A-Za-z_][A-Za-z0-9_]*)")
TEST_FILE_RE = re.compile(r"(^test_.*\.py$|_test\.py$|\.(test|spec)\.[cm]?[jt]sx?$)")
TEST_DIR_NAMES = ("tests", "test", "__tests__")
DEFAULT_NPM_TEST = "no test specified"
KNOWN_NODE_TOOLS = ("eslint", "jest", "mocha", "prettier", "typescript", "vitest")
PY_TOOLS = ("flake8", "mypy", "pytest", "ruff")
PY_FRAMEWORKS = ("fastapi", "flask", "django")

BRANCH_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}")

Stack = Literal["python", "node"]


def _unsupported(reason: str, action: str) -> UnsupportedRepoError:
    return UnsupportedRepoError(reason, hint=action)


def _read(path: Path) -> str:
    """Bounded read; `.env*` files are refused by construction (NFR-2, FR-13)."""
    if path.name.startswith(".env"):
        return ""
    try:
        with path.open("rb") as fh:
            return fh.read(MAX_FILE_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _scan(repo: Path) -> list[str]:
    """Sorted repo-relative posix paths, at most MAX_FILES, pruning vendored/hidden dirs."""
    found: list[str] = []
    for root, dirs, files in os.walk(repo):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        rel_root = Path(root).relative_to(repo)
        for name in sorted(files):
            if name.startswith(".env"):
                continue
            found.append((rel_root / name).as_posix())
            if len(found) >= MAX_FILES:
                return found
    return found


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _req_names(text: str) -> set[str]:
    out: set[str] = set()
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        m = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", line)
        if m and not line.startswith("-"):
            out.add(_norm(m.group(0)))
    return out


def _pyproject(repo: Path) -> dict:
    p = repo / "pyproject.toml"
    if not p.is_file():
        return {}
    try:
        return tomllib.loads(_read(p))
    except tomllib.TOMLDecodeError:
        return {}


def _pyproject_deps(data: dict) -> set[str]:
    specs: list[str] = list(data.get("project", {}).get("dependencies", []))
    for group in data.get("project", {}).get("optional-dependencies", {}).values():
        specs.extend(group)
    for group in data.get("dependency-groups", {}).values():
        specs.extend(s for s in group if isinstance(s, str))
    return _req_names("\n".join(specs))


def _package_json(repo: Path) -> dict:
    try:
        data = json.loads(_read(repo / "package.json"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _requirements_files(files: list[str]) -> list[str]:
    reqs = [f for f in files if "/" not in f and re.fullmatch(r"requirements.*\.txt", f)]
    return sorted(reqs, key=lambda f: (f != "requirements.txt", f))


def resolve_language_version(repo: Path, stack: str) -> tuple[str | None, str | None]:
    """Return (version, source_file). Python: .python-version > pyproject requires-python
    (lower bound) > runtime.txt. Node: .nvmrc > .node-version > package.json engines.node."""
    if stack == "python":
        for name in (".python-version", "runtime.txt"):
            if (repo / name).is_file():
                m = re.search(r"(\d+)\.(\d+)", _read(repo / name))
                if m:
                    return f"{m.group(1)}.{m.group(2)}", name
            if name == ".python-version":
                req = _pyproject(repo).get("project", {}).get("requires-python", "")
                m = re.search(r">=?\s*(\d+)\.(\d+)", str(req))
                if m:
                    return f"{m.group(1)}.{m.group(2)}", "pyproject.toml"
        return None, None
    for name in (".nvmrc", ".node-version"):
        if (repo / name).is_file():
            m = re.search(r"\d+", _read(repo / name))
            if m:
                return m.group(0), name
    engines = _package_json(repo).get("engines", {})
    m = re.search(r"\d+", str(engines.get("node", ""))) if isinstance(engines, dict) else None
    return (m.group(0), "package.json") if m else (None, None)


def detect_commands(repo: Path, stack: str, pm: str) -> dict[str, str | None]:
    """Keys lint/test/typecheck/build; only commands that exist in the repo."""
    if stack == "python":
        names, _ = _python_tools(repo, _scan(repo))
        return _python_commands(names)
    return _node_commands(_package_json(repo))


def _python_tools(repo: Path, files: list[str]) -> tuple[set[str], list[str]]:
    deps: set[str] = set()
    dep_files = _requirements_files(files)
    for f in dep_files:
        deps |= _req_names(_read(repo / f))
    data = _pyproject(repo)
    deps |= _pyproject_deps(data)
    tool = data.get("tool", {})
    for key, name in (("ruff", "ruff"), ("mypy", "mypy"), ("pytest", "pytest")):
        if key in tool:
            deps.add(name)
    configs = {"ruff.toml": "ruff", ".ruff.toml": "ruff", "pytest.ini": "pytest",
               "mypy.ini": "mypy", ".flake8": "flake8"}
    for cfg, name in configs.items():
        if (repo / cfg).is_file():
            deps.add(name)
    return deps, dep_files


def _python_commands(names: set[str]) -> dict[str, str | None]:
    lint = "ruff check ." if "ruff" in names else ("flake8" if "flake8" in names else None)
    return {"lint": lint, "test": "python -m pytest -q" if "pytest" in names else None,
            "typecheck": "mypy ." if "mypy" in names else None, "build": None}


def _node_commands(pkg: dict) -> dict[str, str | None]:
    scripts = pkg.get("scripts", {})
    scripts = scripts if isinstance(scripts, dict) else {}
    test = scripts.get("test")
    has_test = isinstance(test, str) and DEFAULT_NPM_TEST not in test
    return {
        "lint": "npm run lint" if "lint" in scripts else None,
        "test": "npm test" if has_test else None,
        "typecheck": "npm run typecheck" if "typecheck" in scripts else None,
        "build": "npm run build" if "build" in scripts else None,
    }


def find_required_secrets(repo: Path, files: list[str] | None = None) -> list[SecretRef]:
    """Names only (never values), sorted by name; source is the first file (sorted) naming it."""
    files = _scan(repo) if files is None else files
    seen: dict[str, str] = {}
    for rel in files:
        if Path(rel).suffix not in SOURCE_EXTS:
            continue
        rx = PY_ENV_RE if rel.endswith(".py") else JS_ENV_RE
        for m in rx.finditer(_read(repo / rel)):
            name = next(g for g in m.groups() if g)
            if name not in NON_SECRETS and config.SECRET_NAME_RE.match(name):
                seen.setdefault(name, rel)
    for wf in _workflow_files(repo):
        for m in WF_SECRET_RE.finditer(_read(repo / wf)):
            name = m.group(1)
            if name not in NON_SECRETS and config.SECRET_NAME_RE.match(name):
                seen.setdefault(name, wf)
    return [SecretRef(name=n, source=seen[n]) for n in sorted(seen)]


def _workflow_files(repo: Path) -> list[str]:
    wf = repo / ".github" / "workflows"
    if not wf.is_dir():
        return []
    return sorted(f".github/workflows/{p.name}" for p in wf.iterdir()
                  if p.is_file() and p.suffix in (".yml", ".yaml"))


def _test_dirs(files: list[str]) -> list[str]:
    named = {f.split("/")[0] for f in files if "/" in f and f.split("/")[0] in TEST_DIR_NAMES}
    parents = {str(Path(f).parent.as_posix()) for f in files
               if TEST_FILE_RE.search(Path(f).name) and "/" in f}
    top = {p.split("/")[0] for p in parents}
    return sorted(named | (top - named))[:3]


def _detect_stack(repo: Path, files: list[str], override: Stack | None) -> Stack:
    top = {f for f in files if "/" not in f}
    has_node = "package.json" in top
    has_py = bool(_requirements_files(files)) or bool(
        top & {"pyproject.toml", "setup.py", "Pipfile"})
    if override == "node" and has_node:
        return "node"
    if override == "python" and has_py:
        return "python"
    if override and not (has_node if override == "node" else has_py):
        raise _unsupported(f"--stack {override} given but no {override} manifest at repo root.",
                           "Run ShipIt at the project root, or drop --stack.")
    if has_node and has_py:
        raise _unsupported("Both Python and Node manifests found (polyglot repo).",
                           "Re-run with --stack python or --stack node.")
    if has_node:
        return "node"
    if has_py:
        return "python"
    nested = [f for f in files if f.endswith(("package.json", "pyproject.toml"))]
    if nested:
        raise _unsupported(f"No stack at repo root; manifests found in subfolders ({nested[0]}): "
                           "looks like a monorepo.",
                           "Run ShipIt inside one project folder (single package per repo).")
    raise _unsupported("No recognised stack (no package.json, requirements*.txt, pyproject.toml).",
                       "ShipIt supports Python (pip) and Node/Next.js (npm). Add a manifest.")


def _build_python(repo: Path, files: list[str], warnings: list[str]) -> dict:
    top = {f for f in files if "/" not in f}
    data = _pyproject(repo)
    if "poetry.lock" in top or "poetry" in data.get("tool", {}):
        raise _unsupported("Poetry project detected; only pip is supported.",
                           "Export requirements.txt (poetry export) or use a pip-based repo.")
    if "uv.lock" in top or "uv" in data.get("tool", {}):
        raise _unsupported("uv project detected; only pip is supported.",
                           "Provide a requirements.txt (uv export) or use a pip-based repo.")
    names, dep_files = _python_tools(repo, files)
    if not dep_files and not top & {"pyproject.toml", "setup.py"}:
        raise _unsupported("Pipfile project detected; only pip is supported.",
                           "Provide a requirements.txt (pipenv requirements).")
    if dep_files:
        install = "python -m pip install " + " ".join(f"-r {f}" for f in dep_files)
    else:
        dep_files = [f for f in ("pyproject.toml", "setup.py") if f in top]
        install = "python -m pip install ."
        warnings.append("no requirements*.txt: installing the project itself")
    framework = next((f for f in PY_FRAMEWORKS if f in names), "none")
    tools = sorted({t for t in PY_TOOLS if t in names}
                   | ({framework} if framework != "none" else set()))
    version, source = resolve_language_version(repo, "python")
    return {
        "framework": framework, "language": Language(name="python", version=version,
                                                      version_source=source),
        "package_manager": "pip", "lockfile": None, "dependency_files": dep_files,
        "install_cmd": install, "commands": _python_commands(names), "tools_detected": tools,
    }


def _build_node(repo: Path, files: list[str], warnings: list[str]) -> dict:
    top = {f for f in files if "/" not in f}
    pkg = _package_json(repo)
    nested = [f for f in files if f.endswith("/package.json")]
    if pkg.get("workspaces") or nested:
        raise _unsupported("Multiple package.json / workspaces found (monorepo).",
                           "Run ShipIt inside a single package, one package.json per repo.")
    pm_field = str(pkg.get("packageManager", ""))
    for pm, lock in (("pnpm", "pnpm-lock.yaml"), ("yarn", "yarn.lock")):
        if lock in top or pm_field.startswith(pm + "@"):
            raise _unsupported(f"{pm} project detected; only npm is supported.",
                               f"Use npm (generate package-lock.json) or wait for {pm} support.")
    lock = "package-lock.json" if "package-lock.json" in top else None
    if lock:
        install = "npm ci"
    else:
        install = "npm install"
        warnings.append("no package-lock.json: using npm install")
    deps: set[str] = set()
    for key in ("dependencies", "devDependencies"):
        section = pkg.get(key, {})
        deps |= {_norm(k) for k in section} if isinstance(section, dict) else set()
    framework = ("nextjs" if "next" in deps else "react" if "react" in deps
                 else "express" if "express" in deps else "none")
    tools = {t for t in KNOWN_NODE_TOOLS if t in deps}
    if "next" in deps:
        tools.add("next")
    if framework == "react":
        tools.add("react")
    if framework == "express":
        tools.add("express")
    version, source = resolve_language_version(repo, "node")
    return {
        "framework": framework, "language": Language(name="node", version=version,
                                                     version_source=source),
        "package_manager": "npm", "lockfile": lock,
        "dependency_files": ["package.json"] + ([lock] if lock else []),
        "install_cmd": install, "commands": _node_commands(pkg), "tools_detected": sorted(tools),
    }


def detect(repo: Path, *, stack_override: Stack | None = None,
           default_branch: str | None = None) -> Profile:
    """Build a Profile from manifests, lockfiles, version files, tests, Dockerfile, workflows and
    secret references. `default_branch` (caller-supplied, never probed from git) is written to the
    profile; None keeps "main". Raises UnsupportedRepoError for monorepo/polyglot (no override),
    pnpm/yarn/poetry/uv/pipenv, or no recognised stack (FR-3)."""
    repo = Path(repo).resolve()
    if not repo.is_dir():
        raise _unsupported(f"{repo} is not a directory.", "Pass --repo <path to a project folder>.")
    if default_branch is not None and not BRANCH_RE.fullmatch(default_branch):
        raise _unsupported(f"Invalid base branch name {default_branch!r}.",
                           "Pass a plain branch name such as main, master or develop.")
    files = _scan(repo)
    stack = _detect_stack(repo, files, stack_override)
    warnings: list[str] = []
    parts = _build_python(repo, files, warnings) if stack == "python" \
        else _build_node(repo, files, warnings)
    test_dirs = _test_dirs(files)
    if not test_dirs:
        warnings.append("no tests found")
    secrets = find_required_secrets(repo, files)
    profile = Profile(
        repo_name=repo.name, stack=stack, test_dirs=test_dirs,
        has_dockerfile=(repo / "Dockerfile").is_file(),
        existing_workflows=_workflow_files(repo),
        required_secrets=secrets[:MAX_SECRETS], warnings=warnings,
        commands=Commands(**parts.pop("commands")), **parts,
        **({"default_branch": default_branch} if default_branch else {}),
    )
    return _fit_budget(profile, len(secrets))


def _fit_budget(profile: Profile, total_secrets: int) -> Profile:
    """Keep the compact profile within PROFILE_MAX_BYTES (FR-2) by trimming the long lists."""
    note = f"truncated: {total_secrets} secrets found"
    for field in ("required_secrets", "existing_workflows", "warnings"):
        while not profile.size_ok() and getattr(profile, field):
            items = getattr(profile, field)
            profile = profile.model_copy(update={field: items[:-1]})
            if field == "required_secrets" and note not in profile.warnings:
                profile = profile.model_copy(update={"warnings": [*profile.warnings, note]})
    return profile


def write_profile(profile: Profile, repo: Path) -> Path:
    """Write only `<repo>/.shipit/project-profile.json`."""
    out = Path(repo) / config.SHIPIT_DIR / "project-profile.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(profile.to_json() + "\n", encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    override = None
    if "--stack" in args:
        i = args.index("--stack")
        override = args[i + 1] if i + 1 < len(args) else None
        del args[i:i + 2]
    base = None
    if "--base" in args:
        i = args.index("--base")
        base = args[i + 1] if i + 1 < len(args) else ""
        del args[i:i + 2]
    try:
        profile = detect(Path(args[0] if args else "."), stack_override=override,  # type: ignore[arg-type]
                         default_branch=base)
    except UnsupportedRepoError as exc:
        print(f"Unsupported repo: {exc}\nNext: {exc.hint}", file=sys.stderr)
        return exc.exit_code
    print(profile.to_json())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
