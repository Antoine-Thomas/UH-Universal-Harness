"""The push gate must cover at least what the CI lint job covers.

Mesuré le 05/12 : la chaîne v2 était verte au `push-gate` et rouge sur le job
« ruff + mypy », parce que neuf fichiers mal formatés passaient un gate qui ne lançait
que `ruff check`. Un garde qui vérifie moins que la CI n'est pas un garde : il dit
« vert » sans avoir regardé ce que la fusion regardera.

Ces tests ne lancent pas le gate complet (il prend huit minutes) ; ils vérifient que la
commande de formatage **est** dans la liste et qu'elle **échoue** sur un fichier mal
formaté — c'est-à-dire qu'elle fait le travail, et pas seulement qu'elle est écrite.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts" / "push_gate.py"
LINT_WORKFLOW = ROOT / ".github" / "workflows" / "lint.yml"


def compact(text: str) -> str:
    """Le texte sans espaces ni retours à la ligne, pour comparer deux orthographes."""
    return "".join(text.replace("\n", "").split())


def test_the_gate_runs_a_format_check_over_the_whole_tree() -> None:
    source = GATE.read_text(encoding="utf-8")

    assert '("ruff format", _tool("ruff") + ["format", "--check", "."])' in source


def test_every_ci_lint_step_is_covered_by_the_gate() -> None:
    """Invariant : rien ne peut être vérifié par la CI et ignoré par le gate."""
    workflow = LINT_WORKFLOW.read_text(encoding="utf-8")
    gate = compact(GATE.read_text(encoding="utf-8"))

    assert "ruff check uh tests scripts" in workflow
    assert "ruff format --check ." in workflow

    assert compact('"check", "uh", "tests", "scripts"') in gate
    assert compact('"format", "--check", "."') in gate


def test_the_format_command_actually_fails_on_an_unformatted_file(tmp_path: Path) -> None:
    """La contre-épreuve : la commande mord, elle n'est pas décorative."""
    bad = tmp_path / "ugly.py"
    bad.write_text('x = {"a":1, "b":2}\nresult = f(x)\n', encoding="utf-8")

    ruff = ROOT / ".venv" / "Scripts" / "ruff.exe"
    command = [str(ruff)] if ruff.exists() else ["ruff"]
    first = subprocess.run(
        [*command, "format", "--check", "."], cwd=str(tmp_path), capture_output=True, text=True
    )

    assert first.returncode != 0, "un fichier mal formaté doit faire échouer le contrôle"

    subprocess.run([*command, "format", "."], cwd=str(tmp_path), check=True, capture_output=True)
    second = subprocess.run(
        [*command, "format", "--check", "."], cwd=str(tmp_path), capture_output=True, text=True
    )
    assert second.returncode == 0, "une fois formaté, le contrôle doit passer"
