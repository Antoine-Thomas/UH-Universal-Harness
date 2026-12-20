"""Lot 3 : dossiers autorisés et verrou du workspace, prouvés à l'écran.

Deux parcours : autoriser un sous-dossier précis puis le retirer (le registre
`allowed_workspaces.json` le porte, `config.toml` ne bouge pas), et poser le verrou
(le bouton passe à Verrouillé, les bascules sont désactivées, le serveur refuse en 409,
puis tout revient une fois levé).
"""

from __future__ import annotations

import json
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


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    assert git(path, "init", "-b", "main").returncode == 0
    git(path, "config", "user.email", "t@example.invalid")
    git(path, "config", "user.name", "T")
    (path / "README.md").write_text("bonjour\n", encoding="utf-8")
    git(path, "add", "-A")
    assert git(path, "commit", "-m", "first").returncode == 0
    return path


@pytest.fixture()
def plain_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "zone"
    folder.mkdir()
    return folder


def open_projects(page) -> None:
    page.wait_for_selector("#splash", state="hidden", timeout=30000)
    if page.eval_on_selector("#providers-panel", "el => el.classList.contains('collapsed')"):
        page.click("#providers-open")
    page.click("#group-projects")
    page.wait_for_selector("#projects-list .project-row", timeout=20000)
    page.wait_for_function(
        "() => document.getElementById('workspace-hint').textContent !== '—'", timeout=20000
    )


def registry(server) -> dict:
    target = Path(server.home) / "allowed_workspaces.json"
    if not target.is_file():
        return {}
    return json.loads(target.read_text(encoding="utf-8"))


def config_bytes(server):
    target = Path(server.home) / "config.toml"
    return target.read_bytes() if target.is_file() else None


def test_allow_select_forget_and_the_note_about_the_mcp_roots(
    browser, make_server, plain_dir: Path, tmp_path: Path
) -> None:
    extra = tmp_path / "ailleurs" / "dossier precis"
    extra.mkdir(parents=True)
    server = make_server(workspace=plain_dir)
    before = config_bytes(server)
    context, page = open_app(browser, server)
    try:
        open_projects(page)
        note = page.eval_on_selector("#workspace-note", "el => el.textContent")
        assert "config.toml" in note and "MCP atelier" in note, note
        assert (
            page.eval_on_selector("#workspace-lock", "el => el.getAttribute('aria-pressed')")
            == "false"
        )
        assert page.eval_on_selector("#workspace-lock", "el => el.textContent") == "Déverrouillé"

        page.fill("#workspace-path", str(extra))
        page.click("#workspace-allow")
        expected = str(extra.resolve())
        page.wait_for_function(
            "(p) => Array.from(document.querySelectorAll('#workspace-approved option')).some("
            "o => o.value === p)",
            arg=expected,
            timeout=20000,
        )
        page.wait_for_function(
            "() => document.getElementById('workspace-hint').textContent.includes('dossier autorisé')",
            timeout=20000,
        )
        assert registry(server)["allowed"][0]["path"] == expected
        assert registry(server)["locked_path"] is None
        assert config_bytes(server) == before, "config.toml ne doit pas bouger"

        page.select_option("#workspace-approved", expected)
        assert page.input_value("#workspace-path") == expected
        assert page.eval_on_selector("#workspace-forget", "el => el.disabled") is False

        page.once("dialog", lambda dialog: dialog.accept())
        page.click("#workspace-forget")
        page.wait_for_function(
            "(p) => !Array.from(document.querySelectorAll('#workspace-approved option')).some("
            "o => o.value === p)",
            arg=expected,
            timeout=20000,
        )
        assert registry(server)["allowed"] == []
        assert config_bytes(server) == before
    finally:
        context.close()


def test_lock_freezes_the_switch_and_unlock_releases_it(
    browser, make_server, plain_dir: Path, tmp_path: Path
) -> None:
    other = make_repo(tmp_path / "depot-b")
    registry_path = tmp_path / "seed-projects.json"
    registry_path.write_text(
        json.dumps({"projects": [{"path": str(other), "label": "depot-b", "added": ""}]}),
        encoding="utf-8",
    )

    def seed(home: Path) -> None:
        (home / "projects.json").write_text(
            registry_path.read_text(encoding="utf-8"), encoding="utf-8"
        )

    server = make_server(workspace=plain_dir, seed=seed)
    context, page = open_app(browser, server)
    try:
        open_projects(page)
        page.wait_for_selector("#projects-list .project-switch", timeout=20000)
        assert page.eval_on_selector("#projects-list .project-switch", "el => el.disabled") is False

        page.once("dialog", lambda dialog: dialog.accept())
        page.click("#workspace-lock")
        page.wait_for_function(
            "() => document.getElementById('workspace-lock').getAttribute('aria-pressed') === 'true'",
            timeout=20000,
        )
        assert page.eval_on_selector("#workspace-lock", "el => el.textContent") == "Verrouillé"
        assert page.eval_on_selector("#workspace-lock-path", "el => el.textContent") == str(
            plain_dir.resolve()
        )
        assert registry(server)["locked_path"] == str(plain_dir.resolve())
        assert page.eval_on_selector("#projects-list .project-switch", "el => el.disabled") is True

        refused = page.evaluate(
            """async (p) => {
              const r = await fetch("/api/projects/switch", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ path: p }),
              });
              return r.status;
            }""",
            str(other),
        )
        assert refused == 409, f"verrouillé : la bascule doit être refusée (409), vu {refused}"

        page.click("#workspace-lock")
        page.wait_for_function(
            "() => document.getElementById('workspace-lock').getAttribute('aria-pressed') === 'false'",
            timeout=20000,
        )
        assert registry(server)["locked_path"] is None
        assert page.eval_on_selector("#projects-list .project-switch", "el => el.disabled") is False

        # La bascule réelle depuis le bouton (corps JSON.stringify) : la ligne du dépôt B
        # devient la ligne courante.
        page.click("#projects-list .project-switch")
        page.wait_for_function(
            "(p) => { const row = document.querySelector('#projects-list .project-row.current');"
            " return Boolean(row) && row.dataset.path === p; }",
            arg=str(other.resolve()),
            timeout=30000,
        )
    finally:
        context.close()
