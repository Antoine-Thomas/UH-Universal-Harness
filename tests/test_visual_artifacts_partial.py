"""Artefacts visuels dans le chat et succès partiel (retour d'usage du 24/12).

Deux contrats prouvés ici :
1. UHB peut ne donner qu'une URL d'artefact (image > 1,5 Mo ou au-delà du premier lot
   inline) : UH la récupère en boucle locale et l'inline pour que le fil l'affiche.
2. Un outil qui échoue après avoir produit des images le dit : une notice système
   nomme ce qui a réussi (les images) ET ce qui a échoué, jamais une erreur nue.
"""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List

import pytest
from conftest import uhb_status

from uh import agent
from uh.console import ChatSession
from uh.toolsets.uhb import Uhbtoolset

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
PNG_URL = "data:image/png;base64," + base64.b64encode(PNG).decode()
BIG_PNG = PNG + b"\0" * (3 * 1024 * 1024 - len(PNG))

EXECUTE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {"code": {"type": "string"}},
    "required": ["code"],
}


class _ArtifactHandler(BaseHTTPRequestHandler):
    """Faux UHB : le résultat ne porte qu'une URL, la route sert les octets."""

    requests: List[tuple[str, str]] = []
    execute_payload: Dict[str, Any] = {}
    artifact_url: str = "/runs/run-x/artifacts/chart.png"
    artifact_bytes: bytes = PNG

    def log_message(self, *args: Any) -> None:
        pass

    def do_GET(self) -> None:  # noqa: N802
        type(self).requests.append(("GET", self.path))
        if self.path == "/status":
            self._send_json(uhb_status())
            return
        if self.path == "/tools":
            self._send_json(
                {
                    "tools": [
                        {
                            "name": "execute_code",
                            "description": "run python",
                            "parameters": EXECUTE_SCHEMA,
                            "execution_type": "subprocess",
                        }
                    ]
                }
            )
            return
        if self.path == self.artifact_url:
            body = type(self).artifact_bytes
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self._send_json({"error": {"message": "not found"}}, status=404)

    def do_POST(self) -> None:  # noqa: N802
        type(self).requests.append(("POST", self.path))
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        if self.path == "/tools/approvals":
            self._send_json({"approval_id": "nonce-visual", "tool": "execute_code"})
            return
        if self.path == "/tools/execute":
            self._send_json(self.execute_payload)
            return
        self._send_json({"error": {"message": "not found"}}, status=404)

    def _send_json(self, payload: Dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def uhb_server(monkeypatch: pytest.MonkeyPatch):
    _ArtifactHandler.requests = []
    _ArtifactHandler.artifact_bytes = PNG
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ArtifactHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("UH_UHB_EXECUTE", "1")
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _toolset(url: str) -> Uhbtoolset:
    toolset = Uhbtoolset(url, timeout=5.0, discover=True, approver=lambda _t, _a: True)
    return toolset


def test_tool_result_keeps_url_and_does_not_inline_for_the_model(uhb_server: str) -> None:
    _ArtifactHandler.execute_payload = {
        "ok": False,
        "exit_code": 1,
        "stdout": "",
        "stderr": "ValueError: boom",
        "timed_out": False,
        "run_dir": "/tmp/run-x",
        "run": "run-x",
        "images": [
            {
                "mime": "image/png",
                "bytes": len(PNG),
                "data_url": None,
                "url": "/runs/run-x/artifacts/chart.png",
            }
        ],
        "notes": [],
    }
    toolset = _toolset(uhb_server)

    result = toolset.call("execute_code", {"code": "print(1)"})

    image = result["images"][0]
    assert not image.get("data_url"), "le message outil ne porte plus de base64"
    assert image["url"] == "/runs/run-x/artifacts/chart.png"
    assert ("GET", "/runs/run-x/artifacts/chart.png") not in _ArtifactHandler.requests


class _DisplayConsole:
    def __init__(self, notices: List[str]) -> None:
        self.notices = notices

    def errout(self, message: str) -> None:
        self.notices.append(message)

    def detail(self, message: str) -> None:
        pass

    def stream_write(self, text: str) -> None:  # pragma: no cover - not reached here
        del text


def _display_session(toolset: Any, notices: List[str] | None = None) -> ChatSession:
    events: List[dict] = []
    session = ChatSession.__new__(ChatSession)
    session.history = [
        {"role": "user", "content": "analyse"},
        {
            "role": "tool",
            "name": "execute_code",
            "content": json.dumps(
                {
                    "ok": False,
                    "exit_code": 1,
                    "stderr": "ValueError: boom",
                    "images": [
                        {
                            "mime": "image/png",
                            "bytes": len(PNG),
                            "data_url": None,
                            "url": "/runs/run-x/artifacts/chart.png",
                        }
                    ],
                }
            ),
        },
    ]
    session.events = events.append
    session.notices = notices if notices is not None else []
    session.console = _DisplayConsole(session.notices)
    session.toolsets = {"uhb": toolset}
    return session


def test_an_artifact_url_is_hydrated_for_display_with_a_cap(
    uhb_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import uh.console as console_mod

    toolset = _toolset(uhb_server)
    assert toolset.fetch_artifact("/runs/run-x/artifacts/chart.png") == PNG
    session = _display_session(toolset)

    payloads = session._tool_images(0)

    assert len(payloads) == 1
    assert payloads[0]["data_url"].startswith("data:image/png;base64,")
    assert base64.b64decode(payloads[0]["data_url"].split(",", 1)[1]) == PNG
    stored = json.loads(session.history[1]["content"])
    assert "data_url" not in stored["images"][0]
    assert stored["images"][0]["url"] == "/runs/run-x/artifacts/chart.png"

    monkeypatch.setattr(console_mod, "TOOL_IMAGE_INLINE_MAX_BYTES", 10)
    capped = _display_session(toolset)

    assert capped._tool_images(0) == [], "au-delà du plafond d'affichage, rien n'est inliné"


def test_a_too_large_artifact_is_not_marked_attached_and_is_noticed(
    uhb_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import uh.console as console_mod

    toolset = _toolset(uhb_server)
    monkeypatch.setattr(console_mod, "TOOL_IMAGE_INLINE_MAX_BYTES", 10)
    session = _display_session(toolset)

    assert session._tool_images(0) == []
    image = json.loads(session.history[1]["content"])["images"][0]
    assert "non affichee" in image["attached"], image
    assert "trop volumineuse ou indisponible" in image["attached"]
    assert "image jointe" not in image["attached"]
    assert any("non affichée" in notice for notice in session.notices), session.notices


class _UnavailableToolset:
    def fetch_artifact(self, url: str, *, max_bytes: int = 0) -> None:
        return None


def test_a_three_mebibyte_image_is_not_inlined_by_the_display_cap(
    uhb_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import uh.console as console_mod
    from uh import images as uh_images

    monkeypatch.setattr(_ArtifactHandler, "artifact_bytes", BIG_PNG)
    toolset = _toolset(uhb_server)
    session = _display_session(toolset)

    assert session._tool_images(0) == []
    image = json.loads(session.history[1]["content"])["images"][0]
    assert "non affichee" in image["attached"], image
    assert "trop volumineuse ou indisponible" in image["attached"]
    assert any("non affichée" in notice for notice in session.notices), session.notices
    assert console_mod.TOOL_IMAGE_INLINE_MAX_BYTES == uh_images.MAX_BYTES


def test_an_unavailable_artifact_is_not_marked_attached_and_is_noticed() -> None:
    session = _display_session(_UnavailableToolset())

    assert session._tool_images(0) == []
    image = json.loads(session.history[1]["content"])["images"][0]
    assert "non affichee" in image["attached"], image
    assert "trop volumineuse ou indisponible" in image["attached"]
    assert "image jointe" not in image["attached"]
    assert any("non affichée" in notice for notice in session.notices), session.notices


def test_provider_messages_never_contain_data_url() -> None:
    from uh.providers import request_messages

    messages = [
        {"role": "user", "content": "trace"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "execute_code", "arguments": "{}"},
                }
            ],
        },
        {
            "role": "tool",
            "name": "execute_code",
            "tool_call_id": "c1",
            "content": json.dumps(
                {
                    "ok": True,
                    "exit_code": 0,
                    "images": [
                        {
                            "mime": "image/png",
                            "bytes": len(PNG),
                            "data_url": PNG_URL,
                            "url": "/runs/run-x/artifacts/chart.png",
                        }
                    ],
                }
            ),
        },
    ]
    for wire in ("openai", "ollama", "anthropic", "gemini", "wire-inconnu"):
        cleaned = request_messages(messages, wire=wire, tools=None)
        tool = next(message for message in cleaned if message.get("role") == "tool")
        content = tool.get("content")
        text = content if isinstance(content, str) else json.dumps(content)
        assert "data:image/png;base64," not in text, wire
        assert "/runs/run-x/artifacts/chart.png" in text, "l'url et la note restent visibles"


def test_a_foreign_or_traversing_artifact_url_is_never_fetched(uhb_server: str) -> None:
    _ArtifactHandler.execute_payload = {
        "ok": False,
        "exit_code": 1,
        "images": [
            {"mime": "image/png", "data_url": None, "url": "https://evil.example/x.png"},
            {"mime": "image/png", "data_url": None, "url": "/runs/../secret.png"},
            {
                "mime": "image/png",
                "data_url": None,
                "url": "/runs/run-x/artifacts/../../secret.png",
            },
        ],
    }
    toolset = _toolset(uhb_server)

    result = toolset.call("execute_code", {"code": "print(1)"})

    assert all(not image.get("data_url") for image in result["images"])
    for bad in (
        "https://evil.example/x.png",
        "/runs/../secret.png",
        "/runs/run-x/artifacts/../../secret.png",
    ):
        assert toolset.fetch_artifact(bad) is None
    assert not any("evil.example" in path for _method, path in _ArtifactHandler.requests)
    assert not any("secret" in path for _method, path in _ArtifactHandler.requests)


class _PartialTool:
    name = "uhb"
    tools = [
        {
            "type": "function",
            "function": {"name": "execute_code", "parameters": EXECUTE_SCHEMA},
        }
    ]

    def __init__(self, payload: Dict[str, Any]) -> None:
        self.payload = payload

    def call(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        return self.payload


class _CallThenAnswer:
    model = "stub:1b"

    def __init__(self) -> None:
        self.calls = 0

    def chat(self, messages: List[dict], tools: List[dict]) -> dict:
        self.calls += 1
        if self.calls == 1:
            return {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "c1",
                        "function": {
                            "index": 0,
                            "name": "execute_code",
                            "arguments": {"code": "x"},
                        },
                    }
                ],
            }
        return {"role": "assistant", "content": "terminé"}


