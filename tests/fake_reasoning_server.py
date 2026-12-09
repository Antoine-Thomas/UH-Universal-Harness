"""Un faux serveur qui applique la règle DOCUMENTÉE sur ``reasoning_content``.

Règle citée (api-docs.deepseek.com/guides/thinking_mode, lue le 2026-12-08) :

* la requête porte ``tools`` -> le ``reasoning_content`` de **tous** les tours
  précédents doit être renvoyé, sinon ``400`` (même pour un tour sans appel d'outil) ;
* la requête ne porte pas ``tools`` -> le champ est ignoré, il n'a pas à être renvoyé.

Ce que ce serveur est, et ce qu'il n'est pas. Il applique la règle telle que la
documentation la formule. L'API réelle, elle, **ne l'a pas appliquée** le 2026-12-08 :
13 appels mesurés (deepseek-flash, deepseek-v4-pro, deepseek-reasoner ; stream et
bloquant ; historique mixte ; avec et sans ``thinking``) ont tous répondu 200 en
laissant le champ de côté. Un test vert ici prouve donc la conformité au document,
pas le comportement de l'API — et un historique que ce serveur refuse peut très
bien être accepté en production.

Le serveur garde les corps reçus, pour que les tests puissent prouver ce qui a été
envoyé plutôt que ce qui a été pensé.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List

#: Corps de requêtes reçus, dans l'ordre : la preuve de ce que UH a envoyé.
REQUESTS: List[Dict[str, Any]] = []

REASONING = "l'utilisateur veut la date, il faut appeler get_date"

TOOL_CALL = {
    "id": "call_reasoning_1",
    "type": "function",
    "function": {"name": "get_date", "arguments": "{}"},
}

TOOL = {
    "type": "function",
    "function": {
        "name": "get_date",
        "description": "donne la date",
        "parameters": {"type": "object", "properties": {}},
    },
}


def _missing_reasoning(messages: List[Dict[str, Any]]) -> bool:
    """Vrai quand un message assistant ne renvoie pas son raisonnement."""
    for message in messages:
        if message.get("role") != "assistant":
            continue
        if not str(message.get("reasoning_content") or "").strip():
            return True
    return False


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args: Any) -> None:  # noqa: D401 - silence voulu
        """Aucun journal : le bruit du faux serveur cacherait celui de UH."""

    def _send(self, payload: Dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_stream(self, deltas: List[Dict[str, Any]]) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        for delta in deltas:
            event = json.dumps({"choices": [{"index": 0, "delta": delta}]})
            self.wfile.write(f"data: {event}\n\n".encode("utf-8"))
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def do_POST(self) -> None:  # noqa: N802 - nom imposé par http.server
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            self._send({"error": {"message": "corps illisible"}}, status=400)
            return
        REQUESTS.append(body)

        tools = body.get("tools") or []
        messages = body.get("messages") or []
        assistants = [m for m in messages if m.get("role") == "assistant"]

        if tools and _missing_reasoning(messages):
            self._send(
                {
                    "error": {
                        "message": (
                            "The `reasoning_content` in the thinking mode must be passed "
                            "back to the API."
                        )
                    }
                },
                status=400,
            )
            return

        if not assistants:
            if body.get("stream"):
                self._send_stream(
                    [
                        {"reasoning_content": REASONING},
                        {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": TOOL_CALL["id"],
                                    "type": "function",
                                    "function": TOOL_CALL["function"],
                                }
                            ]
                        },
                    ]
                )
                return
            self._send(
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "reasoning_content": REASONING,
                                "tool_calls": [TOOL_CALL],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ],
                    "model": "deepseek-flash",
                }
            )
            return

        if body.get("stream"):
            self._send_stream(
                [{"reasoning_content": "second tour : rien à faire"}, {"content": "ok"}]
            )
            return
        self._send(
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "ok",
                            "reasoning_content": "second tour : rien à faire",
                        },
                        "finish_reason": "stop",
                    }
                ],
                "model": "deepseek-flash",
            }
        )


class FakeReasoningServer:
    """Serveur sur 127.0.0.1, port choisi par le système, clé factice."""

    def __init__(self) -> None:
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self) -> "FakeReasoningServer":
        REQUESTS.clear()
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
