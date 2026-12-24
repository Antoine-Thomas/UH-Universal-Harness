"""Garde de rejeu DeepSeek dans la chaîne de repli (``_ChainProvider.chat``).

Contrat vérifié dans le code (``tests/fake_reasoning_server.py``, règle documentée
DeepSeek) : quand la requête porte ``tools``, chaque message assistant précédent doit
renvoyer un ``reasoning_content`` non vide — y compris un tour sans appel d'outil.
Sans ``tools``, le champ est ignoré. Un historique mixte (produit par plusieurs
fournisseurs, ou antérieur au champ) ne peut pas satisfaire cette règle : DeepSeek
répondrait 400, et réessayer ne répare rien. La chaîne saute donc ce fournisseur
avant de l'appeler, journalise la bascule et essaie le suivant ; le transcript n'est
jamais modifié.
"""

from __future__ import annotations

import copy
from typing import List, Optional

import pytest

from uh.console import _ChainProvider, _reasoning_replay_unavailable
from uh.providers import ProviderError

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_date",
            "description": "donne la date",
            "parameters": {"type": "object", "properties": {}},
        },
    }
]


class StubProvider:
    """Fournisseur minimal : compte ses appels et répond sans réseau."""

    def __init__(self, answer: str = "ok", *, replay: bool = False) -> None:
        self.answer = answer
        self.calls = 0
        self.supports_reasoning_replay = replay

    def chat(self, messages: list, tools: list, *, on_token=None) -> dict:
        self.calls += 1
        return {"role": "assistant", "content": self.answer, "tool_calls": []}


class PlainProvider:
    """Fournisseur sans l'attribut ``supports_reasoning_replay`` (défaut de base)."""

    def __init__(self, answer: str = "ok") -> None:
        self.answer = answer
        self.calls = 0

    def chat(self, messages: list, tools: list, *, on_token=None) -> dict:
        self.calls += 1
        return {"role": "assistant", "content": self.answer, "tool_calls": []}


def chain_provider(chain: list, notices: Optional[list] = None) -> _ChainProvider:
    provider = _ChainProvider(chain)
    if notices is not None:
        provider.on_notice = notices.append
    return provider


def history(*assistants: dict) -> list:
    return [{"role": "user", "content": "quelle heure est-il ?"}, *assistants]


GAP = {"role": "assistant", "content": "réponse d'un autre fournisseur"}  # sans reasoning_content
REASONED = {
    "role": "assistant",
    "content": "appel get_date",
    "reasoning_content": "l'utilisateur veut la date, il faut appeler get_date",
}


# --------------------------------------------------------------------------- #
# prédicat (contrat documenté)
# --------------------------------------------------------------------------- #
def test_predicate_flags_a_replay_provider_when_an_assistant_message_lacks_reasoning() -> None:
    deepseek = StubProvider(replay=True)
    assert _reasoning_replay_unavailable(deepseek, history(GAP), TOOLS) is True
    # Un tour sans appel d'outil compte aussi : la règle ne se limite pas aux tool_calls.
    assert "tool_calls" not in GAP


def test_predicate_ignores_blank_or_missing_reasoning() -> None:
    deepseek = StubProvider(replay=True)
    blank = {"role": "assistant", "content": "x", "reasoning_content": "   "}
    assert _reasoning_replay_unavailable(deepseek, history(blank), TOOLS) is True


def test_predicate_is_false_for_a_valid_history() -> None:
    deepseek = StubProvider(replay=True)
    assert _reasoning_replay_unavailable(deepseek, history(REASONED), TOOLS) is False


def test_predicate_is_false_without_declared_tools() -> None:
    """Sans ``tools``, DeepSeek ignore le champ : rien à exiger."""
    deepseek = StubProvider(replay=True)
    assert _reasoning_replay_unavailable(deepseek, history(GAP), []) is False


def test_predicate_is_false_for_a_provider_outside_the_contract() -> None:
    other = StubProvider(replay=False)
    plain = PlainProvider()
    assert _reasoning_replay_unavailable(other, history(GAP), TOOLS) is False
    assert _reasoning_replay_unavailable(plain, history(GAP), TOOLS) is False


