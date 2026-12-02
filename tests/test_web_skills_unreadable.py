"""A-1, par l'entrée réelle : /api/skills ne rend plus 500 sur un fichier illisible.

Les tests de `test_skills_unreadable.py` fixent la fonction ; ceux-ci passent par
la route que le panneau appelle, avec un token, un `UH_HOME` jetable et le même
client ASGI que `test_web_skill.py`.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

import httpx  # noqa: E402

from uh.web.app import create_app  # noqa: E402

TOKEN = "skills-unreadable-token-0123"
BASE = "http://127.0.0.1:8765"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class IdleProvider:
    model = "stub:1b"

    def chat(self, messages, tools, *, on_token=None):
        return {"role": "assistant", "content": "ok", "tool_calls": []}


def make_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir(parents=True, exist_ok=True)
    return create_app(
        token=TOKEN,
        port=8765,
        workspace=tmp_path,
        provider_factory=lambda kind, model: IdleProvider(),
        kind="stub",
        model="stub:1b",
    )


def client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE)


def seed(home: Path) -> None:
    folder = home / "skills"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "casse.md").write_bytes(b"\xff\xfe\x00broken")
    (folder / "propre.md").write_text("# Propre\n\n> ok\n", encoding="utf-8")


def test_the_listing_survives_an_unreadable_skill(tmp_path: Path, monkeypatch) -> None:
    app = make_app(tmp_path, monkeypatch)
    seed(tmp_path / "home")

    async def go() -> None:
        async with client(app) as http:
            response = await http.get("/api/skills", headers=AUTH)
            assert response.status_code == 200, response.text
            entries = {entry["name"]: entry for entry in response.json()["skills"]}
            assert entries["casse"]["unreadable"], entries["casse"]
            assert entries["propre"]["unreadable"] == ""

    asyncio.run(go())


def test_reading_an_unreadable_skill_is_a_422(tmp_path: Path, monkeypatch) -> None:
    app = make_app(tmp_path, monkeypatch)
    seed(tmp_path / "home")

    async def go() -> None:
        async with client(app) as http:
            response = await http.get("/api/skills/casse", headers=AUTH)
            assert response.status_code == 422, response.text
            assert "UTF-8" in response.json()["detail"]

    asyncio.run(go())
