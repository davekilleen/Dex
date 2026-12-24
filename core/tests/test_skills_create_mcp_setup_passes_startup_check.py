"""A tool set up as create-mcp says must pass the startup checks create-mcp offers.

Intent: the reported bug that create-mcp's own steps could not produce a tool
its startup checks accept. The checks read `.mcp.json` and take only a
`custom-*` entry whose command is the Python running the check. The skill
offered them before anything registered the tool, then told the person to
register it as `[server-name]` with the command `python`, and to install its
packages with a bare `pip`, which belongs to whichever Python the computer
finds first. Its recurring check also copied the registry template with `cp`,
which leaves the copy group-writable on a Linux account, and the check refuses
a registry other users can write.

Each test reads from the skill where the server is saved, the command that
installs its packages and the entry to register, does each in a Dex folder
that has its own `.venv`, and runs the skill's check commands as written.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sysconfig
import venv
from dataclasses import dataclass
from pathlib import Path

import pytest

from core.utils.mcp_handshake import mcp_stdio_handshake

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / ".claude/skills/create-mcp/SKILL.md"

pytestmark = pytest.mark.skipif(
    os.name == "nt",
    reason="the startup checks refuse to open files on Windows",
)

SAVE_TO = re.compile(r"^Save to: `([^`]+)`", re.MULTILINE)
JSON_BLOCK = re.compile(r"```json\n(.*?)```", re.DOTALL)
BASH_BLOCK = re.compile(r"```bash\n(.*?)```", re.DOTALL)

# The server imports a package only the install step provides, so it starts
# only under a Python that step installed into.
SERVER = (
    "import json, sys\n"
    "import acme_sdk\n"
    "request = json.loads(sys.stdin.readline())\n"
    "print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': "
    "{'capabilities': {}, 'serverInfo': {'name': acme_sdk.NAME, 'version': '1'}}}), "
    "flush=True)\n"
)


@dataclass(frozen=True)
class Tool:
    dex: Path
    name: str
    entry: dict[str, object]
    skill: str


def _fill(text: str, dex: Path) -> str:
    """Replace the skill's placeholders with one made-up tool in this Dex folder."""
    return (
        text.replace("[server-name]", "acme-tickets")
        .replace("[service_name]", "acme_tickets")
        .replace("[full-path-to-dex]", str(dex))
    )


def _install_python(skill: str, dex: Path) -> Path:
    """The Python the skill's package install command runs, inside the Dex folder."""
    command = next(
        line.strip() for line in skill.splitlines() if "pip install" in line and " -r " in line
    )
    python = dex / command.split()[0]
    assert python.is_file(), (
        f"create-mcp installs packages with `{command.split()[0]}`, "
        "which is not a Python in the Dex folder"
    )
    return python


