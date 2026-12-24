#!/usr/bin/env python3
"""
MCP Server for Dex Work Management System
Manages the complete planning hierarchy: quarterly goals → weekly priorities → daily tasks.

Provides deterministic operations through structured tools with:
- Schema validation
- Deduplication
- Ambiguity detection
- Priority limits
- Pillar alignment (loaded from System/pillars.yaml)
- Progress tracking and rollup across planning levels
"""

import json
import logging
import os
import re
import sys
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlsplit

try:
    import yaml
except ImportError:
    yaml = None  # Will fall back to defaults if yaml not available

import mcp.server.stdio
import mcp.types as types
from mcp.server import NotificationOptions, Server
from mcp.server.models import InitializationOptions

# Make the canonical package import work both when this file is launched as a
# script and when it is imported by another Dex server. This must happen before
# the required analytics receipt route is resolved.
_ANALYTICS_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _ANALYTICS_REPO_ROOT not in sys.path:
    sys.path.insert(0, _ANALYTICS_REPO_ROOT)

from core import project_related_tasks
from core.mcp.analytics_receipts import (
    surface_analytics_attempt,
    unavailable_analytics_delivery,
)
from core.task_page_refs import (
    extract_file_refs_from_task,
    task_explicitly_references_page,
)
from core.utils import text_io


def _analytics_helper_unavailable_result() -> dict[str, object]:
    """Return only the fixed safe outcome when the shared helper cannot load."""
    return unavailable_analytics_delivery()


# This is a required receipt route, not a best-effort no-op: use the one
# package helper in every launch mode, and make an unavailable helper visible
# through the caller's existing safe result path.
try:
    from core.mcp.analytics_helper import fire_event as _fire_analytics_event
    HAS_ANALYTICS = True
except ImportError:
    HAS_ANALYTICS = False

    def _fire_analytics_event(event_name, properties=None):
        return _analytics_helper_unavailable_result()

# Set up logging first (before any imports that might use it)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Vault notes are UTF-8 everywhere. On Windows, Python's default text codec is
# often cp1252; leaving encoding unset makes ordinary vault characters (notes
# marks, accents, dashes) raise UnicodeDecodeError and block Work tools.
VAULT_TEXT_ENCODING = "utf-8"


def read_vault_text(path: Path) -> str:
    """Read vault text as UTF-8 so Windows never uses the locale decoder."""
    return text_io.read_text(path)


def write_vault_text(path: Path, data: str, **kwargs) -> int:
    """Write vault text as UTF-8 without truncating the file on a failed write."""
    kwargs.setdefault("encoding", VAULT_TEXT_ENCODING)
    return text_io.write_text(path, data, **kwargs)


def open_vault_text(path: Path, mode: str = "r", **kwargs):
    """Open vault text as UTF-8 so Windows never uses the locale codec.

    Write mode is refused here: ``open(..., "w")`` truncates first. Call
    ``write_vault_text`` so a failed encode cannot empty a user file.
    """
    if "w" in mode and "+" not in mode and "a" not in mode:
        raise ValueError("use write_vault_text so a failed write cannot truncate")
    if "b" not in mode:
        kwargs.setdefault("encoding", VAULT_TEXT_ENCODING)
    return path.open(mode, **kwargs)


_LEAKED_TOOL_CALL_DELIMITER_RE = re.compile(
    r'</context\s*>|<parameter\s+name\s*=',
    re.IGNORECASE,
)
# QMD semantic search (optional - gracefully degrade if not available)
try:
    from core.utils.qmd_query import (
        QMD_SETUP_UNFINISHED,
        is_qmd_available,
        locate_qmd_results,
        missing_qmd_models,
        vault_search,
    )
    HAS_QMD = True
except ImportError:
    HAS_QMD = False

# Import reference formatter for Obsidian wiki link support
try:
    from core.utils.reference_formatter import (
        format_company_reference,
        format_meeting_reference,
        format_person_reference,
        format_project_reference,
        format_task_reference,
        get_obsidian_mode,
    )
    HAS_REFERENCE_FORMATTER = True
except ImportError:
    logger.warning("Reference formatter not available - wiki links disabled")
    HAS_REFERENCE_FORMATTER = False

# Import QMD search index refresh (optional - silently skips if QMD not installed)
try:
    from core.utils.qmd_indexer import refresh_search_index
except ImportError:
    def refresh_search_index(): pass

# Health system — error queue and health reporting
try:
    from core.utils.dex_logger import log_error as _log_health_error
    from core.utils.dex_logger import mark_healthy as _mark_healthy
    _HAS_HEALTH = True
except ImportError:
    _HAS_HEALTH = False

# Timezone-aware date/time (respects user-profile.yaml timezone)
try:
    from core.utils.timezone import now as _tz_now
    from core.utils.timezone import today as _tz_today
except ImportError:
    def _tz_now():
        return datetime.now()
    def _tz_today():
        return date.today()

# User-configured working week (defaults to Monday-Friday)
try:
    from core.utils.working_week import is_working_day as _is_working_day
except ImportError:
    def _is_working_day(target_date):
        return target_date.weekday() < 5

# Custom JSON encoder for handling date/datetime objects
class DateTimeEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, (datetime, date)):
            return obj.isoformat()
        return super().default(obj)

# Claude Code refuses tool replies past roughly 25,000 tokens (about 100 KB), and
# a vault of thousands of notes can make these four lists several MB. Replies
# stay under this many bytes unless the caller asks for an explicit limit.
REPLY_BUDGET_BYTES = 80_000
REPLY_DEFAULT_LIMIT = 100
REPLY_MAX_LIMIT = 5000
REPLY_CAP_PROPERTIES = {
    "limit": {
        "type": "integer",
        "minimum": 1,
        "description": (
            "Most items to return per list (default "
            f"{REPLY_DEFAULT_LIMIT}, shrunk if the reply would be too large). "
            "When a reply says reply_cap.truncated, call again with offset "
            "set to its next_offset to get the rest."
        ),
    },
    "offset": {
        "type": "integer",
        "minimum": 0,
        "default": 0,
        "description": "How many items to skip in each list (use reply_cap.next_offset)",
    },
}


def _positive_int(value: Any, default: int, maximum: int, minimum: int = 0) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(number, maximum))


