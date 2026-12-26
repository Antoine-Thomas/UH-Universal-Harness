"""Rejeu DeepSeek dans la chaîne de repli (``_ChainProvider.chat``).

La documentation DeepSeek dit qu'avec ``tools``, chaque message assistant
précédent doit renvoyer un ``reasoning_content`` non vide. L'API réelle l'a
accepté le 2026-12-25 (historique mixte sans raisonnement, stream et bloquant) :
la chaîne TENTE donc le fournisseur au lieu de le sauter d'office. Si l'API
répond 400 pour cette cause (``status == 400``, ``hint`` nomme
``reasoning_content``), la chaîne bascule sur le suivant, journalise la bascule
et laisse le transcript intact.
"""

from __future__ import annotations

import copy
from typing import List, Optional

import pytest
from fake_reasoning_server import REQUESTS, FakeReasoningServer

from uh.console import _ChainProvider, _reasoning_replay_unavailable
from uh.providers import ProviderError
from uh.providers.deepseek import DeepSeekProvider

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


class RefusingProvider(StubProvider):
    """Applique le 400 documenté : refuse un raisonnement manquant."""

    def chat(self, messages: list, tools: list, *, on_token=None) -> dict:
        self.calls += 1
        raise ProviderError(
            "DeepSeek a refusé le tour : le raisonnement d'un tour précédent n'a pas été "
            "renvoyé (mode thinking).",
            status=400,
            hint="reasoning_content absent d'un tour précédent",
        )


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
# prédicat (contrat documenté, gardé pour le diagnostic et les tests)
# --------------------------------------------------------------------------- #
def test_predicate_flags_a_replay_provider_when_an_assistant_message_lacks_reasoning() -> None:
    deepseek = StubProvider(replay=True)
    assert _reasoning_replay_unavailable(deepseek, history(GAP), TOOLS) is True
    assert "tool_calls" not in GAP


def test_predicate_ignores_blank_or_missing_reasoning() -> None:
    deepseek = StubProvider(replay=True)
    blank = {"role": "assistant", "content": "x", "reasoning_content": "   "}
    assert _reasoning_replay_unavailable(deepseek, history(blank), TOOLS) is True


def test_predicate_is_false_for_a_valid_history() -> None:
    deepseek = StubProvider(replay=True)
    assert _reasoning_replay_unavailable(deepseek, history(REASONED), TOOLS) is False


def test_predicate_is_false_without_declared_tools() -> None:
    deepseek = StubProvider(replay=True)
    assert _reasoning_replay_unavailable(deepseek, history(GAP), []) is False


def test_predicate_is_false_for_a_provider_outside_the_contract() -> None:
    other = StubProvider(replay=False)
    plain = PlainProvider()
    assert _reasoning_replay_unavailable(other, history(GAP), TOOLS) is False
    assert _reasoning_replay_unavailable(plain, history(GAP), TOOLS) is False


# --------------------------------------------------------------------------- #
# chaîne : tentative d'abord, bascule seulement sur un refus 400 réel
# --------------------------------------------------------------------------- #
def test_incompatible_history_is_attempted_first_and_answers() -> None:
    """L'API réelle accepte (25/12) : le fournisseur reçoit la requête et répond."""
    deepseek = StubProvider("réponse-deepseek", replay=True)
    fallback = StubProvider("réponse-du-repli")
    chain = chain_provider([("deepseek", deepseek), ("omnirouter", fallback)])

    result = chain.chat(history(GAP), TOOLS)

    assert result["content"] == "réponse-deepseek"
    assert deepseek.calls == 1, "l'historique incomplet ne doit plus sauter d'office"
    assert fallback.calls == 0


def test_mixed_history_from_several_providers_is_attempted_first() -> None:
    deepseek = StubProvider("réponse-deepseek", replay=True)
    fallback = StubProvider("réponse-du-repli")
    chain = chain_provider([("deepseek", deepseek), ("omnirouter", fallback)])

    result = chain.chat(history(REASONED, GAP), TOOLS)

    assert result["content"] == "réponse-deepseek"
    assert deepseek.calls == 1 and fallback.calls == 0


def test_a_400_replay_refusal_falls_back_and_names_the_reason(
    capsys: pytest.CaptureFixture[str],
) -> None:
    deepseek = RefusingProvider("jamais", replay=True)
    fallback = StubProvider("réponse-du-repli")
    notices: List[str] = []
    chain = chain_provider([("deepseek", deepseek), ("omnirouter", fallback)], notices)

    messages = history(GAP)
    before = copy.deepcopy(messages)
    result = chain.chat(messages, TOOLS)

    assert result["content"] == "réponse-du-repli"
    assert deepseek.calls == 1, "le refus se constate sur un appel, pas sur une supposition"
    assert fallback.calls == 1, "le fallback doit être réellement appelé après le refus"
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


