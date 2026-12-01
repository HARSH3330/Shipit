"""Safety guards: push guard (NFR-1), patch guards (FR-17), app-code decision (FR-18),
secret redaction (NFR-2). Pure functions; no subprocess."""
from __future__ import annotations

import difflib
import fnmatch
import json
import re
import tomllib
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import yaml

from shipit import config
from shipit.errors import GuardError
from shipit.masking import mask

FORBIDDEN_BRANCHES = frozenset({"main", "master"})

NEEDS_HUMAN = "NEEDS_HUMAN"
APPLY = "APPLY"

# Always denied, even if a pattern in the allow-list would match (FR-17).
_DENY_NAMES = ("package-lock.json", "poetry.lock", "uv.lock", "pnpm-lock.yaml", "yarn.lock")
_APP_DIRS = ("tests", "test", "src", "app", "lib", "pages", "components")
_PACKAGE_JSON_KEYS = ("dependencies", "devDependencies", "scripts", "engines")
_MIN_SIZE_RATIO = 0.5
_BRANCH_RE = re.compile(r"^shipit/[A-Za-z0-9._/-]+$")


# --- NFR-1: push guard ------------------------------------------------------------------

def assert_safe_push(branch: str, default_branch: str) -> None:
    """NFR-1: GuardError unless branch is a non-empty `shipit/` branch that is neither
    main/master nor the repo default branch."""
    name = (branch or "").strip()
    if not name or name != branch:
        raise GuardError("refusing to push: empty or malformed branch name",
                         hint="ShipIt only pushes shipit/* branches")
    if name in FORBIDDEN_BRANCHES or name == (default_branch or "").strip() or \
            name.removeprefix("refs/heads/") in FORBIDDEN_BRANCHES | {default_branch}:
        raise GuardError(f"refusing to push to protected branch {name!r}",
                         hint="ShipIt never pushes to the default branch; use a PR")
    if not name.startswith(config.BRANCH_NAMESPACE) or not _BRANCH_RE.fullmatch(name) \
            or ".." in name or name.endswith(("/", ".lock")):
        raise GuardError(f"refusing to push non-shipit branch {name!r}",
                         hint=f"branch must start with {config.BRANCH_NAMESPACE!r}")


def push_refspec(branch: str, default_branch: str) -> str:
    """NFR-1: the explicit `HEAD:refs/heads/<branch>` refspec, only after assert_safe_push."""
    assert_safe_push(branch, default_branch)
    return f"HEAD:refs/heads/{branch}"


# --- FR-17: path allow-list -------------------------------------------------------------

def normalise_path(rel_path: str) -> str | None:
    """Posix relative path, or None if absolute, backslashed, empty or containing '..'."""
    if not rel_path or "\\" in rel_path or rel_path.startswith("/") or re.match(r"^[A-Za-z]:", rel_path):
        return None
    parts = PurePosixPath(rel_path).parts
    if not parts or ".." in parts:
        return None
    return "/".join(p for p in parts if p != ".")


def is_path_allowed(rel_path: str, allow: Sequence[str] = config.FIX_ALLOWLIST) -> bool:
    """FR-17: allow-listed CI-config path only; lockfiles, .env* and app source dirs always denied."""
    path = normalise_path(rel_path)
    if path is None:
        return False
    base = path.rsplit("/", 1)[-1]
    if base in _DENY_NAMES or any(fnmatch.fnmatchcase(base, p) for p in config.FIX_DENYLIST):
        return False
    if path.split("/")[0] in _APP_DIRS:
        return False
    # fnmatch lets `*` cross `/`; require the same depth so nested paths never match
    return any(fnmatch.fnmatchcase(path, pat) and path.count("/") == pat.count("/") for pat in allow)


# --- FR-17: patch checks ----------------------------------------------------------------

@dataclass
class PatchVerdict:
    allowed: dict[str, str] = field(default_factory=dict)
    rejected: list[tuple[str, str]] = field(default_factory=list)
    touches_app_code: bool = False

    @property
    def ok(self) -> bool:
        return not self.rejected


def _is_workflow(path: str) -> bool:
    return path.startswith(".github/workflows/") and path.endswith((".yml", ".yaml"))


def _parse_error(path: str, text: str) -> str | None:
    base = path.rsplit("/", 1)[-1]
    try:
        if _is_workflow(path):
            yaml.safe_load(text)
        elif base in ("package.json", "tsconfig.json", ".eslintrc.json"):
            json.loads(text)
        elif base.endswith(".toml") or base == "pyproject.toml":
            tomllib.loads(text)
    except (yaml.YAMLError, ValueError) as exc:
        return f"does not parse: {str(exc).splitlines()[0][:120]}"
    return None


def _has_symlink(repo: Path, rel: str) -> bool:
    cur = repo
    for part in rel.split("/"):
        cur = cur / part
        if cur.is_symlink():
            return True
    return False


def _changed_lines(old: str, new: str) -> int:
    diff = difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0)
    return sum(1 for ln in diff if ln[:1] in "+-" and not ln.startswith(("+++", "---")))


def _secret_names(text: str) -> set[str]:
    return set(re.findall(r"secrets\.([A-Za-z_][A-Za-z0-9_]*)", text)) - {"GITHUB_TOKEN"}


