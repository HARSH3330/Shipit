"""Secret masking, JSON-lines logging and artifact helpers (SPEC FR-14, NFR-2).

Everything ShipIt writes to ``.shipit/`` or prints goes through :func:`mask`.
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from shipit import config

REDACTED = "***"

_SECRET_RE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    r"|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"
    r"|(?i:authorization)\s*[=:]\s*(?i:basic|bearer)\s+[A-Za-z0-9._~+/=-]+"
    r"|(?i:\b(?:basic|bearer))\s+(?=[A-Za-z0-9._~+/=-]*\d)[A-Za-z0-9._~+/=-]{8,}"
    r"|(?i:(?<![\w.-])(?!secrets\b|id-token\b)[\w.-]*(?:token|secret|password|passwd|api[_-]?key|authorization)[\w.-]*)"
    r"\s*[=:]\s*\S+",
    re.DOTALL,
)
_URL_CRED_RE = re.compile(r"(?i)\b(https?://)[^\s/:@]+:[^\s/@]+@")
_JSON_SECRET_RE = re.compile(
    r'(?i)("[\w.-]*(?:password|passwd|token|secret)[\w.-]*"\s*:\s*)"(?:[^"\\]|\\.)*"')
_extra_secrets: set[str] = set()


def register_secret(value: str) -> None:
    """Also mask this exact value (e.g. one taken from the environment). Short values are ignored."""
    if value and len(value) >= 6:
        _extra_secrets.add(value)


def clear_registered_secrets() -> None:
    _extra_secrets.clear()


def mask(text: str) -> str:
    for value in sorted(_extra_secrets, key=len, reverse=True):
        text = text.replace(value, REDACTED)
    text = _URL_CRED_RE.sub(lambda m: m.group(1) + REDACTED + "@", text)
    text = _JSON_SECRET_RE.sub(lambda m: m.group(1) + f'"{REDACTED}"', text)
    return _SECRET_RE.sub(REDACTED, text)


def mask_obj(obj: Any) -> Any:
    """Recursively mask every string inside JSON-like data."""
    if isinstance(obj, str):
        return mask(obj)
    if isinstance(obj, Mapping):
        return {k: mask_obj(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [mask_obj(v) for v in obj]
    return obj


def log_event(repo: Path, step: str, **fields: Any) -> None:
    """Append one masked JSON line to ``.shipit/logs/shipit.log`` (FR-14)."""
    path = repo / config.SHIPIT_DIR / config.LOG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), "step": step, **fields}
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(mask_obj(entry), ensure_ascii=False) + "\n")


def write_artifact(repo: Path, name: str, content: str) -> Path:
    """Write a masked text artifact under ``.shipit/`` and make sure git ignores the folder."""
    path = repo / config.SHIPIT_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(mask(content), encoding="utf-8")
    exclude_shipit_dir(repo)
    return path


def exclude_shipit_dir(repo: Path) -> bool:
    """Add ``.shipit/`` to ``.git/info/exclude`` once (FR-14). False when not a git work tree."""
    git_dir = repo / ".git"
    if not git_dir.is_dir():
        return False
    exclude = git_dir / "info" / "exclude"
    pattern = f"{config.SHIPIT_DIR}/"
    existing = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    if pattern in (ln.strip() for ln in existing.splitlines()):
        return True
    exclude.parent.mkdir(parents=True, exist_ok=True)
    prefix = "" if not existing or existing.endswith("\n") else "\n"
    exclude.write_text(existing + prefix + pattern + "\n", encoding="utf-8")
    return True

