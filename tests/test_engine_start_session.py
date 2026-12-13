"""Le bouton « Démarrer » sert le modèle de la **session**, pas le global.

Mesure du 13/12 au soir, sur l'application réelle (serveur + UHB + navigateur) :

```
POST /api/model   {"session_id": "...", "model": "qwen2.5:7b", "provider": "ollama"}
 -> {"session": "1210-5c05", ..., "persisted": true}
POST /api/engine/start {}
 -> {"kind": "ollama", "model": "qwen3:8b"}      <-- l'ancien modèle global
```

Le sélecteur écrit dans `app.state.session_models` ; la route lisait
`app.state.model`. Deux sessions, deux modèles, un seul bouton : il suivait le
mauvais. Aucun e2e ne pouvait le voir, puisqu'ils mockent le statut du moteur.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

from uh import engine
from uh.web.app import create_app

TOKEN = "test-token-0123456789"
BASE = "http://127.0.0.1:8765"
AUTH = {"X-UH-Token": TOKEN}


@pytest.fixture()
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir(parents=True, exist_ok=True)
    return create_app(
        token=TOKEN,
        port=8765,
        workspace=tmp_path,
        provider_factory=lambda kind, model: object(),
        kind="ollama",
        model="qwen3:8b",
    )


def _request(app: Any, method: str, path: str, payload: dict | None = None) -> httpx.Response:
    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=BASE) as client:
            call = client.post if method == "POST" else client.get
            return (
                await call(path, json=payload, headers=AUTH)
                if method == "POST"
                else await call(path, headers=AUTH)
            )

    return asyncio.run(go())


@pytest.fixture()
def started(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Aucun moteur réel : `start_for` retient ce qu'on lui a demandé."""
    seen: list[tuple[str, str]] = []

    def fake_start_for(model: str, *, provider: str = "", confirm: bool = False) -> dict:
        seen.append((model, provider))
        return {"kind": "ollama", "model": model, "state": "already_up"}

    monkeypatch.setattr(engine, "start_for", fake_start_for)
    return seen


def test_each_session_starts_its_own_model(app, started) -> None:
    first = _request(app, "POST", "/api/sessions", {"title": "a"}).json()["session"]["id"]
    second = _request(app, "POST", "/api/sessions", {"title": "b"}).json()["session"]["id"]
    for session_id, model in ((first, "qwen2.5:7b"), (second, "qwen3:8b")):
        _request(
            app,
            "POST",
            "/api/model",
            {"session_id": session_id, "model": model, "provider": "ollama"},
        )

    _request(app, "POST", "/api/engine/start", {"session_id": first, "confirm": True})
    _request(app, "POST", "/api/engine/start", {"session_id": second, "confirm": True})

    assert started == [("qwen2.5:7b", "ollama"), ("qwen3:8b", "ollama")]


def test_without_a_session_the_global_model_still_wins(app, started) -> None:
    _request(app, "POST", "/api/engine/start", {"confirm": True})

    assert started == [("qwen3:8b", "ollama")]


def test_an_explicit_model_in_the_body_is_never_overridden(app, started) -> None:
    session = _request(app, "POST", "/api/sessions", {"title": "c"}).json()["session"]["id"]
    _request(
        app,
        "POST",
        "/api/model",
        {"session_id": session, "model": "qwen2.5:7b", "provider": "ollama"},
    )

    _request(
        app,
        "POST",
        "/api/engine/start",
        {"session_id": session, "model": "lfm3:latest", "provider": "ollama", "confirm": True},
    )

    assert started == [("lfm3:latest", "ollama")]
