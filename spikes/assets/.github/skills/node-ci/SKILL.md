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
