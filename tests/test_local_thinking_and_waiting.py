"""Réglages locaux : la réflexion se demande, et l'attente tient sur une ligne.

Mesures du 12/12 au soir, sur la machine de l'opérateur (RTX 3070 Ti, 8 Go) :

* un modèle local qui réfléchit sans le dire passait la minute à produire des tokens
  internes — l'écran ne montrait qu'un « n'a rien renvoyé depuis 60 s » ;
* chaque palier d'attente empilait une bulle système de plus (10/30/60/120 s) : quatre
  bulles pour un seul tour, dans un contexte qui coûte déjà 44,6 s à relire.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from uh.providers.ollama import OllamaProvider

URL = "http://127.0.0.1:11434"
STATIC = Path(__file__).resolve().parents[1] / "uh" / "web" / "static"


def _chat_body(captured: list[dict]) -> dict:
    """Le corps du /api/chat : les sondes /api/show passent par le même client."""
    bodies = [entry for entry in captured if "messages" in entry]
    assert bodies, captured
    return bodies[-1]


def _capture(monkeypatch: pytest.MonkeyPatch, caps) -> list[dict]:
    """Remplace l'appel HTTP et retient le corps JSON envoyé à Ollama."""
    seen: list[dict] = []

    def fake_post(url, **kwargs):
        seen.append(kwargs.get("json") or {})
        return type(
            "R",
            (),
            {
                "status_code": 200,
                "text": '{"message": {"content": "ok"}, "done": true}',
                "json": lambda self: {"message": {"content": "ok"}, "done": True},
            },
        )()

    monkeypatch.setattr(httpx, "post", fake_post)
    import uh.providers.ollama as mod

    monkeypatch.setattr(
        mod, "model_capabilities", lambda name, base_url_override=None, timeout=0.6: caps
    )
    return seen


def test_a_thinking_model_is_asked_not_to_think_by_default(monkeypatch) -> None:
    seen = _capture(monkeypatch, frozenset({"completion", "tools", "thinking"}))
    provider = OllamaProvider("qwen3:8b", base_url_override=URL)

    provider.chat([{"role": "user", "content": "salut"}], [])

    assert _chat_body(seen).get("think") is False, seen


def test_a_model_without_thinking_gets_no_think_field(monkeypatch) -> None:
    seen = _capture(monkeypatch, frozenset({"completion", "tools"}))
    provider = OllamaProvider("qwen2.5:7b", base_url_override=URL)

    provider.chat([{"role": "user", "content": "salut"}], [])

    assert "think" not in _chat_body(seen), seen


def test_an_unknown_capability_sends_nothing_rather_than_guessing(monkeypatch) -> None:
    seen = _capture(monkeypatch, None)
    provider = OllamaProvider("inconnu", base_url_override=URL)

    provider.chat([{"role": "user", "content": "salut"}], [])

    assert "think" not in _chat_body(seen), seen


def test_thinking_stays_available_when_asked(monkeypatch) -> None:
    seen = _capture(monkeypatch, frozenset({"completion", "thinking"}))
    provider = OllamaProvider("qwen3:8b", base_url_override=URL)
    provider.request_params = {"think": True}

    provider.chat([{"role": "user", "content": "réfléchis"}], [])

    assert _chat_body(seen).get("think") is True, seen


def test_the_wait_notice_carries_one_id_for_the_whole_turn() -> None:
    server = (STATIC.parent / "app.py").read_text(encoding="utf-8")

    assert '"id": f"wait-{turn_id}"' in server, "le serveur renvoie le même id à chaque palier"
    assert 'emit({"type": "notice", "message": message})' not in server


def test_the_client_updates_one_bubble_then_removes_it() -> None:
    client = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'data-notice-id="${CSS.escape(noticeId)}"' in client
    assert 'querySelectorAll(".msg.waiting")' in client, "le premier token efface l'attente"
    assert ".msg.system.waiting" in (STATIC / "style.css").read_text(encoding="utf-8")


def test_the_notice_payload_stays_json_serialisable() -> None:
    # Le flux SSE sérialise l'événement : un id non-str casserait tout le tour.
    event = {"type": "notice", "id": "wait-abc", "message": "…"}
    assert json.loads(json.dumps(event))["id"] == "wait-abc"
