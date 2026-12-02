"""A-2 — une notice d'appel retiré appartient à UNE requête, jamais à la suivante.

Mesure du 01/12 : `_DROPS` était une liste de module (`uh/providers/__init__.py:280`),
vidée seulement par `take_drops()` dans un tour **avec** `on_notice`. Trois
conséquences reproduites :

* un `request_messages` hors tour laisse une trace que le tour suivant annonce ;
* un tour sans `on_notice` ne vide rien (la liste grossit) ;
* deux tours concurrents (threads `uh-chat-*`) partagent la liste.

Ces tests fixent l'isolation : le buffer est lié à la requête, jeté sans
collecteur, et vidé par le `with` même si personne n'écoute.
"""

from __future__ import annotations

import threading
from typing import Any

from uh.agent import run_turn
from uh.providers import request_messages

#: Un appel rejoué vers un outil que la requête ne déclare pas : c'est le cas qui
#: déclenche `record_drop` dans `request_messages`.
GONE = {
    "role": "assistant",
    "content": "",
    "tool_calls": [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "mcp__gone__render", "arguments": "{}"},
        }
    ],
}
ANSWER = {"role": "tool", "tool_call_id": "call_1", "content": "ok"}


def with_gone() -> list[dict]:
    return [{"role": "user", "content": "salut"}, dict(GONE), dict(ANSWER)]


def clean() -> list[dict]:
    return [{"role": "user", "content": "salut"}]


class BoundaryProvider:
    """Ce que fait un vrai fournisseur : construire le corps, puis répondre."""

    model = "stub:1b"

    def __init__(self, barrier: threading.Barrier | None = None) -> None:
        self.calls: list[list[dict]] = []
        self.barrier = barrier

    def chat(self, messages: list[dict], tools: Any = None, **kwargs: Any) -> dict:
        self.calls.append(list(messages))
        if self.barrier is not None:
            self.barrier.wait(timeout=10)
        request_messages(messages, tools=tools if tools is not None else [])
        if self.barrier is not None:
            # Les deux drops sont enregistrés avant que l'un des deux ne draine :
            # c'est exactement la fenêtre où la liste globale mélange les requêtes.
            self.barrier.wait(timeout=10)
        return {"role": "assistant", "content": "ok", "tool_calls": []}


def turn(
    notices: list[str],
    barrier: threading.Barrier | None = None,
    messages: list[dict] | None = None,
) -> None:
    run_turn(
        messages if messages is not None else with_gone(),
        BoundaryProvider(barrier),
        {},
        on_notice=notices.append,
    )


def test_a_request_outside_a_turn_leaves_no_notice() -> None:
    request_messages(with_gone(), tools=[])
    notices: list[str] = []

    turn(notices, messages=clean())

    assert notices == [], f"notice d'une requete precedente : {notices}"


def test_a_turn_without_a_callback_does_not_leave_a_notice_for_the_next() -> None:
    run_turn(with_gone(), BoundaryProvider(), {}, on_notice=None)
    notices: list[str] = []

    turn(notices, messages=clean())

    assert notices == [], f"notice gardee d'un tour muet : {notices}"


def test_two_threads_do_not_see_each_others_drops() -> None:
    barrier = threading.Barrier(2)
    results: dict[str, list[str]] = {"a": [], "b": []}

    def worker(key: str) -> None:
        turn(results[key], barrier)

    threads = [threading.Thread(target=worker, args=(key,)) for key in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    for key, notices in results.items():
        assert len(notices) == 1, f"{key} : {len(notices)} notice(s) au lieu d'une : {notices}"
        assert "mcp__gone__render" in notices[0]


def test_two_successive_turns_keep_their_own_notice() -> None:
    first: list[str] = []
    second: list[str] = []

    turn(first)
    turn(second, messages=clean())

    assert len(first) == 1 and "mcp__gone__render" in first[0]
    assert second == [], f"le second tour a herite d'une notice : {second}"