def test_a_failed_tool_that_produced_images_emits_a_partial_success_notice() -> None:
    payload = {
        "ok": False,
        "exit_code": 1,
        "stdout": "27 frames écrites",
        "stderr": "ValueError: boom",
        "timed_out": False,
        "images": [{"mime": "image/png", "bytes": len(PNG), "data_url": PNG_URL}],
    }
    notices: List[str] = []

    history = agent.run_turn(
        [{"role": "user", "content": "analyse la vidéo"}],
        _CallThenAnswer(),
        {"uhb": _PartialTool(payload)},
        on_notice=notices.append,
    )

    partial = [notice for notice in notices if "image" in notice and "échoué" in notice]
    assert partial, notices
    assert "1 image" in partial[0] and "ValueError" in partial[0]
    assert any(message.get("role") == "tool" for message in history)


def test_a_successful_tool_with_an_image_emits_no_partial_notice() -> None:
    payload = {
        "ok": True,
        "exit_code": 0,
        "stdout": "fini",
        "stderr": "",
        "timed_out": False,
        "images": [{"mime": "image/png", "bytes": len(PNG), "data_url": PNG_URL}],
    }
    notices: List[str] = []

    agent.run_turn(
        [{"role": "user", "content": "trace"}],
        _CallThenAnswer(),
        {"uhb": _PartialTool(payload)},
        on_notice=notices.append,
    )

    assert not any("image" in notice and "échoué" in notice for notice in notices), notices


