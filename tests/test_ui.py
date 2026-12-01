"""UI tests (SPEC NFR-9, FR-21)."""
import io

import pytest

from shipit.errors import PreflightError
from shipit.ui import UI, summary_line


class _Stream(io.StringIO):
    def __init__(self, encoding="utf-8"):
        super().__init__()
        self._enc = encoding

    @property
    def encoding(self):
        return self._enc


def test_summary_line():
    """FR-21: time to green/failure, auto-fixes, PR number, main untouched."""
    assert summary_line(372, 1, 1, True) == (
        "time to green 6 m 12 s · auto-fixes 1 · PR #1 · main untouched")
    bad = summary_line(30, 3, 7, False)
    assert bad.startswith("time of failure 30 s") and "PR #7" in bad and "main untouched" in bad
    s = _Stream("cp1252")
    UI(s).final_summary(5, 0, 2, True)
    assert "main untouched" in s.getvalue()


def test_nfr9_error_has_cause_and_next_action():
    """NFR-9: [n/7] headers, glyphs, cause + next action, no traceback unless --verbose, plain text."""
    s = _Stream()
    ui = UI(s)
    with ui.step(1, 7, "Detect") as st:
        st.ok("python 3.11")
        st.warn("no tests")
    code = ui.error(PreflightError("gh is not logged in", hint="run: gh auth login"))
    out = s.getvalue()
    assert "[1/7] Detect" in out and "✔ python" in out and "⚠ no tests" in out
    assert "✖ gh is not logged in" in out and "next: run: gh auth login" in out
    assert code == 2 and "Traceback" not in out and "\x1b[" not in out

    s2 = _Stream()
    try:
        raise ValueError("boom")
    except ValueError as exc:
        assert UI(s2).error(exc) == 1
        assert "next:" in s2.getvalue() and "Traceback" not in s2.getvalue()
        s3 = _Stream()
        UI(s3, verbose=True).error(exc)
        assert "Traceback" in s3.getvalue()


def test_step_failure_and_ascii_fallback():
    s = _Stream("cp437")
    ui = UI(s)
    with pytest.raises(RuntimeError), ui.step(2, 7, "Plan"):
        raise RuntimeError("bad")
    out = s.getvalue()
    assert "[x] bad" in out
    out.encode("cp437")
    assert UI(s, assume_yes=True).confirm("go?", default=False) is True


def test_fr7_confirm_without_tty_requires_yes():
    """FR-7: no TTY and no --yes must not auto-approve (default True or False)."""
    for default in (True, False):
        with pytest.raises(PreflightError) as ei:
            UI(_Stream()).confirm("push?", default=default)
        assert ei.value.exit_code == 2 and "--yes" in ei.value.hint
    assert UI(_Stream(), assume_yes=True).confirm("push?", default=False) is True
    assert UI(_Stream(), assume_yes=True).confirm("push?", default=True) is True
