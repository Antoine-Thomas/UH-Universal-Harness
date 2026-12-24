"""P0-5 : la carte d'approbation survit à un rechargement, et vit dans sa session.

Le tour est réel (vrai `uh web`, vrai Chromium) ; seul le fournisseur est un serveur
local scripté qui demande un appel d'outil une fois, puis répond. Le serveur MCP est le
faux habituel (`fake_mcp_http.FakeMCP`), enregistré dans le `UH_HOME` jetable : l'appel
demande une approbation, la page montre la carte, un rechargement la reconstruit depuis
`GET /api/mcp/approvals?session=`, la réponse débloque le tour et l'appel atteint le
serveur une seule fois.
"""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fake_mcp_http import FakeMCP
from playwright.sync_api import expect

from .conftest import MODEL_ID, open_app, seed_provider_into

pytestmark = pytest.mark.e2e


class ScriptedOpenAI:
    """Un fournisseur OpenAI compatible : un `tool_call` puis une réponse finale."""

    def __init__(self) -> None:
        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: object) -> None:  # noqa: D401 - silence
                return

            def _json(self, payload: dict, status: int = 200) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802
                if self.path.rstrip("/").endswith("/v1/models"):
                    self._json({"object": "list", "data": [{"id": MODEL_ID, "object": "model"}]})
                    return
                self._json({"error": {"message": "route inconnue"}}, status=404)

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    payload = json.loads(raw or b"{}")
                except ValueError:
                    payload = {}
                if not str(self.path).rstrip("/").endswith("/v1/chat/completions"):
                    self._json({"error": {"message": "route inconnue"}}, status=404)
                    return
                messages = payload.get("messages") or []
                answered = any(m.get("role") == "tool" for m in messages)
                if payload.get("stream"):
                    self._stream(answered)
                    return
                if answered:
                    self._json(
                        {
                            "id": "chatcmpl-scripted",
                            "object": "chat.completion",
                            "model": MODEL_ID,
                            "choices": [
                                {"index": 0, "message": {"role": "assistant", "content": "fini"}}
                            ],
                        }
                    )
                else:
                    self._json(
                        {
                            "id": "chatcmpl-scripted",
                            "object": "chat.completion",
                            "model": MODEL_ID,
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {
                                        "role": "assistant",
                                        "content": "",
                                        "tool_calls": [
                                            {
                                                "id": "call_1",
                                                "type": "function",
                                                "function": {
                                                    "name": "mcp__positron__read",
                                                    "arguments": json.dumps({"path": "notes.txt"}),
                                                },
                                            }
                                        ],
                                    },
                                }
                            ],
                        }
                    )

            def _stream(self, answered: bool) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                if answered:
                    chunks = [
                        {
                            "choices": [
                                {"index": 0, "delta": {"content": "fini"}, "finish_reason": None}
                            ]
                        },
                        {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                    ]
                else:
                    chunks = [
                        {
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {
                                        "role": "assistant",
                                        "tool_calls": [
                                            {
                                                "index": 0,
                                                "id": "call_1",
                                                "type": "function",
                                                "function": {
                                                    "name": "mcp__positron__read",
                                                    "arguments": '{"path":',
                                                },
                                            }
                                        ],
                                    },
                                    "finish_reason": None,
                                }
                            ]
                        },
                        {
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {
                                        "tool_calls": [
                                            {"index": 0, "function": {"arguments": '"notes.txt"}'}}
                                        ]
                                    },
                                    "finish_reason": None,
                                }
                            ]
                        },
                        {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                    ]
                for chunk in chunks:
                    self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode("utf-8"))
                self.wfile.write(b"data: [DONE]\n\n")

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


def _seed(home: Path, provider_url: str, mcp_url: str) -> None:
    seed_provider_into(home, provider_url)
    from uh import mcp_cloud

    previous = os.environ.get("UH_HOME")
    os.environ["UH_HOME"] = str(home)
    try:
        mcp_cloud.connect_http("positron", mcp_url)
    finally:
        if previous is None:
            os.environ.pop("UH_HOME", None)
        else:
            os.environ["UH_HOME"] = previous


def test_the_approval_card_survives_a_reload_and_runs_once(browser, make_server) -> None:
    provider = ScriptedOpenAI()
    try:
        with FakeMCP() as fake:
            server = make_server(
                "home-approval",
                seed=lambda home: _seed(home, provider.base_url, fake.url),
                extra_env={"OLLAMA_URL": "http://127.0.0.1:9"},
            )
            _context, page = open_app(browser, server)

            page.wait_for_function(
                """() => Array.from(document.querySelectorAll('#model-select option'))
                         .some(o => o.value.startsWith('fake/'))""",
                timeout=20000,
            )
            page.fill("#input", "lis le fichier")
            page.press("#input", "Enter")

            expect(page.locator(".approval-card").first).to_be_visible(timeout=30000)
            assert fake.calls == [], "rien n'a été exécuté avant la réponse"

            # Rechargement pendant l'attente : la carte revient, une seule fois.
            page.reload(wait_until="domcontentloaded")
            page.wait_for_selector("#input", timeout=30000)
            expect(page.locator(".approval-card").first).to_be_visible(timeout=30000)
            assert page.locator(".approval-card").count() == 1

            page.locator(".approval-card button", has_text="Autoriser").first.click()
            for _ in range(100):
                if fake.calls:
                    break
                page.wait_for_timeout(100)
            assert fake.calls == ["read"], "l'accord donné après rechargement exécute l'appel"

            # La suite du tour est écrite en fin de tour (persistée) : on attend le transcript
            # côté serveur, puis on recharge pour prouver qu'il s'affiche.
            session_id = page.evaluate(
                """async () => {
                    const r = await fetch('/api/sessions');
                    const j = await r.json();
                    const rows = Array.isArray(j) ? j : j.sessions || [];
                    return rows.length ? (rows[0].id || rows[0].session_id || '') : '';
                }"""
            )
            assert session_id, "la session doit être ouverte"
            stored = ""
            for _ in range(100):
                stored = page.evaluate(
                    """async (sid) => {
                        const r = await fetch(`/api/sessions/${sid}/messages?limit=50`);
                        const j = await r.json();
                        return JSON.stringify((j.messages || []).map(m => m.content || ""));
                    }""",
                    session_id,
                )
                if "ok:read" in stored:
                    break
                page.wait_for_timeout(200)
            assert "ok:read" in stored, f"transcript serveur : {stored[:600]}"
            page.reload(wait_until="domcontentloaded")
            page.wait_for_selector("#input", timeout=30000)
            # Le résultat vit dans la carte d'outil, repliée : `textContent` le voit,
            # `innerText` non.
            page.wait_for_function(
                "() => (document.querySelector('#messages')?.textContent || '').includes('ok:read')",
                timeout=20000,
            )
            assert "ok:read" in page.evaluate(
                "() => document.querySelector('#messages').textContent"
            )
    finally:
        provider.stop()
