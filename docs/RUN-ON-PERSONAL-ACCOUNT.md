# Run ShipIt on a personal GitHub account (step by step)

Replace `YOUR_USER` with your personal GitHub username. Use PowerShell. Personal accounts can create public repos and
use hosted runners, which fixes the blocker from the old EMU account.

## 0. Refresh PATH (open a NEW terminal, or run this)
```powershell
$env:Path=[Environment]::GetEnvironmentVariable('Path','Machine')+';'+[Environment]::GetEnvironmentVariable('Path','User')
git --version; gh --version; actionlint -version; copilot --version
```

## 1. Switch the gh account
```powershell
gh auth logout -h github.com                       # old account (harsh-shah_signify)
gh auth login --hostname github.com --scopes "repo,workflow" --web
gh auth setup-git                                  # git push credentials
gh auth status                                     # must show YOUR_USER with repo + workflow
```
Copilot CLI also needs to be signed in to the personal account (and have a Copilot plan): `copilot` then `/login`,
or `copilot -p "ok" -s` to test. Without it, use `--offline-agent`.

## 2. Install ShipIt
```powershell
cd C:\Users\670336314\projects\shipit
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .[dev]
python -m pytest                                   # expect 273 passed, 2 skipped
```

## 3. Point ShipIt itself at your account (optional)
```powershell
gh repo create YOUR_USER/shipit --private --source . --remote personal
git push personal backup/pre-account-switch        # never push main directly; use a PR
```

## 4. Create the 3 demo repos on the new account
```powershell
cd C:\Users\670336314\projects\demo-repos
foreach ($d in 'demo-py-fastapi','demo-next-app','demo-py-broken') {
  cd $d
  git remote remove origin
  gh repo create YOUR_USER/$d --private --source . --remote origin --push
  cd ..
}
```
Close any stale `shipit/*` branches first if you reuse the old local copies:
`git branch -D shipit/add-ci-*` in each repo (they point at the old account's PRs).
In each repo on GitHub: Settings -> Actions -> General -> allow actions. Confirm hosted runners work with a trivial
workflow before the real runs.

## 5. Preflight and dry runs (no GitHub changes)
```powershell
cd C:\Users\670336314\projects\demo-repos\demo-py-fastapi
shipit doctor                                      # all [ok], including git ls-remote
shipit run --dry-run --yes                         # M2
shipit run --dry-run --offline-agent --yes         # M4 (rules planner)
cd ..\demo-next-app;   shipit run --dry-run --yes  # M3
```

## 6. Live runs (open PRs, watch CI)
```powershell
cd C:\Users\670336314\projects\demo-repos\demo-py-fastapi; shipit run --yes   # M5: PR + diagram + green
cd ..\demo-next-app;    shipit run --yes                                      # M6: .next/cache step, green
cd ..\demo-py-broken;   shipit run --yes                                      # M7: red -> heal 1 -> green, 2 commits
git log origin/main --oneline                                                 # unchanged on all 3 repos
```
M8 (reset first, see step 7): `shipit run --yes --max-heal 0` in demo-py-broken -> no push, diagnosis comment, exit 3
(`$LASTEXITCODE`). M9 is unit-test only (`pytest tests/test_integration_watch_heal.py`).

## 7. Reset between runs (changes GitHub!)
```powershell
cd C:\Users\670336314\projects\shipit
.\demo\reset.ps1                                   # preview only
.\demo\reset.ps1 -Confirm                          # closes shipit/* PRs, deletes shipit/* branches
```

## 8. Optional checks
```powershell
python -m pytest -m e2e                            # hermetic e2e, ~2 min, needs git + actionlint
ruff check .
Select-String -Path src\*\*.py -Pattern 'allow-all|yolo'   # expect nothing
```

## 9. Finish
Record the backup video (`docs/DEMO.md`), tick the checklists, update `docs/MANUAL-CHECKLIST.md`,
`.squad/assignments.md` and `.squad/completed.md`, and submit before 16:30.
Real outputs from the old account stay in `docs/E2E-REPORT.md` and `docs/e2e-*.txt` (do not overwrite).
