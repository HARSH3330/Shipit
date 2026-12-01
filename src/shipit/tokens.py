"""Token meter (SPEC FR-20, NFR-7; DESIGN section 9). Estimator is chars/4, no tiktoken."""
from __future__ import annotations

import json
import math
from pathlib import Path

from pydantic import BaseModel

from shipit import config
from shipit.masking import mask
from shipit.runner import Runner

MAX_FILE_BYTES = 1_000_000
PLANNER_PAYLOAD_BUDGET = 1500
FIXER_PAYLOAD_BUDGET = 6000
PLANNER_BILLED_BUDGET = 20_000

LOCKFILES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock",
    "Pipfile.lock", "composer.lock", "Cargo.lock", "Gemfile.lock",
}
BINARY_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".pdf", ".zip", ".gz", ".tar", ".woff",
    ".woff2", ".ttf", ".eot", ".mp4", ".mp3", ".pyc", ".so", ".dll", ".exe", ".bin",
}
OFFLINE_BILLED = "n/a (offline)"


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


class RepoBaseline(BaseModel):
    files: int
    chars: int
    est_tokens: int


def whole_repo_baseline(repo: Path, runner: Runner) -> RepoBaseline:
    """Text files from `git ls-files` <= 1 MB, minus lockfiles, binaries, .shipit/ and .env* (never read; FR-20, NFR-2, FR-13).
    Size comes from stat(), a bytes-as-chars estimate."""
    res = runner.run(["git", "ls-files"], cwd=repo)
    files = chars = 0
    for rel in res.stdout.splitlines():
        p = Path(rel)
        if (p.name.startswith(".env") or p.name in LOCKFILES or p.suffix.lower() in BINARY_SUFFIXES
                or rel.replace("\\", "/").startswith(f"{config.SHIPIT_DIR}/")):
            continue
        full = repo / p
        try:
            if not full.is_file() or full.stat().st_size > MAX_FILE_BYTES:
                continue
            text = full.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        files += 1
        chars += len(text)
    return RepoBaseline(files=files, chars=chars, est_tokens=math.ceil(chars / 4))


class UsageRecord(BaseModel):
    label: str
    model: str
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0


def parse_usage_file(path: Path, label: str) -> UsageRecord:
    """Read Copilot's --usage-output-file: modelMetrics.<model>.usage + requests.count, summed."""
    data = json.loads(path.read_text(encoding="utf-8"))
    metrics = data.get("modelMetrics") or {}
    inp = out = cache = calls = 0
    for m in metrics.values():
        usage = m.get("usage") or {}
        inp += int(usage.get("inputTokens", 0))
        out += int(usage.get("outputTokens", 0))
        cache += int(usage.get("cacheReadTokens", 0))
        calls += int((m.get("requests") or {}).get("count", 0))
    return UsageRecord(label=label, model=", ".join(metrics) or "unknown", calls=calls,
                       input_tokens=inp, output_tokens=out, cache_read_tokens=cache)


class TokenReport(BaseModel):
    baseline_tokens: int
    baseline_files: int
    payload_tokens: int
    usages: list[UsageRecord] = []
    offline: bool = False

    @property
    def saved_pct(self) -> float:
        if self.baseline_tokens <= 0:
            return 0.0
        return round((1 - self.payload_tokens / self.baseline_tokens) * 100, 1)

    @property
    def plan_usages(self) -> list[UsageRecord]:
        return [u for u in self.usages if not u.label.startswith("heal")]

    @property
    def heal_usages(self) -> list[UsageRecord]:
        return [u for u in self.usages if u.label.startswith("heal")]

    @property
    def billed_in(self) -> int:
        return sum(u.input_tokens for u in self.usages)

    @property
    def billed_out(self) -> int:
        return sum(u.output_tokens for u in self.usages)

    def to_summary(self) -> dict:
        return {
            "baseline_tokens_est": self.baseline_tokens,
            "baseline_files": self.baseline_files,
            "payload_tokens_est": self.payload_tokens,
            "saved_pct": self.saved_pct,
            "billed": OFFLINE_BILLED if self.offline else {
                "input": sum(u.input_tokens for u in self.plan_usages),
                "output": sum(u.output_tokens for u in self.plan_usages),
                "calls": sum(u.calls for u in self.plan_usages),
            },
            "heals": [u.model_dump() for u in self.heal_usages],
        }


def build_report(baseline: RepoBaseline, payload_tokens: int, usages: list[UsageRecord],
                 offline: bool = False) -> TokenReport:
    return TokenReport(baseline_tokens=baseline.est_tokens, baseline_files=baseline.files,
                       payload_tokens=payload_tokens, usages=[] if offline else usages,
                       offline=offline)


def _models(us: list[UsageRecord]) -> str:
    return ", ".join(sorted({u.model for u in us}))


def format_report(r: TokenReport) -> list[str]:
    """Exact lines of DESIGN section 9; estimates carry 'est.', offline billed is n/a."""
    lines = [
        "Token meter",
        (f"  {'Whole-repo context (est.)':<30}{r.baseline_tokens:>8,} tok   "
        f"{r.baseline_files} files   [git ls-files, no lockfiles]"),
        (f"  {'ShipIt payload (est.)':<30}{r.payload_tokens:>8,} tok   profile + instructions"
        f"   ->  {r.saved_pct:.1f}% less repo context"),
    ]
    if r.offline:
        lines.append(f"  {'Copilot billed (measured)':<30}{OFFLINE_BILLED:>8}")
        return lines
    plan = r.plan_usages
    lines.append(
        f"  {'Copilot billed (measured)':<30}"
        f"{sum(u.input_tokens for u in plan):>8,} in · {sum(u.output_tokens for u in plan):,} out"
        f"   {sum(u.calls for u in plan)} calls · {_models(plan)}"
    )
    heals = r.heal_usages
    if heals:
        n = len(heals)
        lines.append(
            f"  {'Heals: ' + str(n) + (' attempt' if n == 1 else ' attempts'):<30}"
            f"{sum(u.input_tokens for u in heals):>8,} in · {sum(u.output_tokens for u in heals):,} out"
            f"   {sum(u.calls for u in heals)} calls · {_models(heals)}"
        )
    return lines


def write_summary(repo: Path, report: TokenReport, extra: dict | None = None) -> Path:
    """Save the meter to .shipit/summary.json (FR-20)."""
    path = repo / config.SHIPIT_DIR / "summary.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"tokens": report.to_summary(), "lines": format_report(report), **(extra or {})}
    path.write_text(mask(json.dumps(data, indent=2, ensure_ascii=False)), encoding="utf-8")
    return path


def pr_body_line(r: TokenReport) -> str:
    """One-line token summary for the PR body (US8-AC3); estimates labelled est."""
    billed = OFFLINE_BILLED if r.offline else (
        f"{sum(u.input_tokens for u in r.plan_usages):,} in / "
        f"{sum(u.output_tokens for u in r.plan_usages):,} out")
    return (f"Token meter: repo context {r.baseline_tokens:,} tok (est.), payload "
            f"{r.payload_tokens:,} tok (est.), Copilot billed {billed}")


def check_payload_budget(kind: str, tokens: int) -> bool:
    """NFR-7: planner payload <= 1,500 est. tokens; fixer payload <= 6,000."""
    limit = {"planner": PLANNER_PAYLOAD_BUDGET, "fixer": FIXER_PAYLOAD_BUDGET}[kind]
    return tokens <= limit


def check_billed_budget(usage: UsageRecord) -> bool:
    """NFR-7: Copilot billed input <= 20k per planner call."""
    return usage.input_tokens <= PLANNER_BILLED_BUDGET
