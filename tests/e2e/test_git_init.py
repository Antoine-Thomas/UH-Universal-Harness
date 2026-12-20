"""Lot 2 git-init, prouvé à l'écran.

Un dossier NON dépôt sert de workspace au serveur de test. Le panneau Projets montre
le chemin exact et le bouton « Initialiser Git » ; la confirmation est acceptée ou
refusée, et le CLI Git tranche : .git créé sur main, aucun commit, aucun remote.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e

from .conftest import open_app  # noqa: E402


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ("git", "-C", str(repo), *args),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


@pytest.fixture()
def plain_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "zone-non-git"
    folder.mkdir()
    (folder / "notes.txt").write_text("bonjour\n", encoding="utf-8")
    return folder


def open_projects(page) -> None:
    page.wait_for_selector("#splash", state="hidden", timeout=30000)
    if page.eval_on_selector("#providers-panel", "el => el.classList.contains('collapsed')"):
        page.click("#providers-open")
    page.click("#group-projects")
    page.wait_for_selector("#projects-list .project-row", timeout=20000)


def test_the_button_appears_with_the_exact_path_and_creates_a_main_repo(
    browser, make_server, plain_dir: Path
) -> None:
    server = make_server(workspace=plain_dir)
    context, page = open_app(browser, server)
    try:
        open_projects(page)
        page.wait_for_selector("#git-init-row", state="visible", timeout=20000)
        shown = page.eval_on_selector("#git-init-path", "el => el.textContent")
        assert shown == str(plain_dir.resolve()), shown

        page.once("dialog", lambda dialog: dialog.accept())
        page.click("#git-init")

        # Après succès, loadProjects() recharge : le workspace est désormais un dépôt et
        # la rangée disparaît (elle ne sert qu'aux dossiers hors dépôt).
        page.wait_for_function(
            "() => document.getElementById('git-init-row').hidden === true", timeout=30000
        )
        assert (plain_dir / ".git").is_dir(), "le dépôt n'a pas été créé"
        assert git(plain_dir, "symbolic-ref", "--short", "HEAD").stdout.strip() == "main"
        assert git(plain_dir, "rev-parse", "--verify", "HEAD").returncode != 0, "aucun commit"
        assert git(plain_dir, "remote").stdout.strip() == "", "aucun remote"
        assert (plain_dir / "notes.txt").read_text(encoding="utf-8") == "bonjour\n"
    finally:
        context.close()


def test_dismissing_the_confirmation_leaves_the_folder_untouched(
    browser, make_server, plain_dir: Path
) -> None:
    server = make_server(workspace=plain_dir)
    context, page = open_app(browser, server)
    try:
        open_projects(page)
        page.wait_for_selector("#git-init-row", state="visible", timeout=20000)
        page.once("dialog", lambda dialog: dialog.dismiss())
        page.click("#git-init")
        page.wait_for_timeout(600)
        assert not (plain_dir / ".git").exists(), "refus du dialogue : rien ne doit être créé"
    finally:
        context.close()


def test_a_repository_workspace_hides_the_button(browser, make_server, tmp_path: Path) -> None:
    repo = tmp_path / "deja-depot"
    repo.mkdir()
    assert git(repo, "init", "-b", "main").returncode == 0
    server = make_server(workspace=repo)
    context, page = open_app(browser, server)
    try:
        open_projects(page)
        hidden = page.eval_on_selector("#git-init-row", "el => el.hidden")
        assert hidden is True, "un dossier déjà dépôt ne propose pas d'initialiser"
    finally:
        context.close()
