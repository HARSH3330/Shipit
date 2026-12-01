"""Write the three demo repos (DESIGN §13) to a target directory. Dummy code only. Run once, then push.

Usage: python demo/make_demo_repos.py [OUT_DIR] [--npm-lock]
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

README = "# {name}\n\nDummy demo repo for ShipIt (Signify GitHub Copilot hackathon). No company code.\n"
GITIGNORE_PY = ".venv/\n__pycache__/\n.pytest_cache/\n.ruff_cache/\n.shipit/\n"
GITIGNORE_NODE = "node_modules/\n.next/\nout/\n.shipit/\n"

PY_FILES = {
    ".python-version": "3.11\n",
    ".gitignore": GITIGNORE_PY,
    "pyproject.toml": '[tool.ruff]\nline-length = 100\n\n[tool.pytest.ini_options]\n'
                      'testpaths = ["tests"]\npythonpath = ["."]\n',
    "requirements.txt": "fastapi==0.115.0\nuvicorn==0.30.6\nPyYAML==6.0.2\n",
    "requirements-dev.txt": "pytest==8.3.3\nruff==0.6.9\nhttpx==0.27.2\n",
    "app/__init__.py": "",
    "app/main.py": 'from fastapi import FastAPI\n\napp = FastAPI(title="demo-py-fastapi")\n\n\n'
                   '@app.get("/health")\ndef health() -> dict[str, str]:\n'
                   '    return {"status": "ok"}\n',
    "app/config.py": "import yaml\n\n\ndef load(text: str) -> dict:\n"
                     "    return yaml.safe_load(text) or {}\n",
    "tests/test_main.py": "from fastapi.testclient import TestClient\n\nfrom app.main import app\n\n\n"
                          "def test_health() -> None:\n"
                          '    assert TestClient(app).get("/health").json() == {"status": "ok"}\n',
    "tests/test_config.py": 'from app.config import load\n\n\ndef test_load() -> None:\n'
                            '    assert load("a: 1") == {"a": 1}\n',
}

NODE_FILES = {
    ".nvmrc": "20\n",
    ".gitignore": GITIGNORE_NODE,
    ".eslintrc.json": '{"extends": "next/core-web-vitals"}\n',
    "jest.config.js": 'module.exports = { testEnvironment: "node" };\n',
    "package.json": """{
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
""",
    "app/layout.js": 'export const metadata = { title: "demo-next-app" };\n\n'
                     "export default function RootLayout({ children }) {\n  return (\n"
                     '    <html lang="en">\n      <body>{children}</body>\n    </html>\n  );\n}\n',
    "app/page.js": 'const sha = (process.env.NEXT_PUBLIC_COMMIT_SHA || "local build").slice(0, 7);\n'
                   'const buildTime = process.env.NEXT_PUBLIC_BUILD_TIME || "local build";\n\n'
                   'export default function Home() {\n  return (\n'
                   '    <main style={{ fontFamily: "system-ui, sans-serif", textAlign: "center", '
                   'padding: "4rem 1rem" }}>\n'
                   '      <h1 style={{ fontSize: "3.5rem" }}>Deployed by ShipIt ✅</h1>\n'
                   '      <p>\n        Commit: <code id="commit-sha">{sha}</code>\n      </p>\n'
                   '      <p>Build time (IST): {buildTime}</p>\n'
                   '      <p>Repo: demo-next-app</p>\n    </main>\n  );\n}\n',
    "next.config.js": "/** @type {import('next').NextConfig} */\nconst nextConfig = {\n"
                      '  output: "export",\n  basePath: "/demo-next-app",\n'
                      '  assetPrefix: "/demo-next-app/",\n  images: { unoptimized: true },\n'
                      "  trailingSlash: true,\n};\n\nmodule.exports = nextConfig;\n",
    "lib/greet.js": "function greet(name) {\n  return `Hello, ${name}!`;\n}\n\n"
                    "module.exports = { greet };\n",
    "lib/greet.test.js": 'const { greet } = require("./greet");\n\n'
                         'test("greets", () => {\n  expect(greet("Signify")).toBe("Hello, Signify!");\n});\n',
}


def write(root: Path, files: dict[str, str], name: str) -> None:
    for rel, text in {**files, "README.md": README.format(name=name)}.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = Path(args[0] if args else "../demo-repos").resolve()
    out.mkdir(parents=True, exist_ok=True)
    write(out / "demo-py-fastapi", PY_FILES, "demo-py-fastapi")
    # broken: PyYAML missing from requirements.txt -> ModuleNotFoundError: yaml in CI
    broken = {**PY_FILES, "requirements.txt": "fastapi==0.115.0\nuvicorn==0.30.6\n"}
    write(out / "demo-py-broken", broken, "demo-py-broken")
    write(out / "demo-next-app", NODE_FILES, "demo-next-app")
    if "--npm-lock" in sys.argv:
        subprocess.run("npm install --package-lock-only", cwd=out / "demo-next-app",
                       shell=True, check=True)
    print(f"demo repos written to {out}")


if __name__ == "__main__":
    main()
