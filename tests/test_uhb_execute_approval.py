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
    assert result["outcome"] == "denied"
    assert result["turn_closed"] is True
    assert asked == [("execute_code", {"code": "print('x')"})], "the question was asked once"
    assert executes() == []


def test_a_broken_approver_is_a_refusal_not_a_run(served) -> None:
    def explode(tool: str, arguments: Dict[str, Any]) -> bool:
        raise RuntimeError("the stream died")

    toolset = served(explode)

    result = toolset.call("execute_code", {"code": "print('x')"})

    assert result["reason"] == "approval_refused"
    assert result["outcome"] == "approver_error"
    assert "opérateur" not in result["error"], "l'opérateur n'a rien refusé"
    assert result["turn_closed"] is False, "l'outil n'est pas fermé pour le tour"
    assert executes() == []


def test_unreadable_arguments_are_not_an_operator_refusal() -> None:
    """no_digest : arguments illisibles, pas un refus de l'opérateur."""
    from uh import mcp_http

    verdict = _verdict(mcp_http.ApprovalOutcome.DENIED, None, "no_digest")
    toolset = Uhbtoolset("http://127.0.0.1:9", discover=False, approver=lambda _t, _a: verdict)
    refusal = toolset._approval_refusal("execute_code", {})  # noqa: SLF001

    assert refusal["outcome"] == "no_digest"
    assert refusal["reason"] == "approval_refused"
    assert "opérateur" not in refusal["error"], "l'opérateur n'a rien refusé"
    assert refusal["turn_closed"] is False, "l'outil n'est pas fermé pour le tour"


def test_unreadable_arguments_do_not_close_the_tool_for_the_turn(monkeypatch) -> None:
    """no_digest ne ferme pas l'outil : un appel valide du même tour redemande sa carte."""
    from uh import mcp_http

    class Gate:
        def __init__(self) -> None:
            self.calls = 0

        def ask(self, server, tool, arguments, *, notify, timeout=120.0, context=None):
            self.calls += 1
            if self.calls == 1:
                return mcp_http.ApprovalResult(mcp_http.ApprovalOutcome.DENIED, None, "no_digest")
            return mcp_http.ApprovalResult(mcp_http.ApprovalOutcome.ALLOWED)

    gate = Gate()
    monkeypatch.setattr(mcp_http, "GATE", gate)
    approver = uhb_mod.approver_for(lambda _event: None)

    bad = approver("execute_code", {"code": 123})
    good = approver("execute_code", {"code": "print(1)"})

    assert bad.outcome is mcp_http.ApprovalOutcome.DENIED and bad.detail == "no_digest"
    assert good.allowed is True, "un appel illisible ne doit pas fermer l'outil"
    assert gate.calls == 2, "l'appel valide redemande sa carte dans le même tour"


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
        def ask(self, server, tool, arguments, *, notify, timeout=120.0, context=None):
            seen.append((server, tool))
            return mcp_http.ApprovalResult(mcp_http.ApprovalOutcome.ALLOWED)

    from uh import mcp_http

    monkeypatch.setattr(mcp_http, "GATE", FakeGate())
    approver = uhb_mod.approver_for(lambda _event: None)

    assert approver("execute_code", {"code": "print(1)"}).allowed is True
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


# --------------------------------------------------------------------------- #
# P0-5 : TurnApprover — un seul ticket par outil, verdict terminal, garde de fil
# --------------------------------------------------------------------------- #
class _RecordingGate:
    """Faux GATE qui rend un verdict fixé et retient ce qu'on lui a demandé."""

    def __init__(self, result: Any = None, boom: BaseException | None = None) -> None:
        self.result = result
        self.boom = boom
        self.calls: List[tuple[str, str]] = []
        self.contexts: List[Any] = []

    def ask(self, server, tool, arguments, *, notify, timeout=120.0, context=None):
        self.calls.append((server, tool))
        self.contexts.append(context)
        if self.boom is not None:
            raise self.boom
        return self.result


def _verdict(outcome, original=None, detail=None):
    from uh import mcp_http

    return mcp_http.ApprovalResult(outcome, original, detail)


def test_an_approval_does_not_close_the_tool_for_the_turn(monkeypatch) -> None:
    """Une autorisation ne ferme rien : un autre script du tour redemande sa carte."""
    from uh import mcp_http

    gate = _RecordingGate(_verdict(mcp_http.ApprovalOutcome.ALLOWED))
    monkeypatch.setattr(mcp_http, "GATE", gate)
    approver = uhb_mod.approver_for(lambda _event: None)

    first = approver("execute_code", {"code": "print(1)"})
    second = approver("execute_code", {"code": "print(2)"})

    assert first.allowed is True
    assert second.allowed is True, "ALLOWED ne doit pas être rangé dans _closed"
    assert len(gate.calls) == 2, "chaque script du tour redemande sa propre carte"


