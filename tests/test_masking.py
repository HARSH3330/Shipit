"""Masking, log and artifact tests (SPEC FR-14, NFR-2)."""
import json
import sys

from shipit import masking
from shipit.runner import Runner
from shipit.runner import mask as runner_mask

PLANTED = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"


def test_nfr2_runner_mask_delegates_and_keeps_prose():
    """NFR-2/NFR-9: runner.mask uses the shared patterns; guard messages are not over-redacted."""
    assert "abcdefgh12345" not in runner_mask("Authorization: Bearer abcdefgh12345")
    assert "pw" not in runner_mask("https://user:pw@host/x")
    assert masking.mask("introduces new secrets: FOO, BAR") == "introduces new secrets: FOO, BAR"
    assert masking.mask("basic configuration missing") == "basic configuration missing"


def test_nfr2_redaction_planted_token(tmp_path, capsys):
    """NFR-2: a planted token shows *** in the log, artifacts, runner log and UI output."""
    from shipit.ui import UI

    masking.log_event(tmp_path, "plan", note=f"auth {PLANTED}", argv=["gh", f"token={PLANTED}"])
    masking.write_artifact(tmp_path, "prompts/plan.txt", f"use {PLANTED} please")
    Runner(log_dir=tmp_path / ".shipit").run([sys.executable, "-c", "pass", PLANTED])
    UI().info(f"leaked {PLANTED}")
    out = capsys.readouterr().out
    assert PLANTED not in out and "***" in out
    for f in (tmp_path / ".shipit").rglob("*"):
        if f.is_file():
            body = f.read_text(encoding="utf-8")
            assert PLANTED not in body
            assert "***" in body


def test_registered_secret_is_masked():
    masking.register_secret("hunter2-value")
    try:
        assert masking.mask("pw hunter2-value ok") == "pw *** ok"
    finally:
        masking.clear_registered_secrets()


def test_artifacts_and_log_masked(tmp_path):
    """FR-14: JSON-lines log, masked, with .shipit/ excluded from git."""
    (tmp_path / ".git" / "info").mkdir(parents=True)
    masking.log_event(tmp_path, "ship", argv=["git", "push", f"password={PLANTED}"], returncode=0)
    masking.log_event(tmp_path, "ship", returncode=1)
    p = masking.write_artifact(tmp_path, "pr-body.md", f"token: {PLANTED}")
    log = (tmp_path / ".shipit" / "logs" / "shipit.log").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in log]
    assert len(rows) == 2 and {"ts", "step"} <= rows[0].keys()
    assert PLANTED not in "".join(log) and "***" in log[0]
    assert PLANTED not in p.read_text(encoding="utf-8")
    exclude = (tmp_path / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    masking.write_artifact(tmp_path, "x.txt", "again")
    assert exclude.count(".shipit/") == 1
    assert (tmp_path / ".git" / "info" / "exclude").read_text(encoding="utf-8") == exclude
