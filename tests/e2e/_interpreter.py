"""Which interpreter runs ``uh web`` under the e2e harness, and from where.

Split out of ``conftest`` so a unit test can exercise the choice without importing
Playwright, and without a browser.

The decision is not cosmetic. Measured on 2026-12-22: the Linux e2e job runs in a
container that bind-mounts a Windows checkout, so ``.venv/Scripts/python.exe`` is
visible from POSIX and was preferred over ``.venv/bin/python``. Every test died at
setup with ``OSError: [Errno 8] Exec format error: '/repo/.venv/Scripts/python.exe'``
-- a run where nothing is tested and the failure reads like a broken product.

A foreign-platform interpreter can never be executed, so it is never a candidate:
the venv path is derived from the platform running the tests.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Mapping, Optional


def venv_interpreter(root: Path, platform: str = os.name) -> Path:
    """The venv interpreter of a checkout, for the platform that runs the tests."""
    if platform == "nt":
        return root / ".venv" / "Scripts" / "python.exe"
    return root / ".venv" / "bin" / "python"


def choose_interpreter(
    root: Path,
    env: Optional[Mapping[str, str]] = None,
    platform: str = os.name,
    fallback: Optional[str] = None,
) -> Path:
    """``UH_E2E_PYTHON`` when it names a file, else this platform's venv, else this one.

    ``UH_E2E_PYTHON`` stays first: a release check points it at a fresh venv on
    purpose (see ``docs/RELEASING.md``), and an explicit path that does not exist is
    ignored exactly as before rather than trusted.
    """
    values = os.environ if env is None else env
    explicit = (values.get("UH_E2E_PYTHON") or "").strip()
    candidates = [Path(explicit)] if explicit else []
    candidates.append(venv_interpreter(root, platform))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return Path(sys.executable if fallback is None else fallback)
