# Sourced by check-test-delta.sh and check-doc-drift.sh; it does nothing when run
# on its own.
#
# Both read which changed files are tests from this one pattern, so a file one
# counts as a test is never reported by the other as undocumented or untested
# source.
TEST_PATTERN='^(core/tests/|core/mcp/tests/)|(^|/)test_.*\.py$|(^|/).+_test\.py$|^\.claude/hooks/tests/.*\.test\.(js|cjs)$'
