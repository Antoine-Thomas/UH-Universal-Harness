"""T5 — la phrase d'attente d'un tour Ollama sait si le modèle tient sur la carte."""

from __future__ import annotations

import asyncio
import time

from uh import engine, ollama_spawn
from uh.web import app as web_app


def test_card_reading_adds_the_model_size_when_the_tag_list_answers(monkeypatch) -> None:
    monkeypatch.setattr(
        engine, "vram", lambda: {"measured": True, "total_mb": 8192, "free_mb": 614}
    )
    monkeypatch.setattr(
        ollama_spawn, "tag_size_gb", lambda name, **kw: 20.3 if name == "qwen4:35b" else None
    )

    reading = web_app._card_reading("ollama", "qwen4:35b")

    assert reading == {"vram_free_gb": 0.6, "vram_total_gb": 8.0, "model_gb": 20.3}


def test_card_reading_stays_silent_for_a_cloud_turn_or_unknown_size(monkeypatch) -> None:
    monkeypatch.setattr(
        engine, "vram", lambda: {"measured": True, "total_mb": 8192, "free_mb": 614}
    )
    monkeypatch.setattr(ollama_spawn, "tag_size_gb", lambda name, **kw: None)

    assert web_app._card_reading("deepseek", "deepseek-flash") == {}
    assert web_app._card_reading("ollama", "inconnu:1b") == {
        "vram_free_gb": 0.6,
        "vram_total_gb": 8.0,
    }


def test_card_reading_never_blocks_the_event_loop(monkeypatch) -> None:
    """R1 — une sonde lente (jusqu'à 2 s sur /api/tags) ne doit pas figer la boucle."""

    def slow_card_reading(kind: str, model: str = "") -> dict:
        time.sleep(0.3)
        return {"vram_free_gb": 0.6, "vram_total_gb": 8.0, "model_gb": 20.3}

    monkeypatch.setattr(web_app, "_card_reading", slow_card_reading)

    async def scenario() -> tuple[dict, float]:
        started = time.perf_counter()
        task = asyncio.create_task(web_app._card_reading_off_loop("ollama", "qwen4:35b"))
        await asyncio.sleep(0.02)
        tick_elapsed = time.perf_counter() - started
        return await task, tick_elapsed

    reading, tick_elapsed = asyncio.run(scenario())

    assert reading["model_gb"] == 20.3
    assert tick_elapsed < 0.15, f"la boucle a attendu {tick_elapsed:.3f} s"
