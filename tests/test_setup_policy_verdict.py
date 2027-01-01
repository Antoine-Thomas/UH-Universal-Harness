"""GO98 : le diagnostic setup/doctor refuse une politique d'approbation absente ou < 2.

Avant le premier outil, le même verdict que le gate de mint (uh/toolsets/uhb.py) :
un UHB d'apparence compatible (version lisible) mais dont la politique publiée ne
couvre pas celle que UH exige est refusé, fail-closed, avec la cause nommée.
"""

from __future__ import annotations

from typing import Any

from uh import setup


class _Response:
    status_code = 200

    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def json(self) -> dict[str, Any]:
        return self._payload


def _serve(monkeypatch, payload: dict[str, Any]) -> None:
    monkeypatch.setattr(setup, "_http_get_status", lambda target: _Response(payload))


def test_a_policy_two_server_is_compatible(monkeypatch) -> None:
    _serve(monkeypatch, {"version": "0.4.1", "approval_policy": 2})

    verdict = setup._server_verdict("http://127.0.0.1:8101")

    assert verdict.compatible is True
    assert verdict.state == "compatible"
    assert "0.4.1" in verdict.detail


def test_a_policy_one_server_is_refused(monkeypatch) -> None:
    _serve(monkeypatch, {"version": "0.4.0", "approval_policy": 1})

    verdict = setup._server_verdict("http://127.0.0.1:8101")

    assert verdict.compatible is False
    assert verdict.state == "incompatible"
    assert "politique" in verdict.detail
    assert "2" in verdict.detail


def test_a_server_without_any_policy_is_refused(monkeypatch) -> None:
    _serve(monkeypatch, {"version": "0.4.1"})

    verdict = setup._server_verdict("http://127.0.0.1:8101")

    assert verdict.compatible is False
    assert verdict.state == "incompatible"
    assert "politique" in verdict.detail
