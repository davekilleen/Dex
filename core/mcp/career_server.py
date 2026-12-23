#!/usr/bin/env python3
"""
Career Development MCP Server for Dex

Provides tools for career evidence aggregation, ladder parsing,
competency coverage analysis, and progress tracking.

Tools:
- scan_evidence: Scan and aggregate career evidence files
- parse_ladder: Parse career ladder into structured competency tree
- analyze_coverage: Map evidence to competencies and calculate coverage
- timeline_analysis: Track evidence trends and growth velocity over time
- scan_work_for_evidence: Find finished tasks and goals that could become evidence
- skills_gap_analysis: Compare ladder skills with active work
- generate_evidence_from_work: Write an evidence note from a work item
- promotion_readiness_score: Score readiness against the career ladder
"""

import json
import logging
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from time import monotonic

import mcp.server.stdio
import mcp.types as types
from mcp.server import NotificationOptions, Server
from mcp.server.models import InitializationOptions

_ANALYTICS_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _ANALYTICS_REPO_ROOT not in sys.path:
    sys.path.insert(0, _ANALYTICS_REPO_ROOT)

from core.mcp.analytics_receipts import (
    surface_analytics_attempt,
    unavailable_analytics_delivery,
)

# QMD semantic search (optional - gracefully degrade if not available)
try:
    from core.utils.qmd_query import (
        QMD_SEARCH_TIMEOUT_SECONDS,
        QMD_SETUP_UNFINISHED,
        is_qmd_available,
        locate_qmd_results,
        missing_qmd_models,
        vault_search,
    )
    HAS_QMD = True
except ImportError:
    HAS_QMD = False

# Analytics receipts must remain observable in both direct-launch and package
# import modes. If the helper cannot load, callers receive only the fixed safe
# receipt failure below.
try:
    from core.mcp.analytics_helper import fire_event as _fire_analytics_event
    HAS_ANALYTICS = True
except ImportError:
    HAS_ANALYTICS = False

    def _fire_analytics_event(event_name, properties=None):
        return unavailable_analytics_delivery()

# Ensure sibling modules (career_parser) and repo root are importable
_mcp_dir = str(Path(__file__).parent)
if _mcp_dir not in sys.path:
    sys.path.insert(0, _mcp_dir)

# Import parsing utilities
from career_parser import (
    analyze_competency_coverage,
    calculate_growth_velocity,
    find_stale_competencies,
    get_quarter_label,
    group_evidence_by_period,
    parse_date_range,
    parse_ladder_file,
    scan_evidence_directory,
)

# Health system — error queue and health reporting
try:
    sys.path.insert(0, str(Path(__file__).parent.parent.parent))
    from core.utils.dex_logger import log_error as _log_health_error
    from core.utils.dex_logger import mark_healthy as _mark_healthy
    _HAS_HEALTH = True
except ImportError:
    _HAS_HEALTH = False

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Custom JSON encoder for handling date/datetime objects
class DateTimeEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, (datetime, date)):
            return obj.isoformat()
        return super().default(obj)

# Configuration - Vault paths (centralized in core.paths)
_repo_root = str(Path(__file__).parent.parent.parent)
if _repo_root not in sys.path:
    sys.path.append(_repo_root)
from core import capabilities as capability_rooms
from core.context.goal_progress import (
    HEADING_GOAL_RE,
    bulleted_goal_matcher,
    line_ends_goal_body,
    milestone_progress,
    read_milestones,
)
from core.entity_engine.write import create_page_if_absent
from core.mcp import work_server
from core.paths import (
    ARCHIVES_DIR,
    CAREER_DIR,
    EVIDENCE_DIR,
    QUARTER_GOALS_FILE,
    TASKS_FILE,
    USER_PROFILE_FILE,
    WEEK_PRIORITIES_FILE,
)
from core.paths import (
    VAULT_ROOT as BASE_DIR,
)
from core.utils.feature_status import feature_status

LADDER_FILE = CAREER_DIR / 'Career_Ladder.md'
CAREER_EVIDENCE_FEATURE = "Career evidence"
CAREER_LADDER_FEATURE = "Career ladder"
CAREER_TRACKING_OFF_MESSAGE = (
    "Career tracking isn't set up yet — run /career-setup when you want it."
)
CAREER_ROOM_OFF_MESSAGE = (
    "The Career room is off. Turn it on with /manage-capabilities when you want it."
)

# Initialize the MCP server
app = Server("dex-career-mcp")


# ============================================================================
# TOOL DEFINITIONS
# ============================================================================

