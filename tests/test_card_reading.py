"""T5 — la phrase d'attente d'un tour Ollama sait si le modèle tient sur la carte."""

from __future__ import annotations

import asyncio
import threading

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
    release = threading.Event()

    def slow_card_reading(kind: str, model: str = "") -> dict:
        # La sonde ne rend la main qu'une fois la boucle relancée par le test :
        # un appel synchrone sur la boucle se termine donc avant le tick.
        released = release.wait(timeout=2.0)
        assert released, "la boucle n'a jamais tourné pendant la sonde"
        return {"vram_free_gb": 0.6, "vram_total_gb": 8.0, "model_gb": 20.3}

    monkeypatch.setattr(web_app, "_card_reading", slow_card_reading)

    async def scenario() -> tuple[dict, bool]:
        task = asyncio.create_task(web_app._card_reading_off_loop("ollama", "qwen4:35b"))
        await asyncio.sleep(0)
        await asyncio.sleep(0.02)
        ticked_while_probe_pending = not task.done()
        release.set()
        return await task, ticked_while_probe_pending

    try:
        reading, ticked_while_probe_pending = asyncio.run(scenario())
    finally:
        release.set()

    assert reading["model_gb"] == 20.3
    assert ticked_while_probe_pending, (
        "la boucle a attendu la fin de la sonde : _card_reading_off_loop doit passer par asyncio.to_thread"
    )
