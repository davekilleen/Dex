"""/dex-improve saves its plan where Dex lets it write.

Intent: the plan went to a new top-level folder, which Dex's own folder gate
refuses, so a person saw a failed write.
"""

import re
from pathlib import Path

from core.vault_folders import new_top_level_folder_reason

SKILL = Path(__file__).resolve().parents[2] / ".claude/skills/dex-improve/SKILL.md"


def test_dex_improve_saves_its_plan_where_the_folder_gate_allows(tmp_path):
    targets = re.findall(r"`([^`]*dex-improvement-\[slug\]\.md)`", SKILL.read_text(encoding="utf-8"))
    assert targets
    for target in targets:
        assert new_top_level_folder_reason(tmp_path, target.replace("[slug]", "renewal-briefs")) is None