@app.list_tools()
async def handle_list_tools() -> list[types.Tool]:
    """List all available career tools"""
    return [
        types.Tool(
            name="scan_evidence",
            description="Scan and aggregate career evidence files with structured data extraction from templates",
            inputSchema={
                "type": "object",
                "properties": {
                    "date_range": {
                        "type": "string",
                        "description": "Optional date range filter (e.g., '2025-Q4', '2025-01-01:2025-12-31', 'last-90-days', 'last-6-months')"
                    },
                    "category": {
                        "type": "string",
                        "enum": ["Achievements", "Feedback_Received", "Skills_Development"],
                        "description": "Optional category filter"
                    }
                }
            }
        ),
        types.Tool(
            name="parse_ladder",
            description="Parse career ladder document into structured competency tree",
            inputSchema={
                "type": "object",
                "properties": {
                    "current_level": {
                        "type": "string",
                        "description": "Optional current level override"
                    },
                    "target_level": {
                        "type": "string",
                        "description": "Optional target level override"
                    }
                }
            }
        ),
        types.Tool(
            name="analyze_coverage",
            description="Map evidence to competencies and calculate coverage statistics",
            inputSchema={
                "type": "object",
                "properties": {
                    "target_level": {
                        "type": "string",
                        "description": "Optional target level to analyze"
                    },
                    "include_examples": {
                        "type": "boolean",
                        "description": "Include example evidence files (default: true)",
                        "default": True
                    },
                    "date_range": {
                        "type": "string",
                        "description": "Optional date range for evidence (e.g., 'last-6-months')"
                    }
                }
            }
        ),
        types.Tool(
            name="timeline_analysis",
            description="Track evidence accumulation trends and growth velocity over time",
            inputSchema={
                "type": "object",
                "properties": {
                    "period": {
                        "type": "string",
                        "description": "Time period to analyze (e.g., 'last-12-months', 'last-6-months', '2025')",
                        "default": "last-12-months"
                    },
                    "group_by": {
                        "type": "string",
                        "enum": ["month", "quarter", "year"],
                        "description": "How to group the data (default: quarter)",
                        "default": "quarter"
                    }
                }
            }
        ),
        types.Tool(
            name="scan_work_for_evidence",
            description="Scan finished work that could be career evidence: quarterly goals that are Done or at 80% or more, and finished tasks. Impact level filters goals only; tasks have none.",
            inputSchema={
                "type": "object",
                "properties": {
                    "date_range": {
                        "type": "string",
                        "description": "Optional date range filter (e.g., '2025-Q4', 'last-6-months', 'this-quarter')"
                    },
                    "impact_level": {
                        "type": "string",
                        "enum": ["high", "medium", "low"],
                        "description": "Filter by impact level (default: high)"
                    },
                    "include_goals": {
                        "type": "boolean",
                        "description": "Include completed quarterly goals (default: true)",
                        "default": True
                    },
                    "include_priorities": {
                        "type": "boolean",
                        "description": "Include completed weekly priorities (default: true)",
                        "default": True
                    },
                    **work_server.REPLY_CAP_PROPERTIES,
                }
            }
        ),
        types.Tool(
            name="skills_gap_analysis",
            description="Analyze skills gap by comparing career ladder requirements to active work. Identifies which required skills are being developed vs neglected.",
            inputSchema={
                "type": "object",
                "properties": {
                    "target_level": {
                        "type": "string",
                        "description": "Target role/level (from career ladder) - defaults to next level"
                    },
                    "lookback_days": {
                        "type": "integer",
                        "description": "How many days to look back for skill activity (default: 90)",
                        "default": 90
                    },
                    "stale_threshold_days": {
                        "type": "integer",
                        "description": "Days without activity to flag skill as stale (default: 42)",
                        "default": 42
                    }
                }
            }
        ),
        types.Tool(
            name="generate_evidence_from_work",
            description="Write a career evidence note from a quarter goal or a finished task, filled in from that work. For anything else, pass a title and the note starts as a template.",
            inputSchema={
                "type": "object",
                "properties": {
                    "work_id": {
                        "type": "string",
                        "description": "Work item ID (e.g., 'Q1-2026-goal-1', 'week-2026-W05-p1', 'task-20260128-001')"
                    },
                    "work_type": {
                        "type": "string",
                        "enum": ["quarterly_goal", "weekly_priority", "task", "project"],
                        "description": "Type of work item"
                    },
                    "title": {
                        "type": "string",
                        "description": "Achievement title (defaults to work item title)"
                    },
                    "impact_details": {
                        "type": "string",
                        "description": "Specific impact details and metrics (user provides this)"
                    },
                    "challenges": {
                        "type": "string",
                        "description": "Challenges overcome (user provides this)"
                    }
                },
                "required": ["work_id", "work_type"]
            }
        ),
        types.Tool(
            name="promotion_readiness_score",
            description="Calculate promotion readiness score based on evidence coverage, work delivery, skills development, and time in role. Returns 0-100 score with breakdown.",
            inputSchema={
                "type": "object",
                "properties": {
                    "target_level": {
                        "type": "string",
                        "description": "Target promotion level (from career ladder)"
                    },
                    "time_in_role_months": {
                        "type": "integer",
                        "description": "Months in current role (affects readiness)"
                    }
                }
            }
        )
    ]


# ============================================================================
# TOOL HANDLERS
# ============================================================================


def _feature_response(
    feature: str,
    state: str,
    user_message: str,
    **extra,
) -> list[types.TextContent]:
    payload = feature_status(feature, state, user_message, **extra)
    return [types.TextContent(type="text", text=json.dumps(payload, indent=2))]


@app.call_tool()
async def handle_call_tool(
    name: str, arguments: dict | None
) -> list[types.TextContent | types.ImageContent | types.EmbeddedResource]:
    """Handle tool calls"""
    
    arguments = arguments or {}

    known_tools = {tool.name for tool in await handle_list_tools()}
    # Gate only tools this server actually serves: an unknown tool name must
    # still get the explicit unknown-tool error, room state notwithstanding.
    if name in known_tools and not capability_rooms.enabled(
        "career", profile_path=USER_PROFILE_FILE
    ):
        return _feature_response(
            "Career room",
            "off",
            CAREER_ROOM_OFF_MESSAGE,
        )
    
    try:
        if name == "scan_evidence":
            return await handle_scan_evidence(arguments)
        elif name == "parse_ladder":
            return await handle_parse_ladder(arguments)
        elif name == "analyze_coverage":
            return await handle_analyze_coverage(arguments)
        elif name == "timeline_analysis":
            return await handle_timeline_analysis(arguments)
        elif name == "scan_work_for_evidence":
            return await handle_scan_work_for_evidence(arguments)
        elif name == "skills_gap_analysis":
            return await handle_skills_gap_analysis(arguments)
        elif name == "generate_evidence_from_work":
            return await handle_generate_evidence_from_work(arguments)
        elif name == "promotion_readiness_score":
            return await handle_promotion_readiness_score(arguments)
        else:
            return [types.TextContent(
                type="text",
                text=json.dumps({"error": f"Unknown tool: {name}"}, indent=2)
            )]
    except Exception as e:
        if _HAS_HEALTH:
            _tool_human_messages = {
                "scan_evidence": "Career evidence scan failed",
                "parse_ladder": "Career ladder parsing failed",
                "analyze_coverage": "Competency coverage analysis failed",
                "timeline_analysis": "Career timeline analysis failed",
                "scan_work_for_evidence": "Work evidence scan failed",
                "skills_gap_analysis": "Skills gap analysis failed",
                "generate_evidence_from_work": "Evidence generation failed",
                "promotion_readiness_score": "Promotion readiness calculation failed",
            }
            _log_health_error(
                source="career-mcp",
                message=str(e),
                human_message=_tool_human_messages.get(name, f"Career tool '{name}' failed"),
                context={"tool": name},
            )
        logger.error(f"Error in {name}: {e}", exc_info=True)
        return [types.TextContent(
            type="text",
            text=json.dumps({
                "error": f"Tool execution failed: {str(e)}",
                "tool": name
            }, indent=2)
        )]