def test_a_trusted_identical_call_is_accepted_in_the_same_turn(monkeypatch) -> None:
    """« Toujours autoriser ces arguments exacts » : l'appel identique repasse sans carte."""
    from uh import mcp_http

    gate = mcp_http.ApprovalGate()
    gate.trust(
        uhb_mod.approval_scope("execute_code"),
        mcp_http._action_digest("execute_code", {"code": "print(1)"}),
    )
    monkeypatch.setattr(mcp_http, "GATE", gate)
    approver = uhb_mod.approver_for(lambda _event: None)

    first = approver("execute_code", {"code": "print(1)"})
    second = approver("execute_code", {"code": "print(1)"})

    assert first.allowed is True and second.allowed is True
    assert first.outcome is mcp_http.ApprovalOutcome.TRUSTED
    assert second.outcome is mcp_http.ApprovalOutcome.TRUSTED


def test_a_denial_is_repeated_without_asking_again(monkeypatch) -> None:
    from uh import mcp_http

    gate = _RecordingGate(_verdict(mcp_http.ApprovalOutcome.DENIED))
    monkeypatch.setattr(mcp_http, "GATE", gate)
    approver = uhb_mod.approver_for(lambda _event: None)

    assert approver("execute_code", {"code": "a"}).outcome is mcp_http.ApprovalOutcome.DENIED
    again = approver("execute_code", {"code": "b"})
    assert again.outcome is mcp_http.ApprovalOutcome.DENIED
    assert len(gate.calls) == 1


def test_an_expiry_is_repeated_without_asking_again(monkeypatch) -> None:
    from uh import mcp_http

    gate = _RecordingGate(_verdict(mcp_http.ApprovalOutcome.EXPIRED))
    monkeypatch.setattr(mcp_http, "GATE", gate)
    approver = uhb_mod.approver_for(lambda _event: None)

    assert approver("execute_code", {"code": "a"}).outcome is mcp_http.ApprovalOutcome.EXPIRED
    assert approver("execute_code", {"code": "b"}).outcome is mcp_http.ApprovalOutcome.EXPIRED
    assert len(gate.calls) == 1


def test_a_failing_gate_closes_the_tool_for_the_turn(monkeypatch) -> None:
    from uh import mcp_http

    gate = _RecordingGate(boom=RuntimeError("notify died"))
    monkeypatch.setattr(mcp_http, "GATE", gate)
    approver = uhb_mod.approver_for(lambda _event: None)

    with pytest.raises(RuntimeError):
        approver("execute_code", {"code": "a"})
    closed = approver("execute_code", {"code": "b"})
    assert closed.outcome is mcp_http.ApprovalOutcome.ALREADY_REFUSED
    assert closed.detail == "owner_error"
    assert len(gate.calls) == 1


def test_the_approver_refuses_a_call_from_a_foreign_thread(monkeypatch) -> None:
    from uh import mcp_http

    gate = _RecordingGate(_verdict(mcp_http.ApprovalOutcome.ALLOWED))
    monkeypatch.setattr(mcp_http, "GATE", gate)
    built: Dict[str, Any] = {}
    ready = threading.Event()
    go = threading.Event()

    def worker() -> None:
        built["approver"] = uhb_mod.approver_for(lambda _event: None)
        built["ident"] = threading.get_ident()
        ready.set()
        go.wait(timeout=10)

    thread = threading.Thread(target=worker)
    thread.start()
    assert ready.wait(timeout=5)
    approver = built["approver"]

    toolset = Uhbtoolset("http://127.0.0.1:9", discover=False, approver=approver)
    refusal = toolset._approval_refusal("execute_code", {"code": "print(1)"})  # noqa: SLF001
    assert refusal is not None
    assert refusal["reason"] == "approval_refused"
    # La garde de fil refuse par exception : c'est une erreur de l'approbateur, pas un
    # refus de l'opérateur (qui n'a rien refusé).
    assert refusal["outcome"] == "approver_error"
    assert "opérateur" not in refusal["error"]
    assert gate.calls == [], "another thread must never open a ticket"

    go.set()
    thread.join(timeout=5)


def test_the_owner_thread_is_accepted(monkeypatch) -> None:
    from uh import mcp_http

    gate = _RecordingGate(_verdict(mcp_http.ApprovalOutcome.ALLOWED))
    monkeypatch.setattr(mcp_http, "GATE", gate)
    out: Dict[str, Any] = {}

    def worker() -> None:
        approver = uhb_mod.approver_for(lambda _event: None)
        out["verdict"] = approver("execute_code", {"code": "print(1)"})

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join(timeout=5)

    assert out["verdict"].allowed is True
    assert len(gate.calls) == 1


