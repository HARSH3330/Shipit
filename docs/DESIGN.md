# ShipIt — DESIGN (Phase 2)

> SPEC.md is the source of truth for requirements; this document must stay consistent with it.

Source of truth for scope: `docs/PLAN.md`. This document turns it into a build-ready design. Spikes are in `spikes/`; results are in §14.

Environment facts (measured on this laptop): Windows, Python 3.13, Node 24, Git 2.56, gh 2.106, actionlint 1.7.12, Copilot CLI 1.0.117 (works with Signify org licence: `copilot -p` succeeded, models `claude-sonnet-5.5` and `claude-haiku-5.5` available).

> **BLOCKER for you (cannot be done by me):** `gh auth status` says *not logged in*. Run `gh auth login --scopes repo,workflow` yourself (interactive). Every `gh`-dependent behaviour (§14 items marked UNVERIFIED) is untested until then. Also: new shells need a restart to see the freshly installed `git`/`gh`/`actionlint` on PATH.

---

## 0. Changes from plan (read first)

| # | PLAN said | DESIGN does | Why |
|---|---|---|---|
| C1 | Agents read the profile / write `pipeline.spec.yaml` | The orchestrator **embeds the profile in the prompt**; agents return results as **marker blocks on stdout**; ShipIt parses, validates, and writes the files. The planner gets only the `skill` tool; the fixer gets `view grep glob skill` | Least privilege: no write and no shell for any agent. One extra tool round-trip avoided. Spike S3, S5 |
| C2 | Install agents/skills user-level or copy into target repo | ShipIt stays the owner: it runs `copilot -C <target> --add-dir <shipit-assets-root>`; agents and skills are loaded from ShipIt's `.github/` and **never touch the target repo or `~/.copilot`** | Spike S1 proved `--add-dir` makes agents and skills visible from another repo |
| C3 | Call `copilot` | Call **`copilot.exe` directly** (resolved from the npm global dir) on Windows | `copilot.cmd` rejects multi-line prompts (`UnsupportedWindowsCommandValue`). Spike S8 |
| C4 | `gh run watch` | Poll `gh run view <id> --json status,conclusion,jobs` and draw our own progress | Parseable, no TTY dependence, lets us show per-job status. (`gh run watch` stays as a documented fallback) |
| C5 | Fixer outputs "unified diff or file edits" | Fixer outputs **complete replacement files** in `FILE` blocks | LLM diffs are unreliable; full files are easy to validate (size, allow-list, JSON/YAML parse) |
| C6 | Validator: on actionlint failure the agent fixes the YAML (≤3 loops) | actionlint failure on template output = **ShipIt bug: stop with the findings**. Agent-repair loop moved to STRETCH (`--llm-generate`) | Templates are deterministic; an agent loop here is expensive and rarely exercised |
| C7 | Planner also covers PR title/body, commit msg (user answer 3) | One planner call returns **spec + commit subject + PR title + PR summary**. Fixer returns its own `commit_subject` and a diagnosis; the final PR comment is **rendered from the last diagnosis, no extra AI call** | Fewer calls, fewer tokens |
| C8 | Token metric "tokens sent vs whole repo" | Metric is **three numbers**: whole-repo estimate, ShipIt payload estimate, Copilot *billed* tokens from `--usage-output-file` | Copilot adds a fixed overhead (~8k tokens per call with minimal tools; **26.7k** for a default session). Quoting only "98.7% saved" would be misleading. Spike S6 |
| C9 | Package managers: pip/poetry/uv, npm/pnpm/yarn | **MUST: pip and npm.** Detector records poetry/uv/pnpm/yarn but the run stops with exit 4 "unsupported package manager (yet)". Templates for them = STRETCH | One person, 4h45m |
| C10 | Argument parsing with typer | `argparse` + `rich` | Fewer dependencies |
| C11 | Existing `ci.yml` is overwritten | If `.github/workflows/ci.yml` exists, ShipIt writes `shipit-ci.yml` and warns. It never overwrites | Safety |
| C12 | Docker stage in MUST template | Template **supports** `kind: docker`, but demo repos have no Dockerfile until the STRETCH step | Keeps CI runs short and demo risk low |
| C13 | Healer model | Fixer attempt 1 uses `claude-haiku-5.5`; attempts 2–3 escalate to `claude-sonnet-5.5`. Planner uses `claude-haiku-5.5`. Both overridable | Both verified on the fixture (S4, S5); cost and latency ≈ 13–15 s per call |

Cut for scope: validator agent loop, user-level install, poetry/uv/pnpm/yarn, `--llm-generate`, plugin packaging, reviewer agent, MCP log fetch (all STRETCH or dropped).

---

## 1. Architecture

```mermaid
flowchart TB
  Dev([Developer]) -->|"shipit [flags]"| CLI

  subgraph ShipIt["ShipIt orchestrator (Python)"]
    CLI[cli.py<br/>step runner + UI]
    PRE[preflight]
    DET[detector]
    PLN[planner]
    VIS[visualiser]
    GEN[generator<br/>Jinja2]
    VAL[validator]
    SHP[shipper]
    WCH[watcher / healer]
    TOK[tokens meter]
    GRD[guards<br/>allow-list, redaction]
    CC[copilot_client]
    RUN[runner<br/>subprocess wrapper]
    CLI --> PRE --> DET --> PLN --> VIS --> GEN --> VAL --> SHP --> WCH
    PLN --> CC
    WCH --> CC
    CC --> RUN
    SHP --> RUN
    WCH --> RUN
    VAL --> RUN
    TOK -.-> CLI
    GRD -.-> SHP
    GRD -.-> WCH
  end

  Repo[(Target repo<br/>working tree)]
  DET -- "read manifests (no LLM)" --> Repo
  Art[(.shipit/ artifacts<br/>profile, spec, logs, usage)]

  subgraph Copilot["Copilot CLI (copilot.exe -p)"]
    A1[agent: pipeline-architect<br/>tools: skill only]
    A2[agent: ci-fixer<br/>tools: view grep glob skill]
    SK[skills: python-ci / node-ci]
    A1 --- SK
    A2 --- SK
  end

  CC -- "prompt = profile JSON<br/>--add-dir ShipIt assets" --> A1
  A1 -- "stdout: SPEC + PR blocks" --> CC
  CC -- "prompt = failure log + allowed paths" --> A2
  A2 -- "stdout: DIAGNOSIS + FILE blocks" --> CC

  VAL -- "actionlint -format json" --> AL[[actionlint]]
  SHP -- "git switch -c / add / commit / push" --> Git[[git]]
  SHP -- "gh pr create --body-file" --> GH[[gh CLI]]
  WCH -- "gh run list/view --json, --log-failed,<br/>gh pr comment" --> GH
  Git --> Remote[(GitHub remote)]
  GH --> Remote
  Remote --> GA[[GitHub Actions run]]
  GA -- "status, logs" --> GH
  GEN -- ".github/workflows/ci.yml" --> Repo
  CLI --> Art
```

**Data passed between components**

| From → To | Data | Format |
|---|---|---|
| detector → planner | `Profile` | JSON (`.shipit/project-profile.json`) |
| planner → Copilot | profile + instructions + skill name | prompt text (one `-p` argument) |
| Copilot → planner | spec + PR text | stdout marker blocks (§5.3) |
| planner → visualiser/generator | `Spec` | YAML (`.shipit/pipeline.spec.yaml`) |
| generator → validator | workflow text | `.github/workflows/ci.yml` |
| validator → shipper | `LintResult(ok=True)` | object |
| shipper → watcher | branch, head SHA, PR number | `ShipResult` |
| watcher → Copilot | truncated, redacted failure log, allowed paths, previous attempts | prompt text |
| Copilot → watcher | diagnosis + replacement files | stdout marker blocks |
| every Copilot call → tokens | usage JSON | `.shipit/usage-*.json` |

---

## 2. Repository structure (final)

```
shipit/
├─ README.md                         # quickstart, demo GIF/video link, safety model
├─ LICENSE
├─ pyproject.toml                    # package "shipit-ci", console script `shipit`, deps, pytest + ruff config
├─ .gitignore                        # .shipit/, __pycache__, .venv
├─ shipit.py                         # 3-line shim: `from shipit.cli import main` (run without installing)
├─ docs/
│  ├─ PLAN.md                        # phase 1
│  ├─ DESIGN.md                      # this file
│  └─ DEMO.md                        # 3-minute script, backup video notes, metrics table (written in T7)
├─ .github/
│  ├─ agents/
│  │  ├─ pipeline-architect.agent.md # planner agent (§5.1)
│  │  └─ ci-fixer.agent.md           # healer agent (§5.2)
│  ├─ skills/
│  │  ├─ python-ci/SKILL.md          # Python CI knowledge (§5.4)
│  │  └─ node-ci/SKILL.md            # Node/Next.js CI knowledge (§5.5)
│  ├─ copilot-instructions.md        # rules for developing ShipIt itself (ruff, tests, no allow-all)
│  └─ workflows/ci.yml               # ShipIt's own CI, generated by ShipIt (dogfood) in T6 if time
├─ src/shipit/
│  ├─ __init__.py                    # __version__
│  ├─ __main__.py                    # `python -m shipit`
│  ├─ cli.py                         # argparse, pipeline orchestration, exit codes
│  ├─ ui.py                          # rich console: step headers, spinners, panels, summary
│  ├─ errors.py                      # ShipItError hierarchy with exit codes + hints
│  ├─ models.py                      # pydantic models: Profile, Spec, Stage, PRText, Diagnosis, FixProposal, ...
│  ├─ config.py                      # constants: models, limits, allow-lists, paths, env overrides
│  ├─ runner.py                      # Runner: the ONLY place subprocess is called; fakeable in tests
│  ├─ preflight.py                   # checks for git/gh/actionlint/copilot/auth/branch/clean tree
│  ├─ detector.py                    # repo scan -> Profile (no LLM, no network)
│  ├─ copilot_client.py              # build + run `copilot -p`, parse marker blocks, usage file
│  ├─ planner.py                     # Profile -> (Spec, PRText); retry-once; rules-based fallback
│  ├─ rules_planner.py               # deterministic Profile -> Spec (offline / fallback planner)
│  ├─ visualiser.py                  # Spec -> Mermaid, ASCII layers, preview .md/.html
│  ├─ generator.py                   # Spec + Profile -> workflow YAML via Jinja2
│  ├─ validator.py                   # actionlint + static safety checks on workflow text
│  ├─ guards.py                      # branch guard, path allow-list, patch checks, secret redaction
│  ├─ shipper.py                     # branch, commit, push, gh pr create
│  ├─ watcher.py                     # find run, poll, fetch logs, heal loop, diagnosis comment
│  ├─ rules_fixer.py                 # offline healer: known-pattern fixes (ModuleNotFoundError ...)
│  ├─ tokens.py                      # estimator, whole-repo baseline, usage parsing, report text
│  ├─ assets.py                      # locate ShipIt's `.github/` assets dir (repo checkout or installed package)
│  ├─ templates/
│  │  ├─ ci.yml.j2                   # workflow skeleton; loops over stages
│  │  ├─ _setup_python.yml.j2        # checkout + setup-python + cache + install
│  │  ├─ _setup_node.yml.j2          # checkout + setup-node + cache + install (+ .next/cache)
│  │  ├─ pr_body.md.j2               # PR description
│  │  ├─ pr_comment_giveup.md.j2     # diagnosis comment after attempts are exhausted
│  │  ├─ pipeline.md.j2              # preview markdown (Mermaid + table)
│  │  └─ preview.html.j2             # standalone HTML preview (mermaid.js from CDN)
│  └─ schemas/                       # generated by `python -m shipit.models` from the pydantic models
│     ├─ project-profile.schema.json
│     └─ pipeline-spec.schema.json
├─ tests/
│  ├─ conftest.py                    # FakeRunner, tmp repo builders
│  ├─ fixtures/repos/                # tiny fixture repos (py_pip, py_requires311, node_next_npm, node_pnpm, polyglot, empty)
│  ├─ golden/                        # expected ci.yml per fixture + sample Copilot outputs (good, malformed, chatty)
│  ├─ test_detector.py
│  ├─ test_models_spec.py            # spec validation rules
│  ├─ test_visualiser.py
│  ├─ test_generator.py              # golden files (+ actionlint when installed)
│  ├─ test_validator.py
│  ├─ test_copilot_parse.py          # marker parsing, malformed responses
│  ├─ test_planner.py                # retry-once logic with FakeRunner
│  ├─ test_guards.py                 # allow-list, main refusal, redaction, patch checks
│  ├─ test_shipper.py                # exact git/gh command sequences with FakeRunner
│  └─ test_watcher.py                # heal state machine: success, cap at 3, app-code flag, infra-flaky
├─ spikes/                           # throwaway (see spikes/README.md)
└─ demo/                             # NOT part of the package: specs and seed scripts for the 3 demo repos (§13)
   ├─ README.md
   └─ make_demo_repos.py             # writes the three repos' files to a temp dir (run once, then push)
```

Source of truth for agents and skills: `spikes/assets/.github/**` until copied verbatim to the repo-root `.github/` in T3.

