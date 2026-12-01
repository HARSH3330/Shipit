"""Constants: limits, allow-lists, paths. Single place to change behaviour knobs (SPEC NFR-4)."""
from __future__ import annotations

import re

SHIPIT_DIR = ".shipit"
LOG_FILE = "logs/shipit.log"
BRANCH_PREFIX = "shipit/add-ci-"
BRANCH_NAMESPACE = "shipit/"

MAX_HEAL = 3
PLANNER_RETRIES = 1
RUN_DISCOVERY_TIMEOUT_S = 120
RUN_WATCH_TIMEOUT_S = 15 * 60
COPILOT_TIMEOUT_S = 180
PROFILE_MAX_BYTES = 1500

PLAN_MODEL = "claude-haiku-5.5"
FIX_MODEL_FIRST = "claude-haiku-5.5"
FIX_MODEL_RETRY = "claude-sonnet-5.5"

# Files the fixer may edit (SPEC FR-17).
FIX_ALLOWLIST = (
    ".github/workflows/*.yml", ".github/workflows/*.yaml",
    "requirements*.txt", "constraints*.txt", "pyproject.toml", "setup.cfg", "tox.ini",
    "pytest.ini", "ruff.toml", ".ruff.toml", ".flake8", "mypy.ini", ".python-version",
    "package.json", ".eslintrc", ".eslintrc.json", ".eslintrc.cjs", "eslint.config.js",
    "eslint.config.mjs", "tsconfig.json", "jest.config.js", "jest.config.cjs",
    "jest.config.mjs", "next.config.js", "next.config.mjs", ".nvmrc", ".node-version",
)
FIX_DENYLIST = ("package-lock.json", ".env*", "*.lock")
FIX_MAX_FILES = 3
FIX_MAX_CHANGED_LINES = 200

COMMAND_RE = re.compile(r"^[A-Za-z0-9_./:= @+-]+( [A-Za-z0-9_./:= @+-]+)*$")
SECRET_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
