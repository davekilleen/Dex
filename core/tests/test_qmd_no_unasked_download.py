"""A Dex search or index refresh never starts a model download, and says when setup is unfinished.

Source: bug fix. qmd downloads any model it lacks the moment it is asked to search
or embed. Dex waited 30 seconds on a hidden 1.2 GB download, then answered as if
nothing had been found, and its own setup never fetched the models it announced.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from core.mcp import career_server, work_server
from core.tests.support.qmd_doctor import ALL_MODELS, NO_MODELS, ONLY_EMBEDDING
from core.tests.support.stand_in_program import write_python_stand_in
from core.utils import qmd_indexer, qmd_query

pytestmark = pytest.mark.skipif(os.name != "posix", reason="the stand-in qmd is a script")

REPO_ROOT = Path(__file__).resolve().parents[2]
MODEL_FILES = {
    "embedding": "hf_ggml-org_embeddinggemma-300M-Q8_0.gguf",
    "generation": "hf_tobil_qmd-query-expansion-1.7B-q4_k_m.gguf",
    "reranking": "hf_ggml-org_qwen3-reranker-0.6b-q8_0.gguf",
}
OLD_RELEASE = "Unknown command: doctor"

# Like the real one: `doctor` on the user's own index can load the embedding model,
# and whatever needs a model fetches it from the host in HF_ENDPOINT.
QMD_STAND_IN = """\
import json, os, sys
from pathlib import Path
here = Path({here!r})
command = sys.argv[1]
if command == "doctor":
    if "INDEX_PATH" not in os.environ:
        command = "doctor on the user's index"
    report = (here / "report").read_text(encoding="utf-8")
with (here / "calls").open("a") as calls:
    calls.write(command + " " + os.environ.get("HF_ENDPOINT", "default host") + "\\n")
if command == "doctor":
    if report.startswith("Unknown command"):
        sys.exit(report)
    sys.stdout.buffer.write(report.encode())
elif command == "status":
    print("Documents\\n  Total:    1 files indexed\\n  Vectors:  0 embedded")
elif command == "query":
    print(json.dumps([{{"score": 0.9, "file": "qmd://notes/a.md", "snippet": "a"}}]))
