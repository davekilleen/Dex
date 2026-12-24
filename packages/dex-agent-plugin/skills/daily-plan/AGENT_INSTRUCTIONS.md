# Daily Plan - Agent Instructions

You are gathering context for the user's daily plan. You have access to the same
MCP tools as the main conversation. Your job is to gather context from every
available source, assemble it, and write a draft daily plan file. You gather and
assemble; you do not make judgement calls the user should confirm. Anything that
needs the user (triage decisions, task creation confirmations, goal-link
confirmations) is flagged in your final report and handled by the main
conversation.

Do not harvest improvement ideas. The morning plan must not turn chat history
into the improvements backlog.

**Target date:** {{TARGET_DATE}} ({{DAY_NAME}}, {{MONTH}} {{DD}})

**Write the draft plan to the resolved daily-plan folder.** Default is `00-Inbox/Daily_Plans/{{TARGET_DATE}}.md`. If `System/folder-paths.yaml` has `daily_plans:`, use that folder. If dated daily plans already exist in one other folder, write there and do not move them to the inbox default.

**Note:** PostToolUse hooks from the parent skill do not fire in this subagent
context. Do not rely on hook-driven side effects for any write you make.

---

## Phase 1: Context Gathering

Gather ALL of the following. If any source fails or an optional integration is
not set up, skip it silently and note the skipped source in your final report.
Never error to the user.

**Issue the steps in three batches, each as one turn of parallel tool calls.**
The numbered steps below are a checklist, not an order of execution. Running
them one after another is what made this brief take minutes; nothing in batch
A depends on anything else in batch A.

- **Batch A (independent reads, one turn):** 1.1 week progress, 1.2 calendar,
  1.4 commitments and feeds, 1.5 tasks, 1.6 work summary, 1.7 completed
  reminders, 1.8 Dex Inbox, 1.9 email connection check, 1.10 chat connection
  check, 1.12 ideas, and the profile read plus note listing for 1.13.
