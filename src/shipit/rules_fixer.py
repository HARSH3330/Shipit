"""Offline rules-based fixer for the known failure classes (SPEC FR-22, FR-5).

Handles `ModuleNotFoundError: No module named 'x'` (adds the PyPI package to the dependency
file the install command reads) and `pytest: command not found`. Anything else is not fixable.
"""
from __future__ import annotations

import re
from pathlib import Path

from shipit.models import Diagnosis, FixProposal, Profile

IMPORT_TO_PYPI = {
    "yaml": "PyYAML", "PIL": "Pillow", "cv2": "opencv-python", "sklearn": "scikit-learn",
    "bs4": "beautifulsoup4", "dotenv": "python-dotenv", "jwt": "PyJWT",
    "dateutil": "python-dateutil", "attr": "attrs", "serial": "pyserial",
}
_MODULE_RE = re.compile(r"No module named ['\"]([A-Za-z0-9_.]+)['\"]")
_PYTEST_MISSING_RE = re.compile(r"pytest: (command )?not found|'pytest' is not recognized")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def _requirement_name(line: str) -> str:
    return _norm(re.split(r"[<>=!~\[;\s#]", line.strip(), maxsplit=1)[0])


def _dependency_file(repo: Path, profile: Profile, prefer_dev: bool = False) -> str:
    if prefer_dev and (repo / "requirements-dev.txt").is_file():
        return "requirements-dev.txt"
    for name in profile.dependency_files:
        if re.fullmatch(r"requirements[^/]*\.txt", name) and "dev" not in name:
            return name
    return "requirements.txt"


def _unfixable(summary: str) -> FixProposal:
    return FixProposal(diagnosis=Diagnosis(category="unknown", summary=summary,
                                           root_cause=summary, fixable=False))


def rules_fix(log: str, repo: Path, profile: Profile) -> FixProposal:
    """FR-22: returns a one-file proposal, or `fixable=False` when no rule matches."""
    repo = Path(repo)
    if profile.stack != "python":
        return _unfixable("no offline rule for this failure on a Node project")

    package: str | None = None
    prefer_dev = False
    m = _MODULE_RE.search(log)
    if m:
        top = m.group(1).split(".")[0]
        package = IMPORT_TO_PYPI.get(top, top)
        prefer_dev = top in {"pytest", "ruff"}
    elif _PYTEST_MISSING_RE.search(log):
        package, prefer_dev = "pytest", True
    if not package:
        return _unfixable("no offline rule matched this failure")
    top_name = (m.group(1).split(".")[0] if m else package)
    local = (repo / top_name, repo / f"{top_name}.py", repo / "src" / top_name,
             repo / "src" / f"{top_name}.py")
    if top_name in {"src", "app", "tests"} or any(p.exists() for p in local):
        return _unfixable(f"{top_name!r} is a local module, not a PyPI package")

    target = _dependency_file(repo, profile, prefer_dev)
    path = repo / target
    old = path.read_text(encoding="utf-8") if path.is_file() else ""
    if any(_requirement_name(ln) == _norm(package) for ln in old.splitlines()
           if ln.strip() and not ln.lstrip().startswith("#")):
        return _unfixable(f"{package} is already listed in {target}; failure has another cause")
    new = old + ("" if not old or old.endswith("\n") else "\n") + f"{package}\n"
    diag = Diagnosis(
        category="missing-dependency",
        summary=f"CI failed because {package} is not installed.",
        root_cause=f"The code imports {package}, but it is not listed in {target}.",
        fixable=True, confidence="high",
        commit_subject=f"fix(ci): add missing {package} dependency"[:72])
    return FixProposal(diagnosis=diag, files={target: new})
