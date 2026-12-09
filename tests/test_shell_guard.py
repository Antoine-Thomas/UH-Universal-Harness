"""Lot E5 — l'effet d'une ligne de shell, décidé avant de la lancer.

Le retour de r/AI_Agents visait juste : un guard qui ne regarde que le NOM de
l'outil est contournable. Bloquer `git_push` ne sert à rien si `terminal` exécute
`git push origin main`. Le nom ne dit pas ce que la ligne fait ; la ligne le dit.

Ces tests couvrent les deux bouts : la classification seule, puis le refus réel,
sur un vrai `TerminalToolset` (rien ne doit être exécuté quand c'est refusé).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from uh.shellguard import classify
from uh.toolsets.terminal import TerminalToolset

# --- la classification, cas par cas ---------------------------------------


def test_a_push_is_irreversible() -> None:
    assert classify("git push origin main") == "irreversible"


def test_a_recursive_forced_delete_is_irreversible() -> None:
    assert classify("rm -rf /") == "irreversible"


def test_the_motif_inside_a_string_is_not_a_command() -> None:
    """``echo "git push"`` imprime un mot ; il ne pousse rien.

    C'est tout l'intérêt de parser au lieu de chercher le motif : un `grep` du
    texte classerait cette ligne comme irréversible, et l'outil deviendrait
    inutilisable sur sa propre documentation.
    """
    assert classify("echo 'git push'") == "fs:read"
    assert classify('echo "rm -rf /"') == "fs:read"


def test_a_plain_get_goes_out_but_changes_nothing() -> None:
    assert classify("curl https://example.com") == "net:egress"


def test_a_post_sends_a_body_to_a_third_party() -> None:
    assert classify("curl -X POST https://api.example.com") == "irreversible"
    assert classify("curl -d 'a=1' https://example.com") == "irreversible"


def test_reading_a_file_is_a_read() -> None:
    assert classify("cat fichier.txt") == "fs:read"


def test_the_worst_segment_decides_for_the_whole_line() -> None:
    assert classify("ls && git push") == "irreversible"
    assert classify("cat a.txt; rm -rf build") == "irreversible"


@pytest.mark.parametrize(
    "command",
    [
        "git commit -m 'x'",
        "git reset --hard HEAD~1",
        "git clean -fd",
        "del /f /s /q C:\\build",
        "mkfs.ext4 /dev/sda1",
        'powershell -Command "Remove-Item -Recurse -Force C:\\build"',
        "python -c \"open('x','w').write('y')\"",
    ],
)
def test_the_documented_shapes_are_irreversible(command: str) -> None:
    assert classify(command) == "irreversible"


def test_an_unknown_program_is_not_called_safe() -> None:
    """``unknown`` n'est pas ``sûr`` : l'appelant le journalise, il ne l'absout pas."""
    assert classify("pytest -q") == "unknown"
    assert classify("mytool --flag") == "unknown"


# --- le refus réel, sur le toolset ---------------------------------------


def _toolset(tmp_path: Path, approver=None) -> TerminalToolset:
    return TerminalToolset(workspace=tmp_path, allowed=[tmp_path], approver=approver)


def test_run_command_refuses_a_push_and_executes_nothing(tmp_path: Path) -> None:
    result = _toolset(tmp_path).terminal("git push origin main")

    assert result.get("refused") is True, f"la commande est partie : {result}"
    assert result.get("effect") == "irreversible"
    assert "exit_code" not in result, "rien ne doit avoir été lancé"
    assert "irreversible" in result["error"]


def test_run_command_leaves_a_harmless_command_alone(tmp_path: Path) -> None:
    result = _toolset(tmp_path).terminal("echo hello")

    assert result.get("refused") is not True
    assert result.get("exit_code") == 0
    assert "hello" in result.get("stdout", "")


def test_run_command_refuses_a_write_through_python(tmp_path: Path) -> None:
    """Best-effort assumé : le motif ``open(..., 'w')`` dans ``python -c``."""
    result = _toolset(tmp_path).terminal("python -c \"open('x','w').write('y')\"")

    assert result.get("refused") is True
    assert not (tmp_path / "x").exists(), "le fichier a été écrit malgré le refus"


def test_run_command_runs_what_an_approver_grants(tmp_path: Path) -> None:
    seen: list[tuple[str, str]] = []

    def approver(command: str, effect: str) -> bool:
        seen.append((command, effect))
        return True

    result = _toolset(tmp_path, approver).terminal("git push origin main")

    assert seen == [("git push origin main", "irreversible")], "l'approbateur n'a pas été consulté"
    assert result.get("refused") is not True
    assert "exit_code" in result, "la commande accordée doit être exécutée"


def test_an_approver_that_refuses_still_blocks(tmp_path: Path) -> None:
    result = _toolset(tmp_path, lambda command, effect: False).terminal("rm -rf build")

    assert result.get("refused") is True
    assert "exit_code" not in result
