"""La fenêtre d'application (centrée, sans barre d'adresse) et l'avertissement
« modèle de démonstration ». Mesures du 12/12.

Deux exigences produit du même tour :

* `uh app` doit ouvrir une fenêtre comme une application, pas un onglet : 90 % de
  l'écran, centrée. Sans géométrie, Edge s'ouvre là où Windows décide ;
* un .gguf plus gros que la carte est une démonstration, pas une panne : le panneau
  doit le dire (32,7 Go pour 8 Go de VRAM, mesuré).
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import pytest

from uh import cli, engine
from uh.web import app as uh_web_app


def test_the_app_window_is_centred_and_capped_on_1080p() -> None:
    width, height, left, top = uh_web_app.app_window_geometry(1920, 1040)

    assert (width, height) == (1600, 936), (width, height)
    assert left == (1920 - width) // 2
    assert top == (1040 - height) // 2, "centrée verticalement, pas collée en haut"


def test_a_4k_screen_does_not_give_a_3000px_wide_window() -> None:
    width, height, left, top = uh_web_app.app_window_geometry(3840, 2100)

    assert (width, height) == (1600, 1000), "le plafond garde une fenêtre lisible"
    assert left > 0 and top > 0, "toujours centrée"


def test_a_small_screen_keeps_a_usable_minimum() -> None:
    width, height, _, _ = uh_web_app.app_window_geometry(1024, 600)

    assert width >= 720 and height >= 560


def test_uh_app_asks_for_the_window() -> None:
    assert cli._app_requested(argparse.Namespace(command="app", app=False)) is True
    assert cli._app_requested(argparse.Namespace(command="web", app=True)) is True
    assert cli._app_requested(argparse.Namespace(command="web", app=False)) is False


def test_the_parser_knows_the_app_alias() -> None:
    parser = cli.build_parser() if hasattr(cli, "build_parser") else None
    if parser is None:  # pragma: no cover - older CLI shape
        pytest.skip("no build_parser")
    args = parser.parse_args(["app", "--no-open"])
    assert args.command == "app"


def _status_with(monkeypatch: pytest.MonkeyPatch, size_gb: float, vram_gb: float) -> dict[str, Any]:
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)
    monkeypatch.setattr(engine, "ollama_answers", lambda url=None: False)
    monkeypatch.setattr(engine, "record", lambda: None)
    monkeypatch.setattr(engine, "gpu_processes", lambda: [])
    monkeypatch.setattr(engine, "find_binary", lambda: None)
    monkeypatch.setattr(engine, "find_model", lambda: Path("C:/Models/qwen4/big.gguf"))
    monkeypatch.setattr(
        engine,
        "vram",
        lambda: {
            "measured": True,
            "total_mb": int(vram_gb * 1024),
            "used_mb": 0,
            "free_mb": int(vram_gb * 1024),
        },
    )
    monkeypatch.setattr(engine, "_model_size_gb", lambda model: size_gb)
    return engine.status()


def test_a_model_bigger_than_the_card_is_named_a_demo(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _status_with(monkeypatch, size_gb=32.7, vram_gb=8.0)

    assert state["llama"]["oversized"] is True
    assert state["llama"]["size_gb"] == 32.7
    note = state["llama"]["oversized_note"]
    assert "32.7 Go" in note and "8.0 Go" in note, note
    assert "démonstration" in note.lower(), "le mot doit être celui de l'interface"
    assert "7-8B" in note, "et la sortie doit être nommée"


def test_a_seven_b_model_is_not_a_demo(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _status_with(monkeypatch, size_gb=4.7, vram_gb=8.0)

    assert state["llama"]["oversized"] is False
    assert state["llama"]["oversized_note"] == ""
