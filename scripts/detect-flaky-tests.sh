#!/bin/bash
set -euo pipefail

REPORT_DIR="${1:-.logs/flaky}"
mkdir -p "$REPORT_DIR"

RUN1_OUT="$REPORT_DIR/run1.txt"
RUN2_OUT="$REPORT_DIR/run2.txt"
RUN1_FAIL="$REPORT_DIR/run1_failed.txt"
RUN2_FAIL="$REPORT_DIR/run2_failed.txt"
DIFF_OUT="$REPORT_DIR/flaky_diff.txt"
REPEATED_OUT="$REPORT_DIR/repeated_failures.txt"

run_pytest_pass() {
  local label="$1"
  local output="$2"
  local status

  if pytest core/tests core/mcp/tests core/migrations/tests -q -m "not fuzz" --maxfail=0 >"$output" 2>&1; then
    status=0
  else
    status=$?
  fi

  # pytest exit 1 means tests ran and at least one failed. That does not stop
  # here: the second pass tells a steady failure from a flaky one.
  if [ "$status" -eq 5 ]; then
    echo "Flaky-test detector $label collected no tests; refusing a false green." >&2
    cat "$output" >&2
    return 1
  fi

  if [ "$status" -ne 0 ] && [ "$status" -ne 1 ]; then
    echo "Flaky-test detector $label could not run pytest successfully (exit $status)." >&2
    cat "$output" >&2
    return 1
  fi

  # pytest writes a comma after every summary count but the last ("87 failed,
  # 6964 passed, 2 deselected, 1 warning in 628.93s"), and the last is often a
  # "deselected" or "warning" that is not a test outcome. Without the comma
  # stripped, a full run totals zero and fails as "collected no tests".
  local outcome_count
  outcome_count="$(
    awk '
      {
        for (i = 1; i < NF; i++) {
          outcome = $(i + 1)
          sub(/,$/, "", outcome)
          if ($i ~ /^[0-9]+$/ && outcome ~ /^(passed|failed|skipped|xfailed|xpassed|error|errors)$/) {
            total += $i
          }
        }
      }
      END { print total + 0 }
    ' "$output"
  )"

  if [ "$outcome_count" -le 0 ]; then
    echo "Flaky-test detector $label collected no tests; refusing a false green." >&2
    cat "$output" >&2
    return 1
  fi
}

# A test whose fixture breaks is reported as ERROR, not FAILED, and pytest still
# exits 1. The "core/" keeps out captured log lines, which also start with ERROR.
list_failures() {
  sed -nE 's/^(FAILED|ERROR) (core\/[^ ]+).*/\2/p' "$1" | sort -u
}

echo "Running flaky-test detector (pass 1)..."
run_pytest_pass "pass 1" "$RUN1_OUT"
list_failures "$RUN1_OUT" >"$RUN1_FAIL"

echo "Running flaky-test detector (pass 2)..."
run_pytest_pass "pass 2" "$RUN2_OUT"
list_failures "$RUN2_OUT" >"$RUN2_FAIL"

verdict=0

comm -12 "$RUN1_FAIL" "$RUN2_FAIL" >"$REPEATED_OUT"
if [ -s "$REPEATED_OUT" ]; then
  echo "Tests failed in both passes. See $REPEATED_OUT"
  cat "$REPEATED_OUT"
  verdict=1
fi

if ! diff -u "$RUN1_FAIL" "$RUN2_FAIL" >"$DIFF_OUT"; then
  echo "Potential flaky tests detected. See $DIFF_OUT"
  cat "$DIFF_OUT"
  verdict=1
fi

if [ "$verdict" -eq 0 ]; then
  echo "No test failed in either pass."
fi
exit "$verdict"
