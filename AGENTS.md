# AGENTS.md

> SPEC.md is the source of truth for requirements; this document must stay consistent with it.

ShipIt: a Python CLI that goes from repo to green CI (detect, plan, graph, generate, validate, ship, self-heal). Python only; any UI is Streamlit. Target stacks: Python and Next.js/Node. Requirements: `docs/SPEC.md`. Scope and design: `docs/PLAN.md`, `docs/DESIGN.md`.

## Rules for every agent
- Every change must reference the FR/NFR IDs it implements, in commit messages and PR descriptions (e.g. `feat(detector): detect Python version [FR-2]`).
- Every squad result block ends with a `SPEC:` line listing the FR/NFR IDs checked (pass/fail). Quality PASS/FAIL is judged against SPEC.md acceptance criteria.
- Squads: Pipeline (`pipeline-lead`: stack-analyst, pipeline-architect, ci-engineer), Ship & Heal (`shipheal-lead`: shipper, ci-fixer), Quality (`quality-lead`: test-engineer, code-reviewer); `ci-lead` routes across the leads, `scribe` documents.
- Never push to `main`; everything goes through a PR.
- Minimal tools; no allow-all. Never read or print `.env*`, tokens or secrets.
- Edit only the CI allow-list unless a human approves (see `.squad/routing.md`).
- Self-heal is capped at 3 attempts.

## Agent roster (`.github/agents/`)
| Agent | Role | Called by |
|---|---|---|
| `ci-lead` | Coordinator/router, enforces gates G1-G4 | human |
| `stack-analyst` | Detect stack, project-profile.json | ci-lead |
| `pipeline-architect` | Plan pipeline.spec.yaml + PR text (read-only, strict contract) | ShipIt runtime, ci-lead |
| `ci-engineer` | Templates, ci.yml, actionlint | ci-lead |
| `ci-fixer` | Diagnose failed run, propose patch (read-only, strict contract) | ShipIt runtime, ci-lead |
| `test-engineer` | pytest, Playwright e2e, graph-preview checks | ci-lead |
| `code-reviewer` | Diff + security review (read-only) | ci-lead |
| `shipper` | git/gh: branch, commit, push, PR, run watch | ci-lead |
| `scribe` | decisions, docs, demo script | ci-lead |

Skills (`.github/skills/`): `python-ci`, `node-ci`. Squad state: `.squad/` (team, routing, ceremonies, decisions, log). Usage: `docs/AGENTS-GUIDE.md`.
- Review and report (mandatory): after EVERY wave, and whenever an agent finishes or updates code or a function, `code-reviewer` checks it against SPEC.md before the next wave starts (a Critical/High finding blocks the next wave; fix, then re-review). The owning agent then gives the human a report in the fixed format below, and the item is recorded in `.squad/completed.md` (append-only ledger of everything completed: date, wave, item, owner, FR/NFR, review verdict, tests).

```
CODE REPORT
WHAT: <module/function and one-line purpose>
WHO: <agent>            WAVE: <n>
FILES: <full paths created/changed>
SPEC: <FR/NFR IDs, each pass|fail>
TESTS: <names, passed/total, ruff clean yes|no>
REVIEW (code-reviewer): PASS | FAIL | PENDING - <counts Critical/High/Medium/Low>
FINDINGS: <[sev] path:line - issue - fix, or none>
NOTES: <assumptions, deviations, follow-ups>
NEXT: <next owner/task>
```
- Record everything: every task result is appended to `.squad/log.md` and status to `.squad/assignments.md`; every reply to the human lists the full paths of files created or changed.
