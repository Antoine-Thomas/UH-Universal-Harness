"""P0-3A, côté UH : le secret opérateur est lu, jamais fabriqué, jamais élargi.

Le pendant de `uhb/tests/test_operator_token.py` : là-bas, c'est UHB qui refuse ;
ici, c'est UH qui doit présenter le bon secret — et seulement à la route qui exécute du
code. Deux propriétés valent d'être testées séparément du reste :

* UH ne crée jamais le secret. Un secret qu'un programme écrit pour lui-même protège
  contre les autres programmes qui ne le lisent pas — c'est-à-dire presque aucun ;
* le secret du shutdown n'ouvre pas l'exécution. Posséder le droit d'arrêter la pile
  n'est pas le droit d'y lancer du code.
"""

from __future__ import annotations

import pytest

from uh import uhb_spawn
from uh.toolsets.uhb import _operator_headers


def test_the_secret_comes_from_the_environment_first(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "operator-token"
    path.write_text("from-file\n", encoding="utf-8")
    monkeypatch.setenv(uhb_spawn.OPERATOR_TOKEN_ENV, "  from-env  ")
    monkeypatch.setenv(uhb_spawn.OPERATOR_TOKEN_FILE_ENV, str(path))

    assert uhb_spawn.operator_token() == "from-env"


def test_the_secret_falls_back_to_the_file(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "operator-token"
    path.write_text("  from-file  \n", encoding="utf-8")
    monkeypatch.delenv(uhb_spawn.OPERATOR_TOKEN_ENV, raising=False)
    monkeypatch.setenv(uhb_spawn.OPERATOR_TOKEN_FILE_ENV, str(path))

    assert uhb_spawn.operator_token() == "from-file"


def test_an_absent_secret_is_empty_and_nothing_is_created(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "absent" / "operator-token"
    monkeypatch.delenv(uhb_spawn.OPERATOR_TOKEN_ENV, raising=False)
    monkeypatch.setenv(uhb_spawn.OPERATOR_TOKEN_FILE_ENV, str(path))

    assert uhb_spawn.operator_token() == ""
    assert not path.exists(), (
        "UH ne fabrique jamais ce secret : un secret auto-écrit ne protège personne"
    )


def test_the_shutdown_secret_is_not_the_operator_secret(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(uhb_spawn.OPERATOR_TOKEN_ENV, raising=False)
    monkeypatch.setenv(uhb_spawn.OPERATOR_TOKEN_FILE_ENV, str(tmp_path / "absent"))
    monkeypatch.setenv(uhb_spawn.SHUTDOWN_TOKEN_ENV, "a-shutdown-secret")

    assert uhb_spawn.operator_token() == "", (
        "le secret du shutdown ne doit pas ouvrir l'exécution"
    )


def test_the_header_is_built_only_when_a_secret_exists(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(uhb_spawn.OPERATOR_TOKEN_ENV, "the-operator-secret")
    assert _operator_headers() == {"X-UHB-Token": "the-operator-secret"}

    monkeypatch.delenv(uhb_spawn.OPERATOR_TOKEN_ENV, raising=False)
    monkeypatch.setenv(uhb_spawn.OPERATOR_TOKEN_FILE_ENV, str(tmp_path / "absent"))
    assert _operator_headers() == {}, (
        "sans secret, aucun en-tête : UHB répond operator_token_missing, on ne simule pas"
    )


def test_a_secret_file_that_is_not_utf8_counts_as_absent(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un fichier illisible vaut « pas de secret », pas une exception de décodage.

    `UnicodeDecodeError` n'est pas un `OSError` : sans ce cas, un fichier corrompu
    faisait remonter l'exception au lieu de laisser UHB refuser proprement.
    """
    path = tmp_path / "operator-token"
    path.write_bytes(b"\xff\xfe pas de l'utf-8")
    monkeypatch.delenv(uhb_spawn.OPERATOR_TOKEN_ENV, raising=False)
    monkeypatch.setenv(uhb_spawn.OPERATOR_TOKEN_FILE_ENV, str(path))

    assert uhb_spawn.operator_token() == ""
