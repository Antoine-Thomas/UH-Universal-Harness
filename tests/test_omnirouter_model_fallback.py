"""OmniRouter : repli sur un autre modèle du même fournisseur quand un 404 tombe.

Mesuré le 2026-12-25 : la passerelle OmniRoute a routé ``auto/best-free`` vers
``openai/gpt-6.1-sol`` et répondu 404 « not found (reset after 2m) » sur une
requête avec image, alors que ``/v1/models`` listait des modèles vivants
(``gemini/gemini-3-flash-preview`` : image + tools, testé OK). La liste
``omnirouter_fallback_models`` (ou ``UH_OMNIROUTER_FALLBACK_MODELS``) est
essayée dans l'ordre sur un 404 avant tout token ; jamais sur un 401, jamais
après un token émis, et jamais pour un autre fournisseur que la passerelle.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from uh.providers import ProviderError
from uh.providers.omnirouter import OmniRouterProvider

FALLBACK = "gemini/gemini-3-flash-preview,gemini/gemini-2.5-flash"


@pytest.fixture()
def gateway(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("UH_HOME", str(tmp_path / "uh-home"))
    calls: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            return

        def _send(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802 - nom imposé par http.server
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            model = str(body.get("model") or "")
            calls.append(model)
            if model == "auto/best-free":
                self._send(
                    404,
                    {
                        "error": {
                            "message": "[openai/gpt-6.1-sol] [404]: not found (reset after 2m)",
                            "retry_after": 120,
                        }
                    },
                )
                return
            if model == "quota-model":
                self._send(
                    429,
                    {
                        "error": {
                            "message": "All credentials for model quota-model are cooling down",
                            "type": "rate_limit_error",
                        }
                    },
                )
                return
            if model == "forbidden-model":
                self._send(401, {"error": {"message": "invalid api key"}})
                return
            if model == "cut-model":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                chunk = {"choices": [{"index": 0, "delta": {"content": "partiel"}}]}
                data = f"data: {json.dumps(chunk)}\n\n".encode("utf-8")
                self.wfile.write(f"{len(data):x}\r\n".encode("ascii") + data + b"\r\n")
                self.wfile.flush()
                # Coupure brutale : le corps chunked n'est pas terminé (pas de 0\r\n\r\n).
                self.close_connection = True
                return
            if body.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for delta in (
                    {"content": "ok:" + model},
                    {},
                ):
                    chunk = {"choices": [{"index": 0, "delta": delta}]}
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode("utf-8"))
                    self.wfile.flush()
                done = {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
                self.wfile.write(f"data: {json.dumps(done)}\n\n".encode("utf-8"))
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
                return
            self._send(
                200,
                {
                    "model": model,
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": "ok:" + model},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                },
            )

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", calls
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_a_404_on_the_configured_model_retries_the_next_model(
    monkeypatch: pytest.MonkeyPatch, gateway: tuple[str, list[str]]
) -> None:
    url, calls = gateway
    monkeypatch.setenv("UH_OMNIROUTER_FALLBACK_MODELS", FALLBACK)
    provider = OmniRouterProvider(
        model="auto/best-free", base_url=url, api_key="test-key", timeout=10.0
    )

    result = provider.chat([{"role": "user", "content": "bonjour"}], [])

    assert result["content"] == "ok:gemini/gemini-3-flash-preview"
    assert calls == ["auto/best-free", "gemini/gemini-3-flash-preview"]
    assert provider.last_model_switch == ("auto/best-free", "gemini/gemini-3-flash-preview")


def test_streaming_retries_before_any_token_is_emitted(
    monkeypatch: pytest.MonkeyPatch, gateway: tuple[str, list[str]]
) -> None:
    url, calls = gateway
    monkeypatch.setenv("UH_OMNIROUTER_FALLBACK_MODELS", FALLBACK)
    provider = OmniRouterProvider(
        model="auto/best-free", base_url=url, api_key="test-key", timeout=10.0
    )
    tokens: list[str] = []

    result = provider.chat([{"role": "user", "content": "bonjour"}], [], on_token=tokens.append)

    assert result["content"] == "ok:gemini/gemini-3-flash-preview"
    assert "".join(tokens) == "ok:gemini/gemini-3-flash-preview"
    assert calls == ["auto/best-free", "gemini/gemini-3-flash-preview"]
    assert provider.last_model_switch is not None


def test_a_429_quota_on_the_configured_model_retries_the_next_model(
    monkeypatch: pytest.MonkeyPatch, gateway: tuple[str, list[str]]
) -> None:
    url, calls = gateway
    monkeypatch.setenv("UH_OMNIROUTER_FALLBACK_MODELS", FALLBACK)
    provider = OmniRouterProvider(
        model="quota-model", base_url=url, api_key="test-key", timeout=10.0
    )
    provider.retry_attempts = 1

    result = provider.chat([{"role": "user", "content": "bonjour"}], [])

    assert result["content"] == "ok:gemini/gemini-3-flash-preview"
    assert calls == ["quota-model", "gemini/gemini-3-flash-preview"]
    assert provider.last_model_switch == ("quota-model", "gemini/gemini-3-flash-preview")


def test_without_a_fallback_list_the_404_is_raised_unchanged(
    monkeypatch: pytest.MonkeyPatch, gateway: tuple[str, list[str]]
) -> None:
    url, calls = gateway
    monkeypatch.delenv("UH_OMNIROUTER_FALLBACK_MODELS", raising=False)
    provider = OmniRouterProvider(
        model="auto/best-free", base_url=url, api_key="test-key", timeout=10.0
    )

    with pytest.raises(ProviderError) as failure:
        provider.chat([{"role": "user", "content": "bonjour"}], [])

    assert failure.value.status == 404
    assert calls == ["auto/best-free"]
    assert provider.last_model_switch is None


def test_a_401_never_triggers_the_model_fallback(
    monkeypatch: pytest.MonkeyPatch, gateway: tuple[str, list[str]]
) -> None:
    url, calls = gateway
    monkeypatch.setenv("UH_OMNIROUTER_FALLBACK_MODELS", FALLBACK)
    provider = OmniRouterProvider(
        model="forbidden-model", base_url=url, api_key="bad-key", timeout=10.0
    )

    with pytest.raises(ProviderError) as failure:
        provider.chat([{"role": "user", "content": "bonjour"}], [])

    assert failure.value.auth_error is True
    assert calls == ["forbidden-model"], "une clé refusée ne se contourne pas par un autre modèle"


def test_the_fallback_list_belongs_to_the_omnirouter_gateway_only(
    monkeypatch: pytest.MonkeyPatch, gateway: tuple[str, list[str]]
) -> None:
    url, _calls = gateway
    monkeypatch.setenv("UH_OMNIROUTER_FALLBACK_MODELS", FALLBACK)

    class Other(OmniRouterProvider):
        name = "deepseek"

    assert (
        Other(model="deepseek-flash", base_url=url, api_key="k").configured_fallback_models() == []
    )


def test_the_chain_announces_a_provider_internal_model_switch() -> None:
    from uh.console import _ChainProvider

    class Switching:
        model = "auto/best-free"
        last_model_switch = None

        def chat(self, messages: list, tools: list, *, on_token=None) -> dict:
            self.last_model_switch = ("auto/best-free", "gemini/gemini-3-flash-preview")
            return {"role": "assistant", "content": "ok", "tool_calls": []}

    notices: list[str] = []
    chain = _ChainProvider([("omnirouter", Switching())])
    chain.on_notice = notices.append

    result = chain.chat([{"role": "user", "content": "bonjour"}], [])

    assert result["content"] == "ok"
    assert any("gemini/gemini-3-flash-preview" in notice for notice in notices)


def test_no_model_fallback_after_a_token_was_emitted(
    monkeypatch: pytest.MonkeyPatch, gateway: tuple[str, list[str]]
) -> None:
    url, calls = gateway
    monkeypatch.setenv("UH_OMNIROUTER_FALLBACK_MODELS", FALLBACK)
    provider = OmniRouterProvider(model="cut-model", base_url=url, api_key="test-key", timeout=10.0)
    tokens: list[str] = []

    with pytest.raises(ProviderError):
        provider.chat([{"role": "user", "content": "bonjour"}], [], on_token=tokens.append)

    assert tokens == ["partiel"], "le premier token a bien atteint l'opérateur"
    assert calls == ["cut-model"], "après un token émis, aucun autre modèle n'est essayé"
    assert provider.last_model_switch is None


def test_the_fallback_list_is_read_from_the_config_key(
    monkeypatch: pytest.MonkeyPatch, gateway: tuple[str, list[str]]
) -> None:
    from uh import config as uh_config

    url, calls = gateway
    monkeypatch.delenv("UH_OMNIROUTER_FALLBACK_MODELS", raising=False)
    uh_config.write_flat_key_preserving_tables("omnirouter_fallback_models", FALLBACK)
    provider = OmniRouterProvider(
        model="auto/best-free", base_url=url, api_key="test-key", timeout=10.0
    )

    result = provider.chat([{"role": "user", "content": "bonjour"}], [])

    assert result["content"] == "ok:gemini/gemini-3-flash-preview"
    assert calls == ["auto/best-free", "gemini/gemini-3-flash-preview"]
    assert provider.last_model_switch == ("auto/best-free", "gemini/gemini-3-flash-preview")


def test_last_real_model_is_the_fallback_model_that_answered(
    monkeypatch: pytest.MonkeyPatch, gateway: tuple[str, list[str]]
) -> None:
    from uh.console import _ChainProvider

    url, _calls = gateway
    monkeypatch.setenv("UH_OMNIROUTER_FALLBACK_MODELS", FALLBACK)
    provider = OmniRouterProvider(
        model="auto/best-free", base_url=url, api_key="test-key", timeout=10.0
    )

    # Flux sans champ ``model`` : la passerelle ne dit pas qui a répondu.
    result = provider.chat([{"role": "user", "content": "bonjour"}], [], on_token=lambda _d: None)

    assert result["content"] == "ok:gemini/gemini-3-flash-preview"
    assert provider.model == "auto/best-free", "l'alias configuré ne bouge pas"
    assert provider.last_real_model == "gemini/gemini-3-flash-preview"

    chain = _ChainProvider([("omnirouter", provider)])
    chain.chat([{"role": "user", "content": "bonjour"}], [])
    assert chain.last_real_model == "gemini/gemini-3-flash-preview"