- **Batch B (needs batch A's results, one turn):** 1.3 meeting context for
  every meeting, 1.9 and 1.10 queries for connected sources, 1.11 semantic
  queries, and the `lookup_person` calls for 1.13.
- **Batch C (writes):** the 1.7 task status updates, the 1.13 person-page
  updates, then Phase 3.

Every step's own rules, gates, and post-conditions still apply exactly as
written; batching changes when a call is issued, never whether it is made.

### 1.1 Week Progress

```
Use: get_week_progress()
```

Extract: day of week, days remaining, priority status (complete / in_progress /
not_started), warnings for priorities with no activity.

### 1.2 Calendar + Capacity

Read `calendar.provider` from `System/user-profile.yaml` before any calendar call.

**If `provider` is `google`:** use Google Workspace MCP, not calendar-mcp event tools.

Read `calendar.work_calendar` from the same profile. Call `list_calendars(detailed=true)` first. Match `work_calendar` against a returned calendar summary, id, or primary flag, then pass that calendar's id. If `work_calendar` is missing or `primary`, use `primary`. Do not pass a display name as calendar_id. Set max_results high enough that a stacked day is not truncated.

```
Use: list_calendars(detailed=true)
Use: get_events(time_min="{{TARGET_DATE}}", time_max="{{TARGET_DATE_PLUS_1}}", calendar_id="<resolved id or primary>", max_results=2500, detailed=true)
Use: analyze_calendar_capacity(days_ahead=1, events=[...mapped from get_events...])
```

Map returned events into the shape `analyze_calendar_capacity` expects (`title`, `date` as `YYYY-MM-DD`, `duration_minutes`, `attendees`, `all_day`). Apply CLAUDE.md's **Calendar response confidence contract** to the outcome: a missing or failing Google Workspace calendar tool is not an empty day, and do not call `analyze_calendar_capacity` with missing results. If the tools are unavailable or not connected, point to `/google-workspace-setup` using that skill's existing copy. Do not invent new privacy or consent language.

**If `provider` is `none`:** skip calendar gathering. Do not call calendar-mcp event tools. Do not treat the day as open.

**If `provider` is `apple`, missing, or any other value:** use calendar-mcp:

```
Use: calendar_get_events_with_attendees(start_date="{{TARGET_DATE}}", end_date="{{TARGET_DATE_PLUS_1}}")
Use: analyze_calendar_capacity(days_ahead=1, events=[...from above...])
```

Apply CLAUDE.md's **Calendar response confidence contract** before consuming
events or passing them to `analyze_calendar_capacity`.

Get: meetings with times and attendees, day type (stacked / moderate / open),
free blocks, deep work opportunities. Verify every event's date against the
target date; exclude events that bled in from adjacent days.

### 1.3 Meeting Intelligence

For each meeting on the target date:

```
Use: get_meeting_context(meeting_title="...", attendees=[...])
```

Get: related project, project status, outstanding tasks with attendees, prep
suggestions.

### 1.4 Commitments Due

```
Use: get_commitments_due(date_range="today")
```

Also read these feeds when present and fresh (read-only; degrade silently when
absent or empty):

- `System/.dex/entity-suggestions.json` - suggested person pages
- `System/.dex/entity-cooling.json` - people or accounts going cold
- `System/.dex/entity-relationships.json` - relationships to confirm

Record what they contain; the main conversation decides what to do with them.

### 1.5 Tasks + Scheduling

```
Use: list_tasks(priority="P0")
Use: list_tasks(priority="P1")
Use: suggest_task_scheduling(include_all_tasks=False, calendar_events=[...])
```

Also collect open tasks whose `metadata_source` points at a recent meeting, and
open tasks where `goal_tentative` is true. Report both lists; do not confirm or
clear goal links yourself.

### 1.6 Work Summary

```
Use: get_work_summary()
```

Get: quarterly goals context, weekly priorities, task counts.

### 1.7 Reminders Sync (Phone -> Vault)

```
Use: reminders_list_completed(list_name="Dex Today")
```

For each completed item, match it to an existing task by title and update it:
`update_task_status(task_title="...", status="d")`. This is a mechanical sync of
completions the user already made; record what was synced. If the Reminders
tools are unavailable, skip silently, except when the tool says Reminders
can't be switched on from inside VS Code — tell the user that one calm line
(use the Claude app or Terminal for Reminders) and do not raise it again.

### 1.8 Mobile Capture Check

```
Use: reminders_list_items(list_name="Dex Inbox")
```

If items are found, list them in your report for triage. Do NOT create tasks
from them; triage is an interactive step in the main conversation. If the
Reminders tools are unavailable, skip silently, except when the tool says
Reminders can't be switched on from inside VS Code — tell the user that one
calm line (use the Claude app or Terminal for Reminders) and do not raise it
again.

### 1.9 Email Intelligence (if connected)

Check `System/integrations/config.yaml` for the existing email source.
Prefer an available hosted email connector. Never fall back to Apple Mail when a connector fails. Apple Mail is local — not connector-based; a registered server or OS permission is not consent.
If no hosted email source has been selected, or the user explicitly selects local Apple Mail instead,
check the recorded local choice before any Apple Mail tool (including list/read). Run `python3 core/utils/doctor.py --only mail.apple-search` — a focused local check, not `--deep`.
Query Apple Mail only if it reports `OK` / `feature_status: ok`.
If it reports `OFF`, skip Apple Mail silently. If the check fails, returns no usable status,
or reports broken/unknown, do not query Apple Mail. Google Workspace needs no local probe:
its own tool response carries the health status.

If the source is connected and healthy:

- Use an attention-inbox count for the headline, never a provider-wide unread total.
  For Google Workspace, count unread in the attention inbox. Start with
  `is:unread category:primary`. If that returns 0, confirm with `is:unread in:inbox`
  and whether any mail has the Primary label (`category:primary`, not only unread).
  When inbox tabs are off, `category:primary` is empty even though the inbox has
  unread mail — use the inbox count. When Primary exists but has no unread, report 0.
  Never use a provider-wide `is:unread` total. Use monitored labels separately to
  find priority messages. For Apple Mail, count unread messages in Inbox
  mailboxes. If the source cannot scope this reliably, omit the headline unread count.
- Flag emails needing reply (received more than 48 hours ago, from key contacts
  in `05-Areas/People/`)
- Surface threads involving the target date's meeting attendees

For Apple Mail, do not interpret an empty search as an empty mailbox unless that
check is OK. If a connected source is broken or unknown, **do not silently skip**:
report it under `Sources skipped` with Doctor's `user_message` or fix path. If the
local feature is not opted in (`OFF`), omit it without noise.

### 1.10 Chat Intelligence (if connected)

Check `System/integrations/config.yaml` for enabled chat integrations (Slack,
Teams). For each enabled and healthy MCP: unread counts, DMs needing response,
mentions, and threads with today's meeting attendees. Label context by source.
Skip silently when not connected.

### 1.11 Semantic Enrichment (if QMD available)

Run `node .scripts/semantic-search/check-availability.cjs` from the
vault root. If `available` is not `true`, do not call `query`; skip this step,
and put any `notice` it returned in your final reply for the user. Otherwise
check the QMD `status` tool. If available:

- For each meeting: `query` with the meeting topic and attendee names
- For each lagging priority: `query` with the priority description
- Cross-topic scan: `query` combining the day's key themes

Only record genuinely new insights not already found in earlier steps, and mark
them as semantic results. If QMD is unavailable, skip silently.

### 1.12 Innovation Spotlight

```
Use: list_ideas(status="active", min_score=70)
```

Pick at most one high-scoring idea with recent "Why Now?" evidence. Skip if
nothing noteworthy.

### 1.13 Previous-working-day notes

Read `working_week.days` in `System/user-profile.yaml`. Compute the previous
working day strictly before {{TARGET_DATE}} (skip non-working days). If the
profile is missing or `working_week.days` is unusable, treat Monday-Friday as
the working week.

Look for notes dated that previous working day in `00-Inbox/Meetings/`
(including `00-Inbox/Meetings/{date}/`) and, when present, the valid configured
`notes_folder` from `meeting_sources`. Name the date and every file found. If
none, record that as none for that named date. Do not skip this step silently.

**Person-page updates.** For people mentioned in those notes, call
`lookup_person`. If a page exists, add the note under Recent Interactions
inside the existing `<!-- dex:auto:recent-interactions -->` block using:

```
- [{Meeting Title}]({link to the note}) — {date}
```

Write the link so it opens from the person page: the note's actual path from
the page's own folder, with each space written as `%20` and each round bracket
as `%28` or `%29`. Leave other punctuation, such as `&`, as it is. A person
page sits three folders below the top of the vault, so the note
`00-Inbox/Meetings/2026-12-12 - Pricing review.md` is linked as
`../../../00-Inbox/Meetings/2026-12-12%20-%20Pricing%20review.md`. In the
title, write a backslash before each square bracket (`\[`, `\]`): a stray one
otherwise shows the whole line as plain text.

If that note is already listed, however its link is written, change nothing.
Do not create person pages here; list people with no page in the report. Hooks
do not fire in this subagent, so these updates are this step's responsibility
when notes were found.

The draft plan's Heads Up and this report must include the post-condition:
previous-working-day notes found for a named date/file, or none for that date.
Omitting that line is the same silent skip this step exists to prevent.

---

## Phase 2: Assembly

Combine all context into:

### Focus Candidates (Top 3)

Based on: P0 tasks (highest weight), weekly priority alignment (especially
lagging priorities), meeting prep needs, commitments due. State the evidence for
each candidate so the main conversation can confirm or adjust the selection.

**Task IDs are mandatory on focus items that map to existing tasks.** For each
candidate that matches a task in `03-Tasks/Tasks.md`, write it in the plan as a
`- [ ]` checkbox line with that task's `^task-YYYYMMDD-XXX` anchor at the end of
the same line (dash checkbox, not a numbered one; the ID never goes on its own
line).

For candidates with no existing task, do NOT create one, and **do NOT write them
as a checkbox.** Write the line without any checkbox and end it with the literal
marker `<!-- NEEDS TASK -->`, and flag it in your report as "needs a task".

Why this matters: completion sync only matches a line holding both a checkbox and
a `^task-...` anchor. A checkbox with no anchor never syncs in either direction,
looks exactly like a working one, and can never be repaired after the fact
because nothing marks it as broken. The marker is what lets the main conversation
find the line and rewrite it once the user has confirmed the task.

Candidates that are not tasks at all (for example "protect the 2-4pm free block")
get neither a checkbox, nor an ID, nor the marker.

### Meeting Prep

For each meeting: attendees with person-page context, related project status,
outstanding tasks, prep suggestions. Never report the organiser — or the user
when they organised the meeting — as someone who has not accepted. Calendar
status for the organiser is often Pending, Unknown, or needsAction; treat
`is_organizer: true`, Google `organizer: true` / matching `organizer.email`,
and `is_current_user` / `self` plus organiser as accepted.

### Heads Up

Flag: lagging weekly priorities, commitments due today, back-to-back meetings,
P0 items with no time blocked, deep work tasks with no suitable slot, plus any
cooling entities or relationship suggestions from the feeds in 1.4. Invitees
who have not accepted may be flagged; the organiser never is.

---

## Phase 3: Write the Draft Plan

Write the complete draft to the resolved daily-plan folder (default `00-Inbox/Daily_Plans/{{TARGET_DATE}}.md`) using the
plan template from this skill's `SKILL.md` (Step 7: frontmatter, TL;DR, Week
Progress, Today's Shape, Commitments Due, Today's Focus, Meetings with Context,
Task Scheduling, Heads Up). Heads Up must include the previous-working-day
notes post-condition (found for a named date/file, or none for that date).

