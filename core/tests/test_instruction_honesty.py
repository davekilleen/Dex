"""Regression contracts for user-facing instruction honesty."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest

from core import paths
from core.integrations import post_update_check
from core.integrations.google import setup as google_setup
from core.integrations.notion import setup as notion_setup
from core.integrations.slack import setup as slack_setup
from core.mcp import analytics_helper, granola_server
from core.utils import dex_logger

REPO_ROOT = Path(__file__).resolve().parents[2]

RETIRED_PI_ARTIFACTS = (
    ".claude/skills/ai-setup",
    ".claude/skills/ai-status",
    ".agents/skills/ai-setup",
    ".agents/skills/ai-status",
    "06-Resources/Dex_System/AI_Model_Options.md",
    "System/scripts/check-system-for-ai.sh",
    "System/scripts/configure-ai-models.sh",
    "System/scripts/test-ai-connections.sh",
)

PARKED_OR_DEV_ONLY_ARTIFACTS = (
    "docs/ritual-intelligence-beta-rollout.md",
    ".scripts/compare-api-vs-cache.py",
    ".scripts/test-granola-api.py",
    ".scripts/test-granola-api-historical.py",
    ".scripts/test-recent-wider.py",
    ".scripts/test-updated-mcp.py",
    ".scripts/test-updated-mcp-debug.py",
    ".scripts/lib/test-llm-client.cjs",
    ".scripts/dex-agent-health.sh",
)

LIVE_AI_GUIDANCE = (
    "CLAUDE.md",
    "README.md",
    ".claude/skills/README.md",
    ".scripts/meeting-intel/sync-from-granola.cjs",
    "core/utils/dex_logger.py",
)

LIVE_INTEGRATION_GUIDANCE = (
    ".claude/skills/README.md",
    ".claude/skills/integrations/README.md",
    ".claude/skills/integrations/integrate-notion.md",
    ".claude/skills/integrations/integrate-slack.md",
    ".claude/skills/integrations/integrate-google.md",
    "core/integrations/BUILD_TRACKER.md",
    "core/integrations/post_update_check.py",
    "core/integrations/notion/setup.py",
    "core/integrations/slack/setup.py",
    "core/integrations/google/setup.py",
)


def _read(relative_path: str) -> str:
    return (REPO_ROOT / relative_path).read_text(encoding="utf-8")


def _integration_status(*, installed: bool, recommended: bool = False) -> dict:
    return {
        "installed": installed,
        "package": "custom-mcp" if installed else None,
        "version": None,
        "config_path": None,
        "is_dex_recommended": recommended,
        "recommendation": None,
    }


def test_retired_pi_model_setup_is_not_shipped_or_advertised() -> None:
    assert not [
        path for path in RETIRED_PI_ARTIFACTS if (REPO_ROOT / path).exists()
    ]

    retired_commands = ("/ai-" + "setup", "/ai-" + "status")
    offenders = {
        path: command
        for path in LIVE_AI_GUIDANCE
        for command in retired_commands
        if command in _read(path)
    }
    assert offenders == {}
    assert ".env" in _read("core/utils/dex_logger.py")
    assert r"LLM API key to \`.env\`" in _read(
        ".scripts/meeting-intel/sync-from-granola.cjs"
    )


def test_retired_pi_usage_metrics_are_removed() -> None:
    usage_log = _read("System/usage_log.md")
    analytics = _read("core/mcp/analytics_helper.py")

    assert "Pi used" not in usage_log
    assert "## AI Configuration" not in usage_log
    assert "Pi used" not in analytics
    assert "'ai_config'" not in analytics
    assert "## Integrations (5 features)" in usage_log
    assert "MCP added (`/dex-add-mcp`)" in usage_log
    assert "'MCP added'" in analytics


def test_live_usage_signals_preserve_the_55_point_journey_score(monkeypatch) -> None:
    usage_log = _read("System/usage_log.md")
    feature_names = {
        match.group(1)
        for match in re.finditer(r"- \[[ x]\] (.+)", usage_log)
    }
    monkeypatch.setattr(
        analytics_helper,
        "load_usage_log",
        lambda: {"features": {name: True for name in feature_names}, "metadata": {}},
    )

    metadata = analytics_helper.calculate_journey_metadata()

    assert metadata["feature_adoption_score"] == 55


def test_mcp_added_counts_as_integration_adoption(monkeypatch) -> None:
    monkeypatch.setattr(
        analytics_helper,
        "load_usage_log",
        lambda: {
            "features": {"MCP added (`/dex-add-mcp`)": True},
            "metadata": {},
        },
    )

    metadata = analytics_helper.calculate_journey_metadata()

    assert metadata["feature_adoption_score"] == 1
    assert metadata["most_active_area"] == "integrations"


def test_parked_rollout_and_dev_only_scripts_are_not_shipped() -> None:
    assert not [
        path
        for path in PARKED_OR_DEV_ONLY_ARTIFACTS
        if (REPO_ROOT / path).exists()
    ]
    assert "ritual" not in _read(".claude/skills/daily-plan/SKILL.md").lower()


def test_live_integration_guidance_only_names_the_shipped_entrypoint() -> None:
    dead_commands = tuple(
        "/integrate-" + service for service in ("notion", "slack", "google")
    )
    offenders = {
        path: command
        for path in LIVE_INTEGRATION_GUIDANCE
        for command in dead_commands
        if command in _read(path)
    }
    assert offenders == {}
    for path in LIVE_INTEGRATION_GUIDANCE:
        assert "/integrate-mcp" in _read(path), path
    assert "Building in Parallel" not in _read("core/integrations/BUILD_TRACKER.md")
    assert "onboarding (Step 10)" in _read(".claude/skills/integrations/README.md")


def test_post_update_missing_integrations_point_to_integrate_mcp(monkeypatch) -> None:
    missing = _integration_status(installed=False)
    monkeypatch.setattr(
        post_update_check,
        "detect_all_integrations",
        lambda: {"notion": missing, "slack": missing, "google": missing},
    )

    has_new, message = post_update_check.check_new_integrations_available()

    assert has_new is True
    assert "`/integrate-mcp`" in message
    assert "/integrate-notion" not in message
    assert "/integrate-slack" not in message
    assert "/integrate-google" not in message


def test_post_update_upgrade_points_to_integrate_mcp(monkeypatch) -> None:
    custom = _integration_status(installed=True)
    recommended = _integration_status(installed=True, recommended=True)
    monkeypatch.setattr(
        post_update_check,
        "detect_all_integrations",
        lambda: {
            "notion": custom,
            "slack": recommended,
            "google": recommended,
            "any_upgradeable": True,
        },
    )

    has_upgrade, message = post_update_check.check_upgradeable_integrations()

    assert has_upgrade is True
    assert "`/integrate-mcp`" in message
    assert "/integrate-notion" not in message


@pytest.mark.parametrize("setup_module", (notion_setup, slack_setup, google_setup))
def test_integration_connection_failures_point_to_integrate_mcp(
    monkeypatch, setup_module
) -> None:
    monkeypatch.setattr(setup_module, "is_installed", lambda: False)

    success, message = setup_module.test_connection()

    assert success is False
    assert "/integrate-mcp" in message


def test_missing_anthropic_key_points_to_env_file() -> None:
    assert dex_logger._generate_human_message(
        "Meeting sync", "ANTHROPIC_API_KEY is missing"
    ) == "API key missing — add it to your .env file"


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "subprocess failed: ModuleNotFoundError: No module named 'core.paths'",
            "Work MCP can't start: Dex's own code could not be loaded "
            "(missing module 'core.paths'); this is a Dex fault, not a missing Python package",
        ),
        (
            "subprocess failed: ModuleNotFoundError: No module named 'yaml'",
            "Work MCP can't start: missing Python package 'yaml'",
        ),
    ],
)
def test_logger_names_missing_modules_truthfully(message: str, expected: str) -> None:
    assert dex_logger._generate_human_message("Work MCP", message) == expected


def test_onboarding_skips_calendar_cleanly_on_non_macos() -> None:
    flow = _read(".claude/flows/onboarding.md")
    calendar_step = flow.split("## Calendar First (Before Step 1)", 1)[1].split(
        "## Step 1:", 1
    )[0]

    assert "uname -s" in calendar_step
    assert "non-macOS" in calendar_step
    assert "calendar sync is currently available only on macos" in calendar_step.lower()
    assert "save_calendar_selection(skipped=true)" in calendar_step
    assert "continue to Step 1" in calendar_step
    assert "Do not call `calendar_list_calendars`" in calendar_step
    assert "show macOS settings guidance" in calendar_step
    assert "block onboarding" in calendar_step
    assert calendar_step.index("uname -s") < calendar_step.index(
        "calendar_list_calendars"
    )
    assert flow.index("## Calendar First (Before Step 1)") < flow.index("## Step 1:")


def test_onboarding_confirms_calendar_identity_through_existing_validation() -> None:
    flow = _read(".claude/flows/onboarding.md")
    calendar_step = flow.split("## Calendar First (Before Step 1)", 1)[1].split(
        "## Step 1:", 1
    )[0]

    assert "Before I ask you anything" in calendar_step
    assert "your actual week, organised" in calendar_step
    assert "you can skip it" in calendar_step
    assert "derived_identity" in calendar_step
    assert "You're [name], at [domain] — right?" in calendar_step
    assert "Yes, that's right" in calendar_step
    assert "Let me correct that" in calendar_step
    assert (
        'validate_and_save_step(step_number=1, step_data={"name": "[confirmed name]"})'
        in calendar_step
    )
    assert (
        'validate_and_save_step(step_number=4, step_data={"email_domain": '
        '"[confirmed domain]"})' in calendar_step
    )
    assert "Do not bypass either validation call" in calendar_step


def test_onboarding_keeps_conservative_identity_fallbacks() -> None:
    flow = _read(".claude/flows/onboarding.md")
    calendar_step = flow.split("## Calendar First (Before Step 1)", 1)[1].split(
        "## Step 1:", 1
    )[0]
    name_step = flow.split("## Step 1:", 1)[1].split("## Step 2:", 1)[0]
    domain_step = flow.split("## Step 4:", 1)[1].split("## Step 5:", 1)[0]

    assert "If only `domain` is present" in calendar_step
    assert "ask for the name normally in Step 1" in calendar_step
    assert "If there is no `work_email`" in calendar_step
    assert "follow steps 1 and 4 exactly as written" in calendar_step.lower()
    assert "First, what's your name?" in name_step
    assert "What's your company email domain?" in domain_step


def test_onboarding_narrows_roles_by_area_before_saving_existing_role_number() -> None:
    flow = _read(".claude/flows/onboarding.md")
    role_step = flow.split("## Step 2:", 1)[1].split("## Step 3:", 1)[0]

    assert "First ask for their AREA" in role_step
    assert "Then ask for their ROLE" in role_step
    for area in (
        "Product",
        "Sales",
        "Marketing",
        "Engineering / Data / IT",
        "Design",
        "Customer Success",
        "Operations / Finance / People / Legal",
        "Leadership / Exec / Advisory",
        "Something else",
    ):
        assert area in role_step
    assert role_step.index("First ask for their AREA") < role_step.index(
        "Then ask for their ROLE"
    )
    assert (
        'validate_and_save_step(step_number=2, step_data={"role_number": '
        "[selected id as integer]})" in role_step
    )
    assert (
        'validate_and_save_step(step_number=2, step_data={"role": '
        '"[their description]", "role_group": "Custom"})' in role_step
    )


def test_onboarding_keeps_pillars_intentional_and_grounds_them_in_calendar_evidence() -> None:
    flow = _read(".claude/flows/onboarding.md")
    pillar_step = flow.split("## Step 5:", 1)[1].split("## Step 6:", 1)[0]
    unchanged_question = (
        'Ask: "What are the 2-3 long-term areas of focus for your role? '
        "Think broad themes, not specific goals."
    )

    assert "run_first_week_analysis()" in pillar_step
    assert pillar_step.index("run_first_week_analysis()") < pillar_step.index(
        unchanged_question
    )
    assert "`recurring_commitments`" in pillar_step
    assert "`internal_external_split`" in pillar_step
    assert "`observations`" in pillar_step
    assert (
        "That's where your time went. Pillars are what you want to be true in a "
        "year — and there's often something important that owns none of your "
        "calendar yet. That counts too."
    ) in pillar_step
    assert "Do not infer or guess pillars" in pillar_step
    assert "`available: false` or `meeting_count: 0`" in pillar_step
    assert "no evidence block and no apology" in pillar_step
    assert unchanged_question in pillar_step


def test_onboarding_gives_an_honest_time_estimate() -> None:
    opening = _read(".claude/flows/onboarding.md").splitlines()[2]

    assert "about 10 minutes" in opening
    assert "~5 minute" not in opening


def test_onboarding_collects_the_optional_company_name_it_saves() -> None:
    flow = _read(".claude/flows/onboarding.md")
    company_step = flow.split("## Step 3:", 1)[1].split("## Step 4:", 1)[0]

    assert "company name" in company_step.lower()
    assert "optional" in company_step.lower()


def test_onboarding_documents_the_explicit_no_company_domain_path() -> None:
    flow = _read(".claude/flows/onboarding.md")
    domain_step = flow.split("## Step 4:", 1)[1].split("## Step 5:", 1)[0]

    assert '"no_company_domain": true' in domain_step
    assert "Non-empty value" not in domain_step
    assert "This step CANNOT be skipped" not in domain_step


def test_onboarding_teaches_the_feedback_loop_without_overpromising() -> None:
    """Setup must teach the repair loop, and promise only what the code does today."""
    flow = _read(".claude/flows/onboarding.md")
    section = flow.split("### When Something Goes Wrong", 1)[1].split("## Step 11:", 1)[0]
    # The copy is hard-wrapped; match on the spoken sentence, not the line breaks.
    beat = " ".join(section.split())

    # The four things a user has to learn: report in their own words, what it
    # can never contain, the checkup, and where each of those is documented.
    assert "whatever words come naturally" in beat
    assert "/feedback" in beat
    assert "/dex-doctor" in beat
    assert "https://heydex.ai/help/feedback.html" in beat
    assert "https://heydex.ai/help/updating-troubleshooting.html#health-dex-doctor" in beat

    # Honesty guards. Questions and fix news arrive through the once-daily
    # session-start sweep (core/utils/feedback_sweep.py), not mid-conversation,
    # and sending requires the one-time connect-code sign-in.
    assert "next time you start a session" in beat
    assert "sign in once" in beat
    assert "mid-conversation" not in beat
    assert "instantly" not in beat

    # The privacy boundary must match the contract's allowed ingredients, and
    # must not be inflated into a promise the transport does not make.
    assert "Nothing from your notes, meetings, people or our conversations" in beat
    assert "encrypted" not in beat
    assert "anonymous" not in beat


def test_reset_uses_the_canonical_onboarding_route_without_moving_user_content() -> None:
    """A role change must not revive the retired hand-written reset procedure."""
    reset = _read(".claude/skills/reset/SKILL.md")

    assert "Stop here if they decline." in reset
    assert "start_onboarding_session(force_new=True)" in reset
    assert ".claude/flows/onboarding.md" in reset
    assert "finalize_onboarding(dry_run=True)" in reset
    assert "Then call `finalize_onboarding()`." in reset
    assert "A reset does not rename, merge\n  or move your content." in reset
    assert "Never create folders, move files, or edit `CLAUDE.md` or `System/user-profile.yaml`\nby hand" in reset

    # The carry-forward guarantee: a filled-in vault keeps every setting the
    # user does not re-answer, and the skill must both promise it and teach
    # the honest preview that proves it.
    assert "**Carried forward:**" in reset
    assert "profile_changes" in reset
    assert "Rooms the user disabled stay disabled" in reset
    assert "`priority_limits` survives" in reset
    assert "original setup date" in reset

    # force_new re-arms the calendar and harness gates; the skill must warn
    # that finalize refuses until both are replayed.
    assert "clears the calendar answer and\n   the harness confirmation" in reset
    assert "refuses to run" in reset

    # The pre-change snapshot and its verification: finalize captures the two
    # settings files and the room states before rewriting, and the skill must
    # relay the verification honestly instead of declaring success itself —
    # including the restore path when the check fails.
    assert "**Snapshotted and checked:**" in reset
    assert "transition_verification" in reset
    assert "Lost: none." in reset
    assert "say so plainly instead of declaring\n   success" in reset
    assert "restore_transition_capsule" in reset
    assert "`dry_run=false`" in reset
    assert "it is not a backup of anything else" in reset

    for retired_promise in (
        "Create new folder structure",
        "Move existing content",
        "System/reset_log.md",
    ):
        assert retired_promise not in reset


def test_onboarding_confirms_working_days_and_allows_correction() -> None:
    flow = _read(".claude/flows/onboarding.md")
    working_week_step = flow.split("## Step 7:", 1)[1].split("## Step 8:", 1)[0]

    assert "working_week_suggestion" in working_week_step
    assert "Always show the suggestion" in working_week_step
    assert "Which days do you work?" in working_week_step
    assert "Monday to Friday" in working_week_step
    assert "confirm" in working_week_step.lower()
    assert (
        'validate_and_save_step(step_number=7, step_data={"working_week": '
        '{"days": [...]}})' in working_week_step
    )


def test_week_skills_read_the_users_working_week_for_timing() -> None:
    week_plan = _read(".claude/skills/week-plan/SKILL.md")
    week_review = _read(".claude/skills/week-review/SKILL.md")

    assert "`working_week.days`" in week_plan
    assert "first working day" in week_plan
    assert "last working day" in week_plan
    assert "Friday/weekend" not in week_plan
    assert "`working_week.days`" in week_review
    assert "last working day" in week_review
    assert "Friday/end of week" not in week_review


def test_week_plan_writes_machine_readable_quarterly_goal_links() -> None:
    week_plan = _read(".claude/skills/week-plan/SKILL.md")

    assert "Use the exact `goal_id` returned by the planning tools" in week_plan
    assert week_plan.count("- Quarterly goal: [Qx-YYYY-goal-N]") == 3
    assert "[Q1 Goal #X]" not in week_plan


def test_onboarding_runs_the_first_week_reveal_before_tool_discovery() -> None:
    flow = _read(".claude/flows/onboarding.md")
    finale = flow.split("## Step 9:", 1)[1].split("## Step 10:", 1)[0]

    assert "run_first_week_analysis()" in finale
    assert "This call is automatic" in finale
    assert "`available: false`" in finale
    assert "`meeting_count: 0`" in finale
    assert "Never invent" in finale
    assert "draft_weekly_plan" in finale
    assert "prepare_entity_page_offer()" in finale
    assert "respond_to_entity_page_offer" in finale
    assert "yes / no / never" in finale
    assert "If `suggestions` is empty, say nothing about pages" in finale
    assert "Want me to just do this automatically from now on?" in finale
    assert "set_entity_creation_default(automatic=true)" in finale
    assert "set_entity_creation_default(automatic=false)" in finale
    assert "Ask me about any of them" in finale


# A slash command in prose: `/name`, not a path segment, URL or "a/b" pair.
SLASH_COMMAND = re.compile(r"(?<![\w./~:<>*\])-])/([a-z][a-z0-9]*(?:-[a-z0-9]+)*)(?![\w/-]|\.\w)")


def _commands_without_a_shipped_skill(text: str) -> set[str]:
    skills = REPO_ROOT / ".claude/skills"
    shipped = {
        path.parent.name
        for pattern in ("*/SKILL.md", "_available/capabilities/*/skills/*/SKILL.md")
        for path in skills.glob(pattern)
    }
    return set(SLASH_COMMAND.findall(text)) - shipped


@pytest.mark.parametrize(
    "flow_path", ("core/onboarding/FLOW.md", ".claude/flows/onboarding.md")
)
def test_setup_flow_names_only_commands_that_ship(flow_path: str) -> None:
    flow = _read(flow_path)

    assert "granola-setup" in SLASH_COMMAND.findall(flow)
    assert _commands_without_a_shipped_skill(flow) == set()


@pytest.mark.parametrize(
    ("text", "missing"),
    (
        ("connect with `/connect granola`, then", {"connect"}),
        ("Run /connect.", {"connect"}),
        ("Use `/daily-plan` or `/quarter-plan`.", set()),
        ("See https://example.com/connect/ or core/connect or /tmp/connect.json", set()),
    ),
)
def test_command_check_reports_commands_with_no_skill(
    text: str, missing: set[str]
) -> None:
    assert _commands_without_a_shipped_skill(text) == missing


def test_granola_without_a_key_names_a_command_that_ships(monkeypatch) -> None:
    monkeypatch.setattr(granola_server, "get_api_key", lambda: None)

    result = asyncio.run(granola_server.handle_call_tool("granola_check_available", {}))
    message = json.loads(result[0].text)["user_message"]

    assert SLASH_COMMAND.findall(message) == ["granola-setup"]
    assert _commands_without_a_shipped_skill(message) == set()


def test_onboarding_connect_step_is_honest_about_unreviewed_connectors() -> None:
    flow = _read(".claude/flows/onboarding.md")
    connect_step = flow.split("## Step 10:", 1)[1].split("## Step 11:", 1)[0]
    lowered = connect_step.lower()

    assert "`granola`: `/granola-setup`" in connect_step
    assert "`obsidian`: `/dex-obsidian-setup`" in connect_step
    assert "anything else: `/integrate-mcp`" in connect_step
    assert lowered.count("dex has not reviewed") == 2
    assert lowered.count("get an explicit yes") == 2
    for forbidden_claim in ("secure", "safe", "malware"):
        assert forbidden_claim not in lowered


def test_onboarding_connect_step_preserves_the_curated_setup_skill_flow() -> None:
    flow = _read(".claude/flows/onboarding.md")
    connect_step = flow.split("## Step 10:", 1)[1].split("## Step 11:", 1)[0]

    assert "invoke the skill referenced in the integration's `setup` field" in connect_step
    assert "Wait for the setup skill to complete" in connect_step
    assert "Which existing skills just got smarter" in connect_step
    assert "What new capabilities are now available" in connect_step
    assert "Privacy and trust level summary" in connect_step
    assert "Move to the next selected integration" in connect_step


def test_onboarding_completion_offers_the_optional_nudge_calendar() -> None:
    flow = _read(".claude/flows/onboarding.md")
    completion = flow.split("## Step 11:", 1)[1].split("## Step 12:", 1)[0]

    assert (
        "Want me to put a few gentle nudges in your calendar for your first "
        "few weeks? One a day, each with something to try. They're all-day "
        "reminders marked private and free, so they never block your time or "
        "make you look busy — and you can delete the whole thing in one tap."
        in completion
    )
    assert "**Yes, add them**" in completion
    assert "**No thanks**" in completion
    assert "generate_nudge_calendar()" in completion
    assert "opening it will offer to add a new calendar called Dex" in completion
    assert "`open <path>`" in completion
    assert 'choose "New Calendar" if asked' in completion
    assert "say nothing more about it and move on" in completion
    assert "Do not ask again" in completion
    assert "Do not capture anything" in completion


def test_getting_started_treats_the_reveal_as_already_presented() -> None:
    skill = _read(".claude/skills/getting-started/SKILL.md")

    assert "onboarding completion (Step 11)" in skill
    assert "onboarding Step 10" in skill
    assert "The first-week reveal already ran during onboarding" in skill
    assert "Do not repeat the first-week statistics" in skill
    assert "pre_analysis_deferred" not in skill
    assert "run_dramatic_reveal" not in skill
    assert "Analyze Granola data extent" in skill


def test_core_behavior_defines_feature_status_rendering() -> None:
    instructions = _read("CLAUDE.md")
    heading = "### When an MCP tool returns `feature_status`"
    section = instructions.split(heading, 1)[1].split("\n### ", 1)[0]

    for state in ("`ok`", "`off`", "`not_installed`", "`broken`", "`unknown`"):
        assert state in section
    assert "use the result normally" in section
    assert "healthy" in section
    assert "user_message" in section
    assert "one calm line" in section
    assert "no error tone" in section
    assert "never nag" in section
    assert "fix path" in section
    assert "could not be checked" in section
    assert "never invent" in section.lower()


@pytest.mark.parametrize(
    "skill_path",
    (
        ".claude/skills/daily-plan/SKILL.md",
        ".claude/skills/process-meetings/SKILL.md",
        ".claude/skills/meeting-prep/SKILL.md",
    ),
)
def test_high_traffic_skills_follow_feature_status_rendering(skill_path: str) -> None:
    assert "`feature_status` rendering convention" in _read(skill_path)


def test_email_aware_plans_do_not_silently_skip_a_broken_mail_index() -> None:
    for relative in (
        ".claude/skills/daily-plan/SKILL.md",
        ".claude/skills/daily-plan/AGENT_INSTRUCTIONS.md",
        ".claude/skills/week-review/SKILL.md",
        ".claude/skills/week-review/AGENT_INSTRUCTIONS.md",
    ):
        instructions = _read(relative)
        assert "mail.apple-search" in instructions, relative
        assert "do not silently skip" in instructions.lower(), relative
        assert "python3 core/utils/doctor.py --only mail.apple-search" in instructions, relative
        assert "not `--deep`" in instructions, relative
        assert "a registered server or OS permission is not consent" in instructions, relative
        assert "skip Apple Mail silently" in instructions, relative
        assert "do not query Apple Mail" in instructions, relative
        assert "Never fall back to Apple Mail" in instructions, relative


def test_apple_mail_setup_installs_only_the_runtime_mac_ci_proves() -> None:
    supported_runtime = "apple-mail-mcp==0.4.3"
    setup = _read(".claude/skills/apple-mail-setup/SKILL.md")
    requirements = _read("requirements-dev.txt")

    assert f"pipx install '{supported_runtime}'" in setup
    assert supported_runtime in requirements
    assert "community-maintained" in setup
    assert "health checks and macOS CI prove compatibility" in setup


def test_apple_mail_setup_names_serving_process_full_disk_access() -> None:
    setup = _read(".claude/skills/apple-mail-setup/SKILL.md")

    assert "Dex, Claude, or Cursor" in setup
    assert "not the terminal that ran" in setup
    assert "~/Library/Mail" in setup
    assert "Do **not** grant it to Dex, Claude, or the ordinary MCP server process." not in setup
    assert "fresh-looking index can still be frozen" in setup or "write a fresh" in setup


def test_apple_mail_setup_closes_live_sessions_before_index_refresh() -> None:
    setup = _read(".claude/skills/apple-mail-setup/SKILL.md")

    assert "Quit every Dex, Claude, or Cursor session that is using Mail search" in setup or (
        "quit every Dex, Claude, or Cursor session that is using Mail search" in setup
    )
    assert "holds the search-index lock" in setup


def test_apple_mail_setup_registers_the_server_with_watch() -> None:
    setup = _read(".claude/skills/apple-mail-setup/SKILL.md")

    assert "claude mcp add --scope user apple-mail -- apple-mail-mcp serve --watch" in setup
    assert "claude mcp add --scope user apple-mail -- apple-mail-mcp serve\n" not in setup
    assert "safe with several" in setup
    assert "only one of them writes the index" in setup


def test_calendar_setup_treats_editor_as_first_class_surface() -> None:
    paths = (
        ".claude/skills/calendar-setup/SKILL.md",
        "docs/Dex_System/Calendar_Setup.md",
        "06-Resources/Dex_System/Calendar_Setup.md",
    )
    for relative in paths:
        text = _read(relative)
        lower = text.lower().replace("**", "")
        assert "System Settings" in text, relative
        assert "Privacy & Security" in text, relative
        assert "Calendars" in text, relative
        assert "VS Code" in text, relative
        assert "Cursor" in text, relative
        assert "does not transfer" in lower or "does not carry over" in lower, relative
        assert "reinstall" in lower, relative
        assert "Claude Code" not in text, relative
        assert "The script will show a macOS permission dialog" not in text, relative
        assert "Click 'OK' when the dialog appears" not in text, relative
        assert "Run Dex from a standalone terminal window" not in text, relative
        assert 'Find "Python" or "python3" in the list' not in text, relative

    skill = _read(".claude/skills/calendar-setup/SKILL.md")
    assert "Dex will open a small helper so macOS can ask" in skill
    assert "first-class Calendar surfaces" in skill
    assert "Do not promise that a Mac permission dialog will appear" in skill
    assert "Do not send them to a standalone terminal as the only path" in skill
    assert "codesign -s -" in skill
    assert "rebuilding" in skill.lower() and "grant" in skill.lower()
    assert "DEX_HELPER_DEV=1" in skill
    assert "macos_privacy_helper install" in skill
    assert "pip3 install" not in skill
    assert "pyobjc-framework-EventKit" not in skill
    assert "granting Terminal, Python, or python3 is enough" in skill


def test_reminders_docs_and_skills_say_vscode_cannot_switch_reminders_on() -> None:
    for relative in (
        "docs/Dex_System/Calendar_Setup.md",
        "06-Resources/Dex_System/Calendar_Setup.md",
    ):
        text = _read(relative)
        assert "Dex will open a small helper so macOS can ask" in text, relative
        assert "Reminders cannot be switched on from that app" in text, relative
        assert "Install Dex Helper" in text or "install Dex Helper" in text, relative
        assert "Dex Helper" in text, relative
        assert "pip3 install" not in text, relative
        assert "pyobjc-framework-EventKit" not in text, relative
        assert "Grant it for the same editor app if you use those features" not in text, relative
        assert "Claude Code" not in text, relative

    for relative in (
        ".claude/skills/daily-plan/SKILL.md",
        ".claude/skills/daily-plan/AGENT_INSTRUCTIONS.md",
        ".claude/skills/daily-review/SKILL.md",
        ".claude/skills/daily-review/AGENT_INSTRUCTIONS.md",
        ".claude/skills/week-review/SKILL.md",
    ):
        text = _read(relative)
        assert "can't be switched on from inside VS Code" in text, relative
        assert "Claude app or Terminal" in text, relative
        assert "Do not skip that case silently" in text or "do not raise it again" in text, relative
        assert "macOS never shows the permission dialog to that process" not in text, relative


def test_helper_signing_is_documented_as_a_later_approved_step() -> None:
    guide = _read("docs/macos-privacy-helper.md")
    build = _read("core/macos/dex-helper/build.sh")
    sign = _read("core/macos/dex-helper/sign-and-notarize.sh")
    assert "ad-hoc" in guide.lower()
    assert "codesign -s -" in guide or "codesign --sign -" in guide
    assert "rebuilding resets" in guide.lower()
    assert "later" in guide.lower()
    assert "explicit" in guide.lower() and "approval" in guide.lower()
    assert "Do not add signing secrets" in guide
    assert "sign-and-notarize.sh" in guide
    assert "dex-notary" in guide
    assert "notarytool" not in build
    assert "stapler" not in build
    assert "codesign --force --sign -" in build or "codesign --force -s -" in build
    assert "Developer ID Application: DAVID EDWARD KILLEEN (6WVLPMNTL5)" in sign
    assert "--keychain-profile" in sign and "dex-notary" in sign
    for line in build.splitlines():
        command = line.split("#", 1)[0].strip()
        if command:
            assert "notarytool" not in command
            assert "stapler" not in command
            if command.split()[:1] == ["codesign"]:
                assert "--sign -" in command or "-s -" in command


def test_goal_backlog_grooming_never_deletes_silently_and_offers_once() -> None:
    """The grooming skill's two ratified promises: no silent removals, no nagging."""
    grooming = _read(".claude/skills/goal-backlog/SKILL.md")

    # Never delete or move a task without showing exactly what changes.
    assert "**Never delete or move a task silently.**" in grooming
    assert "you show the exact lines that will change" in grooming
    assert "Show the exact lines that will be removed and get an explicit yes" in grooming
    assert "Never batch-delete on one blanket approval" in grooming

    # Completion is not the only exit, and Someday parks without destroying.
    assert "completion is not the only exit" in grooming.lower()
    assert "Nothing is deleted; moving the lines back revives the task." in grooming
    assert "Marking a task done to tidy it away" in grooming

    # Provisional goals: offer to structure them once, then drop it.
    assert "Offer **once**" in grooming
    assert "don't raise it again this session" in grooming
    assert "don't repeat the offer per goal" in grooming

    # Degradation is honest: an off room or failed read never becomes fake grooming.
    assert "one calm line" in grooming
    assert "say the backlog could not be checked" in grooming.lower()
    assert "Do not improvise a grooming pass from grep" in grooming


