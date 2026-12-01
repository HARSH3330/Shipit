"""Copilot CLI plugin stays in sync with .github (FR-25)."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).parent.parent
PLUGIN = ROOT / "plugin"
GH = ROOT / ".github"
AGENTS = ("pipeline-architect", "ci-fixer")
SKILLS = ("python-ci", "node-ci")


def test_fr25_manifest():
    data = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert data["name"] == "shipit" and data["version"] and data["description"]


def test_fr25_agents_and_skills_in_sync_with_github():
    for name in AGENTS:
        rel = Path("agents") / f"{name}.agent.md"
        assert (PLUGIN / rel).read_bytes() == (GH / rel).read_bytes(), name
    for name in SKILLS:
        rel = Path("skills") / name / "SKILL.md"
        assert (PLUGIN / rel).read_bytes() == (GH / rel).read_bytes(), name


def test_fr25_plugin_ships_only_runtime_assets():
    assert sorted(p.name for p in (PLUGIN / "agents").iterdir()) == sorted(
        f"{a}.agent.md" for a in AGENTS)
    assert sorted(p.name for p in (PLUGIN / "skills").iterdir()) == sorted(SKILLS)
