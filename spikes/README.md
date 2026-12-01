# Spikes (throwaway)

Experiments that resolved the "to verify" items in `docs/PLAN.md` §11. Results and decisions are recorded in `docs/DESIGN.md` §14. Nothing here ships.

| File | Purpose |
|---|---|
| `assets/.github/agents/*.agent.md`, `assets/.github/skills/*/SKILL.md` | Draft agents and skills used by the spikes. Copied verbatim to the repo-root `.github/` in Execution step T3. |
| `planner_spike.py` | Runs `pipeline-architect` through `copilot.exe` the way the orchestrator will; parses the marker blocks; prints token usage. |
| `fixer_spike.py` | Same for `ci-fixer` against a failing fixture (missing `PyYAML`). |
| `fixtures/profile.python.json` | Sample project profile. |
| `fixtures/failure.log` | Sample truncated failure log. |
| `fixtures/ci.good.yml`, `ci.bad.yml` | Golden generated workflow and a deliberately broken one for `actionlint`. |
| `plugin/` | Minimal Copilot CLI plugin (`.claude-plugin/plugin.json`, `agents/`, `skills/`). |

Spike target repo (not in git): `%TEMP%\shipit-target`.
