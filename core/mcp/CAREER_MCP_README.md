# Career MCP Server

## Overview

The Career MCP Server provides deterministic data aggregation for career development, making the `/career-coach` command faster, more consistent, and trackable over time.

## What It Does

**Core Philosophy:** MCP handles data aggregation → LLM interprets and coaches

Instead of having the LLM read and parse 20+ evidence files every assessment, the MCP server:
- Scans and structures evidence files systematically
- Parses career ladder into competency requirements
- Maps evidence to competencies with coverage statistics
- Tracks evidence trends over time

## Architecture

```
core/mcp/
├── career_server.py          # Main MCP server with 8 tools
└── career_parser.py          # Parsing utilities (dates, markdown, matching)
```

## The 8 Tools

### 1. `scan_evidence()`
**Purpose:** Aggregate all career evidence files with structured parsing

**Example:**
```json
{
  "date_range": "last-6-months",
  "category": "Achievements"
}
```

**Returns:**
- Total file counts by category and date
- Parsed evidence with extracted fields (skills, impact, ladder alignment)
- Last modified timestamps

### 2. `parse_ladder()`
**Purpose:** Parse career ladder into structured competency tree

**Returns:**
- Current and target levels
- List of competencies with requirements
- Competency count

Reads the `## Target Level: <level>` section. Each `###` heading with bullets is a
competency; if there are none, each top-level item of a plain list (`-`, `*` or
numbered) is one. If nothing can be read, this tool, `skills_gap_analysis()` and
`promotion_readiness_score()` say so instead of answering with zero skills.

### 3. `analyze_coverage()`
**Purpose:** Map evidence to competencies and calculate coverage

**Example:**
```json
{
  "date_range": "last-12-months",
  "include_examples": true
}
```

**Returns:**
- Coverage by competency (strong/moderate/weak/none)
- Evidence counts per competency
- Under-documented vs well-documented areas
- Example files demonstrating each competency

### 4. `timeline_analysis()`
**Purpose:** Track evidence trends and growth velocity

**Example:**
```json
{
  "period": "last-12-months",
  "group_by": "quarter"
}
```

**Returns:**
- Evidence density by period
- Competency trends (increasing/stable/decreasing)
- Staleness flags (no evidence in 90+ days)
- Growth velocity (accelerating/stable/decelerating)

### 5. `scan_work_for_evidence()`
**Purpose:** Find finished work that could become evidence

**Returns:**
- Quarter goals marked `**Status:** Done` or at 80% progress or more (and goals carrying a career goal or skills)
- A goal is a numbered heading, or a bulleted line that ends in its goal ID, such as
  `- Open the Lisbon office · Done ^Q4-2026-goal-4`. A bulleted goal is Done when its line says
  `· Done` or a `Status: Done` line is nested under it
- Finished tasks from the task list, this week's page and `07-Archives/Tasks/Completed_*.md`
- Long lists come 100 at a time; `limit` and `offset` fetch the rest

`impact_level` filters goals only, and keeps a finished goal that has no rating.
`date_range` filters tasks by completion date; undated ticks are kept. `this-quarter` is the calendar
quarter, and a filter that cannot be read is refused.

### 6. `skills_gap_analysis()`
**Purpose:** Compare the ladder's competencies with skills named on goals and tasks and with matching career evidence.

If local semantic search (qmd) is available, Dex also checks its top three
matches per skill. Only matches from this vault's career evidence folder
with a score of at least 0.35 count. The ladder itself and keyword fallback
results do not count. `semantic_evidence` gives the qmd address, matching
text and score; `semantic_search_used` means a match contributed to the answer.

If local search is installed but its models are not downloaded, Dex does not
search and does not download them. `semantic_search_notice` then says that
setup is unfinished and how to finish it.

After these checks, all skills share one 30-second search budget.
If it runs out, Dex keeps matches already found and still uses the goal and
task tags for every skill.

