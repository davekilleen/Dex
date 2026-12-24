"""A reset in a vault that already finished setup can confirm where Dex works and finish.

Intent (bug fix): `start_onboarding_session(force_new=True)` asks again where Dex
should work. In a vault that has `System/.onboarding-complete`,
`save_harness_selection` recorded the choice without confirming it in that
session, so `finalize_onboarding` always answered "Cannot finalize: confirm where
Dex should work first" and no reset or job change could finish.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path

import pytest
import yaml

from core.mcp import onboarding_server

REPO_ROOT = Path(__file__).resolve().parents[3]

FIRST_SETUP_ANSWERS = {
    1: {"name": "Mara Okafor"},
    2: {"role_number": 1},
    3: {"company": "Lanternworks", "company_size": "startup"},
    4: {"email_domain": "lanternworks.example"},
    5: {"pillars": ["Customers", "Product"]},
    6: {"communication": {"formality": "casual", "directness": "balanced"}},
    7: {"working_week": {"days": ["monday", "tuesday", "wednesday", "thursday", "friday"]}},
}
RESET_ANSWERS = {
    **FIRST_SETUP_ANSWERS,
    3: {"company": "Harbourlight", "company_size": "scaling"},
    4: {"email_domain": "harbourlight.example"},
}


def _call(name: str, arguments: dict | None = None) -> dict:
    contents = asyncio.run(onboarding_server.handle_call_tool(name, arguments or {}))
    return json.loads(contents[0].text)


def _new_dex_folder(vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Lay down the shipped files finalize_onboarding reads, and point the server at them."""
    system = vault / "System"
    system.mkdir()
    for shipped in (
        "System/user-profile-template.yaml",
        "System/.mcp.json.example",
        "core/paths.py",
        "package.json",
        "CLAUDE.md",
    ):
        (vault / shipped).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO_ROOT / shipped, vault / shipped)
    (vault / ".scripts").mkdir()
    monkeypatch.setattr(onboarding_server, "BASE_DIR", vault)
    monkeypatch.setattr(onboarding_server, "MARKER_FILE", system / ".onboarding-complete")
    monkeypatch.setattr(onboarding_server, "MCP_CONFIG_EXAMPLE", system / ".mcp.json.example")
    monkeypatch.setattr(onboarding_server, "SESSION_FILE", system / ".onboarding-session.json")


def _answer_setup_questions(answers: dict[int, dict]) -> None:
    skipped = _call("save_calendar_selection", {"skipped": True})
    assert skipped["success"] is True, skipped
    for step_number, step_data in answers.items():
        saved = _call(
            "validate_and_save_step",
            {"step_number": step_number, "step_data": step_data},
        )
        assert saved["success"] is True, saved


def test_reset_in_a_completed_vault_confirms_where_dex_works_and_finalizes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _new_dex_folder(tmp_path, monkeypatch)
    # First-time setup through the same tools writes the completion marker and
    # the first receipt, so the reset below meets the vault a real person has.
    _call("start_onboarding_session")
    _call("save_harness_selection", {"harnesses": ["claude-code"], "confirmed": True})
    _answer_setup_questions(FIRST_SETUP_ANSWERS)
    first_setup = _call("finalize_onboarding")
    assert first_setup["success"] is True, first_setup
    assert (tmp_path / "System/.onboarding-complete").is_file()

    _call("start_onboarding_session", {"force_new": True})
    confirmed = _call(
        "save_harness_selection",
        {"harnesses": ["claude-code", "codex"], "confirmed": True},
    )
    _answer_setup_questions(RESET_ANSWERS)
    status = _call("get_onboarding_status")
    finalized = _call("finalize_onboarding")

    assert confirmed["success"] is True, confirmed
    assert status["data"]["harness_selection_confirmed"] is True
    assert status["data"]["ready_to_finalize"] is True
    assert finalized["success"] is True, finalized
    assert finalized["data"]["transition_verification"]["verified"] is True
    profile = yaml.safe_load(
        (tmp_path / "System/user-profile.yaml").read_text(encoding="utf-8")
    )
    assert profile["company"] == "Harbourlight"
    receipt = json.loads(
        (tmp_path / "System/.dex/harness-profile.json").read_text(encoding="utf-8")
    )
    assert receipt["selected"] == ["claude-code", "codex"]