def cap_reply(
    result: Dict[str, Any],
    lists: List[tuple],
    arguments: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Page the long lists in a tool reply and say how to ask for the rest.

    ``lists`` holds (label, container, key) for each list to page; the
    container is a dict inside ``result``. Nothing changes while everything fits.
    """
    arguments = arguments or {}
    explicit_limit = arguments.get("limit") is not None
    limit = _positive_int(
        arguments.get("limit"), REPLY_DEFAULT_LIMIT, REPLY_MAX_LIMIT, minimum=1
    )
    offset = _positive_int(arguments.get("offset"), 0, 10**9)
    originals = [(label, box, key, list(box[key])) for label, box, key in lists]

    def apply(current_limit: int) -> Dict[str, Dict[str, Any]]:
        report = {}
        for label, box, key, items in originals:
            page = items[offset:offset + current_limit]
            box[key] = page
            end = offset + len(page)
            report[label] = {
                "total": len(items),
                "returned": len(page),
                "next_offset": end if end < len(items) else None,
            }
        return report

    report = apply(limit)
    # An explicit limit is the caller's choice; only the default shrinks to fit.
    while not explicit_limit and limit > 1:
        probe = dict(result, reply_cap=report)
        if len(json.dumps(probe, indent=2, cls=DateTimeEncoder)) <= REPLY_BUDGET_BYTES:
            break
        limit = max(1, limit // 2)
        report = apply(limit)

    more = {k: v for k, v in report.items() if v["next_offset"] is not None}
    if more or offset:
        result["reply_cap"] = {
            "truncated": bool(more),
            "limit": limit,
            "offset": offset,
            "lists": report,
            "hint": (
                "Reply was shortened. Call this tool again with the same "
                "arguments and offset set to each list's next_offset to get "
                "the rest, or pass a smaller filter."
            ) if more else "Showing the page starting at offset; no more after this.",
        }
    return result


# Configuration - Vault paths (centralized in core.paths)
_repo_root = str(Path(__file__).parent.parent.parent)
if _repo_root not in sys.path:
    sys.path.append(_repo_root)
from core import capabilities as capability_rooms
from core.action_dates import (
    I_OWE_DATE_FIELD,
    WAITING_ON_DATE_FIELD,
    is_owed_overdue,
    is_waiting_stale,
    owed_status,
    read_ambiguous_action_date,
)
from core.context.goal_progress import (
    BULLETED_GOAL_RE,
    GOAL_ID_PATTERN,
    HEADING_GOAL_RE,
    bulleted_goal_matcher,
    line_ends_goal_body,
    milestone_progress,
    progress_line,
    read_milestones,
)
from core.context.person_context import get_person_context as get_person_context_payload
from core.context.session_boot import build_session_boot
from core.entity_engine import (
    canonical_relationship_target,
    create_page_if_absent,
    fingerprint_page,
    mutate_relationships,
    render_company_page,
)
from core.entity_engine import index as entity_index
from core.entity_engine import reroute as entity_reroute
from core.entity_engine.contract import fold
from core.gates.safety import evaluate_safety_gate
from core.meeting_capture_match import match_capture_to_calendar
from core.paths import (
    ARCHIVED_MEETINGS_DIR,
    ARCHIVES_DIR,
    AREAS_DIR,
    COMPANIES_DIR,
    COMPANY_INDEX_FILE,
    GOALS_FILE,
    INBOX_DIR,
    MEETING_CACHE_FILE,
    MEETINGS_DIR,
    PEOPLE_DIR,
    PEOPLE_INDEX_FILE,
    PILLARS_FILE,
    PROJECTS_DIR,
    QUARTER_GOALS_FILE,
    SKILL_RATINGS_FILE,
    TASKS_DIR,
    TASKS_FILE,
    USER_PROFILE_FILE,
    WEEK_PRIORITIES_FILE,
)
from core.paths import (
    VAULT_ROOT as BASE_DIR,
)
from core.soft_promise import detect_soft_promises_report
from core.utils.company_domains import (
    company_name_from_domain,
    is_freemail,
    registrable_domain,
)
from core.utils.entity_pages import parse_entity_page, render_person_page
from core.utils.feature_status import feature_status
from core.utils.validators import normalize_pillar
from core.vault_folders import locate_vault_folders


def get_tasks_file() -> Path:
    """Get the canonical task backlog file."""
    return TASKS_FILE

def get_pillars_file() -> Path:
    """Get the canonical pillars configuration file."""
    return PILLARS_FILE

def get_week_priorities_file() -> Path:
    """Get the canonical weekly priorities file."""
    return WEEK_PRIORITIES_FILE

def get_people_dir() -> Path:
    """Get the canonical people directory."""
    return PEOPLE_DIR

def get_meetings_dir() -> Path:
    """Get the canonical meetings directory."""
    return MEETINGS_DIR


def get_archived_meetings_dir() -> Path:
    """Get the archived meetings directory, rebased onto the active vault."""
    return Path(BASE_DIR) / _ARCHIVED_MEETINGS_DIR_REL

def get_companies_dir() -> Path:
    """Get the canonical Companies directory."""
    return COMPANIES_DIR


def _relationship_page_path(page: str) -> Path:
    """Resolve one Work-MCP page argument without allowing vault escape."""
    if not isinstance(page, str) or not page.strip():
        raise ValueError("page must be a vault-relative Markdown path")
    root = Path(BASE_DIR).resolve()
    candidate = Path(page.strip())
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as error:
        raise ValueError("page must stay inside the vault") from error
    if resolved.suffix.lower() != ".md":
        raise ValueError("page must be a Markdown file")
    return resolved


def _relationship_action(
    page: str,
    edge_key: str,
    *,
    dismiss: bool,
) -> Dict[str, Any]:
    """Drive a confirm or dismiss through the canonical entity engine."""
    page_path = _relationship_page_path(page)
    intent = {
        "kind": (
            "dismiss_relationship" if dismiss else "confirm_relationship"
        ),
        "edge_key": edge_key,
    }
    if dismiss:
        intent["date"] = _tz_today().isoformat()
    try:
        result = mutate_relationships(
            page_path,
            fingerprint_page(page_path),
            intent,
        )
    except (OSError, TypeError, ValueError) as error:
        return {
            "success": False,
            "error": str(error),
            "page": str(page),
            "edge_key": edge_key,
        }
    return {
        "success": result.status in {"updated", "noop"},
        "status": result.status,
        "page": str(page),
        "edge_key": edge_key,
    }


# Default pillars (used if pillars.yaml doesn't exist or can't be loaded)
DEFAULT_PILLARS = {
    'pillar_1': {
        'name': 'Pillar 1',
        'description': 'Your first strategic focus area',
        'keywords': ['focus', 'priority', 'main']
    },
    'pillar_2': {
        'name': 'Pillar 2',
        'description': 'Your second strategic focus area',
        'keywords': ['secondary', 'support']
    },
    'pillar_3': {
        'name': 'Pillar 3',
        'description': 'Your third strategic focus area',
        'keywords': ['growth', 'learning']
    }
}

# Default priority limits
DEFAULT_PRIORITY_LIMITS = {
    'P0': 3,   # Critical/urgent - max 3 at a time
    'P1': 5,   # Important - max 5 at a time
    'P2': 10,  # Normal - suggested limit
}

def load_pillars_from_yaml() -> Dict[str, Dict]:
    """Load pillars configuration from System/pillars.yaml"""
    if not get_pillars_file().exists():
        logger.info(f"Pillars file not found at {get_pillars_file()}, using defaults")
        return DEFAULT_PILLARS
    
    if yaml is None:
        logger.warning("PyYAML not installed, using default pillars")
        return DEFAULT_PILLARS
    
    try:
        content = read_vault_text(get_pillars_file())
        data = yaml.safe_load(content)
        
        if not data or 'pillars' not in data:
            logger.warning("No pillars found in YAML, using defaults")
            return DEFAULT_PILLARS
        
        pillars = {}
        for pillar in data['pillars']:
            # Setup once saved a list of names, or objects with only a name.
            # Goals requires {id, name}; accept and normalize the older shapes
            # so a vault that already ran setup does not stay broken.
            normalized = normalize_pillar(pillar)
            if normalized is None:
                continue
            pillar_id = normalized['id']
            pillars[pillar_id] = {
                'name': normalized['name'],
                'description': normalized['description'],
                # Coerce to str: YAML parses unquoted tokens like 1:1 as ints
                # (base-60), which would crash guess_pillar's `keyword in text`.
                # `or []` guards a present-but-empty `keywords:` (parses as None),
                # which would otherwise raise here and discard ALL pillars via the
                # outer except.
                'keywords': normalized['keywords'],
            }
        
        if not pillars:
            logger.warning("Empty pillars list in YAML, using defaults")
            return DEFAULT_PILLARS
            
        logger.info(f"Loaded {len(pillars)} pillars from {get_pillars_file()}")
        return pillars
        
    except Exception as e:
        logger.error(f"Error loading pillars from YAML: {e}")
        return DEFAULT_PILLARS

def load_priority_limits_from_yaml() -> Dict[str, int]:
    """Load priority limits from System/pillars.yaml"""
    if not get_pillars_file().exists() or yaml is None:
        return DEFAULT_PRIORITY_LIMITS
    
    try:
        content = read_vault_text(get_pillars_file())
        data = yaml.safe_load(content)
        
        if data and 'priority_limits' in data:
            return {
                'P0': data['priority_limits'].get('P0', 3),
                'P1': data['priority_limits'].get('P1', 5),
                'P2': data['priority_limits'].get('P2', 10),
            }
    except Exception as e:
        logger.error(f"Error loading priority limits: {e}")
    
    return DEFAULT_PRIORITY_LIMITS

# Load configuration at startup. Long-lived Work MCP keeps this process
# alive across onboarding, so create_task must notice when pillars.yaml is
# rewritten after those placeholders were first loaded.
PILLARS = load_pillars_from_yaml()
PRIORITY_LIMITS = load_priority_limits_from_yaml()
_PILLARS_SIGNATURE: tuple[str, int, int] | None = None


def _pillars_file_signature() -> tuple[str, int, int] | None:
    path = get_pillars_file()
    try:
        stat = path.stat()
    except OSError:
        return None
    return (str(path), int(stat.st_mtime_ns), int(stat.st_size))


def ensure_pillars_current() -> Dict[str, Dict]:
    """Reload pillars when the vault file changes after process start.

    Tests that assign ``PILLARS`` keep that assignment until the file
    identity (path, mtime, size) changes.
    """
    global PILLARS, PRIORITY_LIMITS, _PILLARS_SIGNATURE
    signature = _pillars_file_signature()
    if signature != _PILLARS_SIGNATURE:
        PILLARS = load_pillars_from_yaml()
        PRIORITY_LIMITS = load_priority_limits_from_yaml()
        _PILLARS_SIGNATURE = signature
    return PILLARS


_PILLARS_SIGNATURE = _pillars_file_signature()

# Priority configuration
PRIORITIES = ['P0', 'P1', 'P2', 'P3']

# Status codes
STATUS_CODES = {
    'n': 'not_started',
    's': 'started',
    'b': 'blocked',
    'd': 'done'
}

# Checkbox glyphs on disk. Started uses the common in-progress convention
# `- [/]`; legacy `- [s]` lines are still read as started but never written.
STATUS_CHECKBOXES = {
    'n': '- [ ]',
    's': '- [/]',
    'b': '- [b]',
    'd': '- [x]',
}

# Deduplication configuration
DEDUP_CONFIG = {
    "similarity_threshold": 0.6,
    "check_keywords": True,
}

# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================

def extract_keywords(text: str) -> set:
    """Extract meaningful keywords from text"""
    stop_words = {'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for', 
                  'with', 'from', 'up', 'out', 'is', 'are', 'was', 'were', 'be', 'been',
                  'being', 'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would',
                  'could', 'should', 'may', 'might', 'must', 'shall', 'can', 'need',
                  'this', 'that', 'these', 'those', 'i', 'you', 'he', 'she', 'it', 'we', 'they'}
    words = re.findall(r'\b\w+\b', text.lower())
    return {w for w in words if w not in stop_words and len(w) > 2}

def calculate_similarity(text1: str, text2: str) -> float:
    """Calculate similarity between two strings (0-1 score)"""
    return SequenceMatcher(None, text1.lower(), text2.lower()).ratio()

def guess_pillar(item: str) -> Optional[str]:
    """Guess which pillar a task belongs to based on keywords"""
    ensure_pillars_current()
    item_lower = item.lower()
    item_keywords = extract_keywords(item)
    
    best_match = None
    best_score = 0
    
    for pillar_id, pillar_info in PILLARS.items():
        score = 0
        for keyword in pillar_info['keywords']:
            if keyword in item_lower:
                score += 2
            if keyword in item_keywords:
                score += 1
        
        if score > best_score:
            best_score = score
            best_match = pillar_id
    
    return best_match if best_score > 0 else None

def guess_priority(item: str) -> str:
    """Guess priority based on task text"""
    item_lower = item.lower()
    
    # P0 indicators
    if any(word in item_lower for word in ['urgent', 'critical', 'today', 'asap', 'eod', 'immediately']):
        return 'P0'
    
    # P1 indicators
    if any(word in item_lower for word in ['this week', 'important', 'deadline', 'due', 'follow up']):
        return 'P1'
    
    # P3 indicators (low priority)
    if any(word in item_lower for word in ['someday', 'maybe', 'explore', 'consider', 'idea']):
        return 'P3'
    
    # Default
    return 'P2'

def priority_from_section(section: Optional[str]) -> Optional[str]:
    """Read priority from a markdown section heading when present."""
    if not section:
        return None

    section_upper = section.upper()
    if section_upper.startswith('P0') or 'URGENT' in section_upper:
        return 'P0'
    if section_upper.startswith('P1') or 'IMPORTANT' in section_upper:
        return 'P1'
    if section_upper.startswith('P2') or 'NORMAL' in section_upper:
        return 'P2'
    if section_upper.startswith('P3') or 'BACKLOG' in section_upper:
        return 'P3'

    return None

def default_section_for_priority(priority: str, tasks_content: str) -> Optional[str]:
    """Find an existing Tasks.md section heading that carries this priority."""
    for match in re.finditer(r'(?m)^##\s+(.+?)\s*$', tasks_content):
        heading = match.group(1).strip()
        if priority_from_section(heading) == priority:
            return heading
    return None

def _normalized_project_path(value: str) -> str:
    """Compare project paths leniently: case and a trailing .md never matter."""
    return value.strip().rstrip('/').removesuffix('.md').casefold()

# An open backlog task counts as stale once its ID date is this many days old
# ("3+ weeks untouched" in grooming language).
STALE_TASK_DAYS = 21

PRIORITY_ORDER = {'P0': 0, 'P1': 1, 'P2': 2, 'P3': 3}

def task_staleness_days(task: Dict[str, Any]) -> Optional[int]:
    """Days since the task ID's creation date; None when the task has no ID."""
    match = re.fullmatch(
        r'task-(\d{4})(\d{2})(\d{2})-\d{3,}', task.get('task_id') or ''
    )
    if not match:
        return None
    try:
        created = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None
    return max((_tz_today() - created).days, 0)

def backlog_sort_key(task: Dict[str, Any]) -> tuple:
    """Order a backlog group: next-up order, then priority, then oldest first.

    Tasks without a dated ID carry no age, so they sort after dated tasks of
    the same priority. The sort is stable; next-up values need not be unique.
    """
    next_up = task.get('next_up')
    priority_rank = PRIORITY_ORDER.get(task.get('priority'), len(PRIORITY_ORDER))
    id_match = re.fullmatch(r'task-(\d{8})-(\d{3,})', task.get('task_id') or '')
    age_key = (
        (id_match.group(1), int(id_match.group(2)))
        if id_match
        else ('99999999', float('inf'))
    )
    return (
        0 if next_up is not None else 1,
        next_up if next_up is not None else 0,
        priority_rank,
        age_key,
    )

def active_tasks_for_priority_limits(tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return open canonical backlog tasks for priority limit checks."""
    return [
        task for task in tasks
        if not task.get('completed') and task.get('source', 'tasks') == 'tasks'
    ]

LAST_TASK_NUMBER_FILENAME = ".last-task-number"
_TASK_NUMBER_RE = re.compile(r'\^task-\d{8}-(\d{3,})')


def _max_task_number_in(path: Path) -> int:
    """Highest task number anchored in one file; 0 when absent or unreadable."""
    try:
        return max(
            (int(m) for m in _TASK_NUMBER_RE.findall(read_vault_text(path))),
            default=0,
        )
    except Exception:
        return 0


def _max_task_number_in_folders(folder_names: List[str]) -> int:
    highest = 0
    for folder_name in folder_names:
        folder = BASE_DIR / folder_name
        if not folder.exists():
            continue
        for md_file in folder.rglob('*.md'):
            highest = max(highest, _max_task_number_in(md_file))
    return highest


def _read_last_task_number(counter_file: Path) -> Optional[int]:
    """The remembered last number, or None when missing or not a plain integer."""
    try:
        text = read_vault_text(counter_file).strip()
    except Exception:
        return None
    return int(text) if text.isdigit() else None


def _write_last_task_number(counter_file: Path, number: int) -> None:
    """Best effort: a failed write only costs the next save a full scan."""
    try:
        write_vault_text(counter_file, f"{number}\n")
    except Exception:
        logger.warning("Could not record last task number", exc_info=True)


def generate_task_id() -> str:
    """Generate a unique task ID in format: task-YYYYMMDD-XXX

    The XXX counter is globally unique across all dates to avoid
    duplicate short references (last 3 digits used for quick user input).

    Only scans user content folders (not documentation or system examples)
    to avoid counting example IDs from docs as real tasks.
    """
    date_str = _tz_now().strftime('%Y%m%d')

    # Only scan folders that contain real task references (not docs/examples).
    #
    # 07-Archives is in this list because the counter is max+1 over what it can
    # see, so anything it cannot see is reusable. Completed tasks are cleared
    # out of 03-Tasks/Tasks.md during the weekly review and survive only in
    # 07-Archives/Tasks/Completed_*.md, and every archived daily plan and
    # review carries task anchors too. Omitting the folder meant the highest ID
    # could leave the scanned set and be handed out a second time, producing two
    # different tasks that share one anchor: completion sync then updates
    # whichever it finds first, and neither can be repaired by ID.
    #
    # Cost measured on a vault with 929 markdown files: no slower than the
    # six-folder scan, because the work is dominated by file reads either way.
    # Folder names come from the path contract rather than literals, but the
    # scan stays relative to BASE_DIR so a test can point the whole vault at a
    # temporary directory.
    task_folders = [
        INBOX_DIR.name,
        QUARTER_GOALS_FILE.parent.name,
        WEEK_PRIORITIES_FILE.parent.name,
        TASKS_FILE.parent.name,
        PROJECTS_DIR.name,
        AREAS_DIR.name,
        ARCHIVES_DIR.name,
    ]

    tasks_dir = BASE_DIR / TASKS_FILE.parent.name
    counter_file = tasks_dir / LAST_TASK_NUMBER_FILENAME
    tasks_md_max = _max_task_number_in(tasks_dir / TASKS_FILE.name)
    last_handed_out = _read_last_task_number(counter_file)

    # Fast path: the counter is trusted only while Tasks.md does not hold a
    # higher number than it. A missing/garbled counter, or a higher number in
    # Tasks.md (restored backup, hand edit), means the counter cannot vouch for
    # the folders, so fall back to the full scan. Never reuse a number.
    if last_handed_out is not None and tasks_md_max <= last_handed_out:
        highest = last_handed_out
    else:
        highest = max(_max_task_number_in_folders(task_folders), tasks_md_max)
        if last_handed_out is not None:
            highest = max(highest, last_handed_out)

    next_num = highest + 1
    _write_last_task_number(counter_file, next_num)
    return f"task-{date_str}-{next_num:03d}"

_TASK_ANCHOR_RE = re.compile(r'\^(task-\d{8}-\d{3,})')


def task_ids_on_line(line: str) -> List[str]:
    """Return every canonical task anchor on a checkbox line."""
    return _TASK_ANCHOR_RE.findall(line)


def extract_task_id(line: str) -> Optional[str]:
    """Extract task ID from a line"""
    ids = task_ids_on_line(line)
    return ids[0] if len(ids) == 1 else None


def _is_indented_bullet(line: str) -> bool:
    """Return whether a line is an indented child bullet of a task."""
    return bool(re.match(r'^[ \t]+-\s+', line))

def _indent_width(line: str) -> int:
    """Return indentation width with tabs normalized for hierarchy checks."""
    match = re.match(r'^[ \t]*', line)
    return len(match.group(0).expandtabs(4)) if match else 0

def _task_child_lines(
    lines: List[str], task_index: int, *, include_indices: bool = False
) -> List[str] | List[tuple[int, str]]:
    """Return direct child bullets without borrowing a sibling task's metadata."""
    task_indent = _indent_width(lines[task_index])
    descendants = []
    index = task_index + 1
    while index < len(lines) and _is_indented_bullet(lines[index]):
        indent = _indent_width(lines[index])
        if indent <= task_indent:
            break
        descendants.append((index, indent, lines[index]))
        index += 1
    if not descendants:
        return []
    direct_indent = min(indent for _index, indent, _line in descendants)
    child_lines = [
        (index, line)
        for index, indent, line in descendants
        if indent == direct_indent
    ]
    if include_indices:
        return child_lines
    return [line for _index, line in child_lines]

def _parse_task_metadata(child_lines: List[str], title: str) -> Dict[str, Any]:
    """Parse additive task metadata, silently ignoring malformed values."""
    fields: Dict[str, str] = {}
    for child_line in child_lines:
        bullet = re.sub(r'^[ \t]+-\s*', '', child_line, count=1)
        for part in bullet.split('|'):
            match = re.match(
                r'^\s*(Pillar|Priority|Weekly priority|Due|Source|Project|Goal|Next up)\s*:\s*(.*?)\s*$',
                part,
                re.IGNORECASE,
            )
            if match:
                fields[match.group(1).lower()] = match.group(2)

    pillar = guess_pillar(title)
    stored_pillar = fields.get('pillar')
    if stored_pillar:
        stored_pillar_lower = stored_pillar.casefold()
        pillar = next(
            (
                pillar_key
                for pillar_key, pillar_info in PILLARS.items()
                if str(pillar_info.get('name', '')).casefold() == stored_pillar_lower
            ),
            pillar,
        )

    priority = fields.get('priority')
    if priority not in PRIORITIES:
        priority = None

    weekly_priority_id = None
    weekly_match = re.fullmatch(
        r'\[(week-\d{4}-W\d{2}-p\d+)\]', fields.get('weekly priority', '')
    )
    if weekly_match:
        weekly_priority_id = weekly_match.group(1)

    due = fields.get('due')
    if due and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', due):
        due = None

    goal = None
    goal_tentative = False
    goal_match = re.fullmatch(
        r'(' + GOAL_ID_PATTERN + r')(\s+\(\?\))?',
        fields.get('goal', ''),
    )
    if goal_match:
        goal = goal_match.group(1)
        goal_tentative = bool(goal_match.group(2))

    next_up = None
    next_up_match = re.fullmatch(r'[1-9]\d*', fields.get('next up', ''))
    if next_up_match:
        next_up = int(next_up_match.group(0))

    return {
        'pillar': pillar,
        'priority': priority,
        'weekly_priority_id': weekly_priority_id,
        'due': due,
        'source': fields.get('source') or None,
        'project': fields.get('project') or None,
        'goal': goal,
        'goal_tentative': goal_tentative,
        'next_up': next_up,
    }

def _task_title_from_line(line: str) -> str:
    """Extract task text while accepting both completion timestamp layouts."""
    title = re.sub(r'^\s*-\s*\[[ bBsSxX/]\]\s*', '', line, count=1)
    title = re.sub(r'\s*✅\s*\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}', '', title)
    title = re.sub(r'\s*\^task-\d{8}-\d{3,}\b', '', title)
    title = title.strip()
    bold_match = re.match(r'^\*\*(.+?)\*\*(.*)$', title)
    if bold_match:
        title = (bold_match.group(1) + bold_match.group(2)).strip()
    return title


def _source_page_path(source: str) -> Optional[Path]:
    """Resolve a vault-relative source page without allowing vault escape."""
    supplied = Path(source)
    if supplied.is_absolute():
        return None

    base_dir = BASE_DIR.resolve()
    source_path = (BASE_DIR / supplied).resolve()
    candidates = [source_path]
    if not supplied.suffix:
        candidates.append(source_path.with_suffix('.md'))

    for candidate in candidates:
        try:
            candidate.relative_to(base_dir)
        except ValueError:
            continue
        if candidate.is_file():
            return candidate
    return None


def _line_without_task_anchor(line: str) -> str:
    """Remove a task anchor for idempotent source-line comparison."""
    return re.sub(r'\s+\^task-\d{8}-\d{3,}\b', '', line).strip()


def stamp_task_source_line(source: str, source_line: str,
                           task_id: str) -> Dict[str, Any]:
    """Append a task anchor to one exact source checkbox line, best effort."""
    result = {'attempted': True, 'stamped': False}
    source_path = _source_page_path(source)
    if source_path is None:
        return {
            **result,
            'reason': 'source_not_found',
            'match_count': 0,
        }

    try:
        content = read_vault_text(source_path)
        lines = content.splitlines(keepends=True)
        target = source_line.strip()
        exact_matches = []
        anchored_matches = []

        for index, raw_line in enumerate(lines):
            line = raw_line.rstrip('\r\n')
            stripped = line.strip()
            if not re.match(r'^-\s*\[[ bBsSxX/]\]', stripped):
                continue
            if stripped == target:
                exact_matches.append(index)
            elif (
                not re.search(r'\^task-\d{8}-\d{3,}\b', target)
                and re.search(r'\^task-\d{8}-\d{3,}\b', stripped)
                and _line_without_task_anchor(stripped) == target
            ):
                anchored_matches.append(index)

        if len(exact_matches) > 1:
            return {
                **result,
                'reason': 'multiple_matches',
                'match_count': len(exact_matches),
            }
        if len(exact_matches) == 1:
            match_index = exact_matches[0]
            matched_line = lines[match_index].rstrip('\r\n')
            if re.search(r'\^task-\d{8}-\d{3,}\b', matched_line):
                return {**result, 'reason': 'already_anchored'}

            line_ending = lines[match_index][len(matched_line):]
            lines[match_index] = f'{matched_line} ^{task_id}{line_ending}'
            write_vault_text(source_path, ''.join(lines))
            return {'attempted': True, 'stamped': True}

        if len(anchored_matches) == 1:
            return {**result, 'reason': 'already_anchored'}
        if len(anchored_matches) > 1:
            return {
                **result,
                'reason': 'multiple_matches',
                'match_count': len(anchored_matches),
            }
        return {
            **result,
            'reason': 'no_match',
            'match_count': 0,
        }
    except Exception as error:
        logger.warning("Could not stamp task source line in %s: %s", source_path, error)
        return {**result, 'reason': 'write_failed'}

def _user_content_folder_names() -> List[str]:
    """PARA folders that can hold real task copies, never docs or examples."""
    return [
        INBOX_DIR.name,
        QUARTER_GOALS_FILE.parent.name,
        WEEK_PRIORITIES_FILE.parent.name,
        TASKS_FILE.parent.name,
        PROJECTS_DIR.name,
        AREAS_DIR.name,
        ARCHIVES_DIR.name,
    ]


def _iter_user_markdown_files() -> List[Path]:
    """Markdown files that can hold real task copies.

    A Dex-repo vault also contains docs, shipped examples, and plugin trees.
    Scanning those with rglob hangs the harness and invents work from legends.
    Always include the live Tasks and Week Priorities files even when a test
    points them outside the numbered folders.
    """
    seen: set[Path] = set()
    files: List[Path] = []

    def add(path: Path) -> None:
        try:
            if not path.is_file():
                return
            resolved = path.resolve()
        except OSError:
            return
        if resolved in seen:
            return
        seen.add(resolved)
        files.append(path)

    for getter in (get_tasks_file, get_week_priorities_file):
        try:
            add(getter())
        except Exception:
            continue

    for folder_name in _user_content_folder_names():
        folder = BASE_DIR / folder_name
        if not folder.exists():
            continue
        try:
            for md_file in folder.rglob('*.md'):
                add(md_file)
        except OSError:
            continue
    return files


def find_task_by_id(task_id: str) -> List[Dict[str, Any]]:
    """Find all instances of a task ID across user-content markdown files"""
    instances = []
    # Anchor on a digit boundary: a plain substring test lets task-...-100
    # match inside task-...-1000 and update the wrong row.
    anchored = re.compile(r'\^' + re.escape(task_id) + r'(?!\d)')

    for md_file in _iter_user_markdown_files():
        try:
            content = read_vault_text(md_file)
            lines = content.split('\n')

            for i, line in enumerate(lines):
                if anchored.search(line) and re.match(
                    r'^\s*-\s*\[[ bBsSxX/]\]', line
                ):
                    # Extract task title
                    title = _task_title_from_line(line).split('|', 1)[0].strip()
                    
                    instances.append({
                        'file': str(md_file),
                        'line_number': i + 1,
                        'line_content': line,
                        'title': title,
                        'completed': bool(re.match(r'^\s*-\s*\[[xX]\]', line))
                    })
        except Exception as e:
            logger.error(f"Error reading {md_file}: {e}")
            continue
    
    return instances


def reusable_source_task_id(source: str, source_line: str) -> Optional[str]:
    """Reuse a legacy source-only anchor when it has no canonical task yet."""
    source_path = _source_page_path(source)
    if source_path is None:
        return None
    if get_tasks_file().exists() and source_path == get_tasks_file().resolve():
        return None

    try:
        target = source_line.strip()
        matching_lines = [
            line.strip()
            for line in read_vault_text(source_path).splitlines()
            if line.strip() == target
            and re.match(r'^-\s*\[[ bBsSxX/]\]', line.strip())
        ]
    except Exception:
        return None
    if len(matching_lines) != 1:
        return None

    task_id = extract_task_id(matching_lines[0])
    if task_id is None:
        return None

    instances = find_task_by_id(task_id)
    if len(instances) != 1:
        return None
    instance = instances[0]
    try:
        same_source = Path(instance['file']).resolve() == source_path
    except OSError:
        return None
    if not same_source or instance['line_content'].strip() != target:
        return None
    return task_id

def _target_checkbox_mark(status_code: str, completed: bool) -> str:
    """Checkbox character that a successful status write must leave behind."""
    if completed or status_code == 'd':
        return 'x'
    glyph = STATUS_CHECKBOXES.get(status_code, '- [ ]')
    match = re.search(r'\[([^\]]*)\]', glyph)
    return match.group(1) if match else ' '


def _checkbox_matches_target(mark: str, target: str) -> bool:
    if target == ' ':
        return mark == ' '
    return mark.casefold() == target.casefold()


def _canonical_checkbox_marks(task_id: str) -> List[str] | None:
    """Checkbox marks for this task in the main list.

    None means the main list could not be read. An empty list means this
    task has no checkbox line there.
    """
    path = get_tasks_file()
    if not path.is_file():
        return []
    anchor = re.compile(r'\^' + re.escape(task_id) + r'(?!\d)')
    try:
        lines = read_vault_text(path).split('\n')
    except OSError:
        return None
    marks = []
    for line in lines:
        if not anchor.search(line):
            continue
        match = re.match(r'^\s*-\s*\[([^\]]*)\]', line)
        if match:
            marks.append(match.group(1))
    return marks


def _canonical_list_status_error(
    task_id: str, status_code: str, completed: bool
) -> Optional[str]:
    """Error when the main task list does not show the status we just set."""
    marks = _canonical_checkbox_marks(task_id)
    if not marks:
        if marks is None:
            return "The main task list could not be read, so this status change did not stick."
        return None
    target = _target_checkbox_mark(status_code, completed)
    if all(_checkbox_matches_target(mark, target) for mark in marks):
        return None
    if any(mark.lower() == 'b' for mark in marks) and target.lower() != 'b':
        return (
            "The main task list was not updated. The task is still blocked."
        )
    return "The main task list was not updated, so this status change did not stick."


def update_task_status_everywhere(
    task_id: str, completed: str | bool
) -> Dict[str, Any]:
    """Update task status for all instances of a task ID across all files"""
    status_code = (
        ('d' if completed else 'n')
        if isinstance(completed, bool)
        else completed
    )
    completed = status_code == 'd'
    instances = find_task_by_id(task_id)
    
    if not instances:
        return {
            'success': False,
            'error': f'No task found with ID: {task_id}'
        }
    
    updated_files = []
    failed_files = []
    completion_timestamp = _tz_now().strftime('%Y-%m-%d %H:%M')
    
    for instance in instances:
        try:
            filepath = Path(instance['file'])
            content = read_vault_text(filepath)
            lines = content.split('\n')
            
            line_idx = instance['line_number'] - 1
            old_line = lines[line_idx]
            anchors = task_ids_on_line(old_line)
            if len(anchors) != 1:
                failed_files.append({
                    'file': instance['file'],
                    'error': (
                        "This line has more than one task id, so Dex left it "
                        "unchanged rather than ticking the wrong task."
                    ),
                })
                continue

            # Update checkbox and normalize completion metadata around the anchor.
            if completed:
                new_line = re.sub(
                    r'^(\s*)-\s*\[[ bBsSxX/]\]', r'\1- [x]', old_line, count=1
                )
                new_line = re.sub(r'\s*✅\s*\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}', '', new_line)
                task_id_match = re.search(r'\^' + re.escape(task_id) + r'(?!\d)', new_line)
                if task_id_match:
                    without_anchor = (
                        new_line[:task_id_match.start()] + new_line[task_id_match.end():]
                    ).rstrip()
                    new_line = f'{without_anchor} ✅ {completion_timestamp} ^{task_id}'
            else:
                # Non-completed statuses carry no completion timestamp.
                target_checkbox = STATUS_CHECKBOXES.get(status_code, '- [ ]')
                new_line = re.sub(
                    r'^(\s*)-\s*\[[ bBsSxX/]\]',
                    lambda match: f'{match.group(1)}{target_checkbox}',
                    old_line,
                    count=1,
                )
                new_line = re.sub(r'\s*✅\s*\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}', '', new_line)
                task_id_match = re.search(r'\^' + re.escape(task_id) + r'(?!\d)', new_line)
                if task_id_match:
                    without_anchor = (
                        new_line[:task_id_match.start()] + new_line[task_id_match.end():]
                    ).rstrip()
                    new_line = f'{without_anchor} ^{task_id}'
            
            if new_line != old_line:
                lines[line_idx] = new_line
                write_vault_text(filepath, '\n'.join(lines))
                updated_files.append({
                    'file': str(filepath),
                    'line': instance['line_number']
                })
        except Exception as e:
            logger.error(f"Error updating {instance['file']}: {e}")
            failed_files.append({
                'file': instance['file'],
                'error': str(e)
            })
            continue

    try:
        _sync_weekly_priorities_for_task(task_id, completed)
    except Exception as e:
        logger.error(f"Error syncing weekly priorities for {task_id}: {e}")

    result = {
        'success': len(failed_files) == 0,
        'task_id': task_id,
        'title': instances[0]['title'] if instances else '',
        'status': (
            'completed'
            if completed
            else ('blocked' if status_code == 'b' else 'not_completed')
        ),
        'completed_at': completion_timestamp if completed else None,
        'updated_files': updated_files,
        'instances_found': len(instances)
    }

    if failed_files:
        failures = '; '.join(
            f"{failure['file']}: {failure['error']}"
            for failure in failed_files
        )
        result['failed_files'] = failed_files
        result['error'] = (
            f"task updated in {len(updated_files)} of {len(instances)} locations; "
            f"failures: {failures}"
        )

    canonical_error = _canonical_list_status_error(task_id, status_code, completed)
    if canonical_error:
        result['success'] = False
        result['error'] = (
            f"{result['error']}; {canonical_error}"
            if result.get('error')
            else canonical_error
        )

    return result

def get_pillar_ids() -> List[str]:
    """Get list of valid pillar IDs"""
    ensure_pillars_current()
    return list(PILLARS.keys())


def resolve_pillar_id(value: str) -> Optional[str]:
    """Resolve an exact pillar ID or one unique display name to its ID."""
    ensure_pillars_current()
    if value in PILLARS:
        return value
    value_folded = value.strip().casefold()
    matches = [
        pillar_id
        for pillar_id, pillar in PILLARS.items()
        if str(pillar.get('name', '')).strip().casefold() == value_folded
    ]
    return matches[0] if len(matches) == 1 else None

# ============================================================================
# AMBIGUITY DETECTION
# ============================================================================

VAGUE_PATTERNS = [
    r'^(fix|update|improve|check|review|look at|work on)\s+(the|a|an)?\s*\w+$',
    r'^\w+\s+(stuff|thing|issue|problem)$',
    r'^(follow up|reach out|contact|email)$',
    r'^(investigate|research|explore)\s*\w{0,20}$',
]

def is_ambiguous(item: str) -> bool:
    """Check if an item is too vague or ambiguous"""
    item_lower = item.lower().strip()
    
    # Check if too short
    if len(item_lower.split()) <= 2:
        return True
    
    # Check vague patterns
    for pattern in VAGUE_PATTERNS:
        if re.match(pattern, item_lower):
            return True
    
    return False

def generate_clarification_questions(item: str) -> List[str]:
    """Generate clarification questions for ambiguous items"""
    questions = []
    item_lower = item.lower()
    
    if any(word in item_lower for word in ['fix', 'bug', 'error', 'issue']):
        questions.append("Which specific bug or error? Can you provide more details?")
        questions.append("What component or feature is affected?")
    
    if any(word in item_lower for word in ['update', 'improve', 'refactor']):
        questions.append("What specific aspects need updating/improvement?")
        questions.append("What's the success criteria for this task?")
    
    if any(word in item_lower for word in ['email', 'contact', 'reach out', 'follow up']):
        questions.append("Who should be contacted?")
        questions.append("What's the purpose or goal of this outreach?")
    
    if any(word in item_lower for word in ['research', 'investigate', 'explore']):
        questions.append("What specific questions need to be answered?")
        questions.append("What decisions will this research inform?")
    
    if not questions:
        questions.append("Can you provide more specific details about what needs to be done?")
        questions.append("What's the expected outcome or deliverable?")
    
    return questions

# ============================================================================
# RELATED TASKS SYNC FUNCTIONS
# ============================================================================

_TITLE_SOURCE_SPLIT_RE = re.compile(r'\s*\|\s+')


def split_task_title_and_source_paths(title: str) -> tuple[str, List[str]]:
    """Split a display title from a trailing '| path1 path2 ...' ref list."""
    raw = (title or '').strip()
    if not raw:
        return '', []

    match = _TITLE_SOURCE_SPLIT_RE.search(raw)
    if match:
        remainder = raw[match.end():]
        refs = extract_file_refs_from_task(remainder)
        if refs:
            return raw[:match.start()].strip(), refs

    refs = extract_file_refs_from_task(raw)
    return raw, refs


def find_tasks_for_page(page_path: str) -> List[Dict[str, Any]]:
    """Find all tasks that explicitly reference a page."""
    if not get_tasks_file().exists():
        return []
    
    content = read_vault_text(get_tasks_file())
    lines = content.split('\n')
    
    matching_tasks = []
    current_section = None
    current_section_priority = None
    
    i = 0
    while i < len(lines):
        line = lines[i]
        
        # Track section headers
        if line.startswith('# ') or line.startswith('## '):
            current_section = line.lstrip('#').strip()
            current_section_priority = priority_from_section(current_section)
            i += 1
            continue
        
        # Check if this is a task line
        if re.match(r'^-\s*\[[ bBsSxX/]\]', line.strip()):
            completed = bool(re.match(r'^-\s*\[[xX]\]', line.strip()))
            title = _task_title_from_line(line)
            clean_title, _ = split_task_title_and_source_paths(title)
            metadata = _parse_task_metadata(_task_child_lines(lines, i), clean_title)
            if task_explicitly_references_page(
                line, page_path, source=metadata.get("source")
            ):
                priority = (
                    metadata['priority']
                    or current_section_priority
                    or guess_priority(clean_title)
                )
                
                matching_tasks.append({
                    'title': clean_title,
                    'completed': completed,
                    'priority': priority,
                    'pillar': metadata['pillar'],
                    'section': current_section,
                    'line_number': i + 1
                })
        
        i += 1
    
    return matching_tasks

def update_related_tasks_section(page_path: str, tasks: List[Dict[str, Any]]) -> bool:
    """Update the Related Tasks section in a page"""
    filepath = _source_page_path(page_path)
    if filepath is None:
        logger.warning("Page is missing or outside the vault: %s", page_path)
        return False
    
    content = read_vault_text(filepath)
    timestamp = _tz_now().strftime('%Y-%m-%d %H:%M')
    
    # Build the new Related Tasks section
    section_content = f"## Related Tasks\n*Synced from 03-Tasks/Tasks.md — {timestamp}*\n\n"
    
    if tasks:
        section_content += "| Status | Task | Priority |\n"
        section_content += "|--------|------|----------|\n"
        for task in tasks:
            status = "✅" if task['completed'] else "⏳"
            section_content += f"| {status} | {task['title']} | {task['priority']} |\n"
    else:
        section_content += "*No related tasks*\n"
    
    # Check if section already exists
    section_pattern = r'## Related Tasks\n.*?(?=\n## |\n# |\Z)'
    if re.search(section_pattern, content, re.DOTALL):
        # Replace existing section
        new_content = re.sub(section_pattern, section_content.rstrip(), content, flags=re.DOTALL)
    else:
        # Add section before any existing ## sections or at the end
        # Find the best place to insert (after frontmatter and intro, before other sections)
        lines = content.split('\n')
        insert_idx = len(lines)
        
        # Find first ## that's not "Related Tasks"
        for i, line in enumerate(lines):
            if line.startswith('## ') and not line.startswith('## Related Tasks'):
                insert_idx = i
                break
        
        lines.insert(insert_idx, '\n' + section_content)
        new_content = '\n'.join(lines)
    
    write_vault_text(filepath, new_content)
    return True

def sync_task_refs_for_page(page_path: str) -> Dict[str, Any]:
    """Sync Related Tasks section for a page by reading 03-Tasks/Tasks.md"""
    if project_related_tasks.is_under_projects_dir(page_path):
        return project_related_tasks.sync_project_page(BASE_DIR, page_path)

    tasks = find_tasks_for_page(page_path)
    success = update_related_tasks_section(page_path, tasks)
    
    return {
        "success": success,
        "page": page_path,
        "tasks_found": len(tasks),
        "tasks": tasks
    }

def propagate_task_status_to_refs(task_title: str, completed: bool) -> List[str]:
    """Update task status in all referenced pages' Related Tasks sections"""
    updated_pages = []
    
    # Find all pages that might reference this task
    # Look for WikiLinks in the task line
    if not get_tasks_file().exists():
        return updated_pages
    
    content = read_vault_text(get_tasks_file())
    
    # Find the task line
    for line in content.split('\n'):
        if task_title.lower() in line.lower() and re.match(r'^\s*-\s*\[[ bBsSxX/]\]', line):
            file_refs = extract_file_refs_from_task(line)
            for ref in file_refs:
                result = sync_task_refs_for_page(ref)
                if result['success']:
                    updated_pages.append(ref)
            break
    
    return updated_pages

# ============================================================================
# COMPANY AGGREGATION FUNCTIONS
# ============================================================================

def _parse_person_page_with_links(filepath: Path) -> Dict[str, Any]:
    """Parse a person page's key fields plus its ``works_at`` links."""
    if not filepath.exists():
        return {}

    entity = parse_entity_page(filepath)
    try:
        page_text = read_vault_text(filepath)
    except OSError:
        page_text = ''
    return {
        'name': entity.get('name') or filepath.stem.replace('_', ' '),
        'filepath': str(filepath),
        'company': entity.get('company'),
        'company_page': entity.get('company_page'),
        'works_at': [
            {'target': edge['target'], 'status': edge['status']}
            for edge in entity.get('relationships') or []
            if edge['type'] == 'works_at'
        ],
        'role': entity.get('role'),
        'email': (entity.get('emails') or [None])[0],
        'last_interaction': entity.get('last_interaction'),
        'i_owe_date': entity.get('i_owe_date'),
        'waiting_on_date': entity.get('waiting_on_date'),
        'next_action_date': read_ambiguous_action_date(page_text),
    }

def parse_person_page(filepath: Path) -> Dict[str, Any]:
    """Parse a person page and extract key fields.

    Tools return this to the user as is, so company links stay out of it.
    """
    person = _parse_person_page_with_links(filepath)
    person.pop('works_at', None)
    return person


def read_all_people_pages() -> List[Dict[str, Any]]:
    """Parse every External and Internal People page once, links included."""
    pages = []
    for subdir in ['External', 'Internal']:
        people_subdir = get_people_dir() / subdir
        if not people_subdir.exists():
            continue
        for person_file in people_subdir.glob('*.md'):
            pages.append(_parse_person_page_with_links(person_file))
    return pages


_LEGAL_FORM_RE = re.compile(
    r'(?: (?:inc|incorporated|corp|corporation|co|company|ltd|limited|llc|llp|plc|gmbh|ag|sa|bv))+$'
)


def _company_key(value: str) -> str:
    """Return one comparison key for a company's name, page link or page path."""
    link = re.fullmatch(r'\[[^\[\]]*\]\((.+)\)', value.strip())
    target = link.group(1).strip('<>') if link else value
    if target.casefold().endswith('.md'):
        target = f'[[{target}]]'
    name = canonical_relationship_target(target).removeprefix('[[').removesuffix(']]')
    return re.sub(r'[\s_,.]+', ' ', fold(name)).strip()


def _company_page_stems() -> Dict[str, str]:
    """Map each company page's comparison key to its file name without ``.md``."""
    return {_company_key(page.stem): page.stem for page in COMPANIES_DIR.glob('*.md')}


def find_people_at_company(
    company_name: str,
    parsed_people: Optional[List[Dict[str, Any]]] = None,
    page_stem: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Find all people pages that say the person works at a company.

    Callers matching many companies pass ``parsed_people`` from
    read_all_people_pages() so the People folder is read once, not once per
    company. ``page_stem`` is the company page's file name without ``.md``, for
    pages whose name and file name differ.

    A person matched only by a link Dex guessed from their email domain is
    returned with ``suggested`` set. That guess is ignored once the page names
    a company itself, so someone who changed jobs is not listed at the old one.
    """
    people = []
    page_stem = page_stem or company_name.replace(' ', '_')
    own_keys = {_company_key(value) for value in (company_name, page_stem)}
    page_link = fold(canonical_relationship_target(f'[[{page_stem}]]'))

    if parsed_people is None:
        parsed_people = read_all_people_pages()

    def names_this_company(value: str) -> bool:
        key = _company_key(value)
        # "Acme Inc" is Acme, unless Acme Inc has a page of its own.
        return key in own_keys or (
            _LEGAL_FORM_RE.sub('', key) in own_keys and key not in _company_page_stems()
        )

    for person in parsed_people:
        company = person.get('company') or ''
        company_page = person.get('company_page') or ''
        # The sync field describes the guess; only the relationship can confirm it.
        if company.endswith(' (suggested)'):
            company = ''
        link_statuses = {
            edge['status']
            for edge in person.get('works_at') or []
            if fold(edge['target']) == page_link
        }

        if (
            names_this_company(company)
            or names_this_company(
                company_page if company_page.startswith('[') else f'[[{company_page}]]'
            )
            or 'confirmed' in link_statuses
        ):
            people.append(person)
        elif link_statuses and not company and not company_page:
            people.append({**person, 'suggested': True})

    return people

def _structured_company_fields(company_filepath: Path) -> tuple[str, List[str]]:
    """Return page name and domains from structured fields only."""
    entity = parse_entity_page(company_filepath)
    name = entity.get('name') or company_filepath.stem.replace('_', ' ')
    return name, list(entity.get('domains') or [])


def get_company_domains(company_filepath: Path) -> List[str]:
    """Extract domains from a company page's structured fields.

    Canonical pages store domains in frontmatter. Legacy pages keep them in a
    Domains table row or an inline bold field. parse_entity_page already applies
    that precedence; notes and other free text are not a domain source.
    """
    if not company_filepath.exists():
        return []

    return _structured_company_fields(company_filepath)[1]

# ============================================================================
# PEOPLE DIRECTORY INDEX
# ============================================================================

def _resolve_people_dir() -> Path:
    """Resolve the actual People directory."""
    return get_people_dir()


# Vault-relative fallbacks derived from the canonical core.paths constants
# (computed at import time, when BASE_DIR == VAULT_ROOT). Using these instead of
# raw PARA string literals keeps the path-contract gate satisfied while preserving
# the BASE_DIR-relative redirect that monkeypatched tests rely on.
_PEOPLE_DIR_REL = PEOPLE_DIR.relative_to(BASE_DIR)
_COMPANIES_DIR_REL = COMPANIES_DIR.relative_to(BASE_DIR)
_PEOPLE_INDEX_FILE_REL = PEOPLE_INDEX_FILE.relative_to(BASE_DIR)
_COMPANY_INDEX_FILE_REL = COMPANY_INDEX_FILE.relative_to(BASE_DIR)
_MEETINGS_DIR_REL = MEETINGS_DIR.relative_to(BASE_DIR)
_ARCHIVED_MEETINGS_DIR_REL = ARCHIVED_MEETINGS_DIR.relative_to(BASE_DIR)
_MEETING_NOTE_GLOBS = (
    f"{_MEETINGS_DIR_REL.as_posix()}/**/*.md",
    f"{_ARCHIVED_MEETINGS_DIR_REL.as_posix()}/**/*.md",
)
_RELATED_DISCUSSION_DIRS = (
    _MEETINGS_DIR_REL,
    _ARCHIVED_MEETINGS_DIR_REL,
    PROJECTS_DIR.relative_to(BASE_DIR),
    WEEK_PRIORITIES_FILE.parent.relative_to(BASE_DIR),
)


def _index_path(candidate: Path, fallback: Path) -> Path:
    """Keep monkeypatched test/runtime paths inside the active vault root."""
    try:
        candidate.resolve().relative_to(BASE_DIR.resolve())
    except ValueError:
        return BASE_DIR / fallback
    return candidate


def _entity_index_kwargs() -> Dict[str, Path]:
    return {
        'people_dir': _index_path(
            _resolve_people_dir(),
            _PEOPLE_DIR_REL,
        ),
        'companies_dir': _index_path(
            get_companies_dir(),
            _COMPANIES_DIR_REL,
        ),
        'people_index_path': _index_path(
            PEOPLE_INDEX_FILE,
            _PEOPLE_INDEX_FILE_REL,
        ),
        'company_index_path': _index_path(
            COMPANY_INDEX_FILE,
            _COMPANY_INDEX_FILE_REL,
        ),
    }


def build_people_index_data() -> Dict[str, Any]:
    """Reconcile SQLite and return its People_Index compatibility export."""
    return entity_index.people_index_data(
        BASE_DIR,
        force=True,
        **_entity_index_kwargs(),
    )


def build_company_index_data() -> Dict[str, Any]:
    """Reconcile SQLite and return its Company_Index compatibility export."""
    return entity_index.company_index_data(
        BASE_DIR,
        force=True,
        **_entity_index_kwargs(),
    )


def find_company_by_domain(domain: str) -> Dict[str, Any] | None:
    """Find a company by registrable domain in the disposable SQLite index."""
    return entity_index.find_company_by_domain(
        BASE_DIR,
        domain,
        **_entity_index_kwargs(),
    )


def lookup_person_data(name: str, company: str = None) -> Dict[str, Any]:
    """Fast person lookup using reconciled SQLite rows and legacy scoring."""
    return entity_index.lookup_person(
        BASE_DIR,
        name,
        company,
        **_entity_index_kwargs(),
    )


def _looks_like_page_path(value: str) -> bool:
    """Return whether a supplied entity reference is intended as a page path."""
    supplied = Path(value)
    return (
        supplied.suffix.casefold() == '.md'
        or supplied.is_absolute()
        or '/' in value
        or '\\' in value
    )


def _existing_entity_page_path(value: str, entity_dir: Path) -> Optional[str]:
    """Return the supplied vault-relative path when it names an entity page."""
    supplied = Path(value)
    if supplied.is_absolute():
        return None

    base_dir = BASE_DIR.resolve()
    allowed_dir = entity_dir.resolve()
    candidate = (BASE_DIR / supplied).resolve()
    candidates = [candidate]
    if not supplied.suffix:
        candidates.append(candidate.with_suffix('.md'))

    for page_path in candidates:
        try:
            page_path.relative_to(base_dir)
            page_path.relative_to(allowed_dir)
        except ValueError:
            continue
        if page_path.is_file():
            return value
    return None


def _relative_entity_page_path(page_path: Path) -> str:
    """Render an entity page as a vault-relative path when possible."""
    try:
        return str(page_path.resolve().relative_to(BASE_DIR.resolve()))
    except ValueError:
        return str(page_path)


def _close_entity_page_matches(value: str, entity_dir: Path) -> List[str]:
    """Return deterministic filename matches for a missing entity page.

    Same bar as lookup_person: a shared first name or a ~0.5 similarity hit
    is not a match. No match is better than the wrong person.
    """
    if not entity_dir.exists():
        return []

    requested = Path(value).stem.replace('_', ' ').casefold()
    matches = []
    for candidate in entity_dir.rglob('*.md'):
        relative_path = _relative_entity_page_path(candidate)
        if _existing_entity_page_path(relative_path, entity_dir) is None:
            continue
        candidate_name = candidate.stem.replace('_', ' ').casefold()
        if requested == candidate_name:
            matches.append(relative_path)
            continue
        similarity = SequenceMatcher(None, requested, candidate_name).ratio()
        if similarity >= entity_index.FUZZY_PERSON_MIN_SCORE and (
            entity_index.fuzzy_person_match_is_safe(
                requested,
                {'name': candidate_name, '_score': similarity},
            )
        ):
            matches.append(relative_path)
    return sorted(set(matches))


def _person_resolution_how(query: str, person: Dict[str, Any]) -> str:
    """Describe which step in lookup_person_data's ladder resolved a person."""
    query_folded = query.strip().casefold()
    if '@' in query and query_folded in {
        value.casefold() for value in person.get('emails', [])
    }:
        return 'email'
    if query_folded in {
        value.casefold() for value in person.get('aliases', [])
    }:
        return 'alias'
    if query_folded == (person.get('name') or '').casefold():
        return 'name'
    if query_folded == (person.get('first_name') or '').casefold():
        return 'first_name'
    return 'fuzzy'


FUZZY_PERSON_MIN_SCORE = entity_index.FUZZY_PERSON_MIN_SCORE
FUZZY_PERSON_MIN_FIRST_TOKEN = entity_index.FUZZY_PERSON_MIN_FIRST_TOKEN


def _fuzzy_person_match_is_safe(query: str, person: Dict[str, Any]) -> bool:
    """Whether a fuzzy person resolution is strong enough to write to a page."""
    return entity_index.fuzzy_person_match_is_safe(query, person)


def resolve_people_links(people: List[str]) -> Dict[str, Any]:
    """Resolve person paths or names before a task is written."""
    resolved_people = []
    links = []
    people_dir = get_people_dir()

    for raw_value in people:
        given = str(raw_value).strip()
        if not given:
            return {
                'success': False,
                'error': 'Person references cannot be empty.',
                'candidates': [],
            }

        if _looks_like_page_path(given):
            resolved_path = _existing_entity_page_path(given, people_dir)
            if resolved_path is None:
                return {
                    'success': False,
                    'error': f'Person page does not exist: {given}',
                    'close_matches': _close_entity_page_matches(given, people_dir),
                }
            resolved_people.append(resolved_path)
            links.append({
                'given': given,
                'resolved_path': resolved_path,
                'how': 'path',
            })
            continue

        lookup = lookup_person_data(given)
        matches = [
            match for match in lookup.get('matches', [])
            if match.get('path')
            and _existing_entity_page_path(match['path'], people_dir) is not None
        ]
        candidate_paths = sorted({
            match['path'] for match in matches if match.get('path')
        })
        near_tied_matches = (
            len(matches) > 1
            and abs(matches[0].get('_score', 0) - matches[1].get('_score', 0)) <= 0.05
        )
        if (lookup.get('ambiguous') and len(matches) > 1) or near_tied_matches:
            return {
                'success': False,
                'error': f'Ambiguous person reference: {given}',
                'candidates': candidate_paths,
            }
        if not matches or not matches[0].get('path'):
            return {
                'success': False,
                'error': f'No person page found for: {given}',
                'candidates': candidate_paths,
            }

        person = matches[0]
        how = _person_resolution_how(given, person)
        if how == 'fuzzy' and not _fuzzy_person_match_is_safe(given, person):
            return {
                'success': False,
                'error': (
                    f'No confident person match for: {given}. The closest page '
                    f"is {person.get('name') or person['path']}, which is not "
                    'close enough to write to. Pass the page path explicitly if '
                    'that is the right person, or create the page first.'
                ),
                'candidates': candidate_paths,
            }
        resolved_path = person['path']
        resolved_people.append(resolved_path)
        links.append({
            'given': given,
            'resolved_path': resolved_path,
            'how': how,
        })

    return {
        'success': True,
        'resolved': resolved_people,
        'links': links,
    }


def _account_domain(value: str) -> Optional[str]:
    """Extract a hostname from URL, email-domain, or domain account inputs."""
    supplied = value.strip()
    if '://' in supplied:
        return urlsplit(supplied).hostname
    if '@' in supplied and ' ' not in supplied:
        return supplied.rsplit('@', 1)[-1].split('/', 1)[0]
    if re.fullmatch(
        r'(?:www\.)?[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?:/[^\s]*)?',
        supplied,
    ):
        return supplied.split('/', 1)[0]
    return None


def resolve_account_link(account: str) -> Dict[str, Any]:
    """Resolve an account path, company name, URL, or domain to a company page."""
    given = account.strip()
    companies_dir = get_companies_dir()
    domain = _account_domain(given)

    if domain is None and _looks_like_page_path(given):
        resolved_path = _existing_entity_page_path(given, companies_dir)
        if resolved_path is None:
            return {
                'success': False,
                'error': f'Company page does not exist: {given}',
                'close_matches': _close_entity_page_matches(given, companies_dir),
            }
        return {
            'success': True,
            'resolved': resolved_path,
            'link': {
                'given': given,
                'resolved_path': resolved_path,
                'how': 'path',
            },
        }

    companies = build_company_index_data().get('companies', [])
    if domain:
        target_domain = registrable_domain(domain)
        matches = [
            company for company in companies
            if target_domain in {
                registrable_domain(value) for value in company.get('domains', [])
            }
        ]
        how = 'domain'
    else:
        given_folded = given.casefold()
        matches = [
            company for company in companies
            if given_folded == (company.get('name') or '').casefold()
        ]
        how = 'name'
        if not matches:
            given_filename = Path(given).stem.replace('_', ' ').casefold()
            matches = [
                company for company in companies
                if given_filename
                == Path(company.get('path') or '').stem.replace('_', ' ').casefold()
            ]
            how = 'filename'

    candidate_paths = sorted({
        company['path'] for company in matches
        if company.get('path')
        and _existing_entity_page_path(company['path'], companies_dir) is not None
    })
    if len(candidate_paths) > 1:
        return {
            'success': False,
            'error': f'Ambiguous account reference: {given}',
            'candidates': candidate_paths,
        }
    if not candidate_paths:
        return {
            'success': False,
            'error': f'No company page found for: {given}',
            'close_matches': _close_entity_page_matches(given, companies_dir),
        }

    resolved_path = candidate_paths[0]
    return {
        'success': True,
        'resolved': resolved_path,
        'link': {
            'given': given,
            'resolved_path': resolved_path,
            'how': how,
        },
    }


def _profile_email_domains() -> set[str]:
    """Return configured internal email domains from the user profile."""
    if yaml is None or not USER_PROFILE_FILE.exists():
        return set()
    try:
        profile = yaml.safe_load(read_vault_text(USER_PROFILE_FILE)) or {}
    except (OSError, yaml.YAMLError):
        return set()
    configured = profile.get('email_domain') or ''
    values = configured if isinstance(configured, list) else str(configured).split(',')
    return {str(value).strip().lower().lstrip('@') for value in values if str(value).strip()}


def create_person_data(
    name: str,
    role: str | None = None,
    company: str | None = None,
    emails: list[str] | None = None,
    aliases: list[str] | None = None,
    location: str | None = None,
    notes: str | None = None,
    allow_duplicate: bool = False,
) -> Dict[str, Any]:
    """Create a canonical person page without clobbering an existing file."""
    name = unicodedata.normalize('NFC', (name or '').strip())
    if not name:
        return {'success': False, 'error': 'name is required'}
    if name in {'.', '..'} or '..' in re.split(r'[/\\]+', name):
        return {'success': False, 'error': f'Invalid person name: {name!r} contains path traversal'}

    clean_emails = list(dict.fromkeys(
        email.strip().lower() for email in (emails or []) if isinstance(email, str) and email.strip()
    ))
    clean_aliases = list(dict.fromkeys(
        alias.strip() for alias in (aliases or []) if isinstance(alias, str) and alias.strip()
    ))
    if location is None:
        if not clean_emails or not _profile_email_domains():
            location = 'unknown'
        else:
            domain = clean_emails[0].rsplit('@', 1)[-1] if '@' in clean_emails[0] else ''
            location = 'internal' if domain in _profile_email_domains() else 'external'
    if location not in {'internal', 'external', 'unknown'}:
        return {'success': False, 'error': 'location must be internal, external, or unknown'}

    if not allow_duplicate and clean_emails:
        for email in clean_emails:
            existing = lookup_person_data(email).get('matches', [])
            if existing:
                return {
                    'success': False,
                    'error': f"A person with email {email} already exists: {existing[0]['path']}",
                }

    people_dir = _resolve_people_dir()
    target_dir = people_dir / ('Internal' if location == 'internal' else 'External')
    filename_stem = re.sub(r'\s+', '_', name.replace('/', '').replace('\\', ''))
    if not filename_stem or filename_stem in {'.', '..'}:
        return {'success': False, 'error': 'Person name does not produce a valid filename'}
    base_filename = f'{filename_stem}.md'
    collision_paths = []
    for subdir in ('Internal', 'External', 'CPO_Network'):
        directory = people_dir / subdir
        if directory.exists():
            collision_paths.extend(
                child for child in directory.iterdir()
                if child.is_file() and child.name.casefold() == base_filename.casefold()
            )
    collision = bool(collision_paths)
    if collision and not allow_duplicate:
        return {
            'success': False,
            'error': f'Person filename already exists: {collision_paths[0].relative_to(BASE_DIR)}',
        }

    if collision:
        domain = clean_emails[0].rsplit('@', 1)[1] if clean_emails and '@' in clean_emails[0] else '2'
        safe_suffix = re.sub(r'[^\w.-]+', '_', domain, flags=re.UNICODE).strip('._') or '2'
        candidate = target_dir / f'{filename_stem}_({safe_suffix}).md'
        counter = 2
        while candidate.parent.exists() and any(
            child.name.casefold() == candidate.name.casefold() for child in candidate.parent.iterdir()
        ):
            candidate = target_dir / f'{filename_stem}_({counter}).md'
            counter += 1
    else:
        candidate = target_dir / base_filename

    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        candidate.resolve().relative_to(people_dir.resolve())
    except ValueError:
        return {'success': False, 'error': 'Refusing to create a person page outside the People directory'}

    page = render_person_page(name, role, company, clean_emails, clean_aliases, location, notes)
    try:
        created = create_page_if_absent(
            candidate,
            page,
            allowed_root=people_dir,
        )
    except OSError as exc:
        return {'success': False, 'error': f'Could not create person page: {exc}'}
    if created.status == 'exists':
        return {'success': False, 'error': f'Person page already exists: {candidate.relative_to(BASE_DIR)}'}
    if created.status != 'created':
        return {'success': False, 'error': f'Refusing unsafe person page path: {candidate}'}

    build_people_index_data()
    result = {
        'success': True,
        'path': str(candidate.relative_to(BASE_DIR)),
        'location': location,
        'created': True,
    }
    if collision:
        result['collision'] = True
    return result


def reroute_people_data(
    dry_run: bool = True,
    domains: list[str] | None = None,
) -> Dict[str, Any]:
    """Recompute Internal/External routing from recorded emails.

    Classification is recomputed from scratch against the supplied internal
    domains (default: the profile's current email_domain set), so the tool
    needs no memory of the previous domains. Dry-run returns the full proposed
    plan; applying moves pages, rewrites their location frontmatter and its
    mirror through the entity engine, and rebuilds the People index once.
    """
    if domains is not None:
        internal_domains = entity_reroute.normalise_domains(domains)
        if not internal_domains:
            return {
                'success': False,
                'error': 'domains was supplied but contained no usable email domains',
            }
    else:
        internal_domains = _profile_email_domains()
        if not internal_domains:
            return {
                'success': False,
                'error': (
                    'No internal email domain is configured. Set email_domain in '
                    'System/user-profile.yaml (or pass domains explicitly) before '
                    're-routing people.'
                ),
            }

    result = entity_reroute.reroute_people(
        BASE_DIR,
        _resolve_people_dir(),
        internal_domains,
        dry_run=bool(dry_run),
    )
    if result.get('success') and not result.get('dry_run'):
        build_people_index_data()
        result['index_rebuilt'] = True
    return result


# ============================================================================
# MEETING CONTEXT CACHE
# ============================================================================

def load_meeting_cache() -> Optional[Dict[str, Any]]:
    """Load the meeting cache JSON file, return None if not available."""
    if not MEETING_CACHE_FILE.exists():
        return None
    try:
        return json.loads(read_vault_text(MEETING_CACHE_FILE))
    except (json.JSONDecodeError, OSError):
        return None


def query_meeting_cache_data(
    attendee: str = None,
    company: str = None,
    date_from: str = None,
    date_to: str = None,
    keyword: str = None,
) -> Dict[str, Any]:
    """Query the meeting cache with filters."""
    cache = load_meeting_cache()
    if not cache:
        return {
            'meetings': [],
            'total': 0,
            'cache_available': False,
            'guidance': 'No meeting cache found. Run the meeting cache builder: node .claude/hooks/meeting-cache-builder.cjs',
        }

    meetings = cache.get('meetings', [])
    filtered = []

    for m in meetings:
        # Attendee filter (fuzzy name match)
        if attendee:
            attendee_lower = attendee.lower()
            attendee_names = [a.lower() for a in (m.get('attendees') or [])]
            if not any(attendee_lower in a or a in attendee_lower for a in attendee_names):
                continue

        # Company filter
        if company:
            meeting_company = (m.get('company') or '').lower()
            if company.lower() not in meeting_company:
                continue

        # Date range filter
        meeting_date = m.get('date')
        if date_from and meeting_date and meeting_date < date_from:
            continue
        if date_to and meeting_date and meeting_date > date_to:
            continue

        # Keyword filter (searches key_points, decisions, title)
        if keyword:
            keyword_lower = keyword.lower()
            searchable = ' '.join([
                m.get('title', ''),
                ' '.join(m.get('key_points', [])),
                ' '.join(m.get('decisions', [])),
                ' '.join(m.get('action_items', [])),
            ]).lower()
            if keyword_lower not in searchable:
                continue

        filtered.append(m)

    return {
        'meetings': filtered,
        'total': len(filtered),
        'cache_available': True,
        'cache_last_updated': cache.get('last_updated'),
        'cache_total_meetings': len(meetings),
    }


def _iter_meeting_note_files(meetings_dir: Path) -> List[Path]:
    """Markdown meeting notes under one root, excluding queue trees and links."""
    if not meetings_dir.exists():
        return []
    meetings_root = meetings_dir.resolve()
    files = []
    for filepath in meetings_dir.rglob('*.md'):
        relative_path = filepath.relative_to(meetings_dir)
        if filepath.name == 'README.md' or 'queue' in relative_path.parts[:-1]:
            continue
        try:
            if filepath.is_symlink():
                continue
            filepath.resolve().relative_to(meetings_root)
        except (OSError, ValueError):
            continue
        files.append(filepath)
    return files


def rebuild_meeting_cache_data() -> Dict[str, Any]:
    """Rebuild the meeting cache by parsing meeting files in Python."""
    files = []
    for meetings_dir in (get_meetings_dir(), get_archived_meetings_dir()):
        files.extend(_iter_meeting_note_files(meetings_dir))
    if not files:
        return {'success': False, 'error': 'No meeting files found'}

    # Load existing cache for mtime tracking
    cache = load_meeting_cache() or {
        'version': 1,
        'last_updated': None,
        'meetings': [],
        '_file_mtimes': {},
    }

    prune_cutoff = (datetime.now() - timedelta(days=90)).strftime('%Y-%m-%d')

    # Build lookup of existing entries
    existing_by_source = {}
    for i, m in enumerate(cache['meetings']):
        existing_by_source[m.get('source_file', '')] = i

    processed = 0
    skipped = 0

    for filepath in files:
        rel_path = str(filepath.relative_to(BASE_DIR))
        mtime_ms = filepath.stat().st_mtime_ns / 1_000_000

        # Skip files older than prune threshold based on filename date
        date_match = re.search(r'(\d{4}-\d{2}-\d{2})', filepath.name)
        if date_match and date_match.group(1) < prune_cutoff:
            skipped += 1
            continue

        # Skip unchanged files
        cached_mtime = cache.get('_file_mtimes', {}).get(rel_path)
        if cached_mtime and abs(cached_mtime - mtime_ms) < 1000:
            skipped += 1
            continue

        try:
            content = read_vault_text(filepath)
            entry = _parse_meeting_file_python(content, filepath.name, rel_path)

            idx = existing_by_source.get(rel_path)
            if idx is not None:
                cache['meetings'][idx] = entry
            else:
                cache['meetings'].append(entry)
                existing_by_source[rel_path] = len(cache['meetings']) - 1

            cache.setdefault('_file_mtimes', {})[rel_path] = mtime_ms
            processed += 1
        except Exception:
            skipped += 1

    # Prune old entries
    cache['meetings'] = [m for m in cache['meetings']
                         if not m.get('date') or m['date'] >= prune_cutoff]

    # Sort by date descending
    cache['meetings'].sort(key=lambda m: m.get('date', ''), reverse=True)

    # Save
    cache['last_updated'] = datetime.now().isoformat()
    MEETING_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    write_vault_text(MEETING_CACHE_FILE, json.dumps(cache, indent=2) + '\n')

    return {
        'success': True,
        'processed': processed,
        'skipped': skipped,
        'total_cached': len(cache['meetings']),
    }


def _parse_meeting_file_python(content: str, filename: str, rel_path: str) -> Dict[str, Any]:
    """Parse a single meeting file into a cache entry (Python implementation)."""

    # Frontmatter
    fm = {}
    fm_match = re.match(r'^---\n(.*?)\n---', content, re.DOTALL)
    if fm_match:
        for line in fm_match.group(1).split('\n'):
            kv = re.match(r'^(\w+):\s*(.+)', line)
            if kv:
                val = kv.group(2).strip().strip('"')
                if val.startswith('[') and val.endswith(']'):
                    val = [s.strip() for s in val[1:-1].split(',') if s.strip()]
                fm[kv.group(1)] = val

    # Date
    date_val = fm.get('date') or fm.get('created')
    if not date_val:
        dm = re.search(r'(\d{4}-\d{2}-\d{2})', filename)
        date_val = dm.group(1) if dm else None
    if date_val and not isinstance(date_val, str):
        date_val = str(date_val)

    # Title
    title_match = re.search(r'^# (.+)$', content, re.MULTILINE)
    title = title_match.group(1).strip() if title_match else (
        re.sub(r'\.md$', '', re.sub(r'^\d{4}-\d{2}-\d{2}\s*-?\s*', '', filename)).strip()
    )

    # Attendees
    attendees = fm.get('participants') or fm.get('attendees') or []
    if isinstance(attendees, str):
        attendees = [s.strip() for s in attendees.split(',')]

    # Sections
    def extract_section(heading):
        pattern = rf'^## {re.escape(heading)}\b.*$'
        match = re.search(pattern, content, re.MULTILINE | re.IGNORECASE)
        if not match:
            return []
        start = match.end()
        end_match = re.search(r'^## ', content[start:], re.MULTILINE)
        block = content[start:start + end_match.start()] if end_match else content[start:]
        items = []
        for line in block.split('\n'):
            stripped = line.strip()
            if stripped.startswith('- '):
                item = stripped[2:].strip()
                item = re.sub(r'^\[[ x]\]\s*', '', item)
                item = re.sub(r'\s*✅\s*\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}', '', item)
                item = re.sub(r'\s*\^task-\d{8}-\d{3,}\b', '', item)
                item = re.sub(r'\[\[[^\]|]*\|([^\]]*)\]\]', r'\1', item)
                item = re.sub(r'\[\[([^\]]*)\]\]', r'\1', item)
                item = re.sub(r'\*\*([^*]+)\*\*', r'\1', item)
                if item:
                    items.append(item)
        return items

    decisions = extract_section('Decisions') or extract_section('Key Decisions')
    action_items = extract_section('Action Items')
    key_points = extract_section('Key Points') or extract_section('Summary')

    return {
        'date': date_val,
        'title': title,
        'source_file': rel_path,
        'attendees': attendees,
        'company': fm.get('company'),
        'decisions': decisions,
        'action_items': action_items,
        'key_points': key_points,
        'sentiment': 'neutral',
        'cached_at': datetime.now().isoformat(),
    }


def _meeting_day(recorded: Optional[str], meeting_file: Path) -> str:
    """Return a note's YYYY-MM-DD day, or '' when nothing records one.

    Synced notes live in a dated folder under a file name with no date.
    """
    for source in (recorded, meeting_file.name, meeting_file.parent.name):
        match = re.search(r'\d{4}-\d{2}-\d{2}', source or '')
        if match:
            return match.group(0)
    return ''


def _table_cell(value: str) -> str:
    """Escape pipes, which would otherwise split a Markdown table cell."""
    return value.replace('|', '\\|')


def _page_link(label: str, target: str, from_page: Path) -> str:
    """Return a Markdown link from one vault page to another, for a table cell.

    The target is relative to the linking page, so the link still opens after
    the vault folder moves or syncs to another computer. It is percent-encoded
    because Markdown ends an unencoded target at the first space.
    """
    relative = Path(os.path.relpath(target, from_page.parent)).as_posix()
    # Parentheses are encoded although a URL path allows them: an unmatched one
    # ends the target early. The other punctuation stays readable.
    encoded = quote(relative, safe="/!$&'*+,;=:@")
    return f'[{_table_cell(label)}]({encoded})'


def find_meetings_for_company(
    company_name: str, domains: List[str], page_stem: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Find meetings that name a company in full or mention one of its domains."""
    meetings = []
    roots = [get_meetings_dir(), get_archived_meetings_dir()]
    page_stem = page_stem or company_name.replace(' ', '_')
    own_keys = {_company_key(value) for value in (company_name, page_stem)}
    similar = [
        stem for key, stem in _company_page_stems().items()
        if key not in own_keys and any(own in key for own in own_keys)
    ]

    def any_of(names: List[str]) -> str:
        return '|'.join(
            r',?[\s_]+'.join(map(re.escape, words))
            for name in names
            if (words := re.findall(r'[^\s_,]+', fold(name)))
        )

    # Similar names come first so "Acme Labs" is read whole, never as "Acme".
    name_match = re.compile(
        rf'(?<![\w-])(?:(?:{any_of(similar) or "(?!)"})|(?P<own>{any_of([company_name, page_stem])}))(?![\w-])'
    )
    domain_match = re.compile(
        rf'(?<![\w-])(?:{any_of(domains) or "(?!)"})(?![\w-]|\.\w)'
    )

    for meeting_file in _iter_meeting_note_files(roots[0]) + _iter_meeting_note_files(roots[1]):
        content = read_vault_text(meeting_file)
        text = fold(content)
        if domain_match.search(text) or any(m['own'] for m in name_match.finditer(text)):
            entry = _parse_meeting_file_python(content, meeting_file.name, str(meeting_file))
            meetings.append({
                'date': _meeting_day(entry['date'], meeting_file),
                'title': entry['title'],
                'filepath': str(meeting_file)
            })

    # Sort by date descending
    meetings.sort(key=lambda x: x['date'], reverse=True)
    return meetings[:10]  # Return last 10 meetings

def refresh_company_page(company_path: str) -> Dict[str, Any]:
    """Refresh all aggregated sections on a company page"""
    
    # Normalize path
    if not company_path.endswith('.md'):
        company_path += '.md'
    
    if company_path.startswith('05-Areas/'):
        filepath = BASE_DIR / company_path
    else:
        filepath = COMPANIES_DIR / Path(company_path).name
    
    if not filepath.exists():
        return {
            'success': False,
            'error': f'Company page not found: {filepath}'
        }
    
    content = read_vault_text(filepath)
    company_name = filepath.stem.replace('_', ' ')
    
    name, domains = _structured_company_fields(filepath)
    people = find_people_at_company(name, page_stem=filepath.stem)
    meetings = find_meetings_for_company(name, domains, page_stem=filepath.stem)
    
    # Find related tasks
    tasks = find_tasks_for_page(company_path)
    
    timestamp = _tz_now().strftime('%Y-%m-%d %H:%M')
    
    # Build Key Contacts section
    contacts_section = "## Key Contacts\n\n"
    contacts_section += f"<!-- Auto-populated from People pages that name or link to: {company_name} -->\n\n"
    if people:
        contacts_section += "| Name | Role | Last Interaction |\n"
        contacts_section += "|------|------|------------------|\n"
        for person in people:
            name_link = _page_link(person['name'], person['filepath'], filepath)
            role = person.get('role') or '-'
            last = person.get('last_interaction') or '-'
            if person.get('suggested'):
                name_link += ' (suggested)'
            contacts_section += f"| {name_link} | {role} | {last} |\n"
    else:
        contacts_section += "*No contacts found. Add Company Page field to Person pages to link them here.*\n"
    contacts_section += f"\n*Updated: {timestamp}*"
    
    # Build Meeting History section
    meetings_section = "## Meeting History\n\n"
    meetings_section += "<!-- Auto-populated from meetings that name this company or match its domains -->\n\n"
    if meetings:
        meetings_section += "| Date | Topic | Link |\n"
        meetings_section += "|------|-------|------|\n"
        for meeting in meetings:
            link = _page_link(meeting['date'] or 'Open', meeting['filepath'], filepath)
            meetings_section += f"| {meeting['date'] or '-'} | {_table_cell(meeting['title'])} | {link} |\n"
    else:
        meetings_section += "*No meetings found. Add domains to this company page for automatic matching.*\n"
    meetings_section += "\n*Meetings matched by company or domain*"
    
    # Build Related Tasks section
    tasks_section = "## Related Tasks\n\n"
    tasks_section += "<!-- Synced from 03-Tasks/Tasks.md via task MCP -->\n\n"
    tasks_section += f"*Synced from 03-Tasks/Tasks.md — {timestamp}*\n\n"
    if tasks:
        tasks_section += "| Status | Task | Priority |\n"
        tasks_section += "|--------|------|----------|\n"
        for task in tasks:
            status = "✅" if task['completed'] else "⏳"
            tasks_section += f"| {status} | {task['title']} | {task['priority']} |\n"
    else:
        tasks_section += "*No related tasks*\n"
    
    # Replace sections in content. The replacements are functions because
    # re.sub reads backslashes in a replacement string, such as one in a
    # meeting title, as escapes.
    # Key Contacts
    contacts_pattern = r'## Key Contacts\n.*?(?=\n## |\Z)'
    if re.search(contacts_pattern, content, re.DOTALL):
        content = re.sub(contacts_pattern, lambda _match: contacts_section, content, flags=re.DOTALL)
    
    # Meeting History
    meetings_pattern = r'## Meeting History\n.*?(?=\n## |\Z)'
    if re.search(meetings_pattern, content, re.DOTALL):
        content = re.sub(meetings_pattern, lambda _match: meetings_section, content, flags=re.DOTALL)
    
    # Related Tasks
    tasks_pattern = r'## Related Tasks\n.*?(?=\n## |\Z)'
    if re.search(tasks_pattern, content, re.DOTALL):
        content = re.sub(tasks_pattern, lambda _match: tasks_section, content, flags=re.DOTALL)
    
    # Update the Updated timestamp at the bottom
    content = re.sub(r'\*Updated: .*?\*', f'*Updated: {timestamp}*', content)
    
    write_vault_text(filepath, content)
    
    return {
        'success': True,
        'company': company_name,
        'contacts_found': len(people),
        'meetings_found': len(meetings),
        'tasks_found': len(tasks),
        'filepath': str(filepath)
    }

def list_companies() -> List[Dict[str, Any]]:
    """List all company pages"""
    companies = []
    
    if not COMPANIES_DIR.exists():
        return companies

    parsed_people = read_all_people_pages()

    for company_file in COMPANIES_DIR.glob('*.md'):
        content = read_vault_text(company_file)
        entity = parse_entity_page(company_file)
        
        # Canonical pages keep status in frontmatter; parse_entity_page also
        # retains the old table/inline fallbacks for legacy pages.
        company = {
            'name': entity.get('name') or company_file.stem.replace('_', ' '),
            'filepath': str(company_file),
            'stage': entity.get('status'),
            'industry': None
        }
        
        for line in content.split('\n'):
            if '**Industry**' in line and '|' in line:
                parts = line.split('|')
                if len(parts) >= 3:
                    company['industry'] = parts[2].strip()
        
        # Count related items
        company['contacts'] = len(
            find_people_at_company(company['name'], parsed_people, company_file.stem)
        )
        
        companies.append(company)
    
    return companies

def create_company_page(name: str, website: str = '', industry: str = '', 
                       size: str = '', stage: str = 'Prospect', 
                       domains: List[str] = None) -> Dict[str, Any]:
    """Create a new company page from the canonical entity template."""

    if not capability_rooms.enabled("companies", profile_path=USER_PROFILE_FILE):
        return feature_status(
            "Companies room",
            "off",
            "The Companies room is off. Turn it on with /manage-capabilities when you want it.",
        )
    
    # Ensure directory exists
    COMPANIES_DIR.mkdir(parents=True, exist_ok=True)
    
    # Sanitize filename
    filename = name.replace(' ', '_').replace('/', '_')
    filepath = COMPANIES_DIR / f"{filename}.md"
    
    if filepath.exists():
        return {
            'success': False,
            'error': f'Company page already exists: {filepath}'
        }
    
    # Derive the domain exactly as this tool always has when callers only
    # provide a website; canonical rendering normalizes the final list.
    if not domains:
        if website:
            domain = website.replace('https://', '').replace('http://', '').replace('www.', '').split('/')[0]
            domains = [domain]
        else:
            domains = []
    content = render_company_page(
        name,
        domains=domains,
        website=website or None,
        status=stage,
    )

    # The canonical renderer has no frontmatter field for industry or size, but
    # this tool has always accepted both. Dropping them silently would lose the
    # caller's input with no error, so record them under Notes where the user
    # can see and edit them, leaving the machine-managed frontmatter canonical.
    supplied_details = [
        f"- **Industry:** {industry}" if industry else None,
        f"- **Size:** {size}" if size else None,
    ]
    supplied_details = [line for line in supplied_details if line]
    if supplied_details:
        content = content.replace(
            "## Notes\n\n",
            "## Notes\n\n" + "\n".join(supplied_details) + "\n\n",
            1,
        )

    try:
        created = create_page_if_absent(
            filepath,
            content,
            allowed_root=COMPANIES_DIR,
        )
    except OSError as exc:
        return {
            'success': False,
            'error': f'Could not create company page: {exc}',
        }
    if created.status == 'exists':
        return {
            'success': False,
            'error': f'Company page already exists: {filepath}',
        }
    if created.status != 'created':
        return {
            'success': False,
            'error': f'Refusing unsafe company page path: {filepath}',
        }
    
    return {
        'success': True,
        'company': name,
        'filepath': str(filepath),
        'message': f"Created company page: {filepath}"
    }


# ============================================================================
# QUARTERLY GOAL MANAGEMENT
# ============================================================================

def get_quarter_info(quarter_date: Optional[date] = None) -> Dict[str, Any]:
    """Calculate quarter information based on q1_start_month from user profile"""
    if quarter_date is None:
        quarter_date = _tz_today()
    
    # Read q1_start_month from user profile
    q1_start_month = 1  # Default to January
    if USER_PROFILE_FILE.exists() and yaml:
        try:
            content = read_vault_text(USER_PROFILE_FILE)
            data = yaml.safe_load(content)
            if data and 'quarterly_planning' in data:
                q1_start_month = data['quarterly_planning'].get('q1_start_month', 1)
        except Exception as e:
            logger.error(f"Error reading q1_start_month: {e}")
    
    # Calculate which quarter we're in based on q1_start_month
    month = quarter_date.month
    year = quarter_date.year
    
    # Calculate quarter number (1-4)
    months_since_q1_start = (month - q1_start_month) % 12
    quarter_num = (months_since_q1_start // 3) + 1
    
    # Calculate quarter start/end dates
    q_start_month = ((quarter_num - 1) * 3 + q1_start_month - 1) % 12 + 1
    q_start_year = year if q_start_month >= q1_start_month or month >= q1_start_month else year - 1
    
    quarter_start = date(q_start_year, q_start_month, 1)
    
    # Calculate end month
    q_end_month = (q_start_month + 2) % 12
    if q_end_month == 0:
        q_end_month = 12
    q_end_year = q_start_year if q_end_month > q_start_month else q_start_year + 1
    
    # Last day of end month
    import calendar
    last_day = calendar.monthrange(q_end_year, q_end_month)[1]
    quarter_end = date(q_end_year, q_end_month, last_day)
    
    return {
        'quarter': f"Q{quarter_num} {year}",
        'quarter_num': quarter_num,
        'year': year,
        'start_date': quarter_start,
        'end_date': quarter_end,
        'weeks_remaining': ((quarter_end - _tz_today()).days // 7) if quarter_end >= _tz_today() else 0
    }

def generate_goal_id(quarter: str, existing_goals: List[Dict]) -> str:
    """Generate unique goal ID like Q1-2026-goal-1"""
    # Extract quarter and year from quarter string like "Q1 2026"
    parts = quarter.split()
    q_num = parts[0]  # e.g., "Q1"
    year = parts[1] if len(parts) > 1 else str(_tz_today().year)
    
    # Find highest existing goal number for this quarter
    max_num = 0
    prefix = f"{q_num}-{year}-goal-"
    for goal in existing_goals:
        # A hand-written goal heading has no ID at all, and it is exactly the
        # vault migrate_quarterly_goals exists to repair.
        existing_id = goal.get('goal_id')
        if existing_id and existing_id.startswith(prefix):
            try:
                num = int(existing_id.split('-')[-1])
                max_num = max(max_num, num)
            except (ValueError, IndexError):
                continue
    
    return f"{prefix}{max_num + 1}"

def extract_goal_id(text: str) -> Optional[str]:
    """Extract goal ID from text like ^Q1-2026-goal-1"""
    match = re.search(r'\^(' + GOAL_ID_PATTERN + r')', text)
    return match.group(1) if match else None


def extract_goal_id_tag(text: str) -> Optional[str]:
    """Extract a bracketed goal tag like [Q4-2026-goal-2] from a priority line."""
    match = _GOAL_TAG_RE.search(text)
    return match.group(1) if match else None


def extract_linked_goal_id(text: str) -> Optional[str]:
    """Extract a goal id from a priority heading or metadata line.

    Accepts [Q4-2026-goal-2], ^Q4-2026-goal-2, and the same id with no
    brackets or caret. The explicit forms win so a nearby mention cannot
    steal a more specific link.
    """
    tagged = extract_goal_id_tag(text)
    if tagged:
        return tagged
    careted = extract_goal_id(text)
    if careted:
        return careted
    match = _BARE_GOAL_ID_RE.search(text)
    return match.group(1) if match else None


def _pillar_display_name(pillar: str) -> str:
    """Heading label: the pillar's display name, falling back to the id."""
    ensure_pillars_current()
    info = PILLARS.get(pillar)
    if not info:
        return pillar
    name = str(info.get('name') or '').strip()
    return name or pillar


def _is_template_example_goal(goal: Dict[str, Any]) -> bool:
    """True for the seeded 'replace this' example, not a user goal."""
    return (goal.get('title') or '').strip() == TEMPLATE_EXAMPLE_GOAL_TITLE


def _strip_template_example_goals(content: str) -> str:
    """Remove seeded example goal blocks so they do not occupy a number."""
    lines = content.split('\n')
    kept: List[str] = []
    i = 0
    while i < len(lines):
        goal_match = re.match(
            r'###\s+(\d+)\.\s+(.+?)\s+—\s+\*\*(.+?)\*\*',
            lines[i],
        )
        if goal_match and goal_match.group(2).strip() == TEMPLATE_EXAMPLE_GOAL_TITLE:
            i += 1
            while i < len(lines) and not line_ends_goal_body(lines[i]):
                i += 1
            while i < len(lines) and lines[i].strip() == '':
                i += 1
            continue
        kept.append(lines[i])
        i += 1
    return '\n'.join(kept)

def _fiscal_quarter_window(day: date, q1_start_month: int) -> tuple:
    """First and last day of the fiscal quarter containing `day`.

    Worked out from the fiscal start month by counting whole months, so it does
    not depend on get_quarter_info's own start-year arithmetic.
    """
    import calendar
    index = day.year * 12 + (day.month - 1)
    start_index = index - ((index - (q1_start_month - 1)) % 3)
    start = date(start_index // 12, start_index % 12 + 1, 1)
    end_index = start_index + 2
    end_year, end_month = end_index // 12, end_index % 12 + 1
    end = date(end_year, end_month, calendar.monthrange(end_year, end_month)[1])
    return start, end


def _fiscal_quarter_label(day: date, q1_start_month: int) -> str:
    """The quarter name get_quarter_info gives to the quarter containing `day`.

    Kept identical to that function on purpose: goals are matched against these
    strings, so a different naming rule here would simply fail to match.
    """
    return f"Q{((day.month - q1_start_month) % 12) // 3 + 1} {day.year}"


def _normalize_quarter_label(quarter: str) -> Optional[str]:
    """Accept 'Q1 2026', 'Q1-2026', or 'q1 2026' and return 'Q1 2026'."""
    raw = re.sub(r'\s+', ' ', (quarter or '').strip())
    match = re.fullmatch(r'[Qq]([1-4])[\s-]+(\d{4})', raw)
    if not match:
        return None
    return f"Q{match.group(1)} {match.group(2)}"


def _q1_start_month_from_profile() -> int:
    """Read q1_start_month the same way get_quarter_info does."""
    q1_start_month = 1
    if USER_PROFILE_FILE.exists() and yaml:
        try:
            data = yaml.safe_load(read_vault_text(USER_PROFILE_FILE))
            if data and isinstance(data.get('quarterly_planning'), dict):
                value = data['quarterly_planning'].get('q1_start_month', 1)
                if isinstance(value, int) and 1 <= value <= 12:
                    q1_start_month = value
        except Exception as e:
            logger.error(f"Error reading q1_start_month: {e}")
    return q1_start_month


def _quarter_info_from_label(quarter: str) -> Optional[Dict[str, Any]]:
    """Dates and label for an explicit quarter= argument."""
    label = _normalize_quarter_label(quarter)
    if not label:
        return None
    year = int(label.split()[1])
    q1 = _q1_start_month_from_profile()
    for candidate_year in (year, year - 1, year + 1):
        for month in range(1, 13):
            day = date(candidate_year, month, 15)
            if _fiscal_quarter_label(day, q1) == label:
                return get_quarter_info(day)
    return None


def _quarter_from_goal_id(goal_id: Optional[str]) -> str:
    """Calendar-form IDs name their quarter; fiscal IDs leave this empty."""
    if not goal_id:
        return ''
    match = re.match(r'Q(\d+)-(\d{4})-goal-', goal_id)
    if not match:
        return ''
    return f"Q{match.group(1)} {match.group(2)}"


def _quarter_already_in_file(goals: List[Dict[str, Any]]) -> Optional[str]:
    """Quarter a goals file is already written for, from labels or IDs."""
    for goal in goals:
        label = _normalize_quarter_label(str(goal.get('quarter') or ''))
        if not label:
            label = _quarter_from_goal_id(goal.get('goal_id'))
        if label:
            return label
    return None


def _quarters_adjacent_to_today(today: date) -> set:
    """Last, live, and next fiscal quarter names for `today`."""
    q1_start_month = _q1_start_month_from_profile()
    live_start, live_end = _fiscal_quarter_window(today, q1_start_month)
    return {
        _fiscal_quarter_label(live_start - timedelta(days=1), q1_start_month),
        _fiscal_quarter_label(today, q1_start_month),
        _fiscal_quarter_label(live_end + timedelta(days=1), q1_start_month),
    }


def _inheritable_file_quarter(
    goals: List[Dict[str, Any]], today: date
) -> Optional[str]:
    """File quarter only when it is last, live, or next.

    After a rollover the page on disk still names last quarter. Keep using it
    so a new goal continues those IDs and listing does not hide the page.
    Expired seeds (Q1 2026) and far-future labels are never inherited.
    """
    inherited = _quarter_already_in_file(goals)
    if inherited and inherited in _quarters_adjacent_to_today(today):
        return inherited
    return None


def _declared_planning_quarter(today: date) -> Optional[str]:
    """The quarter the user says they are planning, when it is safe to use.

    Someone preparing the next quarter early records that choice in their
    profile. It is returned only when it names the quarter running now or the
    one starting immediately after, so vaults still carrying the Q1 2026 value
    seeded into early installs — a value nothing ever rewrites — can never be
    stranded in a quarter that is long gone.

    Deliberately independent of get_quarter_info: that function answers "which
    quarter is it now", which velocity and weekly pacing depend on. Pointing it
    at a quarter that has not started yet produces negative elapsed weeks and a
    "behind pace" verdict for a quarter nobody has begun.
    """
    if not (USER_PROFILE_FILE.exists() and yaml):
        return None
    try:
        data = yaml.safe_load(read_vault_text(USER_PROFILE_FILE))
    except Exception as e:
        logger.error(f"Error reading quarterly_planning: {e}")
        return None

    configured = data.get('quarterly_planning') if isinstance(data, dict) else None
    if not isinstance(configured, dict):
        return None

    # An absent or blank key parses as None, whose str() is the word "None" —
    # treat every empty shape as "not chosen" rather than as a bad value.
    raw = str(configured.get('current_quarter') or '').strip()
    if not re.fullmatch(r'Q[1-4]\s+\d{4}', raw):
        if raw:
            # Say so rather than falling back silently: a near miss like
            # "q4 2026" or "Q4-2026" is otherwise indistinguishable from the
            # bug where the chosen quarter was ignored altogether.
            logger.warning(
                "Ignoring quarterly_planning.current_quarter %r: expected the "
                "form 'Q4 2026'. Using today's quarter instead.",
                raw,
            )
        return None
    declared = re.sub(r'\s+', ' ', raw)

    q1_start_month = configured.get('q1_start_month', 1)
    if not isinstance(q1_start_month, int) or not 1 <= q1_start_month <= 12:
        q1_start_month = 1

    # Name the quarter running now and the one starting the day after it ends,
    # then accept the declaration only if it is one of those two. Comparing
    # names rather than reconstructing dates from the name removes the guesswork
    # about which calendar year a quarter that straddles new year belongs to.
    _, live_end = _fiscal_quarter_window(today, q1_start_month)
    allowed = {
        _fiscal_quarter_label(today, q1_start_month),
        _fiscal_quarter_label(live_end + timedelta(days=1), q1_start_month),
    }
    return declared if declared in allowed else None


_GOAL_TAG_RE = re.compile(r'\[(' + GOAL_ID_PATTERN + r')\]')
_BARE_GOAL_ID_RE = re.compile(
    r'(?<![A-Za-z0-9_-])(' + GOAL_ID_PATTERN + r')(?![A-Za-z0-9_-])'
)
# Seeded into a new Quarter_Goals.md so the page is not blank. Creating a real
# goal must replace it, not number around it (DEX-239).
TEMPLATE_EXAMPLE_GOAL_TITLE = "Replace this with your first goal"


_TOP_LEVEL_ITEM_RE = re.compile(r'(?:[-*]|\d+\.)\s')
_BULLETED_SUCCESS_RE = re.compile(
    r'\s+[-*]\s+(?:\*\*)?(?:What success looks like|Success):(?:\*\*)?(.*)',
    re.IGNORECASE,
)
_NESTED_MILESTONE_RE = re.compile(r'(\s+)[-*]\s+\[([ xX])\]')


# A list item carrying one of a heading goal's own details, in the spellings the
# Work and career tools read them.
_GOAL_DETAIL_ITEM_RE = re.compile(
    r'(?:[-*]|\d+\.)\s+(?:(?:\*\*)?(?i:Status|History|Key milestones):'
    r'|\*\*(?:Progress|Career goal|Skills developing|Impact level):\*\*)'
)


def ends_heading_success_text(line: str, so_far: str) -> bool:
    """Whether a list item under a heading goal's success label is the next detail.

    A list right below the label is the success text itself, so a list item ends
    it only after a sentence, or when it is one of the goal's own details.
    """
    item = line.lstrip()
    is_item = _TOP_LEVEL_ITEM_RE.match
    if not is_item(item):
        return False
    after_sentence = bool(so_far) and not is_item(so_far)
    return after_sentence or bool(_GOAL_DETAIL_ITEM_RE.match(item))


def _spell_nested_milestone(line: str) -> str:
    """Spell a bulleted goal's nested box the way read_milestones reads it.

    For the copy in memory only; the page keeps the person's own marks.
    """
    return _NESTED_MILESTONE_RE.sub(
        lambda box: f'{box.group(1)}- [{box.group(2).lower()}]', line, count=1
    )


def parse_quarterly_goals(filepath: Path) -> List[Dict[str, Any]]:
    """Parse quarterly goals from 01-Quarter_Goals/Quarter_Goals.md"""
    if not filepath.exists():
        return []
    
    content = read_vault_text(filepath)
    goals = []
    
    # Parse frontmatter if present
    quarter_info = {}
    if content.startswith('---'):
        try:
            end_idx = content.find('---', 3)
            if end_idx > 0 and yaml:
                frontmatter = content[3:end_idx]
                quarter_info = yaml.safe_load(frontmatter) or {}
        except Exception as e:
            logger.error(f"Error parsing frontmatter: {e}")
    
    # Parse goal sections (### 1. Goal Title — **Pillar** ^goal-id)
    lines = content.split('\n')
    freeform_lines = list(lines)
    headings = [match for match in map(HEADING_GOAL_RE.match, lines) if match]
    match_bulleted_goal = bulleted_goal_matcher(lines)

    i = 0
    while i < len(lines):
        line = lines[i]
        
        # Match goal headers like ### 1. Launch Product v2.0 — **Growth** ^Q1-2026-goal-1
        goal_match = HEADING_GOAL_RE.match(line)
        bulleted_match = None if goal_match else match_bulleted_goal(line)
        if goal_match or bulleted_match:
            if goal_match:
                goal_num = int(goal_match.group(1))
                title = goal_match.group(2).strip()
                pillar = goal_match.group(3).strip()
                goal_id = goal_match.group(4) if goal_match.group(4) else None
            else:
                goal_num = len(goals) + 1
                title = re.sub(r'\*\*(.+?)\*\*', r'\1', bulleted_match.group('title')).strip()
                pillar = (bulleted_match.group('pillar') or '').strip()
                goal_id = bulleted_match.group('goal_id')

            end = i + 1
            while (
                end < len(lines)
                and not line_ends_goal_body(lines[end])
                and not match_bulleted_goal(lines[end])
                and not (bulleted_match and _TOP_LEVEL_ITEM_RE.match(lines[end]))
            ):
                end += 1
            if bulleted_match:
                freeform_lines[i:end] = [''] * (end - i)
                lines[i + 1:end] = map(_spell_nested_milestone, lines[i + 1:end])

            # Extract success criteria and milestones from following lines
            success_criteria = ''
            progress = 0
            last_updated = None
            career_goal_id = None
            skills_developed = []
            impact_level = None
            
            j = i + 1
            while j < end:
                success_match = bulleted_match and _BULLETED_SUCCESS_RE.match(lines[j])
                if success_match and success_match.group(1).strip():
                    success_criteria = success_match.group(1)
                elif success_match or '**What success looks like:**' in lines[j]:
                    k = j + 1
                    while k < end and lines[k].strip() and not lines[k].startswith('**'):
                        next_detail = (
                            lines[k].strip().startswith('-') if bulleted_match
                            else ends_heading_success_text(lines[k], success_criteria)
                        )
                        if next_detail:
                            break
                        success_criteria += lines[k].strip() + ' '
                        k += 1
                elif '**Progress:**' in lines[j]:
                    progress_match = re.search(r'(\d+)%', lines[j])
                    if progress_match:
                        progress = int(progress_match.group(1))
                elif '**Career goal:**' in lines[j]:
                    career_match = re.search(r'\*\*Career goal:\*\*\s*(.+)', lines[j])
                    if career_match:
                        career_goal_id = career_match.group(1).strip()
                elif '**Skills developing:**' in lines[j]:
                    skills_match = re.search(r'\*\*Skills developing:\*\*\s*(.+)', lines[j])
                    if skills_match:
                        skills_developed = [s.strip() for s in skills_match.group(1).split(',')]
                elif '**Impact level:**' in lines[j]:
                    impact_match = re.search(r'\*\*Impact level:\*\*\s*(low|medium|high)', lines[j])
                    if impact_match:
                        impact_level = impact_match.group(1)
                j += 1

            milestones = read_milestones(lines[i + 1:end])
            counted = milestone_progress(milestones)
            
            goals.append({
                'goal_id': goal_id,
                'goal_num': goal_num,
                'title': title,
                'pillar': pillar,
                'success_criteria': success_criteria.strip(),
                'milestones': milestones,
                'progress': progress if counted is None else counted,
                'progress_method': 'manual' if counted is None else 'milestones',
                'last_updated': last_updated,
                'quarter': (
                    _quarter_from_goal_id(goal_id)
                    or quarter_info.get('quarter', '')
                ),
                'line_number': i + 1,
                'career_goal_id': career_goal_id,
                'skills_developed': skills_developed,
                'impact_level': impact_level,
                'provisional': False,
            })

        i += 1

    if headings:
        return goals

    # Lenient fallback: a freeform numbered/bulleted goal list is recovered as
    # provisional goals rather than silently parsing to nothing.
    return goals + _recover_freeform_goals(freeform_lines, quarter_info, goals)

def _recover_freeform_goals(
    lines: List[str], quarter_info: Dict[str, Any], saved_goals: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Recover a freeform goal list as provisional goals with generated IDs.

    Provisional goal IDs exist nowhere on disk, so consumers must never
    auto-link or write against them - they exist only so the goals can be
    surfaced for one-time structuring.
    """
    numbered_items: List[tuple[int, str]] = []
    bulleted_items: List[tuple[int, str]] = []
    in_code_fence = False

    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith('```'):
            in_code_fence = not in_code_fence
            continue
        if in_code_fence:
            continue

        numbered_match = re.match(r'^\d+\.\s+(.+)$', stripped)
        bullet_match = re.match(r'^-\s+(?!\[[^\]]?\])(.+)$', stripped)
        text = None
        target = None
        if numbered_match:
            text = numbered_match.group(1)
            target = numbered_items
        elif bullet_match:
            text = bullet_match.group(1)
            target = bulleted_items
        if text is None:
            continue

        text = re.sub(r'\*\*(.+?)\*\*', r'\1', text).strip()
        if len(text) < 4 or not re.search(r'[A-Za-z]', text):
            continue
        target.append((index, text))

    # Numbered lists are the stronger goal signal; bullets only count when no
    # numbered list exists at all.
    recovered_items = numbered_items or bulleted_items
    if not recovered_items:
        return []

    quarter = str(quarter_info.get('quarter') or '').strip() or get_quarter_info()['quarter']
    goals: List[Dict[str, Any]] = []
    for goal_num, (line_index, title) in enumerate(
        recovered_items, start=len(saved_goals) + 1
    ):
        goals.append({
            'goal_id': generate_goal_id(quarter, saved_goals + goals),
            'goal_num': goal_num,
            'title': title,
            'pillar': '',
            'success_criteria': '',
            'milestones': [],
            'progress': 0,
            'progress_method': 'manual',
            'last_updated': None,
            'quarter': quarter_info.get('quarter', ''),
            'line_number': line_index + 1,
            'career_goal_id': None,
            'skills_developed': [],
            'impact_level': None,
            'provisional': True,
        })
    return goals

def get_goal_by_id(goal_id: str) -> Optional[Dict[str, Any]]:
    """Get a specific goal by its ID"""
    goals_file = QUARTER_GOALS_FILE
    
    goals = parse_quarterly_goals(goals_file)
    for goal in goals:
        if goal.get('goal_id') == goal_id:
            return goal
    return None

def find_linked_priorities(goal_id: str) -> List[Dict[str, Any]]:
    """Find all weekly priorities linked to a goal"""
    # A goal with no ID cannot own a link. Without this guard the reference
    # pattern below would collapse to a bare word boundary and match every
    # priority line, inventing links that were never written.
    if not goal_id:
        return []

    priorities_file = get_week_priorities_file()
    if not priorities_file.exists():
        return []
    
    content = read_vault_text(priorities_file)
    lines = content.split('\n')
    
    goal_reference = re.compile(
        rf'(?<![A-Za-z0-9_-]){re.escape(goal_id)}(?![A-Za-z0-9_-])'
    )
    linked_priorities = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        is_priority_line = '**' in line and (
            '- [ ]' in line
            or '- [x]' in line
            or bool(re.match(r'\d+\.\s+', stripped))
        )
        if not is_priority_line:
            continue

        linked = bool(goal_reference.search(line))
        if not linked:
            for metadata_line in lines[i + 1:]:
                if not re.match(r'^\s+-\s+', metadata_line):
                    break
                if 'Quarterly goal:' in metadata_line and goal_reference.search(metadata_line):
                    linked = True
                    break
        if not linked:
            continue

        completed = '- [x]' in line
        if re.match(r'\d+\.\s+', stripped):
            completed = completed or any(
                map(_priority_line_is_complete, [line, *_priority_metadata_lines(lines, i)])
            )

        # Extract priority ID
        priority_id = extract_priority_id(line)

        # Extract title
        title_match = re.search(r'(?:\d+\.\s+)?(.+?)\s+—', line)
        if not title_match:
            title_match = re.search(r'\*\*(.+?)\*\*', line)
        title = title_match.group(1).strip() if title_match else stripped

        linked_priorities.append({
            'priority_id': priority_id,
            'title': title,
            'completed': completed,
            'line_number': i + 1
        })

    return linked_priorities

def calculate_goal_progress(goal_id: str) -> Dict[str, Any]:
    """Return a goal's percentage with the work linked to it.

    Milestones decide the percentage, or the saved number when there are none.
    Linked priorities and tasks are counted beside it and never move it: this
    week's page says nothing about the rest of the quarter.
    """
    goal = get_goal_by_id(goal_id) or {}
    milestones = goal.get('milestones', [])
    priorities = find_linked_priorities(goal_id)
    linked_tasks = [
        task for task in get_all_tasks()
        if task.get('source', 'tasks') == 'tasks' and task.get('goal') == goal_id
    ]
    done_tasks = sum(1 for task in linked_tasks if task.get('completed'))

    return {
        'progress': goal.get('progress', 0),
        'progress_method': goal.get('progress_method', 'manual'),
        'completed_milestones': sum(1 for m in milestones if m['completed']),
        'total_milestones': len(milestones),
        'completed_priorities': sum(1 for p in priorities if p['completed']),
        'total_priorities': len(priorities),
        'open_tasks': len(linked_tasks) - done_tasks,
        'done_tasks': done_tasks,
    }

def update_goal_in_file(goal_id: str, updates: Dict[str, Any]) -> bool:
    """Update a heading goal's fields in 01-Quarter_Goals/Quarter_Goals.md.

    A bulleted goal has no Progress line of its own, and the next one down the
    page belongs to another goal, so its line is skipped and the file left as it is.
    """
    goals_file = QUARTER_GOALS_FILE
    
    if not goals_file.exists():
        return False
    
    content = read_vault_text(goals_file)
    lines = content.split('\n')
    
    # Find the goal
    goal_line_idx = None
    goal_anchor = re.compile(re.escape(f'^{goal_id}') + r'(?!\d)')
    for i, line in enumerate(lines):
        if goal_anchor.search(line) and not BULLETED_GOAL_RE.match(line):
            goal_line_idx = i
            break
    
    if goal_line_idx is None:
        return False
    
    # Update progress if specified
    if 'progress' in updates:
        progress = updates['progress']
        # Past the end of this goal, the next Progress line is another goal's.
        for i in range(goal_line_idx + 1, len(lines)):
            if line_ends_goal_body(lines[i]):
                return False
            if '**Progress:**' in lines[i]:
                lines[i] = progress_line(progress)
                break
        else:
            return False
    
    # Write back
    write_vault_text(goals_file, '\n'.join(lines))
    return True

def create_quarterly_goal_in_file(goal_data: Dict[str, Any]) -> Dict[str, Any]:
    """Create a new quarterly goal in 01-Quarter_Goals/Quarter_Goals.md"""
    if not capability_rooms.enabled("quarter_goals", profile_path=USER_PROFILE_FILE):
        return feature_status(
            "Quarter Goals room",
            "off",
            "The Quarter Goals room is off. Turn it on with /manage-capabilities when you want it.",
        )
    goals_file = QUARTER_GOALS_FILE
    requested_quarter = _normalize_quarter_label(str(goal_data.get('quarter') or ''))
    if requested_quarter:
        goal_data = {**goal_data, 'quarter': requested_quarter}
    quarter_info = (
        _quarter_info_from_label(goal_data.get('quarter') or '')
        or get_quarter_info()
    )
    if not goal_data.get('quarter'):
        goal_data = {**goal_data, 'quarter': quarter_info['quarter']}
    
    # Ensure file exists
    if not goals_file.exists():
        # Create new file with frontmatter for the requested quarter
        goals_file.parent.mkdir(parents=True, exist_ok=True)
        content = f"""---
quarter: {quarter_info['quarter']}
start_date: {quarter_info['start_date']}
end_date: {quarter_info['end_date']}
created: {_tz_now().strftime('%Y-%m-%d')}
---

# {quarter_info['quarter']} Goals

**{quarter_info['start_date']} - {quarter_info['end_date']}**

---

## 🎯 Quarter Objectives

"""
        write_vault_text(goals_file, content)
    
    # Drop the seeded example so the first real goal is goal 1, not goal 2.
    content = read_vault_text(goals_file)
    stripped = _strip_template_example_goals(content)
    if stripped != content:
        write_vault_text(goals_file, stripped)

    # Read existing goals to generate ID
    existing_goals = [
        goal for goal in parse_quarterly_goals(goals_file)
        if not _is_template_example_goal(goal)
    ]
    goal_id = generate_goal_id(goal_data['quarter'], existing_goals)
    
    # Build goal section
    goal_num = len(existing_goals) + 1
    milestones_md = '\n'.join([f"- [ ] {m['title']}" for m in goal_data.get('milestones', [])])
    pillar_label = _pillar_display_name(goal_data['pillar'])
    
    goal_section = f"""
### {goal_num}. {goal_data['title']} — **{pillar_label}** ^{goal_id}

**What success looks like:**
{goal_data.get('success_criteria', '[Define success criteria]')}

**Key milestones:**
{milestones_md if milestones_md else '- [ ] [Milestone 1]'}

**Progress:** 0% 🔴
"""
    
    # Add career metadata if provided
    career_metadata = []
    if goal_data.get('career_goal_id'):
        career_metadata.append(f"- **Career goal:** {goal_data['career_goal_id']}")
    if goal_data.get('skills_developed'):
        skills_list = ', '.join(goal_data['skills_developed'])
        career_metadata.append(f"- **Skills developing:** {skills_list}")
    if goal_data.get('impact_level'):
        impact_emoji = {"high": "🔥", "medium": "⭐", "low": "📋"}
        emoji = impact_emoji.get(goal_data['impact_level'], "")
        career_metadata.append(f"- **Impact level:** {goal_data['impact_level']} {emoji}")
    
    if career_metadata:
        goal_section += "\n" + '\n'.join(career_metadata) + "\n"
    
    goal_section += "\n---\n"
    
    # Insert before "## 📊 Pillar Alignment" or at end
    content = read_vault_text(goals_file)
    
    insert_marker = "## 📊 Pillar Alignment"
    if insert_marker in content:
        content = content.replace(insert_marker, goal_section + "\n" + insert_marker)
    else:
        content += goal_section
    
    write_vault_text(goals_file, content)
    
    return {
        'success': True,
        'goal_id': goal_id,
        'goal_num': goal_num,
        'title': goal_data['title']
    }

# ============================================================================
# WEEKLY PRIORITY MANAGEMENT
# ============================================================================

def extract_priority_id(text: str) -> Optional[str]:
    """Extract priority ID from text like ^week-2026-W05-p1"""
    match = re.search(r'\^(week-\d{4}-W\d{2}-p\d+)', text)
    return match.group(1) if match else None

def generate_priority_id(week_date: date, existing_priorities: List[Dict]) -> str:
    """Generate unique priority ID like week-2026-W05-p1"""
    # Get ISO week number
    year, week_num, _ = week_date.isocalendar()
    
    # Find highest existing priority number for this week
    max_num = 0
    prefix = f"week-{year}-W{week_num:02d}-p"
    for priority in existing_priorities:
        # A priority typed by hand has no ID until Dex gives it one.
        existing_id = priority.get('priority_id')
        if existing_id and existing_id.startswith(prefix):
            try:
                num = int(existing_id.split('-p')[-1])
                max_num = max(max_num, num)
            except (ValueError, IndexError):
                continue
    
    return f"{prefix}{max_num + 1}"


def _parse_week_of_header(content: str) -> Optional[date]:
    """Read **Week of:** YYYY-MM-DD from a weekly priorities file."""
    week_match = re.search(r'\*\*Week of:\*\*\s+(\d{4}-\d{2}-\d{2})', content)
    if not week_match:
        return None
    try:
        return datetime.strptime(week_match.group(1), '%Y-%m-%d').date()
    except ValueError:
        return None


def _iso_week_key(day: date) -> tuple[int, int]:
    year, week, _ = day.isocalendar()
    return year, week


def _priority_id_week_key(priority_id: Optional[str]) -> Optional[tuple[int, int]]:
    if not priority_id:
        return None
    match = re.match(r'week-(\d{4})-W(\d{2})-p', priority_id)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


TOP3_MARKER = "## 🎯 Top 3 This Week"


def _top3_section_span(content: str) -> Optional[tuple[int, int]]:
    """Character span between the Top 3 heading and the next section, if any."""
    marker_at = content.find(TOP3_MARKER)
    if marker_at < 0:
        return None
    start = marker_at + len(TOP3_MARKER)
    next_section = re.search(r'\n##\s', content[start:])
    return start, start + next_section.start() if next_section else len(content)


def _first_blank_top3_line(
    content: str, taken_numbers: set[int]
) -> Optional[tuple[int, int, int]]:
    """(number, start, end) of the first blank numbered line in Top 3, if any.

    A blank whose number is already in use is skipped, so a page where an
    earlier priority sits below the blanks never shows the same number twice.
    """
    span = _top3_section_span(content)
    if not span:
        return None
    for blank in re.finditer(r'^(\d+)\.[ \t]*$', content[span[0]:span[1]], re.MULTILINE):
        number = int(blank.group(1))
        if number not in taken_numbers:
            return number, span[0] + blank.start(), span[0] + blank.end()
    return None


# A Markdown divider line, together with the blank lines above it.
_DIVIDER_RE = re.compile(
    r'(?P<blank_lines>(?:^[ \t]*\n)*)'
    r'^ {0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$',
    re.MULTILINE,
)
_NUMBERED_LINE_RE = re.compile(r'^\d+\.', re.MULTILINE)


def _insert_above_top3_divider(content: str, priority_entry: str) -> Optional[str]:
    """Content with the entry between the Top 3 list and the divider under it.

    A Top 3 with no numbered line takes the entry above its first divider.
    None when Top 3 has no such divider.
    """
    span = _top3_section_span(content)
    if not span:
        return None
    first_item = _NUMBERED_LINE_RE.search(content, *span)
    divider = _DIVIDER_RE.search(
        content, first_item.end() if first_item else span[0], span[1]
    )
    if not divider:
        return None
    insert_at = divider.start()
    last_block = re.split(r'\n[ \t]*\n', content[span[0]:insert_at])[-1]
    gap = ''
    if not _NUMBERED_LINE_RE.search(last_block):
        # Markdown folds a numbered line into a plain paragraph right above it,
        # unless a blank line separates the two. Deleting the list leaves two
        # blank lines above the divider, and the first of them is that blank.
        blank_lines = divider.group('blank_lines').splitlines(keepends=True)
        if len(blank_lines) > 1:
            insert_at += len(blank_lines[0])
        else:
            gap = '\n'
    return f"{content[:insert_at]}{gap}{priority_entry}\n{content[insert_at:]}"


def _priorities_on_live_list(
    priorities: List[Dict[str, Any]], content: str, week_date: date
) -> List[Dict[str, Any]]:
    """Priorities a new one is numbered after: this week's IDs, plus unmarked ones.

    The parser reads any numbered line in the file as a priority, so an unmarked
    one counts only inside Top 3. Otherwise a numbered list in Notes would push
    the new priority's number up.
    """
    span = _top3_section_span(content)
    first_line, last_line = (
        (content.count('\n', 0, span[0]) + 1, content.count('\n', 0, span[1]) + 1)
        if span
        else (1, content.count('\n') + 1)
    )
    wanted = _iso_week_key(week_date)
    return [
        priority
        for priority in priorities
        if (
            _priority_id_week_key(priority['priority_id']) == wanted
            if priority['priority_id']
            else first_line <= priority['line_number'] <= last_line
        )
    ]


def _priorities_for_week(
    priorities: List[Dict[str, Any]], week_date: date
) -> List[Dict[str, Any]]:
    wanted = _iso_week_key(week_date)
    matched = []
    for priority in priorities:
        key = _priority_id_week_key(priority.get('priority_id'))
        if key == wanted:
            matched.append(priority)
    return matched


def _fresh_week_priorities_body(week_date: date) -> str:
    return (
        f"# Week Priorities\n\n"
        f"**Week of:** {week_date.isoformat()}\n\n"
        f"---\n\n"
        f"## 🎯 Top 3 This Week\n\n"
    )


def _week_priorities_archive_path(week_date: date) -> Path:
    """Weekly plan archive under Archives/Plans, with a numeric suffix if taken."""
    year, week = _iso_week_key(week_date)
    plans = Path(BASE_DIR) / ARCHIVES_DIR.name / "Plans"
    candidate = plans / f"{year}-W{week:02d}.md"
    if not candidate.exists():
        return candidate
    suffix = 2
    while True:
        alt = plans / f"{year}-W{week:02d}-{suffix}.md"
        if not alt.exists():
            return alt
        suffix += 1


def _infer_week_date_from_priorities(
    priorities: List[Dict[str, Any]],
) -> Optional[date]:
    for priority in priorities:
        key = _priority_id_week_key(priority.get('priority_id'))
        if key:
            return date.fromisocalendar(key[0], key[1], 1)
    return None


def prepare_week_priorities_file_for_week(
    week_date: date,
) -> tuple[List[Dict[str, Any]], Optional[str]]:
    """Make the live file this week's list. Archive last week when the header differs.

    Returns (priorities already on this week, vault-relative archive path or None).
    """
    priorities_file = get_week_priorities_file()
    if not priorities_file.exists():
        priorities_file.parent.mkdir(parents=True, exist_ok=True)
        write_vault_text(priorities_file, _fresh_week_priorities_body(week_date))
        return [], None

    content = read_vault_text(priorities_file)
    existing = parse_weekly_priorities(priorities_file)
    file_week = _parse_week_of_header(content)
    this_week = _priorities_for_week(existing, week_date)
    wanted = _iso_week_key(week_date)

    if file_week is not None:
        stale = _iso_week_key(file_week) != wanted
        archive_week = file_week
    else:
        other_weeks = [
            priority
            for priority in existing
            if (key := _priority_id_week_key(priority.get('priority_id')))
            and key != wanted
        ]
        stale = bool(other_weeks) and not this_week
        archive_week = _infer_week_date_from_priorities(other_weeks) or week_date

    if not stale:
        return _priorities_on_live_list(existing, content, week_date), None

    dest = _week_priorities_archive_path(archive_week)
    dest.parent.mkdir(parents=True, exist_ok=True)
    write_vault_text(dest, content)
    write_vault_text(priorities_file, _fresh_week_priorities_body(week_date))
    try:
        archived_to = str(dest.relative_to(Path(BASE_DIR)))
    except ValueError:
        archived_to = str(dest)
    return [], archived_to


_PRIORITY_COMPLETE_MARK_RE = re.compile(r'✅|\bCompleted:', re.IGNORECASE)
_PRIORITY_IN_PROGRESS_MARK_RE = re.compile(
    r'🔄|\bin[- ]progress\b|\[/\]',
    re.IGNORECASE,
)


def _priority_line_is_complete(line: str) -> bool:
    """True when a weekly-priority heading or metadata line is marked done."""
    return bool(_PRIORITY_COMPLETE_MARK_RE.search(line))


def _priority_line_is_in_progress(line: str) -> bool:
    """True when a weekly-priority heading or metadata line is marked started."""
    return bool(_PRIORITY_IN_PROGRESS_MARK_RE.search(line))


def mark_weekly_priority_complete(priority_id: str) -> bool:
    """Write a completion mark onto one weekly priority. Idempotent."""
    priorities_file = get_week_priorities_file()
    if not priorities_file.exists():
        return False

    lines = read_vault_text(priorities_file).split('\n')
    stamp = _tz_today().isoformat()
    changed = False
    for index, line in enumerate(lines):
        if extract_priority_id(line) != priority_id:
            continue
        if _priority_line_is_complete(line):
            return True
        anchor = f'^{priority_id}'
        if anchor in line:
            lines[index] = line.replace(anchor, f'✅ {stamp} {anchor}')
        else:
            lines[index] = f'{line.rstrip()} ✅ {stamp}'
        changed = True
        break

    if not changed:
        return False
    write_vault_text(priorities_file, '\n'.join(lines))
    return True


def complete_weekly_priority_in_file(priority_id: str) -> Dict[str, Any]:
    """Mark a weekly priority complete on disk and report where its goal stands."""
    priorities_file = get_week_priorities_file()
    if not priorities_file.exists():
        return {
            'success': False,
            'error': 'Week Priorities file not found',
        }

    priorities = parse_weekly_priorities(priorities_file)
    priority = next(
        (item for item in priorities if item.get('priority_id') == priority_id),
        None,
    )
    if not priority:
        return {
            'success': False,
            'error': f'Priority not found: {priority_id}',
        }

    if not mark_weekly_priority_complete(priority_id):
        return {
            'success': False,
            'error': f'Could not update priority: {priority_id}',
        }

    goal_progress = None
    goal_updated = False
    if priority.get('linked_goal_id'):
        goal_progress = calculate_goal_progress(priority['linked_goal_id'])
        # Milestones are ticked by hand, so the page's Progress line can be out
        # of date. Without milestones that line is the person's own number.
        if goal_progress['progress_method'] == 'milestones':
            page_before = read_vault_text(QUARTER_GOALS_FILE)
            update_goal_in_file(
                priority['linked_goal_id'], {'progress': goal_progress['progress']}
            )
            goal_updated = read_vault_text(QUARTER_GOALS_FILE) != page_before

    return {
        'success': True,
        'priority_id': priority_id,
        'title': priority['title'],
        'completed': True,
        'linked_goal_updated': goal_updated,
        'goal_progress': goal_progress,
    }


def _sync_weekly_priorities_for_task(task_id: str, completed: bool) -> None:
    """No-op: completing a task must not mark the week's priority done.

    Users complete a weekly priority themselves. Auto-closing it when its
    linked tasks finish was marking a whole priority done after a single
    related task, and a wrongly ticked task could close the wrong priority.
    """
    del task_id, completed


def _strip_priority_line_annotations(text: str) -> str:
    """Remove ids and status marks so a pillar-less heading still has a title."""
    cleaned = text
    cleaned = re.sub(r'\s+✅\s+\d{4}-\d{2}-\d{2}', '', cleaned)
    cleaned = re.sub(r'\bCompleted:\s*\S*', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'🔄', '', cleaned)
    cleaned = re.sub(r'\bin[- ]progress\b', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\[/\]', '', cleaned)
    cleaned = re.sub(r'\s*\^(week-\d{4}-W\d{2}-p\d+)', '', cleaned)
    cleaned = re.sub(r'\s*\^(' + GOAL_ID_PATTERN + r')', '', cleaned)
    cleaned = re.sub(r'\s*\[(' + GOAL_ID_PATTERN + r')\]', '', cleaned)
    cleaned = re.sub(r'\s+(' + GOAL_ID_PATTERN + r')(?![A-Za-z0-9_-])', '', cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip(' -')
    return cleaned


def _match_weekly_priority_heading(
    line: str,
) -> Optional[tuple[int, str, Optional[str]]]:
    """Return (number, title, pillar) for a weekly-priority heading, or None."""
    priority_id_tail = (
        r'(?:\s+✅\s+\d{4}-\d{2}-\d{2})?(?:\s+\^(week-\d{4}-W\d{2}-p\d+))?'
    )
    priority_match = re.match(
        r'(\d+)\.\s+(.+?)\s+—\s+\*\*(.+?)\*\*' + priority_id_tail,
        line,
    )
    if not priority_match:
        priority_match = re.match(
            r'(\d+)\.\s+\*\*(.+?)\*\*,\s+\*\*(.+?)\*\*' + priority_id_tail,
            line,
        )
    if priority_match:
        return (
            int(priority_match.group(1)),
            priority_match.group(2).strip(),
            priority_match.group(3).strip(),
        )

    fallback = re.match(r'^(\d+)\.\s+(.+)$', line)
    if not fallback:
        return None
    title = _strip_priority_line_annotations(fallback.group(2))
    if not title:
        return None
    return int(fallback.group(1)), title, None


def _priority_metadata_lines(lines: List[str], start: int) -> List[str]:
    """Return indented metadata bullets that belong to the heading at start."""
    metadata: List[str] = []
    for metadata_line in lines[start + 1:]:
        if not re.match(r'^\s+-\s+', metadata_line):
            break
        metadata.append(metadata_line)
    return metadata


def parse_weekly_priorities(filepath: Path) -> List[Dict[str, Any]]:
    """Parse weekly priorities from Week Priorities.md"""
    if not filepath.exists():
        return []
    
    content = read_vault_text(filepath)
    priorities = []
    
    lines = content.split('\n')
    for i, line in enumerate(lines):
        # Match priority lines like:
        # 1. Priority Title — **Pillar** ^week-2026-W05-p1
        # 1. Priority Title ^week-2026-W05-p1   (pillar omitted)
        # Or task-style: - [ ] **Priority Title** ^week-2026-W05-p1
        heading = _match_weekly_priority_heading(line)
        if not heading:
            continue
        priority_num, title, pillar = heading
        priority_id = extract_priority_id(line)
        metadata = _priority_metadata_lines(lines, i)

        # Heading tag (... [Q4-2026-goal-2]), caret, bare id, or a
        # Quarterly goal: sub-bullet in any of those forms.
        linked_goal_id = extract_linked_goal_id(line)
        if not linked_goal_id:
            for metadata_line in metadata:
                tagged = extract_linked_goal_id(metadata_line)
                if tagged:
                    linked_goal_id = tagged
                    break

        completed = _priority_line_is_complete(line) or any(
            _priority_line_is_complete(metadata_line) for metadata_line in metadata
        )
        in_progress = _priority_line_is_in_progress(line) or any(
            _priority_line_is_in_progress(metadata_line) for metadata_line in metadata
        )

        priorities.append({
            'priority_id': priority_id,
            'priority_num': priority_num,
            'title': title,
            'pillar': pillar,
            'linked_goal_id': linked_goal_id,
            'completed': completed,
            'in_progress': in_progress,
            'line_number': i + 1
        })
    
    return priorities

def _task_ids_named_in_priority_success_criteria(priority_id: str) -> set[str]:
    """Return exact task IDs named in one priority's success criteria."""
    priorities_file = get_week_priorities_file()
    if not priorities_file.exists():
        return set()

    lines = read_vault_text(priorities_file).split('\n')
    priority_index = next(
        (
            index
            for index, line in enumerate(lines)
            if extract_priority_id(line) == priority_id
        ),
        None,
    )
    if priority_index is None:
        return set()

    priority_indent = _indent_width(lines[priority_index])
    referenced_task_ids = set()
    task_id_pattern = r'(?<![A-Za-z0-9_-])(task-\d{8}-\d{3,})(?![A-Za-z0-9_-])'

    for line in lines[priority_index + 1:]:
        stripped = line.strip()
        if not stripped:
            continue
        if _indent_width(line) <= priority_indent:
            break

        success_criteria = re.match(
            r'^-\s*Success criteria\s*:\s*(.+)$',
            stripped,
            re.IGNORECASE,
        )
        if success_criteria:
            referenced_task_ids.update(
                re.findall(task_id_pattern, success_criteria.group(1))
            )

    return referenced_task_ids

def find_linked_tasks(priority_id: str) -> List[Dict[str, Any]]:
    """Find all tasks linked to a weekly priority"""
    tasks_file = get_tasks_file()
    if not tasks_file.exists():
        return []
    
    content = read_vault_text(tasks_file)
    lines = content.split('\n')
    
    referenced_task_ids = _task_ids_named_in_priority_success_criteria(priority_id)
    linked_tasks = []
    for i, line in enumerate(lines):
        if not (line.strip().startswith('- [ ]') or line.strip().startswith('- [x]')):
            continue

        task_id = extract_task_id(line)
        linked_text = '\n'.join([line, *_task_child_lines(lines, i)])
        priority_pattern = (
            rf'(?<![A-Za-z0-9_-]){re.escape(priority_id)}(?![A-Za-z0-9_-])'
        )
        if (
            not re.search(priority_pattern, linked_text)
            and task_id not in referenced_task_ids
        ):
            continue

        linked_tasks.append({
            'task_id': task_id,
            'title': _task_title_from_line(line).split('|', 1)[0].strip(),
            'completed': '- [x]' in line,
            'line_number': i + 1
        })
    
    return linked_tasks

# ============================================================================
# GOAL INFERENCE FOR WEEKLY PRIORITIES
# ============================================================================

# Stop words to exclude from keyword matching
_STOP_WORDS = frozenset({
    'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
    'of', 'with', 'by', 'from', 'is', 'are', 'was', 'were', 'be', 'been',
    'has', 'have', 'had', 'do', 'does', 'did', 'will', 'would', 'could',
    'should', 'may', 'might', 'shall', 'can', 'this', 'that', 'these',
    'those', 'i', 'we', 'you', 'he', 'she', 'it', 'they', 'my', 'our',
    'your', 'his', 'her', 'its', 'their', 'up', 'out', 'if', 'about',
    'into', 'through', 'during', 'before', 'after', 'all', 'each', 'every',
    'both', 'few', 'more', 'most', 'other', 'some', 'such', 'no', 'not',
    'only', 'same', 'so', 'than', 'too', 'very', 'just', 'because',
    'as', 'until', 'while', 'get', 'make', 'run', 'set', 'new', 'first',
    'work', 'start', 'complete', 'finish', 'build', 'create', 'deliver',
})

def _tokenize(text: str) -> set:
    """Lowercase, strip punctuation, remove stop words."""
    words = re.findall(r'[a-z0-9]+', text.lower())
    return {w for w in words if w not in _STOP_WORDS and len(w) > 1}


def infer_goal_link(priority_title: str, priority_pillar: str,
                    goals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Score each quarterly goal against a proposed weekly priority.

    Returns a ranked list of candidates:
      [{ goal_id, goal_title, score, confidence, reason }, ...]

    Scoring (0-100):
      - Pillar exact match:  +30
      - Title keyword overlap (Jaccard-ish):  up to +40
      - Milestone keyword overlap:  up to +20
      - Success-criteria keyword overlap:  up to +10
    
    Confidence bands:
      score >= 60  → 'strong'   (auto-link)
      score 30-59  → 'weak'     (ask user)
      score < 30   → 'none'     (tag operational)
    """
    priority_tokens = _tokenize(priority_title)
    if not priority_tokens:
        return []

    candidates = []
    for goal in goals:
        score = 0
        reasons = []
        goal_id = goal.get('goal_id', '')
        goal_title = goal.get('title', '')
        goal_pillar = goal.get('pillar', '')

        # Provisional goals were recovered from freeform text and their IDs
        # exist nowhere on disk; never auto-link against them. They surface as
        # confidence-none candidates so callers can offer structuring instead.
        if goal.get('provisional'):
            candidates.append({
                'goal_id': goal_id,
                'goal_title': goal_title,
                'goal_pillar': goal_pillar,
                'score': 0,
                'confidence': 'none',
                'provisional': True,
                'reasons': ['provisional_goal_needs_structuring'],
            })
            continue

        # A goal with no ID cannot be linked to: create_task rejects any goal
        # absent from the available IDs, and a None ID names nothing anywhere.
        # Surfacing it as a match would only promise a link that cannot exist.
        if not goal_id:
            candidates.append({
                'goal_id': None,
                'goal_title': goal_title,
                'goal_pillar': goal_pillar,
                'score': 0,
                'confidence': 'none',
                'reasons': ['goal_has_no_id'],
            })
            continue

        # --- Pillar match ---
        # Normalize pillar names: the goal stores display name like "deal_support",
        # the priority pillar may be the key or the display name
        pillar_a = priority_pillar.lower().replace(' ', '_')
        pillar_b = goal_pillar.lower().replace(' ', '_')
        if pillar_a == pillar_b:
            score += 30
            reasons.append('pillar_match')

        # --- Title keyword overlap ---
        goal_title_tokens = _tokenize(goal_title)
        if goal_title_tokens and priority_tokens:
            overlap = priority_tokens & goal_title_tokens
            union = priority_tokens | goal_title_tokens
            jaccard = len(overlap) / len(union) if union else 0
            title_score = int(jaccard * 40)
            if overlap:
                score += max(title_score, 15)  # Floor of 15 if any keyword match
                reasons.append(f'title_keywords({",".join(sorted(overlap))})')

        # --- Milestone keyword overlap ---
        milestone_tokens = set()
        for m in goal.get('milestones', []):
            milestone_tokens |= _tokenize(m.get('title', ''))
        if milestone_tokens and priority_tokens:
            overlap = priority_tokens & milestone_tokens
            if overlap:
                milestone_score = min(int((len(overlap) / len(priority_tokens)) * 20), 20)
                score += max(milestone_score, 8)  # Floor of 8 if any match
                reasons.append(f'milestone_keywords({",".join(sorted(overlap))})')

        # --- Success criteria overlap ---
        criteria_tokens = _tokenize(goal.get('success_criteria', ''))
        if criteria_tokens and priority_tokens:
            overlap = priority_tokens & criteria_tokens
            if overlap:
                criteria_score = min(int((len(overlap) / len(priority_tokens)) * 10), 10)
                score += criteria_score
                reasons.append(f'criteria_keywords({",".join(sorted(overlap))})')

        # Determine confidence
        if score >= 60:
            confidence = 'strong'
        elif score >= 30:
            confidence = 'weak'
        else:
            confidence = 'none'

        candidates.append({
            'goal_id': goal_id,
            'goal_title': goal_title,
            'goal_pillar': goal_pillar,
            'score': score,
            'confidence': confidence,
            'reasons': reasons
        })

    # Sort by score descending
    candidates.sort(key=lambda c: c['score'], reverse=True)
    return candidates


# ============================================================================
# TASK PARSING AND MANAGEMENT
# ============================================================================

def parse_tasks_file(filepath: Path, content: Optional[str] = None) -> List[Dict[str, Any]]:
    """Parse tasks from a markdown file.

    Pass ``content`` when the caller also reads the lines, so line numbers and
    text come from the same snapshot.
    """
    tasks = []
    if not filepath.exists():
        return tasks
    
    if content is None:
        content = read_vault_text(filepath)
    lines = content.split('\n')
    
    current_section = None
    current_section_priority = None
    task_counter = 0
    in_code_fence = False
    skip_legend_section = False
    legend_headings = frozenset({
        'task format', 'legend', 'examples', 'example', 'task examples',
    })
    
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith('```'):
            in_code_fence = not in_code_fence
            continue
        if in_code_fence:
            continue

        # Track section headers
        if line.startswith('# ') or line.startswith('## '):
            current_section = line.lstrip('#').strip()
            current_section_priority = priority_from_section(current_section)
            skip_legend_section = current_section.casefold() in legend_headings
            continue

        if skip_legend_section or 'task-YYYYMMDD' in line:
            continue
        
        # Parse task lines
        checkbox_match = re.match(r'^-\s*\[([ bBsSxX/])\]', line.strip())
        if checkbox_match:
            task_counter += 1
            checkbox_status = checkbox_match.group(1).lower()
            completed = checkbox_status == 'x'
            
            # Extract task ID if present
            task_id = extract_task_id(line)
            
            # Extract task title (remove checkbox, completion mark, and task ID)
            title = _task_title_from_line(line)
            clean_title, source_paths = split_task_title_and_source_paths(title)
            clean_title = re.sub(r'\s*\^task-\d{8}-\d{3,}\s*', '', clean_title)
            if not clean_title.strip():
                continue
            
            # Determine status
            if completed:
                status = 'd'
            elif checkbox_status == 'b':
                status = 'b'
            elif checkbox_status in ('s', '/'):
                status = 's'
            else:
                status = 'n'
            
            metadata = _parse_task_metadata(_task_child_lines(lines, i), clean_title)

            tasks.append({
                'id': task_id or f'temp-{task_counter}',
                'task_id': task_id,  # The actual ^task-YYYYMMDD-XXX ID
                'title': clean_title,
                'raw_title': title,
                'source_paths': source_paths,
                'section': current_section,
                'completed': completed,
                'status': status,
                'line_number': i + 1,
                'source_file': str(filepath),
                'pillar': metadata['pillar'],
                'priority': (
                    metadata['priority']
                    or current_section_priority
                    or guess_priority(clean_title)
                ),
                'weekly_priority_id': metadata['weekly_priority_id'],
                'due': metadata['due'],
                'source': metadata['source'],
                'project': metadata['project'],
                'goal': metadata['goal'],
                'goal_tentative': metadata['goal_tentative'],
                'next_up': metadata['next_up'],
            })

    return tasks

def get_all_tasks() -> List[Dict[str, Any]]:
    """Get all tasks from 03-Tasks/Tasks.md and Week Priorities"""
    all_tasks = []
    
    # 03-Tasks/Tasks.md
    if get_tasks_file().exists():
        tasks = parse_tasks_file(get_tasks_file())
        for t in tasks:
            metadata_source = t.pop('source', None)
            if metadata_source:
                t['metadata_source'] = metadata_source
            t['source'] = 'tasks'
        all_tasks.extend(tasks)
    
    # Week Priorities
    if get_week_priorities_file().exists():
        tasks = parse_tasks_file(get_week_priorities_file())
        for t in tasks:
            metadata_source = t.pop('source', None)
            if metadata_source:
                t['metadata_source'] = metadata_source
            t['source'] = 'week_priorities'
        all_tasks.extend(tasks)
    
    return all_tasks

def find_similar_tasks(item: str, existing_tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Find tasks similar to the given item.
    
    Compares wording only. qmd is left out on purpose: it scores a block of the
    task list, not one task, and quotes the lines that share words with the new
    item. Measured on made-up tasks, it caught no reworded duplicate, flagged
    more different tasks, and added seconds to every save.
    """
    similar = []
    
    item_keywords = extract_keywords(item)
    
    for task in existing_tasks:
        if task.get('completed') or task.get('status') == 'd':
            continue
        
        title = task.get('title', '')
        title_similarity = calculate_similarity(item, title)
        
        task_keywords = extract_keywords(title)
        if item_keywords and task_keywords:
            keyword_overlap = len(item_keywords & task_keywords) / len(item_keywords | task_keywords)
        else:
            keyword_overlap = 0
        
        similarity_score = (title_similarity * 0.6) + (keyword_overlap * 0.25)
        
        if similarity_score >= DEDUP_CONFIG['similarity_threshold']:
            similar.append({
                'title': title,
                'section': task.get('section', ''),
                'source': task.get('source', ''),
                'similarity_score': round(similarity_score, 2)
            })
    
    similar.sort(key=lambda x: x['similarity_score'], reverse=True)
    return similar[:3]

# ============================================================================
# MIGRATION HELPERS
# ============================================================================

def migrate_quarterly_goals() -> Dict[str, Any]:
    """Add IDs to existing quarterly goals that don't have them"""
    goals_file = QUARTER_GOALS_FILE
    
    if not goals_file.exists():
        return {
            'success': False,
            'message': 'No 01-Quarter_Goals/Quarter_Goals.md file found'
        }
    
    content = read_vault_text(goals_file)
    lines = content.split('\n')
    
    # Parse existing goals
    existing_goals = parse_quarterly_goals(goals_file)
    goals_updated = 0
    headings_needing_manual_fix = []
    misplaced_ids = 0
    foreign_anchors = 0

    # Decide on the whole heading line, not just its last token. A heading may
    # already carry a valid goal ID somewhere other than straight after the
    # pillar, and a user's own anchor may sit anywhere on the line. Neither may
    # be rewritten here: adding a second ID would orphan every existing link,
    # and overwriting a user's anchor destroys something that may be
    # load-bearing elsewhere in their vault.
    heading_re = re.compile(r'(###\s+\d+\.\s+(.+?)\s+—\s+\*\*.*?\*\*)(.*)$')
    canonical_re = re.compile(r'\^' + GOAL_ID_PATTERN)
    any_anchor_re = re.compile(r'\^\S+')

    for i, line in enumerate(lines):
        heading = heading_re.match(line)
        if not heading:
            continue

        goal_header, title, trailing = heading.group(1), heading.group(2).strip(), heading.group(3)

        if canonical_re.search(line):
            # Already has a goal ID. If the parser cannot read it where it
            # sits, name it rather than adding a second.
            readable = HEADING_GOAL_RE.match(line)
            if not (readable and readable.group(4)):
                misplaced_ids += 1
                headings_needing_manual_fix.append({
                    'line_number': i + 1,
                    'title': title,
                    'existing_anchor': canonical_re.search(line).group(0),
                    'reason': (
                        'This heading has a goal ID, but not straight after the '
                        'bolded pillar, where Dex reads it. Only a status word, '
                        'such as "· Moving", may sit between them. Move it '
                        'there. Dex will not add a second ID, because that '
                        'would orphan everything already linked to this one.'
                    ),
                })
            continue

        foreign = any_anchor_re.search(trailing)
        if foreign:
            foreign_anchors += 1
            headings_needing_manual_fix.append({
                'line_number': i + 1,
                'title': title,
                'existing_anchor': foreign.group(0),
                'reason': (
                    'This heading carries an anchor that is not a quarterly goal '
                    'ID, so Dex cannot read it as one and will not overwrite your '
                    'anchor. Replace it with ^Qn-YYYY-goal-N, or move your anchor '
                    'elsewhere on the page.'
                ),
            })
            continue

        # No ID at all: add one straight after the pillar, where the parser
        # looks, and carry anything the user wrote after it through untouched.
        quarter_match = re.search(r'quarter:\s+(.+)', content[:content.find(line)])
        quarter = quarter_match.group(1) if quarter_match else get_quarter_info()['quarter']

        goal_id = generate_goal_id(quarter, existing_goals)
        lines[i] = f"{goal_header} ^{goal_id}{trailing}"

        # Add this goal to existing_goals so next ID is incremented
        existing_goals.append({'goal_id': goal_id})
        goals_updated += 1
    
    if goals_updated > 0:
        write_vault_text(goals_file, '\n'.join(lines))
    
    result = {
        'success': True,
        'goals_updated': goals_updated,
        'message': f"Added IDs to {goals_updated} quarterly goals"
    }
    if headings_needing_manual_fix:
        result['headings_needing_manual_fix'] = headings_needing_manual_fix
        causes = []
        if misplaced_ids:
            causes.append(f"{misplaced_ids} with a goal ID in the wrong place")
        if foreign_anchors:
            causes.append(f"{foreign_anchors} with an anchor that is not a goal ID")
        result['message'] += (
            f"; left {len(headings_needing_manual_fix)} heading(s) untouched: "
            + ", ".join(causes)
        )
    return result

def migrate_weekly_priorities() -> Dict[str, Any]:
    """Add IDs to existing weekly priorities that don't have them"""
    priorities_file = get_week_priorities_file()
    
    if not priorities_file.exists():
        return {
            'success': False,
            'message': 'No Week Priorities file found'
        }
    
    content = read_vault_text(priorities_file)
    lines = content.split('\n')
    
    # Determine week date
    week_match = re.search(r'\*\*Week of:\*\*\s+(\d{4}-\d{2}-\d{2})', content)
    if week_match:
        week_date = datetime.strptime(week_match.group(1), '%Y-%m-%d').date()
    else:
        today = _tz_today()
        week_date = today - timedelta(days=today.weekday())
    
    # Parse existing priorities
    existing_priorities = parse_weekly_priorities(priorities_file)
    priorities_updated = 0
    
    # Find priorities without IDs and add them
    for i, line in enumerate(lines):
        # Match priority lines without IDs (numbered 1-3)
        priority_match = re.match(r'(\d+\.\s+.+?\s+—\s+\*\*.*?\*\*)', line)
        if priority_match and not extract_priority_id(line):
            # This priority doesn't have an ID, add one
            priority_header = priority_match.group(1)
            
            priority_id = generate_priority_id(week_date, existing_priorities)
            # A goal link or completion mark can follow the pillar on the same line.
            lines[i] = f"{priority_header} ^{priority_id}{line[priority_match.end():]}"
            
            # Add to existing so next ID is incremented
            existing_priorities.append({'priority_id': priority_id})
            priorities_updated += 1
    
    if priorities_updated > 0:
        write_vault_text(priorities_file, '\n'.join(lines))
    
    return {
        'success': True,
        'priorities_updated': priorities_updated,
        'message': f"Added IDs to {priorities_updated} weekly priorities"
    }

# ============================================================================
# TASK EFFORT CLASSIFICATION
# ============================================================================

# Keywords for classifying task effort
EFFORT_KEYWORDS = {
    'deep_work': {
        'keywords': ['write', 'draft', 'design', 'strategy', 'plan', 'create', 'build', 
                     'develop', 'analyze', 'architect', 'spec', 'proposal', 'document',
                     'framework', 'vision', 'roadmap', 'presentation', 'deck'],
        'duration_range': (120, 240),  # 2-4 hours
        'description': 'Requires sustained focus and creative thinking'
    },
    'medium': {
        'keywords': ['review', 'prepare', 'research', 'organize', 'update', 'refine',
                     'edit', 'revise', 'compile', 'summarize', 'meet', 'discuss',
                     'prep', 'feedback', 'assess'],
        'duration_range': (45, 120),  # 45 min - 2 hours
        'description': 'Focused work but more structured'
    },
    'quick': {
        'keywords': ['email', 'send', 'reply', 'schedule', 'check', 'confirm', 
                     'follow up', 'ping', 'slack', 'message', 'book', 'approve',
                     'forward', 'share', 'quick', 'brief'],
        'duration_range': (10, 30),  # 10-30 min
        'description': 'Short tasks that can fit in gaps'
    }
}

def classify_task_effort(title: str, context: str = '') -> Dict[str, Any]:
    """Classify a task's effort level based on keywords and patterns"""
    text = f"{title} {context}".lower()
    
    scores = {'deep_work': 0, 'medium': 0, 'quick': 0}
    
    for effort_type, config in EFFORT_KEYWORDS.items():
        for keyword in config['keywords']:
            if keyword in text:
                scores[effort_type] += 1
    
    # Default to medium if no strong signals
    if max(scores.values()) == 0:
        effort_type = 'medium'
    else:
        effort_type = max(scores, key=scores.get)
    
    config = EFFORT_KEYWORDS[effort_type]
    
    return {
        'effort_type': effort_type,
        'estimated_duration_min': config['duration_range'],
        'description': config['description'],
        'confidence': 'high' if max(scores.values()) >= 2 else 'medium' if max(scores.values()) == 1 else 'low'
    }

def classify_all_tasks_effort(tasks: List[Dict]) -> List[Dict]:
    """Add effort classification to a list of tasks"""
    for task in tasks:
        effort = classify_task_effort(task.get('title', ''), task.get('context', ''))
        task['effort'] = effort
    return tasks


# ============================================================================
# WEEK PROGRESS TRACKING
# ============================================================================

def _completion_date_from_line(line: str) -> Optional[date]:
    """Return the calendar date from a ✅ stamp, or None when none was written."""
    match = re.search(r'✅\s*(\d{4}-\d{2}-\d{2})', line)
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(1))
    except ValueError:
        return None


def _count_tasks_completed_in_week(week_start: date, week_end: date) -> int:
    """Count canonical backlog tasks whose written completion date is this week.

    Completed rows without a stamp are not invented as this week's work.
    Legend examples inside fenced blocks are ignored by the same fence skip
    used when reading the task list.
    """
    path = get_tasks_file()
    if not path.exists():
        return 0

    count = 0
    in_code_fence = False
    for line in read_vault_text(path).split('\n'):
        stripped = line.strip()
        if stripped.startswith('```'):
            in_code_fence = not in_code_fence
            continue
        if in_code_fence:
            continue
        if not re.match(r'^-\s*\[[xX]\]', stripped):
            continue
        completed_on = _completion_date_from_line(line)
        if completed_on and week_start <= completed_on <= week_end:
            count += 1
    return count


def get_week_progress_data() -> Dict[str, Any]:
    """Get comprehensive progress data for the current week"""
    today = _tz_today()
    week_start = today - timedelta(days=today.weekday())  # Monday
    week_end = week_start + timedelta(days=6)  # Sunday
    day_of_week = today.strftime('%A')
    days_remaining = (week_end - today).days
    days_elapsed = today.weekday()  # 0=Monday
    
    # Get weekly priorities
    priorities_file = get_week_priorities_file()
    priorities = parse_weekly_priorities(priorities_file) if priorities_file.exists() else []
    
    # Enrich priorities with task data
    priorities_detail = []
    for priority in priorities:
        priority_data = {
            'priority_id': priority.get('priority_id'),
            'title': priority.get('title'),
            'pillar': priority.get('pillar'),
            'linked_goal_id': priority.get('linked_goal_id'),
            'status': 'not_started',
            'tasks_done': 0,
            'tasks_total': 0,
            'warning': None
        }
        
        # Find linked tasks
        if priority.get('priority_id'):
            linked_tasks = find_linked_tasks(priority['priority_id'])
            priority_data['tasks_total'] = len(linked_tasks)
            priority_data['tasks_done'] = sum(1 for t in linked_tasks if t.get('completed'))
            
            if priority_data['tasks_total'] > 0:
                if priority_data['tasks_done'] == priority_data['tasks_total']:
                    priority_data['status'] = 'complete'
                elif priority_data['tasks_done'] > 0:
                    priority_data['status'] = 'in_progress'

        # A written in-progress mark counts even when no tasks are linked.
        if priority.get('in_progress') and priority_data['status'] == 'not_started':
            priority_data['status'] = 'in_progress'

        # A written completion mark wins even when no tasks are linked,
        # so complete_weekly_priority cannot leave the week looking stuck.
        if priority.get('completed'):
            priority_data['status'] = 'complete'
        
        # Add warnings for priorities with no activity
        if priority_data['status'] == 'not_started' and days_elapsed >= 2:
            priority_data['warning'] = f"No activity yet - {days_remaining} days left this week"
        
        priorities_detail.append(priority_data)
    
    # Calculate completion stats
    completed_priorities = sum(1 for p in priorities_detail if p['status'] == 'complete')
    in_progress_priorities = sum(1 for p in priorities_detail if p['status'] == 'in_progress')
    not_started_priorities = sum(1 for p in priorities_detail if p['status'] == 'not_started')
    
    tasks_completed_this_week = _count_tasks_completed_in_week(week_start, week_end)
    
    return {
        'date': today.isoformat(),
        'day_of_week': day_of_week,
        'week_start': week_start.isoformat(),
        'week_end': week_end.isoformat(),
        'days_elapsed': days_elapsed,
        'days_remaining': days_remaining,
        'priorities': priorities_detail,
        'summary': {
            'total': len(priorities_detail),
            'complete': completed_priorities,
            'in_progress': in_progress_priorities,
            'not_started': not_started_priorities
        },
        'tasks_completed_this_week': tasks_completed_this_week,
        'warnings': [p['warning'] for p in priorities_detail if p.get('warning')]
    }


# ============================================================================
# MEETING INTELLIGENCE
# ============================================================================

def find_project_for_meeting(attendees: List[str], meeting_title: str) -> Optional[Dict[str, Any]]:
    """Find a related project based on meeting attendees or title"""
    projects_dir = BASE_DIR / '04-Projects'
    if not projects_dir.exists():
        return None
    
    # Normalize attendees and title for matching
    search_terms = [a.lower().replace(' ', '_') for a in attendees]
    search_terms.append(meeting_title.lower())
    
    best_match = None
    best_score = 0
    
    for project_file in projects_dir.glob('**/*.md'):
        if project_file.name.startswith('.'):
            continue
            
        try:
            content = read_vault_text(project_file)
            content_lower = content.lower()
            
            score = 0
            for term in search_terms:
                if term in content_lower or term in project_file.stem.lower():
                    score += 1
            
            if score > best_score:
                best_score = score
                
                # Extract project status
                status = 'Unknown'
                if 'status:' in content_lower:
                    status_match = re.search(r'status:\s*(.+?)(?:\n|$)', content_lower)
                    if status_match:
                        status = status_match.group(1).strip()
                
                best_match = {
                    'path': str(project_file.relative_to(BASE_DIR)),
                    'name': project_file.stem.replace('_', ' '),
                    'status': status,
                    'match_score': score
                }
        except Exception:
            continue
    
    return best_match if best_score > 0 else None

def _folded_company_text(value: str) -> str:
    """Return a stable comparison key for a company or attendee name."""
    return unicodedata.normalize(
        'NFC',
        re.sub(r'[\s_]+', ' ', value).strip(),
    ).casefold()


def _attendee_email_domain(attendee: str) -> Optional[str]:
    """Return the host from an attendee email, if one is present."""
    if '@' not in attendee:
        return None
    host = attendee.rsplit('@', 1)[1].strip().strip('>')
    if not host:
        return None
    token = host.split(None, 1)[0].rstrip('.,;')
    return token or None


def _company_match_record(
    company_file: Path,
    name: str,
    domains: List[str],
) -> Dict[str, Any]:
    return {
        'path': str(company_file.relative_to(BASE_DIR)),
        'name': name,
        'domains': domains,
    }


def find_company_for_attendees(attendees: List[str], domains: List[str] = None) -> Optional[Dict[str, Any]]:
    """Find a company page from attendee email domains or structured names.

    Pins only from structured company fields: frontmatter or legacy table/inline
    domains, plus the page name. A mention in notes is not a match.
    """
    if not COMPANIES_DIR.exists():
        return None

    lookup_domains: List[str] = []
    lookup_names: List[str] = []
    for attendee in attendees or []:
        email_domain = _attendee_email_domain(attendee)
        if email_domain:
            if is_freemail(email_domain):
                continue
            lookup_domains.append(email_domain)
            derived = company_name_from_domain(email_domain)
            if derived:
                lookup_names.append(derived)
        else:
            stripped = attendee.strip()
            if stripped:
                lookup_names.append(stripped)

    if domains:
        lookup_domains.extend(
            domain for domain in domains
            if domain and not is_freemail(domain)
        )

    target_domains = {
        registrable_domain(domain)
        for domain in lookup_domains
        if registrable_domain(domain)
    }
    target_names = {
        _folded_company_text(name)
        for name in lookup_names
        if _folded_company_text(name)
    }
    if not target_domains and not target_names:
        return None

    name_match = None
    for company_file in COMPANIES_DIR.glob('*.md'):
        try:
            company_name, company_domains = _structured_company_fields(company_file)
            structured_domains = {
                registrable_domain(domain)
                for domain in company_domains
                if registrable_domain(domain)
            }
            if target_domains & structured_domains:
                return _company_match_record(
                    company_file,
                    company_name,
                    company_domains,
                )
            if (
                name_match is None
                and _folded_company_text(company_name) in target_names
            ):
                name_match = _company_match_record(
                    company_file,
                    company_name,
                    company_domains,
                )
        except Exception:
            continue

    return name_match


_ATTENDEE_EMAIL_RE = re.compile(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}')


def _normalized_person_label(value: str) -> str:
    without_angle_email = re.sub(r'<[^>]+>', ' ', value or '')
    return re.sub(r'[\s_]+', ' ', without_angle_email).strip().casefold()


def _attendee_identity_keys(value: str) -> set[str]:
    keys: set[str] = set()
    label = _normalized_person_label(value)
    if label:
        keys.add(label)
    for email in _ATTENDEE_EMAIL_RE.findall(value or ''):
        keys.add(email.casefold())
    return keys


def attendees_refer_to_same_person(left: str, right: str) -> bool:
    """Exact identity only: same normalized name or same email.

    A two-way substring used to treat Chris as Chris Kimball. No match is
    better than the wrong person.
    """
    left_keys = _attendee_identity_keys(left)
    right_keys = _attendee_identity_keys(right)
    return bool(left_keys and right_keys and left_keys & right_keys)


def get_meeting_context_data(meeting_title: str = None, attendees: List[str] = None) -> Dict[str, Any]:
    """Get comprehensive context for a meeting based on attendees and title"""
    result = {
        'meeting_title': meeting_title,
        'attendees': attendees or [],
        'related_project': None,
        'related_company': None,
        'attendee_details': [],
        'outstanding_tasks': [],
        'recent_meetings': [],
        'prep_suggestions': []
    }

    if not attendees:
        return result

    # --- Cache-first: pull recent meetings from meeting cache ---
    cache = load_meeting_cache()
    if cache:
        for attendee in attendees:
            for m in cache.get('meetings', []):
                cached_attendees = m.get('attendees') or []
                if any(
                    attendees_refer_to_same_person(attendee, cached)
                    for cached in cached_attendees
                ):
                    result['recent_meetings'].append({
                        'date': m.get('date'),
                        'title': m.get('title'),
                        'source_file': m.get('source_file'),
                        'decisions': m.get('decisions', []),
                        'action_items': m.get('action_items', []),
                        'key_points': m.get('key_points', []),
                        'sentiment': m.get('sentiment'),
                    })
        # Deduplicate by source_file
        seen = set()
        deduped = []
        for m in result['recent_meetings']:
            sf = m.get('source_file', '')
            if sf not in seen:
                seen.add(sf)
                deduped.append(m)
        result['recent_meetings'] = deduped[:10]

    # Find related project
    if meeting_title or attendees:
        result['related_project'] = find_project_for_meeting(attendees, meeting_title or '')
    
    # Find related company
    result['related_company'] = find_company_for_attendees(attendees)
    
    # Get attendee details from People directory
    attendee_pages: Dict[str, List[Path]] = {}
    for attendee in attendees:
        attendee_keys = _attendee_identity_keys(attendee)

        # Check both Internal and External directories
        for subdir in ['External', 'Internal']:
            people_subdir = get_people_dir() / subdir
            if not people_subdir.exists():
                continue

            for person_file in people_subdir.glob('*.md'):
                if attendee_keys & _attendee_identity_keys(person_file.stem):
                    person_data = parse_person_page(person_file)
                    result['attendee_details'].append(person_data)
                    attendee_pages.setdefault(attendee, []).append(person_file)
                    break

    # Find outstanding tasks related to attendees
    seen_outstanding_tasks = set()

    def add_outstanding_task(title: str, attendee: str) -> None:
        clean_title = title.strip()
        placeholder = clean_title.casefold()
        if (
            not clean_title
            or placeholder in {
                '{{action item}}',
                '[action item]',
                '(none yet)',
                'none yet',
            }
            or ('{{' in clean_title and '}}' in clean_title)
        ):
            return
        task_key = (attendee.casefold(), clean_title.casefold())
        if task_key in seen_outstanding_tasks:
            return
        seen_outstanding_tasks.add(task_key)
        result['outstanding_tasks'].append({
            'title': clean_title,
            'related_to': attendee,
        })

    tasks_file = get_tasks_file()
    if tasks_file.exists():
        content = read_vault_text(tasks_file)
        for attendee in attendees:
            attendee_key = re.sub(r'[\s_]+', ' ', attendee).strip().casefold()
            for line in content.split('\n'):
                line_key = re.sub(r'[\s_]+', ' ', line).casefold()
                attendee_pattern = rf'(?<!\w){re.escape(attendee_key)}(?!\w)'
                if (
                    re.match(r'^\s*-\s*\[ \]\s+', line)
                    and re.search(attendee_pattern, line_key)
                ):
                    add_outstanding_task(_task_title_from_line(line), attendee)

    # Person pages also hold legitimate open items that may not yet be in the
    # canonical backlog. Meeting prep must not drop that attendee context.
    for attendee, person_files in attendee_pages.items():
        for person_file in person_files:
            try:
                person_content = read_vault_text(person_file)
            except OSError:
                continue
            for line in person_content.splitlines():
                if re.match(r'^\s*-\s*\[ \]\s+', line):
                    add_outstanding_task(_task_title_from_line(line), attendee)
    
    # --- QMD: Surface thematically related past discussions ---
    result['semantic_context'] = []
    search_ready = bool(meeting_title) and HAS_QMD and is_qmd_available()
    if search_ready and missing_qmd_models():
        result['semantic_search_notice'] = QMD_SETUP_UNFINISHED
    elif search_ready:
        try:
            # qmd searches every collection, so ask for more than the 5 shown:
            # people, company and reference pages can fill the top places.
            sem_results = vault_search(
                query=meeting_title,
                limit=20,
                min_score=0.35,
                fallback_glob=list(_MEETING_NOTE_GLOBS)
            )
            vault_root = Path(BASE_DIR).resolve()
            # Keyword fallback results are dropped here: they match any single
            # word of the title, so most are unrelated to the meeting.
            for note, r in locate_qmd_results(sem_results):
                try:
                    relative = note.resolve().relative_to(vault_root)
                except ValueError:
                    continue
                if not any(relative.is_relative_to(d) for d in _RELATED_DISCUSSION_DIRS):
                    continue
                result['semantic_context'].append({
                    'filepath': relative.as_posix(),
                    'snippet': r['snippet'][:200],
                    'relevance_score': round(r['score'], 2)
                })
                if len(result['semantic_context']) == 5:
                    break
        except Exception as e:
            logger.warning(f"Related discussions unavailable for meeting prep: {e}")
    
    # Generate prep suggestions
    if result['outstanding_tasks']:
        result['prep_suggestions'].append(f"Review {len(result['outstanding_tasks'])} outstanding tasks with attendees")
    
    if result['related_project']:
        result['prep_suggestions'].append(f"Check status of project: {result['related_project']['name']}")
    
    if result['related_company']:
        result['prep_suggestions'].append(f"Review company page: {result['related_company']['name']}")
    
    if result['semantic_context']:
        result['prep_suggestions'].append(f"Review {len(result['semantic_context'])} related past discussions (semantic match)")

    if result['recent_meetings']:
        result['prep_suggestions'].append(f"Review {len(result['recent_meetings'])} recent cached meetings with these attendees")

    return result


# ============================================================================
# COMMITMENT TRACKING
# ============================================================================

COMMITMENT_PATTERNS = [
    r"i['']ll\s+(?:get back to|send|share|follow up|email|schedule|prepare|review|draft)\s+([^\n.!?]+)",
    r"will\s+(?:send|share|follow up|provide|deliver|complete)\s+([^\n.!?]+)",
    r"owe\s+(?:you|them|him|her)\s+([^\n.!?]+)",
    r"need to\s+(?:send|share|get back|follow up)\s+([^\n.!?]+)",
    r"action\s*item[s]?:\s*([^\n]+)",
    r"follow.?up:\s*([^\n]+)",
]

_HEADING_RE = re.compile(r'^(#{1,6})\s+(.+?)\s*$')
_ACTION_ITEMS_TITLE_RE = re.compile(r'^action\s+items$', re.IGNORECASE)
_FOR_ME_TITLE_RE = re.compile(r'^for\s+me$', re.IGNORECASE)
_FOR_OTHERS_TITLE_RE = re.compile(r'^for\s+others$', re.IGNORECASE)
_TRANSCRIPT_TITLE_RE = re.compile(
    r'^(?:(?:raw|full)\s+)?transcript$|^verbatim$',
    re.IGNORECASE,
)
_OPEN_CHECKBOX_RE = re.compile(r'^[-*]\s+\[\s*\]\s+(.*)$')
_ANY_CHECKBOX_RE = re.compile(r'^[-*]\s+\[([^\]]*)\]\s+(.*)$')
_QUOTE_LINE_RE = re.compile(r'^(?:[-*]\s+)?>')
_AT_PERSON_RE = re.compile(r'^@\[?([^\]:]+)\]?:\s*(.*)$')
_TASK_ANCHOR_IN_TEXT_RE = re.compile(r'\s*\^task-[A-Za-z0-9-]+\b')
_WIKILINK_RE = re.compile(r'\[\[([^\]|#/]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]')
_BY_SUFFIX_RE = re.compile(r'\s+-\s+by\s+(\w+)\s*$', re.IGNORECASE)
_BY_WORD_RE = re.compile(r'\s+by\s+(\w+)\s*$', re.IGNORECASE)
_DONE_STAMP_RE = re.compile(r'✅\s*\d{4}-\d{2}-\d{2}')
_CLOSED_CHECKBOX_MARKS = frozenset({'x', 'X', '-', '~'})
_THIS_WEEK_DUE_WORDS = frozenset({
    'tomorrow', 'this week', 'friday', 'thursday', 'wednesday', 'tuesday', 'monday',
})
_FALLBACK_MIN_WORDS = 4


def _usable_commitment_text(text: str) -> bool:
    """Reject single-character and punctuation-only commitment captures."""
    cleaned = re.sub(r'\s+', ' ', (text or '').strip())
    if len(cleaned) < 3:
        return False
    letters = re.sub(r'[^A-Za-z0-9]+', '', cleaned)
    return len(letters) >= 3


def _commitment_word_count(text: str) -> int:
    return len((text or '').split())


def _is_quote_line(line: str) -> bool:
    return bool(_QUOTE_LINE_RE.match(line.strip()))


def _heading_parts(line: str) -> Optional[tuple]:
    match = _HEADING_RE.match(line.rstrip())
    if not match:
        return None
    return (len(match.group(1)), match.group(2).strip().rstrip(':').strip())


def _iter_markdown_headings(lines: List[str]) -> List[tuple]:
    """Return (index, level, title) for headings outside fenced code."""
    headings = []
    in_fence = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith('```'):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        heading = _heading_parts(line)
        if heading:
            headings.append((index, heading[0], heading[1]))
    return headings


def _section_body(lines: List[str], title_re: re.Pattern, *, max_level: int = 6) -> Optional[str]:
    """Return the body of the first matching heading, or None if absent."""
    headings = _iter_markdown_headings(lines)
    for offset, (index, level, title) in enumerate(headings):
        if level > max_level or not title_re.match(title):
            continue
        end = len(lines)
        for later_index, later_level, _later_title in headings[offset + 1:]:
            if later_level <= level:
                end = later_index
                break
        return '\n'.join(lines[index + 1:end])
    return None


def _quote_evidence(line: str) -> str:
    text = line.strip()
    text = re.sub(r'^[-*]\s+>\s*', '', text)
    text = re.sub(r'^>\s*', '', text)
    return text[:200]


def _clean_action_item_text(raw: str) -> tuple:
    """Strip checkbox leftovers, task anchors, wikilinks, and a trailing - by date."""
    text = (raw or '').strip()
    text = _TASK_ANCHOR_IN_TEXT_RE.sub('', text)
    text = _WIKILINK_RE.sub(r'\1', text)
    text = re.sub(r'\s+', ' ', text).strip()
    due_date = None
    due_match = _BY_SUFFIX_RE.search(text) or _BY_WORD_RE.search(text)
    if due_match:
        due_date = due_match.group(1)
        text = text[:due_match.start()].strip()
    return text, due_date


def _normalize_commitment_key(text: str) -> str:
    value = (text or '').casefold()
    value = _BY_SUFFIX_RE.sub('', value)
    value = _BY_WORD_RE.sub('', value)
    value = re.sub(r'[^\w\s]', '', value, flags=re.UNICODE)
    return re.sub(r'\s+', ' ', value).strip()


def _fallback_scan_text(text: str) -> str:
    """Drop transcript sections, quote lines, and fenced code before the old scan."""
    lines = text.splitlines()
    kept: List[str] = []
    in_fence = False
    skip_until_level = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith('```'):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        heading = _heading_parts(line)
        if heading:
            level, title = heading
            if skip_until_level is not None and level <= skip_until_level:
                skip_until_level = None
            if skip_until_level is None and _TRANSCRIPT_TITLE_RE.match(title):
                skip_until_level = level
                continue
        if skip_until_level is not None:
            continue
        if _is_quote_line(line):
            continue
        kept.append(line)
    return '\n'.join(kept)


def extract_action_items(text: str, source: str = '', date_context: str = '') -> List[Dict[str, Any]]:
    """Parse open checkbox items from an Action Items section.

    Returns an empty list when the heading is missing; callers should then
    decide whether to fall back to prose extraction.
    """
    lines = text.splitlines()
    body = _section_body(lines, _ACTION_ITEMS_TITLE_RE, max_level=3)
    if body is None:
        return []

    items: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    bucket = 'me'

    def flush() -> None:
        nonlocal current
        if current:
            items.append(current)
        current = None

    for line in body.splitlines():
        heading = _heading_parts(line)
        if heading:
            flush()
            _level, title = heading
            if _FOR_ME_TITLE_RE.match(title):
                bucket = 'me'
            elif _FOR_OTHERS_TITLE_RE.match(title):
                bucket = 'others'
            continue

        stripped = line.strip()
        if not stripped:
            continue

        indented = bool(re.match(r'^[ \t]', line))
        if indented or _is_quote_line(line):
            if current is not None and not current.get('evidence'):
                current['evidence'] = _quote_evidence(line)
            continue

        checkbox = _ANY_CHECKBOX_RE.match(stripped)
        if not checkbox:
            continue

        flush()
        mark = checkbox.group(1)
        raw_text = checkbox.group(2).strip()
        if mark.strip() in _CLOSED_CHECKBOX_MARKS:
            continue
        if not _OPEN_CHECKBOX_RE.match(stripped):
            continue
        if _DONE_STAMP_RE.search(raw_text):
            continue

        commitment, due_date = _clean_action_item_text(raw_text)
        if not _usable_commitment_text(commitment):
            continue

        to_person = None
        at_match = _AT_PERSON_RE.match(commitment)
        if at_match:
            to_person = at_match.group(1).strip()
            commitment = at_match.group(2).strip()
            if not _usable_commitment_text(commitment):
                continue

        waiting = bucket == 'others' or to_person is not None
        current = {
            'commitment': commitment,
            'due_date': due_date,
            'source': source,
            'date_context': date_context,
            'confidence': 'action_item',
        }
        if waiting:
            current['to_person'] = to_person
            current['waiting_on_others'] = True
        else:
            current['owner'] = 'me'

    flush()
    return items


def extract_commitments_from_text(text: str, source: str = '', date_context: str = '') -> List[Dict[str, Any]]:
    """Extract commitment patterns from prose. Used as a fallback only."""
    commitments = []

    for pattern in COMMITMENT_PATTERNS:
        matches = re.finditer(pattern, text, re.IGNORECASE)
        for match in matches:
            commitment_text = match.group(1).strip() if match.lastindex >= 1 else match.group(0)
            due_date = None
            due_match = re.search(r'\s+by\s+(\w+)\s*$', commitment_text, re.IGNORECASE)
            if due_match:
                due_date = due_match.group(1)
                commitment_text = commitment_text[:due_match.start()].strip()
            if not _usable_commitment_text(commitment_text):
                continue

            commitments.append({
                'commitment': commitment_text,
                'due_date': due_date,
                'source': source,
                'date_context': date_context,
                'confidence': 'inferred',
                'owner': 'me',
            })

    return commitments


def _meeting_note_sort_key(source: str, meeting_date_str: str) -> tuple:
    return (meeting_date_str or '9999-99-99', source)


def _dedupe_commitments(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Keep the earliest copy of each normalised title; later sources go in also_in."""
    seen: Dict[tuple, int] = {}
    out: List[Dict[str, Any]] = []
    for item in items:
        title_key = _normalize_commitment_key(item.get('commitment', ''))
        if not title_key:
            continue
        if item.get('waiting_on_others'):
            key = ('waiting', title_key, (item.get('to_person') or '').casefold())
        else:
            key = ('me', title_key)
        existing_index = seen.get(key)
        if existing_index is not None:
            existing = out[existing_index]
            later_source = item.get('source')
            if later_source and later_source != existing.get('source'):
                also_in = existing.setdefault('also_in', [])
                if later_source not in also_in:
                    also_in.append(later_source)
            continue
        seen[key] = len(out)
        out.append(dict(item))
    return out


def _task_title_keys() -> set:
    """Normalised titles from Tasks.md for already_task marking. Empty on failure."""
    try:
        tasks_file = get_tasks_file()
        if not tasks_file or not Path(tasks_file).exists():
            return set()
        keys = set()
        for task in parse_tasks_file(tasks_file):
            key = _normalize_commitment_key(task.get('title') or '')
            if key:
                keys.add(key)
        return keys
    except Exception:
        return set()


def _append_due_bucket(item: Dict[str, Any], today: date, result: Dict[str, Any]) -> None:
    due = item.get('due_date')
    if due:
        due_lower = str(due).lower()
        if due_lower in ['today', today.strftime('%A').lower()]:
            result['commitments_due_today'].append(item)
        elif due_lower in _THIS_WEEK_DUE_WORDS:
            result['commitments_due_this_week'].append(item)
        else:
            result['commitments_no_date'].append(item)
    else:
        result['commitments_no_date'].append(item)


def _extract_meeting_commitments(
    content: str, source: str, date_context: str
) -> List[Dict[str, Any]]:
    """Structured Action Items first; prose fallback only when that section is missing."""
    if _section_body(content.splitlines(), _ACTION_ITEMS_TITLE_RE, max_level=3) is not None:
        return extract_action_items(content, source=source, date_context=date_context)

    fallback_items = extract_commitments_from_text(
        _fallback_scan_text(content),
        source=source,
        date_context=date_context,
    )
    usable = []
    for item in fallback_items:
        if _commitment_word_count(item.get('commitment', '')) < _FALLBACK_MIN_WORDS:
            continue
        usable.append(item)
    return usable


def get_commitments_due_data(date_range: str = 'today') -> Dict[str, Any]:
    """Scan meeting notes and person pages for commitments due"""
    today = _tz_today()
    
    result = {
        'commitments_due_today': [],
        'commitments_due_this_week': [],
        'commitments_no_date': [],
        'owed_overdue': [],
        'waiting_stale': [],
        'ambiguous_action_dates': [],
        'waiting_on_others': [],
        'sources_scanned': []
    }
    
    # Scan recent meeting notes, including dated subfolders of the live inbox.
    # Archives stay out: this is "due now", not a historical sweep.
    meetings_dir = get_meetings_dir()
    meeting_notes = []
    for meeting_file in _iter_meeting_note_files(meetings_dir):
        try:
            try:
                source = str(meeting_file.relative_to(BASE_DIR))
            except ValueError:
                source = meeting_file.name
            date_match = re.search(r'(\d{4}-\d{2}-\d{2})', source) or re.search(
                r'(\d{4}-\d{2}-\d{2})', meeting_file.stem
            )
            meeting_date_str = ''
            if date_match:
                meeting_date_str = date_match.group(1)
                meeting_date = datetime.strptime(meeting_date_str, '%Y-%m-%d').date()
                if (today - meeting_date).days > 14:
                    continue
            meeting_notes.append((meeting_file, source, meeting_date_str))
        except Exception as e:
            logger.error(f"Error scanning {meeting_file}: {e}")
            continue

    meeting_notes.sort(key=lambda row: _meeting_note_sort_key(row[1], row[2]))

    collected: List[Dict[str, Any]] = []
    for meeting_file, source, meeting_date_str in meeting_notes:
        try:
            content = read_vault_text(meeting_file)
            collected.extend(
                _extract_meeting_commitments(
                    content,
                    source=source,
                    date_context=meeting_date_str,
                )
            )
            result['sources_scanned'].append(source)
        except Exception as e:
            logger.error(f"Error scanning {meeting_file}: {e}")
            continue
    
    # Scan person pages for "owe" or "follow up" mentions
    for subdir in ['External', 'Internal']:
        people_subdir = get_people_dir() / subdir
        if not people_subdir.exists():
            continue
        
        for person_file in people_subdir.glob('*.md'):
            try:
                person = parse_person_page(person_file)
                person_name = person.get('name') or person_file.stem.replace('_', ' ')
                source = f"Person: {person_name}"
                if is_owed_overdue(person, today=today):
                    result['owed_overdue'].append({
                        'commitment': f"Something owed to {person_name}",
                        'due_date': person.get(I_OWE_DATE_FIELD),
                        'source': source,
                        'to_person': person_name,
                        'date_kind': 'owed',
                    })
                elif owed_status(person, today=today) == 'owed_due':
                    due = person.get(I_OWE_DATE_FIELD)
                    if due == today.isoformat():
                        result['commitments_due_today'].append({
                            'commitment': f"Something owed to {person_name}",
                            'due_date': due,
                            'source': source,
                            'to_person': person_name,
                            'date_kind': 'owed',
                        })
                if is_waiting_stale(person, today=today):
                    result['waiting_stale'].append({
                        'commitment': f"Waiting on {person_name}",
                        'due_date': person.get(WAITING_ON_DATE_FIELD),
                        'source': source,
                        'to_person': person_name,
                        'date_kind': 'waiting',
                    })
                leftover = person.get('next_action_date')
                if leftover and not person.get(I_OWE_DATE_FIELD) and not person.get(WAITING_ON_DATE_FIELD):
                    result['ambiguous_action_dates'].append({
                        'commitment': f"Follow-up with {person_name} has one undirected date",
                        'due_date': leftover,
                        'source': source,
                        'to_person': person_name,
                        'date_kind': 'ambiguous',
                    })

                content = read_vault_text(person_file)
                
                # Look for "Open Items" or "Action Items" sections
                open_items_match = re.search(r'(?:## Open Items|## Action Items|## Follow-?ups?)\n(.*?)(?:\n##|\Z)', content, re.DOTALL)
                if open_items_match:
                    section_content = open_items_match.group(1)
                    # Extract uncompleted items
                    for line in section_content.split('\n'):
                        if '- [ ]' in line:
                            item_text = re.sub(r'-\s*\[\s*\]\s*', '', line).strip()
                            if not _usable_commitment_text(item_text):
                                continue
                            collected.append({
                                'commitment': item_text,
                                'due_date': None,
                                'source': source,
                                'to_person': person_name,
                                'confidence': 'action_item',
                                'owner': 'me',
                            })
            except Exception:
                continue

    task_keys = _task_title_keys()
    for item in _dedupe_commitments(collected):
        title_key = _normalize_commitment_key(item.get('commitment', ''))
        if title_key and title_key in task_keys:
            item['already_task'] = True
        if item.pop('waiting_on_others', False):
            result['waiting_on_others'].append(item)
        else:
            _append_due_bucket(item, today, result)

    return result


# ============================================================================
# CALENDAR CAPACITY ANALYSIS
# ============================================================================

def _is_all_day_calendar_event(event: Dict) -> bool:
    """Recognize explicit and date-only all-day calendar shapes."""
    if event.get('all_day') is True:
        return True

    for field in ('start', 'end'):
        value = event.get(field)
        if isinstance(value, date) and not isinstance(value, datetime):
            return True
        if isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value.strip()):
            return True
    return False


def analyze_day_capacity(events: List[Dict], target_date: date) -> Dict[str, Any]:
    """Analyze a single day's calendar capacity"""
    from core.utils.nudge_calendar import is_dex_nudge_event

    day_name = target_date.strftime('%A')
    timed_events = [
        event for event in events
        if (
            not _is_all_day_calendar_event(event)
            and not is_dex_nudge_event(event)
        )
    ]
    
    # Calculate total meeting time
    total_meeting_minutes = 0
    meeting_count = len(timed_events)
    
    for event in timed_events:
        # Estimate duration from event data
        duration = event.get('duration_minutes', 60)  # Default 1 hour
        total_meeting_minutes += duration
    
    meeting_hours = round(total_meeting_minutes / 60, 1)
    
    # Classify day type
    if meeting_count >= 6 or meeting_hours >= 5:
        day_type = 'stacked'
    elif meeting_count >= 3 or meeting_hours >= 2.5:
        day_type = 'moderate'
    else:
        day_type = 'open'
    
    # Calculate free blocks (simplified - assumes 8am-6pm workday)
    work_start = 8  # 8am
    work_end = 18   # 6pm
    total_work_minutes = (work_end - work_start) * 60
    free_minutes = total_work_minutes - total_meeting_minutes
    
    # Estimate largest block (simplified)
    if day_type == 'stacked':
        largest_block = 30
    elif day_type == 'moderate':
        largest_block = 90
    else:
        largest_block = 180
    
    # Recommendations
    if day_type == 'stacked':
        recommendation = "Quick tasks only - too fragmented for deep work"
    elif day_type == 'moderate':
        recommendation = "Medium tasks, meeting prep, and some focused work"
    else:
        recommendation = "Great day for deep work - protect your focus time"
    
    return {
        'date': target_date.isoformat(),
        'day_name': day_name,
        'meeting_count': meeting_count,
        'meeting_hours': meeting_hours,
        'day_type': day_type,
        'free_minutes': max(0, free_minutes),
        'largest_block_estimate': largest_block,
        'recommendation': recommendation
    }

def get_calendar_capacity_data(days_ahead: int = 5) -> Dict[str, Any]:
    """Analyze calendar capacity for upcoming days
    
    Note: This requires calendar data to be passed in or fetched.
    The skill should call the calendar MCP first, then pass events to this.
    For now, returns structure for manual population.
    """
    today = _tz_today()
    
    result = {
        'analysis_date': today.isoformat(),
        'days': [],
        'week_summary': {
            'stacked_days': 0,
            'moderate_days': 0,
            'open_days': 0,
            'deep_work_opportunities': []
        },
        'note': 'Calendar events should be provided by calendar MCP for accurate analysis'
    }
    
    # Generate structure for each day
    for i in range(days_ahead):
        target_date = today + timedelta(days=i)
        if not _is_working_day(target_date):
            continue
        
        day_data = {
            'date': target_date.isoformat(),
            'day_name': target_date.strftime('%A'),
            'events': [],  # To be populated with calendar data
            'day_type': 'unknown',
            'recommendation': 'Calendar data needed for analysis'
        }
        result['days'].append(day_data)
    
    return result


# ============================================================================
# SMART SCHEDULING SUGGESTIONS
# ============================================================================

def generate_scheduling_suggestions(
    tasks: List[Dict],
    calendar_capacity: Dict[str, Any]
) -> Dict[str, Any]:
    """Match tasks to available time slots based on effort classification"""
    
    suggestions = []
    warnings = []
    
    # Classify tasks by effort
    deep_work_tasks = []
    medium_tasks = []
    quick_tasks = []
    
    for task in tasks:
        if task.get('completed'):
            continue
        
        effort = classify_task_effort(task.get('title', ''))
        task['effort'] = effort
        
        if effort['effort_type'] == 'deep_work':
            deep_work_tasks.append(task)
        elif effort['effort_type'] == 'medium':
            medium_tasks.append(task)
        else:
            quick_tasks.append(task)
    
    # Find available slots from calendar capacity
    days = calendar_capacity.get('days', [])
    deep_work_slots = []
    medium_slots = []
    
    for day in days:
        day_type = day.get('day_type', 'unknown')
        if day_type == 'open':
            deep_work_slots.append({
                'day': day['day_name'],
                'date': day['date'],
                'block_size': 'large (2-4 hours)'
            })
        elif day_type == 'moderate':
            medium_slots.append({
                'day': day['day_name'],
                'date': day['date'],
                'block_size': 'medium (1-2 hours)'
            })
    
    # Generate suggestions for deep work tasks
    for i, task in enumerate(deep_work_tasks):
        if i < len(deep_work_slots):
            slot = deep_work_slots[i]
            suggestions.append({
                'task': task.get('title'),
                'task_id': task.get('task_id'),
                'effort': 'deep_work',
                'estimated_duration': '2-3 hours',
                'suggested_slot': {
                    'day': slot['day'],
                    'date': slot['date'],
                    'reason': f"{slot['day']} is your best day for deep work this week"
                },
                'action_prompt': f"Block time on {slot['day']} for this?"
            })
        else:
            warnings.append(f"Deep work task '{task.get('title')}' has no suitable slot this week")
    
    # Generate suggestions for medium tasks
    for i, task in enumerate(medium_tasks[:5]):  # Limit to 5
        suggestions.append({
            'task': task.get('title'),
            'task_id': task.get('task_id'),
            'effort': 'medium',
            'estimated_duration': '1-2 hours',
            'suggested_slot': {
                'reason': 'Fit into 1-2 hour gaps between meetings'
            },
            'action_prompt': None
        })
    
    # Quick tasks don't need scheduling
    if quick_tasks:
        suggestions.append({
            'summary': f"{len(quick_tasks)} quick tasks",
            'effort': 'quick',
            'estimated_duration': '10-30 min each',
            'suggested_slot': {
                'reason': 'Batch these between meetings or at end of day'
            },
            'action_prompt': None
        })
    
    # Check for capacity issues
    if len(deep_work_tasks) > len(deep_work_slots):
        warnings.append(f"You have {len(deep_work_tasks)} deep work tasks but only {len(deep_work_slots)} suitable slots this week")
    
    return {
        'suggestions': suggestions,
        'warnings': warnings,
        'task_summary': {
            'deep_work': len(deep_work_tasks),
            'medium': len(medium_tasks),
            'quick': len(quick_tasks)
        },
        'capacity_summary': {
            'deep_work_slots': len(deep_work_slots),
            'moderate_days': len(medium_slots)
        }
    }


# ============================================================================
# MCP SERVER
# ============================================================================

app = Server("dex-work-mcp")

@app.list_tools()
async def handle_list_tools() -> list[types.Tool]:
    """List all available tools"""
    pillar_ids = get_pillar_ids()
    pillar_inputs = list(dict.fromkeys([
        *pillar_ids,
        *[
            str(pillar.get('name', '')).strip()
            for pillar in PILLARS.values()
            if str(pillar.get('name', '')).strip()
        ],
    ]))
    pillar_description = ", ".join(pillar_ids)
    
    return [
        types.Tool(
            name="confirm_relationship",
            description="Confirm one suggested relationship on an entity page.",
            inputSchema={
                "type": "object",
                "properties": {
                    "page": {
                        "type": "string",
                        "description": "Vault-relative entity page path",
                    },
                    "edge_key": {
                        "type": "string",
                        "description": "Stable relationship key: <type>::<folded target>",
                    },
                },
                "required": ["page", "edge_key"],
            },
        ),
        types.Tool(
            name="dismiss_relationship",
            description="Dismiss one relationship and prevent evidence from re-adding it.",
            inputSchema={
                "type": "object",
                "properties": {
                    "page": {
                        "type": "string",
                        "description": "Vault-relative entity page path",
                    },
                    "edge_key": {
                        "type": "string",
                        "description": "Stable relationship key: <type>::<folded target>",
                    },
                },
                "required": ["page", "edge_key"],
            },
        ),
        types.Tool(
            name="list_tasks",
            description="List tasks with optional filters (pillar, priority, status, source, goal, project, weekly_priority)",
            inputSchema={
                "type": "object",
                "properties": {
                    "pillar": {"type": "string", "description": f"Filter by pillar ({pillar_description})"},
                    "priority": {"type": "string", "description": "Filter by priority (P0, P1, P2, P3)"},
                    "status": {"type": "string", "description": "Filter by status (n, s, b, d), or 'open' for every task not done"},
                    "source": {"type": "string", "description": "Filter by source (tasks, week_priorities)"},
                    "goal": {"type": "string", "description": "Filter by quarterly goal ID (e.g., Q3-2026-goal-2). Special values: 'none' = tasks with no goal link, 'tentative' = tasks whose goal link is still tentative (?)"},
                    "project": {"type": "string", "description": f"Filter by vault-relative project path (e.g., {PROJECTS_DIR.name}/Foo.md; trailing .md optional)"},
                    "weekly_priority": {"type": "string", "description": "Filter by linked weekly priority ID (e.g., week-2026-W05-p1)"},
                    "include_done": {"type": "boolean", "description": "Include completed tasks", "default": False},
                    **REPLY_CAP_PROPERTIES,
                }
            }
        ),
        types.Tool(
            name="create_task",
            description="Create a new task with schema validation. Requires title and pillar alignment. Optionally link to weekly priority, account, people, or source pages.",
            inputSchema={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Task title (be specific, not vague)"},
                    "pillar": {"type": "string", "enum": pillar_inputs, "description": f"Strategic pillar ID or unique display name ({pillar_description})"},
                    "priority": {"type": "string", "enum": ["P0", "P1", "P2", "P3"], "default": "P2"},
                    "context": {"type": "string", "description": "Additional context or sub-tasks"},
                    "section": {"type": "string", "description": f"Which section in {TASKS_FILE.parent.name}/{TASKS_FILE.name} to add to. When omitted, the task lands under the existing section matching its priority (e.g. P1 - Important), falling back to 'Next Week'."},
                    "weekly_priority_id": {"type": "string", "description": "Link to weekly priority (e.g., 'week-2026-W05-p1') - task contributes to this priority"},
                    "due": {"type": "string", "description": "Optional due date in YYYY-MM-DD format"},
                    "project": {"type": "string", "description": f"Optional existing vault-relative project path under {PROJECTS_DIR.name}/"},
                    "goal": {"type": "string", "description": "Optional quarterly goal ID (e.g., Q3-2026-goal-2)"},
                    "next_up": {"type": "integer", "minimum": 1, "description": "Optional 'take this first' order within the task's goal (or pillar for goal-less work); 1 = first"},
                    "on_duplicate": {"type": "string", "enum": ["fail", "force"], "default": "fail", "description": "Fail on similar tasks, or force creation past only the similarity check"},
                    "account": {"type": "string", "description": "Account page path, company name, URL, or domain to resolve and link"},
                    "people": {"type": "array", "items": {"type": "string"}, "description": "Person page paths or names to resolve and link"},
                    "source": {"type": "string", "description": "Vault-relative source file path to link"},
                    "stamp_source_line": {"type": "string", "description": "Exact source checkbox line text to stamp with the created task ID"},
                    "external_service": {"type": "string", "description": "Connected task service when accepting an inbound external task; provide with external_id so creation and mapping happen together"},
                    "external_id": {"type": "string", "description": "Originating external task ID when accepting an inbound task; provide with external_service"}
                },
                "required": ["title", "pillar"]
            }
        ),
        types.Tool(
            name="update_task_status",
            description="Update task status everywhere it appears (03-Tasks/Tasks.md, meeting notes, person pages). Provide task_id for guaranteed sync across all locations, or task_title for search-based update.",
            inputSchema={
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "Unique task ID (e.g., task-20260128-001) for precise multi-location sync"},
                    "task_title": {"type": "string", "description": "Task title to search for (used if task_id not provided)"},
                    "status": {"type": "string", "enum": ["n", "s", "b", "d"], "description": "New status (d=done)"}
                },
                "required": ["status"]
            }
        ),
        types.Tool(
            name="confirm_goal_link",
            description="Confirm or clear a tentative quarterly-goal link on a canonical task.",
            inputSchema={
                "type": "object",
                "properties": {
                    "task_id": {
                        "type": "string",
                        "pattern": r"^task-\d{8}-\d{3,}$",
                        "description": "Task ID without the leading caret (e.g., task-20260128-001)",
                    },
                    "action": {
                        "type": "string",
                        "enum": ["confirm", "clear"],
                        "description": "Confirm the tentative goal link or clear it",
                    },
                },
                "required": ["task_id", "action"],
            },
        ),
        types.Tool(
            name="set_task_next_up",
            description=f"Add, update, or clear the 'Next up' order on a canonical task in {TASKS_FILE.parent.name}/{TASKS_FILE.name}. Pass next_up=null (or omit it) to clear. The order is read per goal (or per pillar for goal-less work) by get_goal_backlog; values need not be unique.",
            inputSchema={
                "type": "object",
                "properties": {
                    "task_id": {
                        "type": "string",
                        "pattern": r"^task-\d{8}-\d{3,}$",
                        "description": "Task ID without the leading caret (e.g., task-20260128-001)",
                    },
                    "next_up": {
                        "type": ["integer", "null"],
                        "minimum": 1,
                        "description": "Position within the task's goal/pillar queue (1 = first); null clears the order",
                    },
                },
                "required": ["task_id"],
            },
        ),
        types.Tool(
            name="sync_external_tasks",
            description="Sync enabled external task services, or preview the changes without writing.",
            inputSchema={
                "type": "object",
                "properties": {
                    "services": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "dry_run": {
                        "type": "boolean",
                        "default": False,
                    },
                },
                "required": [],
            },
        ),
        types.Tool(
            name="record_external_task_mapping",
            description="Record the external ID for a canonical Dex task and remove its inbound queue item. Refuses to replace an existing mapping with a different external ID.",
            inputSchema={
                "type": "object",
                "properties": {
                    "task_id": {"type": "string"},
                    "service": {"type": "string"},
                    "external_id": {"type": "string"},
                },
                "required": ["task_id", "service", "external_id"],
            },
        ),
        types.Tool(
            name="get_system_status",
            description="Get comprehensive system status: task counts, priority distribution, pillar balance, blocked items",
            inputSchema={"type": "object", "properties": {}}
        ),
        types.Tool(
            name="check_priority_limits",
            description=f"Check if priority limits are exceeded (P0: max {PRIORITY_LIMITS['P0']}, P1: max {PRIORITY_LIMITS['P1']}, P2: max {PRIORITY_LIMITS['P2']})",
            inputSchema={"type": "object", "properties": {}}
        ),
        types.Tool(
            name="process_inbox_with_dedup",
            description="Process a list of items with duplicate detection and ambiguity checking",
            inputSchema={
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of items to process"
                    }
                },
                "required": ["items"]
            }
        ),
        types.Tool(
            name="get_blocked_tasks",
            description="List all tasks that are currently blocked (marked - [b], plus title-keyword matches)",
            inputSchema={"type": "object", "properties": {}}
        ),
        types.Tool(
            name="suggest_focus",
            description="Suggest top 3 tasks to focus on based on priorities and pillar balance",
            inputSchema={
                "type": "object",
                "properties": {
                    "max_tasks": {"type": "integer", "description": "Maximum tasks to suggest", "default": 3}
                }
            }
        ),
        types.Tool(
            name="get_pillar_summary",
            description="Get task distribution across your strategic pillars",
            inputSchema={"type": "object", "properties": {}}
        ),
        types.Tool(
            name="sync_task_refs",
            description=f"Refresh the Related Tasks section on an account, people, or project page by reading from {TASKS_DIR.name}/{TASKS_FILE.name}",
            inputSchema={
                "type": "object",
                "properties": {
                    "page_path": {"type": "string", "description": "Path to the page to sync"}
                },
                "required": ["page_path"]
            }
        ),
        types.Tool(
            name="set_project_related_tasks",
            description="Turn the Related tasks list on project pages on or off after the one opt-in ask. New installs start on.",
            inputSchema={
                "type": "object",
                "properties": {
                    "enabled": {
                        "type": "boolean",
                        "description": "True turns the list on and refreshes project pages. False removes the list from project pages and leftover empty placeholders.",
                    }
                },
                "required": ["enabled"],
            }
        ),
        types.Tool(
            name="refresh_project_related_tasks",
            description="Refresh the Related tasks list on one project page or every project page. Only writes when the feature is on.",
            inputSchema={
                "type": "object",
                "properties": {
                    "project_path": {
                        "type": "string",
                        "description": f"Vault-relative project page (e.g. {PROJECTS_DIR.name}/Launch.md). Omit to refresh every project page.",
                    }
                },
            }
        ),
        types.Tool(
            name="refresh_company",
            description="Refresh all aggregated sections on a company page (contacts, meetings, tasks)",
            inputSchema={
                "type": "object",
                "properties": {
                    "company_path": {"type": "string", "description": "Path to company page (e.g., 'Acme_Corp' or '05-Areas/Companies/Acme_Corp.md')"}
                },
                "required": ["company_path"]
            }
        ),
        types.Tool(
            name="list_companies",
            description="List all company pages with basic info and contact counts",
            inputSchema={"type": "object", "properties": {}}
        ),
        types.Tool(
            name="create_company",
            description="Create a new company page",
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Company name"},
                    "website": {"type": "string", "description": "Company website URL"},
                    "industry": {"type": "string", "description": "Industry/sector"},
                    "size": {"type": "string", "description": "Company size (Startup / Scale-up / Enterprise)"},
                    "stage": {"type": "string", "enum": ["Prospect", "Customer", "Partner", "Churned"], "default": "Prospect"},
                    "domains": {"type": "array", "items": {"type": "string"}, "description": "Email domains for matching (e.g., ['acme.com', 'acme.io'])"}
                },
                "required": ["name"]
            }
        ),
        types.Tool(
            name="create_quarterly_goal",
            description="Create a new quarterly goal with automatic ID generation and progress tracking. Optionally link to career goals for promotion tracking.",
            inputSchema={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Goal title (specific, outcome-focused)"},
                    "pillar": {"type": "string", "enum": pillar_inputs, "description": f"Which strategic pillar this supports ({pillar_description})"},
                    "success_criteria": {"type": "string", "description": "What 'done' looks like - specific, measurable outcome"},
                    "milestones": {"type": "array", "items": {"type": "object", "properties": {"title": {"type": "string"}}}, "description": "Key milestones toward the goal"},
                    "quarter": {"type": "string", "description": "Quarter (e.g., 'Q1 2026') - defaults to current quarter"},
                    "career_goal_id": {"type": "string", "description": "Career goal this advances (optional, from 05-Areas/Career/Growth_Goals.md)"},
                    "skills_developed": {"type": "array", "items": {"type": "string"}, "description": "Skills this goal develops (e.g., ['System Design', 'Technical Leadership'])"},
                    "impact_level": {"type": "string", "enum": ["low", "medium", "high"], "description": "Promotion relevance: high=major evidence for next level, medium=solid contribution, low=tactical work"}
                },
                "required": ["title", "pillar", "success_criteria"]
            }
        ),
        types.Tool(
            name="get_quarterly_goals",
            description="List all quarterly goals for a quarter with progress and linked priorities",
            inputSchema={
                "type": "object",
                "properties": {
                    "quarter": {"type": "string", "description": "Quarter (e.g., 'Q1 2026') - defaults to current quarter"},
                    "include_completed": {"type": "boolean", "description": "Include completed goals", "default": True}
                }
            }
        ),
        types.Tool(
            name="get_goal_backlog",
            description="Grouped open-task backlog for grooming: one group per quarterly goal, then per pillar for goal-less work, then fully orphaned work. Groups are sorted next-up order, then priority (P0 first), then oldest first, and carry counts plus staleness.",
            inputSchema={
                "type": "object",
                "properties": {
                    "goal_id": {"type": "string", "description": "A quarterly goal ID (e.g., 'Q3-2026-goal-2') for one group, or 'all' for every group", "default": "all"},
                    **REPLY_CAP_PROPERTIES,
                }
            }
        ),
        types.Tool(
            name="get_goal_status",
            description="Get detailed status for a specific goal including progress, linked priorities, and activity",
            inputSchema={
                "type": "object",
                "properties": {
                    "goal_id": {"type": "string", "description": "Goal ID (e.g., 'Q1-2026-goal-1')"}
                },
                "required": ["goal_id"]
            }
        ),
        types.Tool(
            name="update_goal_progress",
            description="Set the progress percentage of a goal that has no milestones. When a goal has milestones, the share ticked is its percentage and this is refused.",
            inputSchema={
                "type": "object",
                "properties": {
                    "goal_id": {"type": "string", "description": "Goal ID (e.g., 'Q1-2026-goal-1')"},
                    "progress_pct": {"type": "integer", "description": "Progress percentage (0-100)"},
                    "notes": {"type": "string", "description": "Optional notes about progress"}
                },
                "required": ["goal_id", "progress_pct"]
            }
        ),
        types.Tool(
            name="create_weekly_priority",
            description="Create a weekly priority with auto-inference of quarterly goal link. If quarterly_goal_id is omitted, the system scores all quarterly goals by pillar match + keyword overlap and auto-links (strong match), tentatively links (weak match), or tags as operational (no match). The response includes goal_inference details.",
            inputSchema={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Priority title (specific outcome)"},
                    "pillar": {"type": "string", "enum": pillar_inputs, "description": f"Which strategic pillar ({pillar_description})"},
                    "quarterly_goal_id": {"type": "string", "description": "Goal ID this priority advances. If omitted, system auto-infers from title+pillar. Use 'operational' to explicitly mark non-goal work."},
                    "success_criteria": {"type": "string", "description": "What success looks like for this priority"},
                    "week_date": {"type": "string", "description": "Monday of target week (YYYY-MM-DD) - defaults to current week"}
                },
                "required": ["title", "pillar"]
            }
        ),
        types.Tool(
            name="get_week_priorities",
            description="Get weekly priorities with completion status and linked tasks/goals",
            inputSchema={
                "type": "object",
                "properties": {
                    "week_date": {"type": "string", "description": "Monday of target week (YYYY-MM-DD) - defaults to current week"}
                }
            }
        ),
        types.Tool(
            name="complete_weekly_priority",
            description="Mark a weekly priority as complete and report the linked quarterly goal's progress. The goal's percentage follows its milestones, not its priorities.",
            inputSchema={
                "type": "object",
                "properties": {
                    "priority_id": {"type": "string", "description": "Priority ID (e.g., 'week-2026-W05-p1')"}
                },
                "required": ["priority_id"]
            }
        ),
        types.Tool(
            name="get_work_summary",
            description="Get comprehensive work summary: quarterly goals, weekly priorities, daily tasks with warnings",
            inputSchema={"type": "object", "properties": {}}
        ),
        types.Tool(
            name="check_goal_alignment",
            description="Check alignment between tasks, priorities, and goals - identify orphaned work",
            inputSchema={"type": "object", "properties": {}}
        ),
        types.Tool(
            name="get_quarter_velocity",
            description="Calculate quarterly progress velocity and projected completion rate",
            inputSchema={
                "type": "object",
                "properties": {
                    "quarter": {"type": "string", "description": "Quarter (e.g., 'Q1 2026') - defaults to current quarter"}
                }
            }
        ),
        types.Tool(
            name="migrate_quarterly_goals",
            description="Add IDs to existing quarterly goals that don't have them (one-time migration)",
            inputSchema={"type": "object", "properties": {}}
        ),
        types.Tool(
            name="migrate_weekly_priorities",
            description="Add IDs to existing weekly priorities that don't have them (one-time migration)",
            inputSchema={"type": "object", "properties": {}}
        ),
        # ========== GOAL-ALIGNED PLANNING TOOLS ==========
        types.Tool(
            name="get_weekly_planning_context",
            description="Pre-planning intelligence: surfaces quarterly goal health, weeks remaining, stale goals, and next actionable milestones. Call this BEFORE creating weekly priorities so the week plan ladders into quarterly goals.",
            inputSchema={
                "type": "object",
                "properties": {
                    "proposed_priorities": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "pillar": {"type": "string"}
                            },
                            "required": ["title", "pillar"]
                        },
                        "description": "Optional: proposed priority titles+pillars to auto-match against goals before creating them"
                    }
                }
            }
        ),
        # ========== NEW PLANNING INTELLIGENCE TOOLS ==========
        types.Tool(
            name="get_week_progress",
            description="Get midweek progress on weekly priorities. Shows which priorities are complete, in progress, or not started, with warnings for priorities that haven't been touched.",
            inputSchema={"type": "object", "properties": {}}
        ),
        types.Tool(
            name="get_meeting_context",
            description="Get comprehensive context for an upcoming meeting: related project, company, attendee details, outstanding tasks with attendees, and prep suggestions.",
            inputSchema={
                "type": "object",
                "properties": {
                    "meeting_title": {"type": "string", "description": "Title of the meeting"},
                    "attendees": {"type": "array", "items": {"type": "string"}, "description": "List of attendee names or emails"}
                }
            }
        ),
        types.Tool(
            name="match_capture_to_calendar",
            description=(
                "Match one captured meeting to Calendar events inside a hard five-minute window. "
                "Timezone-aware ISO timestamps are required. The result returns meeting identity only "
                "(title, UTC start, attendee names/emails), never invite links, dial-ins, access codes, "
                "notes, or raw payloads."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "capture": {
                        "type": "object",
                        "description": "Capture identity: title, start_time, and optional attendees.",
                    },
                    "calendar_events": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": "Calendar MCP events for the capture date.",
                    },
                },
                "required": ["capture", "calendar_events"],
            },
        ),
        types.Tool(
            name="get_commitments_due",
            description="Scan recent meeting notes for open Action Items (and person-page follow-ups) due today or this week. Infers promises from prose only when a note has no Action Items section.",
            inputSchema={
                "type": "object",
                "properties": {
                    "date_range": {"type": "string", "enum": ["today", "this_week", "all"], "default": "today", "description": "Which commitments to return"},
                    **REPLY_CAP_PROPERTIES,
                }
            }
        ),
        types.Tool(
            name="detect_soft_commitments",
            description="Detect soft/implicit commitments in a block of text (a chat message or meeting notes) — English 'I'll follow up' / 'let me get back to you' / 'we should revisit', or French 'je reviens vers toi' / 'je dois relancer' / 'on devrait revenir sur'. Returns candidates with any stated person and due date. Detection only; never creates tasks. Other languages return no candidates and set unsupported_locale. The single shared detector behind the live capture hook and process-meetings.",
            inputSchema={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "Text to scan for soft commitments",
                    }
                },
                "required": ["text"],
            },
        ),
        types.Tool(
            name="classify_task_effort",
            description="Classify a task's effort level (quick: 15-30min, medium: 1-2hrs, deep_work: 2-4hrs) based on keywords and patterns.",
            inputSchema={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Task title"},
                    "context": {"type": "string", "description": "Additional context about the task"}
                },
                "required": ["title"]
            }
        ),
        types.Tool(
            name="analyze_calendar_capacity",
            description="Analyze calendar capacity for upcoming days. Identifies day types (stacked/moderate/open), estimates free blocks, and finds deep work opportunities. Pass calendar events for accurate analysis.",
            inputSchema={
                "type": "object",
                "properties": {
                    "days_ahead": {"type": "integer", "default": 5, "description": "Number of days to analyze"},
                    "events": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "date": {"type": "string", "description": "Event date (YYYY-MM-DD)"},
                                "title": {"type": "string"},
                                "start_time": {"type": "string"},
                                "end_time": {"type": "string"},
                                "duration_minutes": {"type": "integer"}
                            }
                        },
                        "description": "List of calendar events (from calendar MCP)"
                    }
                }
            }
        ),
        types.Tool(
            name="suggest_task_scheduling",
            description="Match tasks to available time slots based on effort classification. Returns scheduling suggestions for deep work, medium, and quick tasks.",
            inputSchema={
                "type": "object",
                "properties": {
                    "include_all_tasks": {"type": "boolean", "default": False, "description": "Include all open tasks or just P0/P1"},
                    "calendar_events": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": "Calendar events for capacity analysis (from calendar MCP)"
                    }
                }
            }
        ),
        types.Tool(
            name="build_people_index",
            description="Scan all person pages and build a lightweight JSON index at System/People_Index.json. Run periodically or when person pages change.",
            inputSchema={"type": "object", "properties": {}}
        ),
        types.Tool(
            name="build_company_index",
            description="Scan company pages and build System/Company_Index.json.",
            inputSchema={"type": "object", "properties": {}}
        ),
        types.Tool(
            name="lookup_person",
            description="Fast person lookup using the People Directory index. Fuzzy name matching with optional company filter. Falls back to file scan if index doesn't exist.",
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Person name to search for (fuzzy match)"},
                    "company": {"type": "string", "description": "Optional company name filter"}
                },
                "required": ["name"]
            }
        ),
        types.Tool(
            name="boot_today",
            description=(
                "Session boot context: today's date, strategic pillars, quarter "
                "goals, week priorities, and urgent tasks. Cursor, ChatGPT, and "
                "Codex should call this at session start. Claude Code auto-fires "
                "the same read-only payload via the SessionStart hook."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        types.Tool(
            name="get_person_context",
            description=(
                "Person context payload: role, company, last interaction, and "
                "open items. Call when a person is mentioned. Claude Code "
                "auto-fires the same payload when a file with that person is read."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Person name (full name preferred)",
                    },
                },
                "required": ["name"],
            },
        ),
        types.Tool(
            name="check_safety_gate",
            description=(
                "Advisory safety check for destructive shell commands and unsafe "
                "paths. Call before a risky action. Claude Code's verified "
                "PreToolUse wrapper enforces the same decision; an MCP result is "
                "not an interceptor by itself and must be honoured by the harness."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "tool_name": {
                        "type": "string",
                        "description": "Tool being proposed (for example Bash)",
                    },
                    "command": {
                        "type": "string",
                        "description": "Shell command to evaluate",
                    },
                    "path": {
                        "type": "string",
                        "description": "Filesystem path to evaluate",
                    },
                },
            },
        ),
        types.Tool(
            name="locate_vault_folders",
            description=(
                "Tell automations where Archives and Resources really are in this "
                "vault. Call this before filing or creating folders. Returns the "
                "vault-relative paths, including when those folders have been moved."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        types.Tool(
            name="create_person",
            description="Create a canonical person page with duplicate protection and refresh the People index.",
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Person's full name"},
                    "role": {"type": "string"},
                    "company": {"type": "string"},
                    "emails": {"type": "array", "items": {"type": "string"}},
                    "aliases": {"type": "array", "items": {"type": "string"}},
                    "location": {
                        "type": "string",
                        "enum": ["internal", "external", "unknown"],
                        "description": "Computed from the first email and profile email_domain when omitted",
                    },
                    "notes": {"type": "string"},
                    "allow_duplicate": {"type": "boolean", "default": False},
                },
                "required": ["name"],
            },
        ),
        types.Tool(
            name="reroute_people",
            description=(
                "Recompute each person's internal/external location from the "
                "emails recorded on their page and move pages between "
                "People/Internal and People/External to match. Defaults to a "
                "dry-run that returns the full proposed plan (moves with the "
                "deciding email, already-correct count, ambiguous pages, "
                "collision warnings). Pass dry_run=false to apply: pages are "
                "moved (collisions skipped, never overwritten), location "
                "frontmatter and its mirror are rewritten, and the People "
                "index is rebuilt. Pages with no recorded emails are listed "
                "as ambiguous and never guessed; a location the user pinned "
                "or hand-edited is honoured as written (the page is routed "
                "to the user's own value and its frontmatter is never "
                "rewritten); People/CPO_Network is never touched."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "dry_run": {
                        "type": "boolean",
                        "default": True,
                        "description": "Return the proposed plan without changing anything (default true)",
                    },
                    "domains": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Internal email domains to classify against. Defaults to the "
                            "email_domain currently configured in System/user-profile.yaml."
                        ),
                    },
                },
            },
        ),
        types.Tool(
            name="query_meeting_cache",
            description="Query the meeting context cache for fast meeting lookup. Returns cached decisions, action items, and key points (~50 tokens each vs 2,000 for full notes).",
            inputSchema={
                "type": "object",
                "properties": {
                    "attendee": {"type": "string", "description": "Filter by attendee name (fuzzy match)"},
                    "company": {"type": "string", "description": "Filter by company name"},
                    "date_from": {"type": "string", "description": "Start date filter (YYYY-MM-DD)"},
                    "date_to": {"type": "string", "description": "End date filter (YYYY-MM-DD)"},
                    "keyword": {"type": "string", "description": "Search key_points, decisions, and action_items"},
                    **REPLY_CAP_PROPERTIES,
                }
            }
        ),
        types.Tool(
            name="rebuild_meeting_cache",
            description="Rebuild the meeting context cache from meeting notes. Parses all recent meetings and writes System/Memory/meeting-cache.json.",
            inputSchema={"type": "object", "properties": {}}
        ),
        types.Tool(
            name="capture_skill_rating",
            description="Capture a quality rating (1-5) for a skill after it completes. Appends to System/Skill_Ratings/ratings.jsonl for trend tracking.",
            inputSchema={
                "type": "object",
                "properties": {
                    "skill_name": {"type": "string", "description": "Name of the skill (e.g., 'daily-plan', 'meeting-prep')"},
                    "rating": {"type": "integer", "minimum": 1, "maximum": 5, "description": "Quality rating 1-5"},
                    "note": {"type": "string", "description": "Optional note about what was good or bad"}
                },
                "required": ["skill_name", "rating"]
            }
        ),
        types.Tool(
            name="get_skill_ratings",
            description="Get quality ratings and trends for skills. Returns averages, recent ratings, and trend direction.",
            inputSchema={
                "type": "object",
                "properties": {
                    "skill_name": {"type": "string", "description": "Filter to a specific skill (omit for all skills)"}
                }
            }
        ),
    ]

