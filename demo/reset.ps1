<#
.SYNOPSIS
  Reset the 3 ShipIt demo repos to their pre-demo state.

.DESCRIPTION
  For each repo under -Root (demo-py-fastapi, demo-next-app, demo-py-broken):
    1. closes open PRs whose head branch starts with "shipit/" (comment-free `gh pr close`);
    2. deletes remote branches named shipit/* (explicit refs/heads/shipit/* only);
    3. deletes local shipit/* branches;
    4. checks out `main` (only if the working tree is clean) and fast-forwards it to origin/main.

  Safety:
    - Without -Confirm it is a PREVIEW: it prints what it would do and changes nothing.
    - It never pushes to main, never force-pushes, never rewrites or resets main history
      (only `merge --ff-only`; a diverged main is reported and left alone).
    - Only refs under shipit/ are ever deleted; anything else is refused.
    - A repo whose origin is not on github.com is skipped.
    - Merged PRs cannot be undone: if a shipit PR was merged, main contains a workflow and the
      script warns instead of reverting it (revert by hand through a PR).

.PARAMETER Root
  Folder containing the demo repos. Default: C:\Users\670336314\projects\demo-repos

.PARAMETER Confirm
  Required to actually make changes.

.EXAMPLE
  .\demo\reset.ps1                # preview
  .\demo\reset.ps1 -Confirm       # do it
#>
param(
    [string]$Root = "C:\Users\670336314\projects\demo-repos",
    [switch]$Confirm
)

$ErrorActionPreference = "Stop"
$Repos = @("demo-py-fastapi", "demo-next-app", "demo-py-broken")
$Prefix = "shipit/"

function Say([string]$msg) { Write-Host $msg }
function Do-Or-Preview([string]$what, [scriptblock]$action) {
    if ($Confirm) {
        Say "  DO   $what"
        & $action
    } else {
        Say "  WOULD $what"
    }
}
function Git([string[]]$GitArgs) {
    $ErrorActionPreference = "Continue"
    $out = & git.exe @GitArgs 2>&1
    if ($LASTEXITCODE -ne 0) { throw "git $($GitArgs -join ' ') failed: $out" }
    return @($out | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] })
}

foreach ($tool in @("git", "gh")) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { throw "$tool not found on PATH" }
}
if (-not $Confirm) { Say "PREVIEW only. Re-run with -Confirm to apply.`n" }

# Use gh's credentials for git in this process only (no git config is written); see docs/E2E-REPORT.md B4.
$env:GIT_CONFIG_COUNT = "1"
$env:GIT_CONFIG_KEY_0 = "credential.helper"
$env:GIT_CONFIG_VALUE_0 = "!gh auth git-credential"
$env:GIT_TERMINAL_PROMPT = "0"

$problems = 0
foreach ($name in $Repos) {
    $dir = Join-Path $Root $name
    Say "== $name ($dir)"
    if (-not (Test-Path (Join-Path $dir ".git"))) { Say "  SKIP not a git repo"; $problems++; continue }
    Push-Location $dir
    try {
        $origin = (Git @("remote", "get-url", "origin") | Out-String).Trim()
        if ($origin -notmatch "github\.com[:/](?<slug>[^/]+/[^/]+?)(\.git)?$") {
            Say "  SKIP origin is not a github.com remote: $origin"; $problems++; continue
        }
        $slug = $Matches["slug"]
        Say "  origin $slug"

        # 1. open shipit PRs
        $prs = @(& gh pr list --repo $slug --state open --json number,headRefName --limit 50 2>&1 |
                 Out-String | ConvertFrom-Json) | Where-Object { $_.headRefName.StartsWith($Prefix) }
        foreach ($pr in $prs) {
            $n = $pr.number
            Do-Or-Preview "close PR #$n ($($pr.headRefName))" {
                & gh pr close $n --repo $slug
                if ($LASTEXITCODE -ne 0) { throw "gh pr close $n failed" }
            }
        }
        if (-not $prs) { Say "  no open shipit/* PRs" }

        # 2. remote shipit/* branches
        $remote = @(Git @("ls-remote", "--heads", "origin", "refs/heads/$Prefix*") |
                    ForEach-Object { ($_ -split "\s+")[1] } | Where-Object { $_ })
        foreach ($ref in $remote) {
            if (-not $ref.StartsWith("refs/heads/$Prefix")) { Say "  REFUSE $ref"; continue }
            Do-Or-Preview "delete remote branch $ref" {
                Git @("push", "origin", "--delete", $ref) | Out-Null
            }
        }
        if (-not $remote) { Say "  no remote shipit/* branches" }

        # 4 (before 3, a branch being checked out cannot be deleted). Return to main.
        $current = (Git @("branch", "--show-current") | Out-String).Trim()
        $dirty = (Git @("status", "--porcelain") | Out-String).Trim()
        if ($current -ne "main") {
            if ($dirty) {
                Say "  WARN working tree is dirty on '$current'; not switching to main. Clean it by hand."
                $problems++
            } else {
                Do-Or-Preview "checkout main (was '$current')" { Git @("checkout", "main") | Out-Null }
            }
        }

        # 3. local shipit/* branches
        $local = @(Git @("for-each-ref", "--format=%(refname:short)", "refs/heads/$Prefix*") |
                   Where-Object { $_ })
        foreach ($b in $local) {
            if (-not $b.StartsWith($Prefix)) { Say "  REFUSE $b"; continue }
            if ($b -eq $current -and $dirty) { continue }
            Do-Or-Preview "delete local branch $b" { Git @("branch", "-D", $b) | Out-Null }
        }

        # fast-forward main only; never reset or force
        if ($Confirm -and ((Git @("branch", "--show-current") | Out-String).Trim() -eq "main")) {
            Git @("fetch", "origin", "main") | Out-Null
            $ErrorActionPreference = "Continue"
            & git.exe merge --ff-only origin/main 2>&1 | Out-Null
            if ($LASTEXITCODE -ne 0) {
                Say "  WARN local main cannot fast-forward to origin/main (diverged?). Left untouched."
                $problems++
            }
        } elseif (-not $Confirm) {
            Say "  WOULD fast-forward main to origin/main (ff-only)"
        }

        $ErrorActionPreference = "Continue"
        $wf = (& git.exe ls-tree -r --name-only origin/main -- .github/workflows 2>$null | Out-String).Trim()
        if ($wf) {
            Say "  WARN origin/main already has workflows ($wf). A merged PR is not undone by this script."
            $problems++
        }
    } finally {
        Pop-Location
    }
}

if ($problems) { Say "`nDone with $problems warning(s)/skip(s)." } else { Say "`nDone." }
