"""Write a stand-in for a command-line program that Dex starts, such as qmd."""

from __future__ import annotations

import shlex
import sys
from pathlib import Path


def write_python_stand_in(program: Path, source: str) -> None:
    """Make ``program`` an executable that runs ``source`` with the Python running the tests."""
    script = program.with_name(f"{program.name}.py")
    script.write_text(source, encoding="utf-8")
    # Not a "#!" line naming this Python: the system reads that line's program
    # only up to the first space, so a Python under a folder such as
    # "Application Support" would never start. A shell line can quote the path.
    program.write_text(
        f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(script))} "$@"\n',
        encoding="utf-8",
    )
    program.chmod(0o755)
