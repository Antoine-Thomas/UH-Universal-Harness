"""Lot C — un appel d'outil retiré laisse une ligne de journal, pas seulement un avis.

Mesuré le 08/12 : OmniRoute a refusé un tour (« attempted to call tool
'execute_code' which … ») et, des jours après, la cause était introuvable — le
journal ne portait que la phrase du tour, l'avis de retrait n'existait qu'à
l'écran. Le retrait reste identique ; il devient seulement corrélable.
"""

from __future__ import annotations

import json
from pathlib import Path

from uh import turnlog
from uh.agent import run_turn
from uh.toolsets.file import FileToolset


class ScriptedProvider:
    """Un fournisseur qui répond une fois, sans jamais toucher au réseau."""

    def __init__(self, replies: list[dict]) -> None:
        self.replies = list(replies)
        self.calls: list[list[dict]] = []

    def chat(self, messages: list[dict], tools: list[dict], on_token=None) -> dict:
        # La frontière des outils vit dans `request_messages` : sans cet appel, le
        # test ne passerait pas par le chemin qui retire un appel non déclaré.
        from uh.providers import request_messages

        request_messages(messages, tools=tools)
        self.calls.append([dict(message) for message in messages])
        return self.replies.pop(0)


def _journal(home: Path) -> str:
    path = home / "uh-web.log"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def test_a_retired_call_is_journaled_with_its_reason(tmp_path: Path, monkeypatch) -> None:
    """L'avis reste, et le journal garde le fait : outil, raison, tour."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("UH_HOME", str(home))
    turnlog.reset_for_tests()
    turnlog.set_turn("abc12345")

    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "x.txt").write_text("ok", encoding="utf-8")

    gone = {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": "call_gone",
                "type": "function",
                "function": {"name": "execute_code", "arguments": "{}"},
            }
        ],
    }
    history = [
        {"role": "user", "content": "dessine"},
        gone,
        {"role": "tool", "tool_call_id": "call_gone", "content": "{}"},
    ]

    notices: list[str] = []
    run_turn(
        history,
        ScriptedProvider([{"role": "assistant", "content": "ok"}]),
        {"file": FileToolset(workspace=workspace)},
        on_notice=notices.append,
    )

    assert any("retiré de l'historique" in line for line in notices), "l'avis doit rester"
    lines = [line for line in _journal(home).splitlines() if "tool_dropped" in line]
    assert lines, f"aucune ligne tool_dropped dans le journal : {_journal(home)!r}"
    line = lines[-1]
    assert "tool=execute_code" in line
    assert "reason=" in line
    assert "turn=abc12345" in line, f"la ligne n'est pas corrélable : {line!r}"


def test_the_behaviour_of_the_turn_is_unchanged(tmp_path: Path, monkeypatch) -> None:
    """Journaliser ne retire rien de plus : le tour répond normalement."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("UH_HOME", str(home))
    turnlog.reset_for_tests()

    history = [
        {"role": "user", "content": "dessine"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_gone",
                    "type": "function",
                    "function": {"name": "execute_code", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_gone", "content": "{}"},
    ]
    provider = ScriptedProvider([{"role": "assistant", "content": "ok"}])

    produced = run_turn(history, provider, {}, on_notice=lambda text: None)

    assert produced[-1].get("content") == "ok", "le tour n'a pas changé de comportement"


def test_the_journal_line_carries_no_tool_arguments(tmp_path: Path, monkeypatch) -> None:
    """La ligne dit l'outil et la raison, jamais ce que le modèle lui a donné."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("UH_HOME", str(home))
    turnlog.reset_for_tests()

    secret_argument = "sk-SHOULD-NOT-APPEAR"
    history = [
        {"role": "user", "content": "dessine"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_gone",
                    "type": "function",
                    "function": {
                        "name": "execute_code",
                        "arguments": json.dumps({"code": secret_argument}),
                    },
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_gone", "content": "{}"},
    ]
    run_turn(history, ScriptedProvider([{"role": "assistant", "content": "ok"}]), {})

    assert secret_argument not in _journal(home), "un argument d'outil a fui dans le journal"
