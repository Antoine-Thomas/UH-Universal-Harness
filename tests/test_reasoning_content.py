"""BUG A — ``reasoning_content`` (DeepSeek, mode thinking).

Règle appliquée ici, citée depuis api-docs.deepseek.com/guides/thinking_mode
(lue le 2026-12-08) :

* requête **avec** ``tools`` -> le ``reasoning_content`` de tous les tours
  précédents doit être renvoyé, sinon 400 ;
* requête **sans** ``tools`` -> le champ est ignoré, il n'a pas à être renvoyé.

Les tests ci-dessous échouent sur ``origin/main`` : le provider ne lit jamais
``reasoning_content`` (ni en bloquant, ni dans les deltas SSE), et
``request_messages`` ne le laisse pas passer.

Ce qu'ils prouvent, exactement : la conformité au document. Le faux serveur applique
la règle documentée ; l'API réelle ne l'a pas appliquée le 2026-12-08 (13 appels,
tous 200, voir tests/fake_reasoning_server.py). Un test rouge ici signale un écart
au document, pas une panne constatée en production.
"""

from __future__ import annotations

import json

import pytest
from fake_reasoning_server import REQUESTS, TOOL, FakeReasoningServer

from uh.providers import request_messages
from uh.providers.deepseek import DeepSeekProvider


@pytest.fixture()
def fake():
    with FakeReasoningServer() as server:
        yield server


def _provider(server: FakeReasoningServer) -> DeepSeekProvider:
    return DeepSeekProvider(
        model="deepseek-flash",
        api_key="test-key-not-a-credential",
        base_url=server.base_url,
        timeout=10.0,
    )


def test_the_assistant_message_keeps_its_reasoning(fake: FakeReasoningServer) -> None:
    """Le raisonnement est conservé dans le message, sans passer par le texte."""
    provider = _provider(fake)
    answer = provider.chat([{"role": "user", "content": "quelle date ?"}], [TOOL])

    assert answer["tool_calls"], "le faux serveur doit avoir proposé un appel"
    assert answer.get("reasoning_content"), "le raisonnement doit être conservé"
    assert answer["reasoning_content"] not in str(answer.get("content") or "")


def test_the_second_turn_replays_the_reasoning_when_tools_are_offered(
    fake: FakeReasoningServer,
) -> None:
    """Sans renvoi, le faux serveur répond 400 (règle documentée, pas observée)."""
    provider = _provider(fake)
    first = provider.chat([{"role": "user", "content": "quelle date ?"}], [TOOL])
    history = [
        {"role": "user", "content": "quelle date ?"},
        first,
        {
            "role": "tool",
            "name": "get_date",
            "tool_call_id": "call_reasoning_1",
            "content": "2026-12-08",
        },
    ]

    second = provider.chat(history, [TOOL])

    assert second["content"] == "ok"
    replayed = REQUESTS[-1]["messages"]
    assistant = [m for m in replayed if m.get("role") == "assistant"]
    assert assistant and assistant[0].get("reasoning_content"), (
        "le tour 2 doit renvoyer le raisonnement du tour 1"
    )


def test_the_streamed_reasoning_is_collected_but_never_shown(
    fake: FakeReasoningServer,
) -> None:
    """Le raisonnement voyage dans les deltas ; l'écran ne doit pas le voir."""
    provider = _provider(fake)
    seen: list[str] = []
    answer = provider.chat(
        [{"role": "user", "content": "quelle date ?"}], [TOOL], on_token=seen.append
    )

    assert answer.get("reasoning_content"), "les deltas reasoning_content sont perdus"
    assert "".join(seen) == "", "aucun raisonnement ne doit être envoyé à l'écran"


def test_reasoning_is_not_replayed_when_the_request_has_no_tools(
    fake: FakeReasoningServer,
) -> None:
    """Sans ``tools``, la doc dit que le champ est ignoré : on ne l'envoie pas."""
    provider = _provider(fake)
    history = [
        {"role": "user", "content": "bonjour"},
        {"role": "assistant", "content": "salut", "reasoning_content": "réflexion privée"},
        {"role": "user", "content": "encore"},
    ]

    provider.chat(history, [])

    sent = REQUESTS[-1]["messages"]
    assert all("reasoning_content" not in m for m in sent if m.get("role") == "assistant")


def test_a_provider_that_does_not_replay_reasoning_never_receives_it() -> None:
    """OmniRouter, Cloudflare, Hugging Face héritent : le champ ne doit pas fuir."""
    history = [
        {"role": "user", "content": "bonjour"},
        {"role": "assistant", "content": "salut", "reasoning_content": "réflexion privée"},
    ]
    tools = [{"type": "function", "function": {"name": "read_file", "parameters": {}}}]

    payload = json.dumps(request_messages(history, tools=tools))

    assert "reasoning_content" not in payload


def test_a_400_about_reasoning_is_named_for_the_operator(
    fake: FakeReasoningServer,
) -> None:
    """Un 400 de ce type doit être une phrase nommée, pas une trace brute."""
    provider = _provider(fake)
    # Un historique dont le raisonnement manque : c'est ce que produisait 1.10.0.
    history = [
        {"role": "user", "content": "quelle date ?"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_old",
                    "type": "function",
                    "function": {"name": "get_date", "arguments": "{}"},
                },
            ],
        },
        {"role": "tool", "name": "get_date", "tool_call_id": "call_old", "content": "2026-12-08"},
    ]

    with pytest.raises(Exception) as caught:
        provider.chat(history, [TOOL])

    message = str(caught.value)
    assert "raisonnement" in message.lower() or "reasoning" in message.lower()
    assert "The `reasoning_content`" not in message, "la trace brute ne doit pas rester"


def test_the_store_keeps_the_reasoning_without_mixing_it_into_the_text(tmp_path) -> None:
    """Un rechargement de session doit retrouver le raisonnement, pas le fondre.

    Sans cette colonne, une conversation rechargée depuis SQLite repartirait sans
    raisonnement : le document dit que le tour suivant serait refusé, et la mesure
    du 2026-12-08 dit que l'API ne le refuse pas toujours. On garde la donnée
    parce qu'elle est vraie, pas parce qu'on a vu le refus.
    """
    from uh.store import Store

    with Store(tmp_path / "uh.db") as store:
        session_id = store.create_session()
        store.append_message(
            session_id,
            {
                "role": "assistant",
                "content": "voilà la réponse",
                "reasoning_content": "réflexion privée du modèle",
                "tool_calls": [
                    {
                        "id": "call_x",
                        "type": "function",
                        "function": {"name": "get_date", "arguments": "{}"},
                    },
                ],
            },
        )
        rows = store.get_messages(session_id)

    assistant = [row for row in rows if row.get("role") == "assistant"]
    assert assistant, "le message doit être relu"
    assert assistant[0]["reasoning_content"] == "réflexion privée du modèle"
    assert assistant[0]["content"] == "voilà la réponse", (
        "le raisonnement ne doit jamais être concaténé au texte affiché"
    )
    assert "reasoning" not in assistant[0], "la colonne ne doit pas fuir sous son nom brute"
