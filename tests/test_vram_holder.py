"""La carte est tenue par un modèle Ollama : le panneau doit le nommer.

Mesures du 13/12 sur la machine de l'opérateur (RTX 3070 Ti, 8 Go) :

* `nvidia-smi` donnait 7,3 Go pris sur 8 Go mais, sous WDDM, la VRAM par processus
  est `N/A` — le panneau ne pouvait nommer que `TextInputHost.exe`,
  `explorer.exe` et `NVIDIA Overlay.exe` ;
* `/api/ps` disait la vérité : `qwen3:8b` résident à 5,9 Go (6 328 376 360 octets) ;
* `server.log` d'Ollama, au même moment : `tg = 2.43 t/s` — le modèle débordait sur
  la RAM, et c'est cela que l'utilisateur appelle « poussif ».
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from uh import ollama_spawn

STATIC = Path(__file__).resolve().parents[1] / "uh" / "web" / "static"
PS = {
    "models": [
        {
            "name": "qwen3:8b",
            "size_vram": 6328376360,
            "expires_at": "2026-12-13T11:37:31.9006622+01:00",
        }
    ]
}


class _Answer:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


def test_loaded_names_the_resident_model_and_its_share(monkeypatch) -> None:
    monkeypatch.setattr(httpx.Client, "get", lambda self, url: _Answer(PS))

    entries = ollama_spawn.loaded()

    assert [entry["name"] for entry in entries] == ["qwen3:8b"]
    assert entries[0]["vram_gb"] == pytest.approx(5.89, abs=0.01)


def test_a_mute_ollama_is_not_an_error(monkeypatch) -> None:
    def boom(self, url):
        raise httpx.ConnectError("refusé")

    monkeypatch.setattr(httpx.Client, "get", boom)

    assert ollama_spawn.loaded() == []


def test_status_names_the_holder_instead_of_the_desktop_processes(monkeypatch) -> None:
    from uh import engine

    monkeypatch.setattr(engine, "llama_answers", lambda base: False)
    monkeypatch.setattr(engine, "ollama_answers", lambda: True)
    monkeypatch.setattr(ollama_spawn, "loaded", lambda: [{"name": "qwen3:8b", "vram_gb": 5.89}])
    monkeypatch.setattr(
        engine,
        "vram",
        lambda: {
            "measured": True,
            "total_mb": 8192,
            "used_mb": 7442,
            "free_mb": 576,
            "total_gb": 8.0,
            "used_gb": 7.3,
            "free_gb": 0.6,
        },
    )

    answer = engine.status()

    assert "qwen3:8b" in answer["holder_note"]
    assert "5.9 Go" in answer["holder_note"]
    assert "Libérer la VRAM" in answer["holder_note"]
    assert answer["ollama"]["loaded"][0]["name"] == "qwen3:8b"


def test_a_running_engine_is_not_contradicted_by_a_holder_note(monkeypatch) -> None:
    from uh import engine

    monkeypatch.setattr(engine, "llama_answers", lambda base: True)
    monkeypatch.setattr(engine, "ollama_answers", lambda: True)
    monkeypatch.setattr(ollama_spawn, "loaded", lambda: [{"name": "qwen3:8b", "vram_gb": 5.89}])

    assert engine.status()["holder_note"] == ""


def test_the_panel_prints_the_holder_line() -> None:
    client = (STATIC / "machine.js").read_text(encoding="utf-8")

    assert "if (data.holder_note) box.appendChild(line(data.holder_note" in client


def test_the_configured_model_is_not_presented_as_loaded() -> None:
    """Le 13/12, « Modèle : Qwen4…gguf » a fait croire que Qwen4 tenait la carte."""
    client = (STATIC / "machine.js").read_text(encoding="utf-8")

    assert 'llama.running ? "chargé" : "configuré, non chargé"' in client


def test_an_oversized_ollama_model_is_flagged_in_status(monkeypatch) -> None:
    """T5 — ``oversized`` est exposé pour les modèles Ollama résidents (`/api/ps`)."""
    from uh import engine

    monkeypatch.setattr(engine, "llama_answers", lambda base: False)
    monkeypatch.setattr(engine, "ollama_answers", lambda: True)
    monkeypatch.setattr(engine, "record", lambda: None)
    monkeypatch.setattr(engine, "find_binary", lambda: None)
    monkeypatch.setattr(engine, "find_model", lambda: None)
    monkeypatch.setattr(engine, "gpu_processes", lambda: [])
    monkeypatch.setattr(
        ollama_spawn,
        "loaded",
        lambda: [
            {"name": "qwen3:8b", "vram_gb": 5.89, "size_gb": 20.3},
            {"name": "lfm3:latest", "vram_gb": 1.0, "size_gb": 1.1},
        ],
    )
    monkeypatch.setattr(
        engine,
        "vram",
        lambda: {
            "measured": True,
            "total_mb": 8192,
            "used_mb": 7442,
            "free_mb": 576,
            "total_gb": 8.0,
            "used_gb": 7.3,
            "free_gb": 0.6,
        },
    )

    answer = engine.status()

    loaded = answer["ollama"]["loaded"]
    assert loaded[0]["oversized"] is True
    assert loaded[1]["oversized"] is False
    note = answer["oversized_loaded_note"]
    assert "trop gros pour la carte" in note and "débordement RAM inévitable" in note, note
    assert "qwen3:8b" in note and "20.3 Go" in note, note
    assert answer["holder_note"], "la phrase « qui tient la carte » reste là"


def test_the_panel_names_the_oversized_ollama_model() -> None:
    client = (STATIC / "machine.js").read_text(encoding="utf-8")

    assert "engine-oversized" in client
    assert "trop gros pour la carte" in client
    assert "débordement RAM inévitable" in client