> **Update (SPEC K5):** the repo-root `.github/` now also holds the build-time CI Squad agents (`ci-lead`, `stack-analyst`, `ci-engineer`, `test-engineer`, `code-reviewer`, `shipper`, `scribe`), plus `AGENTS.md`, `.squad/` and `docs/{SPEC,AGENTS-GUIDE}.md`. They are development tooling, not part of the shipped product. The only agents the ShipIt runtime calls are `pipeline-architect` and `ci-fixer`; `assets.py` must expose only those two (and the two skills) to `copilot --add-dir`.

---

## 3. Module interfaces

Conventions: all paths are `pathlib.Path`; all models are pydantic v2 (`models.py`); every external command goes through `runner.Runner` (never call `subprocess` elsewhere). Docstrings only; no bodies.

### 3.0 errors.py
```python
class ShipItError(Exception):
    exit_code: int = 1
    hint: str | None = None          # one-line "what to do"

class PreflightError(ShipItError):        exit_code = 2
class UnsupportedRepoError(ShipItError):  exit_code = 4   # no manifest, polyglot, unsupported package manager
class CopilotUnavailableError(ShipItError): exit_code = 2 # exe missing / not authorised / policy
class CopilotTimeoutError(ShipItError):   exit_code = 1
class CopilotOutputError(ShipItError):    exit_code = 1   # malformed after retry
class SpecError(ShipItError):             exit_code = 1   # spec fails validation after retry
class GenerationError(ShipItError):       exit_code = 1
class WorkflowInvalidError(ShipItError):  exit_code = 1   # actionlint findings on generated YAML
class GuardError(ShipItError):            exit_code = 1   # tried to touch main / forbidden path
class GitError(ShipItError):              exit_code = 1
class GitHubError(ShipItError):           exit_code = 1   # gh failed (auth, scope, no remote)
class CiStillRedError(ShipItError):       exit_code = 3   # attempts exhausted; diagnosis posted
```

### 3.1 runner.py
```python
@dataclass(frozen=True)
class CmdResult:
    args: list[str]; returncode: int; stdout: str; stderr: str; duration_s: float

class Runner:
    def run(self, args: Sequence[str], *, cwd: Path | None = None, timeout: float = 60,
            check: bool = False, env_extra: Mapping[str, str] | None = None) -> CmdResult:
        """Run a command WITHOUT a shell (list args, utf-8, errors='replace').
        Logs argv (secrets masked) to .shipit/logs/shipit.log. Raises FileNotFoundError->ShipItError
        subclass chosen by caller; raises subprocess.TimeoutExpired as CopilotTimeoutError/GitError by caller
        when check=True semantics are wanted, returncode!=0 raises GitError/GitHubError via wrappers."""

class FakeRunner(Runner): ...   # tests only: scripted responses keyed by argv prefix
```

### 3.2 preflight.py
```python
@dataclass
class PreflightReport:
    ok: bool; checks: list[tuple[str, bool, str]]     # (name, passed, detail/hint)
    ai_available: bool; repo_root: Path; default_branch: str; current_branch: str; gh_user: str | None

def run_preflight(repo: Path, runner: Runner, *, need_github: bool, need_ai: bool,
                  allow_dirty: bool = False) -> PreflightReport:
    """Checks, in order: repo is a git work tree; `git status --porcelain` clean (ignoring .shipit/);
    remote `origin` exists and is github.com; `gh auth status` ok and token has `repo` + `workflow` scopes;
    `actionlint -version`; copilot exe resolvable AND a 1-token liveness call `copilot -p "ok" -s` succeeds
    (cached 10 min in .shipit/state.json); current branch is not the default branch is NOT required.
    Raises PreflightError listing every failed check with its fix hint.
    External: git rev-parse/status/remote, gh auth status, gh repo view --json defaultBranchRef,
    actionlint -version, copilot -p."""
```

### 3.3 detector.py (no LLM, no network)
```python
def detect(repo: Path, *, stack_override: Literal["python", "node"] | None = None) -> Profile:
    """Scan manifests/lockfiles/version files/tests/Dockerfile/workflows/secret references and build a Profile.
    Reads at most 300 files, each <=100 KB. Rules in §4.3.
    Raises UnsupportedRepoError: no python/node manifest; both stacks found and no override (monorepo-ish);
    package manager not in {pip, npm}; multiple package.json (workspaces)."""

def resolve_language_version(repo: Path, stack: str) -> tuple[str | None, str | None]:
    """Return (version, source_file). Python: .python-version > pyproject requires-python (lower bound) > runtime.txt > None.
    Node: .nvmrc > .node-version > package.json engines.node (first major) > None."""

def detect_commands(repo: Path, stack: str, pm: str) -> dict[str, str | None]:
    """Keys lint/test/typecheck/build. Python: ruff|flake8 -> 'ruff check .'/'flake8'; pytest -> 'pytest -q';
    mypy -> 'mypy .'. Node: package.json scripts lint/test/build/typecheck -> 'npm run <x>' ('npm test' for test)."""

def find_required_secrets(repo: Path) -> list[SecretRef]:
    """Names only (never values) from os.environ[...]/os.getenv(...)/process.env.X/.env.example keys/workflow
    `secrets.X`. Excludes well-known non-secrets (PATH, HOME, PORT, NODE_ENV, CI, ...)."""
```

### 3.4 copilot_client.py
```python
@dataclass(frozen=True)
class AgentCall:
    agent: str; prompt: str; available_tools: list[str]; allow_tools: list[str] = ()
    deny_tools: list[str] = (); model: str | None = None; timeout_s: int = 180
    label: str = "plan"                       # used for .shipit/usage-<label>.json and prompts/<label>.txt

@dataclass
class CopilotResult:
    text: str; usage: UsageRecord; duration_s: float; model: str | None; returncode: int

def resolve_copilot_exe() -> Path:
    """Windows: <dirname(which('copilot'))>/node_modules/@github/copilot/node_modules/@github/copilot-win32-x64/copilot.exe
    (also glob copilot-*-*/copilot.exe). Else shutil.which('copilot'). Env override SHIPIT_COPILOT_EXE.
    Raises CopilotUnavailableError."""

class CopilotClient:
    def __init__(self, runner: Runner, repo: Path, assets_root: Path, artifacts: Path): ...
    def run(self, call: AgentCall) -> CopilotResult:
        """Build argv per §5.6, save prompt+response under .shipit/, run with timeout, read the usage file.
        If the model is rejected ("is not available") retry once without --model.
        Non-zero exit with 'No such agent' -> CopilotUnavailableError(hint: assets path).
        Exit 0 does NOT prove success (denials still exit 0): callers must parse/verify the output."""

def extract_block(text: str, name: str) -> str | None:
    """Return content between '=====BEGIN {name}=====' and '=====END {name}=====' (first match), stripped; else None."""

def extract_files(text: str) -> dict[str, str]:
    """Parse '=====BEGIN FILE path=<p>=====' ... '=====END FILE=====' blocks -> {path: content}.
    Raises CopilotOutputError on duplicate paths, absolute paths, '..' segments or backslashes."""
```

### 3.5 planner.py
```python
class PlanResult(NamedTuple):
    spec: Spec; pr: PRText; usage: UsageRecord | None; source: Literal["copilot", "rules"]; payload_tokens: int

def plan(profile: Profile, client: CopilotClient | None, *, offline: bool = False,
         model: str | None = None) -> PlanResult:
    """offline=True or client is None -> rules_planner (source='rules', usage None).
    Otherwise: call pipeline-architect (§5.6). Parse -> yaml.safe_load -> Spec.model_validate -> semantic_check.
    On any failure: ONE retry whose prompt appends the exact error and the previous response (<=2k chars).
    Second failure: raise SpecError (cli then offers: rerun with --offline-agent). If Copilot itself is unavailable
    (CopilotUnavailableError) the CLI auto-falls back to rules with a yellow warning."""

def build_plan_prompt(profile: Profile, retry_error: str | None = None, previous: str | None = None) -> str:
    """Pure function (unit-tested). Embeds the profile JSON (compact), the skill to load, and the contract reminder."""

def semantic_check(spec: Spec, profile: Profile) -> list[str]:
    """Rules in §4.5 that need the profile (command provenance, stage-kind support). Returns error strings; empty = ok."""

def parse_plan_response(text: str) -> tuple[Spec, PRText]:
    """extract_block SPEC/PR; raises CopilotOutputError('missing SPEC block') etc."""
```

### 3.6 rules_planner.py
```python
def rules_plan(profile: Profile) -> tuple[Spec, PRText]:
    """Deterministic planner mirroring the skills: stages from profile.commands, lint/test parallel,
    build needs lint+test, docker needs all, python matrix on test only. PR text from a template.
    Used for --offline-agent and as the automatic fallback. Never raises for supported profiles."""
```

