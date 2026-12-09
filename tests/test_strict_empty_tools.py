"""Mode strict : « pas de liste d'outils » peut-il vouloir dire « aucun outil » ?

Aujourd'hui non, et c'est un contrat : `/router/serve` transmet ce qu'on lui donne,
et « pas de liste » y a toujours signifié « ne filtre pas ». Le 08/12, OmniRoute a
refusé un tour parce qu'un `tool_calls` sur `execute_code` restait dans l'historique
alors que la requête ne le déclarait pas — c'est exactement ce que le mode strict
supprime, sans changer le sens par défaut pour les clients existants.
"""

from __future__ import annotations

import pytest

from uh.providers import request_messages, strict_empty_tools

HISTORY = [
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


def test_the_default_keeps_the_contract_that_router_serve_relies_on(monkeypatch) -> None:
    """Sans le drapeau, `tools=None` ne filtre rien : rien ne change pour personne."""
    monkeypatch.delenv("UH_STRICT_EMPTY_TOOLS", raising=False)
    assert strict_empty_tools() is False

    sent = request_messages(HISTORY, tools=None)

    assert any(message.get("tool_calls") for message in sent), (
        "le contrat /router/serve est cassé : l'appel a été retiré sans le drapeau"
    )


def test_the_strict_mode_treats_no_list_as_no_tools(monkeypatch) -> None:
    """Avec le drapeau, un appel non déclarable est retiré de la requête."""
    monkeypatch.setenv("UH_STRICT_EMPTY_TOOLS", "1")
    assert strict_empty_tools() is True

    sent = request_messages(HISTORY, tools=None)

    assert not any(message.get("tool_calls") for message in sent), (
        "l'appel d'un outil que la requête ne déclare pas est resté"
    )
    assert any(message.get("role") == "user" for message in sent), "l'historique reste lisible"


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
def test_the_flag_accepts_the_usual_true_spellings(monkeypatch, value: str) -> None:
    monkeypatch.setenv("UH_STRICT_EMPTY_TOOLS", value)
    assert strict_empty_tools() is True


@pytest.mark.parametrize("value", ["", "0", "false", "no", "off", "bidon"])
def test_anything_else_leaves_the_default(monkeypatch, value: str) -> None:
    monkeypatch.setenv("UH_STRICT_EMPTY_TOOLS", value)
    assert strict_empty_tools() is False


def test_a_declared_list_is_untouched_by_the_flag(monkeypatch) -> None:
    """Le drapeau ne concerne QUE `tools=None` : une liste déclarée garde son sens."""
    monkeypatch.setenv("UH_STRICT_EMPTY_TOOLS", "1")
    declared = [
        {
            "type": "function",
            "function": {
                "name": "execute_code",
                "description": "exécute",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]

    sent = request_messages(HISTORY, tools=declared)

    assert any(message.get("tool_calls") for message in sent), (
        "un outil déclaré a vu son appel retiré"
    )