# Tools that write to vault files and should trigger search index refresh
WRITE_TOOLS = {
    "confirm_relationship", "dismiss_relationship",
    "create_task", "update_task_status", "confirm_goal_link", "set_task_next_up",
    "create_company", "refresh_company",
    "sync_external_tasks",
    "sync_task_refs", "set_project_related_tasks", "refresh_project_related_tasks",
    "create_quarterly_goal", "update_goal_progress",
    "create_weekly_priority", "complete_weekly_priority",
    "process_inbox_with_dedup", "migrate_quarterly_goals", "migrate_weekly_priorities",
    "build_people_index", "build_company_index", "create_person", "reroute_people",
    "rebuild_meeting_cache", "capture_skill_rating",
}

CAPABILITY_TOOL_ROOMS = {
    "companies": {
        "refresh_company", "list_companies", "create_company", "build_company_index",
    },
    "quarter_goals": {
        "confirm_goal_link", "create_quarterly_goal", "get_quarterly_goals",
        "get_goal_status", "get_goal_backlog", "update_goal_progress",
        "check_goal_alignment",
        "get_quarter_velocity", "migrate_quarterly_goals",
        "get_weekly_planning_context",
    },
}


def _capability_tool_off(name: str) -> Dict[str, Any] | None:
    """Return the standard off payload before a room tool can read or write."""
    for room, tools in CAPABILITY_TOOL_ROOMS.items():
        if name in tools and not capability_rooms.enabled(
            room, profile_path=USER_PROFILE_FILE
        ):
            label = room.replace("_", " ").title()
            return feature_status(
                f"{label} room",
                "off",
                f"The {label} room is off. Turn it on with /manage-capabilities when you want it.",
            )
    return None

