"""Routage vision : jamais d'image vers un modèle texte seul, fallback ou refus explicite.

Une image exige un fournisseur MESURÉ vision. La chaîne essaie le premier
fournisseur vision de la chaîne ; un fournisseur texte seul est sauté (sans
appel) ; sans aucun fournisseur vision, la chaîne lève une erreur explicite et
``run_text`` retire les images du tour en le disant (note dans le message + notice).
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from uh.console import _NO_VISION_NOTE, _ChainProvider, _provider_vision
from uh.providers import ProviderError

MESSAGES = [
    {"role": "user", "content": "que vois-tu ?", "_images": ["QUJD"]},
    {"role": "assistant", "content": "je regarde"},
]


class StubProvider:
    def __init__(self, answer: str = "ok", *, model: str = "") -> None:
        self.answer = answer
        self.model = model
        self.calls: list[dict] = []

    def chat(self, messages: list, tools: list, *, on_token=None) -> dict:
        self.calls.append({"messages": messages, "tools": tools})
        return {"role": "assistant", "content": self.answer, "tool_calls": []}


def test_provider_vision_uses_the_measured_capability(monkeypatch) -> None:
    monkeypatch.setattr("uh.console._model_sees_images", lambda kind, model: model == "vision-1")
    assert _provider_vision("omnirouter", SimpleNamespace(model="vision-1")) is True
    assert _provider_vision("deepseek", SimpleNamespace(model="text-1")) is False
    assert _provider_vision("stub", SimpleNamespace()) is False, "modèle inconnu = pas vision"


def test_provider_vision_ignores_a_previous_turn_model_switch(monkeypatch) -> None:
    monkeypatch.setattr("uh.console._model_sees_images", lambda kind, model: model == "vision-1")
    stale = SimpleNamespace(
        model="auto/best-free", last_model_switch=("auto/best-free", "vision-1")
    )
    assert _provider_vision("omnirouter", stale) is False, (
        "last_model_switch appartient au tour précédent, jamais à celui-ci"
    )
    assert _provider_vision("omnirouter", SimpleNamespace(model="vision-1")) is True


def test_a_fresh_omnirouter_alias_is_not_vision_for_a_first_image_turn(monkeypatch) -> None:
    """OmniRouter neuf, alias auto/best-free, repli vision dans la chaîne, image au premier tour.

    Le modèle configuré (l'alias) n'est pas mesuré vision : _model_sees_images rend
    False (capacité inconnue = fail-closed), la chaîne ne l'appelle donc pas et
    passe directement au fournisseur vision de repli.
    """
    import uh.console as uh_console
    from uh import capabilities
    from uh.providers.omnirouter import OmniRouterProvider

    monkeypatch.setattr(capabilities, "_from_omnirouter", lambda provider: None)
    capabilities.clear_cache()
    info = capabilities.describe("omnirouter", "auto/best-free")
    assert info["source"] == "unknown"
    assert "image" not in info["modalities"]
    assert uh_console._model_sees_images("omnirouter", "auto/best-free") is False

    real_sees_images = uh_console._model_sees_images
    monkeypatch.setattr(
        uh_console,
        "_model_sees_images",
        lambda kind, model: True if model == "vision-1" else real_sees_images(kind, model),
    )
    fresh = OmniRouterProvider(
        model="auto/best-free", base_url="http://127.0.0.1:9", api_key="test-key"
    )
    called: list[bool] = []

    def must_not_call(*_args, **_kwargs):
        called.append(True)
        raise AssertionError("l'alias non mesuré vision ne doit pas être appelé pour une image")

    monkeypatch.setattr(fresh, "chat", must_not_call)
    vision = StubProvider("vu", model="vision-1")
    chain = _ChainProvider([("omnirouter", fresh), ("omnirouter", vision)])

    result = chain.chat(MESSAGES, [])

    assert result["content"] == "vu"
    assert called == [], "aucun appel au fournisseur texte seul/inconnu"
    assert vision.calls and "_images" in vision.calls[0]["messages"][0]


def test_the_chain_skips_a_text_only_provider_and_uses_the_vision_one(monkeypatch) -> None:
    monkeypatch.setattr("uh.console._model_sees_images", lambda kind, model: model == "vision-1")
    text_only = StubProvider("texte", model="text-1")
    vision = StubProvider("vu", model="vision-1")
    chain = _ChainProvider([("deepseek", text_only), ("omnirouter", vision)])

    result = chain.chat(MESSAGES, [])

    assert result["content"] == "vu"
    assert text_only.calls == [], "le modèle texte seul ne doit pas être appelé pour une image"
    assert vision.calls and "_images" in vision.calls[0]["messages"][0]


def test_the_vision_fallback_never_calls_a_cloud_provider_when_remote_is_disabled(
    monkeypatch,
) -> None:
    monkeypatch.setattr("uh.console._model_sees_images", lambda kind, model: model == "vision-1")
    local_text = StubProvider("texte", model="text-1")
    cloud_vision = StubProvider("vu", model="vision-1")
    chain = _ChainProvider(
        [("ollama", local_text), ("cloudflare", cloud_vision)], allow_remote=False
    )

    with pytest.raises(ProviderError) as failure:
        chain.chat(MESSAGES, [])

    message = str(failure.value)
    assert local_text.calls == []
    assert cloud_vision.calls == [], "l'image ne doit jamais partir chez le fournisseur cloud"
    assert "cloud" in message and "n'a pas été tentée" in message
    assert "UH_ALLOW_REMOTE_FALLBACK=1" in message

    monkeypatch.setattr("uh.console._model_sees_images", lambda kind, model: model == "vision-1")
    locked = _ChainProvider(
        [("ollama", local_text), ("cloudflare", cloud_vision)],
        allow_remote=True,
        remote_locked=True,
    )
    with pytest.raises(ProviderError) as failure:
        locked.chat(MESSAGES, [])
    assert "--local-only / UH_ALLOW_REMOTE=0" in str(failure.value)
    assert cloud_vision.calls == []


def test_the_vision_fallback_calls_the_cloud_provider_when_remote_is_allowed(monkeypatch) -> None:
    monkeypatch.setattr("uh.console._model_sees_images", lambda kind, model: model == "vision-1")
    local_text = StubProvider("texte", model="text-1")
    cloud_vision = StubProvider("vu", model="vision-1")
    chain = _ChainProvider(
        [("ollama", local_text), ("cloudflare", cloud_vision)], allow_remote=True
    )

    result = chain.chat(MESSAGES, [])

    assert result["content"] == "vu"
    assert local_text.calls == []
    assert cloud_vision.calls and "_images" in cloud_vision.calls[0]["messages"][0]


def test_images_only_choices_keep_the_messages_unchanged_for_a_vision_provider(monkeypatch) -> None:
    monkeypatch.setattr("uh.console._model_sees_images", lambda kind, model: model == "vision-1")
    vision = StubProvider("vu", model="vision-1")
    chain = _ChainProvider([("omnirouter", vision)])

    chain.chat(MESSAGES, [])

    assert vision.calls[0]["messages"] == MESSAGES


def test_without_any_vision_provider_the_chain_refuses_explicitly(monkeypatch) -> None:
    monkeypatch.setattr("uh.console._model_sees_images", lambda kind, model: False)
    text_only = StubProvider("texte", model="text-1")
    chain = _ChainProvider([("deepseek", text_only)])

    with pytest.raises(ProviderError) as failure:
        chain.chat(MESSAGES, [])

    message = str(failure.value)
    assert "aucun fournisseur vision disponible" in message
    assert "deepseek" in message
    assert "Choisissez un modèle vision mesuré ou configurez" in message, "vouvoiement"
    assert "Choisis un modèle" not in message and "configure un fournisseur" not in message
    assert text_only.calls == [], "aucun appel sans fournisseur vision"


def test_without_images_a_text_only_provider_is_called_normally(monkeypatch) -> None:
    monkeypatch.setattr("uh.console._model_sees_images", lambda kind, model: False)
    text_only = StubProvider("texte", model="text-1")
    chain = _ChainProvider([("deepseek", text_only)])

    result = chain.chat([{"role": "user", "content": "bonjour"}], [])

    assert result["content"] == "texte"
    assert len(text_only.calls) == 1


def test_the_no_vision_note_never_addresses_the_model_informally() -> None:
    assert "aucune image n'a été transmise au modèle" in _NO_VISION_NOTE
    assert "Ne pas prétendre" in _NO_VISION_NOTE
    assert (
        re.search(
            r"\b(?:tu|ta|ton|tes|toi|te|distingue|pr[eé]tends|affirme|dis)\b",
            _NO_VISION_NOTE,
            re.IGNORECASE,
        )
        is None
    ), "la NOTE SYSTÈME reste impersonnelle"
