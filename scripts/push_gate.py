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

The gate also checks **which tree it is about to validate** (G25). Git hands a
``pre-push`` hook one line per pushed reference, ``local_ref local_sha remote_ref
remote_sha``; the gate runs "ruff, mypy, pytest" in ``ROOT``, so a push of another
branch from this folder validated an unrelated tree. It now refuses when a pushed
commit is not ``HEAD``, when the working tree is dirty, or when a tag does not
point at ``HEAD``.

Two ways the references reach the script, and they are not equivalent:

* **stdin** — a real ``.git/hooks/pre-push``, one line per reference, all of them
  checked;
* **``PRE_COMMIT_TO_REF`` / ``PRE_COMMIT_FROM_REF`` / ``PRE_COMMIT_LOCAL_BRANCH``** —
  the pre-commit hook of this repository reads stdin itself and exports only the
  *first* non-deleted reference. A push carrying several references is therefore
  covered for its first one only; closing that needs the gate wired as a real
  ``pre-push`` hook instead of a pre-commit stage. ``PRE_COMMIT_LOCAL_BRANCH``
  carries the local ref name (``refs/heads/...`` or ``refs/tags/...``), which is
  what lets an annotated tag be peeled instead of refused on its tag object sha.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping, Optional

ROOT = Path(__file__).resolve().parents[1]


#: The all-zero object name git uses for "no such reference" (a created or deleted
#: branch). Forty zeros, never abbreviated.
ZERO_SHA = "0" * 40


@dataclass(frozen=True)
class PushRef:
    """One line of the pre-push protocol."""

    local_ref: str
    local_sha: str
    remote_ref: str
    remote_sha: str

    @property
    def is_deleted(self) -> bool:
        """A deleted reference has no tree to test, so it is not ours to refuse."""
        return self.local_sha == ZERO_SHA

    @property
    def is_tag(self) -> bool:
        return self.local_ref.startswith("refs/tags/") or self.remote_ref.startswith("refs/tags/")


def parse_refs(text: str) -> list[PushRef]:
    """The references git wrote on stdin; an unreadable line is no reference."""
    refs: list[PushRef] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 4:
            continue
        refs.append(PushRef(*parts))
    return refs


def refs_from_environment(env: Mapping[str, str]) -> list[PushRef]:
    """The single reference pre-commit exports for a pre-push stage, if any.

    ``PRE_COMMIT_LOCAL_BRANCH`` carries the pushed ref name (``refs/heads/...`` or
    ``refs/tags/...``). Without it an annotated tag's object sha looked like a
    foreign branch sha and the release tag was refused; with it ``is_tag`` peels
    the tag down to the commit it points at.
    """
    to_ref = (env.get("PRE_COMMIT_TO_REF") or "").strip()
    if not to_ref:
        return []
    local_ref = (env.get("PRE_COMMIT_LOCAL_BRANCH") or "").strip()
    return [PushRef(local_ref, to_ref, "", (env.get("PRE_COMMIT_FROM_REF") or "").strip())]


def check_refs(
    refs: Iterable[PushRef],
    *,
    head: str,
    dirty: bool,
    peel: Optional[Callable[[str], str]] = None,
) -> Optional[str]:
    """Why this push must not be validated here, or ``None`` when it may.

    Pure on purpose: the caller supplies ``head``, the working-tree state and how a
    tag is peeled, so the rule is tested without a repository.
    """
    live = [ref for ref in refs if not ref.is_deleted]
    if not live:
        return None
    if dirty:
        return (
            "push_gate: working tree is not clean — this gate validates the folder it "
            f"runs in, not HEAD ({head}). Commit or stash first; refusing."
        )
    for ref in live:
        if ref.local_sha == head:
            continue
        if ref.is_tag:
            target = peel(ref.local_sha) if peel is not None else ""
            if target == head:
                continue
            return (
                f"push_gate: tag {ref.local_ref or ref.local_sha} points at "
                f"{target or 'an unknown commit'}, not at HEAD {head}; refusing."
            )
        return (
            f"push_gate: tu testes un arbre, tu pousses un autre : HEAD={head}, "
            f"pousse={ref.local_sha} ({ref.local_ref or ref.remote_ref or 'refus'}); refusing."
        )
    return None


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


def _git(args: list[str]) -> str:
    """One read-only git query in this checkout; empty when git says no."""
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _incoming_refs() -> tuple[list[PushRef], str]:
    """The references git is pushing, and where they came from.

    stdin is the real hook (one line per reference); ``PRE_COMMIT_TO_REF`` is the
    pre-commit stage, which already consumed stdin and exports one reference.
    """
    text = ""
    if not sys.stdin.isatty():
        try:
            text = sys.stdin.read()
        except (OSError, ValueError):  # pytest's captured stdin, a closed pipe
            text = ""
    refs = parse_refs(text)
    if refs:
        return refs, "stdin"
    from_env = refs_from_environment(os.environ)
    if from_env:
        return from_env, "pre-commit"
    return [], ""


def _peel(sha: str) -> str:
    """The commit a tag points at, or empty when nothing can be resolved."""
    return _git(["rev-parse", f"{sha}^{{commit}}"])


def _refusal_from_refs() -> tuple[Optional[str], str]:
    """Check the pushed references against this tree; ``(message, origin)``."""
    interactive = sys.stdin.isatty()
    refs, origin = _incoming_refs()
    if not refs:
        if interactive:
            print(
                "[push-gate] no reference received (manual run): the tree check is skipped",
                flush=True,
            )
            return None, "manual"
        return (
            "push_gate: no pushed reference received (empty stdin, no PRE_COMMIT_TO_REF): "
            "refusing to validate a tree nobody named.",
            "",
        )
    head = _git(["rev-parse", "HEAD"])
    dirty = bool(_git(["status", "--porcelain"]))
    return check_refs(refs, head=head, dirty=dirty, peel=_peel), origin


def main() -> int:
    if _MISSING:
        names = ", ".join(dict.fromkeys(_MISSING))
        print(
            f"push_gate: project venv not found at {ROOT / '.venv'}; "
            f"refusing to run with PATH {names}",
            file=sys.stderr,
        )
        return 1
    refusal, _origin = _refusal_from_refs()
    if refusal:
        print(refusal, file=sys.stderr)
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
