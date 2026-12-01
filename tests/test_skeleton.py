import pytest

from shipit.cli import main
from shipit.errors import CiStillRedError, UnsupportedRepoError
from shipit.models import Commands, Language, Profile, SecretRef, Spec, semantic_errors
from shipit.runner import FakeRunner, mask


def _profile() -> Profile:
    return Profile(
        repo_name="demo", stack="python", language=Language(name="python", version="3.11"),
        package_manager="pip", install_cmd="python -m pip install -r requirements.txt",
        commands=Commands(lint="ruff check .", test="pytest -q"),
        required_secrets=[SecretRef(name="API_KEY", source="app.py")],
    )


def _spec(**over) -> Spec:
    data = {
        "triggers": {"push_branches": ["main"], "pull_request_branches": ["main"]},
        "runtime": {"stack": "python", "language_versions": ["3.11"], "package_manager": "pip",
                    "cache": "pip", "install_cmd": "python -m pip install -r requirements.txt"},
        "stages": [
            {"id": "lint", "name": "Lint", "kind": "lint", "commands": ["ruff check ."]},
            {"id": "test", "name": "Test", "kind": "test", "needs": ["lint"],
             "commands": ["pytest -q"]},
        ],
    }
    data.update(over)
    return Spec.model_validate(data)


def test_valid_spec_has_no_errors():
    assert semantic_errors(_spec(), _profile()) == []


def test_profile_size_budget():
    assert _profile().size_ok()


def test_cycle_detected():
    spec = _spec()
    spec.stages[0].needs = ["test"]
    assert any("cycle" in e for e in semantic_errors(spec, _profile()))


def test_unknown_need_and_unlisted_command_rejected():
    spec = _spec()
    spec.stages[1].needs = ["nope"]
    spec.stages[1].commands = ["pytest -q"]
    spec.stages[0].commands = ["rm -rf x"]
    errs = semantic_errors(spec, _profile())
    assert any("unknown stage" in e for e in errs)
    spec.stages[1].needs = ["lint"]
    assert any("not an allowed command" in e for e in semantic_errors(spec, _profile()))


def test_shell_metacharacters_rejected():
    spec = _spec()
    spec.stages[1].commands = ["pytest -q && rm -rf /"]
    assert any("not an allowed command" in e for e in semantic_errors(spec, _profile()))


def test_exit_codes():
    assert UnsupportedRepoError("x").exit_code == 4
    assert CiStillRedError("x").exit_code == 3


def test_fake_runner_longest_prefix_and_record():
    r = FakeRunner({("git",): (1, "", "a"), ("git", "status"): (0, "clean", "")})
    assert r.run(["git", "status", "-s"]).stdout == "clean"
    assert r.run(["git", "log"]).returncode == 1
    assert r.calls[0] == ["git", "status", "-s"]


def test_mask_hides_tokens():
    assert "ghp_" not in mask("auth ghp_" + "a" * 30)
    assert mask("token=abc123") == "***"


def test_cli_version_and_stub_exit(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--version"])
    assert e.value.code == 0
    assert main(["detect", "--repo", "."]) == 0
