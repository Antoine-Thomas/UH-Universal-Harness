"""Lot 2 git-init : ``projects.init`` n'initialise que là où c'est permis, et rien de plus.

Ce que ces tests tiennent :
* le dépôt créé est sur ``main``, sans commit, sans remote (git init -b main seul) ;
* les dossiers protégés sont refusés AVANT que git ne tourne (système, $UH_HOME, ~,
  ~/.ssh, racine de disque, ~/Desktop/Documents/Downloads eux-mêmes) ;
* un dossier hors workspace autorisé est refusé ; un dépôt existant, ou un dossier à
  l'intérieur d'un dépôt, est refusé (409) - y compris quand git lui-même se tait ;
* git < 2.28 : repli ``git init`` + ``git symbolic-ref HEAD refs/heads/main`` ;
* en cas de succès, le dépôt est enregistré dans projects.json.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from uh import projects, workspaces

pytestmark = pytest.mark.skipif(
    subprocess.run(("git", "--version"), capture_output=True, check=False).returncode != 0,
    reason="git absent",
)


def git(path: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ("git", "-C", str(path), *args),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    assert git(path, "init", "-b", "main").returncode == 0
    git(path, "config", "user.email", "t@example.invalid")
    git(path, "config", "user.name", "T")
    return path


@pytest.fixture()
def zone(tmp_path: Path) -> Path:
    zone = tmp_path / "zone"
    zone.mkdir()
    return zone


def test_init_creates_main_without_commit_or_remote(zone: Path) -> None:
    (zone / "notes.txt").write_text("bonjour\n", encoding="utf-8")

    result = projects.init(zone, workspace=zone)

    assert result["ok"] is True and result["branch"] == "main"
    assert result["created"] is True and result["committed"] is False
    assert (zone / ".git").is_dir()
    assert git(zone, "symbolic-ref", "--short", "HEAD").stdout.strip() == "main"
    assert git(zone, "rev-parse", "--verify", "HEAD").returncode != 0, "aucun commit attendu"
    assert git(zone, "remote").stdout.strip() == "", "aucun remote attendu"
    assert (zone / "notes.txt").read_text(encoding="utf-8") == "bonjour\n"
    assert result["project"]["ok"] is True
    assert result["project"]["reason_code"] == ""
    assert any(Path(row["path"]) == zone.resolve() for row in projects.load_registry())


def test_empty_missing_or_file_paths_are_refused(tmp_path: Path, zone: Path) -> None:
    with pytest.raises(projects.ProjectsError) as missing:
        projects.init("   ", workspace=zone)
    assert missing.value.status == 400

    with pytest.raises(projects.ProjectsError) as absent:
        projects.init(tmp_path / "nulle-part", workspace=zone)
    assert absent.value.status == 400

    file_path = zone / "fichier.txt"
    file_path.write_text("x\n", encoding="utf-8")
    with pytest.raises(projects.ProjectsError) as not_dir:
        projects.init(file_path, workspace=zone)
    assert not_dir.value.status == 400


def test_a_folder_outside_the_allowed_roots_is_refused(tmp_path: Path, zone: Path) -> None:
    outside = tmp_path / "ailleurs"
    outside.mkdir()

    with pytest.raises(projects.ProjectsError) as refused:
        projects.init(outside, workspace=zone)

    assert refused.value.status == 403
    assert not (outside / ".git").exists()


def test_system_folders_are_refused(zone: Path) -> None:
    system = Path("C:/Windows") if os.name == "nt" else Path("/etc")
    if not system.is_dir():
        pytest.skip("dossier système absent sur cette plateforme")
    with pytest.raises(projects.ProjectsError) as refused:
        projects.init(system, workspace=system)
    assert refused.value.status == 403 and "protégé" in str(refused.value)


def test_uh_home_is_refused(zone: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    uh_home = Path(os.environ["UH_HOME"]).resolve()
    uh_home.mkdir(parents=True, exist_ok=True)
    with pytest.raises(projects.ProjectsError) as refused:
        projects.init(uh_home, workspace=uh_home)
    assert refused.value.status == 403


def test_home_and_its_whole_folders_are_refused_but_subfolders_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "fakehome"
    (fake_home / "Desktop" / "projet").mkdir(parents=True)
    (fake_home / ".ssh").mkdir()
    monkeypatch.setattr(workspaces, "_home_dir", lambda: fake_home.resolve())

    for forbidden in (fake_home, fake_home / "Desktop", fake_home / ".ssh"):
        with pytest.raises(projects.ProjectsError) as refused:
            projects.init(forbidden, workspace=forbidden)
        assert refused.value.status == 403, forbidden
        assert not (forbidden / ".git").exists()

    nested = fake_home / "Desktop" / "projet"
    result = projects.init(nested, workspace=nested)
    assert result["ok"] is True and (nested / ".git").is_dir()


def test_a_drive_root_is_refused() -> None:
    root = Path(Path.cwd().anchor).resolve()
    with pytest.raises(projects.ProjectsError) as refused:
        projects.init(root, workspace=root)
    assert refused.value.status == 403


def test_an_existing_repository_is_refused_with_409(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "deja")
    with pytest.raises(projects.ProjectsError) as refused:
        projects.init(repo, workspace=repo)
    assert refused.value.status == 409

    inside = repo / "sous-dossier"
    inside.mkdir()
    with pytest.raises(projects.ProjectsError) as nested:
        projects.init(inside, workspace=repo)
    assert nested.value.status == 409
    assert not (inside / ".git").exists()


def test_a_dot_git_marker_in_a_parent_is_refused_even_when_git_is_silent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent = tmp_path / "parent"
    child = parent / "enfant"
    (parent / ".git").mkdir(parents=True)
    child.mkdir()
    monkeypatch.setattr(projects, "repo_root", lambda path: None)

    with pytest.raises(projects.ProjectsError) as refused:
        projects.init(child, workspace=parent)

    assert refused.value.status == 409
    assert not (child / ".git").exists()


def test_git_before_2_28_falls_back_to_symbolic_ref(
    zone: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_git = projects._git
    calls: list[tuple[str, ...]] = []

    def fake_git(path: Path, *args: str) -> subprocess.CompletedProcess:
        calls.append(args)
        if args == ("init", "-b", "main"):
            return subprocess.CompletedProcess(args, 128, "", "error: unknown switch `b'")
        return real_git(path, *args)

    monkeypatch.setattr(projects, "_git", fake_git)

    result = projects.init(zone, workspace=zone)

    assert result["branch"] == "main"
    assert ("init",) in calls
    assert ("symbolic-ref", "HEAD", "refs/heads/main") in calls
    assert git(zone, "symbolic-ref", "--short", "HEAD").stdout.strip() == "main"


@pytest.mark.skipif(
    sys.platform.startswith("win"),
    reason="os.symlink exige un privilège Windows que le runner n'a pas toujours",
)
def test_a_symlink_escaping_the_workspace_is_refused(tmp_path: Path, zone: Path) -> None:
    outside = tmp_path / "dehors"
    outside.mkdir()
    link = zone / "lien"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except OSError:
        pytest.skip("symlink indisponible")

    with pytest.raises(projects.ProjectsError) as refused:
        projects.init(link, workspace=zone)

    assert refused.value.status == 403
    assert not (outside / ".git").exists()


def test_describe_names_the_reason_code_of_a_non_repository(zone: Path) -> None:
    facts = projects.describe(zone)
    assert facts["ok"] is False
    assert facts["reason_code"] == "not_a_repo"