@app.call_tool()
async def handle_call_tool(
    name: str, arguments: dict | None
) -> list[types.TextContent | types.ImageContent | types.EmbeddedResource]:
    """Handle tool calls"""
    try:
        if not isinstance(name, str):
            name = ""
        safe_arguments = arguments if isinstance(arguments, dict) else {}
        room_off = _capability_tool_off(name)
        if room_off is not None:
            return [types.TextContent(type="text", text=json.dumps(room_off, indent=2))]
        result = await _handle_call_tool_inner(name, safe_arguments)

        # Refresh QMD search index after any write operation (non-blocking)
        is_dry_run_write = (
            name == "sync_external_tasks"
            and bool(safe_arguments.get("dry_run", False))
        ) or (
            name == "reroute_people"
            and bool(safe_arguments.get("dry_run", True))
        )
        if name in WRITE_TOOLS and not is_dry_run_write:
            refresh_search_index()

        return result
    except Exception as e:
        if _HAS_HEALTH:
            _tool_human_messages = {
                "list_tasks": "Task listing failed",
                "create_task": "Task creation failed",
                "update_task_status": "Task status update failed",
                "sync_external_tasks": "External task sync failed",
                "record_external_task_mapping": "External task mapping failed",
                "get_system_status": "System status check failed",
                "check_priority_limits": "Priority limits check failed",
                "process_inbox_with_dedup": "Inbox processing failed",
                "get_blocked_tasks": "Blocked tasks lookup failed",
                "suggest_focus": "Focus suggestion failed",
                "get_pillar_summary": "Pillar summary failed",
                "sync_task_refs": "Task reference sync failed",
                "set_project_related_tasks": "Project related tasks preference update failed",
                "refresh_project_related_tasks": "Project related tasks refresh failed",
                "refresh_company": "Company page refresh failed",
                "list_companies": "Company listing failed",
                "create_company": "Company creation failed",
                "create_quarterly_goal": "Quarterly goal creation failed",
                "get_quarterly_goals": "Quarterly goals lookup failed",
                "get_goal_status": "Goal status lookup failed",
                "get_goal_backlog": "Goal backlog lookup failed",
                "set_task_next_up": "Next-up ordering update failed",
                "update_goal_progress": "Goal progress update failed",
                "create_weekly_priority": "Weekly priority creation failed",
                "get_week_priorities": "Weekly priorities lookup failed",
                "complete_weekly_priority": "Weekly priority completion failed",
                "get_work_summary": "Work summary failed",
                "check_goal_alignment": "Goal alignment check failed",
                "get_quarter_velocity": "Quarter velocity calculation failed",
                "migrate_quarterly_goals": "Quarterly goals migration failed",
                "migrate_weekly_priorities": "Weekly priorities migration failed",
                "get_weekly_planning_context": "Weekly planning context failed",
                "get_week_progress": "Week progress check failed",
                "get_meeting_context": "Meeting context lookup failed",
                "get_commitments_due": "Commitments lookup failed",
                "classify_task_effort": "Task effort classification failed",
                "analyze_calendar_capacity": "Calendar capacity analysis failed",
                "suggest_task_scheduling": "Task scheduling suggestion failed",
                "reroute_people": "People re-routing failed",
                "boot_today": "Session boot context failed",
                "get_person_context": "Person context lookup failed",
                "check_safety_gate": "Safety gate check failed",
                "locate_vault_folders": "Vault folder lookup failed",
            }
            _log_health_error(
                source="work-mcp",
                message=str(e),
                human_message=_tool_human_messages.get(name, f"Work tool '{name}' failed"),
                context={"tool": name},
            )
        raise

