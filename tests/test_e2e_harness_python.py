"""The e2e harness picks an interpreter this platform can actually execute.

Measured on 2026-12-22 in ``uh-e2e-linux``: the container bind-mounts a Windows
checkout, so ``.venv/Scripts/python.exe`` existed and was chosen ahead of
``.venv/bin/python``. Every e2e test failed at setup with ``Errno 8 Exec format
error`` -- 268 setup errors, nothing tested. These tests fix the choice itself.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from e2e._interpreter import choose_interpreter, venv_interpreter


def _fake_venv(root: Path, *parts: str) -> Path:
    path = root / ".venv" / Path(*parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    return path


def test_posix_ignores_a_windows_venv_even_when_it_is_visible(tmp_path: Path) -> None:
    _fake_venv(tmp_path, "Scripts", "python.exe")
    expected = _fake_venv(tmp_path, "bin", "python")
    chosen = choose_interpreter(tmp_path, env={}, platform="posix", fallback="/nonexistent")
    assert chosen == expected


def test_posix_does_not_run_the_windows_interpreter_without_bin(tmp_path: Path) -> None:
    """The regression itself: only Scripts/python.exe exists, so fall back to us."""
    _fake_venv(tmp_path, "Scripts", "python.exe")
    chosen = choose_interpreter(tmp_path, env={}, platform="posix", fallback="/fallback/python")
    assert chosen == Path("/fallback/python")
    assert chosen.suffix != ".exe"


def test_windows_keeps_scripts_python_exe(tmp_path: Path) -> None:
    expected = _fake_venv(tmp_path, "Scripts", "python.exe")
    _fake_venv(tmp_path, "bin", "python")
    assert choose_interpreter(tmp_path, env={}, platform="nt", fallback="/x") == expected


def test_the_explicit_override_still_wins(tmp_path: Path) -> None:
    _fake_venv(tmp_path, "bin", "python")
    pinned = _fake_venv(tmp_path / "other", "bin", "python")
    chosen = choose_interpreter(
        tmp_path, env={"UH_E2E_PYTHON": str(pinned)}, platform="posix", fallback="/x"
    )
    assert chosen == pinned


def test_an_override_that_does_not_exist_is_not_trusted(tmp_path: Path) -> None:
    expected = _fake_venv(tmp_path, "bin", "python")
    chosen = choose_interpreter(
        tmp_path,
        env={"UH_E2E_PYTHON": str(tmp_path / "gone" / "python")},
        platform="posix",
        fallback="/x",
    )
    assert chosen == expected


def test_no_venv_falls_back_to_this_interpreter(tmp_path: Path) -> None:
    assert choose_interpreter(tmp_path, env={}, platform="posix") == Path(sys.executable)


def test_the_current_platform_path_is_the_one_the_harness_expects() -> None:
    expected = (
        Path(".venv") / "Scripts" / "python.exe"
        if os.name == "nt"
        else Path(".venv") / "bin" / "python"
    )
    assert venv_interpreter(Path("root"), os.name) == Path("root") / expected
