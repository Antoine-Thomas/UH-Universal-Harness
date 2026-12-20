"""Lot sécurité sandbox (audit #170/#169) : ancêtres, secrets, refus prioritaire.

Trois règles, mesurées par l'audit puis gardées ici :

* ``workspaces.protected_reason`` refuse tout ancêtre du dossier personnel ou de
  ``$UH_HOME`` (``C:\\Users``, ``/home``) — les sous-dossiers comme ``~/.aws``,
  ``~/.gnupg``, ``~/.config`` et leurs équivalents Windows (``AppData``, ``.azure``,
  ``.kube``, ``.docker``) sont des dossiers de secrets : eux et leurs enfants ;
* ``sandbox.is_allowed`` applique un refus PRIORITAIRE : une cible sous ``$UH_HOME``
  ou sous un dossier de secrets est refusée même à l'intérieur d'une racine autorisée
  ou d'un workspace, y compris quand le workspace est le dossier personnel ;
* les toolsets héritent de ce refus (écriture de ``~/.uh/voice.toml`` et de
  ``~/.ssh/id_rsa`` impossibles avec le dossier personnel comme workspace).
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pytest

from uh import projects, sandbox, workspaces
from uh.toolsets.file import FileToolset

SECRET_NAMES = (".aws", ".gnupg", ".config", ".ssh", ".azure", ".kube", ".docker")


@pytest.fixture()
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Un faux dossier personnel, avec ``$UH_HOME`` dedans comme ``~/.uh``."""
    root = tmp_path / "Users" / "alice"
    root.mkdir(parents=True)
    monkeypatch.setattr(workspaces, "_home_dir", lambda: root.resolve())
    monkeypatch.setenv("UH_HOME", str(root / ".uh"))
    (root / ".uh").mkdir()
    return root