_RISKY = (
    ("continue-on-error", re.compile(r"continue-on-error", re.IGNORECASE)),
    ("'|| true'", re.compile(r"\|\|\s*true\b")),
    ("pull_request_target", re.compile(r"pull_request_target")),
    ("curl/wget", re.compile(r"\b(curl|wget)\b")),
    ("sudo", re.compile(r"\bsudo\b")),
    ("write-all/read-all permissions", re.compile(r"^\s*(write|read)-all\s*$")),
    ("toJSON(secrets)", re.compile(r"toJSON\(\s*secrets\s*\)", re.IGNORECASE)),
)


def _walk(node: object, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], str, bool]]:
    """Yield (location, text, is_key) for every key and scalar; list indices are dropped from
    the location so moving a risky construct between jobs/steps still counts as new."""
    if isinstance(node, dict):
        for key, value in node.items():
            k = str(key)
            yield path, k, True
            yield from _walk(value, (*path, k))
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item, path)
    elif node is not None:
        yield path, str(node), False


def _risks(text: str) -> Counter:
    """Counter of (location, label) for risky constructs in a workflow document."""
    found: Counter = Counter()
    for path, value, is_key in _walk(yaml.safe_load(text)):
        for label, pat in _RISKY:
            if pat.search(value):
                found[(path, label)] += 1
        if not is_key and path and path[-1] == "secrets" and value.strip() == "inherit":
            found[(path, "secrets: inherit")] += 1
        if not is_key and "permissions" in path and value.strip().lower() == "write":
            found[(path, "wider permissions")] += 1
    return found


def _workflow_violation(old: str, new: str) -> str | None:
    """FR-17: reject newly introduced risky constructs in a workflow edit. Compares parsed
    YAML by location, so removing one construct and adding another elsewhere still fails."""
    try:
        before = _risks(old) if old.strip() else Counter()
        after = _risks(new)
    except yaml.YAMLError:
        return None  # reported by the parse check
    added = after - before
    if added:
        return f"introduces {min({label for _, label in added})}"
    names = _secret_names(new) - _secret_names(old)
    if names:
        return f"introduces new secrets: {', '.join(sorted(names))}"
    return None

def _package_json_violation(old: str, new: str) -> str | None:
    try:
        before = json.loads(old) if old.strip() else {}
        after = json.loads(new)
    except ValueError:
        return None  # reported by the parse check
    if not isinstance(before, dict) or not isinstance(after, dict):
        return "package.json must be an object"
    for key in set(before) | set(after):
        if key not in _PACKAGE_JSON_KEYS and before.get(key) != after.get(key):
            return f"package.json key {key!r} may not change"
    return None


def check_patch(repo: Path, files: Mapping[str, str]) -> PatchVerdict:
    """FR-17: validate a proposed set of complete replacement files. Any violation means
    nothing is applied (`allowed` is empty). `touches_app_code` is set when any path falls
    outside the allow-list (FR-18)."""
    verdict = PatchVerdict()
    rejected: list[tuple[str, str]] = []
    if not files:
        rejected.append(("*", "no files proposed"))
    if len(files) > config.FIX_MAX_FILES:
        rejected.append(("*", f"{len(files)} files exceeds the limit of {config.FIX_MAX_FILES}"))
    total = 0
    for raw, new in files.items():
        path = normalise_path(raw)
        if path is None or not is_path_allowed(path):
            verdict.touches_app_code = True
            rejected.append((raw, "path is outside the CI allow-list"))
            continue
        target = Path(repo) / path
        if _has_symlink(Path(repo), path):
            rejected.append((raw, "path is or passes through a symlink"))
            continue
        old = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
        if not new.strip():
            rejected.append((raw, "new content is empty"))
            continue
        if old and len(new.encode()) < _MIN_SIZE_RATIO * len(old.encode()):
            rejected.append((raw, "new content is under 50% of the old size"))
            continue
        problem = _parse_error(path, new)
        if not problem and _is_workflow(path):
            problem = _workflow_violation(old, new)
        if not problem and path.endswith("package.json"):
            problem = _package_json_violation(old, new)
        if problem:
            rejected.append((raw, problem))
            continue
        total += _changed_lines(old, new)
        verdict.allowed[path] = new
    if total > config.FIX_MAX_CHANGED_LINES:
        rejected.append(("*", (f"{total} changed lines exceeds the limit of "
                              f"{config.FIX_MAX_CHANGED_LINES}")))
    verdict.rejected = rejected
    if rejected:
        verdict.allowed = {}
    return verdict


def decide_fix(verdict: PatchVerdict, touches_app_code: bool = False) -> str:
    """FR-18: NEEDS_HUMAN when the fixer flagged app code or the guard saw a path outside the
    allow-list; any other rejection also stops the loop. Returns APPLY or NEEDS_HUMAN."""
    if touches_app_code or verdict.touches_app_code or verdict.rejected:
        return NEEDS_HUMAN
    return APPLY


# --- NFR-2: redaction -------------------------------------------------------------------

def redact(text: str, extra_secret_names: Sequence[str] = ()) -> str:
    """NFR-2: delegates to masking.mask (the single pattern set) and also masks the values
    assigned to `extra_secret_names` (NAMES of extra secret variables)."""
    text = mask(text)
    for name in extra_secret_names:
        text = re.sub(rf"(?i)\b{re.escape(name)}\s*[=:]\s*\S+", "***", text)
    return text

