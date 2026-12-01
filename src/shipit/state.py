"""Run state written to `.shipit/state.json` after every step; always masked (FR-14, FR-21, NFR-3)."""
from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from shipit import config, masking

STATE_FILE = "state.json"


class RunState:
    """Merge-updates a JSON state file. Write failures never break a run."""

    def __init__(self, repo: Path) -> None:
        self.path = Path(repo) / config.SHIPIT_DIR / STATE_FILE
        self.data: dict[str, Any] = {
            "stage": "init", "status": "running", "branch": None, "pr_url": None,
            "run_id": None, "heal_attempts": 0, "timings": {}, "tokens": {},
        }

    def update(self, **fields: Any) -> None:
        timings = fields.pop("timings", None)
        self.data.update(fields)
        if timings:
            self.data["timings"].update(timings)
        self.data["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        self._write()

    def _write(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps(masking.mask_obj(self.data), indent=2, ensure_ascii=False,
                              default=str)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(masking.mask(text), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass
