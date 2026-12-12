"""Choisir le binaire et le .gguf dans l'interface (U6b).

Le produit ne doit plus demander ``UH_LLAMA_BINARY`` : deux champs, un
« Parcourir » qui ouvre le dialogue du bureau, et un enregistrement qui **vérifie
les fichiers avant d'écrire**. Ce qui est prouvé ici, c'est la décision :

* un chemin qui n'existe pas, ou un modèle qui n'est pas un ``.gguf``, est refusé
  sans rien écrire — un mauvais chemin enregistré ressemble ensuite à une panne
  du moteur ;
* l'environnement garde la priorité sur le choix enregistré ;
* on ne change pas de binaire sous un moteur en cours d'exécution ;
* choisir n'est pas adopter : ``browse`` ne persiste rien, ``choose`` écrit.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Optional

import httpx
import pytest

from uh import engine
from uh.web.app import create_app

TOKEN = "test-token-0123456789"
BASE = "http://127.0.0.1:8765"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("UH_HOME", str(home))
    monkeypatch.delenv(engine.BINARY_ENV, raising=False)
    monkeypatch.delenv(engine.MODEL_ENV, raising=False)
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)
    monkeypatch.setattr(
        engine, "status", lambda url=None: {"llama": {"configured": True}, "sentence": "ok"}
    )
    return home


def _files(tmp_path: Path) -> tuple[Path, Path]:
    binary = tmp_path / "llama-server.exe"
    binary.write_text("x", encoding="utf-8")
    model = tmp_path / "qwen4-35b.gguf"
    model.write_text("x", encoding="utf-8")
    return binary, model


# --------------------------------------------------------------------------- #
# enregistrer un choix
# --------------------------------------------------------------------------- #
def test_a_binary_that_does_not_exist_is_refused_and_nothing_is_written(
    tmp_path, monkeypatch
) -> None:
    _home(monkeypatch, tmp_path)
    _, model = _files(tmp_path)

    with pytest.raises(engine.EngineError) as caught:
        engine.choose(str(tmp_path / "absent.exe"), str(model))

    assert caught.value.status == 400 and caught.value.reason == "bad_binary"
    assert engine.find_binary() is None
    assert not (tmp_path / "home" / "engine.json").exists(), "rien ne doit être écrit"


def test_a_model_that_is_not_a_gguf_is_refused(tmp_path, monkeypatch) -> None:
    _home(monkeypatch, tmp_path)
    binary, _ = _files(tmp_path)
    other = tmp_path / "modele.bin"
    other.write_text("x", encoding="utf-8")

    with pytest.raises(engine.EngineError) as caught:
        engine.choose(str(binary), str(other))

    assert caught.value.reason == "not_gguf"
    assert "llama-server ne charge que ce format" in str(caught.value)


def test_a_valid_choice_is_stored_and_used_by_the_engine(tmp_path, monkeypatch) -> None:
    _home(monkeypatch, tmp_path)
    binary, model = _files(tmp_path)

    engine.choose(str(binary), str(model))

    assert engine.find_binary() == binary
    assert engine.find_model() == model
    stored = json.loads((tmp_path / "home" / "engine.json").read_text(encoding="utf-8"))
    assert stored == {"binary": str(binary), "model": str(model)}


def test_the_choice_survives_a_config_toml_with_nested_tables(tmp_path, monkeypatch) -> None:
    """Mesuré le 12/12 : `write_layer` refuse un config.toml qui porte `[mcp]`.

    Le choix du moteur vit donc dans `$UH_HOME/engine.json`, pas dans la
    configuration : une table que l'écrivain plat ne saurait pas préserver ne doit
    pas empêcher de choisir un modèle.
    """
    home = _home(monkeypatch, tmp_path)
    (home / "config.toml").write_text('[mcp]\nallowed = ["read_file"]\n', encoding="utf-8")
    binary, model = _files(tmp_path)

    engine.choose(str(binary), str(model))

    assert engine.find_model() == model
    assert (home / "engine.json").exists()


def test_the_environment_still_wins_over_the_stored_choice(tmp_path, monkeypatch) -> None:
    _home(monkeypatch, tmp_path)
    binary, model = _files(tmp_path)
    engine.choose(str(binary), str(model))
    other = tmp_path / "autre.gguf"
    other.write_text("x", encoding="utf-8")
    monkeypatch.setenv(engine.MODEL_ENV, str(other))

    assert engine.find_model() == other


def test_a_path_that_vanished_after_being_stored_means_not_configured(
    tmp_path, monkeypatch
) -> None:
    _home(monkeypatch, tmp_path)
    binary, model = _files(tmp_path)
    engine.choose(str(binary), str(model))
    model.unlink()

    assert engine.find_model() is None


def test_the_choice_is_refused_while_an_engine_answers(tmp_path, monkeypatch) -> None:
    _home(monkeypatch, tmp_path)
    binary, model = _files(tmp_path)
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: True)

    with pytest.raises(engine.EngineError) as caught:
        engine.choose(str(binary), str(model))

    assert caught.value.status == 409 and caught.value.reason == "engine_running"


# --------------------------------------------------------------------------- #
# parcourir (le dialogue s'ouvre côté serveur)
# --------------------------------------------------------------------------- #
def test_browsing_returns_the_path_and_stores_nothing(tmp_path, monkeypatch) -> None:
    _home(monkeypatch, tmp_path)
    binary, _ = _files(tmp_path)

    answer = engine.browse("binary", picker=lambda kind: str(binary))

    assert answer == {"kind": "binary", "cancelled": False, "path": str(binary)}
    assert not (tmp_path / "home" / "engine.json").exists(), "choisir n'enregistre rien"


def test_a_cancelled_dialog_is_not_an_error(tmp_path, monkeypatch) -> None:
    _home(monkeypatch, tmp_path)

    assert engine.browse("model", picker=lambda kind: None) == {"kind": "model", "cancelled": True}


def test_only_the_binary_or_the_model_can_be_chosen(tmp_path, monkeypatch) -> None:
    _home(monkeypatch, tmp_path)

    with pytest.raises(engine.EngineError) as caught:
        engine.browse("key", picker=lambda kind: None)

    assert caught.value.status == 400


def test_a_second_dialog_is_refused_instead_of_stacking(tmp_path, monkeypatch) -> None:
    _home(monkeypatch, tmp_path)
    nested: dict[str, Any] = {}

    def picker(kind: str) -> Optional[str]:
        # Pendant que le premier dialogue est ouvert, un second clic arrive.
        with pytest.raises(engine.EngineError) as caught:
            engine.browse("model", picker=lambda k: "x.gguf")
        nested["status"] = caught.value.status
        nested["reason"] = caught.value.reason
        return None

    assert engine.browse("binary", picker=picker) == {"kind": "binary", "cancelled": True}
    assert nested == {"status": 409, "reason": "already_open"}


# --------------------------------------------------------------------------- #
# routes
# --------------------------------------------------------------------------- #
def make_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir(parents=True, exist_ok=True)
    return create_app(
        token=TOKEN,
        port=8765,
        workspace=tmp_path,
        provider_factory=lambda kind, model: object(),
        kind="stub",
        model="stub:1b",
    )


def call(app: Any, method: str, path: str, payload: dict[str, Any] | None = None) -> httpx.Response:
    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=BASE) as client:
            return await client.request(method, path, json=payload, headers=AUTH)

    return asyncio.run(go())


def test_configure_without_a_click_is_refused(tmp_path, monkeypatch) -> None:
    app = make_app(tmp_path, monkeypatch)
    binary, model = _files(tmp_path)

    response = call(
        app, "POST", "/api/engine/configure", {"binary": str(binary), "model": str(model)}
    )

    assert response.status_code == 400
    assert "confirm" in response.json()["detail"]


def test_configure_names_the_file_that_is_wrong(tmp_path, monkeypatch) -> None:
    _home(monkeypatch, tmp_path)
    app = make_app(tmp_path, monkeypatch)
    _, model = _files(tmp_path)

    response = call(
        app,
        "POST",
        "/api/engine/configure",
        {"binary": str(tmp_path / "absent.exe"), "model": str(model), "confirm": True},
    )

    assert response.status_code == 400
    assert "absent.exe" in response.json()["detail"]


def test_configure_stores_the_choice_and_answers_with_the_state(tmp_path, monkeypatch) -> None:
    _home(monkeypatch, tmp_path)
    app = make_app(tmp_path, monkeypatch)
    binary, model = _files(tmp_path)

    response = call(
        app,
        "POST",
        "/api/engine/configure",
        {"binary": str(binary), "model": str(model), "confirm": True},
    )

    assert response.status_code == 200
    assert response.json()["llama"]["configured"] is True
    assert engine.find_model() == model


def test_the_browse_route_delegates_to_the_engine(tmp_path, monkeypatch) -> None:
    _home(monkeypatch, tmp_path)
    app = make_app(tmp_path, monkeypatch)
    seen: list[str] = []

    def fake_browse(kind: str) -> dict[str, Any]:
        seen.append(kind)
        return {"kind": kind, "cancelled": False, "path": "C:/models/q.gguf"}

    monkeypatch.setattr(engine, "browse", fake_browse)

    response = call(app, "POST", "/api/engine/browse", {"kind": "model"})

    assert response.status_code == 200
    assert response.json()["path"] == "C:/models/q.gguf"
    assert seen == ["model"]
