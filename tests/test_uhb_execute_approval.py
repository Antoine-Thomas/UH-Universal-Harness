"""P0-4: `execute_code` asks the operator, and UHB checks the answer.

Two authorities, on purpose:

* the interface carries the operator's decision (this file's ``approver``), because
  the snippet runs as the operator's user and the environment scrub does not protect
  their files;
* UHB enforces it (a nonce it mints, single use, checked server-side), because a
  body claiming ``approved: true`` proves nothing and a client can skip the UI.

These tests exercise the interface half against a real loopback server, and prove the
negative: on a refusal, nothing is sent to ``/tools/execute`` at all.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Iterator, List

import pytest
from conftest import uhb_status

from uh.toolsets import uhb as uhb_mod
from uh.toolsets.uhb import Uhbtoolset

EXECUTE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "code": {"type": "string"},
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
    """Records every call, so a test can assert that nothing was sent."""

    calls: List[tuple[str, Dict[str, Any]]] = []
    headers_seen: List[Dict[str, str]] = []
    approvals_status: int = 200

    def log_message(self, *args: Any) -> None:
        pass

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
        if self.path == "/status":
            # a2 : la politique d'approbation est relue à chaque mint ; un faux
            # /status qui ne la publie pas ferait refuser toute exécution.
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
        _Handler.headers_seen.append({key.lower(): value for key, value in self.headers.items()})
        if self.path == "/tools/approvals":
            if _Handler.approvals_status != 200:
                self._answer(
                    _Handler.approvals_status,
                    {
                        "error": {
                            "message": "no operator secret is configured",
                            "code": "operator_token_not_configured",
                        }
                    },
                )
                return
            self._answer(
                200, {"approval_id": "nonce-from-uhb", "tool": "execute_code", "expires_in": 120}
            )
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
    _Handler.headers_seen = []
    _Handler.approvals_status = 200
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


def executes() -> List[Dict[str, Any]]:
    return [body for path, body in _Handler.calls if path == "/tools/execute"]


def test_without_an_approver_nothing_is_sent(served) -> None:
    """The panel builds a toolset with no stream, so no snippet may run from it."""
    toolset = served()

    result = toolset.call("execute_code", {"code": "print('x')"})

    assert result["type"] == "forbidden"
    assert result["reason"] == "approval_required"
    assert result["status"] == 403
    assert executes() == [], "no request reached /tools/execute"


def test_a_refused_approver_sends_nothing(served) -> None:
    asked: List[tuple[str, Dict[str, Any]]] = []

    def refuse(tool: str, arguments: Dict[str, Any]) -> bool:
        asked.append((tool, arguments))
        return False

    toolset = served(refuse)

    result = toolset.call("execute_code", {"code": "print('x')"})

    assert result["reason"] == "approval_refused"
    assert result["type"] == "forbidden"
    assert asked == [("execute_code", {"code": "print('x')"})], "the question was asked once"
    assert executes() == []


def test_a_broken_approver_is_a_refusal_not_a_run(served) -> None:
    def explode(tool: str, arguments: Dict[str, Any]) -> bool:
        raise RuntimeError("the stream died")

    toolset = served(explode)

    result = toolset.call("execute_code", {"code": "print('x')"})

    assert result["reason"] == "approval_refused"
    assert executes() == []


def test_an_approved_call_carries_uhbs_own_nonce(served) -> None:
    toolset = served(lambda tool, arguments: True)

    result = toolset.call("execute_code", {"code": "print('x')", "timeout": 10})

    assert result["ok"] is True
    sent = executes()
    assert len(sent) == 1
    assert sent[0]["approval_id"] == "nonce-from-uhb", "the nonce is UHB's, not UH's"
    assert sent[0]["code"] == "print('x')"


def test_an_uhb_that_refuses_to_mint_stops_the_run(served) -> None:
    """Fail-closed: no nonce means no call, even with the operator's approval."""
    _Handler.approvals_status = 403
    toolset = served(lambda tool, arguments: True)

    result = toolset.call("execute_code", {"code": "print('x')"})

    assert result["reason"] == "approval_required"
    assert executes() == [], "a missing nonce must not become a call that hopes"


