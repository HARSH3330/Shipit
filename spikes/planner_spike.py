"""Spike: run pipeline-architect via copilot -p exactly as the orchestrator will. Throwaway."""
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).parent
ASSETS = ROOT / "assets"
TARGET = pathlib.Path(tempfile.gettempdir()) / "shipit-target"
profile = (ROOT / "fixtures" / sys.argv[1]).read_text(encoding="utf-8")
stack = json.loads(profile)["stack"]
skill = {"python": "python-ci", "node": "node-ci"}[stack]
usage = pathlib.Path(tempfile.gettempdir()) / "usage-planner.json"

prompt = (
    f"Plan the CI pipeline for this project. Load the skill `{skill}` first.\n"
    f"PROJECT PROFILE:\n{profile}\n"
    "Return only the output contract blocks."
)
cmd = [r"C:\Users\670336314\AppData\Roaming\npm\node_modules\@github\copilot\node_modules\@github\copilot-win32-x64\copilot.exe", "-C", str(TARGET), "-p", prompt, "--agent", "pipeline-architect",
       "--add-dir", str(ASSETS), "-s", "--no-ask-user", "--no-custom-instructions",
       "--available-tools", "skill", "--model", sys.argv[2] if len(sys.argv) > 2 else "claude-haiku-5.5",
       "--usage-output-file", str(usage)]
t = time.time()
r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=180)
print(f"exit={r.returncode} secs={time.time()-t:.0f}")
print(r.stdout)
print("STDERR:", r.stderr[:500])
u = json.loads(usage.read_text())
for m, v in u["modelMetrics"].items():
    print(m, v["usage"], "requests", v["requests"]["count"])
spec = re.search(r"=====BEGIN SPEC=====\n(.*?)\n=====END SPEC=====", r.stdout, re.DOTALL)
pr = re.search(r"=====BEGIN PR=====\n(.*?)\n=====END PR=====", r.stdout, re.DOTALL)
print("spec block:", bool(spec), "pr block:", bool(pr))
