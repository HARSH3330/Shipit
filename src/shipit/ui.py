"""Terminal UI (SPEC NFR-9, FR-21; DESIGN 3.15, 10).

Step headers ``[n/7]``, status glyphs, errors with cause + next action, no stack trace without
``--verbose``, plain text without a TTY, and ASCII fallback when the console encoding cannot
show the glyphs. All output is masked (NFR-2).
"""
from __future__ import annotations

import sys
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TextIO

from rich.console import Console

from shipit.errors import PreflightError, ShipItError
from shipit.masking import mask

UNICODE_GLYPHS = {"ok": "✔", "fail": "✖", "warn": "⚠", "heal": "↻", "arrow": "→", "dot": "·"}
ASCII_GLYPHS = {"ok": "[ok]", "fail": "[x]", "warn": "[!]", "heal": "[~]", "arrow": "->", "dot": "|"}
STYLES = {"ok": "green", "fail": "red", "warn": "yellow", "heal": "magenta"}
DEFAULT_NEXT_ACTION = "rerun with --verbose and check .shipit/logs/shipit.log"


def format_duration(seconds: float) -> str:
    s = round(seconds)
    if s < 60:
        return f"{seconds:.1f} s" if seconds < 10 else f"{s} s"
    return f"{s // 60} m {s % 60:02d} s"


def summary_line(elapsed_s: float, auto_fixes: int, pr_number: int | None, green: bool,
                 sep: str = "·", live_url: str | None = None) -> str:
    """FR-21: time to green (or of failure), auto-fix count, PR number, main untouched.
    FR-30: after an auto-merge, the LIVE url replaces "main untouched"."""
    label = "time to green" if green else "time of failure"
    pr = f"PR #{pr_number}" if pr_number is not None else "no PR"
    tail = f"LIVE {live_url}" if live_url else "main untouched"
    parts = [f"{label} {format_duration(elapsed_s)}", f"auto-fixes {auto_fixes}", pr, tail]
    return f" {sep} ".join(parts)


def _can_encode(stream: TextIO) -> bool:
    enc = getattr(stream, "encoding", None) or "ascii"
    try:
        "✔✖⚠↻→·".encode(enc)
    except (UnicodeEncodeError, LookupError):
        return False
    return True


class StepHandle:
    def __init__(self, ui: UI) -> None:
        self._ui = ui

    def ok(self, msg: str) -> None:
        self._ui.line("ok", msg)

    def warn(self, msg: str) -> None:
        self._ui.line("warn", msg)

    def fail(self, msg: str) -> None:
        self._ui.line("fail", msg)


class UI:
    def __init__(self, stream: TextIO | None = None, *, no_color: bool = False,
                 verbose: bool = False, assume_yes: bool = False) -> None:
        self.stream = stream or sys.stdout
        self.verbose = verbose
        self.assume_yes = assume_yes
        self.tty = bool(getattr(self.stream, "isatty", lambda: False)())
        self.fancy = self.tty and not no_color
        self.glyphs = UNICODE_GLYPHS if _can_encode(self.stream) else ASCII_GLYPHS
        self.console = Console(file=self.stream, force_terminal=self.fancy, no_color=not self.fancy,
                               highlight=False, soft_wrap=True, emoji=False)

    def _print(self, text: str, style: str | None = None) -> None:
        text = mask(text)
        if self.fancy and style:
            self.console.print(text, style=style, markup=False)
        else:
            self.console.print(text, markup=False)

    def line(self, kind: str, msg: str, indent: int = 2) -> None:
        self._print(f"{' ' * indent}{self.glyphs[kind]} {msg}", STYLES.get(kind))

    @contextmanager
    def step(self, n: int, total: int, title: str) -> Iterator[StepHandle]:
        """Print '[n/total] Title'; an exception inside is reported as a failure and re-raised."""
        self._print(f"[{n}/{total}] {title}", "bold cyan")
        start = time.monotonic()
        handle = StepHandle(self)
        try:
            yield handle
        except Exception as exc:
            handle.fail(str(exc))
            raise
        finally:
            if self.fancy:
                self._print(f"  {format_duration(time.monotonic() - start)}", "dim")

    def info(self, msg: str) -> None:
        self._print(msg)

    def error(self, exc: BaseException) -> int:
        """NFR-9: state the cause and the next action; traceback only with --verbose."""
        cause = str(exc) or exc.__class__.__name__
        self.line("fail", cause, indent=0)
        if isinstance(exc, ShipItError):
            hint = exc.hint or DEFAULT_NEXT_ACTION
            code = exc.exit_code
        else:
            hint = DEFAULT_NEXT_ACTION
            code = 1
        self._print(f"  {self.glyphs['arrow']} next: {hint}")
        if self.verbose:
            self._print("".join(traceback.format_exception(exc)).rstrip())
        return code

    def panel(self, body: str, title: str) -> None:
        self._print(f"--- {title} ---")
        self._print(body)

    def confirm(self, question: str, default: bool = True) -> bool:
        """FR-7: --yes approves; without a TTY and without --yes there is no consent, so fail."""
        if self.assume_yes:
            return True
        if not self.tty:
            raise PreflightError(f"confirmation required without a TTY: {question}",
                                 hint="re-run with --yes")
        answer = input(f"  {question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
        return default if not answer else answer.startswith("y")

    def summary(self, rows: list[tuple[str, str]]) -> None:
        for key, value in rows:
            self._print(f"{key:<10}{value}")

    def final_summary(self, elapsed_s: float, auto_fixes: int, pr_number: int | None,
                      green: bool, live_url: str | None = None) -> str:
        text = "Summary   " + summary_line(elapsed_s, auto_fixes, pr_number, green,
                                           sep=self.glyphs["dot"], live_url=live_url)
        self._print(text, "bold green" if green else "bold red")
        return text

    @contextmanager
    def status(self, text: str) -> Iterator[Callable[[str], None]]:
        """Spinner with live text on a TTY; plain lines (on change only) without one."""
        if self.fancy:
            with self.console.status(text) as st:
                yield lambda msg: st.update(mask(msg))
            return
        last: list[str] = []

        def update(msg: str) -> None:
            key = msg.rsplit(" (", 1)[0]  # drop the elapsed suffix so polls do not spam
            if not last or last[-1] != key:
                last.append(key)
                self._print(f"  {msg}")
        yield update
