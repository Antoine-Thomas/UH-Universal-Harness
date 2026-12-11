"""Pre-push gate: ruff, mypy and the full test suite, in that order.

The hook exists because a red commit that reaches CI is already published: on a
tag it would even be a release candidate. The gate stops at the first failure and
the push is refused.

Two details that matter on this project:

* ``UH_HOME`` is stripped from the child environment. A shell that exported it
  for a manual demo would otherwise leak into the test suite, and some tests
  spawn ``python -m uh`` which inherits it (that mistake once made a green test
  look red).
* nothing here prints or logs a key: the three commands never echo secrets.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


#: Tools the gate could not find inside the project venv. A non-empty list means
#: this process is *not* measuring what it thinks it measures (P-14, measured
#: 10/12: run from a worktree, the gate used the PATH `pytest`, i.e. another
#: environment, and still printed "green").
_MISSING: list[str] = []


def _venv_root() -> Path:
    """The checkout that owns the project venv.

    ``ROOT`` is the tree being pushed, and from a worktree that tree has no
    ``.venv``: the environment lives in the checkout that shares the git dir.
    So the search is, in order:

    * ``UH_VENV`` when the operator points at one explicitly;
    * the parent of ``git rev-parse --git-common-dir`` - worktrees share it;
    * ``ROOT`` itself.
    """
    override = os.environ.get("UH_VENV", "").strip()
    if override:
        return Path(override)
    try:
        common = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
    except OSError:  # pragma: no cover - git absente
        return ROOT
    if common.returncode == 0 and common.stdout.strip():
        git_dir = Path(common.stdout.strip())
        if not git_dir.is_absolute():
            git_dir = (ROOT / git_dir).resolve()
        shared = git_dir.parent
        if (shared / ".venv").exists():
            return shared
    return ROOT


def _tool(name: str) -> list[str]:
    """The tool from the project venv, and nothing else.

    No PATH fallback: `shutil.which("pytest")` may resolve to another environment
    (here the agent's venv), which validates the right code with the wrong
    packages. When the venv tool is absent the name is recorded in ``_MISSING``
    and ``main()`` refuses to run - fail-closed, no verdict.
    """
    venv = _venv_root()
    for candidate in (
        venv / ".venv" / "Scripts" / f"{name}.exe",
        venv / ".venv" / "bin" / name,
    ):
        if candidate.exists():
            return [str(candidate)]
    _MISSING.append(name)
    # Never executed: ``main()`` returns before any command runs. Kept as a
    # well-formed list so the module-level COMMANDS stay readable.
    return [sys.executable, "-m", name]


#: mypy juge `sys.platform` d'après la machine qui l'exécute. Un `ctypes.windll`
#: (Windows seulement dans typeshed) était donc vert ici et rouge sur le job
#: `ruff + mypy` d'un runner Linux — mesuré le 11/12, PR #148. La vérification est
#: rejouée pour l'autre plateforme : ce qui n'existe que chez l'une doit être lu
#: sans nommer l'attribut, sinon le gate dit « vert » sur un arbre que la CI
#: refuse.
_OTHER_PLATFORM = "linux" if sys.platform == "win32" else "win32"

#: The lint job of the CI runs three things, and this must run at least the same
#: three: `ruff check uh tests scripts`, `ruff format --check .`, then `mypy`.
#:
#: The format step was missing until 05/12: the chain was green here and red on the
#: `ruff + mypy` job, because nine unformatted files passed a gate that only looked at
#: `ruff check`. A gate that covers less than the CI is worse than no gate — it says
#: « green » without checking what the merge will check.
COMMANDS: list[tuple[str, list[str]]] = [
    ("ruff", _tool("ruff") + ["check", "uh", "tests", "scripts"]),
    ("ruff format", _tool("ruff") + ["format", "--check", "."]),
    ("mypy", _tool("mypy")),
    ("mypy (autre plateforme)", _tool("mypy") + ["--platform", _OTHER_PLATFORM]),
    ("pytest", _tool("pytest") + ["-q"]),
]


def _child_env() -> dict[str, str]:
    """The environment the three commands run in.

    Three things are removed or forced, all measured on 2026-11-18:

    * ``UH_HOME`` — a shell that exported it for a demo would otherwise leak into
      the suite, and some tests spawn ``python -m uh`` which inherits it.
    * every ``GIT_*`` variable — the hook runs with ``GIT_DIR`` and
      ``GIT_INDEX_FILE`` set, and ``tests/test_fixes.py`` builds throwaway
      repositories. With those inherited, 7 of its tests fail, and worse, one of
      them commits *into this repository*: a run with the leaked ``GIT_DIR``
      produced a commit that deleted the whole tree.
    * the caller's ``PYTHONPATH`` — ``_tool`` prefers ``.venv/Scripts/pytest.exe``,
      which does not put the cwd first: from a worktree it imported the *installed*
      uh-harness (another clone, another branch) and reported ``cannot import name
      'intent'``. Inheriting a host PYTHONPATH is no better: measured, 19 collection
      errors when it contributed another fastapi/pydantic.

    So: this repository, the project venv's dependencies, nothing else.
    """
    return {
        key: value
        for key, value in os.environ.items()
        if key != "UH_HOME" and not key.startswith("GIT_") and key != "PYTHONPATH"
    } | {"PYTHONPATH": str(ROOT)}


def main() -> int:
    if _MISSING:
        names = ", ".join(dict.fromkeys(_MISSING))
        print(
            f"push_gate: project venv not found at {ROOT / '.venv'}; "
            f"refusing to run with PATH {names}",
            file=sys.stderr,
        )
        return 1
    env = _child_env()
    for name, command in COMMANDS:
        print(f"[push-gate] {name} …", flush=True)
        result = subprocess.run(command, cwd=str(ROOT), env=env)
        if result.returncode != 0:
            print(
                f"[push-gate] {name} failed (exit {result.returncode}) — push refused",
                file=sys.stderr,
            )
            return result.returncode
    print("[push-gate] ruff, mypy and pytest are green")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
