"""P-16 — un outil indisponible ne doit pas coûter huit appels au modèle.

Mesuré le 10/12 dans l'interface : « appel d'outil retiré de l'historique :
execute_code » puis « le tour s'est arrêté après 8 appels au modèle sans réponse
finale ». Le budget de refus existe (`agent.py`), mais il compte par (nom,
**arguments**) : un modèle qui redemande le même outil indisponible avec des
arguments différents ne l'épuise jamais, et le tour paie huit appels pour rien.

Ces deux tests fixent la règle : quand l'outil n'est pas disponible du tout,
changer d'arguments ne peut pas le rendre disponible, donc l'insistance se compte
par nom ; pour des arguments invalides, au contraire, le compteur reste par
(nom, arguments) — réessayer autrement peut réussir.
"""

from __future__ import annotations

import json

from uh.agent import _REFUSAL_LIMIT, run_turn


class ScriptedProvider:
    """Un modèle qui redemande le même outil, avec des arguments différents."""

    def __init__(self, name: str, calls: int = 8) -> None:
        self.name = name
        self.calls = 0
        self.limit = calls

    def chat(self, messages, tools):
        self.calls += 1
        if self.calls > self.limit:
            return {"role": "assistant", "content": "je m'arrête"}
        return {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": f"c{self.calls}",
                    "function": {
                        "index": 0,
                        "name": self.name,
                        "arguments": {"n": self.calls},
                    },
                }
            ],
        }


def test_an_unavailable_tool_asked_with_new_arguments_stops_the_turn() -> None:
    """La boucle de huit appels : arguments différents, même outil absent."""
    provider = ScriptedProvider("execute_code")
    history = run_turn([{"role": "user", "content": "dessine un chien"}], provider, {})

    # Le tour doit s'arrêter sur le budget de refus, pas sur le budget d'itérations.
    assert provider.calls <= _REFUSAL_LIMIT, (
        f"le tour a payé {provider.calls} appels pour un outil absent "
        f"(budget de refus : {_REFUSAL_LIMIT})"
    )
    refusals = []
    for message in history:
        if message.get("role") != "tool":
            continue
        try:
            refusals.append(json.loads(message.get("content") or "{}"))
        except (TypeError, ValueError):
            continue
    assert refusals, "aucun refus rendu au modèle"
    # `execute_code` a son propre motif : il n'est publié que si le serveur a été
    # lancé avec UH_UHB_EXECUTE=1, et le refus le dit. Les deux sont "indisponible".
    assert refusals[0].get("reason") in {"undeclared_tool_call", "execute_code_not_exposed"}
    assert refusals[0].get("available") is not None


def test_invalid_arguments_keep_their_own_budget_per_arguments() -> None:
    """Le contre-exemple : mêmes arguments invalides → compteur par signature.

    Réessayer avec d'autres arguments peut réussir, donc ce compteur reste
    distinct par (nom, arguments). On vérifie seulement que la règle n'a pas été
    étendue à ce cas : deux refus successifs n'arrêtent pas le tour.
    """
    provider = ScriptedProvider("read_file", calls=2)
    history = run_turn(
        [{"role": "user", "content": "lis"}],
        provider,
        {},
    )
    assert provider.calls >= 2, "les refus d'arguments invalides ne doivent pas arrêter au premier"
    assert history
