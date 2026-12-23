# Sourced by the pull request diff gates; it does nothing when run on its own.
#
# One pattern decides which changed files are tests. Every gate that separates
# tests from production source reads it here, so a file one gate counts as a
# test is never reported by another as untested or undocumented source.
TEST_PATTERN='^(core/tests/|core/mcp/tests/)|(^|/)test_.*\.py$|(^|/).+_test\.py$|^\.claude/hooks/tests/.*\.test\.(js|cjs)$'