def test_other_uhb_tools_never_ask(served) -> None:
    """Only the tool that runs code asks. A route decision stays free of prompts."""
    toolset = served()

    toolset.call("uhb_route", {"prompt": "hello"})

    assert [path for path, _body in _Handler.calls if path == "/tools/execute"] == []


def test_the_question_is_scoped_to_execute_code(monkeypatch: pytest.MonkeyPatch) -> None:
    """`always allow` must not become `always allow every UHB tool`."""
    seen: List[tuple[str, str]] = []

    class FakeGate:
        def ask(self, server, tool, arguments, *, notify, timeout=120.0):
            seen.append((server, tool))
            return True

    from uh import mcp_http

    monkeypatch.setattr(mcp_http, "GATE", FakeGate())
    approver = uhb_mod.approver_for(lambda _event: None)

    assert approver("execute_code", {"code": "print(1)"}) is True
    assert seen == [(uhb_mod.APPROVAL_SCOPE, "execute_code")]
    assert uhb_mod.APPROVAL_SCOPE != "uhb", "trusting 'uhb' would cover the desktop tools too"


def test_the_approval_request_carries_the_code(served) -> None:
    """Le nonce doit être demandé pour CE code, pas pour « execute_code » en général.

    Sans cela, UHB ne peut rien comparer : deux extraits différents donnent le même
    nonce. Le champ est additif — un UHB qui l'ignore continue de fonctionner, ce qui
    est l'ordre de livraison retenu (UH d'abord, UHB ensuite).
    """
    toolset = served(lambda tool, arguments: True)

    toolset.call("execute_code", {"code": "print('x')"})

    approvals = [body for path, body in _Handler.calls if path == "/tools/approvals"]
    assert approvals, "aucune demande d'approbation n'a été envoyée"
    assert approvals[0].get("params") == {"code": "print('x')"}
    assert approvals[0].get("tool") == "execute_code", "le champ existant ne bouge pas"


def test_the_operator_secret_accompanies_the_two_code_routes(served, monkeypatch) -> None:
    """P0-3A : le secret part sur la demande de nonce ET sur l'exécution.

    Sans lui, UHB répond ``operator_token_missing`` — un client qui ne détient pas le
    secret ne peut donc pas non plus se mint un nonce, ce qui est tout l'intérêt.
    """
    from uh import uhb_spawn

    monkeypatch.setenv(uhb_spawn.OPERATOR_TOKEN_ENV, "operator-secret-in-test")
    toolset = served(lambda tool, arguments: True)

    toolset.call("execute_code", {"code": "print('x')"})

    assert [path for path, _body in _Handler.calls] == ["/tools/approvals", "/tools/execute"]
    assert [headers.get("x-uhb-token") for headers in _Handler.headers_seen] == [
        "operator-secret-in-test",
        "operator-secret-in-test",
    ]


def test_the_secret_does_not_travel_on_other_routes(served, monkeypatch) -> None:
    """Le secret ne circule que là où il protège quelque chose."""
    from uh import uhb_spawn

    monkeypatch.setenv(uhb_spawn.OPERATOR_TOKEN_ENV, "operator-secret-in-test")
    toolset = served()

    toolset.call("uhb_route", {"prompt": "hello"})

    assert _Handler.calls, "aucun appel n'a été émis"
    assert all("x-uhb-token" not in headers for headers in _Handler.headers_seen)


def test_a_refused_mint_says_what_to_fix(served) -> None:
    """Un refus de UHB porte sa cause : le code nomme le fichier à créer, « non » non.

    Mesuré le 03/12 : sans secret opérateur, UH affichait « UHB did not issue one », qui
    n'indique pas quoi faire — alors que la réponse de UHB contenait la commande exacte.
    """
    _Handler.approvals_status = 403
    toolset = served(lambda tool, arguments: True)

    result = toolset.call("execute_code", {"code": "print('x')"})

    assert result["type"] == "forbidden"
    assert "operator_token_not_configured" in result["error"]
    # P0-3A v2 : la cause reste dite, mais par notre phrase — le texte de UHB, qui nomme
    # le chemin du secret et ses variables, ne part plus dans le contexte du modèle.
    assert "secret opérateur" in result["error"]
    assert "no operator secret is configured" not in result["error"]
    assert executes() == [], "aucun extrait ne part quand le nonce est refusé"
