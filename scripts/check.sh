#!/usr/bin/env bash
# Run the test suites with one command. Run from anywhere. Tiers (ADR 0009):
#
#   scripts/check.sh --fast    # per change: Python suites, frontend lint + unit tests, Playwright @smoke tests and changed specs (mock)
#   scripts/check.sh --quick   # before merging a frontend PR: all of the above, full mock Playwright suite
#   scripts/check.sh           # before deploy: all suites, full mock Playwright suite; records the tree for deploy.sh
#   scripts/check.sh --real    # the same plus Playwright on the real app (opt-in, e.g. a new data release)
#
# Real-app tests run after a deploy, against the live site (deploy.sh runs --live), not before.
#   BASE_URL=http://... scripts/check.sh --live   # Playwright only, against a deployed site
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$ROOT/.build-cache/uv}"
export PW_OUTPUT_DIR="${PW_OUTPUT_DIR:-${TMPDIR:-/tmp}/pw-results}"
UVRUN=(uv run --no-project --python 3.12 --with-requirements backend/requirements.txt)

step() { printf '\n== %s ==\n' "$1"; }

if [[ "${1:-}" == "--live" ]]; then
  : "${BASE_URL:?BASE_URL is required with --live}"
  step "Playwright against $BASE_URL"
  (cd tests/frontend && EXPECT_PMTILES=1 npx playwright test)
  exit 0
fi

step "Pipeline tests"
if [[ -x pipeline/.venv/bin/python ]]; then
  pipeline/.venv/bin/python -m pytest -q tests/pipeline
else
  echo "pipeline/.venv missing: cd pipeline && uv venv && uv pip install -e '.[dev]'" >&2
  exit 1
fi

step "Backend + board tests"
"${UVRUN[@]}" --with-requirements tests/backend/requirements.txt python -m pytest -q tests/backend tests/board

step "Frontend lint (ESLint + Prettier)"
(cd frontend && npm run --silent lint)

step "Frontend unit tests (Vitest)"
(cd frontend && npm test --silent)

if [[ "${1:-}" == "--fast" ]]; then
  # @smoke tests, plus every test in a spec file changed against the last deployed commit
  # (BASE_REF, default origin/main), committed or not.
  base_ref="${BASE_REF:-origin/main}"
  base="$(git merge-base HEAD "$base_ref" 2>/dev/null || echo HEAD)"
  changed="$({ git diff --name-only "$base" -- tests/frontend; git ls-files --others --exclude-standard tests/frontend; } \
    | sed -n 's|^tests/frontend/\(.*\.spec\.ts\)$|\1|p' | sort -u | sed 's/\./\\./g' | paste -sd'|' -)"
  grep="@smoke${changed:+|$changed}"
  step "Frontend build + Playwright (contract mock, --grep '$grep')"
  (cd tests/frontend && npx playwright test --grep "$grep")
  step "Fast checks passed (not recorded: run --quick before merging, the full check before deploy)"
  exit 0
fi

step "Frontend build + Playwright (contract mock)"
(cd tests/frontend && npx playwright test)

if [[ "${1:-}" == "--real" ]]; then
  step "Playwright against the real app (release/ + backend)"
  EXPECT_PMTILES=1 "${UVRUN[@]}" python tests/e2e_local.py
fi

step "All checks passed"

# Remember which file contents passed the full run, so deploy.sh can skip re-testing them.
# The key is the git tree of the working copy (tracked + untracked, minus .gitignore): it
# equals the commit's tree once exactly these files are committed.
if [[ "${1:-}" != "--quick" ]]; then
  tmp_index="$(mktemp)"
  cp "$(git rev-parse --git-path index)" "$tmp_index"
  tree="$(GIT_INDEX_FILE="$tmp_index" git add -A . && GIT_INDEX_FILE="$tmp_index" git write-tree)"
  rm -f "$tmp_index"
  mkdir -p .build-cache
  echo "$tree" >> .build-cache/passed-trees
  echo "Recorded passing tree $tree"
fi
