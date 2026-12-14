"""Which files the scanner reads, and which it reports as skipped."""

from __future__ import annotations

from pathlib import Path

from agent_capability_scanner.adapters.files import read_project
from agent_capability_scanner.core.project import MAX_FILE_BYTES


def test_reads_python_files_and_skips_tooling_folders(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "agent.py").write_text("x = 1\n")
    (tmp_path / "pkg" / "notes.txt").write_text("not python\n")
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "copy.py").write_text("y = 2\n")
    for skipped in (".git", "__pycache__", "node_modules", "site-packages"):
        (tmp_path / skipped).mkdir()
        (tmp_path / skipped / "hidden.py").write_text("z = 3\n")
    (tmp_path / "myenv").mkdir()
    (tmp_path / "myenv" / "pyvenv.cfg").write_text("home = /usr\n")
    (tmp_path / "myenv" / "lib.py").write_text("w = 4\n")

    found = read_project(tmp_path)

    assert sorted(found.files) == ["build/copy.py", "pkg/agent.py"]
    assert found.skipped == []


def test_reports_files_it_cannot_read(tmp_path: Path) -> None:
    (tmp_path / "latin.py").write_bytes(b"name = '\xe9'\n")
    (tmp_path / "huge.py").write_text("#" * (MAX_FILE_BYTES + 1))
    outside = tmp_path.parent / f"{tmp_path.name}-outside.py"
    outside.write_text("secret = 1\n")
    (tmp_path / "link.py").symlink_to(outside)

    found = read_project(tmp_path)

    assert found.files == {}
    assert dict(found.skipped) == {
        "huge.py": f"file is larger than {MAX_FILE_BYTES} bytes",
        "latin.py": "file is not UTF-8 text",
        "link.py": "a symbolic link that leads outside the folder",
    }


def test_a_single_file_can_be_scanned(tmp_path: Path) -> None:
    script = tmp_path / "agent.py"
    script.write_text("x = 1\n")
    assert read_project(script).files == {"agent.py": "x = 1\n"}
