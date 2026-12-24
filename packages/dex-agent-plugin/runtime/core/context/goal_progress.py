"""One rule for a quarter goal's percentage: its milestones decide it.

A goal without milestones keeps the number the person saved. Session start, the
Work MCP and the Career MCP all read goals through here. Standard library only:
session start and the portable plugin run it without Dex's dependencies.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any

# Goal anchors are written as ^<quarter>-goal-<n>, and two quarter shapes are in
# real use. Dex generates the calendar form (Q3-2026-goal-1) from the quarter
# label, but a vault whose quarters are fiscal writes the fiscal form
# (FY27-Q2-goal-1). The Work MCP already knows fiscal quarters exist: see its
# _fiscal_quarter_window() and the fiscal_year_start setting behind it.
#
# Matching only the calendar form does not fail loudly. The heading parser
# yields goal_id None, so every goal reports activity_known False, linked
# priorities and open task counts come back null, task-to-goal links go unread,
# and get_weekly_planning_context recommends adding IDs that are already on the
# line. Reported from a vault whose three goals all carried valid
# ^FY27-Q2-goal-N anchors and whose goal tracking had been silently dead.
#
# Deliberately narrow: two known shapes, not "anything before -goal-". A loose
# pattern would swallow a typo and make a broken anchor look linked, which is
# the same silent failure wearing different clothes.
GOAL_ID_QUARTER_PATTERN = r'(?:Q\d+-\d{4}|FY\d{2,4}-Q\d+)'
GOAL_ID_PATTERN = GOAL_ID_QUARTER_PATTERN + r'-goal-\d+'

# A status word may sit just before a goal's ID: "... · Moving ^Q4-2026-goal-4".
# It is skipped so the ID after it is still read.
_STATUS_BEFORE_ID = r'(?:\s+·\s+(?i:Not started|Moving|Slipping|At risk|Done))?'

HEADING_GOAL_RE = re.compile(
    r'###\s+(\d+)\.\s+(.+?)\s+—\s+\*\*(.+?)\*\*'
    + _STATUS_BEFORE_ID
    + r'(?:\s+\^(' + GOAL_ID_PATTERN + r'))?'
)
# The goal line Dex's desktop app writes: "- Title · Moving ^Q4-2026-goal-4",
# flush left with its details nested below. The ID must end the line, and a
# field such as "- Career goal: ^..." only points at a goal, so neither prose
# mentioning an ID nor a link becomes a goal. A checkbox is a milestone.
BULLETED_GOAL_RE = re.compile(
    r'[-*]\s+(?!\[[^\]]?\]\s)'
    r'(?!(?:\*\*)?(?i:Parent|Feeds|Quarterly goal|Career goal|Status|Lives in):)'
    r'(?P<title>.+?)'
    r'(?:\s+—\s+\*\*(?P<pillar>.+?)\*\*)?'
    + _STATUS_BEFORE_ID
    + r'\s+\^(?P<goal_id>' + GOAL_ID_PATTERN + r')\s*$'
)

# Bold labels that belong to the goal itself. Any other bold label that ends
# with a colon, once a milestone has been seen, starts a new section (carried
# work, notes, a side list). Checkboxes under that label are not milestones.
_GOAL_FIELD_LABELS = frozenset({
    "what success looks like",
    "success criteria",
    "key milestones",
    "progress",
    "career goal",
    "skills developing",
    "impact level",
})
_BOLD_LABEL_RE = re.compile(r'^\*\*([^*]+?)\*\*')
_GOAL_HEADING_RE = re.compile(r'^#{1,6}(?:[ \t]+\S|[ \t]*$)')
# A thematic break is three or more of the same marker, spaces allowed between.
# Exactly "---" is the common case; "----", "***", "___", and "- - -" are too.
_THEMATIC_BREAK_RE = re.compile(r'^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$')
_MILESTONE_RE = re.compile(r'-\s*\[([ xX])\]\s*(.+)')
# create_quarterly_goal and /quarter-plan write these when nobody named a
# milestone. Counting one would hold the goal at 0% and hide the saved number.
_PLACEHOLDER_MILESTONE_RE = re.compile(r'\[Milestone \d+\](?:\s+—\s+By \[[^\]]*\])?')


def line_ends_goal_body(line: str) -> bool:
    """True when this line starts a later section, not more of the goal.

    A heading or a divider ends the goal, so a checklist below it cannot
    become milestones of the goal above.
    """
    if line.endswith('\r'):
        line = line[:-1]
    if _GOAL_HEADING_RE.match(line):
        return True
    return _THEMATIC_BREAK_RE.match(line) is not None


def bulleted_goal_matcher(page: Iterable[str]) -> Callable[[str], re.Match[str] | None]:
    """Return a matcher for the lines of this page that start a bulleted goal.

    A bullet repeating a heading goal's ID refers to that goal, so it needs the
    IDs of every heading on the page.
    """
    heading_goal_ids = {
        match.group(4) for match in map(HEADING_GOAL_RE.match, page) if match
    }

    def match_bulleted_goal(line: str) -> re.Match[str] | None:
        match = BULLETED_GOAL_RE.match(line)
        if match and match.group('goal_id') not in heading_goal_ids:
            return match
        return None

    return match_bulleted_goal


def _bold_section_label(line: str) -> str | None:
    """Return a bold field label, such as ``Progress`` or ``Carried from last quarter``.

    A one-word emphasis line (``**important**``) is not a section. A label ends
    with a colon, which is how goal fields and trailing lists are written.
    """
    if line.endswith('\r'):
        line = line[:-1]
    match = _BOLD_LABEL_RE.match(line.strip())
    if not match:
        return None
    raw = match.group(1).strip()
    if not raw.endswith(':'):
        return None
    label = raw[:-1].strip()
    if not label:
        return None
    return label.casefold()


def read_milestones(body: Iterable[str]) -> list[dict[str, Any]]:
    """Read the milestones in a goal's body: the lines below its heading."""
    milestones: list[dict[str, Any]] = []
    saw_milestone = False
    for line in body:
        if line_ends_goal_body(line):
            break
        if match := _MILESTONE_RE.match(line.strip()):
            saw_milestone = True
            title = match.group(2).strip()
            if not _PLACEHOLDER_MILESTONE_RE.fullmatch(title):
                milestones.append({'title': title, 'completed': match.group(1) != ' '})
            continue
        label = _bold_section_label(line)
        if saw_milestone and label and label not in _GOAL_FIELD_LABELS:
            break
    return milestones


def milestone_progress(milestones: list[dict[str, Any]]) -> int | None:
    """Return the share of milestones ticked, or None when the goal has none."""
    if not milestones:
        return None
    # Rounded down, so 100% always means every milestone is ticked.
    return sum(1 for item in milestones if item['completed']) * 100 // len(milestones)


def progress_line(progress: int) -> str:
    emoji = '🟢' if progress >= 75 else '🟡' if progress >= 40 else '🔴'
    return f"**Progress:** {progress}% {emoji}"
