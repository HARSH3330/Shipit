"""Hermetic stand-in for the GitHub CLI used by the e2e tests (never touches the network).

State lives in the JSON file named by $FAKE_GH_STATE: the bare `origin` path, the scripted CI
behaviour (`ci`), and what ShipIt did (`prs`, `comments`, `calls`, `runs`). CI results are decided
from the commit that was pushed to the bare remote, so a heal commit that lands on the branch
really changes the next run. Stdlib only: this file is also zipped into a gh.exe launcher.
"""
import json
import os
import sys

STATE = os.environ["FAKE_GH_STATE"]
REPO_URL = "https://github.com/e2e-user/demo"
INFRA_MSG = ("The job was not started because GitHub Actions hosted runners are disabled for "
             "this repository.")


def load():
    with open(STATE, encoding="utf-8") as fh:
        return json.load(fh)


def save(s):
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump(s, fh, indent=1)


def git(s, *args):
    import subprocess  # lazy: most gh calls never need it, and imports dominate startup
    return subprocess.run(["git", "--git-dir", s["bare"], *args], capture_output=True,
                          text=True, check=False)


def branch_sha(s, branch):
    res = git(s, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
    return res.stdout.strip() if res.returncode == 0 else ""


def decide(s, sha):
    """(conclusion, log) for the commit `sha`, following the scripted `ci` behaviour."""
    ci = s["ci"]
    mode = ci["mode"]
    if mode == "green":
        return "success", ""
    if mode == "always_red":
        return "failure", ci["log"]
    if mode == "infra":
        return "failure", ""
    shown = git(s, "show", f"{sha}:{ci.get('file', 'requirements.txt')}")
    text = shown.stdout.lower()
    for module in ci["modules"]:  # needs_deps: red until every module is listed
        package = ci.get("pypi", {}).get(module, module).lower()
        if package not in text:
            return "failure", f"ModuleNotFoundError: No module named '{module}'"
    return "success", ""


def ensure_run(s, branch):
    sha = branch_sha(s, branch)
    if sha and not any(r["headSha"] == sha for r in s["runs"]):
        conclusion, log = decide(s, sha)
        n = len(s["runs"]) + 1
        s["runs"].append({"databaseId": 1000 + n, "headSha": sha, "branch": branch,
                          "status": "completed", "conclusion": conclusion, "log": log,
                          "infra": s["ci"]["mode"] == "infra" and conclusion != "success",
                          "jobId": 5000 + n,
                          "url": f"{REPO_URL}/actions/runs/{1000 + n}"})
    return [r for r in s["runs"] if r["branch"] == branch]


def public(run):
    job = {"name": "test", "status": "completed", "conclusion": run["conclusion"],
           "databaseId": run["jobId"]}
    return {"databaseId": run["databaseId"], "headSha": run["headSha"], "status": run["status"],
            "conclusion": run["conclusion"], "url": run["url"], "event": "push", "jobs": [job]}


def opt(args, name):
    return args[args.index(name) + 1] if name in args else ""


def main(argv):
    s = load()
    s["calls"].append(argv)
    out, code = "", 0
    head = argv[:2]
    if head == ["auth", "status"]:
        out = ("github.com\n  - Logged in to github.com account e2e-user (keyring)\n"
               "  - Token scopes: 'repo', 'workflow'\n")
    elif head == ["repo", "view"]:
        out = "main\n"
    elif head == ["pr", "list"]:
        out = json.dumps([{"number": p["number"], "headRefName": p["head"], "url": p["url"]}
                          for p in s["prs"] if p["state"] == "open"])
    elif head == ["pr", "create"]:
        branch = opt(argv, "--head")
        if not branch_sha(s, branch):
            print(f"pull request create failed: head branch {branch!r} not on remote",
                  file=sys.stderr)
            code = 1
        else:
            number = len(s["prs"]) + 1
            url = f"{REPO_URL}/pull/{number}"
            with open(opt(argv, "--body-file"), encoding="utf-8") as fh:
                body = fh.read()
            s["prs"].append({"number": number, "head": branch, "base": opt(argv, "--base"),
                             "title": opt(argv, "--title"), "body": body, "url": url,
                             "state": "open"})
            out = url + "\n"
    elif head == ["pr", "comment"]:
        with open(opt(argv, "--body-file"), encoding="utf-8") as fh:
            s["comments"].append({"pr": int(argv[2]), "body": fh.read()})
    elif head == ["run", "list"]:
        out = json.dumps([public(r) for r in ensure_run(s, opt(argv, "--branch"))])
    elif head == ["run", "view"]:
        run = next(r for r in s["runs"] if str(r["databaseId"]) == argv[2])
        if "--log-failed" in argv:
            if run["infra"] or not run["log"]:
                print(f"log not found: {run['jobId']}", file=sys.stderr)
                code = 1
            else:
                out = "".join(f"test\tRun pytest\t2026-12-01T10:00:00.0000000Z {line}\n"
                              for line in run["log"].splitlines())
        else:
            out = json.dumps(public(run))
    elif head == ["run", "rerun"]:
        pass
    elif argv and argv[0] == "api":
        import re
        m = re.search(r"check-runs/(\d+)/annotations", argv[1])
        run = next((r for r in s["runs"] if m and str(r["jobId"]) == m.group(1)), None)
        out = json.dumps([{"message": INFRA_MSG}] if run and run["infra"] else [])
    else:
        print(f"fake gh: unsupported command {argv}", file=sys.stderr)
        code = 64
    save(s)
    sys.stdout.write(out)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
