# ShipIt — one command from repo to green CI
> SPEC.md is the source of truth for requirements; this document must stay consistent with it.

**Phase 1: PLAN** · Signify GitHub Copilot India Hackathon · solo build · ~4h45m

> Observed on this laptop: Copilot CLI **1.0.117** present; `gh` **not found on PATH**; `actionlint` not checked/likely absent. Install + `gh auth login` is task #0 (see §8, §11).

---

## 1. Problem & target user
**Problem.** Signify has many internal repos (Python services, ML/data jobs, Next.js dashboards). CI is set up by copy-paste: inconsistent lint/test/cache/version choices, broken YAML, and each new repo costs a dev ~1–3 h of "push, wait, read logs, fix, repeat".

**User.** An app developer or MLOps engineer onboarding a repo (or a repo with no/legacy CI) who is not a GitHub Actions expert.

**Promise.** `cd repo && shipit` → a reviewed PR containing a correct, cached, validated CI workflow, a diagram of the pipeline, and CI that has been watched until green (or a clear diagnosis if not).

**Why it's differentiated.** (a) Deterministic detection + LLM only on a tiny profile → cheap, reproducible, token-measured. (b) Every change is a PR; never touches `main`. (c) Self-heal loop is capped and auditable.

---

## 2. User flow (what the dev types / sees)
```
$ shipit                       # (or: python shipit.py)
[0/7] Preflight   ✔ git clean  ✔ gh authed (user: x)  ✔ copilot  ✔ actionlint  ✔ not on main
[1/7] Detect      ✔ python 3.11 · pytest · ruff · requirements.txt · Dockerfile   → .shipit/project-profile.json (0.8 KB)
[2/7] Plan        ⠋ pipeline-architect (profile only, ~620 tokens in)               → .shipit/pipeline.spec.yaml
[3/7] Visualise
      flowchart LR  lint --> test --> build   (Mermaid shown in terminal + .shipit/pipeline.md/.html)
      Required secrets detected: (none)   ⚠ listed only, never created
      Proceed? [Y/n/edit]                                    ← human checkpoint #1
[4/7] Generate    ✔ .github/workflows/ci.yml (deterministic renderer; agent only for gaps)
[5/7] Validate    ✔ actionlint clean   (attempt 1/3)
[6/7] Ship        branch shipit/add-ci-20261201 · commit "ci: add lint, test, build pipeline" · push · PR #12 opened  ← never main
[7/7] Watch       ⠋ run 123456 … ✖ test failed → ci-fixer proposes patch (attempt 1/3) → push → ✔ green
Summary: time-to-green 6m12s · tokens sent 640 vs ~48,000 whole-repo (98.7% saved) · auto-fixes 1
```
Flags: `--dry-run` (stop after step 5, no git writes), `--no-watch`, `--max-heal N` (hard cap 3), `--yes` (skip checkpoint #1 only; never skips PR), `--stack python|node` override, `--offline-agent` (use cached/golden spec = fallback).

---

## 3. Components
Design principle: **LLM does as little as possible.** Deterministic code owns structure; the agent owns judgement (stage selection, commands, fixing).

| # | Module | Responsibility | In → Out | LLM? |
|---|---|---|---|---|
| 0 | `preflight.py` | Check git, gh auth, copilot, actionlint, branch ≠ main, clean tree | repo → ok/errors | no |
| 1 | `detector.py` | Scan manifests, lockfiles, versions, test dirs, Dockerfile, scripts, `${{ secrets.X }}` refs / `.env.example` | repo path → `project-profile.json` | no |
| 2 | `planner.py` | Call `pipeline-architect` with profile only; validate output against JSON Schema; retry once on schema fail | profile → `pipeline.spec.yaml` | yes |
| 3 | `visualiser.py` | Spec DAG → Mermaid; cycle/unknown-dep check; ASCII fallback in terminal; write `.md` + `.html` (mermaid.js CDN, or inline) | spec → `pipeline.mmd/.md/.html` | no |
| 4 | `generator.py` | **Jinja2 templates** per stack render spec → `ci.yml`. Agent invoked only if spec has `custom_steps` templates can't express | spec → `ci.yml` | mostly no |
| 5 | `validator.py` | Run `actionlint`; on fail, send errors + YAML to agent (max 3 loops); also YAML parse + secret-literal scan | `ci.yml` → pass/fail | fallback only |
| 6 | `shipper.py` | Guard (refuse main/master/default), create branch, stage **allow-listed paths only**, conventional commit, push, `gh pr create` with body = diagram + profile summary + secrets list + metrics | files → PR URL | commit msg: template (LLM optional) |
| 7 | `watcher.py` | `gh run list --branch` → `gh run watch <id> --exit-status`; on fail `gh run view <id> --log-failed` (truncate to last ~150 lines/job, redact secrets); call `ci-fixer`; apply patch, validate, commit, push; ≤3 attempts; final PR comment diagnosis | PR → green / diagnosis | yes |
| – | `copilot_client.py` | Single wrapper for `copilot -p … --agent … --allow-tool …` + `--deny-tool`; timeouts; captures usage JSON | prompt → text/files | – |
| – | `tokens.py` | Estimate tokens (tiktoken or chars/4): profile+prompt vs whole-repo (respecting .gitignore) | repo → metric | no |
| – | `cli.py` / `ui.py` | Orchestration, `rich` output, state file `.shipit/state.json` for resume | – | no |

**Key decision (challenging the brief):** use Jinja templates for step 4, not LLM-generated YAML. It makes MUST scope reliable, cuts tokens, and makes actionlint failures rare. The agent still "generates" via the spec and fixes. Judges see agents + skills where they matter (planning, fixing) rather than an LLM regurgitating boilerplate. If time permits, a `--llm-generate` flag lets `pipeline-architect` write the YAML directly (satisfies the original brief; skills used there).

**Skills feed the planner**: the stack skill carries the best-practice knowledge (cache keys, version matrix, command conventions) that templates also embody — keep one source of truth by having the templates reference the same defaults documented in `SKILL.md`.

**Self-heal scope guard:** `ci-fixer` may edit only an allow-list: `.github/workflows/**`, `requirements*.txt`, `pyproject.toml`, `package.json` scripts/engines, lint/test config (`ruff.toml`, `pytest.ini`, `.eslintrc*`, `tsconfig.json`, `next.config.*`). Any diff outside → rejected by `shipper.py` (path allow-list check) and flagged in the PR comment as "needs human: app-code change suggested". Fixer outputs a **unified diff or file edits + one-line rationale**; orchestrator applies and commits (the agent never runs git).

---

## 4. Schemas (draft)

### 4.1 `project-profile.json` (target ≤ 1.5 KB, per SPEC FR-2)
```jsonc
{
  "schema": "shipit.profile/v1",
  "stack": "python | node",            // exactly one; else "unsupported"
  "framework": "fastapi | flask | django | nextjs | none",
  "language_version": "3.11",          // from .python-version/pyproject/runtime.txt, else null
  "package_manager": "pip | poetry | uv | npm | pnpm | yarn",
  "lockfile": "poetry.lock | package-lock.json | null",
  "install_cmd": "pip install -r requirements.txt",
  "scripts": { "lint": "ruff check .", "test": "pytest -q", "build": "next build", "typecheck": "tsc --noEmit" },
  "tools_detected": ["ruff", "pytest", "eslint"],
  "test_dirs": ["tests"],
  "has_dockerfile": true,
  "existing_ci": [".github/workflows/old.yml"],
  "default_branch": "main",
  "required_secrets": [{"name":"DATABASE_URL","source":"os.environ in app/config.py"}],
  "warnings": ["no tests found"]
}
```

### 4.2 `pipeline.spec.yaml`
```yaml
schema: shipit.pipeline/v1
name: CI
triggers: { push: [main], pull_request: [main] }
runtime: { stack: python, versions: ["3.10","3.11"], package_manager: pip, cache: pip }
env: {}
secrets_required: []            # names only; listed, never created
stages:
  - id: lint
    needs: []
    commands: ["ruff check ."]
    description: Static analysis
  - id: test
    needs: [lint]
    matrix: versions             # use runtime.versions
    commands: ["pytest -q --maxfail=1"]
  - id: build                    # STRETCH: type=docker
    needs: [test]
    type: docker                 # shell | docker
    commands: ["docker build -t app:ci ."]
    optional: true
rationale: "Short note from agent (<=3 lines), copied into PR."
```
Validation rules: ids unique; `needs` reference existing ids; acyclic; `commands` non-empty and must come from profile `scripts` or an allow-listed pattern (planner can't invent arbitrary shell, e.g. no `curl | sh`); no secret values.

#### Example A — Python repo
Profile: `{"stack":"python","framework":"fastapi","language_version":"3.11","package_manager":"pip","install_cmd":"pip install -r requirements.txt","scripts":{"lint":"ruff check .","test":"pytest -q"},"has_dockerfile":true,...}`
Spec: stages `lint → test → docker-build`, versions `["3.11"]` (+3.12 if `requires-python` allows), cache `pip`.
```mermaid
flowchart LR
  lint --> test --> docker_build
```

#### Example B — Next.js repo
Profile: `{"stack":"node","framework":"nextjs","language_version":"20","package_manager":"npm","lockfile":"package-lock.json","install_cmd":"npm ci","scripts":{"lint":"next lint","test":"jest","build":"next build"},...}`
Spec: `lint`, `test` (parallel, both `needs: []`), `build needs [lint,test]`; cache `npm`; `actions/cache` for `.next/cache` in build.
```mermaid
flowchart LR
  lint --> build
  test --> build
```

---

## 5. ShipIt repo structure
```
shipit/
├─ README.md
├─ pyproject.toml                 # entry point: shipit = shipit.cli:main
├─ shipit.py                      # thin shim → shipit.cli (works before packaging)
├─ docs/PLAN.md  DESIGN.md  DEMO.md
├─ src/shipit/
│  ├─ cli.py  ui.py  state.py  preflight.py
│  ├─ detector.py  planner.py  visualiser.py  generator.py
│  ├─ validator.py  shipper.py  watcher.py
│  ├─ copilot_client.py  tokens.py  guards.py       # guards = path allow-list, main-branch refusal, secret redaction
│  ├─ schemas/ profile.schema.json  spec.schema.json
│  └─ templates/ python.ci.yml.j2  node.ci.yml.j2  pr_body.md.j2
├─ .github/
│  ├─ agents/ pipeline-architect.agent.md  ci-fixer.agent.md
│  ├─ skills/ python-ci/SKILL.md  node-ci/SKILL.md  (+ failure-triage/SKILL.md stretch)
│  ├─ copilot-instructions.md     # repo-wide rules for dev of ShipIt itself
│  └─ workflows/ci.yml            # ShipIt's own CI (eat own dogfood: generated by ShipIt!)
├─ .vscode/mcp.json or .mcp.json  # stretch: MCP config
├─ plugin.json (stretch)          # Copilot CLI plugin bundle: agents + skills (+ mcp)
├─ tests/  test_detector.py  test_spec_validation.py  test_visualiser.py  test_guards.py   (pure-python, no network)
├─ demo/  py-fastapi-good/  next-good/  py-broken/     # or separate GitHub repos (preferred; see §9)
└─ golden/  <repo>.spec.yaml      # cached fallback outputs for each demo repo
```
Agents and skills must be discoverable **in the target repo or user-level**: ShipIt copies them to the target repo's `.copilot` / `.github` temp location OR runs copilot with them installed user-level (`~/.copilot/agents`, plugin). **To verify** (§11) — simplest: `shipit` runs copilot with cwd = target repo and installs agents to user-level on first run (`shipit init`), so the agent files never pollute the target PR.

---

## 6. Copilot features → workshop themes
| Feature | Where used | Workshop theme |
|---|---|---|
| Custom agents (`pipeline-architect`, `ci-fixer`) with narrow tool lists & prompts | steps 2, 5, 7 | **Agents, Skills & MCP** |
| Agent skills (`python-ci`, `node-ci`, optional `failure-triage`) – loaded on demand by stack | steps 2/7 | **Agents, Skills & MCP**; progressive disclosure = **Token optimisation** |
| Copilot CLI programmatic mode (`-p`, `--agent`, `--allow-tool`/`--deny-tool`) | `copilot_client.py` | Agents |
| MCP: GitHub MCP server (read-only Actions: `actions_list`, `get_job_logs`) as an alternative log source for `ci-fixer`; stretch | step 7 | MCP |
| Spec-driven: `pipeline.spec.yaml` is the contract between planner, visualiser, generator; **this repo is itself built from `docs/PLAN.md → DESIGN.md → code`** with spec files/acceptance criteria per module | whole project | **Spec-driven Dev with Squads** |
| Squad-style roles (stretch): Architect / Generator / Reviewer / Fixer as separate agents; reviewer agent critiques the spec before generation | optional | Squads |
| Context/token optimisation: profile-only context, truncated logs, skills loaded lazily, `--no-custom-instructions` for non-needed context, measured metric (`--usage-output-file`) | everywhere | **Context & Token Optimisation** |
| Plugin packaging | stretch | Agents/Skills distribution |
| SRE-agent-style post-deploy health check (stretch) | after step 7 | SRE track |
| Copilot used to build ShipIt itself (plan/design/execute transcripts, session history) | dev process | all |

---

## 7. Risks & mitigations
| Risk | Likelihood | Mitigation / fallback |
|---|---|---|
| Copilot CLI policy disabled / not licensed on a venue account | Med | Check at preflight (`copilot -p "ok"`). Fallback: `--offline-agent` uses golden specs & template-only generation, deterministic healer rules for the 3 demo failures. Still demoable. Check on **Day 1** |
| `gh`/`actionlint` not installed or not authed (gh missing right now) | High | Install tonight/at 10:30 (`winget install GitHub.cli rhysd.actionlint`); actionlint also available via Go/Docker; preflight prints exact fix |
| Non-interactive copilot prompts for permission and hangs | Med | Always pass explicit `--allow-tool` list; subprocess timeout (120 s); never `--allow-all` in final |
| Flaky / hallucinated AI output | High | Schema-validate spec; command allow-list; one automatic retry with error feedback; then golden fallback |
| Bad YAML | Med | Template-based generator + actionlint gate + max 3 loops |
| Slow Actions queues / quota | Med | Pre-record a successful run; use public demo repos (free minutes); `--no-watch` option; keep jobs <1 min (tiny tests); trigger runs early in the demo and narrate; backup video |
| Rate limits / premium request use | Low-Med | Few calls (≈2 normal, ≤3 per heal); cheap model for planner if configurable (**to verify**) |
| Agent edits app code / destructive actions | Low | Deny-list (`shell(git push)`, `shell(rm)`, `write(.env)` etc.), path allow-list enforced by orchestrator after the agent, git run only by Python |
| Secrets leakage into logs/prompts | Low | Redact patterns before sending logs; detector records names only; refuse literal secrets in YAML |
| Wi-Fi at venue slow/unreliable | Med | Phone hotspot; demo repos pre-cloned; recorded backup |
| Scope creep, solo dev | High | Hard cut line (§8); timeboxes; demoable checkpoint each hour |
| Windows quirks (paths, quoting, `gh` output encoding) | Med | `subprocess` with list args, `encoding="utf-8"`, avoid shell strings; test on this machine early |
| PR push permission on demo repos | Low | Own personal GitHub org/repos created Day 1 evening |

---

## 8. Build plan (Day 2: 11:00–12:30, 13:15–16:30 = 4h45m)
**Pre-work (Day 1 evening / before 11:00, not counted):** install `gh`, `actionlint`, Python 3.11+, `rich`, `jinja2`, `pyyaml`, `jsonschema`, `typer`/`argparse`; `gh auth login`; create 3 demo repos on GitHub; confirm `copilot -p "say ok"` works; read `copilot help permissions`; write DESIGN.md (Phase 2).

| Slot | Time | Deliverable | Demoable state after |
|---|---|---|---|
| T1 | 11:00–11:40 | Repo skeleton, `preflight`, **detector** + tests on both stacks; `project-profile.json` | `shipit detect` prints profile |
| T2 | 11:40–12:30 | Spec schema, **visualiser** (Mermaid), **generator** (Jinja templates for python & node) using a **hand-seeded/golden spec**; actionlint **validator** | `shipit --offline-agent --dry-run` yields valid ci.yml + diagram |
| — | 12:30–13:15 | Lunch (commit + push; think about Phase 3 bugs) | |
| T3 | 13:15–14:05 | `copilot_client`, **pipeline-architect agent + 2 skills**, **planner** (schema check + retry) + token metric | Real AI planning; token savings shown |
| T4 | 14:05–14:45 | **shipper** (branch, commit, push, `gh pr create`, PR body w/ Mermaid), main-guard | **MUST DONE: end-to-end steps 1–6 on both repos** |
| **— CUT LINE: MUST — (≈14:45) —** | | | |
| T5 | 14:45–15:35 | **watcher** + **ci-fixer agent** + path allow-list + 3-attempt cap + PR diagnosis comment; test on broken repo | **SHOULD: self-heal demo** |
| T6 | 15:35–15:50 | Token-savings polish in CLI summary and PR body; time-to-green timer; `state.json` | Metrics for the jury |
| **— CUT LINE: SHOULD — (≈15:50) —** | | | |
| T7 | 15:50–16:15 | Demo rehearsal ×2, record backup video, README, fix rough edges, tag release | **Freeze features at 15:50** |
| T8 | 16:15–16:30 | Submission buffer (repo link, video, slides/README) | |
| STRETCH | only if ahead of schedule, priority order | (1) Docker stage; (2) plugin packaging `copilot plugin install`; (3) reviewer agent / squad roles; (4) MCP log fetch; (5) post-deploy health-check stub | |

Rules: commit every 30 min; if a slot overruns by >15 min, cut scope within it, not later slots. Rehearsal time is protected.

---

## 9. Demo plan
**Repos (public, under personal GitHub, pre-cloned):**
1. `demo-py-fastapi` — tiny FastAPI + pytest + ruff, no CI. → green.
2. `demo-next-app` — minimal Next.js with `next lint` + 1 jest test, no CI. → green.
3. `demo-py-broken` — Python repo with a **CI-fixable** fault: e.g. test imports a package missing from `requirements.txt` (fixer adds it) or a ruff config/Python-version mismatch. Must be fixable by an allow-listed file edit, in 1 attempt, deterministic. Also a variant needing 4+ attempts isn't needed; show cap via a unit test/log.

**3-minute script**
- 0:00–0:25 Problem: Signify, many repos, CI inconsistency. Show before: empty `.github/`.
- 0:25–1:15 Run `shipit` in `demo-next-app` (pre-warmed): detect → plan → Mermaid in terminal → actionlint ✔ → PR opens; show PR with diagram + token line (~600 vs ~50k tokens).
- 1:15–2:30 `demo-py-broken`: run; CI fails; log excerpt; ci-fixer diff; push; green on attempt 1 (SPEC US5: within ≤3; the broken repo is built to heal in 1). Show PR timeline & commits (conventional, bot-authored via human gh account).
- 2:30–2:50 Safety: HITL via PR, never main, minimal tool allow-list, cap 3, show agent files + skills in repo.
- 2:50–3:00 Metrics slide + "how we built it: Plan → Design → Execute with Copilot".

**Backup plan:** (a) screen-record a full successful run at 15:50 (OBS/Win+G), 3-min cut with voiceover; (b) pre-created PRs and green runs for all 3 repos in browser tabs; (c) `--offline-agent` mode if Copilot/network fails; (d) to avoid queue waits, start the Actions run before the segment and "cut to" the finished PR.

---

## 10. Success metrics (shown to jury)
- **Time to green CI:** wall-clock from `shipit` start to green (target < 8 min vs. manual 60–120 min est., baseline measured by me manually on one repo before the event if possible — otherwise labelled "estimate").
- **Tokens:** profile-only prompt tokens vs. whole-repo estimate (same tokenizer, honoring .gitignore, labelled *approximate*); also real usage from `--usage-output-file` if available.
- **Auto-fixes:** count of heal attempts / successes; 0 pushes to `main`; 100% changes via PR.
- **Quality:** actionlint pass rate on first generation (N/3 repos); number of tool permissions granted (minimal list shown).
- **Reproducibility:** unit tests pass count for detector/validator/guards.

---

## 11. To verify (do NOT assume)
Confirmed from `copilot` 1.0.117 docs: `-p/--prompt`, `--agent`, `--allow-tool`, `--deny-tool` (deny beats allow), `--allow-all-tools` (not to use), `--usage-output-file`, `copilot plugin install`, `--no-custom-instructions`, `/skills`, `/mcp`, `copilot help permissions`. Still to verify:
1. **Where `copilot -p --agent X` discovers agents** (repo `.github/agents/`, user-level `~/.copilot/agents/`, or plugin) and whether it works with cwd = a *different* repo than ShipIt's.
2. Exact **tool permission rule syntax** for shell/write/read (`shell(gh run view:*)`, `write` path scoping) — run `copilot help permissions`.
3. Whether non-interactive mode **errors vs. hangs** on a denied/unlisted tool, and exit codes.
4. How to get **structured/clean output** (only the final message; file writes vs stdout). Prefer: agent writes only the spec file; ShipIt reads the file. Check `--silent`/`--output-format`-style flags in `copilot --help`.
5. **Model selection** flag for cheaper model on planner (`--model`?) and whether agent frontmatter supports `model`, `tools`, and the exact frontmatter keys.
6. **SKILL.md format & discovery path** (`.github/skills/<name>/SKILL.md` frontmatter `name`, `description`), and whether skills auto-load from `-p` mode.
7. `--usage-output-file` JSON contents (does it include input tokens per call?).
8. **Org policy**: Copilot CLI enabled for my account at the venue; custom agents policy; `customAgents.defaultLocalOnly` setting effect.
9. **Plugin manifest** format for a bundled agents+skills plugin (`plugin.json` location/fields).
10. `gh run watch --exit-status` behaviour when run hasn't been created yet (race after push → poll `gh run list --branch --limit 1` with retry); `gh pr create --body-file`; `gh` auth scopes needed for `workflow` (pushing workflow files may require the `workflow` scope!).
11. `actionlint` install on Windows (winget/scoop/go install) and whether it needs `shellcheck`/`pyflakes` on PATH (it only uses them if present).
12. GitHub MCP server availability/config in Copilot CLI (`copilot mcp`), and whether `get_job_logs` works for my demo repos.
13. Token estimation: is tiktoken acceptable offline; else `len(text)/4`.

---

## 12. Open questions for you
1. **Pre-work:** can you install `gh`, `actionlint` and `gh auth login` before 11:00? (`gh` is currently missing on this laptop.) Is this laptop the demo machine?
2. **Copilot licence:** is Copilot CLI confirmed working with premium requests on your account, and any org policy on custom agents?
3. **Generator approach:** OK with template-based YAML (my recommendation) with an optional `--llm-generate`, or must the agent literally write `ci.yml`?
4. **Demo repos:** OK to create public personal-account GitHub repos for the three demos (needed for free Actions minutes and PR demo)? Or must it be inside a Signify org?
5. **Naming/packaging:** `shipit` as a Python package name is probably free locally but may collide on PyPI; okay to use `shipit-ci` for the dist and `shipit` for the command?
6. **Self-heal scope:** is the allow-list in §3 acceptable? Should app-code changes ever be proposed (as "flag only")?
7. **Human checkpoint:** keep the `Proceed? [Y/n]` prompt after the diagram (recommended for the safety story), or fully autonomous in the demo with `--yes`?
8. **Stack tie-break:** for repos with both Python and Node (e.g. Next.js frontend + Python scripts) — pick the dominant stack, or fail with "unsupported (monorepo)"? (I propose the latter.)
9. **Baseline:** do you want to time a manual CI setup on one repo beforehand to have a real baseline for "time saved"?
10. **Phase 2 scope:** should DESIGN.md include the full text of the two agent files and two SKILL.md files, with acceptance criteria per module (spec-driven)?
