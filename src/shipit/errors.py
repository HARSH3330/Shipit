"""ShipIt error hierarchy. Each error carries the process exit code (SPEC §6) and an optional hint."""
from __future__ import annotations


class ShipItError(Exception):
    exit_code: int = 1

    def __init__(self, message: str, hint: str | None = None) -> None:
        super().__init__(message)
        self.hint = hint


class PreflightError(ShipItError):
    exit_code = 2


class UnsupportedRepoError(ShipItError):
    exit_code = 4


class CopilotUnavailableError(ShipItError):
    exit_code = 2


class CopilotTimeoutError(ShipItError):
    exit_code = 1


class CopilotOutputError(ShipItError):
    exit_code = 1


class SpecError(ShipItError):
    exit_code = 1


class GenerationError(ShipItError):
    exit_code = 1


class WorkflowInvalidError(ShipItError):
    exit_code = 1


class GuardError(ShipItError):
    exit_code = 1


class GitError(ShipItError):
    exit_code = 1


class GitHubError(ShipItError):
    exit_code = 1


class CiStillRedError(ShipItError):
    exit_code = 3


class AbortedError(ShipItError):
    exit_code = 130