### 3.7 visualiser.py
```python
def stage_levels(spec: Spec) -> list[list[str]]:
    """Topological layers (stage ids); raises SpecError on cycle/unknown id (defence in depth)."""

def to_mermaid(spec: Spec) -> str:
    """'flowchart LR' with one node per stage (label '<name><br/><command>'), edges from needs.
    Node ids are the stage ids with '-' replaced by '_'. Stable ordering (declaration order)."""

def render_terminal(spec: Spec) -> RenderableType:
    """rich Panel: ASCII layers e.g.  [lint]──┐ / [test]──┴─► [build]  plus the Mermaid source dimmed below."""

def write_preview(spec: Spec, profile: Profile, out_dir: Path) -> tuple[Path, Path]:
    """Writes .shipit/pipeline.md (```mermaid fence + stage table) and .shipit/pipeline.html (mermaid.js CDN)."""
```

### 3.8 generator.py
```python
def render_workflow(spec: Spec, profile: Profile) -> str:
    """Jinja2 (StrictUndefined, autoescape off, trim_blocks). Mapping rules in §6.
    Raises GenerationError on unsupported stack/package manager/kind."""

def workflow_path(repo: Path, profile: Profile) -> Path:
    """.github/workflows/ci.yml, or shipit-ci.yml when ci.yml already exists (never overwrite)."""

def write_workflow(repo: Path, text: str, profile: Profile) -> Path: ...
```

### 3.9 validator.py
```python
class LintFinding(BaseModel):
    kind: str; message: str; line: int; column: int; snippet: str

class LintResult(BaseModel):
    ok: bool; findings: list[LintFinding]; actionlint_version: str

def run_actionlint(path: Path, runner: Runner) -> LintResult:
    """`actionlint -no-color -format '{{json .}}' <path>`. Exit 0 -> ok; exit 1 -> parse findings JSON;
    other exit / not found -> PreflightError('install actionlint')."""

def static_safety_check(text: str) -> list[str]:
    """YAML parse + rules: no 'pull_request_target', no 'permissions: write-all', no 'continue-on-error: true',
    no '|| true', no 'curl|wget' piped to a shell, no literal secrets (regexes), 'permissions' block present."""

def validate_workflow(path: Path, runner: Runner) -> LintResult:
    """static_safety_check + run_actionlint. Raises WorkflowInvalidError with a formatted report if either fails."""
```

### 3.10 guards.py
```python
FORBIDDEN_BRANCHES = {"main", "master"}   # plus the repo's default branch at runtime

def assert_safe_push(branch: str, default_branch: str) -> None:
    """GuardError unless branch startswith 'shipit/' and != default_branch and not in FORBIDDEN_BRANCHES."""

def is_path_allowed(rel_path: str, allow: Sequence[str] = FIX_ALLOWLIST) -> bool:
    """Normalise (posix, no '..', not absolute); fnmatch against allow-list (§7.2); deny if under tests/, src/, app/, lib/ ...
    (anything not matching the allow-list is denied by default)."""

def check_patch(repo: Path, files: dict[str, str]) -> PatchVerdict:
    """Per-file and global checks (§7.2): allow-list, <=3 files, new content non-empty and >=50% of old size,
    changed lines <=200, forbidden patterns in workflow edits, package.json only dependencies/devDependencies/
    scripts/engines changed, JSON/YAML/TOML parse OK. Returns PatchVerdict(allowed: dict, rejected: list[(path, reason)],
    touches_app_code: bool)."""

def redact(text: str, extra_secret_names: Sequence[str] = ()) -> str:
    """Mask ghp_/gho_/github_pat_ tokens, AKIA keys, 'Bearer x', 'password=...', private-key blocks,
    and values of env vars whose names look secret."""
```

### 3.11 shipper.py
```python
class ShipResult(BaseModel):
    branch: str; commit_sha: str; pr_url: str; pr_number: int; base: str; workflow_file: str

def branch_name(now: datetime | None = None) -> str:           # 'shipit/add-ci-20261201-103015'
def commit_message(pr: PRText, co_author: bool = True) -> str: # §8.2
def build_pr_body(profile: Profile, spec: Spec, pr: PRText, mermaid: str, tokens: TokenReport | None) -> str:
    """Render pr_body.md.j2 (§8.3)."""

def ship(repo: Path, profile: Profile, spec: Spec, pr: PRText, workflow_file: Path, mermaid: str,
         tokens: TokenReport | None, runner: Runner, default_branch: str, *, dry_run: bool = False) -> ShipResult:
    """Exact commands in §8.4. Re-checks: tree clean except the generated file, only that file staged,
    assert_safe_push. dry_run=True prints the planned commands and returns without running git/gh.
    Raises GuardError, GitError, GitHubError (auth/scope: hint 'gh auth refresh -s workflow')."""

def commit_and_push_fix(repo: Path, branch: str, default_branch: str, paths: list[str], subject: str,
                        body: str, runner: Runner) -> str:
    """git add -- <paths>; commit -F; push; returns new HEAD sha. Same guards."""
```

### 3.12 watcher.py
```python
class RunInfo(BaseModel):
    run_id: int; head_sha: str; status: str; conclusion: str | None; url: str; jobs: list[JobInfo]

def find_run(branch: str, head_sha: str, runner: Runner, *, timeout_s: int = 120, poll_s: int = 5) -> RunInfo:
    """gh run list --branch <b> --json databaseId,headSha,status,conclusion,event,url --limit 10 until a run with
    head_sha appears. GitHubError('no workflow run started') on timeout (hint: Actions disabled? workflow file invalid?)."""

def wait_for_run(run_id: int, runner: Runner, on_update: Callable[[RunInfo], None], *, timeout_s: int = 900,
                 poll_s: int = 5) -> RunInfo:
    """Poll `gh run view <id> --json status,conclusion,jobs,url`; calls on_update for the live display."""

def fetch_failure_log(run_id: int, runner: Runner, *, max_lines_per_job: int = 150, max_chars: int = 12000) -> str:
    """`gh run view <id> --log-failed`; strip ANSI and timestamps; keep the LAST n lines per failing job;
    redact(); hard cap."""

def propose_fix(ctx: HealContext, client: CopilotClient | None) -> FixProposal:
    """attempt 1: haiku, attempts 2-3: sonnet. client None -> rules_fixer. Parses DIAGNOSIS + FILE blocks (one retry
    on malformed output)."""

def heal(ctx: HealContext, runner: Runner, client: CopilotClient | None, ui: UI) -> HealOutcome:
    """State machine in §7. max attempts = min(args.max_heal, 3). Returns HealOutcome(green: bool, attempts: int,
    fixes: list[AppliedFix], last_diagnosis: Diagnosis | None, run_url: str)."""

def post_giveup_comment(pr_number: int, outcome: HealOutcome, runner: Runner, artifacts: Path) -> None:
    """Render pr_comment_giveup.md.j2 from the last Diagnosis, `gh pr comment <n> --body-file`."""
```

### 3.13 rules_fixer.py
```python
def rules_fix(log: str, repo: Path, profile: Profile) -> FixProposal:
    """Offline healer for the demo failure classes: `No module named 'x'` -> append mapped PyPI name to the dependency
    file the install command reads; `pytest: command not found` -> add pytest to requirements-dev.txt. Else fixable=False."""
```

### 3.14 tokens.py
```python
def estimate_tokens(text: str) -> int:             # ceil(len(text) / 4)
def whole_repo_baseline(repo: Path, runner: Runner) -> RepoBaseline:
    """`git ls-files`; include text files <=1 MB; EXCLUDE lockfiles (package-lock.json, poetry.lock, ...), images, .shipit/.
    Returns files, chars, est_tokens."""
class UsageRecord(BaseModel): label: str; model: str; calls: int; input_tokens: int; output_tokens: int; cache_read_tokens: int
def parse_usage_file(path: Path, label: str) -> UsageRecord:  # modelMetrics.<model>.usage + requests.count; sums models
class TokenReport(BaseModel):
    baseline_tokens: int; baseline_files: int; payload_tokens: int; usages: list[UsageRecord]
    @property saved_pct: float; billed_in: int; billed_out: int
def build_report(baseline: RepoBaseline, payload_tokens: int, usages: list[UsageRecord]) -> TokenReport
def format_report(r: TokenReport) -> list[str]:    # exact lines in §9
```

### 3.15 ui.py and cli.py
```python
class UI:
    def step(self, n: int, total: int, title: str) -> ContextManager[StepHandle]:
        """Header '[n/total] Title' + spinner; StepHandle.ok(msg) / .warn(msg) / .fail(msg) print ✔/⚠/✖ lines."""
    def panel(self, renderable, title: str) -> None
    def confirm(self, question: str, default: bool = True) -> bool    # honours --yes / non-TTY
    def summary(self, rows: list[tuple[str, str]]) -> None

def build_parser() -> argparse.ArgumentParser: ...
def main(argv: Sequence[str] | None = None) -> int:
    """Entry point. Catches ShipItError -> prints '✖ <message>' + hint, returns exc.exit_code;
    KeyboardInterrupt -> 130; any other exception -> exit 1 with log path."""
def run_pipeline(args: argparse.Namespace, ui: UI, runner: Runner) -> int:
    """Steps 0..7 (§10). Writes .shipit/state.json after each step."""
```

### 3.16 assets.py
```python
def assets_root() -> Path:
    """Directory that contains `.github/agents` and `.github/skills`: the checkout root (dev/editable install) or
    <package>/assets (wheel built with hatch force-include of ../.github). Raises PreflightError if missing."""
```

### 3.17 Models (models.py) — field summary
`Profile`, `Spec`, `Stage`, `Runtime`, `Triggers`, `SecretRef`, `PRText`, `Diagnosis`, `FixProposal(diagnosis, files: dict[str,str], touches_app_code, suggested_app_change)`, `HealContext`, `HealOutcome`, `AppliedFix`, `JobInfo`. Full schemas in §4.

---

## 4. Final schemas

Implemented as **pydantic v2 models** in `models.py` (`extra="forbid"`); JSON Schema files are generated from them (`python -m shipit.models`) and used in tests and docs. The agents see the schema as text in their instructions (§5.1).

### 4.1 `project-profile.json` (`schema: shipit.profile/v1`)

| Field | Type | Rules |
|---|---|---|
| `schema` | const `"shipit.profile/v1"` | |
| `repo_name` | str | folder name or git remote name |
| `default_branch` | str | from `gh repo view`; detector default `"main"` |
| `stack` | `"python" \| "node"` | exactly one |
| `framework` | `fastapi\|flask\|django\|nextjs\|react\|express\|none` | first match in dependency files |
| `language` | `{name, version: str\|null, version_source: str\|null}` | version is major.minor (py) or major (node) |
| `package_manager` | `pip\|poetry\|uv\|npm\|pnpm\|yarn` | MUST supports `pip`, `npm` only (§0 C9) |
| `lockfile` | str\|null | `package-lock.json`, `poetry.lock`, … |
| `dependency_files` | list[str] | files that key the cache (existing files only) |
| `install_cmd` | str | pip: `python -m pip install -r <each requirements*.txt>`; npm: `npm ci` (lockfile) or `npm install` (no lockfile + warning) |
| `commands` | `{lint,test,typecheck,build: str\|null}` | each command passes `COMMAND_RE` (§4.5) |
| `tools_detected` | list[str] | sorted, e.g. `["fastapi","pytest","ruff"]` |
| `test_dirs` | list[str] | |
| `has_dockerfile` | bool | |
| `existing_workflows` | list[str] | paths under `.github/workflows/` |
| `required_secrets` | list[`{name, source}`] | names only; source = relative file |
| `warnings` | list[str] | e.g. "no tests found" |

Size budget: ≤ 1.5 KB serialised (compact JSON); asserted in a test.

#### Example A — Python (`demo-py-fastapi`)
```json
{
  "schema": "shipit.profile/v1",
  "repo_name": "demo-py-fastapi",
  "default_branch": "main",
  "stack": "python",
  "framework": "fastapi",
  "language": {"name": "python", "version": "3.11", "version_source": ".python-version"},
  "package_manager": "pip",
  "lockfile": null,
  "dependency_files": ["requirements.txt", "requirements-dev.txt"],
  "install_cmd": "python -m pip install -r requirements.txt -r requirements-dev.txt",
  "commands": {"lint": "ruff check .", "test": "pytest -q", "typecheck": null, "build": null},
  "tools_detected": ["fastapi", "pytest", "ruff"],
  "test_dirs": ["tests"],
  "has_dockerfile": false,
  "existing_workflows": [],
  "required_secrets": [],
  "warnings": []
}
```

#### Example B — Next.js (`demo-next-app`)
```json
{
  "schema": "shipit.profile/v1",
  "repo_name": "demo-next-app",
  "default_branch": "main",
  "stack": "node",
  "framework": "nextjs",
  "language": {"name": "node", "version": "20", "version_source": ".nvmrc"},
  "package_manager": "npm",
  "lockfile": "package-lock.json",
  "dependency_files": ["package.json", "package-lock.json"],
  "install_cmd": "npm ci",
  "commands": {"lint": "npm run lint", "test": "npm test", "typecheck": null, "build": "npm run build"},
  "tools_detected": ["eslint", "jest", "next"],
  "test_dirs": ["lib"],
  "has_dockerfile": false,
  "existing_workflows": [],
  "required_secrets": [],
  "warnings": []
}
```

### 4.2 `pipeline.spec.yaml` (`schema: shipit.pipeline/v1`)

| Field | Type | Rules |
|---|---|---|
| `schema` | const `"shipit.pipeline/v1"` | |
| `name` | str | workflow name, default `CI`; `^[A-Za-z0-9 _-]{1,40}$` |
| `triggers.push_branches` | list[str] | non-empty; default `[profile.default_branch]` |
| `triggers.pull_request_branches` | list[str] | non-empty |
| `runtime.stack` | `python\|node` | must equal `profile.stack` |
| `runtime.language_versions` | list[str] | 1–3 items; python `^3\.(9\|1[0-3])$`, node `^(18\|20\|22)$` |
| `runtime.package_manager` | enum | must equal `profile.package_manager` |
| `runtime.cache` | `pip\|npm` (MUST) | must equal package manager |
| `runtime.install_cmd` | str | must equal `profile.install_cmd` |
| `secrets_required` | list[str] | subset of `profile.required_secrets[].name`; `^[A-Z][A-Z0-9_]*$` |
| `stages` | list[Stage], 1–8 | |
| `rationale` | str | ≤ 400 chars |

`Stage`: `id` (`^[a-z][a-z0-9-]{0,30}$`, unique), `name` (≤ 30), `kind` (`lint\|typecheck\|test\|build\|docker`), `needs` (list of stage ids), `matrix` (bool), `commands` (1–3 strings), `description` (≤ 120).

### 4.3 Detector rules (summary)

| Item | Rule |
|---|---|
| Stack | `package.json` ⇒ node; any of `requirements*.txt`, `pyproject.toml`, `setup.py`, `Pipfile` ⇒ python. Both ⇒ UnsupportedRepoError unless `--stack` |
| Python package manager | `poetry.lock`/`[tool.poetry]` ⇒ poetry; `uv.lock` ⇒ uv; else pip |
| Node package manager | `package-lock.json` ⇒ npm; `pnpm-lock.yaml` ⇒ pnpm; `yarn.lock` ⇒ yarn; none ⇒ npm + warning |
| Framework | dependency names: `fastapi`, `flask`, `django`; `next` ⇒ nextjs; `react`; `express` |
| Python tools | names in requirements*/pyproject: `ruff`, `flake8`, `pytest`, `mypy`; configs `ruff.toml`, `pytest.ini` |
| Test dirs | `tests/`, `test/`, `__tests__/`, `*.test.*` / `test_*.py` parent dirs (max 3) |
| Next.js | `next` in dependencies |
| Secrets | regexes on ≤ 300 files; names only; exclude `{PATH, HOME, PORT, HOST, NODE_ENV, CI, PWD, USER, DEBUG, LOG_LEVEL}` |
| Workspaces | `workspaces` key in package.json ⇒ UnsupportedRepoError (monorepo out of scope) |

### 4.4 Spec examples

#### Example A — Python spec (what the planner returns for profile A)
```yaml
schema: shipit.pipeline/v1
name: CI
triggers:
  push_branches: [main]
  pull_request_branches: [main]
runtime:
  stack: python
  language_versions: ["3.11", "3.12"]
  package_manager: pip
  cache: pip
  install_cmd: "python -m pip install -r requirements.txt -r requirements-dev.txt"
secrets_required: []
stages:
  - id: lint
    name: Lint
    kind: lint
    needs: []
    matrix: false
    commands: ["ruff check ."]
    description: Static analysis with ruff.
  - id: test
    name: Test
    kind: test
    needs: []
    matrix: true
    commands: ["pytest -q"]
    description: Run pytest on each configured Python version.
rationale: "Lint and test are independent and run in parallel; tests run on 3.11 and 3.12 because requires-python is unset."
```
```mermaid
flowchart LR
  lint["Lint<br/>ruff check ."]
  test["Test<br/>pytest -q"]
```
(Two independent nodes. With a Dockerfile the planner adds `docker` with `needs: [lint, test]`.)

#### Example B — Next.js spec
```yaml
schema: shipit.pipeline/v1
name: CI
triggers:
  push_branches: [main]
  pull_request_branches: [main]
runtime:
  stack: node
  language_versions: ["20"]
  package_manager: npm
  cache: npm
  install_cmd: "npm ci"
secrets_required: []
stages:
  - id: lint
    name: Lint
    kind: lint
    needs: []
    matrix: false
    commands: ["npm run lint"]
    description: next lint (ESLint).
  - id: test
    name: Test
    kind: test
    needs: []
    matrix: false
    commands: ["npm test"]
    description: Jest unit tests.
  - id: build
    name: Build
    kind: build
    needs: [lint, test]
    matrix: false
    commands: ["npm run build"]
    description: next build with .next/cache restored.
rationale: "Lint and tests run in parallel; the production build only runs when both pass."
```
```mermaid
flowchart LR
  lint["Lint<br/>npm run lint"] --> build["Build<br/>npm run build"]
  test["Test<br/>npm test"] --> build
```

### 4.5 Validation rules (enforced in code, in this order)

1. **Marker/YAML level:** exactly one SPEC block; `yaml.safe_load` returns a mapping.
2. **Model level (pydantic):** types, enums, regexes and bounds from §4.2; `extra="forbid"`.
3. **Graph level:** stage ids unique; every `needs` id exists; no self-edge; acyclic (Kahn); ≤ 8 stages.
4. **Semantic level (`semantic_check`, needs the profile):**
   - `runtime.stack / package_manager / install_cmd` equal the profile's.
   - Every command is **either** a value of `profile.commands` **or** exactly the docker command `docker build -t shipit-ci:test .` (only if `profile.has_dockerfile`).
   - Command regex `COMMAND_RE = ^[A-Za-z0-9_./:= @+-]+( [A-Za-z0-9_./:= @+-]+)*$` (no `; | & > < $ ( ) \` quotes, newlines).
   - Stage kind support: `lint` needs `commands.lint`; `test` needs `commands.test`; `build` needs `commands.build`; `typecheck` needs `commands.typecheck`; `docker` needs `has_dockerfile`.
   - Matrix only on `kind: test` for python, none for node unless `engines` lists several.
   - `secrets_required` ⊆ profile secrets.
   - `triggers` branches contain the default branch.
5. Errors are returned as a flat list of strings (`"stages[1].commands[0]: 'pytest -q && rm -rf /' is not an allowed command"`) so they can be sent back verbatim in the retry prompt.

---

## 5. Copilot integration

### 5.0 Principles
- Agents are **read-only** and return text; ShipIt validates and applies everything (agents never run git, gh or write files).
- No `--allow-all*` anywhere. Tool surface is cut at two levels: `--available-tools` (the model cannot even see other tools) and agent frontmatter `tools`. Extra `--deny-tool` rules are belt and braces (deny beats allow).
- `--no-custom-instructions`: the target repo's `AGENTS.md`/instructions are untrusted input and are not loaded (also cuts tokens).
- Failure logs and repo files are **untrusted** (prompt injection). Mitigation is structural: agents have no write/exec tools, and the output passes `check_patch` + actionlint + `static_safety_check`.

### 5.1 `.github/agents/pipeline-architect.agent.md` (draft; used in spike S4)
````markdown
---
name: pipeline-architect
description: Turns a ShipIt project profile into a CI pipeline spec (stage DAG) plus commit/PR text. Read-only; never writes files.
tools: ["skill"]
---
# Role
You are **pipeline-architect**, a CI/CD planner. You receive a small JSON *project profile* in the user prompt. You design the CI pipeline as a DAG of stages and return it in the exact output contract below. You do not write files, run commands, or read the repository: everything you need is in the profile and in the stack skill.

# Procedure
1. Load the stack skill named in the prompt (`python-ci` or `node-ci`) with the `skill` tool and follow it.
2. Choose stages ONLY from what the profile supports:
   - `lint` if `commands.lint` is set; `typecheck` if `commands.typecheck` is set; `test` if `commands.test` is set; `build` if `commands.build` is set; `docker` only if `has_dockerfile` is true.
   - If no tests exist, omit `test` and add a warning line in `rationale`. Never invent tools the profile does not list.
3. Wire `needs` so independent stages run in parallel (e.g. `lint` and `test` both have `needs: []`; `build` needs both). Keep the DAG acyclic and as parallel as sensible.
4. Every command in a stage must be copied verbatim from `profile.commands` (or be exactly `docker build -t shipit-ci:test .` for the `docker` stage). Never use pipes, `;`, `&&`, redirects, `curl`, `sudo`, or secrets.
5. List secrets in `secrets_required` by NAME only (copy from `profile.required_secrets`). Never create or invent values.
6. Do not choose `runs-on`, action versions or YAML syntax: ShipIt's templates own those.

# Output contract (strict)
Reply with EXACTLY these two blocks and nothing else (no prose, no code fences):

=====BEGIN SPEC=====
<YAML conforming to shipit.pipeline/v1; see schema below>
=====END SPEC=====
=====BEGIN PR=====
{"commit_subject": "ci: ...", "pr_title": "ci: ...", "pr_summary": "2-4 sentences, markdown allowed, explain choices"}
=====END PR=====

`commit_subject` is a Conventional Commit (`ci: ...`, imperative, max 72 chars).

# Spec schema (shipit.pipeline/v1)
```yaml
schema: shipit.pipeline/v1
name: CI
triggers:
  push_branches: [main]            # use profile.default_branch
  pull_request_branches: [main]
runtime:
  stack: python | node
  language_versions: ["3.11"]      # from the skill's version rule
  package_manager: pip | poetry | uv | npm | pnpm | yarn
  cache: pip | poetry | uv | npm | pnpm | yarn
  install_cmd: "<profile.install_cmd>"
secrets_required: []
stages:
  - id: lint                       # ^[a-z][a-z0-9-]{0,30}$, unique
    name: Lint
    kind: lint | typecheck | test | build | docker
    needs: []
    matrix: false                  # true => run once per language_versions entry
    commands: ["<verbatim from profile>"]
    description: one line
rationale: "max 3 lines"
```
````

### 5.2 `.github/agents/ci-fixer.agent.md` (draft; used in spike S5)
````markdown
---
name: ci-fixer
description: Diagnoses a failed GitHub Actions run from failure logs and proposes minimal fixes to CI-related files only. Read-only; returns full replacement files in a strict contract.
tools: ["read", "search", "skill"]
---
# Role
You are **ci-fixer**. A CI run failed. You get a truncated failure log, the run's attempt number, the project profile, and the list of paths you are allowed to change. Find the root cause and propose the SMALLEST fix. You can read files in the repository (view/grep/glob) but you cannot write, run commands or use git: ShipIt applies your output after checking it.

# Procedure
1. Load the stack skill named in the prompt (`python-ci` or `node-ci`) with the `skill` tool; use its "Common CI failures" section.
2. Read the first real error in the log (ignore cascading noise). Open only the files you need (the workflow, the dependency file, the failing import/config).
3. Decide:
   - Fix is possible by editing ONLY allowed paths -> return the fixed files.
   - Fix requires changing application source (anything outside the allowed paths) -> DO NOT propose it as a FILE. Set `"touches_app_code": true` and describe the change in `suggested_app_change`. ShipIt will flag it to a human.
   - Failure is infra/flaky (network, runner outage, rate limit) -> `category: "infra-flaky"`, no files; ShipIt will re-run instead.
4. Never weaken CI to make it pass: do not delete tests, remove stages, add `continue-on-error`, `|| true`, skip flags, or lower lint rules unless the rule is clearly misconfigured, and then explain it.
5. Never print or request secrets. Never touch `.env*`.
6. If this is attempt 2 or 3, the previous fixes are listed; do not repeat them. Try a different root cause.

# Output contract (strict)
Reply with EXACTLY these blocks, no other prose, no code fences:

=====BEGIN DIAGNOSIS=====
{"category": "missing-dependency|version-mismatch|lint-config|test-failure|workflow-error|infra-flaky|unknown", "summary": "one sentence a human can read in a PR comment", "root_cause": "1-3 sentences", "fixable": true, "touches_app_code": false, "suggested_app_change": null, "confidence": "high|medium|low", "commit_subject": "fix(ci): ... (max 72 chars)"}
=====END DIAGNOSIS=====
=====BEGIN FILE path=<repo-relative path with forward slashes>=====
<the COMPLETE new content of that file>
=====END FILE=====

Zero to three FILE blocks. Each FILE block holds the whole file (not a diff). Only paths in the allowed list are accepted.
````

### 5.3 Output contract and parsing
- Markers are plain lines `=====BEGIN <NAME>=====` / `=====END <NAME>=====`. Parsing is regex-based and tolerant of text outside the blocks (the model sometimes adds a preface; `-s` returns only the final message).
- Planner: `SPEC` (YAML) + `PR` (JSON: `commit_subject`, `pr_title`, `pr_summary`). Fixer: `DIAGNOSIS` (JSON) + 0–3 `FILE path=...`.
- Malformed handling (both agents): see §5.7.

### 5.4 `.github/skills/python-ci/SKILL.md` (draft)
````markdown
---
name: python-ci
description: Best practices for Python CI on GitHub Actions (version matrix, pip/poetry/uv caching, ruff, pytest, mypy). Use when planning or fixing CI for a Python project (stack=python).
---
# Python CI rules (ShipIt)

## Versions
- Use `profile.language.version` (from `.python-version`, `pyproject.toml` `requires-python`, or `runtime.txt`) as the primary version.
- Matrix (`matrix: true` on the `test` stage only): primary version plus the next minor version if it is >= the `requires-python` lower bound and <= 3.13. Default when unknown: `["3.11", "3.12"]`.
- `lint`, `typecheck`, `build`, `docker` run on the primary version only (`matrix: false`).

## Caching
- `runtime.cache` = `pip` for pip/requirements.txt projects, `poetry` for poetry.lock, `uv` for uv.lock. The template wires it to `actions/setup-python` `cache:` using the dependency files from the profile.

## Stages and commands
- `lint`: `ruff check .` if ruff is detected; else `flake8` if detected; never both.
- `typecheck`: only if `mypy`/`pyright` is detected and configured; command from the profile.
- `test`: `pytest -q` (the profile command wins). Use `needs: []` so lint and test run in parallel.
- `build`: only for packages with a build backend (`python -m build`); skip for plain apps.
- `docker`: only if a Dockerfile exists; `needs` = every non-docker stage.

## Install
- Use `profile.install_cmd` verbatim. Dev tools (pytest, ruff) normally live in `requirements-dev.txt` or an extras group; the install command already includes them.

## Common CI failures (for fixing)
- `ModuleNotFoundError: No module named 'x'` -> the package is missing from requirements/pyproject. Map import name to PyPI name (`yaml` -> `PyYAML`, `PIL` -> `Pillow`, `cv2` -> `opencv-python`, `sklearn` -> `scikit-learn`) and add it to the dependency file the install command reads.
- `SyntaxError` on `match` or `X | Y` types -> the matrix Python version is too old; raise the version, do not rewrite app code.
- `ruff` complaining about formatting -> prefer adjusting lint config over editing application files; flag app-code edits for human review.
- `no tests ran` / exit code 5 -> tests path or `pytest.ini` misconfigured.
````

### 5.5 `.github/skills/node-ci/SKILL.md` (draft)
````markdown
---
name: node-ci
description: Best practices for Node.js / Next.js CI on GitHub Actions (npm/pnpm/yarn caching, Node version, next lint, jest, next build, .next/cache). Use when planning or fixing CI for a Node or Next.js project (stack=node).
---
# Node / Next.js CI rules (ShipIt)

## Versions
- Use `profile.language.version` (from `.nvmrc`, `.node-version`, or `package.json` `engines.node`); default `20`. Only LTS majors: 18, 20, 22.
- Matrix is off by default for Node apps (`matrix: false`); a single version is the demo-friendly default. Use a matrix only for libraries that declare multiple `engines` ranges.

## Caching
- `runtime.cache` = the package manager (`npm`, `pnpm`, `yarn`) via `actions/setup-node` built-in cache, keyed on the lockfile.
- For Next.js, the template also caches `.next/cache` in the `build` stage (key = lockfile hash + source hash).
- Install command: `npm ci` when `package-lock.json` exists (never `npm install` in CI); `pnpm install --frozen-lockfile`; `yarn install --frozen-lockfile`. Use `profile.install_cmd` verbatim.

## Stages and commands
- `lint`: `profile.commands.lint` (usually `npm run lint`, which runs `next lint` or `eslint .`).
- `typecheck`: only if a `tsc`/`typecheck` script exists.
- `test`: `profile.commands.test` (usually `npm test` -> jest/vitest). Use `needs: []` so lint and test run in parallel.
- `build`: `npm run build` (`next build`). `needs` = lint, typecheck (if any) and test.
- `docker`: only if a Dockerfile exists; `needs` = [build].

## Common CI failures (for fixing)
- `npm ci` fails: `package.json` and `package-lock.json` out of sync -> regenerate the lock file is NOT possible for the fixer; flag for human or fix the dependency spec in package.json.
- `Cannot find module 'x'` -> dependency missing in `package.json`; add it (use a caret version you are confident exists).
- `next lint` prompts for ESLint setup / `eslint` not found -> add `eslint` and `eslint-config-next` to devDependencies and a `.eslintrc.json`.
- Node version too old for the Next.js major (`Next.js requires Node >=18.17`) -> raise the Node version in the workflow.
- `jest: command not found` -> add `jest` to devDependencies.
````

### 5.6 Exact command lines

`<COPILOT>` = `resolve_copilot_exe()`. `<ASSETS>` = `assets_root()` (ShipIt checkout/package). `<REPO>` = target repo root. The prompt is one argv element (multi-line is fine with `copilot.exe`, spike S8). Executed by `Runner.run([...])` — no shell, so no quoting issues.

**Preflight liveness (cached 10 min):**
```
<COPILOT> -C <REPO> -p "Reply with the single word ok" -s --no-ask-user --no-custom-instructions --available-tools skill
```

**Plan (step 2):**
```
<COPILOT> -C <REPO> -p "<PLAN_PROMPT>" --agent pipeline-architect --add-dir <ASSETS>
  -s --no-ask-user --no-custom-instructions --available-tools skill
  --model claude-haiku-5.5 --max-ai-credits 20
  --usage-output-file <REPO>\.shipit\usage-plan.json
```
Allowed tools: `skill` (loads `python-ci`/`node-ci`). No `--allow-tool`, no write/shell. `PLAN_PROMPT`:
```
Plan the CI pipeline for this project. Load the skill `<python-ci|node-ci>` first.
PROJECT PROFILE:
<compact profile JSON>
Return only the output contract blocks.
```
(Retry appends: `YOUR PREVIOUS ANSWER FAILED VALIDATION:\n<errors>\nPREVIOUS ANSWER (truncated):\n<≤2000 chars>\nFix the problems and return only the output contract blocks.`)

**Heal (step 7), attempt N:**
```
<COPILOT> -C <REPO> -p "<FIX_PROMPT>" --agent ci-fixer --add-dir <ASSETS>
  -s --no-ask-user --no-custom-instructions
  --available-tools view grep glob skill
  --deny-tool=read(.env) --deny-tool=read(.env.*) --deny-tool=shell --deny-tool=write
  --secret-env-vars=GH_TOKEN,GITHUB_TOKEN
  --model <haiku for N=1, sonnet for N>=2> --max-ai-credits 40
  --usage-output-file <REPO>\.shipit\usage-heal-<N>.json
```
`FIX_PROMPT`:
```
A CI run failed (attempt N of M). Load the skill `<python-ci|node-ci>` first.
ALLOWED PATHS: <JSON list, §7.2>
PREVIOUS FIXES: <none | one line each: attempt, files, diagnosis.summary>
PROFILE: stack=..., package_manager=..., install_cmd='...'
FAILURE LOG (truncated, secrets redacted):
<log>
Return only the output contract blocks.
```
Permissions summary: **read-only file tools inside the target repo cwd** (Copilot limits file access to cwd + temp by default), `.env*` denied, shell and write denied. No MCP: add `--disable-builtin-mcps` (also reduces tokens; verify in T3, §15).

**Capture and parse:** stdout (with `-s`) = final assistant message. `extract_block`/`extract_files` → pydantic. Usage = `.shipit/usage-*.json` → `UsageRecord`. Exit code 0 is **not** success (spike S2: denials exit 0); success = parsed and validated output.

### 5.7 Malformed AI response handling
1. Parse fails (missing block, bad JSON/YAML, schema/semantic errors, forbidden file path syntax) → **retry once** with the exact error list appended (see prompt above), same agent, same model for the planner; the healer escalates haiku→sonnet on retry.
2. Second failure:
   - Planner → `SpecError`; the CLI prints the errors, saves `.shipit/responses/plan-*.txt`, and suggests `shipit --offline-agent`. If Copilot is **unavailable/unauthorised** (not merely malformed) the CLI falls back to `rules_plan` automatically with a yellow notice.
   - Healer → treated as `unknown` diagnosis, attempt consumed; the loop continues to the next attempt or gives up with a comment. Never loop on parsing alone: max 1 parse-retry per attempt.
3. Timeout (180 s planner / 240 s healer) → `CopilotTimeoutError`; one automatic retry for the planner only.

### 5.8 Where agents and skills live (spike S1, S2, S9)
ShipIt repo `.github/agents/*.agent.md` and `.github/skills/*/SKILL.md` (visible to judges, dogfoods the standard layout). At runtime ShipIt passes `--add-dir <ASSETS>`; Copilot loads that directory's `.github/agents` and `.github/skills` as trusted config even when `-C` points at another repo. Nothing is written to the target repo or `~/.copilot`. For wheels, `pyproject.toml` force-includes `.github/agents` and `.github/skills` into `shipit/assets/.github/`; `assets.py` prefers the checkout, else the package copy. STRETCH plugin = same files + `.claude-plugin/plugin.json` (spike S9); agent name becomes `shipit:pipeline-architect`.

---

## 6. Jinja template design

Templates own everything structural: runner, action versions, permissions, caching, triggers. The spec only chooses stages and commands.

| Template | Used by | Variables |
|---|---|---|
| `ci.yml.j2` | `render_workflow` | `spec`, `profile`, `stages` (ordered), `levels` (for comments), `versions_literal`, filters `yq` (YAML-safe scalar), `jobid` |
| `_setup_python.yml.j2` | included per python job | `python_version` (literal or `${{ matrix.python-version }}`), `cache`, `dependency_files`, `install_cmd` |
| `_setup_node.yml.j2` | included per node job | `node_version`, `cache`, `lockfile`, `install_cmd`, `is_next`, `is_build` |
| `pr_body.md.j2` | shipper | `profile`, `spec`, `pr`, `mermaid`, `tokens`, `versions` (shipit, actionlint) |
| `pr_comment_giveup.md.j2` | watcher | `outcome`, `diagnosis`, `attempts`, `run_url` |
| `pipeline.md.j2`, `preview.html.j2` | visualiser | `spec`, `mermaid`, `profile` |

**Stage → job mapping**
| Spec | Workflow |
|---|---|
| `stage.id` | `jobs.<id>` (ids already match GitHub's `^[a-z][a-z0-9_-]*$`) |
| `stage.name` | `name:` (`Test (py${{ matrix.python-version }})` when `matrix`) |
| `stage.needs` | `needs: [..]` (omitted when empty) |
| `stage.matrix` | `strategy: {fail-fast: false, matrix: {python-version: [...]}}` (or `node-version`) |
| `stage.commands[i]` | one step `- name: <cmd>` / `run: <cmd>` each, rendered with `yq` |
| `kind: docker` | `actions/checkout@v4` + the docker command; **no** language setup |
| `kind: build` and Next.js | adds `actions/cache@v4` for `.next/cache` before the build command |
| `runtime.cache` | `cache: pip` + `cache-dependency-path:` (python) / `cache: npm` (node) |
| always | `runs-on: ubuntu-latest`, `timeout-minutes: 15`, top-level `permissions: {contents: read}`, `concurrency: {group: ci-${{ github.ref }}, cancel-in-progress: true}` |
| `triggers` | `on: push.branches`, `pull_request.branches`, plus `workflow_dispatch` |
| `secrets_required` | not injected; listed as a comment `# requires secret: NAME` and in the PR |

Pinned actions: `actions/checkout@v4`, `actions/setup-python@v5`, `actions/setup-node@v4`, `actions/cache@v4` (constants in `config.py`; actionlint validates inputs).

**Golden output — Python spec A** (this exact file passes `actionlint` 1.7.12 with exit 0; spike S7). Spec A with the optional `docker` stage:
```yaml
name: CI

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true

jobs:
  lint:
    name: Lint
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
          cache: pip
          cache-dependency-path: |
            requirements.txt
            requirements-dev.txt
      - name: Install dependencies
        run: python -m pip install -r requirements.txt -r requirements-dev.txt
      - name: ruff check .
        run: ruff check .

  test:
    name: Test (py${{ matrix.python-version }})
    runs-on: ubuntu-latest
    timeout-minutes: 15
    strategy:
      fail-fast: false
      matrix:
        python-version: ["3.11", "3.12"]
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: ${{ matrix.python-version }}
          cache: pip
          cache-dependency-path: |
            requirements.txt
            requirements-dev.txt
      - name: Install dependencies
        run: python -m pip install -r requirements.txt -r requirements-dev.txt
      - name: pytest -q
        run: pytest -q

  docker:
    name: Docker
    needs: [lint, test]
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
      - name: docker build -t shipit-ci:test .
        run: docker build -t shipit-ci:test .
```
**Next.js differences** (spec B): `actions/setup-node@v4` with `node-version: "20"`, `cache: npm`, install step `npm ci`; the `build` job (`needs: [lint, test]`) adds:
```yaml
      - uses: actions/cache@v4
        with:
          path: .next/cache
          key: ${{ runner.os }}-nextjs-${{ hashFiles('package-lock.json') }}-${{ hashFiles('**/*.js', '**/*.jsx', '**/*.ts', '**/*.tsx') }}
          restore-keys: |
            ${{ runner.os }}-nextjs-${{ hashFiles('package-lock.json') }}-
```
Golden files for both stacks live in `tests/golden/` and are re-linted with actionlint in tests.

---

## 7. Self-heal loop

### 7.1 State machine
```mermaid
stateDiagram-v2
  [*] --> FindRun: PR opened / fix pushed (attempt k)
  FindRun --> Watching: run for head SHA found
  FindRun --> GiveUp: no run after 120 s (Actions off? bad workflow?)
  Watching --> Green: conclusion = success
  Watching --> FetchLogs: conclusion = failure
  Watching --> GiveUp: cancelled / timed_out / 15 min cap
  FetchLogs --> Propose: log truncated + redacted
  Propose --> Rerun: category = infra-flaky
  Propose --> Guard: FILE blocks returned
  Propose --> FlagAppCode: touches_app_code or no allowed file
  Propose --> Propose: malformed output, ONE retry (stronger model)
  Rerun --> FindRun: gh run rerun --failed (consumes an attempt)
  Guard --> Apply: allow-list + patch checks pass
  Guard --> FlagAppCode: any path rejected
  Apply --> Lint: write files; workflow touched? run actionlint
  Lint --> Push: ok (or no workflow change)
  Lint --> Revert: actionlint fails -> git checkout -- files
  Revert --> Counter
  Push --> Counter: commit + push to the shipit/ branch
  FlagAppCode --> GiveUp: human needed
  Counter --> FindRun: k < min(max_heal, 3)
  Counter --> GiveUp: k = max
  GiveUp --> Comment: render diagnosis, gh pr comment
  Comment --> [*]: exit 3
  Green --> [*]: exit 0
```
Rules: `k` starts at 1 and counts **fix attempts** (push or rerun). `max_heal` default 3, hard ceiling 3 in code (`MAX_HEAL = 3`; `--max-heal 5` is clamped with a warning); `--no-heal` = 0 (watch, comment, exit 3 on red). Never two pushes without a run result in between. Never push to the default branch (`assert_safe_push`). A guard rejection does **not** consume an attempt but ends the loop (we do not ask the AI to try again for forbidden edits).

### 7.2 Path allow-list and patch checks (`config.FIX_ALLOWLIST`, `guards.check_patch`)
Allowed (posix paths relative to repo root, fnmatch):
```
.github/workflows/*.yml   .github/workflows/*.yaml
requirements*.txt   constraints*.txt   pyproject.toml   setup.cfg   tox.ini   pytest.ini   ruff.toml   .ruff.toml   .flake8   mypy.ini   .python-version
package.json   .eslintrc   .eslintrc.json   .eslintrc.cjs   eslint.config.js   eslint.config.mjs   tsconfig.json   jest.config.js   jest.config.cjs   jest.config.mjs   next.config.js   next.config.mjs   .nvmrc   .node-version
```
Always denied (even if the model asks): lockfiles (`package-lock.json`, `poetry.lock`, `uv.lock`, `pnpm-lock.yaml`, `yarn.lock`), `.env*`, anything under `tests/`, `test/`, `src/`, `app/`, `lib/`, `pages/`, `components/`, any file not on the allow list, paths with `..`/absolute/backslashes.

Per-patch checks: ≤ 3 files; new content non-empty; new size ≥ 50 % of the old; ≤ 200 changed lines (difflib); file still parses (JSON for package.json/tsconfig/.eslintrc.json, YAML for workflows, TOML for pyproject); `package.json` may change only `dependencies`, `devDependencies`, `scripts`, `engines`; workflow edits must not introduce `continue-on-error`, `|| true`, `pull_request_target`, `curl|wget`, `sudo`, new `secrets.` references, or `permissions` wider than before; workflow edits re-run `validate_workflow`.

### 7.3 What happens when a fix touches app code
- Fixer sets `touches_app_code: true` or proposes a non-allowed path → **not applied**.
- Loop ends (state `FlagAppCode → GiveUp`), diagnosis comment says: "ShipIt did not change application code. Suggested change: `<suggested_app_change>`" and a checklist for the human. Exit code 3. The working tree is untouched.

### 7.4 Final PR diagnosis comment (`pr_comment_giveup.md.j2`)
```markdown
### ⚠️ ShipIt could not get CI green after {{ attempts }} attempt(s)
**Run:** {{ run_url }}  ·  **Category:** `{{ d.category }}`  ·  **Confidence:** {{ d.confidence }}

**What failed:** {{ d.summary }}
**Likely root cause:** {{ d.root_cause }}

{% if d.touches_app_code %}**Needs a human — application code change suggested (not applied):**
> {{ d.suggested_app_change }}
{% endif %}
**Attempts**
| # | Files changed | Result |
|---|---|---|
{% for f in fixes %}| {{ f.n }} | {{ f.files|join(', ') or '—' }} | {{ f.result }} |
{% endfor %}
<details><summary>Failure log excerpt (redacted)</summary>

{{ log_excerpt }}

</details>

_ShipIt stopped on purpose (max {{ max_attempts }} attempts). Nothing was pushed to `{{ default_branch }}`._
```

---

## 8. Shipper

### 8.1 Branch naming
`shipit/add-ci-<YYYYMMDD-HHMMSS>` (UTC). Collision → append `-2`. Fix commits go to the same branch. **Idempotency (SPEC FR-12):** before creating a branch, the shipper runs `gh pr list --state open --json number,headRefName,url` and, if any head starts with `shipit/`, prints that PR URL and exits 0 without creating a branch, commit or PR.

### 8.2 Commit message format
```
<commit_subject from planner, e.g. "ci: add lint and test pipeline">

Generated by ShipIt <version> from pipeline.spec.yaml
Stages: lint, test (parallel) -> build
Validated with actionlint <version>.

Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>
```
Subject must match `^(ci|fix\(ci\)|chore)(\([a-z-]+\))?: .{3,72}$` (fallback to the rules text if not). Fix commits: the fixer's `commit_subject` + body with the diagnosis summary, `Attempt k/3`, same trailer. Message is passed via `git commit -F .shipit/commit-msg.txt` (no shell quoting).

### 8.3 PR body template (`pr_body.md.j2`)
````markdown
## 🚢 ShipIt: CI pipeline for `{{ profile.repo_name }}`

{{ pr.pr_summary }}

### Pipeline
```mermaid
{{ mermaid }}
```

| Stage | Depends on | Command |
|---|---|---|
{% for s in spec.stages %}| `{{ s.id }}` | {{ s.needs|join(', ') or '—' }} | `{{ s.commands|join(' ; ') }}` |
{% endfor %}

### Detected
`{{ profile.stack }}` · {{ profile.framework }} · {{ profile.language.name }} {{ profile.language.version or 'default' }} · {{ profile.package_manager }} · cache: `{{ spec.runtime.cache }}`

### Secrets required (names only — ShipIt never creates secrets)
{% if spec.secrets_required %}{% for n in spec.secrets_required %}- `{{ n }}`
{% endfor %}{% else %}None detected.{% endif %}

### Token savings
{{ tokens_line }}

### Review checklist
- [ ] Commands match how this repo is built and tested locally
- [ ] Python/Node versions are the ones you support
- [ ] Required secrets (if any) are configured in repository settings

<sub>Generated by ShipIt {{ versions.shipit }} · planned by `pipeline-architect` · validated with actionlint {{ versions.actionlint }} · human review required before merge.</sub>
````
`tokens_line` example: `Whole-repo context ≈ 48,120 tokens (212 files) · ShipIt sent a ≈ 612-token payload (−98.7 %) · Copilot billed 16,153 in / 1,314 out`.

### 8.4 Exact commands (all through `Runner`, argv lists)
```
git -C <REPO> rev-parse --show-toplevel
git -C <REPO> status --porcelain                      # must be empty (.shipit/ is excluded via .git/info/exclude)
git -C <REPO> remote get-url origin                   # must be github.com
gh repo view --json nameWithOwner,defaultBranchRef,viewerPermission   (cwd=<REPO>)
git -C <REPO> switch -c shipit/add-ci-20261201-103015
git -C <REPO> add -- .github/workflows/ci.yml
git -C <REPO> diff --cached --name-only               # must equal exactly the expected file list, else abort + reset
git -C <REPO> commit -F .shipit/commit-msg.txt
git -C <REPO> push -u origin HEAD:refs/heads/shipit/add-ci-20261201-103015    # guarded by assert_safe_push; never --force
gh pr create --base <default> --head shipit/add-ci-20261201-103015 --title "<pr_title>" --body-file .shipit/pr-body.md   (cwd=<REPO>)
gh pr view --json number,url                          # if `pr create` output is not a URL
```
Fix commits: `git add -- <paths>`, `git diff --cached --name-only` check, `git commit -F`, `git push origin HEAD:refs/heads/<branch>`.
Failure texts: `gh` auth/scope error → "run `gh auth refresh -s workflow`". Push rejected by workflow scope → same hint. `--dry-run` stops after validation and prints these commands without executing them.

---

## 9. Token meter

**What is measured**
1. **Whole-repo baseline (estimate):** `git ls-files` → text files ≤ 1 MB, excluding lockfiles and binaries and `.shipit/` → total characters ÷ 4. This is "what you would need to put in context if the agent had to read the repo".
2. **ShipIt payload (estimate):** characters of the planner prompt (instructions + compact profile JSON) ÷ 4. For heals, the failure-log prompt.
3. **Copilot billed (measured):** `modelMetrics.<model>.usage.inputTokens/outputTokens` and `requests.count` from `--usage-output-file` (includes Copilot's own fixed overhead, cache reads/writes included in `inputTokens`).
Estimator is chars/4 (documented as approximate; no tiktoken dependency). Savings % = `1 − payload/baseline` and is only shown for planning, not claimed for heals.

**Measured facts to quote** (S6): a default `copilot -p "ok"` session costs ≈ **26.7k** input tokens; with `--available-tools skill --no-custom-instructions` ≈ **4.2k**; our planner call (agent + skill, 2 model requests) ≈ **16.2k** input / 1.3k output on haiku, ≈ 14 s.

**Terminal output (exact format)**
```
Token meter
  Whole-repo context (est.)      48,120 tok   212 files   [git ls-files, no lockfiles]
  ShipIt payload to Copilot         612 tok   profile + instructions   →  98.7% less repo context
  Copilot billed (measured)      16,153 in · 1,314 out   2 calls · claude-haiku-5.5 · incl. ~8k fixed CLI overhead
  Heals: 1 attempt               29,419 in ·   835 out   3 calls · claude-haiku-5.5
```
Numbers are right-aligned, thousands separated; the heal line is only printed when a heal ran. The same summary is stored in `.shipit/summary.json` and the PR body line (§8.3).

Token levers shown in the README (Context & Token Optimisation theme): profile-only context; `--available-tools`; `--no-custom-instructions`; haiku for the planner; log truncation (last 150 lines/job, 12k chars); skills loaded on demand; stdout-only output (no write tools → no tool schemas).

---

## 10. CLI UX

### 10.1 Commands and flags
```
shipit [run] [--repo PATH] [--dry-run] [--offline-agent] [--no-heal] [--max-heal N] [--no-watch]
             [--yes] [--stack python|node] [--base BRANCH] [--plan-model M] [--fix-model M]
             [--verbose] [--no-color]
shipit detect [--repo PATH]       # steps 0-1 only; prints the profile
shipit doctor                     # preflight table only
shipit --version
```
| Flag | Effect |
|---|---|
| `--repo PATH` | target repo (default cwd) |
| `--dry-run` | run steps 0–5 (detect, plan, visualise, generate, validate), write `.shipit/` artifacts and the workflow into `.shipit/ci.generated.yml` (NOT the repo), print the git/gh commands it would run; no branch, commit, push, PR |
| `--offline-agent` | skip Copilot: rules planner + rules fixer |
| `--no-heal` | watch CI but never push fixes (still posts a diagnosis on failure) |
| `--max-heal N` | 0–3 (clamped to 3) |
| `--no-watch` | stop after the PR is opened |
| `--yes` | skip the "Proceed?" confirmation only (PR creation is still a PR) |
| `--stack` | override stack detection in polyglot repos |
| `--base` | PR base branch (default: repo default) |
| `--verbose` | show Copilot argv (secrets masked), prompts, raw responses |
Exit codes: 0 success (PR opened and, if watched, green; or dry-run ok) · 1 error · 2 preflight failed · 3 CI still red after heal (diagnosis posted) · 4 unsupported repo · 130 aborted.

### 10.2 Example session (`demo-py-broken`, heal succeeds on attempt 1)
```
$ shipit
 ShipIt 0.1.0 — from repo to green CI

[0/7] Preflight
  ✔ git work tree, clean            ✔ gh authed as rakesh-demo (repo, workflow)
  ✔ actionlint 1.7.12               ✔ copilot reachable (claude-haiku-5.5)
[1/7] Detect                                                     0.1 s
  ✔ python 3.11 · fastapi · pip · ruff, pytest        → .shipit/project-profile.json (1.1 KB)
[2/7] Plan   ⠼ pipeline-architect (profile only)               13.9 s
  ✔ 2 stages: lint ∥ test(3.11, 3.12)                 → .shipit/pipeline.spec.yaml
[3/7] Visualise
  ┌ pipeline ───────────────────────────────────────────────┐
  │  [lint] ──┐                                              │
  │           ├──►  (parallel, no dependencies)              │
  │  [test] ──┘                                              │
  └──────────────────────────────────────────────────────────┘
  ⓘ Secrets required: none  (ShipIt never creates secrets)
  Proceed and open a PR? [Y/n] y
[4/7] Generate   ✔ .github/workflows/ci.yml  (templates: python)
[5/7] Validate   ✔ actionlint clean · static safety checks passed
[6/7] Ship
  ✔ branch shipit/add-ci-20261201-103015      ✔ committed a1b2c3d "ci: add lint and test pipeline"
  ✔ pushed (not main)                         ✔ PR #1  https://github.com/rakesh-demo/demo-py-broken/pull/1
[7/7] Watch & heal   (max 3 attempts)
  ⠴ run 9876543210  lint ✔ · test(3.11) ⠋ · test(3.12) ⠋
  ✖ run failed: test(3.11), test(3.12)
  ↻ attempt 1/3  ci-fixer (haiku) …                              14.2 s
    diagnosis: missing-dependency — PyYAML is not in requirements.txt (app/config.py imports yaml)
    ✔ guard: requirements.txt allowed      ✔ committed e4f5a6b "fix(ci): add PyYAML to requirements"
    ✔ pushed to shipit/add-ci-20261201-103015
  ⠴ run 9876543311  lint ✔ · test(3.11) ✔ · test(3.12) ✔
  ✔ CI is green

Token meter
  Whole-repo context (est.)       2,310 tok   14 files
  ShipIt payload to Copilot         590 tok   →  74.4% less repo context
  Copilot billed (measured)      16,153 in · 1,314 out   2 calls · claude-haiku-5.5
  Heals: 1 attempt               29,419 in ·   835 out   3 calls · claude-haiku-5.5
Summary   time to green 6 m 12 s · auto-fixes 1 · PR #1 · main untouched
```
Style: step headers `[n/7] Title` in bold cyan; `✔` green, `✖` red, `⚠` yellow, `↻` magenta for heal attempts; spinner via `rich.status`; `--no-color`/non-TTY degrades to plain text.

---

## 11. Error handling and logging

**Artifacts in the target repo's `.shipit/`** (added to `.git/info/exclude` on first run; never committed):
```
.shipit/project-profile.json   pipeline.spec.yaml   pipeline.md   pipeline.html   ci.generated.yml
.shipit/commit-msg.txt         pr-body.md            summary.json  state.json
.shipit/usage-plan.json        usage-heal-<n>.json
.shipit/prompts/<label>.txt    responses/<label>.txt  heal-<n>/{failure.log, diagnosis.json, files/}
.shipit/logs/shipit.log        # JSON lines: ts, step, argv (masked), returncode, duration
```

| Failure | What the user sees | Exit | Recovery |
|---|---|---|---|
| Not a git repo / dirty tree | `✖ Working tree has uncommitted changes (3 files). Commit or stash, then rerun.` | 2 | |
| gh missing/unauthenticated/missing scope | `✖ gh is not logged in with the workflow scope → run: gh auth login --scopes repo,workflow` | 2 | `shipit doctor` |
| actionlint missing | `✖ actionlint not found → winget install rhysd.actionlint` | 2 | |
| Copilot unavailable/policy | `⚠ Copilot CLI unavailable (<reason>). Using the rules planner (--offline-agent)` and a banner in the PR | continues | automatic fallback |
| Unsupported repo | `✖ Found both package.json and requirements.txt. Monorepos are out of scope; use --stack to pick one.` | 4 | |
| Malformed AI output twice | `✖ pipeline-architect returned an invalid spec: <first 3 errors>. Saved to .shipit/responses/plan-*.txt. Try --offline-agent.` | 1 | |
| actionlint fails on generated YAML | `✖ Generated workflow is invalid (ShipIt bug) <findings with line:col>` + saved file | 1 | `--verbose`, report |
| Push/PR creation fails | `✖ git push failed: <stderr first line>` + hint; nothing is left half-done: the local branch is kept, shown in the message | 1 | |
| No workflow run appears | `⚠ No run started in 120 s. Is Actions enabled? Check the PR checks tab.` | 3 | `--no-watch` next time |
| Run exceeds 15 min | `⚠ Run still in progress after 15 min; stopped watching` | 3 | |
| Heal exhausted / app code needed | `✖ CI still red after 3 attempts. Diagnosis posted on PR #1` | 3 | |
| Ctrl-C | `Aborted. Branch/PR (if any) left as is: <url>` | 130 | |
`state.json` records the step reached, branch, PR number and attempt count so a rerun can say "PR already exists: <url>" instead of opening another. A rerun from any branch with an open `shipit/*` PR for the repo creates nothing and exits 0 (SPEC FR-12); `--no-watch` runs can be resumed into the watch step from `state.json`.

---

## 12. Test strategy

**Unit tests (pytest, no network, no Copilot, < 5 s):** all external commands go through `FakeRunner`.
| File | What it proves |
|---|---|
| `test_detector.py` | each fixture repo → expected profile (python pip + ruff + pytest; requires-python → version; node/next + npm; pnpm → unsupported; polyglot → unsupported; empty → unsupported; secrets by name only; profile ≤ 1.5 KB) |
| `test_models_spec.py` | spec rules of §4.5: cycles, unknown `needs`, bad ids, shell metacharacters in commands, command not in profile, wrong stack/install_cmd, matrix on non-test stage |
| `test_visualiser.py` | Mermaid text for specs A and B (snapshot), layers, cycle detection |
| `test_generator.py` | rendered workflow equals `tests/golden/*.yml`; every golden also passes `actionlint` when installed (skipped otherwise); `ci.yml` exists → `shipit-ci.yml` |
| `test_validator.py` | `ci.bad.yml` findings parsed from actionlint JSON; safety regexes (pull_request_target, `|| true`, literal token) |
| `test_copilot_parse.py` | marker extraction from: clean output, preface text, missing END, duplicate FILE, bad JSON, `..` path |
| `test_planner.py` | retry-once with the error appended; second failure → `SpecError`; `CopilotUnavailableError` → rules fallback |
| `test_guards.py` | `assert_safe_push` (main, master, default, non-`shipit/`), allow-list matrix, patch checks (size, lines, app-code path, forbidden patterns, package.json key whitelist), redaction |
| `test_shipper.py` | exact command sequence (§8.4); refuses dirty tree; refuses default branch; dry-run runs no git/gh |
| `test_watcher.py` | scripted runs: green first time; fail→fix→green (1 attempt); fail ×3 → give-up comment (cap holds, exit 3); app-code flag → no push; infra-flaky → rerun; no-run-found timeout |
`pytest -q` + `ruff check .` run in ShipIt's own CI (generated by ShipIt, dogfood). **Naming (SPEC K6):** acceptance tests are named after SPEC acceptance criteria, `test_us<N>_ac<M>_<slug>` (e.g. `test_us1_ac3_pr_created_not_main`), and may live in the files above; the traceability matrix in SPEC §10 lists every test name.

**Manual end-to-end checklist** (run before 15:50 freeze and again for the recording):
- [ ] `shipit doctor` all green on the demo laptop (gh scopes, actionlint, copilot).
- [ ] `shipit --dry-run` on demo-py-fastapi: profile + spec + diagram + valid YAML, no git changes (`git status` clean).
- [ ] Same on demo-next-app.
- [ ] `shipit --dry-run --offline-agent` works with Wi-Fi off for Copilot (rules path).
- [ ] Real run on demo-py-fastapi: PR opened, diagram renders in the PR body, Actions green.
- [ ] Real run on demo-next-app: green; `.next/cache` step present.
- [ ] Real run on demo-py-broken: red → heal 1 → green; PR shows 2 commits (CI + fix); `git log origin/main` unchanged.
- [ ] `--max-heal 0` on broken: no push, diagnosis comment posted, exit 3.
- [ ] Force a forbidden fix (unit test only in CI; manual: edit prompt in scratch) → "needs human" comment.
- [ ] Confirm no `--allow-all`/`--yolo` in `grep -r "allow-all\|yolo" src/`.
- [ ] Repos reset script (`demo/README.md`) restores the three repos to the pre-demo state.

---

## 13. Demo repos (personal, public, dummy code; created by `demo/make_demo_repos.py`)

Common: default branch `main`, MIT licence, a README of one paragraph. **No `.github/` and no Dockerfile** (Docker = STRETCH T7 variant). Each repo is created with `gh repo create <name> --public --source . --push` after the first local verification (commands below must pass locally **before** the demo).

### 13.1 `demo-py-fastapi` (good)
```
.python-version            3.11
.gitignore                 .venv/ __pycache__/ .pytest_cache/ .ruff_cache/ .shipit/
pyproject.toml
requirements.txt
requirements-dev.txt
app/__init__.py            (empty)
app/main.py
app/config.py
tests/test_main.py
tests/test_config.py
README.md
```
`pyproject.toml`
```toml
[tool.ruff]
line-length = 100

[tool.pytest.ini_options]
testpaths = ["tests"]
```
`requirements.txt`
```
fastapi==0.115.0
uvicorn==0.30.6
PyYAML==6.0.2
```
`requirements-dev.txt`
```
pytest==8.3.3
ruff==0.6.9
httpx==0.27.2
```
`app/main.py`
```python
from fastapi import FastAPI

app = FastAPI(title="demo-py-fastapi")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
```
`app/config.py`
```python
import yaml


def load(text: str) -> dict:
    return yaml.safe_load(text) or {}
```
`tests/test_main.py`
```python
from fastapi.testclient import TestClient

from app.main import app


def test_health() -> None:
    assert TestClient(app).get("/health").json() == {"status": "ok"}
```
`tests/test_config.py`
```python
from app.config import load


def test_load() -> None:
    assert load("a: 1") == {"a": 1}
```
Local check: `python -m venv .venv; pip install -r requirements.txt -r requirements-dev.txt; ruff check .; pytest -q` → green. Expected detector output: Example A profile (§4.1).

### 13.2 `demo-next-app` (good)
```
.nvmrc                     20
.gitignore                 node_modules/ .next/ .shipit/
.eslintrc.json             {"extends": "next/core-web-vitals"}
jest.config.js             module.exports = { testEnvironment: "node" };
package.json
package-lock.json          (generated once with `npm install`, committed)
app/layout.js
app/page.js
lib/greet.js
lib/greet.test.js
README.md
```
`package.json`
```json
{
  "name": "demo-next-app",
  "version": "0.1.0",
  "private": true,
  "engines": { "node": ">=20" },
  "scripts": {
    "dev": "next dev",
    "build": "next build",
    "start": "next start",
    "lint": "next lint",
    "test": "jest"
  },
  "dependencies": { "next": "14.2.15", "react": "18.3.1", "react-dom": "18.3.1" },
  "devDependencies": { "eslint": "8.57.1", "eslint-config-next": "14.2.15", "jest": "29.7.0" }
}
```
`app/layout.js`
```js
export const metadata = { title: "demo-next-app" };

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
```
`app/page.js`
```js
import { greet } from "../lib/greet";

export default function Home() {
  return <main>{greet("Signify")}</main>;
}
```
`lib/greet.js`
```js
function greet(name) {
  return `Hello, ${name}!`;
}

module.exports = { greet };
```
`lib/greet.test.js`
```js
const { greet } = require("./greet");

test("greets", () => {
  expect(greet("Signify")).toBe("Hello, Signify!");
});
```
(`import { greet } from "../lib/greet"` in `app/page.js` works with a CommonJS module under Next's bundler; verify in pre-work.) Local check: `npm ci; npm run lint; npm test; npm run build` → green. Expected profile: Example B (§4.1).

### 13.3 `demo-py-broken` (deliberately broken, deterministic 1-attempt heal)
Identical to `demo-py-fastapi` **except `requirements.txt` is missing `PyYAML==6.0.2`** (it contains only `fastapi` and `uvicorn`). Story: "works on my machine" — PyYAML is installed globally on the dev box, but not declared.
- **What fails in CI:** the `test` job (both matrix legs) fails at collection: `ModuleNotFoundError: No module named 'yaml'` from `app/config.py` ← `tests/test_config.py`; exit code 2. `lint` passes (ruff does not import modules).
- **Why the heal is reliable:** the log contains a single, explicit error; the fix is a one-line edit to an allow-listed file (`requirements.txt`); `python-ci` skill contains the `yaml → PyYAML` mapping; verified on the real fixer agent with both haiku and sonnet (S5: file `requirements.txt` returned, `touches_app_code: false`, 13–15 s). The `rules_fixer` handles the same pattern offline.
- **Expected fix commit:** `fix(ci): add PyYAML to requirements.txt` touching only `requirements.txt`.
- **Reset:** `git revert` of the fix commit on main isn't needed: the PR is never merged; delete the branch/PR (`demo/README.md` has `gh pr close --delete-branch`).
- **Backup variants (pick if the first misbehaves):** (B) drop `pytest` from `requirements-dev.txt` → `pytest: command not found`, fix adds `pytest==8.3.3`; (C) `requires-python`/`.python-version` mismatch is **not** used (needs app edit).

---

## 14. Spike results (all in `spikes/`)

| # | "To verify" (PLAN §11) | What I tested | Result | Design decision |
|---|---|---|---|---|
| S1 | Agent discovery from another repo (#1) | `copilot -C <other repo> -p … --agent spike-echo` with and without `--add-dir <dir with .github/agents>` | Without: `No such agent: spike-echo`. With `--add-dir`: works; agent ran, read a file in the target cwd. `copilot --help`: *"--add-dir … load its .github/skills and .github/agents as trusted configuration"* | Agents/skills live in ShipIt's `.github/`; pass `--add-dir <ASSETS>`. No install step (C2) |
| S2 | Denied/unlisted tools: hang or error? (#3) | `-p` with `--allow-tool=read` and a prompt that needs `create`; scoped `--allow-tool=write(out2.txt)` plus `--deny-tool=shell(git push)` | **No hang.** Denied tool → model reports it couldn't; **exit code 0 and the file is not created**. Path-scoped write allowed exactly one file; the unlisted file was denied | Never trust exit code; verify outputs. Agents get **no write at all** (C1). Rule syntax: `shell(cmd)`, `write(path)`, `read(path)`, deny wins |
| S3 | Permission rule syntax (#2) | `copilot help permissions` | `shell(git push)`, `shell(gh pr)` (**covers `gh pr merge` too** — so never allow `shell(gh …)` to agents), `write(glob)`, `read(.env)`, `--available-tools` hides tools entirely, `--excluded-tools` the opposite | Agents get no shell. All `gh`/`git` is run by ShipIt in Python |
| S4 | Structured output / planner contract (#4) | `pipeline-architect` through `copilot.exe` via Python `subprocess`, profile in prompt, `--available-tools skill`, haiku | Exit 0 in 14 s; **both marker blocks present; YAML valid and matched the schema**; skill was loaded (2 requests). Usage: 16,153 in / 1,314 out | Marker-block contract on stdout (§5.3). Planner needs only `skill` |
| S5 | Fixer contract and permissions | `ci-fixer` against a repo with `ModuleNotFoundError: yaml`; run with sonnet and (final flags) haiku, `--available-tools view grep glob skill --deny-tool=shell --deny-tool=write --secret-env-vars` | Both returned `category: missing-dependency`, one FILE `requirements.txt` with `PyYAML` added, `touches_app_code: false`; 13–15 s; ≈ 29k in / 0.4–0.8k out (3 requests). All flags accepted | Final heal command line (§5.6). Haiku first, sonnet on retry (C13) |
| S5b | `.env` protection | Ask a read-only agent to print `.env` with `--deny-tool=read(.env)` | Refused: "permission … was denied by a rule" | Keep the deny rules |
| S6 | Token overhead; `--usage-output-file` (#7) | `copilot -p "Reply with the word ok"` default vs `--available-tools read --no-custom-instructions`; agent runs | Default session **26,709** input tokens; restricted **4,213**; agent+skill call ≈ 8.5k per request. Usage JSON has `modelMetrics.<model>.usage.{inputTokens,outputTokens,cacheReadTokens,cacheWriteTokens}`, `requests.count`, `totalPremiumRequestCost`, per-agent metrics | Metric = baseline est. + payload est. + billed (C8). Use restricted tools to shrink overhead |
| S7 | actionlint on Windows; output format (#11) | `winget install rhysd.actionlint` (1.7.12). Ran on `ci.good.yml` (generated-style, with matrix/needs/cache) and `ci.bad.yml` (3 deliberate errors); `-format '{{json .}}'` | Installed fine (needs new shell for PATH). Good file: exit 0, no output. Bad file: exit 1; JSON array with `message, line, column, kind, snippet` for job-needs, expression, action-input errors. No shellcheck/pyflakes needed | `validator.run_actionlint` parses JSON. The golden file in §6 is the verified template target |
| S8 | `copilot` launching/quoting on Windows | Called `copilot` (npm `.cmd` shim) from Python with a multi-line prompt | **Fails**: `Could not start … copilot.cmd: UnsupportedWindowsCommandValue`. Calling the bundled `copilot.exe` (…/@github/copilot-win32-x64/copilot.exe) directly works with multi-line prompts | `resolve_copilot_exe()` (C3); env override `SHIPIT_COPILOT_EXE`. Fallback if exe not found: single-line prompt telling the agent to read `.shipit/prompt.md` (needs `view`; UNVERIFIED) |
| S9 | Skill + plugin formats (#6, #9) | Skill in `.github/skills/<n>/SKILL.md` loaded via `--add-dir`; plugin dir with `.claude-plugin/plugin.json`, `agents/`, `skills/<n>/SKILL.md` via `--plugin-dir` | Skill: model answered the codeword from the skill (auto-loaded by description) with and without an agent. Plugin: agent addressable **only** as `<plugin>:<agent>` (`--agent shipit-spike:spike-echo`); plugin skills load | Skill frontmatter = `name` + `description`. Plugin (STRETCH): `.claude-plugin/plugin.json` + `agents/` + `skills/`; build script copies from `.github/` |
| S10 | Model selection (#5) | `--model claude-haiku-5.5` works; `--model nope-1` → `Model "nope-1" is not available`, exit 1 | `--model` supported; invalid id is a hard error | Planner/fixer models configurable; on "not available" retry once without `--model` |
| S11 | Frontmatter `tools` | Agent files with `tools: ["skill"]`, `["read","search","skill"]` | Accepted and agents ran. Real tool names in this build: `view, create, edit, glob, grep, powershell, skill, …` (`read` is **not** a tool name for `--available-tools`; it is an alias/permission kind). On Linux/macOS the shell tool is named differently | Use `--available-tools view grep glob skill` (names confirmed from the tool list). Frontmatter `tools` = aliases as drafted |
| S12 | Org policy / licence (#8) | `copilot -p "say hello in one line"` | Works under the Signify licence; ≈ 1 premium request per `-p` | OK. `--offline-agent` stays as a fallback |
| S13 | gh behaviours (#10, #12) | `gh run watch/view/list`, `gh pr create` `--help` only | Flags exist: `run view --json --log-failed --exit-status`, `run list --branch --json`, `pr create --body-file --base --head`, `pr comment --body-file`. **Real behaviour UNVERIFIED: `gh` is not logged in** | Poll with `gh run view --json` (C4); race handled by `find_run`. Verify in pre-work after login |
| S14 | Token estimator (#13) | Decision only | `chars/4`, no tiktoken | Documented as approximate |
| S15 | MCP (#12) | Not spiked | GitHub MCP server is built in (`--disable-builtin-mcps` exists; tool list shows `github-mcp-server-*`). Not needed for MUST/SHOULD | STRETCH only. In T3 test `--disable-builtin-mcps` to trim tokens |

---

## 15. Build order for Execution (maps to PLAN §8 slots)

**Pre-work (before 11:00, not budgeted) — "done when" every item is true:**
- [ ] `gh auth login --scopes repo,workflow` done; `gh auth status` shows both scopes. *(blocker)*
- [ ] `pip install pydantic jinja2 pyyaml rich pytest ruff` into a venv; `python -m pytest --version` works.
- [ ] 3 demo repos created from §13, local checks green, pushed to GitHub, Actions enabled.
- [ ] `copilot -p "ok" -s` works from a fresh shell; `copilot.exe` path resolves.
- [ ] A throwaway test of `gh pr create` + `gh run list --json` on one demo repo (resolves S13 UNVERIFIED items; delete the test PR).

| Slot | Time | Work | **Done when…** |
|---|---|---|---|
| **T1** | 11:00–11:40 | Skeleton (`pyproject`, `cli` stub, `errors`, `models`, `runner`, `config`), `detector` for python + node, `tests/fixtures` | `python -m shipit detect --repo <demo>` prints a profile equal to §4.1 for both demo repos; `pytest tests/test_detector.py` green |
| **T2** | 11:40–12:30 | `visualiser`, `rules_planner`, `generator` (+ both setup templates), `validator`, `ui`, golden tests | `python shipit.py --dry-run --offline-agent --repo <demo>` prints the diagram and writes `.shipit/ci.generated.yml` that **passes actionlint**; golden tests green for python and next |
| — | 12:30–13:15 | Lunch: commit, push, write down T3 first steps | |
| **T3** | 13:15–14:05 | Copy agents/skills to `.github/`, `assets`, `copilot_client`, `planner` (retry, fallback), `tokens`, `preflight`, `doctor` | `shipit --dry-run` (no offline flag) on both demo repos: real Copilot spec passes validation, source=copilot, token meter printed; malformed-output unit tests green |
| **T4** | 14:05–14:45 | `guards` (push guard first), `shipper`, `pr_body.md.j2`, full `run` wiring + `--no-watch` | `shipit --no-watch` on demo-py-fastapi and demo-next-app opens PRs from `shipit/add-ci-*`; diagram renders in the PR body; `git log origin/main` unchanged; **both PR CI runs green** |
| ═══ | **~14:45** | **CUT LINE — MUST complete (steps 1–6, Mermaid, PR)** | |
| **T5** | 14:45–15:35 | `watcher` (find/poll/logs/redact), `heal` state machine, `check_patch`, `rules_fixer`, giveup comment, `test_watcher.py` | `shipit` on demo-py-broken: red → ci-fixer → `requirements.txt` fix → green on attempt 1; `--max-heal 0` posts a diagnosis; watcher tests (cap 3, app-code flag) green |
| **T6** | 15:35–15:50 | Summary row (time-to-green), token lines in PR, `state.json` resume, README, ShipIt's own CI via ShipIt | Metrics block printed; README has quickstart; manual checklist (§12) items 1–7 ticked |
| ═══ | **~15:50** | **CUT LINE — SHOULD complete. Feature freeze.** | |
| **T7** | 15:50–16:15 | Reset demo repos, rehearse the 3-minute script twice, record backup video, write `docs/DEMO.md` | Video file saved; a clean full run on all 3 repos within the demo time budget |
| **T8** | 16:15–16:30 | Submission buffer: README polish, repo link, video link | Submitted before 16:30 |
| **STRETCH** (only if T-slots finish early, in order) | | (1) Dockerfile for demo-py-fastapi + `docker` stage; (2) plugin build script (`.claude-plugin/plugin.json`); (3) `--llm-generate` + validator agent loop; (4) reviewer agent (Squad role) critiquing the spec; (5) GitHub MCP log fetch; (6) post-deploy health-check stub | each stretch item has its own demo-able check, never blocks T7 |

Rules: commit every 30 min; if a slot overruns by 15 min, cut *within* the slot (e.g. drop `rules_fixer`, HTML preview, `state.json`), never into rehearsal time. Order guarantees a demo at every cut: after T2 an offline dry-run; after T3 real AI planning; after T4 real PRs (MUST); after T5 self-heal.

---

## 16. Still uncertain (needs a check, not an assumption)

1. **gh runtime behaviour (blocked by login):** `gh pr create` output format; whether `gh run list --branch` shows the run for a freshly pushed commit within 120 s; `--log-failed` line format (prefix stripping regex); `gh run rerun --failed`; that the `workflow` scope really is required for the push; Mermaid rendering inside the PR body.
2. **Windows `.cmd` failure cause:** only the symptom is known (S8); if `copilot.exe` is not at the expected npm path on the demo laptop, the prompt-file fallback is unverified.
3. **Same-name agents in the target repo:** if a target already has `.github/agents/pipeline-architect.agent.md`, which wins is unknown (unlikely for demos).
4. **`--disable-builtin-mcps` with `--available-tools`:** token effect untested; expected to be small.
5. **Model availability on the demo day network/account:** `claude-haiku-5.5` and `claude-sonnet-5.5` verified today; handled by retry-without-`--model`.
6. **Next.js demo repo** (`next lint`, importing a CJS module from `app/page.js`, `npm ci` on Node 20 with a lockfile made on Node 24): not run yet; verify in pre-work.
7. **Time-to-green** depends on Actions queue/runner speed; plan keeps jobs < 1 min and records a backup video.
8. **Per-call Copilot overhead** (~8k tokens/request) may differ per model/CLI version; the report always shows measured numbers.
9. **Branch protection / rulesets on demo repos:** not expected on fresh personal repos; if present, pushes to `shipit/*` still work but PR merge isn't part of the flow.
10. **Open question for you:** answers to PLAN §12 items 5–10 were not provided ("[Add your answers…]" was left blank). I assumed: dist name `shipit-ci` / command `shipit` (5); allow-list as in §7.2, app-code changes flagged only (6); human checkpoint kept, `--yes` skips it (7); polyglot repos = unsupported unless `--stack` (8); no manual baseline timing — time-to-green is reported as measured, "manual" shown as an estimate (9); this DESIGN contains the agent/skill drafts, so no further spec doc is needed (10). Tell me if any should change.

## 17. STRETCH: docker stage, plugin, health-check stub (FR-24, FR-25, FR-27)

**FR-24 docker stage (build only).** The detector sets `has_dockerfile` (a boolean, `Dockerfile` at the repo root; contents never read, `.env*` never touched), so the profile stays far below 1.5 KB and deterministic. `rules_plan` appends `docker` last, `needs` = every other stage, single command `DOCKER_CMD` (`docker build -t shipit-ci:test .`): no `docker push`, no login, no secrets, no QEMU/buildx actions. The template renders only checkout plus that command (no language setup). Goldens: `tests/golden/ci.python.yml` (docker) and `tests/golden/ci.node.docker.yml`; both are actionlint clean.

**FR-25 Copilot CLI plugin.** `plugin/` follows the spike layout: `plugin/.claude-plugin/plugin.json` (name, description, version), `plugin/agents/` and `plugin/skills/`. Only the two runtime agents (`pipeline-architect`, `ci-fixer`) and two skills (`python-ci`, `node-ci`) are shipped, as byte-identical copies of `.github/`. `tests/test_plugin.py` fails when a copy drifts, so `.github/` stays the single source of truth.

**FR-27 health-check stub.** Optional stage kind `healthcheck` (never planned by default; `rules_plan(profile, healthcheck=True)` opts in). It needs every other stage and carries the fixed placeholder command `HEALTH_CMD` (`echo healthcheck-stub`). The template renders it as a fully commented-out job, so the workflow is unchanged functionally, there are no network calls at generation or run time, and a team enables it by uncommenting and replacing the placeholder step with a real probe against their own URL. No profile field is added (keeps the profile size budget).

## 18. CD: deploy job, guarded auto-merge, live URL (FR-29, FR-30, FR-31, NFR-1, NFR-4)
Status: designed per SPEC US9; live verification pending (see `docs/LIVE-RESULTS.md`). Default OFF: without `--deploy`, profile, spec, `ci.yml`, graph and PR body are byte-identical to today.

**Deploy job (template, Next.js only).** `--deploy` makes `rules_plan` add a `deploy` stage (kind CD) that `needs` every CI stage; the visualiser draws it as a separate "CD" stage and the PR body says "After merge, this deploys to <pages url>". The Next.js template renders a `deploy` job: `if: github.event_name == 'push' && github.ref == 'refs/heads/<default>'` (never on PRs), `permissions: contents: read, pages: write, id-token: write`, `environment: github-pages` with `url: ${{ steps.deployment.outputs.page_url }}`, `concurrency: group pages, cancel-in-progress: false`. Steps: checkout, setup-node (npm cache), `npm ci`, build with `NEXT_PUBLIC_COMMIT_SHA=${{ github.sha }}` and a generated `NEXT_PUBLIC_BUILD_TIME`, configure-pages, upload-pages-artifact (`out`), deploy-pages. Workflow triggers include `push` to the default branch. Other stacks print "CD not supported for this stack yet, running CI only". The page must render the SHA in an element with id `commit-sha`. The repo needs Pages enabled with source GitHub Actions (ShipIt does not enable it).

**`src/shipit/deploy.py` (all `gh` calls through `Runner`, argv lists).**
| Function | Purpose |
|---|---|
| `check_merge_conditions(pr, checks, guards, needs_human, default_branch)` | Pure. Returns the list of failed conditions: checks not all green, guards failed, NEEDS_HUMAN set, PR not mergeable, base != default branch. Empty list means mergeable. |
| `merge_pr(number)` | Only merge path: `gh pr merge <n> --squash --delete-branch`; returns the merge commit SHA. Never pushes. |
| `find_deploy_run(sha)` | Polls (<= 120 s) for the run on the default branch whose head SHA is the merge commit. |
| `watch_deploy_run(run_id)` | Watches with spinner and elapsed time (<= 15 min); on failure returns the failing step's log excerpt (redacted). |
| `verify_live_sha(url, short_sha)` | Polls the Pages URL (<= 120 s) until `#commit-sha` contains the short SHA; returns found or not. |
| `format_live_block(url, short_sha, deploy_s, total_s)` | Returns `LIVE: <url>` and `   commit <short sha> . deploy <Xs> . total <Ym Zs>` (with the rocket and middle-dot characters from SPEC AC6). |

**Flow (`shipit run --deploy --auto-merge`; `shipit deploy-status` enters at DEPLOY_FIND).**
```
PR_OPEN -> CI_WATCH -> (green) CONDITIONS -> (all true) CONFIRM -> MERGE -> DEPLOY_FIND -> DEPLOY_WATCH -> VERIFY_SHA -> LIVE
                |            |                    |  n -> exit 130                          |               |             |
         red: heal (<=3)   condition false:     (--yes skips)                          not found/fail   run failed    SHA late: URL +
         then exit 3       print it, exit 3                                            exit 3 / timeout exit 3 + excerpt "CDN still updating", exit 0
```
After LIVE: the URL is added to the summary line and posted as a comment on the merged PR. `deploy-status` does DEPLOY_FIND (latest deploy run on the default branch) -> DEPLOY_WATCH -> VERIFY_SHA -> LIVE and never merges, pushes or writes to GitHub (the PR comment is skipped).

**Exit codes.** 0 live (or CDN still updating); 2 `--auto-merge` without `--deploy` (before any change); 3 a merge condition failed (nothing merged, condition printed), deploy run not found or failed (excerpt printed), or CI red; 130 declined at "Merge and deploy? [y/N]".

**Bounds (NFR-4).** Deploy run discovery <= 120 s, deploy watch <= 15 min, live-page poll <= 120 s; heal stays <= 3 and never applies to deploy failures. **Safety (NFR-1).** The push guard is unchanged; the default branch changes only by the squash merge of a green, guarded PR (human by default, ShipIt only with `--auto-merge`). The merge uses the PR number from the run state, never a branch name.

**Tests.** `test_us9_ac1_*`, `test_us9_ac2_python_deploy_ci_only`, `test_us9_ac3_*` to `test_us9_ac9_*` (SPEC traceability); manual check M12.
