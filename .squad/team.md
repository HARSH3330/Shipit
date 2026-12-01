# CI Squad: team

Lead: `ci-lead` (coordinator and router only). Agent files: `.github/agents/`. Skills: `.github/skills/`.

| Agent | Role | Tools | Skills | Hands off to |
|---|---|---|---|---|
| `ci-lead` | Coordinator, router, gate enforcer | read, search, edit (log only), agent | none | all specialists |
| `stack-analyst` | Detect stack, build project-profile.json | read, search, execute (detector) | none | `pipeline-architect` |
| `pipeline-architect` | Plan pipeline.spec.yaml + PR text (read-only, runtime-called) | skill | python-ci, node-ci | `ci-engineer` |
| `ci-engineer` | Templates, ci.yml, actionlint (G1), writes validated specs/patches | read, search, edit, execute, skill | python-ci, node-ci | `test-engineer` or `shipper` |
| `test-engineer` | pytest, Playwright e2e, graph-preview checks (G3) | read, search, edit (tests/), execute, playwright MCP | none | `code-reviewer` |
| `code-reviewer` | Diff + security review (G2), read-only | read, search | none | `ci-engineer` (fixes) or `shipper` |
| `shipper` | Branch, commit, push, PR, run watch; never main | read, execute (git/gh only) | none | `ci-fixer` or `scribe` |
| `ci-fixer` | Diagnose failed run, propose patch (read-only, runtime-called) | read, search, skill | python-ci, node-ci | `ci-engineer` |
| `scribe` | decisions.md, README/docs, demo script | read, search, edit (docs) | none | none |
| `pipeline-lead` | leads Pipeline squad, confirms G1 | read, search, agent | none | stack-analyst, pipeline-architect, ci-engineer |
| `shipheal-lead` | leads Ship & Heal squad, enforces G4 | read, search, agent | none | shipper, ci-fixer |
| `quality-lead` | leads Quality squad, PASS/FAIL vs SPEC ACs (G2, G3) | read, search, agent | none | test-engineer, code-reviewer |

## Ownership rule
Every task type has exactly one owner (see `routing.md`). Specialists never delegate to each other; only `ci-lead` does.

## Squads and spec
- Squads (SPEC §10): **Pipeline** (`pipeline-lead`) = stack-analyst, pipeline-architect, ci-engineer; **Ship & Heal** (`shipheal-lead`) = shipper, ci-fixer; **Quality** (`quality-lead`) = test-engineer, code-reviewer. `ci-lead` routes across the three leads (SPEC Q6, decided).
- `docs/SPEC.md` is the source of truth. Every result block carries `SPEC: <FR/NFR IDs, pass|fail>`; the Quality PASS/FAIL verdict is judged against SPEC acceptance criteria.

## Notes
- `pipeline-architect` and `ci-fixer` are also called by the ShipIt runtime via `copilot -p`; their output contracts are unchanged and they stay read-only.
- The Squad framework (`squad init`) scaffolding lives in the same `.squad/` folder (agents/, casting/, templates/). Its default team/routing/ceremonies/decisions files were replaced by these; originals are in `.squad/.scratch/squad-defaults/`.
