"""Which files the scanner reads, and which it reports as skipped."""

from __future__ import annotations

from pathlib import Path

import pytest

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
    # Code in these can still be imported, so they are named. Hidden folders and caches are not.
    named = sorted(name for name, _ in found.skipped)
    assert named == [".git", "__pycache__", "myenv", "node_modules", "site-packages"]


def test_a_link_to_a_folder_is_named_and_not_followed(tmp_path: Path) -> None:
    (tmp_path / ".hidden").mkdir()
    (tmp_path / ".hidden" / "tool.py").write_text("x = 1\n")
    (tmp_path / "tools").symlink_to(tmp_path / ".hidden")

    found = read_project(tmp_path)

    assert found.files == {}
    assert [name for name, _ in found.skipped] == [".hidden", "tools"]
    assert found.skipped[1][1] == "a symbolic link to a folder, which is not followed"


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
        "latin.py": "file is not UTF-8 text, or not in the encoding it declares",
        "link.py": "a symbolic link that leads outside the folder",
    }


def test_a_single_file_can_be_scanned(tmp_path: Path) -> None:
    script = tmp_path / "agent.py"
    script.write_text("x = 1\n")
    assert read_project(script).files == {"agent.py": "x = 1\n"}


def test_python_files_in_a_cache_folder_are_named(tmp_path: Path) -> None:
    # `from __pycache__ import tool` works, so a source file there is not only a cache.
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "tool.py").write_text("x = 1\n")

    found = read_project(tmp_path)

    assert found.files == {}
    assert found.skipped == [
        ("__pycache__", "a cache folder that holds Python files, which is not read")
    ]


@pytest.mark.parametrize(
    "source",
    [
        # To UTF-8 the second line is one long comment. Python reads the coding line first.
        b"# coding: utf-7\n# a note+AAo-ran = 'yes'\n",
        b"\xef\xbb\xbfran = 'yes'\n",
        b"# -*- coding: latin-1 -*-\nnote = '\xe9'\nran = 'yes'\n",
    ],
)
def test_a_file_is_decoded_the_way_python_decodes_it(tmp_path: Path, source: bytes) -> None:
    (tmp_path / "agent.py").write_bytes(source)
    python: dict[str, object] = {}
    exec(compile(source, "agent.py", "exec"), python)  # noqa: S102
    assert python["ran"] == "yes"

    found = read_project(tmp_path)

    assert "ran = 'yes'" in found.files["agent.py"].splitlines()


@pytest.mark.parametrize("codec", ["no-such-codec", "rot13"])
def test_an_encoding_that_gives_no_text_is_named(tmp_path: Path, codec: str) -> None:
    (tmp_path / "agent.py").write_bytes(f"# coding: {codec}\nx = 1\n".encode())

    found = read_project(tmp_path)

    assert found.files == {}
    assert [name for name, _ in found.skipped] == ["agent.py"]


def test_hidden_and_nested_cache_folders_with_python_files_are_named(tmp_path: Path) -> None:
    for folder in (".lib", "__pycache__/sub"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "mailer.py").write_text("x = 1\n")
    (tmp_path / ".notes").mkdir()
    (tmp_path / ".notes" / "a.txt").write_text("text\n")

    found = read_project(tmp_path)

    assert found.files == {}
    assert [name for name, _ in found.skipped] == [".lib", "__pycache__"]


def test_compiled_code_that_python_would_load_is_named(tmp_path: Path) -> None:
    # Python loads a `.pyc` without source, and an extension module even before the source.
    (tmp_path / "__pycache__").mkdir()
    for name in ("alone.pyc", "with_source.pyc", "native.so", "native.py", "with_source.py"):
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "__pycache__" / "with_source.cpython-312.pyc").write_bytes(b"")

    found = read_project(tmp_path)

    assert [name for name, _ in found.skipped] == ["alone.pyc", "native.so"]
