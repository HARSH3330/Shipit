"""rules_fixer tests (SPEC FR-22)."""
from __future__ import annotations

from shipit.models import Profile
from shipit.rules_fixer import rules_fix
from test_generator import PY_PROFILE

PROFILE = Profile(**PY_PROFILE)
LOG = "ModuleNotFoundError: No module named 'yaml'"


def test_rules_fixer_modulenotfound(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi==0.115.0\n", encoding="utf-8")
    fix = rules_fix(LOG, tmp_path, PROFILE)
    assert fix.diagnosis.fixable and fix.diagnosis.category == "missing-dependency"
    assert fix.files == {"requirements.txt": "fastapi==0.115.0\nPyYAML\n"}


def test_rules_fixer_already_listed_is_unfixable(tmp_path):
    (tmp_path / "requirements.txt").write_text("pyyaml>=6\n", encoding="utf-8")
    assert not rules_fix(LOG, tmp_path, PROFILE).diagnosis.fixable


def test_rules_fixer_unknown_failure(tmp_path):
    fix = rules_fix("AssertionError: 1 != 2", tmp_path, PROFILE)
    assert not fix.diagnosis.fixable and fix.files == {}


def test_rules_fixer_local_module_is_not_installed_from_pypi(tmp_path):
    (tmp_path / "mylib").mkdir()
    fix = rules_fix("ModuleNotFoundError: No module named 'mylib.core'", tmp_path, PROFILE)
    assert not fix.diagnosis.fixable and fix.files == {}


def test_rules_fixer_pytest_missing_goes_to_dev_file(tmp_path):
    (tmp_path / "requirements-dev.txt").write_text("ruff\n", encoding="utf-8")
    fix = rules_fix("/bin/bash: pytest: command not found", tmp_path, PROFILE)
    assert list(fix.files) == ["requirements-dev.txt"]
