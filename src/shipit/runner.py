"""Runner: the ONLY place subprocess is called. FakeRunner is scripted for tests (SPEC NFR-10)."""
from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from shipit import config
from shipit import masking as _masking


def mask(text: str) -> str:
    return _masking.mask(text)


@dataclass(frozen=True)
class CmdResult:
    args: list[str]
    returncode: int
    stdout: str
    stderr: str
    duration_s: float


class Runner:
    def __init__(self, log_dir: Path | None = None) -> None:
        self.log_file = (log_dir / config.LOG_FILE) if log_dir else None

    def run(
        self,
        args: Sequence[str],
        *,
        cwd: Path | None = None,
        timeout: float = 60,
        env_extra: Mapping[str, str] | None = None,
    ) -> CmdResult:
        """Run argv without a shell. Missing executables yield returncode 127.
        Timeouts raise subprocess.TimeoutExpired for the caller to translate."""
        env = {**os.environ, **(env_extra or {})}
        start = time.monotonic()
        try:
            proc = subprocess.run(
                list(args), check=False, cwd=cwd, capture_output=True, text=True,
                encoding="utf-8",
                errors="replace", timeout=timeout, env=env, shell=False,
            )
            result = CmdResult(list(args), proc.returncode, proc.stdout, proc.stderr,
                               time.monotonic() - start)
        except FileNotFoundError as exc:
            result = CmdResult(list(args), 127, "", str(exc), time.monotonic() - start)
        self._log(result)
        return result

    def _log(self, result: CmdResult) -> None:
        if not self.log_file:
            return
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": datetime.now(UTC).isoformat(timespec="seconds"),
            "argv": [mask(a) for a in result.args],
            "returncode": result.returncode,
            "duration_s": round(result.duration_s, 2),
        }
        with self.log_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")


class FakeRunner(Runner):
    """Tests only: responses keyed by argv prefix (longest prefix wins); records every call."""

    def __init__(self, responses: Mapping[tuple[str, ...], CmdResult | tuple[int, str, str]]
                 | None = None) -> None:
        super().__init__(None)
        self.responses = dict(responses or {})
        self.calls: list[list[str]] = []

    def run(self, args, *, cwd=None, timeout=60, env_extra=None) -> CmdResult:  # type: ignore[override]
        argv = list(args)
        self.calls.append(argv)
        for n in range(len(argv), 0, -1):
            hit = self.responses.get(tuple(argv[:n]))
            if hit is not None:
                if isinstance(hit, list):  # sequence: consumed in order, last one repeats
                    seq = hit
                    hit = seq.pop(0) if len(seq) > 1 else seq[0]
                if isinstance(hit, CmdResult):
                    return hit
                code, out, err = hit
                return CmdResult(argv, code, out, err, 0.0)
        return CmdResult(argv, 0, "", "", 0.0)
