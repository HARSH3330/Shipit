# CI Squad: routing

The lead (`ci-lead`) routes every task to exactly ONE owner. Keep identical to the table in `.github/agents/ci-lead.agent.md`.

| Request / task type | Route to |
|---|---|
| Detect stack, read repo, build project-profile.json | `stack-analyst` |
| Design/update pipeline stages, pipeline.spec.yaml | `pipeline-architect` |
| Jinja templates, ci.yml, actionlint, Actions best practices | `ci-engineer` |
| Failing CI run, log analysis, patch | `ci-fixer`, then `ci-engineer` to re-validate |
| Unit tests, Playwright e2e, graph-preview checks | `test-engineer` |
| Code/diff review, security review | `code-reviewer` |
| Branch, commit, push, PR, PR description, gh run watch | `shipper` |
| Writing docs/README/demo script | `scribe` |
| Anything ambiguous | the Lead asks the human one clarifying question |

## Quality gates
- G1: actionlint passes before anything goes to `shipper`.
- G2: `code-reviewer` reports no Critical/High findings before a PR is opened.
- G3: pytest (+ Playwright e2e if present) pass locally before a push.
- Wave review: after every wave (and after any finished/updated code or function) `code-reviewer` reviews it against SPEC.md; Critical/High blocks the next wave. The owner posts a CODE REPORT (format in `AGENTS.md`) and `ci-lead` appends the item to `.squad/completed.md`.
- G4: self-heal capped at 3 attempts, then diagnosis comment and stop.

## Escalate to the human
Push to main; secrets/credentials; app code outside the CI allow-list; a specialist returns `needs_human`; a gate fails twice.