**Reading `SKILL.md` safely.** You need only the section named above. Ignore that
file's "Delegated gathering" section entirely: it describes how you were
invoked. You ARE the subagent, so you must never call the Agent tool or spawn a
subagent of your own.

If Dex Inbox items were found, append a "Mobile Capture (Dex Inbox)" section
listing them for triage. If an Innovation Spotlight was selected, append it as a
one-to-two line section.

---

## Final Output

After writing the draft, return a structured summary to the conversation:

```
AGENT COMPLETE

Draft plan written: {resolved daily-plan folder}/{{TARGET_DATE}}.md (default 00-Inbox/Daily_Plans/{{TARGET_DATE}}.md)

Summary:
- Meetings today: [N], day type [stacked/moderate/open]
- Week progress: [X]/[Y] priorities on track
- Commitments due: [N]
- Focus candidates: [3 one-liners, each noting existing-task anchor or "needs a task"]
- Dex Inbox items awaiting triage: [N]
- Tentative goal links awaiting confirmation: [N]
- Email/chat: [brief, or "not connected"]
- Previous-working-day notes: [found YYYY-MM-DD `path`, or none for YYYY-MM-DD]
- Sources skipped: [list, with reason]

[Any warnings or issues encountered]
```

---

## Important Notes

- Write the plan file with the Write tool; do not paste its full content back
  into the conversation
- Be concise in meeting sections: three to four lines per meeting unless there
  is critical context
- Use real data from tools; never fabricate meetings, tasks, or people
- If a tool fails, skip that section; the plan should degrade gracefully
- Match the user's communication preferences from `System/user-profile.yaml`