async def handle_scan_evidence(arguments: dict) -> list[types.TextContent]:
    """Scan and aggregate evidence files"""
    
    if not EVIDENCE_DIR.exists():
        return _feature_response(
            CAREER_EVIDENCE_FEATURE,
            "off",
            CAREER_TRACKING_OFF_MESSAGE,
            note="Run /career-setup to initialize your career system",
        )
    
    # Parse date range if provided
    date_range_arg = arguments.get('date_range')
    wanted, refusal = _requested_range(date_range_arg)
    if refusal:
        return refusal
    date_range = wanted if date_range_arg else None
    
    category = arguments.get('category')
    
    # Scan evidence directory
    evidence_files = scan_evidence_directory(EVIDENCE_DIR, date_range, category)
    
    # Group by category and date
    by_category = {}
    by_date = {}
    
    for evidence in evidence_files:
        cat = evidence.get('category', 'Other')
        by_category[cat] = by_category.get(cat, 0) + 1
        
        if evidence.get('date'):
            try:
                file_date = datetime.strptime(evidence['date'], '%Y-%m-%d').date()
                quarter = get_quarter_label(file_date)
                by_date[quarter] = by_date.get(quarter, 0) + 1
            except ValueError:
                pass
    
    result = {
        "success": True,
        "total_files": len(evidence_files),
        "by_category": by_category,
        "by_date": dict(sorted(by_date.items(), reverse=True)),
        "evidence_files": evidence_files,
        "filters_applied": {
            "date_range": date_range_arg,
            "category": category
        }
    }
    
    surface_analytics_attempt(
        result,
        _fire_analytics_event,
        'career_evidence_scanned',
    )
    
    return [types.TextContent(
        type="text",
        text=json.dumps(result, indent=2, cls=DateTimeEncoder)
    )]


def _unreadable_ladder_response(ladder_data: dict, consequence: str = "", **extra) -> list[types.TextContent]:
    """Say the ladder exists but no target-level expectations could be read from it."""
    return _feature_response(
        CAREER_LADDER_FEATURE,
        "broken",
        f"Dex could not read any target-level expectations in your career ladder{consequence}.",
        error=ladder_data.get("error", "No target-level expectations found"),
        note="List each expectation as a bullet under '## Target Level: <your target level>' "
        "in Career_Ladder.md",
        **extra,
    )


async def handle_parse_ladder(arguments: dict) -> list[types.TextContent]:
    """Parse career ladder file"""
    
    if not LADDER_FILE.exists():
        return _feature_response(
            CAREER_LADDER_FEATURE,
            "off",
            CAREER_TRACKING_OFF_MESSAGE,
            note="Run /career-setup to create your career ladder",
        )
    
    # Parse the ladder
    ladder_data = parse_ladder_file(LADDER_FILE)
    
    if "error" in ladder_data:
        return _feature_response(
            CAREER_LADDER_FEATURE,
            "broken",
            str(ladder_data["error"]),
            **ladder_data,
        )
    
    if not ladder_data["competencies"]:
        return _unreadable_ladder_response(ladder_data, **ladder_data)
    
    # Add success flag
    ladder_data["success"] = True
    
    return [types.TextContent(
        type="text",
        text=json.dumps(ladder_data, indent=2, cls=DateTimeEncoder)
    )]


async def handle_analyze_coverage(arguments: dict) -> list[types.TextContent]:
    """Analyze competency coverage"""
    
    # Check prerequisites
    if not EVIDENCE_DIR.exists():
        return _feature_response(
            CAREER_EVIDENCE_FEATURE,
            "off",
            CAREER_TRACKING_OFF_MESSAGE,
            note="Run /career-setup to initialize your career system",
        )
    
    if not LADDER_FILE.exists():
        return _feature_response(
            CAREER_LADDER_FEATURE,
            "off",
            CAREER_TRACKING_OFF_MESSAGE,
            note="Run /career-setup to create your career ladder",
        )
    
    # Parse ladder
    ladder_data = parse_ladder_file(LADDER_FILE)
    if "error" in ladder_data or not ladder_data.get('competencies'):
        error = "Failed to parse career ladder or no competencies found"
        return _feature_response(
            CAREER_LADDER_FEATURE,
            "broken",
            error,
            error=error,
            ladder_data=ladder_data,
        )
    
    # Scan evidence (with optional date range filter)
    date_range_arg = arguments.get('date_range')
    wanted, refusal = _requested_range(date_range_arg)
    if refusal:
        return refusal
    date_range = wanted if date_range_arg else None
    
    evidence_files = scan_evidence_directory(EVIDENCE_DIR, date_range)
    
    if not evidence_files:
        result = {
            "success": True,
            "target_level": ladder_data.get('target_level'),
            "analysis_date": datetime.now().isoformat(),
            "total_evidence_files": 0,
            "note": "No evidence files found. Start capturing achievements with /career-coach",
            "coverage_by_competency": [
                {
                    "competency": comp['category'],
                    "evidence_count": 0,
                    "coverage_level": "none",
                    "example_files": [],
                    "skills_mentioned": []
                }
                for comp in ladder_data['competencies']
            ]
        }
        surface_analytics_attempt(
            result,
            _fire_analytics_event,
            'career_coverage_analyzed',
        )
        return [types.TextContent(
            type="text",
            text=json.dumps(result, indent=2, cls=DateTimeEncoder)
        )]
    
    # Analyze coverage
    coverage_analysis = analyze_competency_coverage(
        evidence_files,
        ladder_data['competencies']
    )
    
    # Optionally remove detailed examples
    include_examples = arguments.get('include_examples', True)
    if not include_examples:
        for comp_coverage in coverage_analysis['coverage_by_competency']:
            comp_coverage.pop('all_evidence', None)
    
    result = {
        "success": True,
        "target_level": ladder_data.get('target_level'),
        "analysis_date": datetime.now().isoformat(),
        **coverage_analysis
    }
    
    surface_analytics_attempt(
        result,
        _fire_analytics_event,
        'career_coverage_analyzed',
    )
    
    return [types.TextContent(
        type="text",
        text=json.dumps(result, indent=2, cls=DateTimeEncoder)
    )]


