"""Le tour échoué doit dire POURQUOI, pas le nom de la classe.

Mesuré sur la session `20261119-1210-5c05` : quatre messages stockés disent
« le modèle n'a pas répondu (ProviderError) », alors que le journal, lui, porte
trois causes différentes (trois 400 `reasoning_content` côté DeepSeek, un refus
d'appel d'outil côté OmniRoute). La phrase affichée et RELUE après rechargement
efface donc la seule information utile.

`ProviderError.reason` existe déjà : « 429 rate limit », « timeout »,
« 400 bad request: <hint> ». C'est lui qui doit remplacer `type(exc).__name__`.

Ces tests sont ROUGES sur `origin/main`.
"""

from __future__ import annotations

from pathlib import Path

from uh import config as uh_config
from uh import console
from uh.providers import ProviderError
from uh.store import Store


class FailingProvider:
    """Un fournisseur qui échoue, avec la raison classée que UH sait déjà produire."""

    def __init__(self, error: ProviderError) -> None:
        self.error = error
        self.calls = 0

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        self.calls += 1
        raise self.error


def _stored_system_messages(tmp_path: Path, error: ProviderError) -> list[str]:
    monkeypatch_home = tmp_path / "home"
    monkeypatch_home.mkdir(parents=True, exist_ok=True)
    import os

    os.environ["UH_HOME"] = str(monkeypatch_home)
    store = Store(tmp_path / "uh.db")
    provider = FailingProvider(error)
    session = console.ChatSession(
        provider_factory=lambda kind, model: provider,
        provider_kind="stub",
        chain=[("stub", provider)],
        model="stub:1b",
        toolsets={},
        workspace=tmp_path,
        cfg=uh_config.load(),
        stream=False,
        store=store,
        max_iterations=1,
    )
    session.run_text("quelle heure est-il ?")
    stored = store.get_messages(session.session_id)
    return [
        str(message.get("content") or "") for message in stored if message.get("role") == "system"
    ]


def test_a_rate_limited_turn_says_429_not_the_class_name(tmp_path: Path) -> None:
    """Le cas de la capture : la raison existe, elle n'est simplement pas écrite."""
    error = ProviderError("HTTP 429 from the gateway", status=429, hint="rate limit")
    assert error.reason.startswith("429"), "reason porte déjà la raison classée"

    sentences = _stored_system_messages(tmp_path, error)

    assert sentences, "le tour échoué doit laisser une phrase enregistrée"
    joined = " ".join(sentences)
    assert "429" in joined, f"la cause manque dans la phrase stockée : {joined!r}"
    assert "ProviderError" not in joined, f"la classe s'affiche encore : {joined!r}"


def test_a_timeout_turn_says_timeout_not_the_class_name(tmp_path: Path) -> None:
    """Un échec réseau n'a pas de statut : `reason` vaut alors `timeout`."""
    error = ProviderError("cannot reach the provider", kind="timeout")
    sentences = _stored_system_messages(tmp_path, error)
    joined = " ".join(sentences)
    assert "timeout" in joined.lower(), f"la cause manque : {joined!r}"
    assert "ProviderError" not in joined


def test_the_stored_sentence_never_leaks_a_key_or_a_path(tmp_path: Path) -> None:
    """`reason` est une clause classée : ni clé, ni chemin, même si le message en porte."""
    error = ProviderError(
        "Bearer sk-FAKE1234567890 refused for C:\\Users\\searc\\.uh\\keys.toml",
        status=401,
        hint="clé refusée",
    )
    sentences = _stored_system_messages(tmp_path, error)
    joined = " ".join(sentences)
    for forbidden in ("sk-FAKE", "Bearer", "Users", "keys.toml"):
        assert forbidden not in joined, f"{forbidden!r} fuit dans la phrase stockée"
    assert "401" in joined
