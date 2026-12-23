"""G23 — a call whose arguments could not be read never runs a tool with defaults.

`uh/agent.py::_coerce_arguments` maps an unreadable argument string to `{}`. The
schema check then sees nothing missing when the tool declares no required
parameter, and the tool executes on an intention that was never understood
(measured 2026-12-22: `ping` called with `"{not json"` ran with `{}`).

The refusal is the existing typed one (`invalid_arguments`, nothing executed);
only the trigger is new. An empty or absent argument field is still a legitimate
no-argument call: some providers send `""` for a tool without parameters.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from uh.agent import run_turn


class ScriptedProvider:
    """Replays canned assistant messages, no network."""

    def __init__(self, replies: list[dict]) -> None:
        self.replies = list(replies)

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        if not self.replies:
            raise AssertionError("provider called more times than scripted")
        return self.replies.pop(0)


class RecordingToolset:
    """One tool with no required parameter: the shape that ran on ``{}``."""

    name = "demo"

    def __init__(self) -> None:
        self.called: list[tuple[str, Any]] = []
        self.tools = [
            {
                "type": "function",
                "function": {
                    "name": "ping",
                    "description": "demo tool without a required argument",
                    "parameters": {
                        "type": "object",
                        "properties": {"note": {"type": "string"}},
                    },
                },
            }
        ]

    def call(self, name: str, args: dict) -> dict:
        self.called.append((name, dict(args)))
        return {"ok": True, "pong": True}


def _call(arguments: Any) -> dict:
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"function": {"name": "ping", "arguments": arguments}}],
    }


def _tool_payload(history: list[dict]) -> dict:
    message = next(item for item in history if item.get("role") == "tool")
    return json.loads(message["content"])


def _run(tmp_path: Path, arguments: Any) -> tuple[RecordingToolset, list[dict]]:
    toolset = RecordingToolset()
    provider = ScriptedProvider([_call(arguments), {"role": "assistant", "content": "done"}])
    history = run_turn([{"role": "user", "content": "ping please"}], provider, {"demo": toolset})
    return toolset, history


def test_malformed_arguments_do_not_run_a_tool_with_defaults(tmp_path: Path) -> None:
    toolset, history = _run(tmp_path, "{not json")

    assert toolset.called == []
    payload = _tool_payload(history)
    assert payload["type"] == "invalid_arguments"
    assert payload["reason"] == "invalid_arguments"
    assert payload["tool"] == "ping"


def test_a_json_string_that_is_not_an_object_is_refused(tmp_path: Path) -> None:
    toolset, history = _run(tmp_path, '["note"]')

    assert toolset.called == []
    assert _tool_payload(history)["type"] == "invalid_arguments"


def test_an_object_that_parses_still_runs(tmp_path: Path) -> None:
    toolset, history = _run(tmp_path, '{"note": "x"}')

    assert toolset.called == [("ping", {"note": "x"})]
    assert _tool_payload(history)["ok"] is True


def test_an_empty_argument_string_is_still_a_call_without_arguments(tmp_path: Path) -> None:
    toolset, history = _run(tmp_path, "")

    assert toolset.called == [("ping", {})]
    assert _tool_payload(history)["ok"] is True


def test_an_absent_argument_field_is_still_a_call_without_arguments(tmp_path: Path) -> None:
    toolset, history = _run(tmp_path, None)

    assert toolset.called == [("ping", {})]
