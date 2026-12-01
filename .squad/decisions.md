# Decisions

Newest last. Maintained by `scribe`. Format: `## <date> <title>` with Decision, Why, Alternatives rejected, Owner.

## 2026-11-30 Squad delegation via subagent tool
- Decision: `ci-lead` delegates to specialists with the custom-agent/subagent tool (`agent` alias; `task` tool in Copilot CLI). Fallback: routing plan with `copilot --agent <name> -p` commands.
- Why: keeps one coordinator with a clear routing table and quality gates.
- Owner: ci-lead.

## 2026-11-30 Runtime agents stay read-only
- Decision: `pipeline-architect` and `ci-fixer` keep strict marker-block contracts; `ci-lead` maps them to STATUS blocks.
- Why: the ShipIt runtime parses their output with code.
- Owner: ci-lead.

## 2026-11-30 Python only, Streamlit for UI
- Decision: ShipIt is Python end to end; any UI/preview is Streamlit. No Java or other stacks in the ShipIt repo. (Next.js and Python stay the supported TARGET stacks.)
- Why: author's strengths; one language for the whole tool.
- Owner: scribe.

## Spec-driven development
Decision: docs/SPEC.md is the source of truth; changes cite FR/NFR IDs; results carry a SPEC: line; Quality verdict judged against SPEC ACs. Why: testable requirements for a solo 4h45m build.

## Open questions answered
Q1 keep HTML preview (Streamlit stretch). Q2 Linux SHOULD (ShipIt CI only). Q3 dry-run works without gh login. Q4 non-TTY requires --yes (exit 2). Q5 estimate OK. Q6 dedicated leads: pipeline-lead, shipheal-lead, quality-lead under ci-lead.
