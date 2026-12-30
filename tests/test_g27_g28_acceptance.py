"""Acceptance checks for roadmap lots G27 and G28.

G27 requires parallel and multiple refusals to keep their ids and not stop the
turn. G28 requires the tools panel to pass UHB's catalogue through untouched.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_web import AUTH, client, make_app, run

from uh.agent import run_turn
from uh.toolsets import uhb as uhb_mod
from uh.toolsets.file import FileToolset


class ScriptedProvider:
    def __init__(self, replies: list[dict]) -> None:
        self.replies = list(replies)
        self.calls = 0

    def chat(self, messages, tools):
        self.calls += 1
        return self.replies.pop(0)


def call(name: str, call_id: str, **arguments) -> dict:
    return {
        "id": call_id,
        "function": {"name": name, "arguments": arguments},
    }


def test_g27_multiple_forbidden_calls_keep_their_ids_and_turn_continues(
    tmp_path: Path,
) -> None:
    provider = ScriptedProvider(
        [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    call("terminal", "call_a", command="echo one"),
                    call("terminal", "call_b", command="echo two"),
                ],
            },
            {"role": "assistant", "content": "done"},
        ]
    )

    history = run_turn(
        [{"role": "user", "content": "run two forbidden calls"}],
        provider,
        {"file": FileToolset(workspace=tmp_path)},
        on_notice=lambda _text: None,
    )

    tools = [message for message in history if message.get("role") == "tool"]
    assert [message["tool_call_id"] for message in tools] == ["call_a", "call_b"]
    payloads = [json.loads(message["content"]) for message in tools]
    assert [payload["type"] for payload in payloads] == ["forbidden", "forbidden"]
    assert [payload["tool"] for payload in payloads] == ["terminal", "terminal"]
    assert provider.calls == 2, "two refusals in one message must reach the final reply"


def test_g28_tools_catalog_route_passes_uhb_payload_through_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = {
        "tools": [
            {
                "name": "execute_code",
                "description": "Execute Python code.",
                "available": False,
                "reason": {"code": "not_in_mode", "mode": "chat"},
            }
        ],
        "count": 1,
        "mode": "chat",
    }
    monkeypatch.setattr(uhb_mod, "resolve_url", lambda: "http://127.0.0.1:8101")
    monkeypatch.setattr(
        uhb_mod.Uhbtoolset,
        "describe_tools",
        lambda self, name="", mode="": payload,
    )
    app = make_app(tmp_path, monkeypatch)

    async def scenario() -> None:
        async with client(app) as http:
            response = await http.get("/api/tools/catalog?mode=chat", headers=AUTH)
            assert response.status_code == 200
            data = response.json()
            assert data["available"] is True
            assert data["tools"] == payload["tools"]
            assert data["count"] == 1
            assert data["mode"] == "chat"

    run(scenario())
