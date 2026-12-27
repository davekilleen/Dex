"""A stand-in program must start when the path to Python has a space in it.

Source: bug fix. The stand-in qmd's first line named the Python path, and the
system cuts that line at a space, so with Python under a folder such as
"Application Support" the stand-in never started and five search tests saw no
results.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from core.tests.support.stand_in_program import write_python_stand_in


def test_stand_in_starts_and_gets_its_arguments_when_the_python_path_has_a_space(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    python = tmp_path / "Application Support" / "python"
    python.parent.mkdir()
    python.symlink_to(sys.executable)
    monkeypatch.setattr(sys, "executable", str(python))
    qmd = tmp_path / "qmd"

    write_python_stand_in(qmd, "import json, sys\nprint(json.dumps(sys.argv[1:]))\n")

    # The command line Dex gives qmd for a search of two words.
    started = subprocess.run(
        [str(qmd), "query", "quarterly pipeline", "-n", "5", "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(started.stdout) == ["query", "quarterly pipeline", "-n", "5", "--json"]