### 7. `generate_evidence_from_work()`
**Purpose:** Write an achievement note from a quarter goal or a finished task

Nothing is written when the work cannot be read and no `title` is given, and an
existing note is never overwritten. A note carries the finish date the work
records, or says it is unknown.

A goal's note opens with its success text: the sentence, or the list, right below
`**What success looks like:**`. Under a heading goal a sentence ends at the next list
item, and a list ends at the goal's own details, such as `- **Impact level:** high`.

### 8. `promotion_readiness_score()`
**Purpose:** Score readiness from evidence, high-impact goals, skills and time in role

Needs `Career_Ladder.md` (created by `/career-setup`); without it no score is given.
If no target-level expectations can be read from it, no score is given either.

## How `/career-coach` Uses It

### Before (LLM-only):
1. Read 20+ evidence files individually (expensive, slow)
2. LLM synthesizes patterns (inconsistent results)
3. Generate assessment (varies each run)

### After (with MCP):
1. Call `scan_evidence()` → aggregated data in milliseconds
2. Call `parse_ladder()` → structured competency tree
3. Call `analyze_coverage()` → evidence-to-competency mapping
4. LLM interprets structured data → coaching insights (fast, consistent)

## Benefits

✅ **10x faster** - Evidence scanning without reading every file  
✅ **Consistent** - Same data → same baseline every time  
✅ **Trackable** - Compare coverage "June vs December"  
✅ **Complete** - Systematic discovery, nothing missed  
✅ **Flexible** - Handles template variations gracefully

## Configuration

Already added to `System/.mcp.json.example`:

```json
{
  "career-mcp": {
    "type": "stdio",
    "command": "python",
    "args": ["{{VAULT_PATH}}/core/mcp/career_server.py"],
    "env": {"VAULT_PATH": "{{VAULT_PATH}}"}
  }
}
```

## Testing

Run the career tests from the repository root:
```bash
pytest core/tests/test_career_finished_work.py core/tests/test_career_promotion_readiness.py
```

## Data Flow Example

**User runs `/career-coach` → Promotion Assessment mode:**

```
1. MCP: scan_evidence()
   → Returns: "42 files, 8 in Q4, 15 in Q3..."

2. MCP: parse_ladder()
   → Returns: "8 competencies: Technical Depth, Product Strategy..."

3. MCP: analyze_coverage()
   → Returns: "Technical Depth: 2 examples (weak), Product Strategy: 8 examples (strong)..."

4. LLM receives structured data:
   "Based on your evidence:
    - Strong: Product Strategy (8 examples)
    - Weak: Technical Depth (only 2 examples)
    
    Let's explore ways to strengthen Technical Depth evidence..."
```

## What It Doesn't Do

❌ Judge evidence quality (LLM coaches)  
❌ Make recommendations (LLM advises)  
❌ Predict timeline (too context-dependent)

The readiness score is a fixed tally to discuss, not a decision.

The MCP provides **data**, the LLM provides **wisdom**.

## Template Compatibility

Works with career evidence templates:
- `System/Templates/Career_Evidence_Achievement.md`
- `System/Templates/Career_Evidence_Feedback.md`

Gracefully handles:
- Missing fields (uses defaults)
- Free-form content (extracts what it can)
- Non-standard formatting (falls back to filename/date)

## Future Enhancements

Potential additions (not yet implemented):
- LLM-powered semantic matching for ambiguous competencies
- Evidence quality metrics (requires subjective judgment)
- Automatic extraction from meeting notes
- Visual timeline charts

## Success Metrics

Track these to validate value:
- Speed: Evidence scanning <1 second vs previous 10+ seconds
- Consistency: Same data → identical coverage analysis
- Completeness: 100% evidence discovery vs potential misses
- Utility: User prefers MCP-powered assessments

---

**Built:** January 2026  
**Status:** Production-ready  
**Integration:** `/career-coach` command
