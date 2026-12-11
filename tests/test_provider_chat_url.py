"""`base_url` + chemin du chat : un seul `/v1`, jamais deux.

Mesuré le 11/12 : un llama-server configuré avec
``--base-url http://127.0.0.1:8000/v1`` répondait ``404 File Not Found``, parce
que le provider ajoutait ``/v1/chat/completions`` à une base qui portait déjà
``/v1``. La preuve ci-dessous est un vrai serveur HTTP qui enregistre le chemin
reçu : c'est le chemin appelé qui compte, pas la constante.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, List

import pytest

from uh.providers import ProviderError
from uh.providers.omnirouter import chat_url
from uh.providers.openai_compat import OpenAICompatProvider
from uh.providers_admin import PRESETS


def test_a_base_that_already_carries_v1_gets_one_prefix() -> None:
    assert chat_url("http://127.0.0.1:8000/v1") == "http://127.0.0.1:8000/v1/chat/completions"


def test_a_bare_root_gets_the_openai_prefix() -> None:
    assert chat_url("http://127.0.0.1:8000") == "http://127.0.0.1:8000/v1/chat/completions"


def test_no_preset_ever_produces_two_version_segments() -> None:
    for spec in PRESETS:
        url = chat_url(str(spec["base_url"]))
        assert "/v1/v1/" not in url, (spec["name"], url)
        assert url.endswith("/chat/completions"), (spec["name"], url)


def test_a_trailing_slash_and_an_openai_proxy_path_are_handled() -> None:
    assert (
        chat_url("https://api.groq.com/openai/v1")
        == "https://api.groq.com/openai/v1/chat/completions"
    )
    assert (
        chat_url("https://generativelanguage.googleapis.com/v1beta/openai/")
        == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    )


def test_deepseek_path_without_v1_is_left_alone() -> None:
    assert chat_url("https://api.deepseek.com", "/chat/completions") == (
        "https://api.deepseek.com/chat/completions"
    )


# --------------------------------------------------------------------------- #
# la preuve par le fil : le chemin que le serveur reçoit réellement
# --------------------------------------------------------------------------- #
class Recording:
    def __init__(self) -> None:
        self.paths: List[str] = []
        #: Quand il est vrai, le serveur répond un flux SSE qui porte une erreur :
        #: c'est la forme exacte du « Context size has been exceeded » observé.
        self.error = False
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:  # silence
                pass

            def do_POST(self) -> None:
                outer.paths.append(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                if outer.error:
                    body = b'data: {"error": {"message": "Context size has been exceeded."}}\n\n'
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                body = json.dumps(
                    {
                        "model": "qwen4",
                        "choices": [
                            {
                                "message": {"role": "assistant", "content": "ok"},
                                "finish_reason": "stop",
                            }
                        ],
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(
            target=lambda: self.httpd.serve_forever(poll_interval=0.01), daemon=True
        ).start()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture()
def recorded():
    server = Recording()
    try:
        yield server
    finally:
        server.close()


def test_a_v1_base_url_calls_one_v1_only(recorded: Recording) -> None:
    provider = OpenAICompatProvider(model="qwen4", base_url=f"{recorded.base}/v1")

    provider.chat([{"role": "user", "content": "salut"}], [])

    assert recorded.paths == ["/v1/chat/completions"]


def test_a_bare_llama_cpp_root_still_finds_the_openai_path(recorded: Recording) -> None:
    provider = OpenAICompatProvider(model="qwen4", base_url=recorded.base)

    provider.chat([{"role": "user", "content": "salut"}], [])

    assert recorded.paths == ["/v1/chat/completions"]


def test_a_streamed_error_names_the_provider_that_sent_it(recorded: Recording) -> None:
    """« OmniRouter error » pour un llama.cpp local : le lecteur cherche au mauvais endroit."""
    recorded.error = True
    provider = OpenAICompatProvider(model="qwen4", base_url=f"{recorded.base}/v1", label="qwen4")

    with pytest.raises(ProviderError) as caught:
        provider.chat([{"role": "user", "content": "salut"}], [], on_token=lambda token: None)

    assert str(caught.value).startswith("qwen4 error:"), caught.value
    assert "OmniRouter" not in str(caught.value)
