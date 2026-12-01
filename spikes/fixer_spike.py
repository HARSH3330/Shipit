"""Spike: run ci-fixer via copilot.exe against the temp failing target repo. Throwaway."""
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).parent
TARGET = pathlib.Path(tempfile.gettempdir()) / "shipit-target"
COPILOT = r"C:\Users\670336314\AppData\Roaming\npm\node_modules\@github\copilot\node_modules\@github\copilot-win32-x64\copilot.exe"
usage = pathlib.Path(tempfile.gettempdir()) / "usage-fixer.json"
log = (ROOT / "fixtures" / "failure.log").read_text(encoding="utf-8")
allowed = [".github/workflows/**", "requirements*.txt", "pyproject.toml", "ruff.toml", "pytest.ini", "setup.cfg"]
prompt = (
    "A CI run failed (attempt 1 of 3). Load the skill `python-ci` first.\n"
    f"ALLOWED PATHS: {json.dumps(allowed)}\n"
    "PREVIOUS FIXES: none\n"
    "PROFILE: stack=python, install_cmd='python -m pip install -r requirements.txt -r requirements-dev.txt'\n"
    f"FAILURE LOG (truncated):\n{log}\n"
    "Return only the output contract blocks."
)
cmd = [COPILOT, "-C", str(TARGET), "-p", prompt, "--agent", "ci-fixer",
       "--add-dir", str(ROOT / "assets"), "-s", "--no-ask-user", "--no-custom-instructions",
       "--available-tools", "view", "grep", "glob", "skill",
       "--deny-tool=read(.env)", "--deny-tool=read(.env.*)", "--deny-tool=shell", "--deny-tool=write", "--secret-env-vars=GH_TOKEN,GITHUB_TOKEN",
       "--model", sys.argv[1] if len(sys.argv) > 1 else "claude-sonnet-5.5",
       "--usage-output-file", str(usage)]
t = time.time()
r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=240)
print(f"exit={r.returncode} secs={time.time()-t:.0f}")
print(r.stdout)
print("STDERR:", r.stderr[:500])
for m, v in json.loads(usage.read_text())["modelMetrics"].items():
    print(m, v["usage"], "requests", v["requests"]["count"])
print("files:", re.findall(r"=====BEGIN FILE path=(.*?)=====", r.stdout))
