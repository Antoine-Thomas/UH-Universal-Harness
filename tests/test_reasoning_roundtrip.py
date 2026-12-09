"""BUG A, suite — les autres fournisseurs et la vraie boucle d'outils.

Deux manques du premier lot, pointés en relecture :

* le test d'étanchéité n'appelait que ``request_messages`` avec sa valeur par défaut :
  il ne prouvait rien sur OmniRouter, Cloudflare ni Hugging Face. Ici les trois
  classes sont instanciées et interrogées contre le faux serveur, et le corps
  réellement reçu est relu.
* aucun test ne passait par ``run_turn`` avec un vrai ``Store`` : une régression
  future dans la boucle (ou dans ``_as_assistant_message``) serait silencieuse,
  puisque l'API réelle ne punit pas toujours l'oubli (mesuré le 08/12 : 11 appels,
  aucun 400).

Le faux serveur applique la règle **documentée** ; l'API réelle ne l'a pas appliquée
sur ces 11 appels. Un test vert ici prouve la conformité au document, pas le
comportement de l'API.
"""

from __future__ import annotations

from typing import Any, Dict, List

import pytest
from fake_reasoning_server import REASONING, REQUESTS, TOOL, FakeReasoningServer

from uh.agent import run_turn
from uh.providers import ProviderError
from uh.providers.cloudflare import CloudflareProvider
from uh.providers.deepseek import DeepSeekProvider
from uh.providers.huggingface import HuggingFaceProvider
from uh.providers.omnirouter import OmniRouterProvider
from uh.store import Store

REASONING_TEXT = "réflexion privée : appeler get_date"


@pytest.fixture()
def fake():
    with FakeReasoningServer() as server:
        yield server


class ClockToolset:
    """Un outil ``get_date`` qui ne touche à rien — le faux serveur propose celui-là."""

    name = "clock"
    tools = [TOOL]
    calls: List[Dict[str, Any]] = []

    def call(self, name: str, args: dict) -> dict:
        ClockToolset.calls.append({"name": name, "args": args})
        return {"date": "2026-12-09"}


def _provider(fake: FakeReasoningServer) -> DeepSeekProvider:
    return DeepSeekProvider(
        model="deepseek-flash",
        api_key="test-key-not-a-credential",
        base_url=fake.base_url,
        timeout=10.0,
    )


def _history_with_reasoning() -> list[dict]:
    return [
        {"role": "user", "content": "quelle date ?"},
        {"role": "assistant", "content": "voilà", "reasoning_content": REASONING_TEXT},
        {"role": "user", "content": "encore"},
    ]


def _omni_family(fake: FakeReasoningServer) -> list[tuple[str, Any]]:
    """Les trois héritiers d'OmniRouterProvider, pointés sur le faux serveur."""
    router = OmniRouterProvider(
        model="auto/best-free", base_url=fake.base_url, api_key="test-key", timeout=10.0
    )
    cloudflare = CloudflareProvider(model="x", account_id="acc", api_token="test-key", timeout=10.0)
    # Cloudflare calcule son URL depuis le compte : on la remplace après coup, le
    # but est de lire le corps envoyé, pas de joindre Cloudflare.
    cloudflare.base_url = fake.base_url
    hugging = HuggingFaceProvider(
        model="x", base_url=fake.base_url, api_key="test-key", timeout=10.0
    )
    return [("omnirouter", router), ("cloudflare", cloudflare), ("huggingface", hugging)]


@pytest.mark.parametrize("label", ["omnirouter", "cloudflare", "huggingface"])
def test_the_inheritors_never_send_a_field_they_do_not_know(
    fake: FakeReasoningServer, label: str
) -> None:
    """OmniRouter, Cloudflare et Hugging Face reçoivent le même historique.

    Le raisonnement ne doit pas partir : ces trois-là ne le déclarent pas
    (``supports_reasoning_replay`` reste faux), et un champ inconnu est une requête
    qu'un amont peut refuser.
    """
    providers = dict((name, obj) for name, obj in _omni_family(fake))
    provider = providers[label]

    with pytest.raises(ProviderError):
        # Le faux serveur applique la règle documentée : sans le champ, il répond 400.
        # C'est la preuve que la requête est partie sans lui.
        provider.chat(_history_with_reasoning(), [TOOL])

    sent = REQUESTS[-1]["messages"]
    assert all("reasoning_content" not in m for m in sent), (
        f"{label} a envoyé un champ qu'il ne connaît pas : {sent}"
    )


def test_the_loop_replays_the_reasoning_on_the_next_request(
    fake: FakeReasoningServer, tmp_path
) -> None:
    """Deux itérations du même tour : la seconde requête porte le raisonnement.

    C'est le point que la relecture du code avait écarté à la main (copie du dict
    dans ``_as_assistant_message``). Le test le fige.
    """
    ClockToolset.calls = []
    provider = _provider(fake)

    run_turn(
        [{"role": "user", "content": "quelle date ?"}],
        provider,
        {"clock": ClockToolset()},
        max_iterations=3,
    )

    assert ClockToolset.calls, "l'outil proposé par le faux serveur doit être exécuté"
    assert len(REQUESTS) >= 2, "la boucle doit avoir fait au moins deux requêtes"
    second = [m for m in REQUESTS[-1]["messages"] if m.get("role") == "assistant"]
    assert second and second[0].get("reasoning_content") == REASONING, (
        "la seconde requête du tour a perdu le raisonnement"
    )


def test_a_rebuilt_history_still_replays_the_reasoning(fake: FakeReasoningServer, tmp_path) -> None:
    """Ce que le Store rend doit encore porter le raisonnement après rechargement."""
    ClockToolset.calls = []
    provider = _provider(fake)

    with Store(tmp_path / "uh.db") as store:
        session_id = store.create_session(title="reprise")
        history = store.get_messages(session_id) or []
        history.append({"role": "user", "content": "quelle date ?"})
        store.append_message(session_id, history[-1])

        produced = run_turn(history, provider, {"clock": ClockToolset()}, max_iterations=3)
        for message in produced[len(history) :]:
            store.append_message(session_id, message)
        reloaded = store.get_messages(session_id)

    assistant = [m for m in reloaded if m.get("role") == "assistant"]
    assert assistant, "la session doit contenir la réponse du modèle"
    assert any(m.get("reasoning_content") == REASONING for m in assistant), (
        "le raisonnement n'a pas survécu au rechargement"
    )
    final = assistant[-1]
    assert final.get("content") == "ok", "le texte affiché reste le contenu, seul"

    # Deuxième tour, historique reconstruit depuis SQLite : le champ doit repartir.
    with Store(tmp_path / "uh.db") as store:
        again = store.get_messages(session_id)
    again.append({"role": "user", "content": "et encore"})
    run_turn(again, provider, {"clock": ClockToolset()}, max_iterations=1)

    sent = [m for m in REQUESTS[-1]["messages"] if m.get("role") == "assistant"]
    assert sent and sent[0].get("reasoning_content") == REASONING, (
        "un historique relu depuis le Store a perdu le raisonnement"
    )