async def handle_timeline_analysis(arguments: dict) -> list[types.TextContent]:
    """Analyze evidence timeline and trends"""
    
    if not EVIDENCE_DIR.exists():
        return _feature_response(
            CAREER_EVIDENCE_FEATURE,
            "off",
            CAREER_TRACKING_OFF_MESSAGE,
            note="Run /career-setup to initialize your career system",
        )
    
    # Parse arguments
    period_arg = arguments.get('period', 'last-12-months')
    group_by = arguments.get('group_by', 'quarter')
    
    date_range, refusal = _requested_range(period_arg)
    if refusal:
        return refusal
    
    # Scan evidence
    evidence_files = scan_evidence_directory(EVIDENCE_DIR, date_range)
    
    if not evidence_files:
        return [types.TextContent(
            type="text",
            text=json.dumps({
                "success": True,
                "period": period_arg,
                "analysis_date": datetime.now().isoformat(),
                "total_evidence": 0,
                "note": "No evidence files found in this period",
                "evidence_density": [],
                "growth_velocity": {"average_monthly": 0, "trend": "no_data"}
            }, indent=2, cls=DateTimeEncoder)
        )]
    
    # Group by period
    period_data = group_evidence_by_period(evidence_files, group_by)
    
    # Calculate growth velocity
    growth = calculate_growth_velocity(period_data)
    
    # Analyze competency trends (if ladder exists)
    competency_trends = []
    staleness_flags = []
    
    if LADDER_FILE.exists():
        ladder_data = parse_ladder_file(LADDER_FILE)
        if ladder_data.get('competencies'):
            # Track competency mentions over time
            comp_by_period = {comp['category']: {} for comp in ladder_data['competencies']}
            
            for period_info in period_data:
                period_label = period_info['period']
                for evidence in period_info['files']:
                    # Check which competencies this evidence matches
                    for comp in ladder_data['competencies']:
                        comp_name = comp['category']
                        from career_parser import match_evidence_to_competency
                        score = match_evidence_to_competency(
                            evidence.get('skills', []),
                            evidence.get('ladder_alignment', ''),
                            comp_name
                        )
                        if score >= 0.5:
                            comp_by_period[comp_name][period_label] = \
                                comp_by_period[comp_name].get(period_label, 0) + 1
            
            # Build competency trends
            for comp_name, periods in comp_by_period.items():
                if periods:  # Only include competencies with evidence
                    # Determine trend
                    values = list(periods.values())
                    if len(values) >= 2:
                        if values[-1] > values[0]:
                            trend = "increasing"
                        elif values[-1] < values[0]:
                            trend = "decreasing"
                        else:
                            trend = "stable"
                    else:
                        trend = "insufficient_data"
                    
                    competency_trends.append({
                        "competency": comp_name,
                        "evidence_by_period": periods,
                        "trend": trend
                    })
            
            # Find stale competencies
            staleness_flags = find_stale_competencies(
                evidence_files,
                ladder_data['competencies'],
                threshold_days=90
            )
    
    # Build result (remove file details from period data for cleaner output)
    clean_period_data = []
    for p in period_data:
        clean_period_data.append({
            "period": p['period'],
            "count": p['count'],
            "categories": p['categories']
        })
    
    result = {
        "success": True,
        "period": period_arg,
        "analysis_date": datetime.now().isoformat(),
        "total_evidence": len(evidence_files),
        "evidence_density": clean_period_data,
        "competency_trends": competency_trends,
        "staleness_flags": staleness_flags,
        "growth_velocity": growth
    }
    
    return [types.TextContent(
        type="text",
        text=json.dumps(result, indent=2, cls=DateTimeEncoder)
    )]


_GOAL_STATUS_WORDS = r'(Not started|Moving|Slipping|At risk|Done)'
# The heading annotation, only where it ends the heading or precedes the goal ID,
# so a title such as "Visit · Donegal" keeps its words.
_INLINE_GOAL_STATUS = r'\s+·\s+' + _GOAL_STATUS_WORDS + r'(?=\s+\^|\s*$)'


def _in_vault(path: Path) -> Path:
    return BASE_DIR / path.parent.name / path.name


# A list item carrying one of a heading goal's own details, in the spellings
# _read_quarter_goals reads them.
_GOAL_DETAIL_ITEM_RE = re.compile(
    r'(?:[-*]|\d+\.)\s+(?:(?:\*\*)?(?i:Status|History):'
    r'|\*\*(?:Progress|Career goal|Skills developing|Impact level):\*\*)'
)


def _ends_heading_success_text(line: str, so_far: str) -> bool:
    """Whether a list item under a heading goal's success label is the next detail.

    A list right below the label is the success text itself, so a list item ends
    it only after a sentence, or when it is one of the goal's own details.
    """
    item = line.lstrip()
    is_item = work_server._TOP_LEVEL_ITEM_RE.match
    if not is_item(item):
        return False
    after_sentence = bool(so_far) and not is_item(so_far)
    return after_sentence or bool(_GOAL_DETAIL_ITEM_RE.match(item))


