"""A server set up as integrate-mcp says must be one Dex loads, and must start.

Intent: the reported bug that integrate-mcp told Dex to add the server to
`System/.mcp.json` with an unfilled `{{VAULT_PATH}}` value, and to install a
Python server's package with a bare `pip`. Dex reads `System/.mcp.json` only
when the Dex folder has no `.mcp.json` of its own, and the installer always
writes one, so nothing loaded the server. A bare `pip` belongs to whichever
Python the computer finds first, so the package was missing from the Python
that started the server.

Dex's checks and Claude Code read the same file, the Dex folder's `.mcp.json`,
so the tests ask Dex's own loader and health check what they see there.

Intent: the ask that integrate-mcp stop having people paste a key into the
conversation. A key reaches the conversation when the skill's command holds it
or prints it, so the tests read what those commands were given and printed.

Each test reads from the skill the commands that install and register a server
and the entry to add, runs each in a Dex folder holding the tool list the
installer writes, and then asks Dex what it loads.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import venv
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.lifecycle import service
from core.utils import doctor
from core.utils.mcp_handshake import mcp_stdio_handshake

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / ".claude/skills/integrate-mcp/SKILL.md"

pytestmark = pytest.mark.skipif(
    os.name == "nt",
    reason="the skill's commands are written for macOS and Linux",
)

METHOD_HEADING = "#### For {method}s"
JSON_BLOCK = re.compile(r"```json\n(.*?)```", re.DOTALL)
BASH_BLOCK = re.compile(r"```bash\n(.*?)```", re.DOTALL)

SERVER_NAME = "acme-tickets"
PACKAGE = "acme-tickets-mcp"
KEY = "acme-example-key"
KEY_OF_ANOTHER_TOOL = "acme-other-tool-key"

# What the package's author published: a module and the program that runs it.
SERVER_MODULE = (
    "import json, sys\n"
    "def main():\n"
    "    request = json.loads(sys.stdin.readline())\n"
    "    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': "
    "{'capabilities': {}, 'serverInfo': {'name': 'acme-tickets-mcp', 'version': '1'}}}), "
    "flush=True)\n"
)


@dataclass(frozen=True)
class Setup:
    dex: Path
    home: Path
    skill: str
    installed_entries: int


def _wheel(folder: Path) -> Path:
    """Build the package as the file `pip` downloads from the package index."""
    files = {
        "acme_tickets_mcp.py": SERVER_MODULE,
        "acme_tickets_mcp-1.0.0.dist-info/METADATA": (
            "Metadata-Version: 2.1\nName: acme-tickets-mcp\nVersion: 1.0.0\n"
        ),
        "acme_tickets_mcp-1.0.0.dist-info/WHEEL": (
            "Wheel-Version: 1.0\nGenerator: dex-test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        ),
        "acme_tickets_mcp-1.0.0.dist-info/entry_points.txt": (
            f"[console_scripts]\n{PACKAGE} = acme_tickets_mcp:main\n"
        ),
    }
    record = []
    for name, content in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(content.encode()).digest())
        record.append(f"{name},sha256={digest.rstrip(b'=').decode()},{len(content.encode())}")
    record.append("acme_tickets_mcp-1.0.0.dist-info/RECORD,,")
    files["acme_tickets_mcp-1.0.0.dist-info/RECORD"] = "\n".join(record) + "\n"
    wheel = folder / "acme_tickets_mcp-1.0.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return wheel


def _method_section(skill: str, method: str) -> str:
    """The skill's setup text for one kind of server, up to the next heading."""
    heading = METHOD_HEADING.format(method=method)
    assert heading in skill, f"integrate-mcp has no setup section for a {method}"
    return re.split(r"^#{3,4} ", skill.split(heading, 1)[1], maxsplit=1, flags=re.MULTILINE)[0]


def _step(skill: str, number: int) -> str:
    return skill.split(f"### Step {number}:", 1)[1].split(f"\n### Step {number + 1}:", 1)[0]


