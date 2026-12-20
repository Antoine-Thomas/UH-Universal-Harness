"""Lot 3 : le registre des dossiers autorisés et le verrou du workspace.

Ce que ces tests tiennent :

* un chemin n'entre qu'après ``resolve(strict=True)`` et le refus des dossiers protégés
  (système, ``$UH_HOME``, dossier personnel, ``~/.ssh``, racine de disque, dossiers
  personnels entiers) ;
* la LECTURE réapplique la même politique : un fichier forgé à la main ne peut ouvrir
  ni ``~/Desktop``, ni ``$UH_HOME``, ni un dossier système ;
* ``sandbox.configured_paths()`` et ``allowed_paths()`` voient le dossier autorisé ;
* ``config.toml`` n'est jamais réécrit ;
* le verrou se pose, se relit, se lève, et un registre cassé vaut un registre vide.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from uh import sandbox, workspaces


def _system_dir() -> Path | None:
    candidate = Path("C:/Windows") if os.name == "nt" else Path("/etc")
    return candidate if candidate.is_dir() else None


def test_allow_refuses_empty_missing_and_file_paths(tmp_path: Path) -> None:
    with pytest.raises(workspaces.WorkspacesError) as missing:
        workspaces.allow("   ")
    assert missing.value.status == 400

    with pytest.raises(workspaces.WorkspacesError) as absent:
        workspaces.allow(tmp_path / "nulle-part")
    assert absent.value.status == 400

    a_file = tmp_path / "fichier.txt"
    a_file.write_text("x\n", encoding="utf-8")
    with pytest.raises(workspaces.WorkspacesError) as not_dir:
        workspaces.allow(a_file)
    assert not_dir.value.status == 400


def test_protected_folders_are_refused_but_their_subfolders_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "fakehome"
    projet = fake_home / "Desktop" / "projet"
    (fake_home / "uh-workspace").mkdir(parents=True)
    (fake_home / ".ssh" / "cles").mkdir(parents=True)
    projet.mkdir(parents=True)
    monkeypatch.setattr(workspaces, "_home_dir", lambda: fake_home.resolve())

    uh_home = Path(os.environ["UH_HOME"]).resolve()
    uh_home.mkdir(parents=True, exist_ok=True)
    forbidden = [
        uh_home,
        fake_home,
        fake_home / "Desktop",
        fake_home / "Documents",
        fake_home / "uh-workspace",
        fake_home / ".ssh",
        fake_home / ".ssh" / "cles",
        Path(Path.cwd().anchor),
    ]
    system = _system_dir()
    if system is not None:
        forbidden.append(system)
    # Les dossiers non créés (Documents) sont refusés par « introuvable » : on ne
    # vérifie le 403 que sur ceux qui existent.
    for entry in [item for item in forbidden if item.is_dir()]:
        with pytest.raises(workspaces.WorkspacesError) as refused:
            workspaces.allow(entry)
        assert refused.value.status == 403, entry

    result = workspaces.allow(projet)
    assert result["ok"] is True and result["added"] is True
    assert result["path"] == str(projet.resolve())


def test_allow_writes_atomically_without_touching_config_toml(tmp_path: Path) -> None:
    uh_home = Path(os.environ["UH_HOME"])
    config = uh_home / "config.toml"
    config.write_text('default_model = "x"\n', encoding="utf-8")
    before = config.read_bytes()
    extra = tmp_path / "extra"
    extra.mkdir()

    result = workspaces.allow(extra)

    assert result["added"] is True
    data = json.loads(workspaces.allowed_file().read_text(encoding="utf-8"))
    assert data["version"] == 1 and data["locked_path"] is None
    assert [row["path"] for row in data["allowed"]] == [str(extra.resolve())]
    assert not workspaces.allowed_file().with_suffix(".json.tmp").exists()
    assert config.read_bytes() == before, "config.toml ne doit jamais etre reecrit"


def test_an_entry_already_covered_is_reported_not_duplicated(tmp_path: Path) -> None:
    parent = tmp_path / "racine"
    child = parent / "sous"
    child.mkdir(parents=True)

    first = workspaces.allow(parent)
    again = workspaces.allow(parent)
    nested = workspaces.allow(child)

    assert first["added"] is True
    assert again["added"] is False and again["covered_by"] == str(parent.resolve())
    assert nested["added"] is False and nested["covered_by"] == str(parent.resolve())
    assert len(workspaces.load()["allowed"]) == 1


def test_forget_removes_the_entry(tmp_path: Path) -> None:
    extra = tmp_path / "extra"
    extra.mkdir()
    workspaces.allow(extra)

    removed = workspaces.forget(str(extra.resolve()))
    again = workspaces.forget(str(extra.resolve()))

    assert removed["removed"] is True and removed["workspaces"] == []
    assert again["removed"] is False
    with pytest.raises(workspaces.WorkspacesError) as empty:
        workspaces.forget("   ")
    assert empty.value.status == 400


def test_a_forged_registry_cannot_open_protected_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "fakehome"
    (fake_home / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(workspaces, "_home_dir", lambda: fake_home.resolve())
    good = tmp_path / "bon"
    good.mkdir()
    uh_home = Path(os.environ["UH_HOME"]).resolve()
    uh_home.mkdir(parents=True, exist_ok=True)
    rows = [
        {"path": str(fake_home / "Desktop"), "label": "bureau", "added": ""},
        {"path": str(uh_home), "label": "uh", "added": ""},
        {"path": str(tmp_path / "disparu"), "label": "mort", "added": ""},
        {"path": str(good), "label": "bon", "added": ""},
    ]
    system = _system_dir()
    if system is not None:
        rows.insert(0, {"path": str(system), "label": "systeme", "added": ""})
    workspaces.save({"allowed": rows, "locked_path": None})

    roots = workspaces.allowed_roots()

    assert roots == [good.resolve()], roots


def test_sandbox_sees_the_registered_root_without_a_restart(tmp_path: Path) -> None:
    zone = tmp_path / "zone"
    extra = tmp_path / "extra"
    zone.mkdir()
    extra.mkdir()
    assert extra.resolve() not in sandbox.allowed_paths(zone)

    workspaces.allow(extra)

    assert extra.resolve() in workspaces.allowed_roots()
    assert extra.resolve() in sandbox.configured_paths()
    assert extra.resolve() in sandbox.allowed_paths(zone)
    assert sandbox.is_allowed(extra / "fichier.txt", workspace=zone) is True


@pytest.mark.skipif(
    sys.platform.startswith("win"),
    reason="os.symlink exige un privilège Windows que le runner n'a pas toujours",
)
def test_a_symlink_pointing_to_a_protected_folder_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "fakehome"
    (fake_home / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(workspaces, "_home_dir", lambda: fake_home.resolve())
    zone = tmp_path / "zone"
    zone.mkdir()
    link = zone / "lien"
    try:
        os.symlink(fake_home / "Desktop", link, target_is_directory=True)
    except OSError:
        pytest.skip("symlink indisponible")

    with pytest.raises(workspaces.WorkspacesError) as refused:
        workspaces.allow(link)

    assert refused.value.status == 403


def test_lock_freezes_and_releases(tmp_path: Path) -> None:
    active = tmp_path / "actif"
    active.mkdir()
    assert workspaces.locked_path() is None and workspaces.lock_state() == {
        "locked": False,
        "path": None,
    }

    state = workspaces.set_lock(True, active.resolve())

    assert state == {"locked": True, "path": str(active.resolve())}
    assert workspaces.locked_path() == str(active.resolve())
    data = json.loads(workspaces.allowed_file().read_text(encoding="utf-8"))
    assert data["locked_path"] == str(active.resolve())

    released = workspaces.set_lock(False, active.resolve())

    assert released == {"locked": False, "path": None}
    assert workspaces.locked_path() is None
    assert workspaces.lock_state()["locked"] is False


def test_a_corrupt_registry_reads_as_empty(tmp_path: Path) -> None:
    target = workspaces.allowed_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("{pas du json", encoding="utf-8")

    assert workspaces.load() == {"version": 1, "allowed": [], "locked_path": None}
    assert workspaces.allowed_roots() == []
    assert workspaces.locked_path() is None


def test_no_panel_code_calls_the_artifact_helper_say_with_a_message() -> None:
    """``say(figure, text)`` écrit dans une figure d'artefact ; avec un message il jette.

    Mesuré : ``say("…", "ok")`` dans initGit (lot 2) et les gestes du lot 3 levait
    « figure.querySelector is not a function », attrapé par le catch qui affichait
    « refusé » alors que l'action avait réussi. Les retours du panneau vont dans leurs
    éléments d'indice (#git-init-hint, #workspace-hint, #projects-hint).
    """
    source = (Path(__file__).resolve().parents[1] / "uh" / "web" / "static" / "app.js").read_text(
        encoding="utf-8"
    )
    assert 'say("' not in source and "say(`" not in source