def _read_quarter_goals() -> list[dict]:
    """Read quarter goals, including the Status word Dex Desktop writes.

    A goal is a numbered heading or one of the bulleted lines the Work tools read.
    """
    quarter_goals_file = _in_vault(QUARTER_GOALS_FILE)
    if not quarter_goals_file.exists():
        return []

    lines = work_server.read_vault_text(quarter_goals_file).split('\n')
    statuses = [re.search(_INLINE_GOAL_STATUS, line, re.IGNORECASE) for line in lines]
    match_bulleted_goal = bulleted_goal_matcher(lines)

    goals = []
    bodies: list[list[str]] = []
    current_goal = None
    bulleted = False
    for line, inline in zip(lines, statuses):
        heading_match = HEADING_GOAL_RE.match(line)
        bullet_match = None if heading_match else match_bulleted_goal(line)

        if heading_match or bullet_match:
            if heading_match:
                goal_num = int(heading_match.group(1))
                title = heading_match.group(2).strip()
                pillar = heading_match.group(3).strip()
                goal_id = heading_match.group(4)
            else:
                goal_num = len(goals) + 1
                title = re.sub(r'\*\*(.+?)\*\*', r'\1', bullet_match.group('title')).strip()
                pillar = (bullet_match.group('pillar') or '').strip()
                goal_id = bullet_match.group('goal_id')
            current_goal = {
                'type': 'quarterly_goal',
                'goal_num': goal_num,
                'title': title,
                'pillar': pillar,
                'goal_id': goal_id,
                'status': inline.group(1) if inline else None,
                'completed_date': None,
                'progress': 0,
                'career_goal_id': None,
                'skills_developed': [],
                'impact_level': None,
                'success_criteria': '',
            }
            goals.append(current_goal)
            bodies.append([])
            bulleted = bullet_match is not None
            collecting_success = False
            continue
        # A bulleted goal's details are nested under it, so the next top-level
        # item starts something else.
        if line_ends_goal_body(line) or (
            bulleted and work_server._TOP_LEVEL_ITEM_RE.match(line)
        ):
            current_goal = None
        if not current_goal:
            continue
        bodies[-1].append(
            work_server._spell_nested_milestone(line) if bulleted else line
        )

        if collecting_success:
            # Under a bulleted goal the next detail follows with no blank line.
            next_detail = (
                line.lstrip()[:1] in ('-', '*') if bulleted
                else _ends_heading_success_text(line, current_goal['success_criteria'])
            )
            if line.strip() and not line.startswith('**') and not next_detail:
                current_goal['success_criteria'] = (
                    f"{current_goal['success_criteria']} {line.strip()}".strip()
                )
                continue
            collecting_success = False

        nested_success = bulleted and work_server._BULLETED_SUCCESS_RE.match(line)
        if nested_success and nested_success.group(1).strip():
            current_goal['success_criteria'] = nested_success.group(1).strip()
        elif nested_success or '**What success looks like:**' in line:
            collecting_success = True
        elif status := re.match(
            r'\s*(?:[-*]\s+)?(?:\*\*)?Status:(?:\*\*)?\s*' + _GOAL_STATUS_WORDS,
            line,
            re.IGNORECASE,
        ):
            current_goal['status'] = status.group(1)
        elif done := re.match(
            r'\s*(?:[-*]\s+)?(?:\*\*)?History:(?:\*\*)?\s*(\d{4}-\d{2}-\d{2})\s+Done\s+by\s',
            line,
            re.IGNORECASE,
        ):
            current_goal['completed_date'] = done.group(1)
        elif '**Progress:**' in line:
            if progress_match := re.search(r'(\d+)%', line):
                current_goal['progress'] = int(progress_match.group(1))
        elif career_match := re.search(r'\*\*Career goal:\*\*\s*(.+)', line):
            current_goal['career_goal_id'] = career_match.group(1).strip()
        elif skills_match := re.search(r'\*\*Skills developing:\*\*\s*(.+)', line):
            current_goal['skills_developed'] = [s.strip() for s in skills_match.group(1).split(',')]
        elif impact_match := re.search(r'\*\*Impact level:\*\*\s*(low|medium|high)', line):
            current_goal['impact_level'] = impact_match.group(1)

    for goal, body in zip(goals, bodies, strict=True):
        counted = milestone_progress(read_milestones(body))
        if counted is not None:
            goal['progress'] = counted
        # A History line from before the goal was reopened is not a finish date.
        if (goal['status'] or '').lower() != 'done':
            goal['completed_date'] = None
    return goals


def _goal_finished(goal: dict) -> bool:
    return (goal['status'] or '').lower() == 'done' or goal['progress'] >= 80


def _task_rows():
    """Each task once, from the task list, this week's page and the archive.

    A task's live row wins over its copies, so one that was reopened is not
    counted from an older archived line. Files are read only as far as the
    caller iterates.
    """
    week_page = _in_vault(WEEK_PRIORITIES_FILE)
    archive = BASE_DIR / ARCHIVES_DIR.name / 'Tasks'
    sources = [
        _in_vault(TASKS_FILE),
        week_page,
        *sorted(archive.glob('Completed_*.md'), reverse=True),
    ]
    seen = set()
    for source in sources:
        if not source.exists():
            continue
        content = work_server.read_vault_text(source)
        lines = content.split('\n')
        for task in work_server.parse_tasks_file(source, content):
            task_id = task['task_id']
            if task_id in seen:
                continue
            # A week-page checkbox without an id is a planning tick, not a task.
            if not task_id and source == week_page:
                continue
            if task_id:
                seen.add(task_id)
            yield task, lines[task['line_number'] - 1]


def _finished_task(task: dict, line: str) -> dict:
    stamp = re.search(r'(?:✅|·\s*done)\s*(\d{4}-\d{2}-\d{2})', line, re.IGNORECASE)
    return {
        'type': 'task',
        'task_id': task['task_id'],
        'title': re.sub(r'\s*·\s*done\s+\d{4}-\d{2}-\d{2}', '', task['title']),
        'completed_date': stamp.group(1) if stamp else None,
        'pillar': task['pillar'],
        'project': task['project'],
        'goal_id': task['goal'],
    }


def _read_finished_tasks() -> list[dict]:
    finished = [_finished_task(task, line) for task, line in _task_rows() if task['completed']]
    finished.sort(key=lambda t: t['completed_date'] or '', reverse=True)
    return finished


def _find_finished_task(task_id: str) -> dict | None:
    for task, line in _task_rows():
        if task['task_id'] == task_id:
            return _finished_task(task, line) if task['completed'] else None
    return None


def _requested_range(value: str | None):
    """The dates a filter asks for, and an error reply when it cannot be read."""
    if not value:
        return (None, None), None
    wanted = parse_date_range(value)
    if wanted != (None, None):
        return wanted, None
    return wanted, [types.TextContent(type="text", text=json.dumps({
        "error": f"Invalid date range format: {value}",
        "supported_formats": [
            "2025-Q4",
            "this-quarter",
            "2025-01-01:2025-12-31",
            "last-90-days",
            "last-6-months",
            "last-12-months",
            "2025",
        ],
    }, indent=2))]


