"""Lot 3 : les routes du registre des dossiers et du verrou du workspace.

Ce que ces tests tiennent :

* le jeton est requis sur les quatre routes ;
* ``POST /api/workspaces/allow`` accepte un sous-dossier réel et refuse (403) un dossier
  protégé, (400) un chemin absent ;
* ``POST /api/workspaces/lock`` fige le workspace actif : ``POST /api/projects/switch``
  rend alors ``409``, même vers un dépôt enregistré, et repasse ``200`` une fois levé ;
* ``DELETE /api/workspaces/allow`` retire l'entrée.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path
from urllib.parse import quote

import pytest

pytest.importorskip("fastapi")

import httpx  # noqa: E402

from uh import workspaces  # noqa: E402
from uh.web.app import create_app  # noqa: E402

TOKEN = "test-token-workspaces"
BASE = "http://127.0.0.1:8765"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class StubProvider:
    model = "stub:1b"

    def chat(self, messages, tools=None, stream=False, **kwargs):  # pragma: no cover
        raise RuntimeError("no turn runs here")


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    for args in (
        ("init", "-b", "main"),
        ("config", "user.email", "t@example.com"),
        ("config", "user.name", "T"),
    ):
        subprocess.run(("git", "-C", str(path), *args), capture_output=True, check=False)
    (path / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(("git", "-C", str(path), "add", "-A"), capture_output=True, check=False)
    subprocess.run(
        ("git", "-C", str(path), "commit", "-m", "first"), capture_output=True, check=False
    )
    return path


@pytest.fixture()
def atelier(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("uh.projects.allowed_root", lambda: tmp_path / "atelier")
    (tmp_path / "atelier").mkdir()
    workspace = tmp_path / "atelier" / "ici"
    workspace.mkdir()
    app = create_app(
        token=TOKEN,
        port=8765,
        host="127.0.0.1",
        workspace=workspace,
        provider_factory=lambda kind, model: StubProvider(),
        kind="stub",
        model="stub:1b",
    )
    return app, workspace


def call(app, method: str, path: str, payload: dict | None = None, headers: dict | None = None):
    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=BASE) as http:
            return await http.request(
                method, path, json=payload, headers=AUTH if headers is None else headers
            )

    return asyncio.run(run())


def test_the_workspaces_routes_require_the_token(atelier) -> None:
    app, _ = atelier
    assert call(app, "GET", "/api/workspaces", headers={}).status_code == 401
    assert call(app, "POST", "/api/workspaces/allow", {"path": "x"}, headers={}).status_code == 401
    assert call(app, "DELETE", "/api/workspaces/allow?path=x", headers={}).status_code == 401
    assert (
        call(app, "POST", "/api/workspaces/lock", {"locked": True}, headers={}).status_code == 401
    )


def test_the_state_starts_empty_and_names_the_active_workspace(atelier) -> None:
    app, workspace = atelier

    payload = call(app, "GET", "/api/workspaces").json()

    assert payload["ok"] is True
    assert payload["workspaces"] == []
    assert payload["locked"] is False and payload["path"] is None
    assert payload["active"] == str(workspace.resolve())


def test_allow_lists_then_forget_removes(tmp_path: Path, atelier) -> None:
    app, _ = atelier
    extra = tmp_path / "ailleurs" / "dossier"
    extra.mkdir(parents=True)

    response = call(app, "POST", "/api/workspaces/allow", {"path": str(extra)})

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ok"] is True and payload["added"] is True
    assert payload["path"] == str(extra.resolve())
    listed = call(app, "GET", "/api/workspaces").json()
    assert [row["path"] for row in listed["workspaces"]] == [str(extra.resolve())]
    assert (Path(os.environ["UH_HOME"]) / "allowed_workspaces.json").is_file()

    removed = call(
        app, "DELETE", f"/api/workspaces/allow?path={quote(str(extra.resolve()), safe='')}"
    )

    assert removed.status_code == 200 and removed.json()["removed"] is True
    assert call(app, "GET", "/api/workspaces").json()["workspaces"] == []


def test_allow_refuses_a_protected_folder_and_a_missing_one(
    tmp_path: Path, atelier, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _ = atelier
    fake_home = tmp_path / "fakehome"
    (fake_home / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(workspaces, "_home_dir", lambda: fake_home.resolve())

    refused = call(app, "POST", "/api/workspaces/allow", {"path": str(fake_home / "Desktop")})
    missing = call(app, "POST", "/api/workspaces/allow", {"path": str(tmp_path / "nulle-part")})

    assert refused.status_code == 403, refused.text
    assert not (Path(os.environ["UH_HOME"]) / "allowed_workspaces.json").exists()
    assert missing.status_code == 400


def test_lock_freezes_the_switch_until_it_is_released(tmp_path: Path, atelier) -> None:
    app, workspace = atelier
    other = make_repo(tmp_path / "atelier" / "autre")
    assert call(app, "POST", "/api/projects/add", {"path": str(other)}).status_code == 200

    locked = call(app, "POST", "/api/workspaces/lock", {"locked": True, "path": str(workspace)})

    assert locked.status_code == 200, locked.text
    assert locked.json() == {"ok": True, "locked": True, "path": str(workspace.resolve())}
    listed = call(app, "GET", "/api/workspaces").json()
    assert listed["locked"] is True and listed["path"] == str(workspace.resolve())
    blocked = call(app, "POST", "/api/projects/switch", {"path": str(other)})
    assert blocked.status_code == 409, blocked.text
    assert app.state.settings.workspace == workspace

    released = call(app, "POST", "/api/workspaces/lock", {"locked": False})

    assert released.status_code == 200
    assert released.json() == {"ok": True, "locked": False, "path": None}
    allowed = call(app, "POST", "/api/projects/switch", {"path": str(other)})
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["workspace"] == str(other.resolve())


def test_lock_validates_its_arguments(tmp_path: Path, atelier) -> None:
    app, workspace = atelier
    other = tmp_path / "atelier" / "sans-depot"
    other.mkdir()

    not_bool = call(app, "POST", "/api/workspaces/lock", {"locked": "oui"})
    wrong_path = call(app, "POST", "/api/workspaces/lock", {"locked": True, "path": str(other)})
    missing = call(
        app, "POST", "/api/workspaces/lock", {"locked": True, "path": str(tmp_path / "nulle-part")}
    )

    assert not_bool.status_code == 400
    assert wrong_path.status_code == 400
    assert missing.status_code == 400
    assert call(app, "GET", "/api/workspaces").json()["locked"] is False
    assert workspace.is_dir()