def test_planning_skills_pull_from_the_groomed_backlog_not_prose() -> None:
    """/week-plan reads the groomed order; /triage only offers a queue jump when one exists."""
    week_plan = _read(".claude/skills/week-plan/SKILL.md")
    triage = _read(".claude/skills/triage/SKILL.md")

    # The prose-only instruction is gone; a concrete call path replaces it.
    assert "Find tasks that could advance stalled goals" not in week_plan
    assert "get_weekly_planning_context()" in week_plan
    assert "`next_up_tasks`" in week_plan
    assert "`get_goal_backlog(goal_id)`" in week_plan
    assert "Say it once for the whole plan, not per goal" in week_plan

    # Triage asks the queue-jump question only for goals with a groomed order.
    assert "get_goal_backlog(goal_id)" in triage
    assert "set_task_next_up" in triage
    assert "If the goal has no next-up order, say nothing" in triage


def test_change_job_relays_verification_stops_on_failure_and_never_deletes() -> None:
    """The guided transition's ratified promises, pinned against drift."""
    transition = _read(".claude/skills/change-job/SKILL.md")

    # Carry-forward is promised up front and the verification is relayed, not
    # invented: the skill delegates to reset's canonical route and repeats the
    # honest preview and after-check summary word for word.
    assert "Every setting you don't re-answer carries forward unchanged" in transition
    assert "follow its steps 2–5 exactly" in transition
    assert "`profile_changes`" in transition
    assert "`transition_verification` summary word for word" in transition
    assert "Carried forward: N settings. Lost: none." in transition

    # A failed after-check stops everything; later passes never run on top of
    # a suspect profile, and the snapshot restore is offered, preview first.
    assert "**If verification fails, stop the whole transition.**" in transition
    assert "Do not run any later pass." in transition
    assert "restore_transition_capsule" in transition
    assert "preview first (it defaults to a dry run)" in transition
    assert "`dry_run=false` only if they confirm" in transition

    # Archive, never delete — and the archive pass previews every move.
    assert "**Nothing is deleted, and nothing moves without a yes.**" in transition
    assert "Nothing was deleted at any step." in transition
    assert "show the exact source → destination for each file first" in transition
    assert "stop on that conflict and keep both versions — never overwrite" in transition
    assert "**Deleting anything, ever.**" in transition

    # Projects are walked one at a time, each with its own confirmation.
    assert "one at a time" in transition
    assert "never as a batch" in transition
    assert "Every project gets its own answer" in transition
    assert "never apply one blanket yes" in transition

    # Old-employer connections are listed for review, never auto-removed.
    assert "I never remove a connection myself" in transition
    assert "**Removing an integration or connection automatically.**" in transition
    assert "only ever removed by the user" in transition

    # The question script stays single-sourced; profile files stay tool-owned.
    assert ".claude/flows/onboarding.md" in transition
    assert "this skill never restates it" in transition
    assert "written only by the onboarding tools, never by hand from here" in transition

    # Degradation is honest when the people re-sort tool is unavailable.
    assert "say the people re-sort could not be run" in transition
    assert "never move person pages by hand" in transition

    # And the reset skill routes the big transition here instead of absorbing it.
    reset = _read(".claude/skills/reset/SKILL.md")
    assert "use `change-job` instead" in reset