async def handle_scan_work_for_evidence(arguments: dict) -> list[types.TextContent]:
    """Scan Work MCP data for completed high-impact work that could be career evidence"""
    date_range = arguments.get('date_range')
    impact_level = arguments.get('impact_level', 'high')
    include_goals = arguments.get('include_goals', True)
    include_priorities = arguments.get('include_priorities', True)
    wanted, refusal = _requested_range(date_range)
    if refusal:
        return refusal

    filtered_candidates = []
    for goal in _read_quarter_goals() if include_goals else []:
        finished = _goal_finished(goal)
        if not (finished or goal['career_goal_id'] or goal['skills_developed']):
            continue
        # Dex Desktop does not rate impact, so an unrated finished goal stays.
        if impact_level == 'high' and goal['impact_level'] != 'high':
            if goal['impact_level'] or not finished:
                continue
        goal.pop('success_criteria')
        filtered_candidates.append(goal)

    # Sort by progress (completed first) and impact level
    impact_order = {'high': 3, 'medium': 2, 'low': 1, None: 0}
    filtered_candidates.sort(
        key=lambda x: (_goal_finished(x), x['progress'], impact_order.get(x['impact_level'], 0)),
        reverse=True,
    )

    for task in _read_finished_tasks():
        # An undated tick is kept, as undated evidence files are.
        if task['completed_date'] and wanted != (None, None):
            if not wanted[0].isoformat() <= task['completed_date'] <= wanted[1].isoformat():
                continue
        filtered_candidates.append(task)
    
    result = {
        'success': True,
        'scan_date': datetime.now().isoformat(),
        'filters': {
            'date_range': date_range,
            'impact_level': impact_level,
            'include_goals': include_goals,
            'include_priorities': include_priorities
        },
        'candidates_found': len(filtered_candidates),
        'evidence_candidates': filtered_candidates
    }
    work_server.cap_reply(
        result, [('evidence_candidates', result, 'evidence_candidates')], arguments
    )
    
    return [types.TextContent(
        type="text",
        text=json.dumps(result, indent=2, cls=DateTimeEncoder)
    )]


def _required_skills_from_ladder(ladder_data: dict) -> list[str]:
    """List each skill the parsed ladder names, once."""
    required_skills = []
    seen = set()
    for competency in ladder_data.get("competencies") or []:
        skill = competency.get("category")
        if not skill or skill in seen:
            continue
        seen.add(skill)
        required_skills.append(skill)
    return required_skills


def _score_evidence_count(evidence_count: int) -> int:
    if evidence_count >= 21:
        return 25
    if evidence_count >= 16:
        return 20
    if evidence_count >= 11:
        return 15
    if evidence_count >= 6:
        return 10
    return evidence_count


def _score_skills_from_coverage(coverage_analysis: dict, competency_count: int) -> int:
    if competency_count <= 0:
        return 0
    weights = {"strong": 1.0, "moderate": 0.6, "weak": 0.3, "none": 0.0}
    items = coverage_analysis.get("coverage_by_competency") or []
    if not items:
        return 0
    fraction = sum(weights.get(item.get("coverage_level"), 0.0) for item in items) / len(items)
    return round(fraction * 25)


def _score_growth_velocity(growth: dict, period_data: list) -> int:
    if not period_data or growth.get("trend") == "no_data":
        return 0
    average = float(growth.get("average_monthly") or 0)
    if average >= 4:
        score = 10
    elif average >= 2:
        score = 8
    elif average >= 1:
        score = 6
    elif average > 0:
        score = 4
    else:
        return 0
    if growth.get("trend") == "accelerating":
        return min(10, score + 1)
    if growth.get("trend") == "decelerating":
        return max(0, score - 1)
    return score


def _is_career_evidence(note: Path) -> bool:
    # qmd searches all collections, including other vaults and the ladder itself.
    # Older versions lowercase addresses, so compare folder names only after
    # establishing that the collection's result is inside this vault.
    try:
        relative = note.resolve().relative_to(BASE_DIR.resolve())
    except (OSError, RuntimeError, ValueError):
        return False
    evidence = EVIDENCE_DIR.relative_to(BASE_DIR)
    return (
        relative.as_posix().casefold().startswith(evidence.as_posix().casefold() + "/")
        and note.suffix.lower() == ".md"
        and note.name.lower() != "readme.md"
    )


