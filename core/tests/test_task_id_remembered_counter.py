"""generate_task_id remembers the last number so saving a task skips the scan.

Source: DES-1119 - saving a task from chat read every note in a big folder
(up to 25 s). The last number is kept in a small file next to Tasks.md, checked
against Tasks.md, and the folder scan is only the fallback. A number is never
reused.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from core.mcp import work_server

COUNTER = ".last-task-number"


@pytest.fixture
def vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "03-Tasks").mkdir(parents=True)
    (tmp_path / "04-Projects").mkdir()
    (tmp_path / "03-Tasks" / "Tasks.md").write_text(
        "- [ ] Open ^task-20260901-010\n", encoding="utf-8"
    )
    monkeypatch.setattr(work_server, "BASE_DIR", tmp_path)
    return tmp_path


def _forbid_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_names):
        raise AssertionError("folder scan ran")

    monkeypatch.setattr(work_server, "_max_task_number_in_folders", boom)


def test_first_save_scans_then_writes_counter(vault: Path) -> None:
    (vault / "04-Projects" / "p.md").write_text("^task-20260801-040", encoding="utf-8")
    assert work_server.generate_task_id().endswith("-041")
    assert (vault / "03-Tasks" / COUNTER).read_text().strip() == "41"


def test_later_saves_skip_the_scan_and_never_repeat(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work_server.generate_task_id()  # 011, writes counter
    _forbid_scan(monkeypatch)
    ids = [work_server.generate_task_id()[-3:] for _ in range(3)]
    assert ids == ["012", "013", "014"]


def test_higher_number_in_tasks_md_forces_fallback(vault: Path) -> None:
    (vault / "03-Tasks" / COUNTER).write_text("5\n", encoding="utf-8")
    assert work_server.generate_task_id().endswith("-011")


def test_hidden_higher_number_elsewhere_found_when_counter_missing(vault: Path) -> None:
    (vault / "04-Projects" / "p.md").write_text("^task-20260801-300", encoding="utf-8")
    assert work_server.generate_task_id().endswith("-301")


def test_garbled_counter_falls_back(vault: Path) -> None:
    (vault / "03-Tasks" / COUNTER).write_text("abc", encoding="utf-8")
    assert work_server.generate_task_id().endswith("-011")


def test_counter_ahead_of_files_is_never_lowered(vault: Path) -> None:
    (vault / "03-Tasks" / COUNTER).write_text("50\n", encoding="utf-8")
    assert work_server.generate_task_id().endswith("-051")
