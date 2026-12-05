"""Le garde de CI : `UH_REQUIRE_UHB=1` transforme un skip en échec.

Mesuré le 04/12 : lancés dans un environnement sans UHB, les trois tests d'intégration
affichaient « 3 skipped » et la CI restait verte. Une suite qui ne teste rien et qui le
dit en vert est pire qu'une suite absente : elle autorise à fusionner.

Les tests d'ici lancent pytest dans un processus séparé — c'est la seule façon de mesurer
ce qui se passe à la collecte — et isolent `HOME` pour qu'aucun checkout voisin de la
machine ne vienne rendre le résultat dépendant du poste.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = "tests/test_uhb_forbidden_integration.py"


def run_pytest(*, home: Path, require: str, named: Path) -> subprocess.CompletedProcess[str]:
    environment = {
        **os.environ,
        "UH_REQUIRE_UHB": require,
        "UH_UHB_PATH": str(named),
        # Aucun candidat de repli ne doit exister : candidate_checkouts() regarde aussi
        # Path.home(), donc un HOME vide rend « pas de checkout » déterministe.
        "HOME": str(home),
        "USERPROFILE": str(home),
    }
    environment.pop("PYTHONPATH", None)
    return subprocess.run(
        [sys.executable, "-m", "pytest", MODULE, "-q", "--no-header", "-p", "no:cacheprovider"],
        cwd=str(ROOT),
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
    )


def test_a_missing_checkout_is_a_skip_without_the_variable(tmp_path: Path) -> None:
    """Le comportement d'avant, conservé pour un poste sans UHB."""
    result = run_pytest(home=tmp_path / "vide", require="0", named=tmp_path / "absent")

    assert result.returncode == 0, result.stdout[-800:]
    assert "skipped" in result.stdout


def test_a_missing_checkout_is_a_failure_with_the_variable(tmp_path: Path) -> None:
    result = run_pytest(home=tmp_path / "vide", require="1", named=tmp_path / "absent")

    assert result.returncode != 0, "un skip ne doit plus passer pour un vert"
    output = result.stdout + result.stderr
    assert "UH_REQUIRE_UHB=1" in output
    assert "skipped" not in output.lower(), output[-800:]


def test_a_named_checkout_that_is_not_the_one_used_is_refused(tmp_path: Path) -> None:
    """`UH_UHB_PATH` n'est que le premier candidat : il faut vérifier qu'il a servi.

    Sans ce contrôle, une CI nommerait un arbre et en testerait un autre, sans le dire.
    """
    from uh import uhb_spawn

    if uhb_spawn.find_checkout() is None:
        pytest.skip("aucun checkout UHB sur cette machine")

    result = run_pytest(home=tmp_path / "vide", require="1", named=tmp_path / "absent")

    assert result.returncode != 0
    output = result.stdout + result.stderr
    assert "UH_UHB_PATH nomme" in output or "aucun checkout UHB" in output, output[-800:]
