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
- `test`: `python -m pytest -q` (the profile command wins). Use `needs: []` so lint and test run in parallel.
- `build`: only for packages with a build backend (`python -m build`); skip for plain apps.
- `docker`: only if a Dockerfile exists; `needs` = every non-docker stage.

## Install
- Use `profile.install_cmd` verbatim. Dev tools (pytest, ruff) normally live in `requirements-dev.txt` or an extras group; the install command already includes them.

## Common CI failures (for fixing)
- `ModuleNotFoundError: No module named 'x'` -> the package is missing from requirements/pyproject. Map import name to PyPI name (`yaml` -> `PyYAML`, `PIL` -> `Pillow`, `cv2` -> `opencv-python`, `sklearn` -> `scikit-learn`) and add it to the dependency file the install command reads.
- `SyntaxError` on `match` or `X | Y` types -> the matrix Python version is too old; raise the version, do not rewrite app code.
- `ruff` complaining about formatting -> prefer adjusting lint config over editing application files; flag app-code edits for human review.
- `no tests ran` / exit code 5 -> tests path or `pytest.ini` misconfigured.