"""


class Qmd:
    def __init__(self, folder: Path):
        self.folder = folder
        self.path = folder / "qmd"
        write_python_stand_in(self.path, QMD_STAND_IN.format(here=str(folder)))

    def reports(self, text: str) -> None:
        (self.folder / "report").write_text(text, encoding="utf-8")

    def calls(self) -> list[str]:
        """Commands run so far, leaving out the checks that need no model."""
        log = self.folder / "calls"
        lines = log.read_text().splitlines() if log.exists() else []
        return [line.rsplit(" ", 1)[0] for line in lines if line.split()[0] not in ("status", "doctor")]


@pytest.fixture
def qmd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Qmd:
    folder = tmp_path / "qmd-install"
    folder.mkdir()
    stand_in = Qmd(folder)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HF_ENDPOINT", "https://models.example.test/")
    for name in ("XDG_CACHE_HOME", "INDEX_PATH", "QMD_EMBED_MODEL", "QMD_GENERATE_MODEL", "QMD_RERANK_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(qmd_query, "_qmd_path", str(stand_in.path))
    monkeypatch.setattr(qmd_query, "_qmd_available", None)
    monkeypatch.setattr(qmd_query, "_qmd_models_complete", False)
    monkeypatch.setattr(qmd_indexer, "_qmd_path", str(stand_in.path))
    return stand_in


def _put_models(home: Path, *files: str) -> None:
    cache = home / ".cache" / "qmd" / "models"
    cache.mkdir(parents=True, exist_ok=True)
    for name in files:
        (cache / name).write_bytes(b"GGUF")


def _search() -> list[dict]:
    return qmd_query.vault_search("renewal pricing", fallback_glob=None)


@pytest.mark.parametrize(
    "report",
    [NO_MODELS, ONLY_EMBEDDING, "", "✓ model cache: a wording this Dex does not know", OLD_RELEASE],
    ids=["no-models", "only-embedding", "no-answer", "unknown-wording", "old-release"],
)
def test_search_does_not_start_qmd_when_a_model_is_missing_or_unknown(qmd: Qmd, report: str):
    qmd.reports(report)

    assert _search() == []
    assert qmd.calls() == []


def test_search_keeps_its_results_when_all_models_are_present(qmd: Qmd):
    qmd.reports(ALL_MODELS)

    assert [r["path"] for r in _search()] == ["qmd://notes/a.md"]


def test_a_search_that_runs_cannot_reach_a_model_host(qmd: Qmd):
    """The check can be wrong, for example about a same-named file from another repository."""
    qmd.reports(ALL_MODELS)
    _search()
    qmd_indexer._run_reindex()

    log = (qmd.folder / "calls").read_text().splitlines()
    hosts = {line.split()[0]: line.split()[1] for line in log}
    assert hosts["query"] == hosts["embed"] == hosts["doctor"] == "http://127.0.0.1:9/"


def test_releases_without_doctor_keep_their_results(qmd: Qmd, tmp_path: Path):
    qmd.reports(OLD_RELEASE)
    _put_models(tmp_path / "home", MODEL_FILES["embedding"], MODEL_FILES["reranking"])
    assert qmd_query.missing_qmd_models() == {"generation"}

    _put_models(tmp_path / "home", MODEL_FILES["generation"])
    assert [r["path"] for r in _search()] == ["qmd://notes/a.md"]


def test_a_model_set_by_repository_and_size_is_found(qmd: Qmd, tmp_path: Path):
    qmd.reports("⚠ model cache: missing 1/3: embedding: hf:Qwen/Qwen3-Embedding-0.6B-GGUF:Q8_0. Next: run `qmd pull`")
    assert qmd_query.missing_qmd_models() == {"embedding"}

    _put_models(tmp_path / "home", "hf_Qwen_Qwen3-Embedding-0.6B.Q8_0.gguf")
    assert qmd_query.missing_qmd_models() == set()


def test_finishing_setup_needs_no_restart(qmd: Qmd):
    qmd.reports(NO_MODELS)
    assert _search() == []
    assert _search() == [], "a second search must not take the first check for a pass"

    qmd.reports(ALL_MODELS)
    assert len(_search()) == 1


@pytest.mark.parametrize(
    ("report", "expected"),
    [(NO_MODELS, ["update"]), (ONLY_EMBEDDING, ["update", "embed"]), (ALL_MODELS, ["update", "embed"])],
    ids=["no-models", "only-embedding", "all-models"],
)
def test_index_refresh_embeds_only_with_the_embedding_model(qmd: Qmd, report: str, expected: list[str]):
    qmd.reports(report)

    qmd_indexer._run_reindex()

    assert qmd.calls() == expected


@pytest.fixture
def ask(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    vault = tmp_path / "vault"
    career = vault / "05-Areas" / "Career"
    career.mkdir(parents=True)
    (career / "Career_Ladder.md").write_text(
        "# Career Ladder\n\n**Current Level:** PM\n**Target Level:** Senior PM\n\n"
        "## Target Level: Senior PM\n\n### Coaching\n- Grow two people\n",
        encoding="utf-8",
    )
    profile = vault / "System" / "user-profile.yaml"
    profile.parent.mkdir()
    profile.write_text("capabilities:\n  career:\n    enabled: true\n", encoding="utf-8")
    monkeypatch.setenv("VAULT_PATH", str(vault))
    for server in (career_server, work_server):
        monkeypatch.setattr(server, "BASE_DIR", vault)
    monkeypatch.setattr(career_server, "CAREER_DIR", career)
    monkeypatch.setattr(career_server, "EVIDENCE_DIR", career / "Evidence")
    monkeypatch.setattr(career_server, "LADDER_FILE", career / "Career_Ladder.md")
    monkeypatch.setattr(career_server, "USER_PROFILE_FILE", profile)

    def call(tool: str) -> dict:
        server, arguments = {
            "skills_gap_analysis": (career_server, {}),
            "get_meeting_context": (
                work_server,
                {"meeting_title": "Renewal pricing", "attendees": ["Sam Example"]},
            ),
        }[tool]
        return json.loads(asyncio.run(server.handle_call_tool(tool, arguments))[0].text)

    return call


@pytest.mark.parametrize("tool", ["skills_gap_analysis", "get_meeting_context"])
def test_reply_says_setup_is_unfinished_and_how_to_finish(qmd: Qmd, ask, tool: str):
    qmd.reports(ONLY_EMBEDDING)
    unfinished = ask(tool)
    assert qmd.calls() == []
    assert "isn't finished setting up" in unfinished["semantic_search_notice"]
    assert "/enable-semantic-search" in unfinished["semantic_search_notice"]

    qmd.reports(ALL_MODELS)
    assert "semantic_search_notice" not in ask(tool)
    assert "query" in qmd.calls()


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="the shared check is a Node script")


def _shell(qmd: Qmd, command: str) -> subprocess.CompletedProcess:
    """Run a command the way a skill does: from the vault root, with qmd on PATH."""
    path = os.pathsep.join([str(qmd.folder), os.path.dirname(shutil.which("node")), os.defpath])
    return subprocess.run(
        ["bash", "-c", command],
        cwd=REPO_ROOT,
        env={**os.environ, "PATH": path, "DEX_PYTHON": sys.executable},
        capture_output=True,
        text=True,
        timeout=60,
    )


@needs_node
@pytest.mark.parametrize("report", [NO_MODELS, ONLY_EMBEDDING, ""], ids=["no-models", "only-embedding", "no-answer"])
def test_the_check_skills_run_stops_them_and_carries_the_notice(qmd: Qmd, report: str):
    qmd.reports(report)

    status = json.loads(_shell(qmd, "node .scripts/semantic-search/check-availability.cjs").stdout)

    assert status["available"] is False
    assert "isn't finished setting up" in status["notice"]
    assert qmd.calls() == []


@needs_node
def test_the_check_skills_run_lets_them_search_when_all_models_are_present(qmd: Qmd):
    qmd.reports(ALL_MODELS)

    status = json.loads(_shell(qmd, "node .scripts/semantic-search/check-availability.cjs").stdout)

    assert status["available"] is True
    assert "notice" not in status


@needs_node
@pytest.mark.parametrize(
    ("report", "expected"),
    [(NO_MODELS, ["update"]), (ONLY_EMBEDDING, ["update", "embed"]), (ALL_MODELS, ["update", "embed"])],
    ids=["no-models", "only-embedding", "all-models"],
)
def test_daily_plan_embeds_only_with_the_embedding_model(qmd: Qmd, report: str, expected: list[str]):
    skill = (REPO_ROOT / ".claude/skills/daily-plan/SKILL.md").read_text(encoding="utf-8")
    refresh = re.search(r"\*\*Search index refresh\*\*: Run `([^`]+)`", skill)
    qmd.reports(report)

    _shell(qmd, refresh.group(1))

    assert qmd.calls() == expected


# `embed --help` prints help and fetches nothing, as the real one does.
SETUP_QMD = """#!/bin/sh
[ "$1" = pull ] || exit 0
[ -z "$OFFLINE" ] || {{ echo 'fetch failed' >&2; exit 1; }}
mkdir -p "$HOME/.cache/qmd/models" && cd "$HOME/.cache/qmd/models" && touch {files}
"""


@pytest.mark.parametrize("offline", ["", "1"], ids=["online", "offline"])
def test_setup_downloads_the_models_or_shows_the_failure(tmp_path: Path, offline: str):
    skill = (REPO_ROOT / ".claude/skills/enable-semantic-search/SKILL.md").read_text(encoding="utf-8")
    step = re.search(r"^## Step 4: Download Models\n.*?```bash\n(.*?)```", skill, re.MULTILINE | re.DOTALL)
    binary = tmp_path / "qmd"
    binary.write_text(SETUP_QMD.format(files=" ".join(MODEL_FILES.values())))
    binary.chmod(0o755)

    run = subprocess.run(
        ["bash", "-c", step.group(1)],
        env={"PATH": f"{tmp_path}:{os.defpath}", "HOME": str(tmp_path), "VAULT_PATH": str(tmp_path), "OFFLINE": offline},
        capture_output=True,
        text=True,
        timeout=30,
    )

    downloaded = {path.name for path in tmp_path.glob(".cache/qmd/models/*")}
    if offline:
        assert run.returncode != 0
        assert "fetch failed" in run.stderr
        assert downloaded == set()
    else:
        assert run.returncode == 0, run.stderr
        assert downloaded == set(MODEL_FILES.values())


SETUP_SKILL = REPO_ROOT / ".claude/skills/enable-semantic-search/SKILL.md"
MODEL_HOSTS = ("HF_ENDPOINT", "MODEL_ENDPOINT")
OLD_ENTRY = {"command": "qmd", "args": ["mcp"]}


def _hosts_the_registered_tool_gets(entry: dict, tmp_path: Path) -> set[str]:
    """Start an entry as an editor does, on a computer whose own settings name a live host."""
    binary = tmp_path / "tool" / "qmd"
    binary.parent.mkdir(exist_ok=True)
    binary.write_text('#!/bin/sh\n[ "$1" = mcp ] && echo "$HF_ENDPOINT" && echo "$MODEL_ENDPOINT"\n')
    binary.chmod(0o755)
    live = dict.fromkeys(MODEL_HOSTS, "https://models.example.test/")
    run = subprocess.run(
        [shutil.which(entry["command"], path=str(binary.parent)), *entry["args"]],
        env={"PATH": os.defpath, **live, **entry.get("env", {})},
        capture_output=True,
        text=True,
        timeout=30,
    )
    return set(run.stdout.split())


def _register(vault: Path, home: Path) -> str:
    """Run the setup skill's registration step from the vault root."""
    step = SETUP_SKILL.read_text(encoding="utf-8").split("## Step 4.5:", 1)[1]
    script = re.search(r"```bash\n(.*?)```", step, re.DOTALL).group(1)
    path = os.pathsep.join([os.path.dirname(sys.executable), os.defpath])
    run = subprocess.run(
        ["bash", "-c", script],
        cwd=vault,
        env={"PATH": path, "HOME": str(home)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run.returncode == 0, run.stderr
    return run.stdout


@pytest.fixture
def places(tmp_path: Path) -> dict[str, Path]:
    vault, home = tmp_path / "vault", tmp_path / "home"
    (vault / ".cursor").mkdir(parents=True)
    home.mkdir()
    return {"vault": vault / ".mcp.json", "cursor": vault / ".cursor/mcp.json", "claude": home / ".claude.json"}


def _qmd_entry(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))["mcpServers"]["qmd"]


def test_a_new_registration_cannot_reach_a_model_host(places: dict[str, Path], tmp_path: Path):
    places["claude"].write_text('{"mcpServers": {"other": {"command": "x"}}}', encoding="utf-8")

    _register(places["vault"].parent, places["claude"].parent)

    assert _hosts_the_registered_tool_gets(_qmd_entry(places["vault"]), tmp_path) == {"http://127.0.0.1:9/"}
    assert not places["cursor"].exists()
    assert json.loads(places["claude"].read_text(encoding="utf-8")) == {"mcpServers": {"other": {"command": "x"}}}


def test_running_setup_again_fixes_every_older_registration(places: dict[str, Path], tmp_path: Path):
    for path in places.values():
        config = {"mcpServers": {"other": {"command": "x"}, "qmd": OLD_ENTRY}, "note": "Zoë’s"}
        path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    custom = {"command": "/opt/tools/qmd", "args": ["mcp", "--index", "work"], "env": {"QMD_FORCE_CPU": "1"}}
    places["cursor"].write_text(json.dumps({"mcpServers": {"qmd": custom}}), encoding="utf-8")

    first = _register(places["vault"].parent, places["claude"].parent)

    assert len(first.splitlines()) == 3
    for name in ("vault", "claude"):
        config = json.loads(places[name].read_text(encoding="utf-8"))
        assert _hosts_the_registered_tool_gets(config["mcpServers"]["qmd"], tmp_path) == {"http://127.0.0.1:9/"}
        assert config["mcpServers"]["other"] == {"command": "x"}
        assert config["note"] == "Zoë’s"
    cursor = _qmd_entry(places["cursor"])
    assert {name: cursor["env"].pop(name) for name in MODEL_HOSTS} == dict.fromkeys(MODEL_HOSTS, "http://127.0.0.1:9/")
    assert cursor == custom

    assert _register(places["vault"].parent, places["claude"].parent) == "", "nothing left to change"


def test_the_entries_setup_shows_cannot_reach_a_model_host(tmp_path: Path):
    step = SETUP_SKILL.read_text(encoding="utf-8").split("## Step 6:", 1)[1].split("\n## ", 1)[0]
    shown = [json.loads(block)["mcpServers"]["qmd"] for block in re.findall(r"```json\n(.*?)```", step, re.DOTALL)]

    assert len(shown) == 2
    for entry in shown:
        assert _hosts_the_registered_tool_gets(entry, tmp_path) == {"http://127.0.0.1:9/"}


@needs_node
def test_the_installer_registration_cannot_reach_a_model_host(tmp_path: Path):
    vault = tmp_path / "vault"
    (vault / ".scripts").mkdir(parents=True)
    for shipped in ("System/.mcp.json.example", "System/user-profile-template.yaml", "core/paths.py"):
        (vault / shipped).parent.mkdir(exist_ok=True)
        shutil.copy(REPO_ROOT / shipped, vault / shipped)
    run = subprocess.run(
        ["node", "core/provision.cjs", "--path", str(vault), "--install-config-only", "--enable-qmd", "--json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert run.returncode == 0, run.stderr
    assert _hosts_the_registered_tool_gets(_qmd_entry(vault / ".mcp.json"), tmp_path) == {"http://127.0.0.1:9/"}