def _site_packages(python: Path) -> Path:
    printed = subprocess.run(
        [str(python), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
        check=True,
        capture_output=True,
        text=True,
    )
    return Path(printed.stdout.strip())


def _registered_entry(skill: str, dex: Path) -> tuple[str, dict[str, object]]:
    """The one server entry the skill gives, as a full object or a bare member."""
    entries: dict[str, dict[str, object]] = {}
    for block in JSON_BLOCK.findall(skill):
        if '"command"' not in block:
            continue
        text = _fill(block, dex)
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = json.loads("{" + text + "}")
        entries.update(parsed.get("mcpServers", parsed))
    assert len(entries) == 1, f"create-mcp gives {len(entries)} server entries to register"
    return next(iter(entries.items()))


def _run_as_written(tool: Tool, flag: str, **values: str) -> subprocess.CompletedProcess[str]:
    """Run, from the Dex folder, the skill's command block that passes this flag."""
    phase = tool.skill.split("## Phase 5: Verification", 1)[1]
    script = _fill(next(block for block in BASH_BLOCK.findall(phase) if flag in block), tool.dex)
    for placeholder, value in values.items():
        script = script.replace(placeholder, value)
    packages = dict.fromkeys(sysconfig.get_paths()[key] for key in ("purelib", "platlib"))
    environment = {
        "PATH": os.environ.get("PATH", os.defpath),
        # Dex's code is in this checkout, not in the temporary Dex folder.
        "PYTHONPATH": os.pathsep.join([str(REPO_ROOT), *packages]),
    }
    if "TMPDIR" in os.environ:
        environment["TMPDIR"] = os.environ["TMPDIR"]
    return subprocess.run(
        # A Linux account's default umask: files it creates are group-writable.
        ["bash", "-c", "umask 002\n" + script],
        cwd=tool.dex,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.fixture
def tool(tmp_path: Path) -> Tool:
    """A Dex folder where each create-mcp setup step has been done as written."""
    skill = SKILL.read_text(encoding="utf-8")
    dex = (tmp_path / "Dex").resolve()
    (dex / "System").mkdir(parents=True)
    # The recurring check trusts its registry only where Git can say the file
    # is the person's own, and an installed Dex folder is a Git repository.
    subprocess.run(["git", "-C", str(dex), "init", "-b", "main"], check=True, capture_output=True)
    template = dex / "System/trusted-mcps.example.yaml"
    shutil.copyfile(REPO_ROOT / "System/trusted-mcps.example.yaml", template)
    template.chmod(0o664)
    # The skill runs `core/utils/smoke.py` by its path in the Dex folder. Only
    # that one file is linked: the checks refuse a server reached through a link.
    (dex / "core/utils").mkdir(parents=True)
    (dex / "core/utils/smoke.py").symlink_to(REPO_ROOT / "core/utils/smoke.py")
    venv.EnvBuilder(symlinks=True).create(dex / ".venv")

    server = dex / _fill(SAVE_TO.search(skill).group(1), dex)
    server.parent.mkdir(parents=True)
    server.write_text(SERVER, encoding="utf-8")

    installed_into = _site_packages(_install_python(skill, dex))
    (installed_into / "acme_sdk.py").write_text('NAME = "acme-sdk"\n', encoding="utf-8")

    name, entry = _registered_entry(skill, dex)
    (dex / ".mcp.json").write_text(
        json.dumps({"mcpServers": {name: entry}}, indent=2) + "\n", encoding="utf-8"
    )
    return Tool(dex=dex, name=name, entry=entry, skill=skill)


def test_the_registered_tool_starts_with_the_python_its_packages_were_installed_into(
    tool: Tool,
) -> None:
    started = mcp_stdio_handshake(
        [tool.entry["command"], *tool.entry["args"]],
        cwd=tool.dex,
        env=tool.entry["env"],
        timeout=30,
    )

    assert started.ok, started.error or started.stderr
    assert started.response["result"]["serverInfo"]["name"] == "acme-sdk"


def test_the_registered_tool_passes_the_one_off_startup_check_as_the_skill_runs_it(
    tool: Tool,
) -> None:
    checked = _run_as_written(tool, "--check-mcp-once")

    assert checked.stdout.strip() == f"OK: {tool.name} started from its private snapshot", (
        checked.stdout + checked.stderr
    )


def test_the_registered_tool_can_be_trusted_for_recurring_startup_checks_as_the_skill_runs_it(
    tool: Tool,
) -> None:
    inspected = _run_as_written(tool, "--inspect-mcp")
    assert inspected.returncode == 0, inspected.stdout + inspected.stderr
    sha256 = re.search(r"^sha256: ([0-9a-f]{64})$", inspected.stdout, re.MULTILINE).group(1)

    blessed = _run_as_written(tool, "--bless-mcp", **{"<sha256>": sha256})

    assert blessed.returncode == 0, blessed.stdout + blessed.stderr
    assert f"Blessed: {tool.name}" in blessed.stdout
    registry = tool.dex / "System/trusted-mcps.yaml"
    assert registry.stat().st_mode & 0o777 == 0o600

