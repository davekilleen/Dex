#!/bin/bash
set -euo pipefail

BASE_REF="${GITHUB_BASE_REF:-main}"
# Plain fetch, never --depth=1: the base ref must carry enough ancestry for the
# `git merge-base` below. A --depth=1 fetch grafts the ref with no parents, so
# merge-base can't find the common ancestor and this gate fails with the exact
# "no common ancestor" error it prints. CI checks out at fetch-depth:0, so a
# full fetch of one ref is cheap.
git fetch origin "$BASE_REF" >/dev/null 2>&1 || true
if ! MERGE_BASE="$(git merge-base HEAD "origin/$BASE_REF")"; then
  echo "❌ check-test-delta.sh: cannot find a common ancestor between HEAD and origin/$BASE_REF. Your local history may be shallow — run: git fetch --unshallow origin — then retry." >&2
  exit 1
fi
# --diff-filter=ACMR drops deleted (D) files: removing dead code should not
# require adding a test.
CHANGED_FILES="$(git diff --name-only --diff-filter=ACMR "$MERGE_BASE...HEAD")"

if [ -z "$CHANGED_FILES" ]; then
  echo "No changed files detected."
  exit 0
fi

TEST_PATTERN='^(core/tests/|core/mcp/tests/)|(^|/)test_.*\.py$|(^|/).+_test\.py$|^\.claude/hooks/tests/.*\.test\.(js|cjs)$'

SOURCE_CHANGED="$(printf "%s\n" "$CHANGED_FILES" | \
  grep -E '^(core/.*\.py|\.claude/hooks/.*\.(js|cjs))$' | \
  grep -Ev "$TEST_PATTERN" || true)"

TEST_CHANGED="$(printf "%s\n" "$CHANGED_FILES" | \
  grep -E "$TEST_PATTERN" || true)"

if [ -z "$SOURCE_CHANGED" ]; then
  echo "No production-source delta requiring test changes."
  exit 0
fi

if [ -n "$TEST_CHANGED" ]; then
  echo "Test delta check passed."
  exit 0
fi

# Advisory only: warn, never block. Quality relies on reviewer judgment.
echo "::warning::Source changed without test updates (advisory). Consider adding or updating tests."
echo "Changed source files:"
printf "%s\n" "$SOURCE_CHANGED"
exit 0