# --------------------------------------------------------------------------- #
# chaîne : skip, bascule, transcript intact
# --------------------------------------------------------------------------- #
def test_incompatible_history_skips_deepseek_and_the_fallback_answers(
    capsys: pytest.CaptureFixture[str],
) -> None:
    deepseek = StubProvider("deepseek-ne-doit-pas-répondre", replay=True)
    fallback = StubProvider("réponse-du-repli")
    notices: List[str] = []
    chain = chain_provider([("deepseek", deepseek), ("omnirouter", fallback)], notices)

    messages = history(GAP)
    before = copy.deepcopy(messages)
    result = chain.chat(messages, TOOLS)

    assert result["content"] == "réponse-du-repli"
    assert deepseek.calls == 0, "un fournisseur incompatible ne doit pas être appelé"
    assert fallback.calls == 1, "le fallback doit être réellement appelé après le skip"
    assert messages == before, "le transcript ne doit pas être modifié"
    err = capsys.readouterr().err
    assert "fallback: deepseek -> omnirouter" in err
    assert "reasoning_content missing from history" in err
    assert any("Bascule : deepseek" in notice and "omnirouter" in notice for notice in notices)


def test_compatible_history_uses_deepseek_first() -> None:
    deepseek = StubProvider("réponse-deepseek", replay=True)
    fallback = StubProvider("réponse-du-repli")
    chain = chain_provider([("deepseek", deepseek), ("omnirouter", fallback)])

    result = chain.chat(history(REASONED), TOOLS)

    assert result["content"] == "réponse-deepseek"
    assert deepseek.calls == 1
    assert fallback.calls == 0


def test_mixed_history_from_several_providers_triggers_the_skip() -> None:
    """Un tour avec raisonnement et un tour sans : l'historique reste incompatible."""
    deepseek = StubProvider("jamais", replay=True)
    fallback = StubProvider("réponse-du-repli")
    chain = chain_provider([("deepseek", deepseek), ("omnirouter", fallback)])

    result = chain.chat(history(REASONED, GAP), TOOLS)

    assert result["content"] == "réponse-du-repli"
    assert deepseek.calls == 0
    assert fallback.calls == 1


def test_provider_outside_the_contract_is_not_skipped_even_with_a_gap() -> None:
    other = PlainProvider("réponse-directe")
    fallback = StubProvider("réponse-du-repli")
    chain = chain_provider([("omnirouter", other), ("deepseek", fallback)])

    result = chain.chat(history(GAP), TOOLS)

    assert result["content"] == "réponse-directe"
    assert other.calls == 1
    assert fallback.calls == 0


def test_without_tools_a_replay_provider_is_not_skipped() -> None:
    deepseek = StubProvider("réponse-deepseek", replay=True)
    chain = chain_provider([("deepseek", deepseek)])

    result = chain.chat(history(GAP), [])

    assert result["content"] == "réponse-deepseek"
    assert deepseek.calls == 1


def test_each_incompatible_replay_provider_is_skipped_until_a_plain_one_answers(
    capsys: pytest.CaptureFixture[str],
) -> None:
    first = StubProvider("jamais-1", replay=True)
    second = StubProvider("jamais-2", replay=True)
    fallback = StubProvider("réponse-du-repli")
    notices: List[str] = []
    chain = chain_provider(
        [("deepseek", first), ("mockreplay", second), ("omnirouter", fallback)], notices
    )

    result = chain.chat(history(GAP), TOOLS)

    assert result["content"] == "réponse-du-repli"
    assert first.calls == 0 and second.calls == 0
    assert fallback.calls == 1
    err = capsys.readouterr().err
    assert "fallback: deepseek -> mockreplay" in err
    assert "fallback: mockreplay -> omnirouter" in err
    assert len(notices) == 2


def test_when_no_compatible_provider_remains_the_error_is_explicit() -> None:
    deepseek = StubProvider("jamais", replay=True)
    chain = chain_provider([("deepseek", deepseek)])

    with pytest.raises(ProviderError) as failure:
        chain.chat(history(GAP), TOOLS)

    message = str(failure.value)
    assert "deepseek" in message
    assert "reasoning_content" in message
    assert deepseek.calls == 0


def test_all_skipped_providers_are_named_in_the_final_error() -> None:
    first = StubProvider("jamais-1", replay=True)
    second = StubProvider("jamais-2", replay=True)
    chain = chain_provider([("deepseek", first), ("mockreplay", second)])

    with pytest.raises(ProviderError) as failure:
        chain.chat(history(GAP), TOOLS)

    message = str(failure.value)
    assert "deepseek" in message and "mockreplay" in message
    assert first.calls == 0 and second.calls == 0