def test_a_failed_tool_message_still_attaches_its_images_in_the_chat() -> None:
    """Le fil affiche l'image même quand le script a échoué après l'avoir écrite."""
    session = ChatSession.__new__(ChatSession)
    session.history = [
        {"role": "user", "content": "analyse"},
        {
            "role": "tool",
            "name": "execute_code",
            "content": json.dumps(
                {
                    "ok": False,
                    "exit_code": 1,
                    "stderr": "ValueError: boom",
                    "images": [{"mime": "image/png", "bytes": len(PNG), "data_url": PNG_URL}],
                }
            ),
        },
    ]
    session.events = None

    payloads = session._tool_images(0)

    assert len(payloads) == 1
    assert payloads[0]["data_url"].startswith("data:image/png;base64,")


def test_a_successful_tool_with_stderr_and_image_emits_no_partial_notice() -> None:
    payload = {
        "ok": True,
        "exit_code": 0,
        "stdout": "fini",
        "stderr": "Avertissement: police absente",
        "timed_out": False,
        "images": [{"mime": "image/png", "bytes": len(PNG), "data_url": PNG_URL}],
    }
    notices: List[str] = []

    agent.run_turn(
        [{"role": "user", "content": "trace"}],
        _CallThenAnswer(),
        {"uhb": _PartialTool(payload)},
        on_notice=notices.append,
    )

    assert not any("échoué" in notice for notice in notices), notices
