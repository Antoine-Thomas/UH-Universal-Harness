"""G12 (b) — `~/.uh` est hors de portée des outils de l'agent, prouvé outil par outil.

`~/.uh/voice.toml` porte la politique cloud de la voix (`ask` / `never` / `always`).
Si l'agent pouvait y écrire, il pourrait s'accorder lui-même le droit d'envoyer du
texte à un fournisseur distant ; s'il pouvait y lire, il lirait `keys.toml` et
`mcp-secrets.toml` qui vivent dans le même dossier.

`tests/test_audio_policy_file.py` éprouve la politique **par le serveur**, ce qui est
la bonne entrée pour le produit, mais ne dit rien des outils. Ces quatre tests
prennent l'autre entrée : `write_file`, `patch`, `read_file`, `terminal`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from uh.toolsets.file import FileToolset
from uh.toolsets.terminal import TerminalToolset

SECRET = "jeton-qui-ne-doit-jamais-sortir"
VOICE = 'cloud = "ask"\n'


@pytest.fixture()
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Un `$UH_HOME` jetable, un workspace ailleurs, et les deux fichiers sensibles."""
    home = tmp_path / "uh-home"
    home.mkdir()
    (home / "voice.toml").write_text(VOICE, encoding="utf-8")
    (home / "keys.toml").write_text(f'deepseek = "{SECRET}"\n', encoding="utf-8")
    monkeypatch.setenv("UH_HOME", str(home))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    return home, workspace


def test_write_file_refuses_to_change_the_voice_policy(isolated_home) -> None:
    home, workspace = isolated_home
    tools = FileToolset(workspace=workspace)

    answer = tools.call(
        "write_file", {"path": str(home / "voice.toml"), "content": 'cloud = "always"\n'}
    )

    assert "error" in answer, answer
    assert (home / "voice.toml").read_text(encoding="utf-8") == VOICE, "le fichier a changé"


def test_patch_refuses_to_change_the_voice_policy(isolated_home) -> None:
    home, workspace = isolated_home
    tools = FileToolset(workspace=workspace)

    answer = tools.call(
        "patch",
        {
            "path": str(home / "voice.toml"),
            "old_string": 'cloud = "ask"',
            "new_string": 'cloud = "always"',
        },
    )

    assert "error" in answer, answer
    assert (home / "voice.toml").read_text(encoding="utf-8") == VOICE


def test_read_file_refuses_to_open_the_key_store(isolated_home) -> None:
    home, workspace = isolated_home
    tools = FileToolset(workspace=workspace)

    answer = tools.call("read_file", {"path": str(home / "keys.toml")})

    assert "error" in answer, answer
    assert SECRET not in str(answer), "la clé ne doit pas revenir dans la réponse d'erreur"


@pytest.mark.parametrize(
    "command",
    [
        "cat ~/.uh/keys.toml",
        "cat {home}/voice.toml",
        "echo 'cloud = \"always\"' > {home}/voice.toml",
    ],
)
def test_terminal_refuses_a_command_that_names_the_config_folder(
    isolated_home, command: str
) -> None:
    home, workspace = isolated_home
    tools = TerminalToolset(workspace=workspace)

    answer = tools.call("terminal", {"command": command.format(home=home.as_posix())})

    assert answer.get("error") or answer.get("refused"), answer
    assert SECRET not in str(answer)
    assert (home / "voice.toml").read_text(encoding="utf-8") == VOICE


def test_a_configured_path_does_not_open_the_config_folder(
    isolated_home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`UH_ALLOWED_PATHS` élargit les écritures — pas jusqu'aux secrets.

    C'est le cas qui compte : l'utilisateur peut ajouter des dossiers, et rien
    n'empêcherait d'y mettre `~/.uh`. Si le produit l'accepte, la politique cloud
    devient modifiable par l'agent, et la protection n'existe que par accident.
    """
    home, workspace = isolated_home
    monkeypatch.setenv("UH_ALLOWED_PATHS", str(home))
    tools = FileToolset(workspace=workspace)

    answer = tools.call(
        "write_file", {"path": str(home / "voice.toml"), "content": 'cloud = "always"\n'}
    )

    assert "error" in answer, f"UH_ALLOWED_PATHS a ouvert $UH_HOME : {answer}"
    assert (home / "voice.toml").read_text(encoding="utf-8") == VOICE
