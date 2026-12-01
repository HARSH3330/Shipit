# demo/

Helpers for the ShipIt demo. Dummy code only.

| File | Purpose |
|---|---|
| `make_demo_repos.py` | Writes the 3 demo repos (`demo-py-fastapi`, `demo-next-app`, `demo-py-broken`) with `git init -b main`. Run once, then push. Usage: `python demo/make_demo_repos.py [OUT_DIR] [--npm-lock]` (default `../demo-repos`). |
| `reset.ps1` | Returns the 3 pushed demo repos to their pre-demo state so the demo can be re-run. |

## reset.ps1

```powershell
.\demo\reset.ps1                 # PREVIEW: prints what it would do, changes nothing
.\demo\reset.ps1 -Confirm        # apply
.\demo\reset.ps1 -Root D:\other\demo-repos -Confirm
```

Default `-Root` is `C:\Users\670336314\projects\demo-repos`. Needs `git` and `gh` (logged in) on PATH. For each repo it:

1. closes open PRs whose head branch starts with `shipit/` (`gh pr close`);
2. deletes remote `refs/heads/shipit/*` branches (`git push origin --delete`);
3. checks out `main` if the working tree is clean (a dirty tree is reported and left alone);
4. deletes local `shipit/*` branches;
5. fast-forwards local `main` to `origin/main` with `--ff-only`.

Safety guarantees: nothing happens without `-Confirm`; only `shipit/*` refs are ever deleted (anything else is refused); no push to `main`, no force-push, no reset or rewrite of `main`; a diverged local `main` is reported and left untouched; a repo whose `origin` is not on github.com is skipped. It uses `gh auth git-credential` for git in its own process only (no git config is written), which works around the missing Git Credential Manager credential seen in the live E2E (`docs/E2E-REPORT.md`, B4).

Limits: a PR that was already **merged** is not undone (the script warns if `origin/main` has workflows; revert through a PR by hand). `.shipit/` folders are git-excluded and left in place.

Verified: preview mode was run against the 3 real repos (it listed PR #1, the remote and local `shipit/add-ci-*` branch for each). `-Confirm` has **not** been run, so closing PRs and deleting branches is untested live.
