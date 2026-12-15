# 0007: Frontend code is linted by ESLint and formatted by Prettier

- Status: Accepted
- Date: 2026-11-29
- Source: [Ours]

## Context

After the `main.ts` split the frontend is about 30 TypeScript modules, written by
several contributors. `tsc --noEmit` catches type errors and unused names, but
nothing caught `let` that should be `const`, and every file had its own line-wrapping habits,
so diffs mixed real changes with re-wrapping.

## Decision

- **ESLint 10** (flat config, `frontend/eslint.config.js`): `@eslint/js` recommended +
  `typescript-eslint` recommended (not the type-checked set: it would double the run time and
  `tsc` already covers types). `eslint-config-prettier` turns off every style rule, so ESLint
  only reports likely bugs.
- **Prettier 3**, `printWidth: 120`, otherwise defaults (double quotes, semicolons, trailing
  commas). It formats `.ts`, `.js`, `.mjs` and `.json`. CSS, HTML and Markdown are ignored
  (`frontend/.prettierignore`): `style.css` and `index.html` use a deliberate compact
  one-rule-per-line layout, and reformatting them would double their length for no gain.
- `npm run lint` (in `frontend/`) runs `eslint . && prettier --check .`; `npm run format`
  fixes both. `scripts/check.sh` runs `npm run lint` after the backend tests, so a lint
  failure stops the run before Playwright.
- The one-time reformat was its own commit. (`.git-blame-ignore-revs` was dropped on
  2026-12-15, when the repository history was squashed into one commit.)
- All versions are pinned exactly in `frontend/package.json`, like the rest of the frontend.

## Consequences

- Run `npm run format` in `frontend/` before committing frontend changes, or `check.sh` fails.
- A branch started before the reformat will conflict on touched lines: take your own version
  of the file, run `npm run format`, and commit.
- There is no CI yet, so the check only runs where `check.sh` runs.

## How we check it still holds

`(cd frontend && npm run lint)` passes on `main`, and takes a few seconds. If it grows past
~15 s or the rules produce mostly noise, revisit.
