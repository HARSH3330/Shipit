# CI Squad guide

A lead agent (`ci-lead`) takes any CI request, splits it into tasks, routes each to one specialist, enforces four quality gates, and reports back.

## Use it
```powershell
copilot --agent ci-lead -p "full ship on ../demo-python-app"
copilot --agent ci-lead -p "review round on my latest changes"
copilot --agent ci-lead -p "the last CI run failed, fix it"
copilot --agent ci-lead -p "routing plan only: full ship on a sample Python repo"
```
Interactive: `copilot --agent ci-lead`, or `/agent ci-lead`. In VS Code, pick **ci-lead** in Copilot Chat's agent picker.

Note: `-p` mode cannot ask for approval, so it only runs tools you allow. Pass explicit `--allow-tool` entries (no `--allow-all`/`--yolo`), e.g. `--allow-tool="shell(git status)" --allow-tool="shell(actionlint)"`. Without them the lead falls back to a routing plan.

## Delegation mechanism
**Spec-driven:** `docs/SPEC.md` is the source of truth. Every specialist result block ends with a `SPEC:` line (FR/NFR IDs checked); `ci-lead` adds it for `pipeline-architect` and `ci-fixer`, whose marker contracts are unchanged. The Quality PASS/FAIL verdict is judged against SPEC acceptance criteria; tests are named `test_us<N>_ac<M>_*`.

`ci-lead` has the `agent` tool (alias for subagent invocation; the `task` tool with `agent_type` in Copilot CLI). Each specialist runs in its own context and returns a STATUS block. Verified on Copilot CLI 1.0.117: `copilot --agent ci-lead --available-tools view task --allow-tool=task -p "..."` delegated to `code-reviewer` and returned its STATUS block. Not verified: VS Code (it uses the `agents:` frontmatter allow-list; add `agents: [...]` to `ci-lead` there if the picker does not delegate). If a client cannot delegate, the lead prints a routing plan with ready-to-run `copilot --agent <name> -p "..."` commands.

## Flow
```mermaid
flowchart TD
    H([Human request]) --> L{{ci-lead<br/>route + gates}}
    L -->|detect| SA[stack-analyst]
    SA -->|project-profile.json| PA[pipeline-architect<br/>read-only]
    PA -->|spec| CE[ci-engineer<br/>generate + actionlint]
    CE --> G1{{G1 actionlint pass}}
    G1 --> TE[test-engineer<br/>pytest + e2e]
    G1 --> CR[code-reviewer<br/>diff + security]
    TE --> G3{{G3 tests pass}}
    CR --> G2{{G2 no Critical/High}}
    G3 --> SH[shipper<br/>branch, commit, PR, watch]
    G2 --> SH
    SH -->|run green| SC[scribe<br/>docs + demo script]
    SH -->|run failed| CF[ci-fixer<br/>read-only]
    CF -->|patch| CE
    SH -->|3rd failure G4| D[(PR diagnosis comment, STOP)]
    L -.->|needs_human: main, secrets, app code| H
    L -.-> LOG[(.squad/log.md)]
```

## Ceremonies
`full ship` and `review round`: `.squad/ceremonies.md`. Roster: `.squad/team.md`. Routing: `.squad/routing.md`.

## Runtime vs squad
The ShipIt Python runtime calls `pipeline-architect` and `ci-fixer` directly with `copilot -p` (strict marker contracts). The squad wraps the same agents for interactive use; it never changes their contracts.

## Notes
- Python only; any UI is Streamlit (`ui/app.py`, STRETCH: graph preview + run history). Not built yet.
- `squad init` (Squad framework) shares `.squad/`; its default team/routing/ceremonies/decisions were replaced (backups in `.squad/.scratch/squad-defaults/`). It also added `.github/agents/squad.agent.md` and `squad-*` workflows, which ShipIt does not use.
