"""G54 — UH déclare la cible, et EXIGE la preuve que UHB l'a liée.

La moitié UH du binding, et la seule qui compte côté interface : un serveur antérieur au
lot ignore `target_path` en silence. Sans vérification de l'écho, UH croirait la cible
liée, l'approbation serait accordée sur un fichier dont personne ne compare l'état, et le
contrôle serait absent sans que rien ne le dise. Ces tests prouvent les deux sens :

* la cible déclarée part AU MINT (c'est là que l'état est capturé) et à l'exécution ;
* un mint qui ne renvoie pas d'écho exploitable ne produit aucun nonce, donc aucun
  `POST /tools/execute` ;
* sans cible déclarée, rien ne change : pas d'écho à exiger, pas de contrôle en plus.
"""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Iterator, List

import pytest
from conftest import uhb_status

from uh.toolsets import uhb as uhb_mod
from uh.toolsets.uhb import Uhbtoolset

#: F2 : UH n'accepte que des chemins absolus, exactement comme UHB.
TARGET = os.path.abspath("g54-target.txt")

EXECUTE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "code": {"type": "string"},
        "target_path": {"type": "string"},
        "timeout": {"type": "integer", "minimum": 1, "maximum": 300, "default": 30},
    },
    "required": ["code"],
}

RESULT: Dict[str, Any] = {
    "ok": True,
    "exit_code": 0,
    "stdout": "ran\n",
    "stderr": "",
    "timed_out": False,
    "duration_s": 0.1,
    "timeout_s": 10.0,
    "mode": "dev",
    "run_dir": "/tmp/run",
    "command": ["python"],
    "images": [],
    "notes": [],
}