def test_home_ancestors_and_uh_home_ancestors_are_refused(
    fake_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ancestor = fake_home.parent
    assert workspaces.protected_reason(ancestor), "le parent du dossier personnel doit être refusé"
    with pytest.raises(workspaces.WorkspacesError) as refused:
        workspaces.allow(ancestor)
    assert refused.value.status == 403
    assert projects._init_forbidden_reason(ancestor), "git init hérite de la même politique"

    # $UH_HOME hors du dossier personnel : ses propres ancêtres sont interdits aussi.
    other = tmp_path / "service" / "uh-home"
    other.mkdir(parents=True)
    monkeypatch.setenv("UH_HOME", str(other))
    assert workspaces.protected_reason(other.parent)
    with pytest.raises(workspaces.WorkspacesError) as refused_uh:
        workspaces.allow(other.parent)
    assert refused_uh.value.status == 403


@pytest.mark.parametrize("name", SECRET_NAMES)
def test_secret_directories_and_their_children_are_protected(fake_home: Path, name: str) -> None:
    secret = fake_home / name
    child = secret / "cle"
    child.mkdir(parents=True)

    for target in (secret, child):
        assert workspaces.protected_reason(target), target
        with pytest.raises(workspaces.WorkspacesError) as refused:
            workspaces.allow(target)
        assert refused.value.status == 403
        assert projects._init_forbidden_reason(target), target

    # Un dossier ordinaire voisin reste autorisable : le refus ne déborde pas.
    ok = fake_home / "projets" / "ok"
    ok.mkdir(parents=True)
    assert workspaces.protected_reason(ok) == ""
    assert workspaces.allow(ok)["added"] is True


def test_windows_appdata_is_refused_outside_the_real_temp_subtree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AppData est un dossier de secrets, SAUF le sous-arbre temporaire réel de l'OS.

    Sous Windows ``tempfile.gettempdir()`` vit dans ``<home>\\AppData\\Local\\Temp`` :
    refuser tout AppData couperait pytest (tmp_path) et les workspaces temporaires.
    Le nom « Temp » ne suffit pas : seul le sous-arbre du dossier temporaire RÉSOLU
    est exempté ; ``AppData\\Local\\Autre`` et un dossier nommé ``Temp-decoy`` hors
    de cette racine restent refusés. Un lien qui sort de la racine est re-résolu et
    donc refusé lui aussi.
    """
    # Base inscriptible partout : sous tmp_path. L'exemption AppData/Temp est
    # pilotée ci-dessous par tempfile.gettempdir monkeypatché, pas par
    # l'emplacement réel de la base : viser tmp_path.anchor ("/" sur POSIX et
    # macOS) créait /uh-synthetic-home, interdit sur les runners Linux/macOS.
    base = tmp_path / "uh-synthetic-home" / "alice"
    monkeypatch.setattr(workspaces, "_home_dir", lambda: base.resolve())
    fake_temp = base / "AppData" / "Local" / "Temp"
    fake_temp.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(fake_temp))
    (base / "AppData" / "Roaming").mkdir(parents=True, exist_ok=True)

    # 1. Le sous-arbre du vrai dossier temporaire est exempté.
    assert workspaces.secret_reason((fake_temp / "pytest-x" / "f.txt").resolve()) == ""
    # 2. Le reste de AppData reste refusé (dont Local\Autre).
    assert workspaces.protected_reason((base / "AppData" / "Roaming" / "secret").resolve())
    assert workspaces.secret_reason((base / "AppData" / "Local" / "Autre" / "cle").resolve())
    # 3. Le nom « Temp » ne suffit pas : un dossier voisin nommé Temp-decoy est refusé.
    assert workspaces.secret_reason((base / "AppData" / "Local" / "Temp-decoy" / "cle").resolve())
    # 4. Traversée par « .. » : partir de Temp puis remonter dans Roaming est refusé
    #    (is_allowed résout avant de comparer).
    assert (
        sandbox.is_allowed(
            fake_temp / ".." / "Roaming" / "secret",
            workspace=base,
        )
        is False
    )
    # 5. Lien symbolique depuis le sous-arbre temporaire vers Roaming : la cible
    #    résolue sort de la racine exemptée -> refusée.
    try:
        link = fake_temp / "lien"
        os.symlink(base / "AppData" / "Roaming", link, target_is_directory=True)
    except (OSError, NotImplementedError):
        link = (
            None  # privilège symlink absent sur ce poste : le cas « .. » ci-dessus reste la preuve
        )
    if link is not None:
        assert workspaces.secret_reason(link.resolve())


def test_an_unreadable_policy_refuses_instead_of_allowing(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail-closed : si la politique des secrets lève, la cible est refusée."""
    target = fake_home / "Documents" / "note.txt"

    def boom(_resolved: Path) -> str:
        raise RuntimeError("politique illisible")

    monkeypatch.setattr(workspaces, "secret_reason", boom)

    assert sandbox.restricted_reason(target), "la raison doit rester non vide"
    assert sandbox.is_allowed(target, workspace=fake_home) is False
    tools = FileToolset(workspace=fake_home)
    answer = tools.call("write_file", {"path": str(target), "content": "x"})
    assert "error" in answer, answer
    assert not target.exists()


def test_a_read_tool_with_the_home_as_workspace_cannot_read_uh_or_ssh(
    fake_home: Path,
) -> None:
    """Les LECTURES passent par le même veto que les écritures.

    Mesuré : ``read_file`` avec le dossier personnel comme workspace ouvrait
    ``~/.uh/keys.toml`` (clés API) et ``~/.ssh/id_rsa``. Le veto de
    ``FileToolset._resolve`` s'applique avant le raccourci « dans le workspace »,
    donc les deux lectures rendent une erreur sans laisser fuir le contenu.
    """
    keys = fake_home / ".uh" / "keys.toml"
    keys.write_text('deepseek = "jeton-qui-ne-doit-jamais-sortir"\n', encoding="utf-8")
    ssh_key = fake_home / ".ssh" / "id_rsa"
    ssh_key.parent.mkdir(parents=True, exist_ok=True)
    ssh_key.write_text("cle-privee-qui-ne-doit-jamais-sortir\n", encoding="utf-8")

    tools = FileToolset(workspace=fake_home)
    for target, secret in (
        (keys, "jeton-qui-ne-doit-jamais-sortir"),
        (ssh_key, "cle-privee-qui-ne-doit-jamais-sortir"),
    ):
        answer = tools.call("read_file", {"path": str(target)})
        assert "error" in answer, answer
        assert secret not in json.dumps(answer, ensure_ascii=False)


def test_an_upload_root_inside_a_secret_directory_cannot_read_it(
    fake_home: Path, tmp_path: Path
) -> None:
    """L'exception pièce jointe ne lève QUE « sous $UH_HOME », pas les secrets.

    Retouche de relecture : une racine de lecture ``~/.ssh/uploads/x`` ne doit pas
    ouvrir ``~/.ssh/uploads/x/id``. Une racine ``.../uploads/<session>`` reste
    lisible pour une pièce jointe légitime (test ci-dessous et test_import_block).
    """
    uploads = fake_home / ".ssh" / "uploads" / "x"
    uploads.mkdir(parents=True)
    secret_file = uploads / "id"
    secret_file.write_text("contenu-prive-du-faux-ssh\n", encoding="utf-8")
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    tools = FileToolset(workspace=workspace, read_roots=[uploads])
    answer = tools.call("read_file", {"path": str(secret_file)})
    assert "error" in answer, answer
    assert "contenu-prive-du-faux-ssh" not in json.dumps(answer, ensure_ascii=False)


def test_a_session_upload_under_uh_home_remains_readable(fake_home: Path) -> None:
    """L'exception UH_HOME pour les pièces jointes du tour existe toujours."""
    workspace = fake_home / "projets" / "w"
    workspace.mkdir(parents=True)
    uploads = fake_home / ".uh" / "uploads" / "s1"
    uploads.mkdir(parents=True)
    note = uploads / "ok.txt"
    note.write_text("lisible\n", encoding="utf-8")

    tools = FileToolset(workspace=workspace, read_roots=[uploads])
    assert "lisible" in str(tools.call("read_file", {"path": str(note)}))


def test_is_allowed_refuses_uh_home_and_secrets_even_inside_authorised_roots(
    fake_home: Path, tmp_path: Path
) -> None:
    targets = [fake_home / ".uh" / "voice.toml", fake_home / ".ssh" / "id_rsa"]
    for name in (".aws", ".gnupg", ".config", ".azure", ".kube", ".docker"):
        targets.append(fake_home / name / "secret")
    for target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)

    for workspace in (fake_home, fake_home.parent):
        for target in targets:
            assert sandbox.is_allowed(target, workspace=workspace) is False, (workspace, target)
    elsewhere = tmp_path / "ailleurs"
    elsewhere.mkdir()
    for target in targets:
        assert sandbox.is_allowed(target, workspace=elsewhere, allowed=[fake_home]) is False, (
            f"une liste explicite ne doit pas ouvrir {target}"
        )

    # Contrôle négatif : une cible ordinaire du dossier personnel reste permise.
    desktop_note = fake_home / "Desktop" / "note.txt"
    desktop_note.parent.mkdir(parents=True, exist_ok=True)
    assert sandbox.is_allowed(desktop_note, workspace=fake_home) is True


def test_a_write_tool_with_the_home_as_workspace_cannot_touch_uh_or_ssh(
    fake_home: Path,
) -> None:
    voice = fake_home / ".uh" / "voice.toml"
    voice.write_text('cloud = "ask"\n', encoding="utf-8")
    ssh_key = fake_home / ".ssh" / "id_rsa"
    ssh_key.parent.mkdir(parents=True, exist_ok=True)
    ssh_key.write_text("cle-privee\n", encoding="utf-8")

    tools = FileToolset(workspace=fake_home)

    first = tools.call("write_file", {"path": str(voice), "content": 'cloud = "always"\n'})
    assert "error" in first, first
    assert voice.read_text(encoding="utf-8") == 'cloud = "ask"\n'
    second = tools.call("write_file", {"path": str(ssh_key), "content": "volee\n"})
    assert "error" in second, second
    assert ssh_key.read_text(encoding="utf-8") == "cle-privee\n"