def test_two_turns_do_not_share_their_terminal_state(monkeypatch) -> None:
    from uh import mcp_http

    gate = _RecordingGate(_verdict(mcp_http.ApprovalOutcome.DENIED))
    monkeypatch.setattr(mcp_http, "GATE", gate)
    first = uhb_mod.approver_for(lambda _event: None)
    assert first("execute_code", {"code": "a"}).outcome is mcp_http.ApprovalOutcome.DENIED

    gate.result = _verdict(mcp_http.ApprovalOutcome.ALLOWED)
    second = uhb_mod.approver_for(lambda _event: None)
    assert second("execute_code", {"code": "a"}).allowed is True
    assert first("execute_code", {"code": "a"}).outcome is mcp_http.ApprovalOutcome.DENIED


def test_the_context_is_read_from_the_notify_object(monkeypatch) -> None:
    from uh import mcp_http

    gate = _RecordingGate(_verdict(mcp_http.ApprovalOutcome.ALLOWED))
    monkeypatch.setattr(mcp_http, "GATE", gate)
    notify = lambda _event: None  # noqa: E731
    notify.context = {"session": "s-1", "turn": "t-2"}
    approver = uhb_mod.approver_for(notify)

    assert approver("execute_code", {"code": "a"}).allowed is True
    assert gate.contexts == [{"session": "s-1", "turn": "t-2"}]


def test_the_refusal_maps_expiry_to_approval_expired() -> None:
    from uh import mcp_http

    expired = _verdict(mcp_http.ApprovalOutcome.EXPIRED)
    toolset = Uhbtoolset("http://127.0.0.1:9", discover=False, approver=lambda _t, _a: expired)

    refusal = toolset._approval_refusal("execute_code", {})  # noqa: SLF001

    assert refusal["reason"] == "approval_expired"
    assert refusal["outcome"] == "expired"
    assert refusal["retry"] is False and refusal["turn_closed"] is True
    assert refusal["tool"] == "execute_code"


def test_the_refusal_maps_an_owner_error_to_an_honest_message() -> None:
    from uh import mcp_http

    verdict = _verdict(mcp_http.ApprovalOutcome.ALREADY_REFUSED, None, "owner_error")
    toolset = Uhbtoolset("http://127.0.0.1:9", discover=False, approver=lambda _t, _a: verdict)

    refusal = toolset._approval_refusal("execute_code", {})  # noqa: SLF001

    assert refusal["reason"] == "approval_refused"
    assert refusal["outcome"] == "owner_error"
    assert "opérateur" not in refusal["error"]
    assert refusal["retry"] is False and refusal["turn_closed"] is True


def test_a_tool_level_approval_refusal_counts_as_a_refusal() -> None:
    """Le refus vient du toolset : sans drapeau, le budget du tour ne le voyait pas."""
    from uh import agent

    class _Tool:
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "execute_code",
                    "parameters": {"type": "object", "properties": {"code": {"type": "string"}}},
                },
            }
        ]

        def call(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
            return {
                "error": "execute_code a été refusé par l'opérateur : rien n'a été exécuté.",
                "type": "forbidden",
                "reason": "approval_refused",
                "tool": name,
                "outcome": "denied",
                "retry": False,
                "turn_closed": True,
            }

    tool = _Tool()
    message, refused = agent._execute(  # noqa: SLF001
        {"execute_code": tool}, "execute_code", {"code": "print(1)"}, toolsets={"uhb": tool}
    )

    assert refused is True
    assert message["role"] == "tool"
    assert "approval_refused" in message["content"]


def test_unreadable_arguments_are_not_counted_as_a_refusal_by_the_agent() -> None:
    """no_digest (arguments illisibles) ne doit pas brûler le budget de refus."""
    from uh import agent

    class _Tool:
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "execute_code",
                    "parameters": {"type": "object", "properties": {"code": {"type": "string"}}},
                },
            }
        ]

        def call(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
            return {
                "error": "execute_code : arguments illisibles, aucune autorisation possible.",
                "type": "forbidden",
                "reason": "approval_refused",
                "tool": name,
                "outcome": "no_digest",
                "retry": False,
                "turn_closed": False,
            }

    tool = _Tool()
    message, refused = agent._execute(  # noqa: SLF001
        {"execute_code": tool}, "execute_code", {"code": "print(1)"}, toolsets={"uhb": tool}
    )

    assert refused is False, "no_digest n'est pas un refus imputé à l'opérateur"
    assert message["role"] == "tool"
    assert "no_digest" in message["content"]


def test_no_digest_does_not_consume_the_turn_refusal_budget() -> None:
    """Quatre no_digest d'affilée ne doivent pas arrêter le tour sur _REFUSAL_LIMIT."""
    from uh import agent

    class _Tool:
        name = "uhb"
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "execute_code",
                    "parameters": {"type": "object", "properties": {"code": {"type": "string"}}},
                },
            }
        ]

        def call(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
            return {
                "error": "execute_code : arguments illisibles, aucune autorisation possible.",
                "type": "forbidden",
                "reason": "approval_refused",
                "tool": name,
                "outcome": "no_digest",
                "retry": False,
                "turn_closed": False,
            }

    class _Provider:
        model = "stub:1b"

        def __init__(self) -> None:
            self.calls = 0

        def chat(self, messages: List[dict], tools: List[dict]) -> dict:
            self.calls += 1
            if self.calls > 4:
                return {"role": "assistant", "content": "fini"}
            return {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": f"c{self.calls}",
                        "function": {
                            "index": 0,
                            "name": "execute_code",
                            "arguments": {"code": "print(1)"},
                        },
                    }
                ],
            }

    provider = _Provider()
    notices: List[str] = []
    history = agent.run_turn(
        [{"role": "user", "content": "lis"}],
        provider,
        {"uhb": _Tool()},
        max_iterations=8,
        on_notice=notices.append,
    )

    assert provider.calls == 5, "les 4 no_digest ne doivent pas épuiser le budget de refus"
    assert not any("tour arrêté" in notice for notice in notices), notices
    assert history[-1].get("content") == "fini"


