# Dex Technical Guide

**Scope, v1.97.13:** this guide describes the full Core/vault installation and retains Claude Code-specific examples. Portable package distribution is released; complete supported new-app journeys are unverified. The four-tool package does not include Work MCP mutation workflows, onboarding, Doctor, updates, feedback or session-end capture. [Exact surface limits](../../docs/HARNESS-PORTABILITY.md).

Shared vault semantics, an app adapter and the model doing the reasoning are separate boundaries. An adapter translates selected-folder access, tool registration and verified events; it does not make every Core service available. Agent Skills syntax alone proves neither execution dependencies nor workflow results. OS jobs require separate installation; app hooks require their actual event, runtime and trust configuration.

**Version:** 1.0  
**Last Updated:** July 2026

**Audience:** People who want to understand how Dex works under the hood - whether to customize it, contribute to it, or learn from its design patterns.

---

## Table of Contents

1. [Architecture Philosophy](#architecture-philosophy)
2. [The Agent Skills Standard](#the-agent-skills-standard)
3. [MCP Servers Deep Dive](#mcp-servers-deep-dive)
4. [Context Management](#context-management)
5. [State Management & Syncing](#state-management--syncing)
6. [Planning Architecture](#planning-architecture)
7. [Integration Layer](#integration-layer)
8. [Self-Learning System](#self-learning-system)
9. [Testing Doctor](#testing-doctor)
10. [Design Constraints](#design-constraints)

**Related Guides:**
- [App capability guide](../../docs/HARNESS-PORTABILITY.md) - Working with both Cursor and Claude Code

---

## Architecture Philosophy

### Why File-Based PKM?

Dex is built entirely on plain text files (markdown, YAML, shell scripts). No database, no external services for storage. Why?

**Portability:** Your data is just files. Move them anywhere, sync with any tool (Git, Dropbox, iCloud), edit with any text editor.

**Version Control:** Every change is git-trackable. You get full history, branching, and collaboration for free.

**AI-Native:** LLMs excel at reading and writing structured text. Files are the perfect interface - no ORM, no serialization overhead.

**Longevity:** Markdown files will be readable in 20 years. Proprietary databases won't.

**Transparency:** You can open any file and see exactly what's stored. No hidden schema, no data lock-in.

### The PARA Method

Dex uses Tiago Forte's PARA system (Projects, Areas, Resources, Archives) with a numbered prefix:

```
00-Inbox/          # Capture zone (step zero)
01-Quarter_Goals/  # 3-month outcomes
02-Week_Priorities/# Weekly focus
03-Tasks/          # Task backlog
04-Projects/       # Time-bound initiatives
05-Areas/          # Ongoing responsibilities
06-Resources/      # Reference material
07-Archives/       # Historical records
System/            # Configuration
```

**Why numbered?** Three reasons:

1. **Sort order:** Folders appear in workflow order (capture → plan → execute)
2. **Intentional hierarchy:** Numbers signal "these are the core structure, don't mess with them"
3. **Reference stability:** Can say "03-Tasks" and everyone knows what you mean

**Why PARA?** It maps to how knowledge flows:

- **Inbox (00)** → Raw capture, zero friction
- **Planning (01-03)** → Strategic → Tactical hierarchy
- **PARA (04-07)** → Active work → Long-term storage → Historical record

### File vs. Database Trade-offs

**What files are good at:**
- Human readability
- Version control
- Portability
- Zero infrastructure

**What files are bad at:**
- Complex queries (no SQL)
- Relationships (no foreign keys)
- Atomic transactions
- High-frequency updates

**Dex's solution:** Use files for *state*, use MCP servers for *operations*. Files are "storage", MCP provides "business logic" (validation, deduplication, syncing).

---

## The Agent Skills Standard

### What Is It?

Agent Skills (from [agentskills.io](https://agentskills.io)) is a universal format for AI workflows. It's basically "markdown files with YAML frontmatter + structured instructions."

Every skill lives in `.claude/skills/[skill-name]/SKILL.md`:

```yaml
---
name: daily-plan
description: Generate context-aware daily plan with calendar, tasks, and priorities
---

## Purpose
...instructions for Claude...
```

### Why YAML Frontmatter?

**Discoverability:** Claude can list available skills by reading frontmatter without parsing the whole file.

**Metadata:** Name, description, version, dependencies all in structured format.

**Tooling:** Other systems can parse YAML to build UIs, validation, etc.

### Skills vs. Raw Prompts

**Without skills (just CLAUDE.md):**
- One giant prompt file (10K+ lines)
- Hard to navigate
- Can't version individual workflows
- No conditional loading

**With skills:**
- Modular workflows
- User chooses what to invoke (`/daily-plan` vs `/week-review`)
- Each skill is independently versioned
- Only loads when needed (saves tokens)

**Example from `.claude/skills/daily-plan/SKILL.md`:**

```yaml
---
name: daily-plan
description: Generate context-aware daily plan with calendar, tasks, and priorities
---

## Step 1: Gather Calendar Context
...

## Step 2: Load Tasks
...
```

Claude reads this file when you type `/daily-plan`, follows the steps, and doesn't load it otherwise.

### Role-Specific Skills

Dex has 24 core skills, plus 27 role-specific skills (Product, Sales, Marketing, etc.) stored in `.claude/skills/_available/[role]/[skill-name]/`.

**Why separate?** Not everyone needs `/pipeline-health` or `/board-prep`. Skills are discovered via `/dex-level-up` based on your role and installed on demand.

**Implementation:** Skills in `_available/` aren't loaded into Cursor's context until you explicitly install them (by moving to `.claude/skills/`).

---

## MCP Servers Deep Dive

### What Is MCP?

**Model Context Protocol** (from Anthropic) is an open standard for connecting AI assistants to external data sources and tools.

Think of it like this:
- **Files** = static knowledge (your notes, tasks, meetings)
- **MCP Servers** = dynamic operations (create task, check calendar, sync data)

MCP servers expose **tools** (like API endpoints) that Claude can call. Each tool has:
- Schema (required/optional parameters)
- Validation rules
- Deterministic behavior

### Why MCP Instead of Just Files?

**Problem:** Claude can read/write files, but it can't enforce rules:
- No deduplication (might create duplicate tasks)
- No validation (might break task ID format)
- No syncing (updates task file but doesn't update person pages)

**Solution:** MCP servers provide structured operations with guardrails.

**Example:** Creating a task

**Without MCP (just file edits):**
```markdown
- [ ] Build new feature
```
Problems: No task ID, no pillar tag, no bidirectional link to person page.

**With MCP (`create_task` tool):**
```python
create_task(
    title="Build new feature",
    pillar="product",
    person="John_Doe"
)
```
Result:
- Task created with proper ID (`^task-20260128-001`)
- Pillar tag validated against `System/pillars.yaml`
- Task added to `03-Tasks/Tasks.md`
- Task added to `05-Areas/People/Internal/John_Doe.md` → Related Tasks section
- All atomic, all validated

### Dex's 7 MCP Servers

#### 1. **Work MCP** (`core/mcp/task_server.py`)

**Purpose:** Task, priority, and goal management with validation and syncing.

**Key features:**
- Task ID generation (`^task-YYYYMMDD-XXX`)
- Pillar validation (checks `System/pillars.yaml`)
- Deduplication (fuzzy matching to detect similar tasks)
- Bidirectional syncing (task ↔ person page ↔ meeting notes)

**Code snippet from `task_server.py`:**

```python
def generate_task_id() -> str:
    """Generate unique task ID: ^task-YYYYMMDD-XXX"""
    today = datetime.now().strftime('%Y%m%d')
    tasks_file = get_tasks_file()
    
    if not tasks_file.exists():
        return f"^task-{today}-001"
    
    # Find existing tasks for today
    content = tasks_file.read_text()
    pattern = rf'\^task-{today}-(\d{{3}})'
    matches = re.findall(pattern, content)
    
    if not matches:
        return f"^task-{today}-001"
    
    max_num = max(int(m) for m in matches)
    next_num = max_num + 1
    return f"^task-{today}-{next_num:03d}"
```

This ensures every task gets a unique, sortable ID that's stable across files.

**Why this matters:** Task IDs are how we maintain relationships. When a meeting note says "^task-20260128-001", Dex can find that task in `03-Tasks/Tasks.md` AND on the person page AND link back to the meeting.

#### 2. **Calendar MCP** (`calendar-mcp`)

**Purpose:** Read-only access to Apple Calendar for meeting context.

**Why Apple Calendar?** It syncs with Google Calendar accounts locally, so it's a universal interface for macOS users.

**Key tools:**
- `calendar_list_calendars` - Show available calendars
- `calendar_list_events` - Get meetings for date range

**How it's used:** The `/daily-plan` skill calls `calendar_list_events(start_date="2026-01-28")` to show today's meetings. Claude then cross-references meeting attendees with person pages to inject context.

#### 3. **Granola MCP** (`core/mcp/granola_server.py`)

**Purpose:** Fetch meeting transcripts and notes from Granola.

**What's Granola?** AI meeting assistant that records, transcribes, and summarizes meetings.

**Architecture:** Official Granola public API only
- **Source:** The official Granola API at `https://public-api.granola.ai` — the single source of truth
- **Auth:** Bearer `GRANOLA_API_KEY` (format `grn_...`), created on a Granola Business plan and connected via `/granola-setup`
- **No local-file fallback:** No reading of `supabase.json`, cache files, spoofed headers, or local crypto
- **Protection:** Sequential detail fetches with a gentle retry on HTTP 429

**Key tools:**
- `granola_get_recent_meetings` - Get meetings within date range
- `granola_get_meeting_details` - Get full details + transcript
- `granola_search_meetings` - Search by title/attendee/content
- `granola_check_available` - Verify the API key is connected

**How it works:**
1. Reads `GRANOLA_API_KEY` from the environment, falling back to the `.env` file at the vault root
2. `GET https://public-api.granola.ai/v1/notes` (list) with `Authorization: Bearer <key>`, paginating via the returned `cursor` until `hasMore` is false
3. `GET /v1/notes/{note_id}?include=transcript` per note for summary, attendees, and transcript (list items contain none of these)
4. Retries once on HTTP 429 with a short backoff; if no key is configured, prompts the user to run `/granola-setup` and exits cleanly

**How it's used:** The `/process-meetings` skill calls `granola_get_recent_meetings(days_back=7)` to find recent meetings, then extracts:
- Action items
- Decisions made
- People mentioned
- Career development context (if it's a 1:1 with manager)

**Why the official API?** It's the supported, stable source for complete desktop and mobile meeting data, with no dependency on Granola's local files.

#### 4. **Career MCP** (`core/mcp/career_server.py`)

**Purpose:** Manage career development artifacts (job descriptions, ladders, reviews, goals).

**Key tools:**
- `get_current_role` - Read job description
- `get_career_ladder` - Read promotion criteria
- `get_growth_goals` - Read active goals
- `add_evidence` - Save achievements for reviews

**How it's used:** The `/career-coach` skill uses these tools to provide personalized coaching based on your actual role and ladder.

#### 5. **Resume MCP** (`core/mcp/resume_server.py`)

**Purpose:** Build and update resume/LinkedIn profile based on evidence.

**Key tools:**
- `get_resume_sections` - Read current resume
- `update_resume_section` - Edit specific section
- `generate_linkedin_profile` - Convert resume to LinkedIn format

**How it's used:** The `/resume-builder` skill interviews you about your experience, then structures it into ATS-friendly resume format.

#### 6. **Dex Improvements MCP** (`core/mcp/dex_improvements_server.py`)

**Purpose:** Capture and rank ideas for improving Dex itself.

**Key tools:**
- `capture_idea` - Quick save improvement idea
- `get_backlog` - Read all ideas with rankings
- `update_idea_status` - Mark as implemented/rejected

**How it's used:** 
- You can call `capture_idea("Add weekly goal rollover")` from any context
- `/dex-backlog` ranks ideas by impact/alignment/token-efficiency
- `/dex-improve [idea]` workshops an idea into implementation plan

#### 7. **Onboarding MCP** (`core/mcp/onboarding_server.py`)

**Purpose:** Stateful onboarding with validation, dependency checking, and vault creation.

**Key features:**
- Session state management with resume capability
- Step-by-step validation enforcement (cannot skip required fields)
- Email domain validation (Step 4) with format checking (no @, must have dot)
- Dependency verification (Python packages, Calendar.app, Granola)
- Automatic MCP configuration with VAULT_PATH substitution
- PARA folder structure creation

**Key tools:**
- `start_onboarding_session()` - Initialize or resume from `System/.onboarding-session.json`
- `validate_and_save_step(step_number, step_data)` - Validate and save each step (1-6)
- `get_onboarding_status()` - Check completion status and missing steps
- `verify_dependencies()` - Check Python packages and system requirements
- `finalize_onboarding()` - Create vault structure, write configs, setup MCP

**Why it matters:** Email domain (Step 4) is critical for Internal/External person routing. Without it, the system can't automatically route people to the correct folder or create company pages for external organizations. The MCP enforces this validation - you cannot skip Step 4 or finalize without a valid email domain.

**Session state example:**
```json
{
  "version": "1.0",
  "completed_steps": [1, 2, 3, 4],
  "current_step": 5,
  "data": {
    "name": "Jane Doe",
    "role": "Product Manager",
    "email_domain": "acme.com",
    "pillars": []
  }
}
```

If interrupted, calling `start_onboarding_session()` resumes from the last completed step.

### How servers report feature status

Dex servers use five shared states so skills and diagnostics describe each feature consistently:

- `ok` — Enabled and working.
- `off` — Deliberately not enabled or configured by the user. Skills render `off` as healthy, never use an error tone, and never nag.
- `not_installed` — A required app, binary, or dependency is absent.
- `broken` — Configured and expected to work, but failing.
- `unknown` — Dex could not determine the state because the check itself failed.

### External MCP Integrations

Dex works with any hosted or local MCP server your AI client supports. These are
optional, are **not** shipped with Dex, and are added in your AI client's own MCP
config and authenticated per the vendor's instructions. Examples include
product-analytics servers (e.g. Pendo, for teams that use it), issue trackers, and
documentation tools. Follow each vendor's MCP documentation for setup, OAuth, and
regional endpoints.

### MCP Development Pattern

All Dex MCP servers follow this pattern:

```python
from mcp.server import Server
import mcp.server.stdio

server = Server("server-name")

@server.call_tool()
async def tool_name(arguments: dict) -> list:
    """Tool description"""
    # 1. Validate inputs
    # 2. Read/write files
    # 3. Return structured response
    
# Run the server
mcp.server.stdio.stdio_server()(server)
```

**Why Python?** It's the lingua franca of data work, has great YAML/markdown libraries, and the MCP SDK is well-maintained.

**Why async?** MCP servers run as background processes. Async ensures they don't block on file I/O.

---

## Context Management

### The Token Budget Problem

Claude Code has a context window (currently ~200K tokens). Every file you read, every skill you load, every message in the chat - all count against this budget.

**Naive approach:** Load everything at session start.
**Result:** 50K tokens gone before you type anything. Chat ends after 10 exchanges.

**Dex's approach:** Lazy loading + hooks + strategic injection.

### Hooks: Background Context Injection

Hooks are scripts that run automatically when Claude uses certain tools. They *augment* the tool output without Claude explicitly asking.

**Example: Person Context Hook**

**File:** `.claude/hooks/person-context-injector.cjs`

**When it runs:** Whenever Claude calls the `Read` tool and the file contains a person's name.

**What it does:**

```javascript
// 1. Detect person references in file
const content = fs.readFileSync(filePath, 'utf-8');
const personIndex = buildPersonIndex(); // All person page filenames

// 2. Find matches
const foundPeople = new Set();
for (const name of personIndex.keys()) {
  if (content.toLowerCase().includes(name)) {
    foundPeople.add(personIndex[name]);
  }
}

// 3. Inject person page summaries
for (const personFile of foundPeople) {
  const personContent = fs.readFileSync(personFile, 'utf-8');
  // Extract role, last interaction, open tasks
  console.log(`<person_context>${summary}</person_context>`);
}
```

**Why this is powerful:**

- **Automatic:** Claude doesn't need to "know" to check person pages
- **Targeted:** Only injects context for people actually mentioned
- **Token-efficient:** Summaries, not full files

**Similar hooks:**
- `company-context-injector.cjs` - Injects company/account context
- `session-start.sh` - Shows strategic hierarchy at session start

### Session Start Hook

**File:** `.claude/hooks/session-start.sh`

**When it runs:** Every time you open a chat with Claude.

**What it shows:**

```bash
=== Dex Session Context ===

--- Strategic Pillars ---
• Product — Ship features that delight users
• Growth — 10X user base in 2026

--- Quarter Goals ---
### 1. Launch mobile app (Q1)
**Progress:** Design complete, dev 40%

--- This Week's Top 3 ---
1. Finish onboarding flow
2. Partner API integration
3. Sprint planning

--- Urgent Tasks ---
- [ ] Review PR #245 (P0)

--- Working Preferences ---
• Writing: Terse, bullet points, no preamble

--- Active Mistake Patterns (2) ---
• Over-promising timelines without checking with eng

=== End Session Context ===
```

**Why this matters:**

- **Strategic alignment:** Claude sees your pillars/goals every session
- **Immediate context:** Knows what's urgent before you ask
- **Learning integration:** Shows past mistakes to avoid repeating

**Token cost:** ~500 tokens. Worth it for consistent context.

### Lazy Loading Pattern

Skills aren't loaded until invoked:

1. User types `/daily-plan`
2. Cursor finds `.claude/skills/daily-plan/SKILL.md`
3. Claude reads the skill file (~2K tokens)
4. Claude follows the instructions
5. Skill is unloaded after command completes

**Alternative (bad):** Load all 41 bundled skills at session start = 82K tokens before chat begins.

---

## State Management & Syncing

### The Canonical File Pattern

Dex has three "canonical" files that are the single source of truth:

1. `01-Quarter_Goals/Quarter_Goals.md` - Goals
2. `02-Week_Priorities/Week_Priorities.md` - Weekly priorities  
3. `03-Tasks/Tasks.md` - All tasks

**Why canonical?** Prevents sync conflicts. If the same task appears in 5 places, which one is "real"?

**Dex's rule:** The canonical file is truth. Other locations are *references* to it via task ID.

### Bidirectional Syncing

When you create a task via Work MCP:

```python
create_task(
    title="Review API design",
    pillar="product",
    person="John_Doe",
    meeting_source="00-Inbox/Meetings/2026-01-28/api-review.md"
)
```

**What happens:**

1. **Task is created in canonical file** (`03-Tasks/Tasks.md`):
   ```markdown
   - [ ] Review API design ^task-20260128-001 #product
   ```

2. **Task is added to person page** (`05-Areas/People/Internal/John_Doe.md`):
   ```markdown
   ## Related Tasks
   - [ ] Review API design ^task-20260128-001 #product
   ```

3. **Task is added to meeting note** (`00-Inbox/Meetings/2026-01-28/api-review.md`):
   ```markdown
   ## Action Items
   - [ ] Review API design ^task-20260128-001 #product
   ```

4. **If there's a project tag**, task is added to project file:
   ```markdown
   ## Next Actions
   - [ ] Review API design ^task-20260128-001 #product
   ```

**All four locations get updated atomically.** The task ID (`^task-20260128-001`) is how we maintain links.

### Task Completion Flow

When you say "I finished reviewing the API design":

1. Claude searches for the task (fuzzy match on title)
2. Finds task ID: `^task-20260128-001`
3. Calls Work MCP: `update_task_status(task_id="task-20260128-001", status="d")`
4. MCP updates **all four locations**:
   - Changes `- [ ]` to `- [x]` 
   - Adds completion timestamp
   - Archives if configured

**Code from `task_server.py`:**

```python
def update_task_status(task_id: str, status: str):
    """Update task status everywhere it appears"""
    # 1. Update canonical file
    tasks_file = get_tasks_file()
    content = tasks_file.read_text()
    content = re.sub(
        rf'- \[ \] (.*){task_id}',
        rf'- [x] \1{task_id} ✅ {datetime.now():%Y-%m-%d %H:%M}',
        content
    )
    tasks_file.write_text(content)
    
    # 2. Find all person pages that reference this task
    people_dir = get_people_dir()
    for person_file in people_dir.rglob('*.md'):
        if task_id in person_file.read_text():
            # Update person page too
            update_task_in_file(person_file, task_id, status)
    
    # 3. Find all meeting notes that reference this task
    # ... (similar logic)
    
    # 4. Find all project files that reference this task
    # ... (similar logic)
```

This is **deterministic business logic** that files alone can't provide.

### Why Not Just File Search-and-Replace?

**You could** do this with Claude directly editing files. Problems:

1. **Race conditions:** If two tasks are updated simultaneously, edits conflict
2. **Validation:** Claude might use wrong checkbox format, break task ID
3. **Discoverability:** Hard to know which files need updating without scanning everything
4. **Rollback:** If update fails halfway through, you have partial state

**MCP servers solve this:** They're single-threaded, validated, transactional (either all updates succeed or none do).

---

## Planning Architecture

### Why a Hierarchy?

Dex's planning structure is:

```
Strategic Pillars (System/pillars.yaml)
    ↓
Quarter Goals (01-Quarter_Goals/)
    ↓
Week Priorities (02-Week_Priorities/)
    ↓
Daily Plan (00-Inbox/Daily_Plans/)
    ↓
Tasks (03-Tasks/)
```

**Why this matters:**

**Without hierarchy:**
- Tasks are disconnected
- No way to prioritize (everything feels urgent)
- No learning over time (just a treadmill)

**With hierarchy:**
- Every task ladders up to a goal
- Goals ladder up to pillars
- You can ask "Does this task advance my goals?" (strategic filter)
- Reviews compound knowledge (see patterns across quarters)

### Example Flow

**User's pillar:** "Product — Ship features that delight users"

**Quarter goal (Q1):** "Launch mobile app beta with 5 core features"

**Week priority:** "Finish onboarding flow (blockers: API auth, designs)"

**Daily plan:** 
- 9am: Review onboarding designs with Maya
- 10am: Pair with Jordan on OAuth flow
- 2pm: Test signup flow end-to-end

**Tasks:**

```markdown
- [ ] **Review onboarding mockups** ^task-20260128-001
	- Pillar: Product | Priority: P1
	- Goal: Q1-2026-goal-1
	- Weekly priority: [week-2026-W05-p1]
- [ ] **Implement OAuth with Google** ^task-20260128-002
	- Pillar: Product | Priority: P1 | Due: 2026-02-06
	- Goal: Q1-2026-goal-1
```

**Why this works:**

1. **Tasks are contextualized:** You know *why* you're doing them (goal linkage)
2. **Priority is clear:** Week priorities = top 3 things advancing quarterly goals
3. **Reviews are meaningful:** "Did I advance Q1-2026-goal-1 this week?" (measurable)
4. **System learns:** Patterns emerge (e.g., "onboarding always takes 2x estimate")

### Metadata as Child Bullets

Each task line ends with a caret ID (`^task-YYYYMMDD-XXX`) so Dex can sync its
status everywhere it appears. Everything else lives in indented child bullets
directly under the task:

- **Pillar:** `- Pillar: Product` (a pillar name from `System/pillars.yaml`)
- **Priority:** `- Priority: P1` (P0–P3; when absent, Dex falls back to the section heading, e.g. `## P1 - Important`)
- **Due date:** `- Due: 2026-02-06` (YYYY-MM-DD)
- **Goal link:** `- Goal: Q1-2026-goal-1` (the `^Qn-YYYY-goal-N` ID from your quarter goals; a trailing `(?)` marks a tentative link awaiting confirmation)
- **Weekly priority link:** `- Weekly priority: [week-2026-W05-p1]`
- **Project link:** `- Project: 04-Projects/Mobile_App.md`
- **Next up:** `- Next up: 1` (optional "take this first" position within the task's goal — or its pillar when it has no goal; set during `/goal-backlog` grooming, pulled first by `/week-plan`)

Several fields can share one bullet separated by `|`, exactly as Dex writes them
when it creates a task for you.

**Why child bullets not folders?**

- Tasks can relate to multiple contexts (folder = one location)
- Bullets are grepable (`grep "Goal: Q1-2026-goal-1" 03-Tasks/Tasks.md`)
- Malformed fields are ignored safely rather than misread

---

## Integration Layer

### Calendar Integration

**Goal:** Surface today's meetings in daily plan with context about attendees.

**Tech stack:**
- **Calendar MCP** (`calendar-mcp`)
- **Apple Calendar.app** (syncs Google Calendar accounts locally)

**Flow:**

1. User runs `/daily-plan`
2. Skill calls `calendar_list_events(start_date="2026-01-28")`
3. MCP returns meeting list:
   ```json
   [
     {
       "title": "API Review",
       "start": "2026-01-28T10:00:00",
       "attendees": ["john@example.com", "maya@example.com"]
     }
   ]
   ```
4. Skill cross-references attendees with person pages:
   - `john@example.com` → `05-Areas/People/Internal/John_Doe.md`
   - `maya@example.com` → `05-Areas/People/Internal/Maya_Patel.md`
5. Skill reads person pages, extracts context:
   - John: Tech Lead, last 1:1 was about API architecture
   - Maya: Designer, working on onboarding flow redesign
6. Skill injects context into daily plan:
   ```markdown
   **10:00 - API Review** (John, Maya)
   - John's context: Tech Lead, discussed API patterns in last 1:1
   - Maya's context: Designer, onboarding flow work
   - Prep: Review API design doc, bring questions about auth flow
   ```

**Why this matters:** You walk into meetings prepared, without manually digging through notes.

### Granola Integration

**Goal:** Process meeting transcripts to extract action items and update person pages.

**Tech stack:**
- **Granola MCP** (`granola_server.py`) — calls the official Granola public API
- **Granola Business plan + API key** (`GRANOLA_API_KEY`, connected via `/granola-setup`)
- **Background automation** (`.scripts/meeting-intel/sync-from-granola.cjs`)

**Flow (automated, runs daily):**

1. **LaunchAgent triggers** (5pm daily)
2. **Script calls Granola MCP:** `search_notes(since="yesterday")`
3. **For each meeting:**
   - Extract action items
   - Detect decisions made
   - Identify people mentioned
   - Check for career development context (if manager 1:1)
4. **Save to Dex:**
   - Meeting note: `00-Inbox/Meetings/YYYY-MM-DD/meeting-slug.md`
   - Tasks: Create via Work MCP (`create_task`)
   - Person pages: Add meeting reference + action items
   - Career folder: If manager 1:1, save feedback to `05-Areas/Career/Evidence/`

**User experience:** Configured meeting-sync jobs import meetings. The Claude Code session hook can announce waiting meetings; processing requires its skill, services and configured permissions. A queue notice is not proof of completed follow-ups. Run `/process-meetings` in the established full-vault setup to review or triage them. This workflow is not supplied by the portable read-only bridge.

### Why MCP for Integrations?

**Alternative:** Claude could call APIs directly (e.g., `curl https://granola-api.com/notes`).

**Problems:**
- Auth management (API keys in every chat)
- Rate limiting (no throttling logic)
- Response parsing (raw JSON, no validation)
- Error handling (API down = chat breaks)

**MCP solution:**
- Auth is configured once (in MCP server settings)
- MCP servers handle retries, rate limits, caching
- Responses are validated and structured
- Errors are graceful (MCP returns error message, chat continues)

---

## Self-Learning System

### Why Systems Should Learn

Most productivity tools are static: you configure them once, use them forever. They don't adapt.

**Dex's philosophy:** The system should learn from:
1. **Your mistakes** (patterns to avoid)
2. **Your preferences** (how you like to work)
3. **Claude's updates** (new capabilities)

### Three Learning Mechanisms

#### 1. Mistake Patterns

**File:** `06-Resources/Learnings/Mistake_Patterns.md`

**Captures:** Recurring mistakes with root causes and prevention strategies.

**Structure:**

```markdown
## Active Patterns

### Over-promising timelines without checking capacity
**Pattern:** Committing to dates in meetings without consulting eng
**Root cause:** Pressure to satisfy stakeholders + optimism bias
**How to prevent:** Always respond "Let me check with the team" in meetings
**Trigger:** When someone asks "Can you ship this by Friday?"
```

**How it's used:**

- **Session start hook** shows active patterns (reminder at start of day)
- **Daily review** prompts "Any mistakes today worth capturing?"
- **Weekly review** scans for patterns (e.g., "you over-promised 3 times this week")

**Implementation:** `.claude/hooks/session-start.sh` greps the file for `## Active Patterns` and shows top 3.

#### 2. Working Preferences

**File:** `06-Resources/Learnings/Working_Preferences.md`

**Captures:** How you prefer to work (communication style, collaboration preferences, focus times).

**Structure:**

```markdown
### Writing style
I prefer terse bullet points over long paragraphs. Get to the point.

### Meeting scheduling  
Block mornings (9-12) for deep work. Schedule meetings after lunch.

### Code reviews
Focus on architecture questions, not syntax nitpicks. I trust the team on details.
```

**How it's used:**

- **Session start hook** shows top preferences
- Claude adapts tone/style based on these (via `System/user-profile.yaml` too)
- `/daily-plan` respects focus times when suggesting schedule

#### 3. Claude Code Updates

**Goal:** Detect when Anthropic ships new Claude Code features.

**Tech stack:**
- **Background automation** (`.scripts/meeting-intel/daily-synthesis.cjs`)
- **Anthropic changelog monitoring** (every 6 hours)
- **LaunchAgent** (`com.dex.meeting-intel.plist`)

**Flow:**

1. **LaunchAgent runs script** (every 6 hours)
2. **Script checks Anthropic changelog** (via web scraping or API)
3. **If new updates detected:**
   - Save to `System/changelog-updates-pending.md`
   - Flag shows in session start hook
4. **User runs** `/dex-whats-new`
5. **Skill reads changelog, analyzes:**
   - Which updates apply to Dex?
   - Should we update docs?
   - New capabilities to leverage?
6. **Skill updates:**
   - `CLAUDE.md` (if behavior changes)
   - `06-Resources/Dex_System/Dex_System_Guide.md` (if features added)
   - `System/claude-code-state.json` (tracks last reviewed version)

**User experience:** Dex tells you "New Claude features available!" and explains what changed.

### Learning Capture Workflow

**While you work, and when a session ends cleanly:**

Obvious corrections (as you say them) and other clear corrections or preferences
(from the recorded session) are written to `System/Session_Learnings/YYYY-MM-DD.md`
and marked pending. Closing a window instead of ending the session skips the
close-of-session pass; the as-you-type capture still ran.

**During `/daily-review`:**

1. Claude reads today's learning file first, then scans for anything missed
2. Asks: "Anything to capture?"
   - Mistakes or corrections
   - Preferences mentioned
   - Doc gaps discovered
   - Workflow inefficiencies
3. Writes any new entries to `System/Session_Learnings/YYYY-MM-DD.md`:

```markdown
## [14:32] - Folder structure confusion

**What happened:** User expected `00-Inbox/` and docs now consistently use `00-Inbox/`
**Why it matters:** Consistent paths prevent onboarding flow issues
**Suggested fix:** Audit FOLDER_STRUCTURE.md and CLAUDE.md for consistency
**Status:** pending
```

4. **Weekly review** consolidates session learnings:
   - Move to appropriate file (`Mistake_Patterns.md`, `Working_Preferences.md`, or fix immediately)
   - Mark as resolved in session learnings

### Background Automation Setup

Dex runs self-learning checks automatically through two mechanisms:

#### Inline Checks (Default - No Installation)

The system runs checks automatically during:
1. **Session start hook** (`.claude/hooks/session-start.sh`)
2. **During `/daily-plan`** command

**Smart throttling:**
- Changelog check: Only runs if 6+ hours since last check
- Learning review: Only runs once per day
- Both run in background (non-blocking, <1 second)
- Respect intervals even if triggered from multiple places

**State tracking:**
- `System/claude-code-state.json` - Tracks last changelog check, Claude version, features discovered
- `System/.last-learning-check` - Tracks last daily learning review

#### Optional: Launch Agent Installation (Background Optimization)

For faster execution without inline checks, install macOS Launch Agents:

```bash
# Install background automation (optional optimization)
bash .scripts/install-learning-automation.sh
```

**What it does:**
- Runs changelog check every 6 hours in background
- Runs learning review daily at 5pm
- Creates alert files ready before session start
- Reduces latency during session start and `/daily-plan`

**With Launch Agents:**
- Checks run continuously in background
- Alert files ready before you even start planning
- Lower latency during session start

**Without Launch Agents:**
- Checks run inline during session start and `/daily-plan`
- Still fast (<1 second) with interval throttling
- System works perfectly fine, just slightly more latency

**Uninstall:**
```bash
bash .scripts/install-learning-automation.sh --uninstall
```

**Manual testing:**
```bash
node .scripts/check-anthropic-changelog.cjs --force
bash .scripts/learning-review-prompt.sh
```

**Alert files created:**
- `System/changelog-updates-pending.md` - When new Claude features detected
- `System/learning-review-pending.md` - When 5+ pending learnings exist

### Dex System Improvement Backlog

**Purpose:** Systematically capture and prioritize improvements to Dex itself.

#### Workflow

1. **Capture** - Use `capture_idea` MCP tool from any context
   ```
   User: "This would be better if X"
   Claude: [calls capture_idea tool with description]
   ```

2. **Storage** - Ideas saved to `System/Dex_Backlog.md` with metadata:
   ```markdown
   ## Idea: [Title]
   **Status:** pending
   **Priority:** [High/Medium/Low]
   **Captured:** YYYY-MM-DD
   **Description:** [What user said]
   **Rationale:** [Why it matters]
   ```

3. **Ranking** - AI scores ideas on 5 dimensions (via `/dex-backlog`):
   - **Impact (35%)** - Daily workflow improvement potential
   - **Alignment (20%)** - Fits your usage patterns and needs
   - **Token Efficiency (20%)** - Reduces context/token usage
   - **Memory & Learning (15%)** - Enhances persistence, self-learning, compounding knowledge
   - **Proactivity (10%)** - Enables proactive concierge behavior

4. **Review** - Run `/dex-backlog` to see ranked priorities
   - High: 85+ (implement soon)
   - Medium: 60-84 (consider for next cycle)
   - Low: <60 (backlog)

5. **Workshop** - Run `/dex-improve [idea]` to plan implementation
   - Analyzes feasibility
   - Creates implementation plan
   - Suggests file changes

#### Cursor Feasibility Gate

Ideas must be implementable using Cursor's actual capabilities:
- ✅ File operations (read, write, search)
- ✅ MCP tools and servers
- ✅ Command/skill creation
- ✅ Hook scripts
- ❌ Edit tracking or change detection
- ❌ Internal event listeners
- ❌ Real-time UI modifications

Ideas requiring unavailable capabilities are rejected with explanation.

#### Automatic Integration

- **Weekly planning** checks for high-priority ideas
- **Quarterly reviews** assess implementation progress
- `/dex-level-up` mentions idea capture capability

**Note:** Effort is intentionally excluded from scoring. With AI coding, implementation is cheap. Focus on value and feasibility.

---

## Testing Doctor

`/dex-doctor` separates four states: working, switched off, broken, and unable to check.
Its quick scan validates configuration, skills, MCP wiring, and changes to shipped Dex
files. Its optional deep scan also runs `core/utils/smoke.py`, which exercises config
loading, a real task lifecycle, MCP startup, skills, and hook structure in isolated
subprocesses.

The public proof for the latest successful release build is on the repository's GitHub Pages site at `/health.html`.

The smoke runner copies the minimum vault data into a temporary directory before product
code is imported. It uses a temporary home, disables analytics, never reads credential or
`.env` files, redacts secret-like config values before child journeys, never contacts the
network, and never writes into the live vault. Task code and Dex-owned MCP code run from a
read-only snapshot of the installed release. Unmodified Dex-owned local Python MCP servers
are started automatically. Custom commands, remote or npm servers, symlinks, and modified
shipped servers remain structural-only unless a custom local Python server has the exact
user-owned trust record described below.

A remote server, another program such as an npm tool, and a custom server without a trust
record are listed as `SKIPPED`. Dex never starts them, so they do not stop the check from
reading `OK`. Verified servers are started up to three at a time, each in its own temporary
vault folder. One of Dex's own servers that cannot be confirmed against the installed
release, or that the scan ran out of time to start or finish starting on a slow computer,
reads `UNKNOWN`, and so does the check as a whole.

### Trusting your own servers

`/create-mcp` can optionally check a custom local Python MCP server once, then separately
offer recurring startup checks. The recurring choice defaults to no. Before asking, Dex
shows the MCP name, vault-relative `.py` path, and SHA-256 content hash. The consent text is
literal: this runs `<file>` with your user permissions (nightly and in deep scans), and
trusts whatever it imports.

Only a `custom-*` entry using Dex's current Python interpreter with exactly one `.py`
argument can be trusted. `-c`, `-m`, extra arguments, configured environment variables,
remote/HTTP servers, npm/npx commands, and other binaries are never eligible. The entry's
configured `env` is ignored during the startup check.

Consent is stored in the user-owned, gitignored `System/trusted-mcps.yaml`; the shipped
`System/trusted-mcps.example.yaml` is only a template. Dex binds all three identities: the
registry name must equal the `.mcp.json` name, both normalized paths must match, and the
opened file bytes must match the recorded hash. It opens every path component without
following links, hashes and copies from that same open file, and executes only the private
copy. A missing file, link anywhere in the path, changed hash, invalid registry, or command
shape mismatch stays `UNKNOWN` and does not run. Re-run `/create-mcp` to bless changed
content again.

Customization failures name the exact user-owned file to fix. Dex only suggests an
update or rollback for failures in unmodified Dex-owned code.

### Nightly self-checks

Run `.scripts/install-smoke-automation.sh` once to install the macOS nightly check. At
03:15 it exercises Dex's five isolated smoke journeys and records the latest result in
`System/.smoke-last-run.json`, with up to 120 versioned runs in
`System/.dex/smoke-history.jsonl`.

When a journey breaks, the next session start names it and points to `/dex-doctor`.
The daily plan also includes a system-health line only while a broken result is present.
The doctor's quick `smoke.history` check narrows the change window and reports only
matching configuration/custom-skill modification times or a Dex version change. The
automation heartbeat lives at `.scripts/logs/smoke-nightly.log`.

When a check stays broken across runs and points to a defect in Dex itself rather than
local setup, Doctor offers to report it through `/feedback`. That is not the only route:
the persona's "Something in Dex Is Broken (Natural Language Triggers)" block in `CLAUDE.md`
(shipped v1.94.0) routes ordinary descriptions of a fault to the same place, and routes
setup problems back to Doctor instead. The user-facing troubleshooting path is documented
in `Dex_System_Guide.md` under "Troubleshooting: When Something Seems Broken".

---

## Design Constraints

### What Cursor/Claude Code Can't Do

Understanding these constraints explains why Dex is designed the way it is.

#### 1. No Edit Tracking

**Constraint:** Claude can't "see" when you manually edit a file. If you change `03-Tasks/Tasks.md` directly, Claude doesn't know until it reads the file again.

**Implication:** Can't do "smart diffing" or "real-time sync." Must rely on explicit reads.

**Dex's approach:** MCP servers are "write APIs" - they handle edits deterministically. If you manually edit, just tell Claude "task X is done" and MCP syncs everywhere.

#### 2. No Internal Hooks

**Constraint:** Can't trigger logic "when file changes" or "when task completes." No event listeners.

**Implication:** Can't do automatic background syncing without external orchestration.

**Dex's approach:** Use macOS LaunchAgents for scheduled tasks (e.g., Granola sync every 24 hours).

#### 3. Limited Memory Between Sessions

**Constraint:** Each chat session starts fresh. Claude only remembers what's in:
- `CLAUDE.md` (loaded every session)
- Session start hook output
- Files it explicitly reads

**Implication:** Can't "accumulate knowledge" across sessions without writing to files.

**Dex's approach:**
- Session learnings → written to files
- Strategic context → injected via session start hook
- Preferences → stored in `System/user-profile.yaml`

#### 4. No Background Processes

**Constraint:** Claude isn't a daemon. It only runs when you're chatting.

**Implication:** Can't "auto-sync Granola every hour" from within Cursor.

**Dex's approach:** Use macOS LaunchAgents (`.scripts/meeting-intel/`) for background automation. Claude processes the results when you check in.

### What Cursor/Claude Code Is Good At

#### 1. File Operations

**Strength:** Reading, writing, searching files is fast and reliable.

**Dex's leverage:** Everything is files. Tasks, meetings, people, goals - all markdown. Claude navigates this effortlessly.

#### 2. Natural Language Understanding

**Strength:** Claude can parse messy input ("I finished the API thing with John") and map to structured operations.

**Dex's leverage:** User speaks naturally. Claude translates to MCP calls. No rigid forms or syntax.

#### 3. Contextual Reasoning

**Strength:** Claude can synthesize information across multiple files (meeting notes + person pages + calendar + tasks) to generate insights.

**Dex's leverage:** Daily plan isn't a template, it's a synthesis. "You have a 1:1 with John at 2pm. He mentioned being blocked on API auth in your last meeting. That task is still open. Want to prep a solution?"

#### 4. Tool Composition

**Strength:** Claude can chain tool calls (read file → call MCP → write file → read another file).

**Dex's leverage:** Skills orchestrate complex workflows. `/process-meetings` calls Granola MCP, parses output, creates tasks via Work MCP, updates person pages, all in one flow.

### Design Principles (Based on Constraints)

1. **Files as state, MCP as operations:** Files store data, MCP provides business logic
2. **Lazy loading:** Only load context when needed (skills, person pages)
3. **Idempotency:** MCP operations can be retried safely (e.g., `create_task` checks for duplicates)
4. **Explicit over implicit:** User says "mark task done" rather than system inferring completion
5. **External orchestration:** Use OS-level tools (LaunchAgents) for background work
6. **Progressive enhancement:** Core workflows work without integrations (Calendar, Granola optional)

---

## Appendix: Key Files Reference

### Core Configuration

- `CLAUDE.md` - Main AI behavior instructions
- `System/user-profile.yaml` - User preferences, company info, communication style
- `System/pillars.yaml` - Strategic pillars (focus areas)
- `.claude/settings.json` - Claude Code hook and permission settings

### Skills

- `.claude/skills/[skill-name]/SKILL.md` - All skills follow this structure
- `.claude/skills/_available/` - Role-specific skills (not loaded by default)

### Hooks

- `.claude/hooks/person-context-injector.cjs` - Injects person context on file read
- `.claude/hooks/company-context-injector.cjs` - Injects company context on file read
- `.claude/hooks/session-start.sh` - Shows strategic context at session start
- `.claude/hooks/session-end.sh` - Cleanup/archiving on session end

### MCP Servers

- `core/mcp/task_server.py` - Work management (tasks, priorities, goals)
- `core/mcp/career_server.py` - Career development
- `core/mcp/resume_server.py` - Resume/LinkedIn building
- `core/mcp/dex_improvements_server.py` - System improvement ideas

### Background Automation

- `.scripts/meeting-intel/sync-from-granola.cjs` - Daily Granola sync
- `.scripts/meeting-intel/com.dex.meeting-intel.plist` - LaunchAgent config

### Templates

- `System/Templates/Person_Page.md` - Person page structure
- `System/Templates/Company.md` - Company page structure
- `System/Templates/Career_Evidence_*.md` - Career evidence templates

---

## Contributing & Customization

### Forking Dex

Want to adapt Dex for your use case? Key customization points:

1. **Pillars:** Edit `System/pillars.yaml` to match your focus areas
2. **Folder structure:** Keep PARA (it's battle-tested), but adjust subdirs (e.g., add `05-Areas/Customers/`)
3. **Skills:** Create role-specific skills in `.claude/skills/` (see `anthropic-skill-creator` skill)
4. **MCP servers:** Add integrations for your tools (Notion, Linear, etc.) - see `.claude/reference/mcp-servers.md`

### Pi Extension Development

Building custom TUI components, widgets, or interactive UIs in Pi?

**Read this FIRST:** `06-Resources/Dex_System/Pi_TUI_Reference.md`

This reference contains:
- Critical rules (line width truncation, component interface, theme usage)
- Common patterns (selection dialogs, widgets, async operations)
- Common mistakes (documented from real bugs)
- API quick reference
- Working code examples

**Why this matters:** Pi TUI has strict rules. Skipping the reference leads to crashes and wasted debugging time.

### Best Practices

- **Don't edit canonical files manually:** Use MCP tools to ensure syncing works
- **Backup regularly:** `git commit` daily (or use `.claude/hooks/session-end.sh` to auto-commit)
- **Document learnings:** Use `System/Session_Learnings/` to capture improvements
- **Read Pi TUI Reference before TUI work:** See above - mandatory for extension development

---

## Questions or Issues?

This guide assumes you're comfortable with:
- Python/JavaScript basics
- Command line tools
- Git version control
- MCP protocol concepts

If you get stuck, check:
- `06-Resources/Dex_System/Dex_System_Guide.md` (user-facing guide)
- `06-Resources/Dex_System/Dex_Jobs_to_Be_Done.md` (why each piece exists)
- `.claude/reference/mcp-servers.md` (MCP setup details)

---

*This guide is a living document. As Dex evolves and Claude Code gains new capabilities, this will be updated to reflect best practices.*