class _Handler(BaseHTTPRequestHandler):
    """Un faux UHB qui peut se faire passer pour un serveur antérieur à G54."""

    calls: List[tuple[str, Dict[str, Any]]] = []
    echo: bool = True
    echo_payload: Dict[str, Any] | None = None

    def log_message(self, *args: Any) -> None:
        pass

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
        if self.path == "/status":
            self._answer(200, uhb_status())
            return
        self._answer(
            200,
            {
                "tools": [
                    {
                        "name": "execute_code",
                        "description": "run python",
                        "parameters": EXECUTE_SCHEMA,
                        "execution_type": "subprocess",
                    },
                ]
            },
        )

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            body = {}
        _Handler.calls.append((self.path, body))
        if self.path == "/tools/approvals":
            answer: Dict[str, Any] = {
                "approval_id": "nonce-from-uhb",
                "tool": "execute_code",
                "digest": "0" * 12,
                "expires_in": 120,
            }
            if _Handler.echo_payload is not None:
                answer["target"] = _Handler.echo_payload
            elif _Handler.echo and body.get("target_path"):
                answer["target"] = {
                    "path": body["target_path"],
                    "state": "sha256:" + "a" * 64,
                }
            elif _Handler.echo:
                answer["target"] = None
            self._answer(200, answer)
            return
        self._answer(200, RESULT)

    def _answer(self, status: int, payload: Dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except (ConnectionError, OSError):
            pass


@pytest.fixture()
def served(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    _Handler.calls = []
    _Handler.echo = True
    _Handler.echo_payload = None
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setenv("UH_UHB_EXECUTE", "1")

    def build(approver=None) -> Uhbtoolset:
        return Uhbtoolset(url, timeout=5.0, discover=True, approver=approver)

    try:
        yield build
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def minted() -> List[Dict[str, Any]]:
    return [body for path, body in _Handler.calls if path == "/tools/approvals"]


def executes() -> List[Dict[str, Any]]:
    return [body for path, body in _Handler.calls if path == "/tools/execute"]


def test_the_mint_declares_the_target(served) -> None:
    """C'est au mint que l'état est capturé : la cible doit partir là, pas seulement après."""
    toolset = served(lambda tool, args: True)

    toolset.call("execute_code", {"code": "print(1)", "target_path": TARGET})

    assert minted()[0]["target_path"] == TARGET
    assert minted()[0]["params"] == {"code": "print(1)"}
    assert executes()[0]["target_path"] == TARGET


def test_a_server_that_does_not_echo_the_target_is_refused(served) -> None:
    """Un UHB antérieur ignore `target_path` : le nonce existe, le binding non."""
    _Handler.echo = False
    toolset = served(lambda tool, args: True)

    result = toolset.call("execute_code", {"code": "print(1)", "target_path": TARGET})

    assert result["type"] == "forbidden"
    assert result["status"] == 403
    assert uhb_mod.TARGET_ECHO_MISSING in result["error"]
    assert executes() == [], "aucun extrait ne part quand le binding n'est pas prouvé"


def test_a_malformed_echo_is_refused(served) -> None:
    _Handler.echo_payload = {"path": "", "state": "nope"}
    toolset = served(lambda tool, args: True)

    result = toolset.call("execute_code", {"code": "print(1)", "target_path": TARGET})

    assert result["status"] == 403
    assert executes() == []


def test_an_absent_target_is_a_valid_state_in_the_echo(served) -> None:
    """`absent` est un état : le serveur l'a capturé, la cible n'existait pas encore."""
    _Handler.echo_payload = {"path": "c:/work/new.txt", "state": "absent"}
    toolset = served(lambda tool, args: True)

    result = toolset.call("execute_code", {"code": "print(1)", "target_path": TARGET})

    assert result.get("ok") is True
    assert executes(), "l'exécution a bien eu lieu"


def test_without_a_target_nothing_is_required(served) -> None:
    """Pas de cible déclarée : pas d'écho à exiger, pas de contrôle en plus."""
    _Handler.echo = False
    toolset = served(lambda tool, args: True)

    result = toolset.call("execute_code", {"code": "print(1)"})

    assert result.get("ok") is True
    assert "target_path" not in minted()[0]
    assert "target_path" not in executes()[0]


def test_the_operator_is_shown_the_declared_file(served) -> None:
    """L'opérateur approuve un fichier, pas une intention : il doit le voir avant de cliquer."""
    asked: List[tuple[str, Dict[str, Any]]] = []

    def approve(tool: str, arguments: Dict[str, Any]) -> bool:
        asked.append((tool, arguments))
        return True

    toolset = served(approve)

    toolset.call("execute_code", {"code": "print(1)", "target_path": TARGET})

    assert asked == [("execute_code", {"code": "print(1)", "target_path": TARGET})]


def test_a_refused_approval_sends_nothing_even_with_a_target(served) -> None:
    toolset = served(lambda tool, args: False)

    result = toolset.call("execute_code", {"code": "print(1)", "target_path": TARGET})

    assert result["reason"] == "approval_refused"
    assert executes() == []


def test_a_relative_target_never_reaches_the_mint(served) -> None:
    """F2 : refus avant toute demande de nonce — aucun POST /tools/approvals."""
    toolset = served(lambda tool, args: True)

    result = toolset.call("execute_code", {"code": "print(1)", "target_path": "out.txt"})

    assert result["status"] == 403
    assert uhb_mod.TARGET_NOT_ABSOLUTE in result["error"]
    assert minted() == [], "aucun mint ne doit être demandé"
    assert executes() == []


def test_the_echo_helper_rejects_what_it_cannot_read() -> None:
    assert uhb_mod._target_echo_ok({"path": "c:/w/a.txt", "state": "absent"}) is True
    assert uhb_mod._target_echo_ok({"path": "c:/w/a.txt", "state": "sha256:" + "0" * 64}) is True
    assert uhb_mod._target_echo_ok(None) is False
    assert uhb_mod._target_echo_ok({}) is False
    assert uhb_mod._target_echo_ok({"path": "", "state": "absent"}) is False
    assert uhb_mod._target_echo_ok({"path": "c:/w/a.txt", "state": "sha256:zz"}) is False
    assert uhb_mod._target_echo_ok({"path": "c:/w/a.txt", "state": "présent"}) is False
