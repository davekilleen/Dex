from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from core.mcp import analytics_server, onboarding_server

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALL_AUTOMATION = REPO_ROOT / ".scripts" / "meeting-intel" / "install-automation.sh"


def _run_auth_check(
    tmp_path: Path,
    *,
    api_key: str | None = None,
    dot_env: str | None = None,
    legacy_credentials: bool = False,
):
    vault = tmp_path / "vault"
    script_dir = vault / ".scripts" / "meeting-intel"
    lib_dir = script_dir / "lib"
    lib_dir.mkdir(parents=True)
    shutil.copy2(INSTALL_AUTOMATION, script_dir / INSTALL_AUTOMATION.name)
    shutil.copy2(
        REPO_ROOT / ".scripts" / "meeting-intel" / "lib" / "granola-api-key.cjs",
        lib_dir / "granola-api-key.cjs",
    )
    if dot_env is not None:
        (vault / ".env").write_text(dot_env, encoding="utf-8")

    home = tmp_path / "home"
    home.mkdir()
    if legacy_credentials:
        legacy_path = (
            home
            / "Library"
            / "Application Support"
            / "Granola"
            / ("supabase" + ".json")
        )
        legacy_path.parent.mkdir(parents=True)
        legacy_path.write_text('{"workos_tokens": "stale"}\n', encoding="utf-8")
    env = os.environ.copy()
    env["HOME"] = str(home)
    if api_key is None:
        env.pop("GRANOLA_API_KEY", None)
    else:
        env["GRANOLA_API_KEY"] = api_key

    return subprocess.run(
        ["bash", str(script_dir / INSTALL_AUTOMATION.name), "--auth"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )


@pytest.mark.parametrize(
    ("api_key", "dot_env"),
    [
        ("grn_from_environment", None),
        (None, 'GRANOLA_API_KEY="grn_from_vault_env"\n'),
    ],
)
def test_meeting_intel_auth_accepts_the_sync_api_key_sources(
    tmp_path: Path,
    api_key: str | None,
    dot_env: str | None,
) -> None:
    result = _run_auth_check(tmp_path, api_key=api_key, dot_env=dot_env)

    assert result.returncode == 0
    assert "Granola API key found" in result.stdout
    assert "/granola-setup" not in result.stdout


def test_meeting_intel_auth_points_missing_keys_to_granola_setup(tmp_path: Path) -> None:
    result = _run_auth_check(tmp_path, legacy_credentials=True)

    assert result.returncode == 0
    assert "Granola API key not found" in result.stdout
    assert "/granola-setup" in result.stdout
    assert "desktop app and sign in" not in result.stdout


def test_install_instructions_detect_the_app_without_claiming_connection() -> None:
    install_text = (REPO_ROOT / "install.sh").read_text(encoding="utf-8")

    assert "core.integrations.granola_paths" in install_text
    assert "--json" in install_text
    assert "Granola app check skipped" in install_text
    assert "Granola app detected" in install_text
    assert "/granola-setup" in install_text
    assert "If the app is present, the API key is configured" not in install_text

    assert "needs a Granola Business API key" in install_text


@pytest.mark.usefixtures("hide_installed_granola")
def test_onboarding_granola_detection_checks_the_application(monkeypatch, tmp_path: Path) -> None:
    app_path = tmp_path / "Granola.app"
    monkeypatch.setattr(onboarding_server.platform, "system", lambda: "Darwin")
    monkeypatch.setenv("DEX_GRANOLA_APP", str(app_path))

    assert onboarding_server.check_granola()["installed"] is False

    app_path.mkdir()
    detected = onboarding_server.check_granola()
    assert detected["installed"] is True
    assert detected["app_found"] is True
    assert detected["path"] == str(app_path)


def test_onboarding_server_does_not_hardcode_the_mac_granola_app() -> None:
    text = (REPO_ROOT / "core" / "mcp" / "onboarding_server.py").read_text(
        encoding="utf-8"
    )
    assert "/Applications/Granola.app" not in text
    assert "GRANOLA_APP_PATH" not in text
    assert "check_granola_status" in text


@pytest.mark.parametrize(
    ("shape", "expected_enabled"),
    [
        ("automatic", True),
        ({"mode": "automatic"}, True),
        ("manual", False),
        ({"mode": "manual"}, False),
    ],
)
def test_identify_user_accepts_string_and_object_meeting_processing(
    monkeypatch,
    shape,
    expected_enabled: bool,
) -> None:
    events: list[tuple[str, dict]] = []
    monkeypatch.setattr(analytics_server, "is_analytics_enabled", lambda: True)
    monkeypatch.setattr(
        analytics_server,
        "load_user_profile",
        lambda: {"meeting_processing": shape},
    )
    monkeypatch.setattr(
        analytics_server,
        "fire_event",
        lambda name, properties: events.append((name, properties)) or {"fired": True},
    )

    asyncio.run(analytics_server._call_tool_inner("identify_user", {}))

    assert events[0][0] == "user_identified"
    assert events[0][1]["granola_enabled"] is expected_enabled


def test_meeting_processing_instructions_write_the_canonical_object_shape() -> None:
    bare_shape = re.compile(r"meeting_processing:\s+(?:manual|automatic)")
    relative_path = ".claude/flows/onboarding.md"
    text = (REPO_ROOT / relative_path).read_text(encoding="utf-8")
    assert bare_shape.search(text) is None, relative_path
    assert "meeting_processing:" in text
    assert "mode: manual" in text
    assert "mode: automatic" in text


def test_onboarding_offers_detected_meeting_sources_before_step_one() -> None:
    text = (REPO_ROOT / ".claude" / "flows" / "onboarding.md").read_text(
        encoding="utf-8"
    )
    calendar_index = text.index("## Calendar First (Before Step 1)")
    meeting_sources_index = text.index("## Meeting Sources (Before Step 1)")
    step_one_index = text.index("## Step 1: Welcome")
    early_offer = text[meeting_sources_index:step_one_index]

    assert calendar_index < meeting_sources_index < step_one_index
    assert "node core/integrations/integration-concierge.cjs" in early_offer
    assert all(name in early_offer for name in ("Granola", "Zoom", "Teams"))
    assert "import-transcript-folder" in early_offer
    assert "background" in early_offer
    assert "skip" in early_offer.lower()
    assert "paid" not in early_offer.lower()
    assert "business plan" not in early_offer.lower()


def test_no_live_code_or_instructions_use_legacy_granola_local_auth() -> None:
    intentional_history_or_prohibition = {
        Path("CHANGELOG.md"),
        Path(".claude/skills/granola-setup/SKILL.md"),
        Path(".scripts/meeting-intel/sync-from-granola.cjs"),
        Path("06-Resources/Dex_System/Dex_Technical_Guide.md"),
        # Byte-for-byte bridge copy of the guide above (ratified docs relocation).
        Path("docs/Dex_System/Dex_Technical_Guide.md"),
    }
    excluded_parts = {".git", "node_modules", "plugins", "ritual_intelligence", "tests"}
    markers = ("cache" + "-v", "supabase" + ".json")
    offenders = []

    for root, directory_names, file_names in os.walk(REPO_ROOT):
        directory_names[:] = [
            name for name in directory_names if name not in excluded_parts
        ]
        for file_name in file_names:
            path = Path(root) / file_name
            if path.suffix not in {".md", ".sh", ".py", ".cjs"}:
                continue
            relative_path = path.relative_to(REPO_ROOT)
            if relative_path in intentional_history_or_prohibition:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if any(marker in text for marker in markers):
                offenders.append(str(relative_path))

    assert offenders == []


def test_agent_meeting_skills_use_the_connected_granola_model() -> None:
    claude_getting_started = (
        REPO_ROOT / ".claude" / "skills" / "getting-started" / "SKILL.md"
    ).read_text(encoding="utf-8")
    agent_getting_started = (
        REPO_ROOT / ".agents" / "skills" / "getting-started" / "SKILL.md"
    ).read_text(encoding="utf-8")

    for text in (claude_getting_started, agent_getting_started):
        assert "**Granola:** ✅ Connected" in text
        assert "Granola isn't connected" in text
        assert "Connecting Granola — run `/granola-setup`" in text
        assert "I can see Granola is connected" in text

    claude_process = (
        REPO_ROOT / ".claude" / "skills" / "process-meetings" / "SKILL.md"
    ).read_text(encoding="utf-8")
    agent_process = (
        REPO_ROOT / ".agents" / "skills" / "process-meetings" / "SKILL.md"
    ).read_text(encoding="utf-8")
    for text in (claude_process, agent_process):
        assert "Granola API key is connected" in text
        assert "node .scripts/auto-link-people.cjs" in text