def test_provider_outside_the_contract_is_not_affected_by_a_gap() -> None:
    other = PlainProvider("réponse-directe")
    fallback = StubProvider("réponse-du-repli")
    chain = chain_provider([("omnirouter", other), ("deepseek", fallback)])

    result = chain.chat(history(GAP), TOOLS)

    assert result["content"] == "réponse-directe"
    assert other.calls == 1
    assert fallback.calls == 0


def test_without_tools_a_replay_provider_is_called_directly() -> None:
    deepseek = StubProvider("réponse-deepseek", replay=True)
    chain = chain_provider([("deepseek", deepseek)])

    result = chain.chat(history(GAP), [])

    assert result["content"] == "réponse-deepseek"
    assert deepseek.calls == 1


def test_each_refusing_provider_is_tried_until_a_plain_one_answers(
    capsys: pytest.CaptureFixture[str],
) -> None:
    first = RefusingProvider("jamais-1", replay=True)
    second = RefusingProvider("jamais-2", replay=True)
    fallback = StubProvider("réponse-du-repli")
    notices: List[str] = []
    chain = chain_provider(
        [("deepseek", first), ("mockreplay", second), ("omnirouter", fallback)], notices
    )

    result = chain.chat(history(GAP), TOOLS)

    assert result["content"] == "réponse-du-repli"
    assert first.calls == 1 and second.calls == 1
    assert fallback.calls == 1
    err = capsys.readouterr().err
    assert "fallback: deepseek -> mockreplay" in err
    assert "fallback: mockreplay -> omnirouter" in err
    assert len(notices) == 2


def test_when_every_provider_refuses_the_error_is_explicit_and_actionable() -> None:
    deepseek = RefusingProvider("jamais", replay=True)
    chain = chain_provider([("deepseek", deepseek)])

    with pytest.raises(ProviderError) as failure:
        chain.chat(history(GAP), TOOLS)

    message = str(failure.value)
    assert "deepseek" in message
    assert "reasoning_content" in message
    assert "/?panel=keys" in message, "le refus dit ou ajouter un fournisseur gratuit"
    assert "ouvrez une nouvelle session" in message, "vouvoiement"
    assert "ajoutez un fournisseur gratuit" in message, "vouvoiement"
    assert "fournisseur refusé" in message
    assert "sauté" not in message
    assert deepseek.calls == 1


def test_the_real_deepseek_provider_produces_the_replay_hint_and_the_chain_falls_back(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Contrat bout en bout avec le vrai DeepSeekProvider et le faux serveur 400."""
    with FakeReasoningServer() as server:
        direct = DeepSeekProvider(
            model="deepseek-flash",
            api_key="test-key-not-a-credential",
            base_url=server.base_url,
            timeout=10.0,
        )
        with pytest.raises(ProviderError) as refusal:
            direct.chat(history(GAP), TOOLS)

        assert refusal.value.status == 400
        assert "reasoning_content" in str(refusal.value.hint or "").lower(), (
            "le vrai provider doit classer le 400 et produire l'indice reasoning_content"
        )
        assert REQUESTS, "le faux serveur doit avoir reçu la requête réelle"

        deepseek = DeepSeekProvider(
            model="deepseek-flash",
            api_key="test-key-not-a-credential",
            base_url=server.base_url,
            timeout=10.0,
        )
        fallback = StubProvider("réponse-du-repli")
        notices: List[str] = []
        chain = chain_provider([("deepseek", deepseek), ("omnirouter", fallback)], notices)

        result = chain.chat(history(GAP), TOOLS)

        assert result["content"] == "réponse-du-repli"
        assert fallback.calls == 1, "le 400 réel du vrai provider doit déclencher la bascule"
        assert notices and "raisonnement" in notices[0]
        err = capsys.readouterr().err
        assert "fallback: deepseek -> omnirouter" in err
        assert "reasoning_content missing from history" in err


def test_all_refusing_providers_are_named_in_the_final_error() -> None:
    first = RefusingProvider("jamais-1", replay=True)
    second = RefusingProvider("jamais-2", replay=True)
    chain = chain_provider([("deepseek", first), ("mockreplay", second)])

    with pytest.raises(ProviderError) as failure:
        chain.chat(history(GAP), TOOLS)

    message = str(failure.value)
    assert "deepseek" in message and "mockreplay" in message
    assert first.calls == 1 and second.calls == 1
