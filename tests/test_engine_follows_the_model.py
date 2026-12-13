"""Le bouton « Démarrer le moteur local » suit le modèle choisi (U6c).

Mesure du 12/12 au soir : `qwen2.5:7b` choisi dans le sélecteur, le bouton a lancé
le GGUF de 32,7 Go configuré pour Qwen4 ; la carte s'est remplie, le petit modèle
n'a jamais eu de place et l'écran disait seulement « le modèle local charge ou
réfléchit ».
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from uh import engine


@pytest.fixture(autouse=True)
def _no_real_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Aucun test ne lance un vrai moteur ni ne démarre Ollama."""
    monkeypatch.setattr(
        engine,
        "vram",
        lambda: {"measured": True, "total_mb": 8192, "used_mb": 500, "free_mb": 7000},
    )
    monkeypatch.setattr(engine, "ollama_answers", lambda url=None: True)


def test_an_ollama_tag_starts_ollama_not_llama_cpp(monkeypatch: pytest.MonkeyPatch) -> None:
    from uh import ollama_spawn

    monkeypatch.setattr(ollama_spawn, "models", lambda target=None: ["qwen2.5:7b", "lfm3:latest"])
    monkeypatch.setattr(
        ollama_spawn, "ensure", lambda target=None, timeout=None: ollama_spawn.ALREADY_UP
    )
    warmed: list[str] = []

    class Answer:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"done": True}

    class Http:
        def post(self, url: str, json: dict[str, Any]) -> Answer:  # noqa: A002 - signature httpx
            warmed.append(json["model"])
            return Answer()

    monkeypatch.setattr(
        engine,
        "start",
        lambda *a, **k: pytest.fail("llama-server n'aurait pas dû être lancé pour un tag Ollama"),
    )

    outcome = engine.start_for("qwen2.5:7b", provider="ollama", confirm=True, client=Http())

    assert outcome["kind"] == "ollama", outcome
    assert outcome["model"] == "qwen2.5:7b"
    assert warmed == ["qwen2.5:7b"], warmed


def test_a_gguf_still_goes_through_llama_server(monkeypatch: pytest.MonkeyPatch) -> None:
    from uh import ollama_spawn

    monkeypatch.setattr(ollama_spawn, "models", lambda target=None: ["qwen2.5:7b"])
    launched: list[bool] = []

    def fake_start(confirm: bool = False, **_: Any) -> dict[str, Any]:
        launched.append(confirm)
        return {"state": "started"}

    monkeypatch.setattr(engine, "start", fake_start)

    outcome = engine.start_for(r"C:\Models\qwen4\big.gguf", confirm=True)

    assert outcome["kind"] == "llama.cpp", outcome
    assert launched == [True], launched


def test_a_full_card_refuses_instead_of_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    from uh import ollama_spawn

    monkeypatch.setattr(ollama_spawn, "models", lambda target=None: ["qwen2.5:7b"])
    monkeypatch.setattr(
        engine,
        "vram",
        lambda: {"measured": True, "total_mb": 8192, "used_mb": 7800, "free_mb": 400},
    )
    monkeypatch.setattr(
        ollama_spawn,
        "ensure",
        lambda target=None, timeout=None: pytest.fail("rien ne doit être lancé"),
    )

    with pytest.raises(engine.EngineError) as caught:
        engine.start_for("qwen2.5:7b", confirm=True)

    assert caught.value.status == 409
    assert "carte est pleine" in str(caught.value)
    assert "0.4 Go libres sur 8.0" in str(caught.value)


def test_without_a_click_nothing_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(engine.EngineError) as caught:
        engine.start_for("qwen2.5:7b", confirm=False)

    assert caught.value.status == 403


def test_an_empty_choice_is_named_not_guessed(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(engine.EngineError) as caught:
        engine.start_for("   ", confirm=True)

    assert caught.value.status == 400
    assert "aucun modèle choisi" in str(caught.value)


def test_a_mute_tag_list_falls_back_to_the_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """Service arrêté : la liste est vide, le fournisseur du tour départage."""
    from uh import ollama_spawn

    monkeypatch.setattr(ollama_spawn, "models", lambda target=None: [])
    monkeypatch.setattr(
        ollama_spawn, "ensure", lambda target=None, timeout=None: ollama_spawn.STARTED
    )
    monkeypatch.setattr(engine, "ollama_serves", engine.ollama_serves, raising=False)

    seen: list[bool] = []

    def fake_start(confirm: bool = False, **_: Any) -> dict[str, Any]:
        seen.append(True)
        return {"state": "started"}

    monkeypatch.setattr(engine, "start", fake_start)
    monkeypatch.setattr(engine, "_warm", lambda name, client=None: {"done": True})

    # fournisseur ollama → on suppose un tag ; fournisseur inconnu → llama.cpp
    assert engine.start_for("qwen2.5:7b", provider="ollama", confirm=True)["kind"] == "ollama"
    assert engine.start_for("qwen2.5:7b", provider="", confirm=True)["kind"] == "llama.cpp"
    assert seen == [True], seen


def test_a_gguf_path_is_never_an_ollama_tag() -> None:
    assert engine.ollama_serves(r"C:\Models\x\model.gguf") is False
    assert engine.ollama_serves("/home/x/model.gguf") is False


def test_the_engine_panel_names_ollama_when_it_answers() -> None:
    """Le panneau dit la vérité : si Ollama répond, il le dit (scan existant)."""
    source = (Path(engine.__file__).parent / "web" / "static" / "machine.js").read_text(
        encoding="utf-8"
    )
    assert "Ollama répond" in source


def test_the_panel_says_ollama_answers_instead_of_nothing_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mesuré le 12/12 au soir : Ollama servait qwen2.5:7b, le panneau disait
    « aucun moteur local ne répond » — il ne regardait que llama-server."""
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)
    monkeypatch.setattr(engine, "ollama_answers", lambda url=None: True)
    monkeypatch.setattr(engine, "record", lambda: None)
    monkeypatch.setattr(engine, "gpu_processes", lambda: [])

    state = engine.status()

    assert state["ollama"]["running"] is True
    assert "Ollama répond" in state["sentence"], state["sentence"]
    assert "aucun moteur local ne répond" not in state["sentence"].lower()