def test_two_calls_in_one_message_ask_once_on_the_turn_thread(monkeypatch) -> None:
    """8bis-a : deux `tool_calls` d'un même message, même fil, un seul ticket."""
    from uh import agent, mcp_http

    gate = _RecordingGate(_verdict(mcp_http.ApprovalOutcome.DENIED))
    monkeypatch.setattr(mcp_http, "GATE", gate)
    toolset = Uhbtoolset(
        "http://127.0.0.1:9", discover=False, approver=uhb_mod.approver_for(lambda _e: None)
    )
    toolset.remote = {"execute_code"}
    toolset.tools = [
        {"type": "function", "function": {"name": "execute_code", "parameters": EXECUTE_SCHEMA}}
    ]
    threads_seen: List[int] = []
    original = toolset._approval_refusal  # noqa: SLF001

    def spy(name: str, arguments: Dict[str, Any]):
        threads_seen.append(threading.get_ident())
        return original(name, arguments)

    monkeypatch.setattr(toolset, "_approval_refusal", spy)  # noqa: SLF001

    class Provider:
        def __init__(self) -> None:
            self.calls = 0

        def chat(self, messages: List[dict], tools: List[dict]) -> dict:
            self.calls += 1
            if self.calls == 1:
                return {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"function": {"name": "execute_code", "arguments": {"code": "print(1)"}}},
                        {"function": {"name": "execute_code", "arguments": {"code": "print(2)"}}},
                    ],
                }
            return {"role": "assistant", "content": "fini"}

    history = agent.run_turn(
        [{"role": "user", "content": "deux essais"}], Provider(), {"uhb": toolset}
    )

    assert len(threads_seen) == 2 and len(set(threads_seen)) == 1, "même fil, séquentiel"
    assert len(gate.calls) == 1, "un seul ticket pour l'outil dans le tour"
    tools = [message for message in history if message.get("role") == "tool"]
    assert [json.loads(message["content"]).get("reason") for message in tools] == [
        "approval_refused",
        "approval_refused",
    ]


def test_a_failed_run_can_be_corrected_in_the_same_turn_with_a_new_card(
    served, monkeypatch
) -> None:
    """Exécution autorisée -> échec -> correction dans le même tour -> nouvelle carte."""
    from uh import mcp_http

    gate = _RecordingGate(_verdict(mcp_http.ApprovalOutcome.ALLOWED))
    monkeypatch.setattr(mcp_http, "GATE", gate)
    toolset = served(uhb_mod.approver_for(lambda _event: None))

    monkeypatch.setitem(
        globals(), "RESULT", {**RESULT, "ok": False, "exit_code": 1, "stderr": "boom"}
    )
    failed = toolset.call("execute_code", {"code": "print('oups')"})
    monkeypatch.setitem(globals(), "RESULT", {**RESULT, "ok": True, "exit_code": 0})
    fixed = toolset.call("execute_code", {"code": "print('corrigé')"})

    assert failed.get("ok") is False
    assert fixed.get("ok") is True
    assert len(gate.calls) == 2, "la correction redemande sa propre carte dans le même tour"
    assert [body["code"] for body in executes()] == ["print('oups')", "print('corrigé')"]