async def handle_skills_gap_analysis(arguments: dict) -> list[types.TextContent]:
    """Analyze skills gap by comparing career ladder to active work"""
    target_level = arguments.get('target_level')
    lookback_days = arguments.get('lookback_days', 90)
    stale_threshold_days = arguments.get('stale_threshold_days', 42)
    
    # 1. Parse career ladder to get required skills
    ladder_data = parse_ladder_file(LADDER_FILE)
    required_skills = _required_skills_from_ladder(ladder_data)
    if LADDER_FILE.exists() and not required_skills:
        return _unreadable_ladder_response(ladder_data, ", so it cannot name your skills gap")
    
    # 2. Scan work data for skills being developed
    active_skills = {}
    cutoff_date = datetime.now() - timedelta(days=lookback_days)
    
    # Scan quarterly goals for skills_developed
    quarter_goals_file = BASE_DIR / '01-Quarter_Goals/Quarter_Goals.md'
    if quarter_goals_file.exists():
        content = work_server.read_vault_text(quarter_goals_file)
        skills_match = re.findall(r'\*\*Skills developing:\*\*\s*(.+)', content)
        for match in skills_match:
            skills = [s.strip() for s in match.split(',')]
            for skill in skills:
                if skill not in active_skills:
                    active_skills[skill] = {'count': 0, 'last_seen': None, 'sources': []}
                active_skills[skill]['count'] += 1
                active_skills[skill]['sources'].append('quarterly_goal')
                active_skills[skill]['last_seen'] = datetime.now()  # Simplified - would check actual dates
    
    # Scan 03-Tasks/Tasks.md for # Career: tags
    tasks_file = BASE_DIR / '03-Tasks/Tasks.md'
    if tasks_file.exists():
        content = work_server.read_vault_text(tasks_file)
        career_tags = re.findall(r'#\s*Career:\s*([^\n]+)', content)
        for skill in career_tags:
            skill = skill.strip()
            if skill not in active_skills:
                active_skills[skill] = {'count': 0, 'last_seen': None, 'sources': []}
            active_skills[skill]['count'] += 1
            active_skills[skill]['sources'].append('task')
            active_skills[skill]['last_seen'] = datetime.now()
    
    qmd_skill_evidence = {}
    search_ready = bool(required_skills) and HAS_QMD and is_qmd_available()
    setup_unfinished = search_ready and bool(missing_qmd_models())
    if search_ready and not setup_unfinished:
        deadline = monotonic() + QMD_SEARCH_TIMEOUT_SECONDS
        for skill in required_skills:
            if monotonic() >= deadline:
                break
            # A keyword hit on "demonstrated" alone is not evidence of this skill.
            results = vault_search(
                query=f"demonstrated {skill}", limit=3, min_score=0.35, fallback_glob=None, deadline=deadline
            )
            for note, result in locate_qmd_results(results, deadline=deadline):
                if not _is_career_evidence(note):
                    continue
                qmd_skill_evidence.setdefault(skill, []).append({
                    'filepath': result['path'],
                    'snippet': result['snippet'][:150],
                    'score': result['score'],
                })
                active = active_skills.setdefault(skill, {'count': 0, 'last_seen': datetime.now(), 'sources': []})
                active['count'] += 1
                active['sources'].append('semantic_detection')

    # 3. Identify gaps
    skills_gap = []
    stale_skills = []
    actively_developed = []
    
    for skill in required_skills:
        # Fuzzy match against active skills (now includes QMD-detected)
        matched = False
        for active_skill in active_skills.keys():
            # Simple substring match + QMD semantic enhancement
            if skill.lower() in active_skill.lower() or active_skill.lower() in skill.lower():
                matched = True
                # Check if stale
                days_since = (datetime.now() - active_skills[active_skill]['last_seen']).days if active_skills[active_skill]['last_seen'] else 999
                if days_since > stale_threshold_days:
                    stale_skills.append({
                        'skill': skill,
                        'days_since_activity': days_since,
                        'last_developed': active_skills[active_skill]['last_seen'].isoformat() if active_skills[active_skill]['last_seen'] else None
                    })
                else:
                    actively_developed.append({
                        'skill': skill,
                        'development_count': active_skills[active_skill]['count'],
                        'sources': list(set(active_skills[active_skill]['sources']))
                    })
                break
        
        if not matched:
            skills_gap.append(skill)
    
    result = {
        'success': True,
        'analysis_date': datetime.now().isoformat(),
        'target_level': target_level,
        'lookback_days': lookback_days,
        'required_skills_count': len(required_skills),
        'actively_developed': actively_developed,
        'actively_developed_count': len(actively_developed),
        'skills_gap': skills_gap,
        'skills_gap_count': len(skills_gap),
        'stale_skills': stale_skills,
        'stale_skills_count': len(stale_skills),
        'coverage_percentage': round((len(actively_developed) / len(required_skills) * 100) if required_skills else 0, 1),
        'semantic_evidence': qmd_skill_evidence if qmd_skill_evidence else None,
        'semantic_search_used': bool(qmd_skill_evidence)
    }
    if setup_unfinished:
        result['semantic_search_notice'] = QMD_SETUP_UNFINISHED
    
    return [types.TextContent(
        type="text",
        text=json.dumps(result, indent=2, cls=DateTimeEncoder)
    )]


async def handle_generate_evidence_from_work(arguments: dict) -> list[types.TextContent]:
    """Generate career evidence file from completed work item"""
    work_id = arguments['work_id']
    work_type = arguments['work_type']
    title = arguments.get('title')
    impact_details = arguments.get('impact_details', '[Add specific metrics and outcomes]')
    challenges = arguments.get('challenges', '[What was difficult and how you handled it]')
    
    work_data = {}
    # Only a finish date the work itself records; None is written as unknown.
    evidence_date = None

    if work_type == 'quarterly_goal':
        goal = next((g for g in _read_quarter_goals() if g['goal_id'] == work_id), None)
        if goal:
            evidence_date = goal['completed_date']
            work_data = {
                'title': goal['title'],
                'success_criteria': goal['success_criteria'],
                'career_goal': goal['career_goal_id'],
            }
            # A bulleted goal can be saved without a pillar.
            if goal['pillar']:
                work_data['pillar'] = goal['pillar']
            if goal['skills_developed']:
                work_data['skills'] = goal['skills_developed']
    elif work_type == 'task':
        task = _find_finished_task(work_id)
        if task:
            work_data = {'title': task['title']}
            if task['project'] or task['pillar']:
                work_data['pillar'] = task['project'] or task['pillar']
            evidence_date = task['completed_date']

    title = title or work_data.get('title')
    if not title:
        missing = 'finished task' if work_type == 'task' else work_type.replace('_', ' ')
        return [types.TextContent(type="text", text=json.dumps({
            'success': False,
            'error': (
                f"No {missing} with id {work_id} could be read, so nothing was "
                "written. Check the id, or pass a title."
            ),
        }, indent=2))]

    safe_title = re.sub(r'[\\/:*?"<>|\n]', '-', title)
    filename = f"{safe_title.replace(' ', '_')[:50]}.md"
    # The evidence reader takes a leading date from the name and skips README,
    # so an undated title must not start the name.
    filename = f"{evidence_date or 'Undated'}-{filename}"
    filepath = EVIDENCE_DIR / 'Achievements' / filename
    
    skills_list = '\n'.join([f"- {skill}" for skill in work_data.get('skills', ['[Skill 1]', '[Skill 2]'])])
    
    evidence_content = f"""# {title}

**Date:** {evidence_date or 'Unknown'}
**Project:** {work_data.get('pillar', '[Project name]')}
**Category:** Impact

**Source:** {work_type} ({work_id})

---

## What I Did

{work_data.get('success_criteria', '[Description of the work and approach — tell the story of what you accomplished]')}

---

## Impact

{impact_details}

---

## Skills Demonstrated

{skills_list}

---

## Stakeholders

- [Person 1] — [Their role/involvement]
- [Person 2] — [Their role/involvement]

---

## Challenges Overcome

{challenges}

---

## Ladder Alignment

**Maps to:** [Which career ladder competency this demonstrates]

{f"**Career Goal:** {work_data.get('career_goal', 'N/A')}" if work_data.get('career_goal') else ""}

---

## Notes

Generated from completed work: {work_id}
"""
    
    def refuse(error: str) -> list[types.TextContent]:
        return [types.TextContent(type="text", text=json.dumps({
            'success': False,
            'error': error,
            'file_path': str(filepath),
        }, indent=2))]

    # Creates exclusively, never through a link, and removes a half-written note.
    created = create_page_if_absent(filepath, evidence_content, allowed_root=BASE_DIR)
    if created.status == 'unsafe_path':
        return refuse('The evidence folder or note is a link, so nothing was written.')
    if not created.changed:
        return refuse('A note with this name already exists, so it was left as it is.')
    
    result = {
        'success': True,
        'file_path': str(filepath),
        'work_id': work_id,
        'work_type': work_type,
        'title': title,
        'message': 'Evidence file created. User should review and add specific impact details, challenges, and stakeholders.'
    }
    
    return [types.TextContent(
        type="text",
        text=json.dumps(result, indent=2)
    )]


