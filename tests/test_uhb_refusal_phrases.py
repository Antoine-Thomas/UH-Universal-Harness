"""P0-3A côté UH : le détail du refus reste local, le modèle lit une phrase fixe.

Mesuré : le message de UHB pour `operator_token_not_configured` contient le chemin du
secret et les noms de variables d'environnement (« ~/.uhb/operator-token »,
« UHB_OPERATOR_TOKEN »). Utile dans la console de l'opérateur, interdit dans le contexte
du modèle tant que les outils de fichiers ne sont pas confinés (G21b).

Le contrat testé :

* un code venu du réseau est validé (`^[a-z_]{1,64}$`) avant d'être cherché ;
* un code connu rend une phrase fixe, qui ne contient ni chemin ni nom de variable ;
* un code inconnu, ou malformé, rend la phrase générique — jamais le texte de UHB ;
* le détail complet part au journal, une fois, pour l'opérateur ;
* un refus de *mode* (sans code) garde son message : c'est un fait sur le profil, pas
  un secret, et `reason: mode_forbidden` en dépend.
"""

from __future__ import annotations

import logging
import re

import httpx
import pytest

from uh.toolsets import uhb as toolset


def refusal(code: str, message: str, status: int = 403) -> httpx.Response:
    return httpx.Response(
        status,
        json={"error": {"message": message, "type": "forbidden", "code": code}},
    )


LEAKY = (
    "no operator secret is configured: UHB_OPERATOR_TOKEN is unset and "
    "/home/op/.uhb/operator-token does not exist. Create it with: python -c ..."
)


def test_the_operator_hint_never_reaches_the_model() -> None:
    sentence = toolset._refusal_because(refusal("operator_token_not_configured", LEAKY))

    for secret in ("operator-token", "UHB_OPERATOR_TOKEN", ".uhb", "/home/op"):
        assert secret not in sentence, (secret, sentence)
    assert sentence.startswith("operator_token_not_configured: ")
    assert sentence.endswith(toolset._REFUSAL_PHRASES["operator_token_not_configured"])


def test_the_detail_is_kept_for_the_operator(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="uh.uhb"):
        toolset._refusal_because(refusal("operator_token_not_configured", LEAKY))

    written = "\n".join(record.getMessage() for record in caplog.records)
    assert "operator-token" in written, "le détail doit rester consultable localement"
    assert "UHB_OPERATOR_TOKEN" in written


def test_an_unknown_code_gets_the_generic_phrase() -> None:
    sentence = toolset._refusal_because(refusal("some_future_refusal", LEAKY))

    assert sentence.endswith(toolset._REFUSAL_UNKNOWN)
    assert "operator-token" not in sentence


def test_a_malformed_code_is_never_looked_up() -> None:
    """Le code vient du réseau : ni majuscules, ni espaces, ni saut de ligne."""
    sentence = toolset._refusal_because(refusal("OPERATOR_TOKEN\nX", LEAKY))

    assert sentence == toolset._REFUSAL_UNKNOWN, "un code malformé ne s'affiche pas"
    assert "operator-token" not in sentence
    assert "OPERATOR" not in sentence


def test_the_tool_result_carries_the_fixed_phrase() -> None:
    """Le chemin qui compte : ``_failure`` alimente le résultat d'outil lu par le modèle."""
    payload = toolset._failure(refusal("operator_token_invalid", LEAKY))

    assert payload["type"] == "forbidden"
    assert payload["error"] == (
        "operator_token_invalid: " + toolset._REFUSAL_PHRASES["operator_token_invalid"]
    )
    assert "operator-token" not in payload["error"]


def test_a_mode_refusal_keeps_its_message() -> None:
    """Non-régression : sans code, le message de UHB reste la seule information utile."""
    response = httpx.Response(
        403, json={"error": {"message": "mode chat has no tool execute_code", "type": "forbidden"}}
    )

    payload = toolset._failure(response)

    assert "has no tool" in payload["error"]
    assert payload["reason"] == "mode_forbidden"


#: Les cinq codes du lot G54-A+C, traduits ici AVANT que UHB ne les émette. Sans cette
#: table, le jour de la livraison UHB le modèle lirait « code inconnu » — le lot serait
#: correct côté serveur et muet côté interface.
G54_CODES = (
    "canonical_payload_drift",
    "target_state_changed",
    "target_unreadable",
    "target_outside_workspace",
    "approval_capacity",
)


@pytest.mark.parametrize("code", G54_CODES)
def test_the_g54_codes_are_translated_not_unknown(code: str) -> None:
    phrase = toolset._REFUSAL_PHRASES.get(code)

    assert phrase, f"{code} n'a pas de phrase fixe"
    sentence = toolset._refusal_because(refusal(code, LEAKY))
    assert sentence == f"{code}: {phrase}"
    assert toolset._REFUSAL_UNKNOWN not in sentence


@pytest.mark.parametrize("code", G54_CODES)
def test_no_g54_phrase_carries_a_hash_a_path_or_a_variable(code: str) -> None:
    """Même règle que #119 : ni empreinte, ni chemin, ni nom de variable dans le texte lu."""
    sentence = toolset._refusal_because(refusal(code, LEAKY))

    for forbidden in ("sha256", "C:\\", "/home", ".uhb", "UHB_OPERATOR_TOKEN", "operator-token"):
        assert forbidden not in sentence, (code, forbidden, sentence)
    assert not re.search(r"[0-9a-f]{12,}", sentence), sentence