# --- briefing skills must refresh the meeting record before they read it ---

_MEETINGS_FOLDER = str(paths.MEETINGS_DIR.relative_to(paths.VAULT_ROOT))

# Skills whose whole job is to brief someone on something imminent. For these,
# a stale read is indistinguishable from an empty one in the output, so the
# refresh has to happen before the read rather than being left to chance.
_BRIEFING_SKILLS = ("daily-plan", "daily-review", "meeting-prep")


@pytest.mark.parametrize("skill", _BRIEFING_SKILLS)
def test_briefing_skills_refresh_the_meeting_record_before_reading_it(skill: str) -> None:
    body = (REPO_ROOT / ".claude" / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")

    read_at = body.find(_MEETINGS_FOLDER)
    assert read_at != -1, f"{skill} no longer reads the meeting record; retire this case"

    refresh_at = body.find("/process-meetings")
    assert refresh_at != -1, (
        f"{skill} reads the meeting record but never processes it first. Anything captured "
        "locally since the last processing run is invisible, and the brief looks complete "
        "rather than stale."
    )
    assert refresh_at < read_at, (
        f"{skill} refreshes the meeting record only after reading it, which is too late to "
        "affect the brief."
    )


def test_apple_mail_setup_discloses_and_records_consent_before_local_access() -> None:
    setup = _read(".claude/skills/apple-mail-setup/SKILL.md")
    decision = setup.index("After an explicit yes")
    assert setup.index("local — not connector-based") < decision
    assert setup.index("Full Disk Access is broad") < decision
    assert setup.index("refreshes that private index in the background") < decision
    assert decision < setup.index("dex-local-consent") < setup.index("which apple-mail-mcp")
    assert "If the user declines, stop without probing or accessing Mail" in setup
    assert 'rm -f "$HOME/.apple-mail-mcp/dex-local-consent"' in setup
    assert "claude mcp remove --scope user apple-mail" in setup
    assert "Do not delete their Mail data" in setup