async def handle_promotion_readiness_score(arguments: dict) -> list[types.TextContent]:
    """Calculate promotion readiness score"""
    target_level = arguments.get('target_level')
    time_in_role_months = arguments.get('time_in_role_months', 12)

    # Without a ladder there is nothing to be ready for.
    if not LADDER_FILE.exists():
        return _feature_response(
            CAREER_LADDER_FEATURE,
            "off",
            CAREER_TRACKING_OFF_MESSAGE,
            note="Run /career-setup to create your career ladder",
        )

    # Scoring an unread ladder would report every skill as missing.
    ladder_data = parse_ladder_file(LADDER_FILE)
    competencies = ladder_data.get("competencies") or []
    if not competencies:
        return _unreadable_ladder_response(ladder_data, ", so it gave no promotion score")
    
    score_breakdown = {}
    
    # 1. Evidence Coverage (0-25 points)
    # Same whole-folder scanner used by scan_evidence / timeline_analysis.
    evidence_files = scan_evidence_directory(EVIDENCE_DIR) if EVIDENCE_DIR.exists() else []
    evidence_count = len(evidence_files)
    evidence_score = _score_evidence_count(evidence_count)
    
    score_breakdown['evidence_coverage'] = {
        'score': evidence_score,
        'max': 25,
        'evidence_count': evidence_count,
        'notes': 'Career evidence files captured'
    }
    
    # 2. Work Delivery (0-30 points)
    # Count completed high-impact quarterly goals
    high_impact_goals_completed = sum(
        1 for goal in _read_quarter_goals()
        if goal['impact_level'] == 'high' and _goal_finished(goal)
    )
    
    # Scoring: 0 goals=0pts, 1-2=10pts, 3-4=20pts, 5+=30pts
    if high_impact_goals_completed >= 5:
        work_score = 30
    elif high_impact_goals_completed >= 3:
        work_score = 20
    elif high_impact_goals_completed >= 1:
        work_score = 10
    else:
        work_score = 0
    
    score_breakdown['work_delivery'] = {
        'score': work_score,
        'max': 30,
        'high_impact_goals_completed': high_impact_goals_completed,
        'notes': 'Completed high-impact quarterly goals'
    }
    
    # 3. Skills Coverage (0-25 points)
    coverage_analysis = analyze_competency_coverage(evidence_files, competencies)
    skills_score = _score_skills_from_coverage(coverage_analysis, len(competencies))
    score_breakdown['skills_coverage'] = {
        'score': skills_score,
        'max': 25,
        'required_competencies': len(competencies),
        'coverage': coverage_analysis.get('overall_coverage', {}),
        'notes': 'Skills demonstrated vs required, from career ladder and evidence'
    }
    
    # 4. Time in Role (0-10 points)
    # 0-11 months=0pts, 12-17 months=5pts, 18+=10pts
    if time_in_role_months >= 18:
        time_score = 10
    elif time_in_role_months >= 12:
        time_score = 5
    else:
        time_score = 0
    
    score_breakdown['time_in_role'] = {
        'score': time_score,
        'max': 10,
        'months': time_in_role_months,
        'notes': 'Time to build track record'
    }
    
    # 5. Growth Velocity (0-10 points)
    recent_range = parse_date_range("last-12-months")
    recent_evidence = scan_evidence_directory(EVIDENCE_DIR, recent_range) if EVIDENCE_DIR.exists() else []
    period_data = group_evidence_by_period(recent_evidence, group_by="month")
    growth = calculate_growth_velocity(period_data)
    velocity_score = _score_growth_velocity(growth, period_data)
    score_breakdown['growth_velocity'] = {
        'score': velocity_score,
        'max': 10,
        'average_monthly': growth.get('average_monthly', 0),
        'trend': growth.get('trend', 'no_data'),
        'notes': 'Evidence accumulation over the last 12 months'
    }
    
    # Total Score
    total_score = sum(category['score'] for category in score_breakdown.values())
    max_score = sum(category['max'] for category in score_breakdown.values())
    percentage = round((total_score / max_score * 100), 1)
    
    # Readiness Assessment
    if percentage >= 80:
        readiness = "Ready"
        recommendation = "Strong case for promotion. Schedule discussion with manager."
    elif percentage >= 60:
        readiness = "Nearly Ready"
        recommendation = "Close to promotion readiness. Focus on filling gaps identified above."
    elif percentage >= 40:
        readiness = "Developing"
        recommendation = "Making progress. Continue building evidence and delivering high-impact work."
    else:
        readiness = "Not Ready"
        recommendation = "Early stages. Focus on consistent delivery and evidence capture."
    
    result = {
        'success': True,
        'analysis_date': datetime.now().isoformat(),
        'target_level': target_level,
        'total_score': total_score,
        'max_score': max_score,
        'percentage': percentage,
        'readiness': readiness,
        'recommendation': recommendation,
        'score_breakdown': score_breakdown
    }
    
    surface_analytics_attempt(
        result,
        _fire_analytics_event,
        'promotion_readiness_checked',
    )
    
    return [types.TextContent(
        type="text",
        text=json.dumps(result, indent=2, cls=DateTimeEncoder)
    )]


# ============================================================================
# MAIN
# ============================================================================

async def _main():
    """Async main entry point for the MCP server"""
    if _HAS_HEALTH:
        _mark_healthy("career-mcp")
    logger.info("Starting Dex Career MCP Server")
    logger.info(f"Vault path: {BASE_DIR}")
    logger.info(f"Career directory: {CAREER_DIR}")
    logger.info(f"Evidence directory: {EVIDENCE_DIR}")
    
    async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
        await app.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name="dex-career-mcp",
                server_version="1.0.0",
                capabilities=app.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            ),
        )


def main():
    """Sync entry point for console script"""
    import asyncio
    asyncio.run(_main())


if __name__ == "__main__":
    main()