def _fill(text: str, setup: Setup, package: str) -> str:
    return (
        text.replace("[server-name]", SERVER_NAME)
        .replace("[package-name]", package)
        .replace("[program-name]", PACKAGE)
        .replace("[full-path-to-home]", str(setup.home))
        .replace("[full-path-to-dex]", str(setup.dex))
    )


def _install_as_written(setup: Setup, method: str, package: str) -> None:
    """Run, from the Dex folder, every command the skill gives for this kind of server."""
    for block in BASH_BLOCK.findall(_method_section(setup.skill, method)):
        ran = subprocess.run(
            ["bash", "-c", "set -e\n" + _fill(block, setup, package)],
            cwd=setup.dex,
            env={
                "HOME": str(setup.home),
                "PATH": os.environ.get("PATH", os.defpath),
                # The package index is the wheel on disk, not the network.
                "PIP_NO_INDEX": "1",
                "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            },
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert ran.returncode == 0, f"integrate-mcp's command failed:\n{block}\n{ran.stderr}"


def _entry(setup: Setup, method: str, package: str) -> str:
    """The entry the skill gives for this kind of server."""
    step = _step(setup.skill, 5)
    after_label = re.split(rf"^For an? {method}:?$", step, maxsplit=1, flags=re.MULTILINE)
    blocks = JSON_BLOCK.findall(after_label[1] if len(after_label) == 2 else step)
    assert blocks, f"integrate-mcp gives no entry to register for a {method}"
    return _fill(blocks[0], setup, package)


def _run_step(setup: Setup, number: int, entry: str = "") -> subprocess.CompletedProcess[str]:
    """Run the one command a step of the skill gives, from the Dex folder."""
    (command,) = BASH_BLOCK.findall(_step(setup.skill, number))
    return subprocess.run(
        ["bash", "-c", _fill(command, setup, PACKAGE).replace("[entry]", entry.strip())],
        cwd=setup.dex,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _register(setup: Setup, entry: str) -> None:
    ran = _run_step(setup, 5, entry)
    assert ran.returncode == 0, f"integrate-mcp's command failed:\n{ran.stderr}"


def _loaded(setup: Setup, name: str) -> dict[str, object]:
    """The server's entry as Dex's own checks read it from the Dex folder."""
    servers = doctor._load_mcp_config(_context(setup))["mcpServers"]
    assert name in servers, f"Dex does not load {name} from the file integrate-mcp registers it in"
    return servers[name]


def _context(setup: Setup) -> doctor.DoctorContext:
    return doctor.DoctorContext(
        vault_root=setup.dex,
        repo_root=setup.dex,
        home=setup.home,
        now=datetime(2026, 12, 24, tzinfo=timezone.utc),
    )


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    """A Dex folder as the installer leaves it: its own Python and its tool list."""
    dex = (tmp_path / "Dex").resolve()
    home = (tmp_path / "home").resolve()
    (dex / "System").mkdir(parents=True)
    home.mkdir()
    # Dex's own entries name files under core/, which this checkout holds.
    (dex / "core").symlink_to(REPO_ROOT / "core", target_is_directory=True)
    venv.EnvBuilder(symlinks=True).create(dex / ".venv")
    template = json.loads((REPO_ROOT / "System/.mcp.json.example").read_text(encoding="utf-8"))
    installed = service._substitute_vault_path(template, str(dex))
    (dex / ".mcp.json").write_text(json.dumps(installed, indent=2) + "\n", encoding="utf-8")
    return Setup(
        dex=dex,
        home=home,
        skill=SKILL.read_text(encoding="utf-8"),
        installed_entries=len(installed["mcpServers"]),
    )


@pytest.mark.parametrize(
    "method",
    [
        pytest.param(
            "npm package",
            marks=pytest.mark.skipif(shutil.which("npx") is None, reason="an npm package starts with npx"),
        ),
        "Python package",
    ],
)
def test_dex_loads_the_registered_server_and_its_health_check_accepts_it(
    setup: Setup, tmp_path: Path, method: str
) -> None:
    package = str(_wheel(tmp_path)) if method == "Python package" else PACKAGE
    _install_as_written(setup, method, package)

    _register(setup, _entry(setup, method, package))

    _loaded(setup, SERVER_NAME)
    checked = doctor._probe_mcp_registered(_context(setup))
    assert checked.verdict == "OK", checked.detail
    assert f"All {setup.installed_entries + 1} registered MCP entries" in checked.detail


def test_a_python_server_starts_from_its_registered_entry(setup: Setup, tmp_path: Path) -> None:
    package = str(_wheel(tmp_path))
    _install_as_written(setup, "Python package", package)
    _register(setup, _entry(setup, "Python package", package))
    loaded = _loaded(setup, SERVER_NAME)

    started = mcp_stdio_handshake(
        [loaded["command"], *loaded["args"]],
        cwd=setup.dex,
        env={"PATH": os.defpath, **loaded["env"]},
        timeout=30,
    )

    assert started.ok, started.error or started.stderr
    assert started.response["result"]["serverInfo"]["name"] == "acme-tickets-mcp"


def test_the_key_reaches_the_server_without_passing_through_the_conversation(setup: Setup) -> None:
    tool_list = setup.dex / ".mcp.json"
    config = json.loads(tool_list.read_text(encoding="utf-8"))
    config["mcpServers"]["other-tool"] = {
        "command": "npx",
        "args": ["-y", "other-tool"],
        "env": {"OTHER_KEY": KEY_OF_ANOTHER_TOOL},
    }
    tool_list.write_text(json.dumps(config), encoding="utf-8")

    registered = _run_step(setup, 5, _entry(setup, "npm package", PACKAGE))
    before = _run_step(setup, 6)
    # What the person does in their own editor, following the words in step 6.
    placeholder = "<paste ENV_VAR_1 here>"
    assert placeholder in _step(setup.skill, 6)
    text = tool_list.read_text(encoding="utf-8")
    assert text.count(placeholder) == 1
    tool_list.write_text(text.replace(placeholder, KEY), encoding="utf-8")
    after = _run_step(setup, 6)

    assert before.stdout.strip() == "Still to fill in: ENV_VAR_1"
    assert after.stdout.strip() == "Every value is filled in"
    printed = "".join(ran.stdout + ran.stderr for ran in (registered, before, after))
    assert KEY not in printed
    assert KEY_OF_ANOTHER_TOOL not in printed
    assert _loaded(setup, SERVER_NAME)["env"] == {"ENV_VAR_1": KEY}
    assert _loaded(setup, "other-tool")["env"] == {"OTHER_KEY": KEY_OF_ANOTHER_TOOL}
    assert tool_list.stat().st_mode & 0o077 == 0


def test_a_file_the_person_broke_is_reported_without_printing_it(setup: Setup) -> None:
    _register(setup, _entry(setup, "npm package", PACKAGE))
    tool_list = setup.dex / ".mcp.json"
    text = tool_list.read_text(encoding="utf-8")
    tool_list.write_text(text.replace('"<paste ENV_VAR_1 here>"', KEY), encoding="utf-8")

    checked = _run_step(setup, 6)

    assert checked.returncode == 1
    assert "not valid JSON" in checked.stderr
    assert KEY not in checked.stdout + checked.stderr


def test_registering_a_taken_name_changes_nothing(setup: Setup) -> None:
    entry = _entry(setup, "npm package", PACKAGE)
    _register(setup, entry)
    tool_list = setup.dex / ".mcp.json"
    first = tool_list.read_bytes()

    again = _run_step(setup, 5, entry.replace(PACKAGE, "another-package"))

    assert again.returncode == 1
    assert "already registered" in again.stderr
    assert tool_list.read_bytes() == first
