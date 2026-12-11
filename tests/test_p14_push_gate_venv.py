"""P-14 — le gate de push doit refuser de tourner hors du venv projet.

Mesuré le 10/12 en poussant depuis un worktree : `_tool()` cherche
`<ROOT>/.venv/Scripts/pytest.exe`, ne le trouve pas (le venv vit dans le clone
principal) et retombe sur `shutil.which("pytest")` — ici le venv de l'agent.
Le gate a alors rendu « green » en validant le bon code avec les mauvais paquets :
7 skips au lieu de 6, `uvicorn` importé depuis un autre environnement.

Un garde qui ne sait pas avec quoi il mesure n'est pas un garde : il refuse.
"""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts" / "push_gate.py"


def load_gate_from(tmp_path: Path) -> ModuleType:
    """Copie le gate dans un faux dépôt (sans `.venv`) et l'importe.

    C'est exactement la situation d'un worktree : le script est là, le venv du
    projet ne l'est pas.
    """
    target = tmp_path / "scripts" / "push_gate.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(GATE, target)
    spec = importlib.util.spec_from_file_location("push_gate_under_test", target)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["push_gate_under_test"] = module
    spec.loader.exec_module(module)
    return module


def test_the_gate_refuses_to_run_when_the_project_venv_is_absent(tmp_path: Path) -> None:
    module = load_gate_from(tmp_path)

    missing = getattr(module, "_MISSING", None)
    assert missing, "le gate doit constater l'absence du venv projet, pas se rabattre sur PATH"
    assert "pytest" in missing, f"outils manquants attendus, obtenu : {missing}"

    # Et il refuse : aucun des quatre contrôles n'est lancé.
    assert module.main() == 1, "sans venv projet, le gate doit sortir en erreur"


def test_the_gate_uses_the_venv_the_operator_points_at(tmp_path: Path, monkeypatch) -> None:
    """Un worktree n'a pas de `.venv` : le gate doit trouver celui du dépôt.

    Mesuré depuis un worktree de ce dépôt : `_venv_root()` rend le clone
    principal, donc le `pytest` du projet — et pas celui du `PATH`. Ce test fixe
    la porte de sortie pour un cas non standard (clone nu, venv déplacé) :
    `UH_VENV`.
    """
    fake = tmp_path / "elsewhere"
    (fake / ".venv" / "Scripts").mkdir(parents=True)
    tool = fake / ".venv" / "Scripts" / "pytest.exe"
    tool.write_text("", encoding="utf-8")

    module = load_gate_from(tmp_path / "repo")
    monkeypatch.setenv("UH_VENV", str(fake))

    assert module._venv_root() == fake
    assert module._tool("pytest") == [str(tool)]
