"""The web artifacts skill can bundle the project it creates.

Intent: Parcel stopped on the newest ``@lezer/lr`` and on the icon line in the
current Vite template, so a person asking for an artifact got none.

The stand-in ``pnpm`` keeps these tests off the network. It writes the files
``pnpm create vite`` writes today and records how the scripts call it.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / ".claude/skills/anthropic-web-artifacts-builder/scripts"

# Copied from create-vite's react-ts template, December 2026.
VITE_INDEX = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <link rel="icon" type="image/svg+xml" href="/favicon.svg" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>demo</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
"""

PNPM = f"""#!{sys.executable}
import json, os, pathlib, sys
with open(os.environ["PNPM_CALLS"], "a", encoding="utf-8") as calls:
    calls.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1:3] == ["create", "vite"]:
    project = pathlib.Path(sys.argv[3])
    (project / "src").mkdir(parents=True)
    (project / "index.html").write_text({VITE_INDEX!r}, encoding="utf-8")
    for name in ("tsconfig.json", "tsconfig.app.json"):
        (project / name).write_text("{{}}", encoding="utf-8")
"""

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the skill's scripts need a POSIX shell")


def _run(script: str, *arguments: str, cwd: Path) -> list[list[str]]:
    tools = cwd / "tools"
    tools.mkdir()
    (tools / "pnpm").write_text(PNPM, encoding="utf-8")
    (tools / "pnpm").chmod(0o755)
    calls = cwd / "calls.jsonl"
    subprocess.run(
        ["bash", str(SCRIPTS / script), *arguments],
        cwd=cwd,
        env={**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "PNPM_CALLS": str(calls)},
        check=True,
        capture_output=True,
        text=True,
    )
    return [json.loads(line) for line in calls.read_text(encoding="utf-8").splitlines()]


def test_new_artifact_project_has_no_icon_line_to_stop_the_bundle(tmp_path: Path) -> None:
    _run("init-artifact.sh", "pricing", cwd=tmp_path)

    page = (tmp_path / "pricing/index.html").read_text(encoding="utf-8")
    assert "favicon" not in page
    assert '<script type="module" src="/src/main.tsx"></script>' in page
    assert "<title>pricing</title>" in page


def test_bundle_installs_the_parser_version_parcel_can_read(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "index.html").write_text(VITE_INDEX, encoding="utf-8")

    calls = _run("bundle-artifact.sh", cwd=tmp_path)

    added = next(call for call in calls if call[0] == "add")
    assert "parcel" in added
    assert "@lezer/lr@1.4.2" in added
