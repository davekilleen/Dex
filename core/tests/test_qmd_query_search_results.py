"""vault_search must pass qmd its limit and keep qmd's own scores and matching lines.

Source: bug fix. ``--limit`` is not a qmd flag, so its value joined the search
words, and the terminal text was parsed with a made-up score of 0.5.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from core.tests.support.qmd_doctor import ALL_MODELS
from core.utils import qmd_query

# Printed by qmd 2.9.0 for `qmd search "quarterly pipeline" -n 5 --json` over a
# 43-note made-up vault.
RECORDED_JSON = r"""[
  {
    "docid": "#0fd69c",
    "score": 0.88,
    "file": "qmd://vault/00-Inbox/Meetings/2026 Q4/Acme pipeline call.md",
    "line": 5,
    "title": "Acme pipeline call",
    "snippet": "@@ -4,4 @@ (3 before, 0 after)\n\nWe walked through the quarterly pipeline and agreed a new forecast date.\nNext step is a revised proposal.\n"
  },
  {
    "docid": "#da0ae2",
    "score": 0.83,
    "file": "qmd://vault/03-Tasks/Tasks.md",
    "line": 5,
    "title": "Tasks",
    "snippet": "@@ -4,4 @@ (3 before, 1 after)\n\n- [ ] Review the quarterly pipeline numbers with Sales ^task-20261201-001\n- [ ] Book travel for the offsite ^task-20261201-002\n- [ ] Draft the hiring plan ^task-20261201-003"
  }
]"""

# Reads its command line as qmd does: only -n takes a value, and the value after
# an unknown flag becomes a search word.
QMD_STAND_IN = """#!{python}
import json, sys
args, words, limit, as_json = sys.argv[1:], [], 20, False
while args:
    arg = args.pop(0)
    if arg == "-n":
        limit = int(args.pop(0))
    elif arg == "--json":
        as_json = True
    elif not arg.startswith("-"):
        words.append(arg)
if words == ["status"]:
    sys.exit(0)
if words == ["doctor"]:
    sys.stdout.buffer.write({models!r}.encode())
    sys.exit(0)
rows = json.loads({rows!r}) if " ".join(words[1:]) == "quarterly pipeline" else []
if as_json:
    print(json.dumps(rows[:limit]))
else:
    print("No results found.")
"""


@pytest.fixture
def qmd_vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    binary = tmp_path / "bin" / "qmd"
    binary.parent.mkdir()
    binary.write_text(
        QMD_STAND_IN.format(python=sys.executable, rows=RECORDED_JSON, models=ALL_MODELS),
        encoding="utf-8",
    )
    binary.chmod(0o755)
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("VAULT_PATH", str(vault))
    monkeypatch.setattr(qmd_query, "_qmd_path", str(binary))
    monkeypatch.setattr(qmd_query, "_qmd_available", None)
    monkeypatch.setattr(qmd_query, "_qmd_models_complete", False)
    return vault


def test_qmd_results_keep_reported_score_whole_path_and_matching_lines(qmd_vault: Path):
    assert qmd_query.vault_search("quarterly pipeline", limit=5) == [
        {
            "path": "qmd://vault/00-Inbox/Meetings/2026 Q4/Acme pipeline call.md",
            "score": 0.88,
            "snippet": "We walked through the quarterly pipeline and agreed a new forecast date.\n"
            "Next step is a revised proposal.",
            "source": "qmd",
        },
        {
            "path": "qmd://vault/03-Tasks/Tasks.md",
            "score": 0.83,
            "snippet": "- [ ] Review the quarterly pipeline numbers with Sales ^task-20261201-001\n"
            "- [ ] Book travel for the offsite ^task-20261201-002\n"
            "- [ ] Draft the hiring plan ^task-20261201-003",
            "source": "qmd",
        },
    ]


def test_qmd_receives_the_callers_limit(qmd_vault: Path):
    # Called below vault_search, which would hide a lost limit by slicing the list.
    assert len(qmd_query._qmd_search("quarterly pipeline", limit=1)) == 1


def test_min_score_filters_on_the_score_qmd_reported(qmd_vault: Path):
    results = qmd_query.vault_search("quarterly pipeline", min_score=0.85)

    assert [result["score"] for result in results] == [0.88]