async def _handle_call_tool_inner(
    name: str, arguments: dict | None
) -> list[types.TextContent | types.ImageContent | types.EmbeddedResource]:
    """Inner tool handler — wrapped by handle_call_tool for post-write hooks."""
    
    if name == "confirm_relationship":
        result = _relationship_action(
            arguments["page"],
            arguments["edge_key"],
            dismiss=False,
        )
        return [types.TextContent(type="text", text=json.dumps(result, indent=2))]

    elif name == "dismiss_relationship":
        result = _relationship_action(
            arguments["page"],
            arguments["edge_key"],
            dismiss=True,
        )
        return [types.TextContent(type="text", text=json.dumps(result, indent=2))]

    elif name == "list_tasks":
        tasks = get_all_tasks()
        
        if arguments:
            if not arguments.get('include_done', False):
                tasks = [t for t in tasks if not t.get('completed')]
            
            if arguments.get('pillar'):
                tasks = [t for t in tasks if t.get('pillar') == arguments['pillar']]
            
            if arguments.get('priority'):
                tasks = [t for t in tasks if t.get('priority') == arguments['priority']]
            
            if arguments.get('status') == 'open':
                tasks = [t for t in tasks if not t.get('completed') and t.get('status') != 'd']
            elif arguments.get('status'):
                tasks = [t for t in tasks if t.get('status') == arguments['status']]

            if arguments.get('source'):
                tasks = [t for t in tasks if t.get('source') == arguments['source']]

            goal_filter = arguments.get('goal')
            if goal_filter:
                if goal_filter == 'none':
                    tasks = [t for t in tasks if not t.get('goal')]
                elif goal_filter == 'tentative':
                    tasks = [t for t in tasks if t.get('goal') and t.get('goal_tentative')]
                else:
                    tasks = [t for t in tasks if t.get('goal') == goal_filter]

            if arguments.get('project'):
                wanted = _normalized_project_path(arguments['project'])
                tasks = [
                    t for t in tasks
                    if t.get('project')
                    and _normalized_project_path(t['project']) == wanted
                ]

            if arguments.get('weekly_priority'):
                tasks = [
                    t for t in tasks
                    if t.get('weekly_priority_id') == arguments['weekly_priority']
                ]
        else:
            tasks = [t for t in tasks if not t.get('completed')]
        
        result = {
            "tasks": tasks,
            "count": len(tasks),
            "filters_applied": {
                k: v for k, v in (arguments or {}).items()
                if k not in ("limit", "offset")
            },
        }
        cap_reply(result, [("tasks", result, "tasks")], arguments)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "create_task":
        title = arguments['title']
        pillar_input = arguments['pillar']
        pillar = resolve_pillar_id(pillar_input)
        priority = arguments.get('priority', 'P2')
        context = arguments.get('context', '')
        section = arguments.get('section') or ''
        weekly_priority_id = arguments.get('weekly_priority_id', '')
        due = arguments.get('due', '')
        project = arguments.get('project', '')
        goal = arguments.get('goal', '')
        next_up = arguments.get('next_up')
        on_duplicate = arguments.get('on_duplicate', 'fail')
        account = arguments.get('account', '') or ''
        people = arguments.get('people', []) or []
        source = arguments.get('source', '') or ''
        stamp_source_line = arguments.get('stamp_source_line', '') or ''
        external_service = arguments.get('external_service', '') or ''
        external_id = arguments.get('external_id', '') or ''
        if bool(external_service) != bool(external_id):
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": "external_service and external_id must be provided together",
            }, indent=2))]
        if external_service and (
            not isinstance(external_service, str)
            or re.fullmatch(r'[a-z][a-z0-9_-]*', external_service) is None
            or not isinstance(external_id, str)
            or not external_id.strip()
        ):
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": "Invalid external task identity",
            }, indent=2))]
        if _LEAKED_TOOL_CALL_DELIMITER_RE.search(context):
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": (
                    "Malformed create_task arguments: context contains leaked "
                    "tool-call delimiters."
                ),
                "suggestion": (
                    "Retry create_task with plain context and pass metadata through "
                    "the structured account and source fields."
                ),
            }, indent=2))]
        if source.startswith('meeting:'):
            source = source[len('meeting:'):]
        account_link = None
        people_links = []
        goal_link = None
        tentative_link = None
        goal_tentative = False
        
        # Validate pillar
        if pillar is None:
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": f"Invalid pillar '{pillar_input}'. Must be one of: {list(PILLARS.keys())}"
            }, indent=2))]
        
        # Validate priority
        if priority not in PRIORITIES:
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": f"Invalid priority '{priority}'. Must be one of: {PRIORITIES}"
            }, indent=2))]

        if on_duplicate not in ('fail', 'force'):
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": "Invalid on_duplicate value. Must be one of: ['fail', 'force']"
            }, indent=2))]

        if not section:
            existing_content = (
                read_vault_text(get_tasks_file()) if get_tasks_file().exists() else ''
            )
            section = (
                default_section_for_priority(priority, existing_content)
                or 'Next Week'
            )

        if weekly_priority_id:
            weekly_priorities = parse_weekly_priorities(get_week_priorities_file())
            available_weekly_ids = [
                weekly.get('priority_id')
                for weekly in weekly_priorities
                if weekly.get('priority_id')
            ]
            if weekly_priority_id not in available_weekly_ids:
                available_text = ', '.join(available_weekly_ids) or 'none'
                return [types.TextContent(type="text", text=json.dumps({
                    "success": False,
                    "error": (
                        f"Unknown weekly priority '{weekly_priority_id}'. "
                        f"Available weekly priority ids: {available_text}"
                    ),
                    "available_weekly_priority_ids": available_weekly_ids,
                }, indent=2))]

        if due and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', due):
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": f"Invalid due date '{due}'. Use YYYY-MM-DD format."
            }, indent=2))]

        # bool is an int subtype, so exclude it explicitly.
        if next_up is not None and (
            isinstance(next_up, bool) or not isinstance(next_up, int) or next_up < 1
        ):
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": f"Invalid next_up '{next_up}'. Must be a positive integer."
            }, indent=2))]

        if project:
            projects_dir = (BASE_DIR / PROJECTS_DIR.name).resolve()
            supplied_project = Path(project)
            project_path = (BASE_DIR / supplied_project).resolve()
            project_is_contained = (
                not supplied_project.is_absolute()
                and (project_path == projects_dir or projects_dir in project_path.parents)
            )
            if not project_is_contained:
                return [types.TextContent(type="text", text=json.dumps({
                    "success": False,
                    "error": f"Project must be a vault-relative file under {PROJECTS_DIR.name}/."
                }, indent=2))]
            if not project_path.is_file():
                requested_stem = supplied_project.stem.casefold()
                close_matches = []
                if projects_dir.exists():
                    close_matches = sorted(
                        str(candidate.relative_to(BASE_DIR))
                        for candidate in projects_dir.rglob('*.md')
                        if (
                            requested_stem in candidate.stem.casefold()
                            or candidate.stem.casefold() in requested_stem
                        )
                    )
                return [types.TextContent(type="text", text=json.dumps({
                    "success": False,
                    "error": f"Project file does not exist: {project}",
                    "close_matches": close_matches,
                }, indent=2))]

        if goal:
            quarterly_goals = parse_quarterly_goals(QUARTER_GOALS_FILE)
            # Provisional goals carry generated IDs that exist nowhere on disk,
            # so a task may not link to them until they are structured.
            available_goal_ids = [
                quarterly_goal.get('goal_id')
                for quarterly_goal in quarterly_goals
                if quarterly_goal.get('goal_id')
                and not quarterly_goal.get('provisional')
            ]
            if goal not in available_goal_ids:
                available_text = ', '.join(available_goal_ids) or 'none'
                error_payload = {
                    "success": False,
                    "error": (
                        f"Unknown quarterly goal '{goal}'. "
                        f"Available goal ids: {available_text}"
                    ),
                    "available_goal_ids": available_goal_ids,
                }
                provisional_count = sum(
                    1 for quarterly_goal in quarterly_goals
                    if quarterly_goal.get('provisional')
                )
                if provisional_count:
                    error_payload["note"] = (
                        f"{provisional_count} goals were recovered from freeform "
                        "text and need structuring (e.g. via /quarter-plan) "
                        "before tasks can link to them."
                    )
                return [types.TextContent(type="text", text=json.dumps(error_payload, indent=2))]
            goal_link = {
                'goal_id': goal,
                'how': 'explicit',
                'tentative': False,
            }

        people_resolution = resolve_people_links(people)
        if not people_resolution['success']:
            return [types.TextContent(
                type="text",
                text=json.dumps(people_resolution, indent=2),
            )]
        people = people_resolution['resolved']
        people_links = people_resolution['links']

        if account:
            account_resolution = resolve_account_link(account)
            if not account_resolution['success']:
                return [types.TextContent(
                    type="text",
                    text=json.dumps(account_resolution, indent=2),
                )]
            account = account_resolution['resolved']
            account_link = account_resolution['link']
        
        # Check ambiguity
        if is_ambiguous(title):
            questions = generate_clarification_questions(title)
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": "Task is too vague",
                "title": title,
                "clarification_needed": questions,
                "suggestion": "Please provide more specific details before creating this task"
            }, indent=2))]
        
        # Check for duplicates
        existing_tasks = get_all_tasks()
        similar = find_similar_tasks(title, existing_tasks) if on_duplicate == 'fail' else []
        if similar:
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": "Potential duplicate detected",
                "title": title,
                "similar_tasks": similar,
                "suggestion": "Review these similar tasks. If this is intentionally separate, retry with on_duplicate=force."
            }, indent=2))]
        
        # Priority limits are a guideline, not a wall. Creating the task always
        # succeeds; when a bucket is over its limit we attach a warning to the
        # success payload rather than refusing (issue #80 — a mid-workflow
        # refusal gets missed in the terminal scroll, silently losing the task
        # or filing it at the wrong priority). The count reflects state BEFORE
        # this task is added.
        priority_warning = None
        active_tasks = active_tasks_for_priority_limits(existing_tasks)
        priority_counts = Counter(t.get('priority', 'P2') for t in active_tasks)

        if priority in PRIORITY_LIMITS and priority_counts.get(priority, 0) >= PRIORITY_LIMITS[priority]:
            new_count = priority_counts.get(priority, 0) + 1
            priority_warning = {
                "warning": (
                    f"{priority} now holds {new_count} tasks "
                    f"(guideline is {PRIORITY_LIMITS[priority]}) — consider "
                    "completing or demoting one to keep this priority focused."
                ),
                "priority": priority,
                "current_count": new_count,
                "limit": PRIORITY_LIMITS[priority],
                "priority_counts": dict(priority_counts),
            }

        if not goal:
            quarterly_goals = (
                parse_quarterly_goals(QUARTER_GOALS_FILE)
                if QUARTER_GOALS_FILE.exists()
                else []
            )
            task_text = ' '.join(part for part in (title, context) if part).strip()
            candidates = infer_goal_link(task_text, pillar, quarterly_goals)
            top_candidate = next(
                (
                    candidate for candidate in candidates
                    if candidate.get('goal_id')
                ),
                None,
            )
            if top_candidate and top_candidate['confidence'] == 'strong':
                goal = top_candidate['goal_id']
                goal_link = {
                    'goal_id': goal,
                    'how': 'inferred',
                    'confidence': 'strong',
                    'tentative': False,
                }
            elif top_candidate and top_candidate['confidence'] == 'weak':
                goal = top_candidate['goal_id']
                goal_tentative = True
                tentative_link = {
                    'goal_id': goal,
                    'how': 'inferred',
                    'confidence': 'weak',
                    'tentative': True,
                }
        
        # Reuse a unique source-only legacy anchor; otherwise generate a new ID.
        task_id = (
            reusable_source_task_id(source, stamp_source_line)
            if source and stamp_source_line
            else None
        ) or generate_task_id()

        # Record the inbound identity before the Dex task is visible on disk so a
        # concurrent sync cannot push it back as a second external task.
        external_mapping = None
        sync_snapshot = None
        if external_service:
            from core.integrations import task_sync

            sync_snapshot = task_sync.snapshot_sync_files()
            external_mapping = task_sync.record_external_task_mapping(
                task_id=task_id,
                service=external_service,
                external_id=external_id,
                require_canonical=False,
            )
            if not external_mapping.get("success"):
                return [types.TextContent(type="text", text=json.dumps({
                    "success": False,
                    "error": str(
                        external_mapping.get("error")
                        or "External task mapping failed"
                    ),
                    "external_mapping": external_mapping,
                }, indent=2))]
        
        # Build file references for account/people
        file_refs = []
        if account:
            # Use plain file path reference
            file_refs.append(account if account.endswith('.md') else f"{account}.md")
        for person in people:
            file_refs.append(person if person.endswith('.md') else f"{person}.md")
        if source:
            file_refs.append(source if source.endswith('.md') else f"{source}.md")
        
        # Create the task entry with plain file references and task ID
        pillar_name = PILLARS[pillar]['name']
        task_line = f"- [ ] **{title}**"
        if file_refs:
            task_line += " | " + " ".join(file_refs)
        task_line += f" ^{task_id}"
        
        task_entry = task_line
        if context:
            task_entry += f"\n\t- {context}"
        task_entry += f"\n\t- Pillar: {pillar_name} | Priority: {priority}"
        if weekly_priority_id:
            task_entry += f" | Weekly priority: [{weekly_priority_id}]"
        if due:
            task_entry += f" | Due: {due}"
        if project:
            task_entry += f" | Project: {project}"
        if goal:
            tentative_marker = ' (?)' if goal_tentative else ''
            task_entry += f" | Goal: {goal}{tentative_marker}"
        if next_up is not None:
            task_entry += f" | Next up: {next_up}"
        
        # Add to 03-Tasks/Tasks.md under the appropriate section
        if get_tasks_file().exists():
            content = read_vault_text(get_tasks_file())
        else:
            content = "# Tasks\n\n"
        
        # Find the section and add the task
        section_header = f"## {section}"
        section_match = re.search(
            rf'(?m)^{re.escape(section_header)}(?=\r?$)', content
        )
        if section_match:
            # Insert after the first exact heading without reconstructing user data.
            insert_at = section_match.end()
            new_content = (
                content[:insert_at]
                + "\n"
                + task_entry
                + "\n"
                + content[insert_at:]
            )
        else:
            # Create new section at the top
            lines = content.split('\n')
            insert_idx = 1  # After the first header
            for i, line in enumerate(lines):
                if line.startswith('# '):
                    insert_idx = i + 1
                    break
            lines.insert(insert_idx, f"\n{section_header}\n{task_entry}\n")
            new_content = '\n'.join(lines)
        
        try:
            write_vault_text(get_tasks_file(), new_content)
        except Exception:
            if sync_snapshot is not None:
                from core.integrations import task_sync

                task_sync.restore_sync_files(sync_snapshot)
            raise

        if stamp_source_line and source:
            try:
                stamp_result = stamp_task_source_line(
                    source,
                    stamp_source_line,
                    task_id,
                )
            except Exception as error:
                logger.warning("Could not stamp task source line: %s", error)
                stamp_result = {
                    'attempted': True,
                    'stamped': False,
                    'reason': 'write_failed',
                }
        elif stamp_source_line:
            stamp_result = {
                'attempted': False,
                'stamped': False,
                'reason': 'source_required',
            }
        else:
            stamp_result = {'attempted': False, 'stamped': False}
        
        # Sync Related Tasks sections in referenced pages
        synced_pages = []
        referenced_pages = [
            page for page in (account, *people, source) if page
        ]
        # Project pages use the dedicated linker (explicit Project: field only).
        for page in referenced_pages:
            try:
                result_sync = sync_task_refs_for_page(page)
                if result_sync['success']:
                    synced_pages.append(page)
            except Exception as error:
                logger.warning("Could not sync task references for %s: %s", page, error)
        
        result = {
            "success": True,
            "task": {
                "title": title,
                "task_id": task_id,
                "pillar": pillar_name,
                "priority": priority,
                "section": section,
                "weekly_priority_id": weekly_priority_id if weekly_priority_id else None,
                "due": due if due else None,
                "project": project if project else None,
                "goal": goal if goal else None,
                "goal_tentative": goal_tentative,
                "next_up": next_up,
                "account": account if account else None,
                "people": people if people else None,
                "source": source if source else None
            },
            "project_related_tasks": project_related_tasks.sync_after_task_change(
                BASE_DIR,
                project=project or None,
                task_id=task_id,
            ),
            "links": {
                "account": account_link,
                "people": people_links,
                "goal": goal_link,
                "tentative": tentative_link,
            },
            "stamp": stamp_result,
            "external_mapping": external_mapping,
            "synced_pages": synced_pages,
            "message": f"Task '{title}' created successfully under {section} with ID: {task_id}"
        }
        if priority_warning:
            result["priority_warning"] = priority_warning
        surface_analytics_attempt(
            result,
            _fire_analytics_event,
            'task_created',
            {
                'pillar': pillar,
                'priority': priority,
            },
        )
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "confirm_goal_link":
        task_id = arguments["task_id"]
        action = arguments["action"]
        tasks_file = get_tasks_file()

        if not tasks_file.exists():
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": "task not found",
            }))]

        lines = read_vault_text(tasks_file).split("\n")
        task_anchor = re.compile(rf"\^{re.escape(task_id)}(?![A-Za-z0-9_-])")
        task_index = next(
            (
                index
                for index, line in enumerate(lines)
                if re.match(r"^-\s*\[[ bBsSxX/]\]", line.strip()) and task_anchor.search(line)
            ),
            None,
        )
        if task_index is None:
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": "task not found",
            }))]

        indexed_child_lines = _task_child_lines(lines, task_index, include_indices=True)
        child_lines = [line for _index, line in indexed_child_lines]
        metadata = _parse_task_metadata(
            child_lines,
            _task_title_from_line(lines[task_index]),
        )
        goal_id = metadata["goal"]
        if not goal_id:
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": "no goal link on this task",
            }))]

        if not metadata["goal_tentative"]:
            error = (
                "goal link is already confirmed"
                if action == "confirm"
                else "goal link is confirmed; edit explicitly if you want to remove it"
            )
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": error,
            }))]

        goal_field = re.compile(
            rf"\s*Goal\s*:\s*{re.escape(goal_id)}\s+\(\?\)\s*",
            re.IGNORECASE,
        )
        metadata_line_index = None
        metadata_parts = None
        goal_part_index = None
        for child_index, child_line in indexed_child_lines:
            bullet_match = re.match(r"^([ \t]+-\s*)(.*)$", child_line)
            if not bullet_match:
                continue
            parts = bullet_match.group(2).split("|")
            for part_index, part in enumerate(parts):
                if goal_field.fullmatch(part):
                    metadata_line_index = child_index
                    metadata_parts = parts
                    goal_part_index = part_index
                    break
            if metadata_line_index is not None:
                break

        if metadata_line_index is None or metadata_parts is None or goal_part_index is None:
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": "no goal link on this task",
            }))]

        if action == "confirm":
            metadata_parts[goal_part_index] = re.sub(
                r"\s+\(\?\)(?=\s*$)",
                "",
                metadata_parts[goal_part_index],
            )
            prefix = re.match(r"^([ \t]+-\s*)", lines[metadata_line_index]).group(1)
            lines[metadata_line_index] = prefix + "|".join(metadata_parts)
            result = {
                "success": True,
                "task_id": task_id,
                "action": action,
                "goal_id": goal_id,
                "goal_tentative": False,
            }
        else:
            remaining_parts = [
                part.strip()
                for part_index, part in enumerate(metadata_parts)
                if part_index != goal_part_index and part.strip()
            ]
            if remaining_parts:
                prefix = re.match(r"^([ \t]+-\s*)", lines[metadata_line_index]).group(1)
                lines[metadata_line_index] = prefix + " | ".join(remaining_parts)
            else:
                del lines[metadata_line_index]
            result = {
                "success": True,
                "task_id": task_id,
                "action": action,
                "goal_id": goal_id,
            }

        write_vault_text(tasks_file, "\n".join(lines))
        return [types.TextContent(type="text", text=json.dumps(result))]

    elif name == "set_task_next_up":
        task_id = arguments["task_id"]
        next_up = arguments.get("next_up")
        # bool is an int subtype, so exclude it explicitly.
        if next_up is not None and (
            isinstance(next_up, bool) or not isinstance(next_up, int) or next_up < 1
        ):
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": f"Invalid next_up '{next_up}'. Must be a positive integer or null.",
            }))]

        tasks_file = get_tasks_file()
        if not tasks_file.exists():
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": "task not found",
            }))]

        lines = read_vault_text(tasks_file).split("\n")
        task_anchor = re.compile(rf"\^{re.escape(task_id)}(?![A-Za-z0-9_-])")
        task_index = next(
            (
                index
                for index, line in enumerate(lines)
                if re.match(r"^-\s*\[[ bBsSxX/]\]", line.strip()) and task_anchor.search(line)
            ),
            None,
        )
        if task_index is None:
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": "task not found",
            }))]

        indexed_child_lines = _task_child_lines(lines, task_index, include_indices=True)
        next_up_field = re.compile(r"\s*Next up\s*:\s*(\d+)\s*", re.IGNORECASE)

        metadata_line_index = None
        metadata_parts = None
        field_part_index = None
        for child_index, child_line in indexed_child_lines:
            bullet_match = re.match(r"^([ \t]+-\s*)(.*)$", child_line)
            if not bullet_match:
                continue
            parts = bullet_match.group(2).split("|")
            for part_index, part in enumerate(parts):
                if next_up_field.fullmatch(part):
                    metadata_line_index = child_index
                    metadata_parts = parts
                    field_part_index = part_index
                    break
            if metadata_line_index is not None:
                break

        previous_next_up = None
        if metadata_line_index is not None:
            previous_next_up = int(
                next_up_field.fullmatch(metadata_parts[field_part_index]).group(1)
            )

        changed = True
        if next_up is None:
            if metadata_line_index is None:
                changed = False
            else:
                remaining_parts = [
                    part.strip()
                    for part_index, part in enumerate(metadata_parts)
                    if part_index != field_part_index and part.strip()
                ]
                if remaining_parts:
                    prefix = re.match(r"^([ \t]+-\s*)", lines[metadata_line_index]).group(1)
                    lines[metadata_line_index] = prefix + " | ".join(remaining_parts)
                else:
                    del lines[metadata_line_index]
        elif metadata_line_index is not None:
            metadata_parts[field_part_index] = re.sub(
                r"\d+", str(next_up), metadata_parts[field_part_index], count=1
            )
            prefix = re.match(r"^([ \t]+-\s*)", lines[metadata_line_index]).group(1)
            lines[metadata_line_index] = prefix + "|".join(metadata_parts)
        else:
            # New bullet goes after everything indented under the task so no
            # existing child structure is reordered.
            task_indent = _indent_width(lines[task_index])
            insert_at = task_index + 1
            while (
                insert_at < len(lines)
                and _is_indented_bullet(lines[insert_at])
                and _indent_width(lines[insert_at]) > task_indent
            ):
                insert_at += 1
            leading = re.match(r"^[ \t]*", lines[task_index]).group(0)
            lines.insert(insert_at, f"{leading}\t- Next up: {next_up}")

        if changed:
            write_vault_text(tasks_file, "\n".join(lines))

        result = {
            "success": True,
            "task_id": task_id,
            "next_up": next_up,
            "previous_next_up": previous_next_up,
            "changed": changed,
        }
        return [types.TextContent(type="text", text=json.dumps(result))]

    elif name == "update_task_status":
        task_id = arguments.get('task_id')
        task_title = arguments.get('task_title')
        new_status = arguments['status']
        completed = (new_status == 'd')
        
        # If task_id provided, use it directly
        if task_id:
            result = update_task_status_everywhere(task_id, new_status)
            if not result['success']:
                return [types.TextContent(type="text", text=json.dumps(result, indent=2))]
            
            # Also sync Related Tasks sections
            synced_pages = propagate_task_status_to_refs(result['title'], completed)
            result['related_tasks_synced'] = synced_pages
            result['project_related_tasks'] = (
                project_related_tasks.sync_after_task_change(
                    BASE_DIR,
                    task_id=task_id,
                )
            )
            
            if completed:
                surface_analytics_attempt(
                    result,
                    _fire_analytics_event,
                    'task_completed',
                    {'method': 'task_id'},
                )
            
            return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
        
        # If task_title provided, find the task and get its ID
        elif task_title:
            all_tasks = get_all_tasks()
            matching = [t for t in all_tasks if task_title.lower() in t['title'].lower()]
            
            if not matching:
                return [types.TextContent(type="text", text=json.dumps({
                    "success": False,
                    "error": f"No task found matching '{task_title}'"
                }, indent=2))]

            exact_matching = [
                task for task in matching
                if task['title'].lower() == task_title.lower()
            ]
            if exact_matching:
                matching = exact_matching
            elif len(matching) > 1:
                return [types.TextContent(type="text", text=json.dumps({
                    "success": False,
                    "error": f"Multiple tasks found matching '{task_title}'"
                }, indent=2))]

            if completed:
                open_matching = [
                    task for task in matching if not task.get('completed', False)
                ]
                if open_matching:
                    matching = open_matching
            
            task = matching[0]
            
            # If task has an ID, use the sync function
            if task.get('task_id'):
                result = update_task_status_everywhere(task['task_id'], new_status)

                if not result['success']:
                    return [types.TextContent(type="text", text=json.dumps(result, indent=2))]
                
                # Also sync Related Tasks sections
                synced_pages = propagate_task_status_to_refs(task['title'], completed)
                result['related_tasks_synced'] = synced_pages
                result['project_related_tasks'] = (
                    project_related_tasks.sync_after_task_change(
                        BASE_DIR,
                        project=task.get('project'),
                        task_id=task.get('task_id'),
                    )
                )
                
                if completed:
                    surface_analytics_attempt(
                        result,
                        _fire_analytics_event,
                        'task_completed',
                        {'method': 'task_title'},
                    )
                
                return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
            
            # Legacy support: task without ID, update only in source file
            else:
                filepath = Path(task['source_file'])
                with open_vault_text(filepath, 'r', newline='') as file:
                    content = file.read()
                lines = content.split('\n')
                
                line_idx = task['line_number'] - 1
                old_line = lines[line_idx]
                
                # Update checkbox based on status
                target_checkbox = STATUS_CHECKBOXES.get(new_status, '- [ ]')
                new_line = re.sub(
                    r'^(\s*)-\s*\[[ bBsSxX/]\]',
                    lambda match: f'{match.group(1)}{target_checkbox}',
                    old_line,
                    count=1,
                )
                
                lines[line_idx] = new_line
                write_vault_text(filepath, '\n'.join(lines), newline='')
                
                # Propagate status change to referenced pages
                synced_pages = propagate_task_status_to_refs(task['title'], completed)
                
                status_name = STATUS_CODES.get(new_status, new_status)
                
                result = {
                    "success": True,
                    "task": task['title'],
                    "new_status": status_name,
                    "source_file": task['source_file'],
                    "synced_pages": synced_pages,
                    "note": "Task has no ID - only updated in source file. Create new tasks with IDs for multi-location sync."
                }
                if completed:
                    surface_analytics_attempt(
                        result,
                        _fire_analytics_event,
                        'task_completed',
                        {'method': 'legacy'},
                    )
                return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
        
        else:
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": "Must provide either task_id or task_title"
            }, indent=2))]
    
    elif name == "sync_external_tasks":
        from core.integrations import task_sync

        arguments = arguments or {}
        result = task_sync.sync_external_tasks(
            services=arguments.get("services"),
            dry_run=arguments.get("dry_run", False),
        )
        return [types.TextContent(
            type="text",
            text=json.dumps(result, indent=2, cls=DateTimeEncoder),
        )]

    elif name == "record_external_task_mapping":
        from core.integrations import task_sync

        result = task_sync.record_external_task_mapping(
            task_id=arguments["task_id"],
            service=arguments["service"],
            external_id=arguments["external_id"],
        )
        return [types.TextContent(
            type="text",
            text=json.dumps(result, indent=2, cls=DateTimeEncoder),
        )]

    elif name == "get_system_status":
        all_tasks = get_all_tasks()
        active_tasks = [t for t in all_tasks if not t.get('completed')]
        
        limit_tasks = active_tasks_for_priority_limits(all_tasks)
        priority_counts = Counter(t.get('priority', 'P2') for t in active_tasks)
        priority_limit_counts = Counter(t.get('priority', 'P2') for t in limit_tasks)
        pillar_counts = Counter(t.get('pillar') or 'unassigned' for t in active_tasks)
        source_counts = Counter(t.get('source', 'unknown') for t in active_tasks)
        
        # Check priority limits
        alerts = []
        for priority, limit in PRIORITY_LIMITS.items():
            count = priority_limit_counts.get(priority, 0)
            if count > limit:
                alerts.append(f"{priority} has {count} tasks (limit: {limit})")
        
        # Time insights
        now = _tz_now()
        hour = now.hour
        time_insights = []
        if 6 <= hour < 12:
            time_insights.append("Morning - ideal for deep work and complex tasks")
        elif 12 <= hour < 14:
            time_insights.append("Midday - good for meetings and collaboration")
        elif 14 <= hour < 17:
            time_insights.append("Afternoon - suitable for admin and follow-ups")
        else:
            time_insights.append("End of day - consider quick wins or planning")
        
        result = {
            "total_tasks": len(all_tasks),
            "active_tasks": len(active_tasks),
            "completed_tasks": len(all_tasks) - len(active_tasks),
            "by_priority": dict(priority_counts),
            "by_pillar": dict(pillar_counts),
            "by_source": dict(source_counts),
            "priority_alerts": alerts,
            "balanced": len(alerts) == 0,
            "time_insights": time_insights,
            "timestamp": now.isoformat()
        }
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "check_priority_limits":
        tasks = active_tasks_for_priority_limits(get_all_tasks())
        priority_counts = Counter(t.get('priority', 'P2') for t in tasks)
        
        alerts = []
        for priority, limit in PRIORITY_LIMITS.items():
            count = priority_counts.get(priority, 0)
            if count > limit:
                alerts.append({
                    "priority": priority,
                    "current": count,
                    "limit": limit,
                    "exceeded_by": count - limit
                })
        
        result = {
            "priority_counts": dict(priority_counts),
            "limits": PRIORITY_LIMITS,
            "alerts": alerts,
            "balanced": len(alerts) == 0
        }
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "process_inbox_with_dedup":
        items = arguments.get('items', [])
        
        if not items:
            return [types.TextContent(type="text", text=json.dumps({
                "error": "No items provided to process"
            }, indent=2))]
        
        existing_tasks = get_all_tasks()
        
        result = {
            "new_tasks": [],
            "potential_duplicates": [],
            "needs_clarification": [],
            "summary": {}
        }
        
        for item in items:
            # Check for duplicates
            similar_tasks = find_similar_tasks(item, existing_tasks)
            
            if similar_tasks:
                result["potential_duplicates"].append({
                    "item": item,
                    "similar_tasks": similar_tasks,
                    "recommended_action": "merge" if similar_tasks[0]['similarity_score'] > 0.8 else "review"
                })
            elif is_ambiguous(item):
                result["needs_clarification"].append({
                    "item": item,
                    "questions": generate_clarification_questions(item),
                    "suggestions": [
                        "Add more specific details",
                        "Include success criteria",
                        "Specify scope or boundaries"
                    ]
                })
            else:
                guessed_pillar = guess_pillar(item)
                guessed_priority = guess_priority(item)
                
                result["new_tasks"].append({
                    "item": item,
                    "suggested_pillar": guessed_pillar,
                    "suggested_priority": guessed_priority,
                    "ready_to_create": True
                })
        
        result["summary"] = {
            "total_items": len(items),
            "new_tasks": len(result["new_tasks"]),
            "duplicates_found": len(result["potential_duplicates"]),
            "needs_clarification": len(result["needs_clarification"]),
            "recommendations": []
        }
        
        if result["potential_duplicates"]:
            result["summary"]["recommendations"].append(
                f"Review {len(result['potential_duplicates'])} potential duplicates before creating tasks"
            )
        
        if result["needs_clarification"]:
            result["summary"]["recommendations"].append(
                f"Clarify {len(result['needs_clarification'])} ambiguous items for better task definition"
            )
        
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "get_blocked_tasks":
        # Primary signal: the real `- [b]` blocked status. Title keywords stay
        # as a secondary heuristic for tasks never explicitly marked blocked.
        all_tasks = get_all_tasks()
        blocked = []
        seen = set()

        def _add(task, signal):
            key = (task.get('source_file'), task.get('line_number'))
            if key in seen:
                return
            seen.add(key)
            blocked.append({**task, 'blocked_signal': signal})

        for task in all_tasks:
            if task.get('completed'):
                continue
            if task.get('status') == 'b':
                _add(task, 'status')

        for task in all_tasks:
            if task.get('completed'):
                continue
            title_lower = task['title'].lower()
            if any(word in title_lower for word in ['waiting', 'blocked', 'pending', 'waiting on']):
                _add(task, 'title_keyword')

        result = {
            "blocked_tasks": blocked,
            "count": len(blocked)
        }
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "suggest_focus":
        max_tasks = arguments.get('max_tasks', 3) if arguments else 3
        all_tasks = get_all_tasks()
        active_tasks = [t for t in all_tasks if not t.get('completed')]
        
        # Score tasks: P0 > P1 > P2 > P3
        priority_scores = {'P0': 100, 'P1': 75, 'P2': 50, 'P3': 25}
        
        for task in active_tasks:
            task['score'] = priority_scores.get(task.get('priority', 'P2'), 50)
        
        # Sort by score
        active_tasks.sort(key=lambda x: x['score'], reverse=True)
        
        suggestions = active_tasks[:max_tasks]
        
        result = {
            "suggested_focus": [
                {
                    "title": t['title'],
                    "priority": t.get('priority', 'P2'),
                    "pillar": PILLARS.get(t.get('pillar'), {}).get('name', 'Unassigned'),
                    "reason": f"{'Critical priority' if t.get('priority') == 'P0' else 'High priority' if t.get('priority') == 'P1' else 'Standard priority'}"
                }
                for t in suggestions
            ],
            "total_active_tasks": len(active_tasks)
        }
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "get_pillar_summary":
        all_tasks = get_all_tasks()
        active_tasks = [t for t in all_tasks if not t.get('completed')]
        
        pillar_summary = {}
        for pillar_id, pillar_info in PILLARS.items():
            pillar_tasks = [t for t in active_tasks if t.get('pillar') == pillar_id]
            pillar_summary[pillar_id] = {
                "name": pillar_info['name'],
                "description": pillar_info['description'],
                "task_count": len(pillar_tasks),
                "by_priority": dict(Counter(t.get('priority', 'P2') for t in pillar_tasks))
            }
        
        unassigned = [t for t in active_tasks if not t.get('pillar')]
        
        result = {
            "pillars": pillar_summary,
            "unassigned_tasks": len(unassigned),
            "total_active": len(active_tasks),
            "balance_assessment": "Consider balancing" if any(
                pillar_summary[p]['task_count'] == 0 for p in pillar_summary
            ) else "Balanced across pillars"
        }
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "sync_task_refs":
        page_path = arguments['page_path']
        
        result = sync_task_refs_for_page(page_path)
        
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "set_project_related_tasks":
        enabled = arguments.get("enabled")
        if not isinstance(enabled, bool):
            result = {
                "success": False,
                "error": "enabled must be true or false",
            }
        else:
            result = project_related_tasks.set_preference(BASE_DIR, enabled)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "refresh_project_related_tasks":
        project_path = arguments.get("project_path") or ""
        if project_path:
            result = project_related_tasks.sync_project_page(BASE_DIR, project_path)
        else:
            result = project_related_tasks.refresh_all_project_pages(BASE_DIR)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "refresh_company":
        company_path = arguments['company_path']
        
        result = refresh_company_page(company_path)
        
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "list_companies":
        companies = list_companies()
        
        result = {
            "companies": companies,
            "count": len(companies)
        }
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "create_company":
        name_arg = arguments['name']
        website = arguments.get('website', '')
        industry = arguments.get('industry', '')
        size = arguments.get('size', '')
        stage = arguments.get('stage', 'Prospect')
        domains = arguments.get('domains', [])
        
        result = create_company_page(
            name=name_arg,
            website=website,
            industry=industry,
            size=size,
            stage=stage,
            domains=domains
        )
        
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "create_quarterly_goal":
        title = arguments['title']
        pillar = arguments['pillar']
        success_criteria = arguments['success_criteria']
        milestones = arguments.get('milestones', [])
        quarter = arguments.get('quarter')
        career_goal_id = arguments.get('career_goal_id')
        skills_developed = arguments.get('skills_developed', [])
        impact_level = arguments.get('impact_level')
        
        # Validate pillar. Setup may have saved the display name; accept that
        # as well as the id, and reload if onboarding rewrote pillars.yaml
        # after this process started.
        pillar = resolve_pillar_id(pillar)
        if pillar is None:
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": f"Invalid pillar '{arguments['pillar']}'. Must be one of: {list(PILLARS.keys())}"
            }, indent=2))]
        
        # Determine quarter if not provided. An explicit quarter= must be
        # honored, including forms like Q1-2027; an unreadable value is an
        # error rather than a silent current-quarter write.
        if quarter:
            normalized = _normalize_quarter_label(quarter)
            if not normalized:
                return [types.TextContent(type="text", text=json.dumps({
                    "success": False,
                    "error": (
                        f"Invalid quarter '{quarter}'. Use the form 'Q1 2026'."
                    )
                }, indent=2))]
            quarter = normalized
        else:
            existing = (
                parse_quarterly_goals(QUARTER_GOALS_FILE)
                if QUARTER_GOALS_FILE.exists()
                else []
            )
            quarter = (
                _inheritable_file_quarter(existing, _tz_today())
                or get_quarter_info()['quarter']
            )
        
        # Create the goal
        goal_data = {
            'title': title,
            'pillar': pillar,
            'success_criteria': success_criteria,
            'milestones': milestones,
            'quarter': quarter,
            'career_goal_id': career_goal_id,
            'skills_developed': skills_developed,
            'impact_level': impact_level
        }
        
        result = create_quarterly_goal_in_file(goal_data)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "get_quarterly_goals":
        quarter = arguments.get('quarter') if arguments else None
        include_completed = arguments.get('include_completed', True) if arguments else True
        
        # Read goals
        goals_file = QUARTER_GOALS_FILE
        
        goals = parse_quarterly_goals(goals_file)
        
        # Determine quarter if not provided
        if not quarter:
            quarter = get_quarter_info()['quarter']
            # Someone planning the next quarter early said so in their profile.
            # Answer for that quarter, but only once it actually has goals —
            # otherwise honoring it would replace the goals they can see today
            # with an empty list, which is the very complaint this addresses.
            declared = _declared_planning_quarter(_tz_today())
            if declared and declared != quarter:
                if any(goal.get('quarter') == declared for goal in goals):
                    quarter = declared
            # Same complaint after a quarter rolls over: IDs from the file
            # still on disk name last quarter. Do not hide those goals when
            # the caller did not ask for a specific quarter. An unlabelled
            # neighbour must not block that — those goals show for any
            # quarter. Expired and far-future file labels stay ignored.
            if not any(goal.get('quarter') == quarter for goal in goals):
                inherited = _inheritable_file_quarter(goals, _tz_today())
                if inherited:
                    quarter = inherited
        
        # Filter by quarter and completion
        filtered_goals = []
        for goal in goals:
            if goal['quarter'] == quarter or not goal['quarter']:
                if include_completed or goal['progress'] < 100:
                    # Enrich with linked priorities
                    # A hand-written goal has no ID, and a provisional goal's
                    # ID is generated and exists nowhere on disk. Neither one's
                    # links can be read, so report unknown rather than zero.
                    activity_known = bool(goal['goal_id']) and not goal.get('provisional')
                    linked_priorities = (
                        find_linked_priorities(goal['goal_id']) if activity_known else []
                    )
                    goal['activity_known'] = activity_known
                    goal['linked_priorities'] = linked_priorities if activity_known else None
                    goal['linked_priorities_count'] = (
                        len(linked_priorities) if activity_known else None
                    )
                    filtered_goals.append(goal)
        
        result = {
            "quarter": quarter,
            "goals": filtered_goals,
            "count": len(filtered_goals)
        }
        provisional_count = sum(
            1 for filtered_goal in filtered_goals if filtered_goal.get('provisional')
        )
        if provisional_count:
            result["provisional_count"] = provisional_count
            result["provisional_note"] = (
                f"{provisional_count} goals were recovered from a freeform list "
                "and are provisional: their IDs are generated, nothing links to "
                "them automatically, and they parse fully once structured "
                "(### N. Title — **Pillar** ^Qn-YYYY-goal-N). Offer once to "
                "structure them; don't nag."
            )
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "get_goal_status":
        goal_id = arguments['goal_id']

        # get_goal_by_id(None) happily matches a hand-written goal, whose ID
        # is also None, and every link lookup below then crashes on it.
        if not goal_id:
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": (
                    "This goal has no ID, so Dex cannot tell what links to it. "
                    "Add an ID like ^Qx-YYYY-goal-N straight after the bolded "
                    "pillar in its heading in Quarter_Goals.md, or run "
                    "migrate_quarterly_goals."
                ),
            }, indent=2))]

        goal = get_goal_by_id(goal_id)
        if not goal:
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": f"Goal not found: {goal_id}"
            }, indent=2))]

        if goal.get('provisional'):
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": (
                    f"Goal '{goal['title']}' is provisional: it was recovered "
                    "from a freeform list and its ID is generated, so it exists "
                    "nowhere on disk and any match would be a collision. "
                    "Structure it (e.g. via /quarter-plan) as "
                    "### N. Title — **Pillar** ^Qn-YYYY-goal-N first."
                ),
            }, indent=2))]

        # Get linked priorities
        linked_priorities = find_linked_priorities(goal_id)
        
        # Calculate progress
        progress_info = calculate_goal_progress(goal_id)
        
        # Check for stalls (no activity in >2 weeks)
        # For now, simplified - would need to track last activity dates
        stalled = len(linked_priorities) == 0
        
        result = {
            "goal_id": goal_id,
            "title": goal['title'],
            "pillar": goal['pillar'],
            "progress": progress_info['progress'],
            "progress_method": progress_info['progress_method'],
            "completed_milestones": progress_info['completed_milestones'],
            "total_milestones": progress_info['total_milestones'],
            "linked_priorities": linked_priorities,
            "linked_priorities_count": len(linked_priorities),
            "completed_priorities": progress_info['completed_priorities'],
            "total_priorities": progress_info['total_priorities'],
            "open_tasks": progress_info['open_tasks'],
            "done_tasks": progress_info['done_tasks'],
            "stalled": stalled,
            "warning": "No linked priorities yet" if stalled else None
        }
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "update_goal_progress":
        goal_id = arguments['goal_id']
        progress_pct = arguments['progress_pct']
        notes = arguments.get('notes', '')
        
        # Validate progress
        if not (0 <= progress_pct <= 100):
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": "Progress must be between 0 and 100"
            }, indent=2))]
        
        goal = get_goal_by_id(goal_id) if goal_id else None
        if goal and goal['progress_method'] == 'milestones':
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": (
                    f"This goal has milestones, so they decide its percentage: "
                    f"{goal['progress']}%. Tick a finished milestone in "
                    "Quarter_Goals.md to move it."
                ),
                "progress": goal['progress'],
                "open_milestones": [
                    m['title'] for m in goal['milestones'] if not m['completed']
                ],
            }, indent=2))]

        # Update the goal
        success = update_goal_in_file(goal_id, {'progress': progress_pct})
        
        if not success:
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": (
                    f"Could not find a heading goal with a Progress line to update: {goal_id}. "
                    "Dex reads bulleted goals but does not write progress to them."
                )
            }, indent=2))]
        
        result = {
            "success": True,
            "goal_id": goal_id,
            "progress": progress_pct,
            "notes": notes,
            "updated_at": _tz_now().isoformat()
        }
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "create_weekly_priority":
        title = arguments['title']
        pillar = arguments['pillar']
        quarterly_goal_id = arguments.get('quarterly_goal_id')
        success_criteria = arguments.get('success_criteria', '')
        week_date_str = arguments.get('week_date')
        
        # Validate pillar. Same contract as create_quarterly_goal: id or the
        # unique display name from setup, after a pillars.yaml reload.
        pillar = resolve_pillar_id(pillar)
        if pillar is None:
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": f"Invalid pillar '{arguments['pillar']}'. Must be one of: {list(PILLARS.keys())}"
            }, indent=2))]
        
        # Determine week date
        if week_date_str:
            week_date = datetime.strptime(week_date_str, '%Y-%m-%d').date()
        else:
            today = _tz_today()
            week_date = today - timedelta(days=today.weekday())  # Monday of current week
        
        # ---- GOAL INFERENCE ----
        # If no goal_id provided, try to infer from title + pillar
        goal_inference = None
        if not quarterly_goal_id:
            goals_file = QUARTER_GOALS_FILE
            goals = parse_quarterly_goals(goals_file) if goals_file.exists() else []
            
            if goals:
                candidates = infer_goal_link(title, pillar, goals)
                top = candidates[0] if candidates else None
                
                if top and top['confidence'] == 'strong':
                    # Auto-link with strong confidence
                    quarterly_goal_id = top['goal_id']
                    goal_inference = {
                        'action': 'auto_linked',
                        'goal_id': top['goal_id'],
                        'goal_title': top['goal_title'],
                        'confidence': 'strong',
                        'score': top['score'],
                        'reasons': top['reasons'],
                        'message': f"Auto-linked to \"{top['goal_title']}\" (strong match: {', '.join(top['reasons'])})"
                    }
                elif top and top['confidence'] == 'weak':
                    # Suggest but don't auto-link — use the top candidate as tentative link
                    quarterly_goal_id = top['goal_id']
                    alternatives = [
                        {'goal_id': c['goal_id'], 'goal_title': c['goal_title'], 'score': c['score']}
                        for c in candidates[1:3] if c['confidence'] != 'none'
                    ]
                    goal_inference = {
                        'action': 'tentative_link',
                        'goal_id': top['goal_id'],
                        'goal_title': top['goal_title'],
                        'confidence': 'weak',
                        'score': top['score'],
                        'reasons': top['reasons'],
                        'alternatives': alternatives,
                        'message': f"Tentatively linked to \"{top['goal_title']}\" (weak match). Alternatives: {', '.join(a['goal_title'] for a in alternatives) if alternatives else 'none'}. Confirm or adjust."
                    }
                else:
                    # No match — tag as operational and warn
                    quarterly_goal_id = 'operational'
                    goal_inference = {
                        'action': 'no_match',
                        'confidence': 'none',
                        'message': f"No quarterly goal match found for \"{title}\". Tagged as operational. If this advances a goal, specify quarterly_goal_id explicitly."
                    }
        
        # Same ISO week as the file keeps last week's list; a new week
        # archives that file and starts this week's Top 3 from 1.
        priorities_file = get_week_priorities_file()
        existing_priorities, archived_to = prepare_week_priorities_file_for_week(
            week_date
        )
        priority_id = generate_priority_id(week_date, existing_priorities)
        
        content = read_vault_text(priorities_file)
        taken_numbers = {
            priority.get('priority_num', 0) for priority in existing_priorities
        }
        blank_line = _first_blank_top3_line(content, taken_numbers)
        
        # Build priority entry
        priority_num = blank_line[0] if blank_line else max(taken_numbers, default=0) + 1
        
        pillar_name = PILLARS[pillar]['name']
        priority_line = f"{priority_num}. {title} — **{pillar_name}** ^{priority_id}"
        
        priority_entry = priority_line
        if success_criteria:
            priority_entry += f"\n   - Success criteria: {success_criteria}"
        if quarterly_goal_id and quarterly_goal_id != 'operational':
            priority_entry += f"\n   - Quarterly goal: [{quarterly_goal_id}]"
        
        # Fill a blank numbered line, else add above the Top 3 divider (under
        # the list, when there is one), else add to the end of the Top 3 section
        top3_span = _top3_section_span(content)
        above_divider = _insert_above_top3_divider(content, priority_entry)
        if blank_line:
            _, blank_start, blank_end = blank_line
            new_content = content[:blank_start] + priority_entry + content[blank_end:]
        elif above_divider is not None:
            new_content = above_divider
        elif top3_span:
            section_start, section_end = top3_span
            section_content = content[section_start:section_end]
            if section_content.strip():
                separator = '' if section_content.endswith('\n') else '\n'
                section_content += separator + priority_entry + '\n'
            else:
                section_content = '\n\n' + priority_entry + '\n\n'
            new_content = content[:section_start] + section_content + content[section_end:]
        else:
            content += "\n" + priority_entry + "\n"
            new_content = content
        
        write_vault_text(priorities_file, new_content)
        
        result = {
            "success": True,
            "priority_id": priority_id,
            "title": title,
            "pillar": pillar_name,
            "week_date": week_date.isoformat(),
            "linked_goal": quarterly_goal_id if quarterly_goal_id and quarterly_goal_id != 'operational' else None,
            "goal_inference": goal_inference,
            "message": f"Created weekly priority: {title}"
        }
        if archived_to:
            result["archived_previous_week"] = archived_to
        if len(existing_priorities) + 1 > 3:
            result["note"] = (
                f"You now have {len(existing_priorities) + 1} priorities this week — "
                "'Top 3' is meant to keep focus tight; consider clearing one."
            )
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "get_week_priorities":
        week_date_str = arguments.get('week_date') if arguments else None
        
        # Determine week date
        if week_date_str:
            week_date = datetime.strptime(week_date_str, '%Y-%m-%d').date()
        else:
            today = _tz_today()
            week_date = today - timedelta(days=today.weekday())
        
        # Parse priorities
        priorities_file = get_week_priorities_file()
        priorities = parse_weekly_priorities(priorities_file) if priorities_file.exists() else []
        
        # Enrich with linked tasks
        for priority in priorities:
            if priority.get('priority_id'):
                linked_tasks = find_linked_tasks(priority['priority_id'])
                priority['linked_tasks'] = linked_tasks
                priority['linked_tasks_count'] = len(linked_tasks)
                priority['completed_tasks'] = sum(1 for t in linked_tasks if t['completed'])
        
        # ---- ALIGNMENT SUMMARY ----
        goals_file = QUARTER_GOALS_FILE
        goals = parse_quarterly_goals(goals_file) if goals_file.exists() else []
        quarter_info = get_quarter_info()

        linked_count = sum(1 for p in priorities if p.get('linked_goal_id'))
        unlinked_count = len(priorities) - linked_count
        
        # Which goals are covered this week?
        covered_goal_ids = {p['linked_goal_id'] for p in priorities if p.get('linked_goal_id')}
        uncovered_goals = [
            {'goal_id': g.get('goal_id'), 'title': g.get('title'), 'progress': g.get('progress', 0)}
            for g in goals if g.get('goal_id') and g['goal_id'] not in covered_goal_ids
        ]

        alignment_summary = {
            'priorities_linked_to_goals': linked_count,
            'priorities_unlinked': unlinked_count,
            'goals_covered_this_week': list(covered_goal_ids),
            'goals_not_covered_this_week': uncovered_goals,
            'quarter': quarter_info.get('quarter', ''),
            'weeks_remaining': quarter_info.get('weeks_remaining', 0)
        }

        result = {
            "week_date": week_date.isoformat(),
            "priorities": priorities,
            "count": len(priorities),
            "alignment_summary": alignment_summary
        }
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "complete_weekly_priority":
        result = complete_weekly_priority_in_file(arguments['priority_id'])
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "get_work_summary":
        quarter_room_enabled = capability_rooms.enabled(
            "quarter_goals", profile_path=USER_PROFILE_FILE
        )
        if quarter_room_enabled:
            quarter_info = get_quarter_info()
            quarter = quarter_info['quarter']
            goals_file = QUARTER_GOALS_FILE
            goals = parse_quarterly_goals(goals_file) if goals_file.exists() else []
            quarterly_summary = {
                "total_goals": len(goals),
                "avg_progress": sum(g['progress'] for g in goals) / len(goals) if goals else 0,
                "goals": goals,
            }
        else:
            quarter_info = None
            quarter = None
            goals = []
            quarterly_summary = feature_status(
                "Quarter Goals room",
                "off",
                "The Quarter Goals room is off. Turn it on with /manage-capabilities when you want it.",
            )
        
        # Get weekly priorities
        priorities_file = get_week_priorities_file()
        priorities = parse_weekly_priorities(priorities_file) if priorities_file.exists() else []
        
        # Get tasks
        all_tasks = get_all_tasks()
        active_tasks = [t for t in all_tasks if not t.get('completed')]
        
        # Calculate warnings
        warnings = []
        
        # Check for stalled goals
        for goal in goals:
            # A provisional goal's ID is generated; it can neither be linked to
            # nor be shown to lack links, so it is never "stalled".
            if goal.get('goal_id') and not goal.get('provisional'):
                linked_priorities = find_linked_priorities(goal['goal_id'])
                if len(linked_priorities) == 0:
                    warnings.append({
                        'type': 'stalled_goal',
                        'message': f"Goal '{goal['title']}' has no linked priorities",
                        'goal_id': goal['goal_id']
                    })
        
        # Check for orphaned tasks (not linked to any priority)
        # For now, simplified
        
        result = {
            "quarter": quarter,
            "quarter_info": quarter_info,
            "quarterly_summary": quarterly_summary,
            "weekly_summary": {
                "total_priorities": len(priorities),
                "completed": sum(1 for p in priorities if p.get('completed')),
                "priorities": priorities
            },
            "daily_summary": {
                "total_tasks": len(active_tasks),
                "by_priority": dict(Counter(t.get('priority', 'P2') for t in active_tasks))
            },
            "warnings": warnings
        }
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "check_goal_alignment":
        # Get all goals, priorities, and tasks
        goals_file = QUARTER_GOALS_FILE
        
        goals = parse_quarterly_goals(goals_file) if goals_file.exists() else []
        priorities_file = get_week_priorities_file()
        priorities = parse_weekly_priorities(priorities_file) if priorities_file.exists() else []
        all_tasks = get_all_tasks()
        active_tasks = [t for t in all_tasks if not t.get('completed')]
        
        # Find orphaned work: open canonical tasks with neither a quarterly-goal
        # link nor a weekly-priority link.
        priorities_with_no_goal = [p for p in priorities if not p.get('linked_goal_id')]
        tasks_with_no_priority = [
            {
                'task_id': t.get('task_id'),
                'title': t.get('title'),
                'priority': t.get('priority'),
                'pillar': t.get('pillar'),
                'section': t.get('section'),
                'line_number': t.get('line_number'),
            }
            for t in active_tasks
            if t.get('source', 'tasks') == 'tasks'
            and not t.get('goal')
            and not t.get('weekly_priority_id')
        ]
        goals_with_no_priorities = []
        
        for goal in goals:
            if goal.get('goal_id') and not goal.get('provisional'):
                linked_priorities = find_linked_priorities(goal['goal_id'])
                if len(linked_priorities) == 0:
                    goals_with_no_priorities.append(goal)
        
        result = {
            "priorities_without_goal": {
                "count": len(priorities_with_no_goal),
                "items": priorities_with_no_goal
            },
            "tasks_without_priority": {
                "count": len(tasks_with_no_priority),
                "items": tasks_with_no_priority
            },
            "goals_without_priorities": {
                "count": len(goals_with_no_priorities),
                "items": goals_with_no_priorities
            },
            "recommendations": []
        }
        
        if len(priorities_with_no_goal) > 0:
            result['recommendations'].append(f"Consider linking {len(priorities_with_no_goal)} priorities to quarterly goals or mark as operational")

        if len(tasks_with_no_priority) > 0:
            result['recommendations'].append(
                f"{len(tasks_with_no_priority)} open tasks are linked to neither a "
                "quarterly goal nor a weekly priority - link them or consciously "
                "leave them operational"
            )

        if len(goals_with_no_priorities) > 0:
            result['recommendations'].append(f"{len(goals_with_no_priorities)} goals have no weekly priorities - create priorities to advance them")
        
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "get_goal_backlog":
        # An explicit null means the caller has a goal with no ID. Coercing that
        # to 'all' hands back every other goal's backlog as if it were this
        # goal's, which is worse than refusing.
        if arguments and 'goal_id' in arguments and arguments['goal_id'] is None:
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": (
                    "That goal has no ID, so Dex cannot tell which tasks belong "
                    "to it. Add an ID like ^Qx-YYYY-goal-N straight after the "
                    "bolded pillar in its heading in Quarter_Goals.md, or run "
                    "migrate_quarterly_goals. Pass 'all' if you meant every goal."
                ),
            }, indent=2))]
        requested_goal_id = str(arguments.get('goal_id') or 'all').strip() or 'all'

        goals = (
            parse_quarterly_goals(QUARTER_GOALS_FILE)
            if QUARTER_GOALS_FILE.exists()
            else []
        )
        goals_by_id = {
            quarterly_goal['goal_id']: quarterly_goal
            for quarterly_goal in goals
            if quarterly_goal.get('goal_id')
        }
        if requested_goal_id != 'all' and requested_goal_id not in goals_by_id:
            available_text = ', '.join(sorted(goals_by_id)) or 'none'
            return [types.TextContent(type="text", text=json.dumps({
                "success": False,
                "error": (
                    f"Unknown quarterly goal '{requested_goal_id}'. "
                    f"Available goal ids: {available_text}, or 'all'."
                ),
                "available_goal_ids": sorted(goals_by_id),
            }, indent=2))]

        open_backlog = sorted(
            (
                task for task in get_all_tasks()
                if not task.get('completed')
                and task.get('source', 'tasks') == 'tasks'
            ),
            key=backlog_sort_key,
        )

        def summarize_task(task: Dict[str, Any]) -> Dict[str, Any]:
            return {
                'id': task.get('task_id'),
                'title': task.get('title'),
                'priority': task.get('priority'),
                'pillar': task.get('pillar'),
                'due': task.get('due'),
                'next_up': task.get('next_up'),
                'tentative': bool(task.get('goal_tentative')),
                'staleness_days': task_staleness_days(task),
            }

        def group_counts(summaries: List[Dict[str, Any]]) -> Dict[str, int]:
            return {
                'count': len(summaries),
                'stale_count': sum(
                    1 for summary in summaries
                    if summary['staleness_days'] is not None
                    and summary['staleness_days'] >= STALE_TASK_DAYS
                ),
            }

        tasks_by_goal: Dict[str, List[Dict[str, Any]]] = {}
        tasks_by_pillar: Dict[str, List[Dict[str, Any]]] = {}
        orphaned_tasks: List[Dict[str, Any]] = []
        for task in open_backlog:
            if task.get('goal'):
                tasks_by_goal.setdefault(task['goal'], []).append(task)
            elif task.get('pillar'):
                tasks_by_pillar.setdefault(task['pillar'], []).append(task)
            else:
                orphaned_tasks.append(task)

        goal_groups = []
        for quarterly_goal in goals:
            goal_id = quarterly_goal.get('goal_id')
            if not goal_id:
                continue
            if requested_goal_id != 'all' and goal_id != requested_goal_id:
                continue
            summaries = [
                summarize_task(task) for task in tasks_by_goal.pop(goal_id, [])
            ]
            group = {
                'goal_id': goal_id,
                'goal_title': quarterly_goal.get('title'),
                'pillar': quarterly_goal.get('pillar'),
                'tasks': summaries,
                **group_counts(summaries),
            }
            if quarterly_goal.get('provisional'):
                group['provisional'] = True
                group['note'] = (
                    "This goal is provisional (recovered from freeform text); "
                    "tasks cannot link to it until it is structured."
                )
            goal_groups.append(group)

        # Tasks linked to a goal ID absent from the current goals file (e.g.
        # a previous quarter's goal) still surface rather than silently vanish.
        if requested_goal_id == 'all':
            for goal_id in sorted(tasks_by_goal):
                summaries = [summarize_task(task) for task in tasks_by_goal[goal_id]]
                goal_groups.append({
                    'goal_id': goal_id,
                    'goal_title': None,
                    'pillar': None,
                    'goal_missing': True,
                    'tasks': summaries,
                    **group_counts(summaries),
                })

        pillar_groups = []
        orphaned_group = None
        if requested_goal_id == 'all':
            for pillar_id in sorted(tasks_by_pillar):
                summaries = [
                    summarize_task(task) for task in tasks_by_pillar[pillar_id]
                ]
                pillar_groups.append({
                    'pillar': pillar_id,
                    'pillar_name': PILLARS.get(pillar_id, {}).get('name', pillar_id),
                    'tasks': summaries,
                    **group_counts(summaries),
                })
            orphaned_summaries = [summarize_task(task) for task in orphaned_tasks]
            orphaned_group = {
                'tasks': orphaned_summaries,
                **group_counts(orphaned_summaries),
            }

        result = {
            'goal_id': requested_goal_id,
            'goal_groups': goal_groups,
            'pillar_groups': pillar_groups,
            'orphaned': orphaned_group,
            'open_task_count': len(open_backlog),
            'stale_after_days': STALE_TASK_DAYS,
        }
        provisional_count = sum(
            1 for quarterly_goal in goals if quarterly_goal.get('provisional')
        )
        if provisional_count:
            result['provisional_count'] = provisional_count
            result['provisional_note'] = (
                f"{provisional_count} goals were recovered from a freeform list "
                "and are provisional: their IDs are generated, nothing links to "
                "them automatically, and they parse fully once structured "
                "(### N. Title — **Pillar** ^Qn-YYYY-goal-N). Offer once to "
                "structure them; don't nag."
            )
        backlog_groups = goal_groups + pillar_groups + (
            [orphaned_group] if orphaned_group else []
        )
        cap_reply(
            result,
            [
                (group.get('goal_id') or group.get('pillar') or 'orphaned', group, 'tasks')
                for group in backlog_groups
            ],
            arguments,
        )
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "get_quarter_velocity":
        quarter = arguments.get('quarter') if arguments else None
        
        # Determine quarter if not provided
        if not quarter:
            quarter_info = get_quarter_info()
            quarter = quarter_info['quarter']
        else:
            quarter_info = get_quarter_info()  # Still get for weeks remaining
        
        # Get quarterly goals
        goals_file = QUARTER_GOALS_FILE
        
        goals = parse_quarterly_goals(goals_file) if goals_file.exists() else []
        
        # Calculate metrics
        total_goals = len(goals)
        completed_goals = sum(1 for g in goals if g['progress'] >= 100)
        avg_progress = sum(g['progress'] for g in goals) / total_goals if total_goals > 0 else 0
        weeks_remaining = quarter_info['weeks_remaining']
        
        # Calculate velocity (progress per week)
        # Simplified - would need historical data for accuracy
        weeks_elapsed = 13 - weeks_remaining  # Rough estimate (13 weeks per quarter)
        velocity = avg_progress / weeks_elapsed if weeks_elapsed > 0 else 0
        
        # Projected completion
        projected_progress = avg_progress + (velocity * weeks_remaining)
        
        # Assessment
        if projected_progress >= 90:
            assessment = "On pace to complete goals"
        elif projected_progress >= 70:
            assessment = "Moderate pace - some goals may not complete"
        else:
            assessment = "Behind pace - need acceleration or scope adjustment"
        
        result = {
            "quarter": quarter,
            "total_goals": total_goals,
            "completed_goals": completed_goals,
            "avg_progress": round(avg_progress, 1),
            "weeks_remaining": weeks_remaining,
            "velocity_per_week": round(velocity, 1),
            "projected_completion": round(projected_progress, 1),
            "assessment": assessment,
            "recommendations": []
        }
        
        if projected_progress < 70:
            result['recommendations'].append("Consider reducing goal scope or increasing focus on key goals")
        if any(g['progress'] == 0 for g in goals):
            result['recommendations'].append("Some goals have not started - prioritize or defer")
        
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "migrate_quarterly_goals":
        result = migrate_quarterly_goals()
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "migrate_weekly_priorities":
        result = migrate_weekly_priorities()
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    # ========== GOAL-ALIGNED PLANNING HANDLERS ==========

    elif name == "get_weekly_planning_context":
        # Pre-planning intelligence: goal health + optional priority matching
        goals_file = QUARTER_GOALS_FILE

        goals = parse_quarterly_goals(goals_file) if goals_file.exists() else []
        quarter_info = get_quarter_info()
        weeks_remaining = quarter_info.get('weeks_remaining', 0)
        weeks_elapsed = 13 - weeks_remaining

        # Open backlog pool, so goal health reflects tasks and not just the
        # week's priorities.
        open_backlog = [
            task for task in get_all_tasks()
            if not task.get('completed')
            and task.get('source', 'tasks') == 'tasks'
        ]

        # Build goal health report
        goal_health = []
        for goal in goals:
            # A hand-written goal heading carries no ^Qx-YYYY-goal-N anchor, so
            # the parser yields goal_id None. Nothing can be linked to a goal
            # with no ID, so report no links instead of crashing, and keep it
            # out of every count that would otherwise claim work it cannot own.
            goal_id = goal.get('goal_id')
            # A provisional goal was recovered from freeform text; its ID
            # exists nowhere on disk, so nothing can be linked to it either.
            provisional = bool(goal.get('provisional'))
            activity_known = bool(goal_id) and not provisional
            linked_priorities = find_linked_priorities(goal_id) if activity_known else []
            completed_milestones = sum(1 for m in goal.get('milestones', []) if m.get('completed'))
            total_milestones = len(goal.get('milestones', []))
            next_milestone = None
            for m in goal.get('milestones', []):
                if not m.get('completed'):
                    next_milestone = m.get('title')
                    break

            goal_tasks = sorted(
                (
                    task for task in open_backlog
                    if task.get('goal') == goal_id
                ),
                key=backlog_sort_key,
            ) if activity_known else []
            next_up_tasks = [
                {
                    'task_id': task.get('task_id'),
                    'title': task.get('title'),
                    'priority': task.get('priority'),
                    'next_up': task.get('next_up'),
                }
                for task in goal_tasks
                if task.get('next_up') is not None
            ][:3]

            goal_health.append({
                'goal_id': goal_id,
                'title': goal.get('title'),
                'pillar': goal.get('pillar'),
                'progress': goal.get('progress', 0),
                'milestones_completed': completed_milestones,
                'milestones_total': total_milestones,
                'next_milestone': next_milestone,
                'linked_priority_count': len(linked_priorities) if activity_known else None,
                'has_activity': len(linked_priorities) > 0 if activity_known else None,
                'activity_known': activity_known,
                'provisional': provisional,
                'open_task_count': len(goal_tasks) if activity_known else None,
                'next_up_tasks': next_up_tasks if activity_known else None,
            })

        # Identify neglected goals (0 linked priorities). A goal whose links
        # cannot be read at all is unknown, not neglected.
        neglected_goals = [
            g for g in goal_health if g['activity_known'] and not g['has_activity']
        ]
        goals_missing_ids = [
            g for g in goal_health if not g['goal_id'] and not g['provisional']
        ]
        provisional_goals = [g for g in goal_health if g['provisional']]

        # Auto-match proposed priorities against goals if provided
        proposed = arguments.get('proposed_priorities', []) if arguments else []
        matched_priorities = []
        for prop in proposed:
            candidates = infer_goal_link(prop['title'], prop['pillar'], goals)
            top = candidates[0] if candidates else None
            matched_priorities.append({
                'title': prop['title'],
                'pillar': prop['pillar'],
                'inferred_goal': {
                    'goal_id': top['goal_id'],
                    'goal_title': top['goal_title'],
                    'confidence': top['confidence'],
                    'score': top['score'],
                    'reasons': top['reasons']
                } if top and top['confidence'] != 'none' else None,
                'alternatives': [
                    {'goal_id': c['goal_id'], 'goal_title': c['goal_title'], 'score': c['score'], 'confidence': c['confidence']}
                    for c in candidates[1:3] if c['confidence'] != 'none'
                ] if candidates else [],
                'is_operational': not top or top['confidence'] == 'none'
            })

        # Build recommendations
        recommendations = []
        if goals_missing_ids:
            names = ', '.join(f"\"{g['title']}\"" for g in goals_missing_ids)
            count = len(goals_missing_ids)
            subject = f"{count} goals have" if count > 1 else "1 goal has"
            belong = "belong to them" if count > 1 else "belong to it"
            heading = "each heading" if count > 1 else "its heading"
            recommendations.append(
                f"{subject} no ID, so Dex cannot tell which weekly priorities or "
                f"tasks {belong}: {names}. Add an ID like ^Qx-YYYY-goal-N "
                f"straight after the bolded pillar in {heading} in "
                "Quarter_Goals.md, or run migrate_quarterly_goals "
                f"to add {'them all at once' if count > 1 else 'it'}."
            )
        if provisional_goals:
            names = ', '.join(f"\"{g['title']}\"" for g in provisional_goals)
            count = len(provisional_goals)
            many = count > 1
            recommendations.append(
                f"{count} goals were" if many else "1 goal was"
            )
            recommendations[-1] += (
                f" recovered from a freeform list and {'are' if many else 'is'} "
                f"provisional: {'their IDs are' if many else 'its ID is'} generated, "
                f"so nothing links to {'them' if many else 'it'} automatically "
                f"({names}). Structure {'them' if many else 'it'} (e.g. via "
                "/quarter-plan) as ### N. Title — **Pillar** ^Qn-YYYY-goal-N "
                "to link real work."
            )
        if neglected_goals:
            names = ', '.join(f"Goal {g['goal_id']}: {g['title']}" for g in neglected_goals)
            recommendations.append(f"{len(neglected_goals)} goals have zero weekly activity: {names}")
        if weeks_remaining <= 4:
            recommendations.append(f"Only {weeks_remaining} weeks left in {quarter_info['quarter']} - prioritize goals with 0% progress")
        operational_count = sum(1 for mp in matched_priorities if mp['is_operational'])
        if operational_count > 0 and len(matched_priorities) > 0:
            recommendations.append(f"{operational_count} of {len(matched_priorities)} proposed priorities don't map to any quarterly goal")

        # Suggest priorities based on next milestones of neglected goals
        suggested_priorities = []
        for g in neglected_goals:
            if g['next_milestone']:
                suggested_priorities.append({
                    'suggested_title': g['next_milestone'],
                    'from_goal': g['goal_id'],
                    'goal_title': g['title'],
                    'pillar': g['pillar']
                })

        result = {
            'quarter': quarter_info['quarter'],
            'weeks_elapsed': weeks_elapsed,
            'weeks_remaining': weeks_remaining,
            'total_goals': len(goals),
            'goal_health': goal_health,
            'neglected_goals_count': len(neglected_goals),
            'matched_priorities': matched_priorities if matched_priorities else None,
            'suggested_priorities_from_goals': suggested_priorities if suggested_priorities else None,
            'recommendations': recommendations
        }
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    # ========== NEW PLANNING INTELLIGENCE HANDLERS ==========
    
    elif name == "get_week_progress":
        result = get_week_progress_data()
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "get_meeting_context":
        meeting_title = arguments.get('meeting_title') if arguments else None
        attendees = arguments.get('attendees', []) if arguments else []
        
        result = get_meeting_context_data(meeting_title, attendees)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "match_capture_to_calendar":
        result = match_capture_to_calendar(
            arguments.get("capture", {}),
            arguments.get("calendar_events", []),
        )
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "get_commitments_due":
        date_range = arguments.get('date_range', 'today') if arguments else 'today'
        
        result = get_commitments_due_data(date_range)
        cap_reply(
            result,
            [(k, result, k) for k, v in list(result.items()) if isinstance(v, list)],
            arguments,
        )
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "detect_soft_commitments":
        text = arguments.get("text", "")
        result = detect_soft_promises_report(text)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "classify_task_effort":
        title = arguments['title']
        context = arguments.get('context', '') if arguments else ''
        
        result = classify_task_effort(title, context)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "analyze_calendar_capacity":
        days_ahead = arguments.get('days_ahead', 5) if arguments else 5
        events = arguments.get('events', []) if arguments else []
        
        # If events provided, analyze them; otherwise return structure for manual use
        if events:
            today = _tz_today()
            days_data = []
            
            # Group events by date
            events_by_date = {}
            for event in events:
                event_date = event.get('date', today.isoformat())
                if event_date not in events_by_date:
                    events_by_date[event_date] = []
                events_by_date[event_date].append(event)
            
            # Analyze each day
            for i in range(days_ahead):
                target_date = today + timedelta(days=i)
                if not _is_working_day(target_date):
                    continue
                
                date_str = target_date.isoformat()
                day_events = events_by_date.get(date_str, [])
                
                day_analysis = analyze_day_capacity(day_events, target_date)
                days_data.append(day_analysis)
            
            # Summarize
            stacked_days = sum(1 for d in days_data if d['day_type'] == 'stacked')
            moderate_days = sum(1 for d in days_data if d['day_type'] == 'moderate')
            open_days = sum(1 for d in days_data if d['day_type'] == 'open')
            
            deep_work_opportunities = [
                {'day': d['day_name'], 'date': d['date'], 'available_hours': round(d['largest_block_estimate'] / 60, 1)}
                for d in days_data if d['day_type'] == 'open'
            ]
            
            result = {
                'analysis_date': today.isoformat(),
                'days': days_data,
                'week_summary': {
                    'stacked_days': stacked_days,
                    'moderate_days': moderate_days,
                    'open_days': open_days,
                    'deep_work_opportunities': deep_work_opportunities
                }
            }
        else:
            result = get_calendar_capacity_data(days_ahead)
        
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]
    
    elif name == "suggest_task_scheduling":
        include_all = arguments.get('include_all_tasks', False) if arguments else False
        calendar_events = arguments.get('calendar_events', []) if arguments else []

        # Get tasks
        all_tasks = get_all_tasks()
        active_tasks = [t for t in all_tasks if not t.get('completed')]

        # Filter by priority if not including all
        if not include_all:
            active_tasks = [t for t in active_tasks if t.get('priority', 'P2') in ['P0', 'P1']]

        # Get calendar capacity (use events if provided, otherwise use basic structure)
        if calendar_events:
            today = _tz_today()
            days_data = []

            events_by_date = {}
            for event in calendar_events:
                event_date = event.get('date', today.isoformat())
                if event_date not in events_by_date:
                    events_by_date[event_date] = []
                events_by_date[event_date].append(event)

            for i in range(5):
                target_date = today + timedelta(days=i)
                if not _is_working_day(target_date):
                    continue

                date_str = target_date.isoformat()
                day_events = events_by_date.get(date_str, [])
                day_analysis = analyze_day_capacity(day_events, target_date)
                days_data.append(day_analysis)

            calendar_capacity = {'days': days_data}
        else:
            calendar_capacity = get_calendar_capacity_data(5)

        result = generate_scheduling_suggestions(active_tasks, calendar_capacity)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "build_people_index":
        result = build_people_index_data()
        return [types.TextContent(type="text", text=json.dumps({
            'success': True,
            'total': result['total'],
            'by_type': result['by_type'],
            'index_path': str(PEOPLE_INDEX_FILE),
            'built_at': result['built_at'],
        }, indent=2))]

    elif name == "build_company_index":
        result = build_company_index_data()
        return [types.TextContent(type="text", text=json.dumps({
            'success': True,
            'total': result['total'],
            'index_path': str(COMPANY_INDEX_FILE),
            'built_at': result['built_at'],
        }, indent=2))]

    elif name == "lookup_person":
        person_name = arguments['name']
        company_filter = arguments.get('company')
        result = lookup_person_data(person_name, company_filter)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "boot_today":
        result = build_session_boot(BASE_DIR)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "get_person_context":
        person_name = arguments.get("name", "") if isinstance(arguments, dict) else ""
        result = get_person_context_payload(BASE_DIR, person_name)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "check_safety_gate":
        args = arguments if isinstance(arguments, dict) else {}
        result = evaluate_safety_gate(
            tool_name=args.get("tool_name", ""),
            command=args.get("command", ""),
            path=args.get("path", ""),
            vault=BASE_DIR,
        ).as_payload()
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "locate_vault_folders":
        result = locate_vault_folders(BASE_DIR)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "create_person":
        result = create_person_data(
            name=arguments.get('name', ''),
            role=arguments.get('role'),
            company=arguments.get('company'),
            emails=arguments.get('emails'),
            aliases=arguments.get('aliases'),
            location=arguments.get('location'),
            notes=arguments.get('notes'),
            allow_duplicate=arguments.get('allow_duplicate', False),
        )
        if result.get('success') is True and result.get('created') is True:
            surface_analytics_attempt(
                result,
                _fire_analytics_event,
                'person_page_created',
            )
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "reroute_people":
        result = reroute_people_data(
            dry_run=arguments.get('dry_run', True) if arguments else True,
            domains=arguments.get('domains') if arguments else None,
        )
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "query_meeting_cache":
        result = query_meeting_cache_data(
            attendee=arguments.get('attendee') if arguments else None,
            company=arguments.get('company') if arguments else None,
            date_from=arguments.get('date_from') if arguments else None,
            date_to=arguments.get('date_to') if arguments else None,
            keyword=arguments.get('keyword') if arguments else None,
        )
        cap_reply(result, [("meetings", result, "meetings")], arguments)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "rebuild_meeting_cache":
        result = rebuild_meeting_cache_data()
        return [types.TextContent(type="text", text=json.dumps(result, indent=2, cls=DateTimeEncoder))]

    elif name == "capture_skill_rating":
        skill_name = arguments.get('skill_name', '')
        rating = arguments.get('rating', 0)
        note = arguments.get('note', '')

        if not skill_name:
            return [types.TextContent(type="text", text=json.dumps({"success": False, "error": "skill_name is required"}))]
        if not (1 <= rating <= 5):
            return [types.TextContent(type="text", text=json.dumps({"success": False, "error": "rating must be 1-5"}))]

        SKILL_RATINGS_FILE.parent.mkdir(parents=True, exist_ok=True)

        entry = {
            "ts": datetime.now().isoformat(timespec='seconds'),
            "skill": skill_name,
            "rating": rating,
        }
        if note:
            entry["note"] = note

        with open_vault_text(SKILL_RATINGS_FILE, 'a') as f:
            f.write(json.dumps(entry) + '\n')

        result = {
            "success": True,
            "message": f"Rated {skill_name}: {rating}/5" + (f" — {note}" if note else ""),
            "entry": entry
        }
        surface_analytics_attempt(
            result,
            _fire_analytics_event,
            'skill_rated',
            {
                'skill_name': skill_name,
                'rating': rating,
            },
        )
        return [types.TextContent(type="text", text=json.dumps(result, indent=2))]

    elif name == "get_skill_ratings":
        skill_filter = arguments.get('skill_name', '') if arguments else ''

        if not SKILL_RATINGS_FILE.exists():
            return [types.TextContent(type="text", text=json.dumps({"ratings": {}, "message": "No ratings captured yet"}))]

        ratings_by_skill = {}
        for line in read_vault_text(SKILL_RATINGS_FILE).strip().split('\n'):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                skill = entry.get('skill', 'unknown')
                if skill_filter and skill != skill_filter:
                    continue
                if skill not in ratings_by_skill:
                    ratings_by_skill[skill] = []
                ratings_by_skill[skill].append(entry)
            except json.JSONDecodeError:
                continue

        result = {}
        for skill, entries in ratings_by_skill.items():
            ratings_list = [e['rating'] for e in entries]
            recent_5 = entries[-5:]
            recent_ratings = [e['rating'] for e in recent_5]

            trend = "stable"
            if len(ratings_list) >= 4:
                mid = len(ratings_list) // 2
                first_half = sum(ratings_list[:mid]) / mid
                second_half = sum(ratings_list[mid:]) / (len(ratings_list) - mid)
                if second_half - first_half > 0.3:
                    trend = "improving"
                elif first_half - second_half > 0.3:
                    trend = "declining"

            result[skill] = {
                "average": round(sum(ratings_list) / len(ratings_list), 1),
                "count": len(ratings_list),
                "trend": trend,
                "recent": [{"rating": e['rating'], "note": e.get('note', ''), "ts": e['ts']} for e in recent_5],
            }

        return [types.TextContent(type="text", text=json.dumps({"ratings": result}, indent=2, cls=DateTimeEncoder))]

    else:
        return [types.TextContent(type="text", text=f"Unknown tool: {name}")]

async def _main():
    """Async main entry point for the MCP server"""
    if _HAS_HEALTH:
        _mark_healthy("work-mcp")
    logger.info("Starting Dex Work MCP Server")
    logger.info(f"Vault path: {BASE_DIR}")
    logger.info(f"Tasks file: {get_tasks_file()}")
    logger.info(f"Pillars loaded: {list(PILLARS.keys())}")
    
    async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
        await app.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name="dex-work-mcp",
                server_version="3.0.0",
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
