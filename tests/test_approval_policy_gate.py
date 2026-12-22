"""a2 — la porte de politique, côté UH : aucun nonce sans politique vérifiable.

Mesure du 04/12 (matrice de compatibilité, combinaison B) : un UH récent parlant à un
UHB d'avant P0-1 obtenait un nonce que le serveur ne vérifiait pas. Rien dans UH ne
lisait la politique d'approbation, et l'interface pouvait donc promettre « approuvé
pour ce code » alors que le serveur ne comparait rien. La combinaison était silencieuse.

Depuis le 06/12, UHB publie `approval_policy` **à côté** de `contract` dans
`GET /status` (``uhb/entrypoints/panel.py:452``) — pas dans WIRE, pour qu'un changement
de politique ne soit pas une rupture de forme. La lire dans `contract` trouverait donc
toujours « absente ».

Ce que la porte fixe :

* la politique est **relue à chaque émission de nonce** (un GET), jamais supposée d'un
  `/status` lu plus tôt ;
* refus si le GET échoue, si la clé manque, si la valeur n'est pas un entier (un
  booléen n'est pas une version, ``isinstance(True, int)`` est vrai en Python) ou si
  elle est < APPROVAL_POLICY ;
* la phrase rendue au modèle est **fixe** et vient de ``_REFUSAL_PHRASES`` : ni chemin,
  ni variable d'environnement — le détail va au journal ;
* un refus n'envoie **aucune** demande de nonce : c'est un refus, pas un essai.
"""

from __future__ import annotations

import json

import httpx
from conftest import APPROVAL_POLICY_ABSENT, uhb_status

from uh import contract as uh_contract
from uh.toolsets.uhb import Uhbtoolset

URL = "http://127.0.0.1:8101"


class _FakeUHB:
    """Un UHB scriptable : un /status, un /tools/approvals, et deux témoins.

    ``gets`` et ``posts`` sont les témoins du test : un refus qui laisserait partir la
    demande de nonce ne serait pas un refus, et « relue à chaque émission » se prouve
    en comptant les GET.
    """

    def __init__(
        self,
        status: dict,
        *,
        status_code: int = 200,
        unreachable: bool = False,
    ) -> None:
        self.status = status
        self.status_code = status_code
        self.unreachable = unreachable
        self.gets: list[str] = []
        self.posts: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            self.gets.append(request.url.path)
            if self.unreachable:
                raise httpx.ConnectError("connection refused", request=request)
            return httpx.Response(self.status_code, json=self.status)
        self.posts.append(json.loads(request.content or b"{}"))
        return httpx.Response(200, json={"approval_id": "nonce-1", "tool": "execute_code"})

    def toolset(self) -> Uhbtoolset:
        return Uhbtoolset(
            URL, timeout=0.2, client=httpx.Client(transport=httpx.MockTransport(self.handler))
        )


# --------------------------------------------------------------------------- #
# la lecture de la politique
# --------------------------------------------------------------------------- #
def test_the_reader_refuses_a_boolean_a_string_and_a_missing_key() -> None:
    assert uh_contract.approval_policy({"approval_policy": True}) is None
    assert uh_contract.approval_policy({"approval_policy": "1"}) is None
    assert uh_contract.approval_policy({"approval_policy": None}) is None
    assert uh_contract.approval_policy({}) is None
    assert uh_contract.approval_policy({"approval_policy": 1}) == 1


def test_the_reader_looks_beside_contract_not_inside_it() -> None:
    """La clé est hors de WIRE : la chercher dans `contract` serait toujours absent."""
    inside = {"contract": {"name": "uh-uhb", "version": 1, "approval_policy": 1}}

    assert uh_contract.approval_policy(inside) is None
    assert uh_contract.approval_policy(uhb_status()) == uh_contract.APPROVAL_POLICY


# --------------------------------------------------------------------------- #
# les cinq comportements de la porte
# --------------------------------------------------------------------------- #
def test_an_absent_policy_refuses_and_sends_no_mint_request() -> None:
    fake = _FakeUHB(uhb_status(approval_policy=APPROVAL_POLICY_ABSENT))
    tools = fake.toolset()

    assert tools._mint_approval({"code": "print(1)"}) is None
    assert fake.posts == [], "un refus n'est pas un essai"
    assert "approval_policy" in tools._approval_error


def test_a_policy_below_the_one_uh_speaks_is_refused() -> None:
    fake = _FakeUHB(uhb_status(approval_policy=0))
    tools = fake.toolset()

    assert tools._mint_approval({"code": "print(1)"}) is None
    assert fake.posts == []
    assert "approval_policy_missing" in tools._approval_error


def test_a_boolean_policy_is_not_a_version() -> None:
    fake = _FakeUHB(uhb_status(approval_policy=True))
    tools = fake.toolset()

    assert tools._mint_approval({"code": "print(1)"}) is None
    assert fake.posts == []


def test_an_unreadable_status_refuses_and_sends_no_mint_request() -> None:
    fake = _FakeUHB(uhb_status(), status_code=503)
    tools = fake.toolset()

    assert tools._mint_approval({"code": "print(1)"}) is None
    assert fake.posts == []
    assert "approval_policy_unverified" in tools._approval_error


def test_an_unreachable_uhb_refuses_before_any_mint() -> None:
    fake = _FakeUHB(uhb_status(), unreachable=True)
    tools = fake.toolset()

    assert tools._mint_approval({"code": "print(1)"}) is None
    assert fake.posts == []
    assert "approval_policy_unverified" in tools._approval_error


def test_the_published_policy_lets_the_mint_through() -> None:
    fake = _FakeUHB(uhb_status(approval_policy=uh_contract.APPROVAL_POLICY))
    tools = fake.toolset()

    assert tools._mint_approval({"code": "print(1)"}) == "nonce-1"
    assert fake.posts == [{"tool": "execute_code", "params": {"code": "print(1)"}}]
    assert tools._approval_error == ""


def test_a_newer_policy_is_accepted() -> None:
    """Politique 3 : UHB est devant UH, et c'est le serveur qui reste l'autorité.

    `>=` est un choix, pas un oubli. Une politique supérieure dit qu'UHB vérifie au
    moins ce que la version courante vérifiait ; si une version future changeait ce
    que couvre l'empreinte, c'est UHB qui refuserait l'exécution — UH n'a pas à
    deviner à la place du serveur, il doit seulement refuser ce qu'il ne sait pas lire.
    """
    fake = _FakeUHB(uhb_status(approval_policy=uh_contract.APPROVAL_POLICY + 1))
    tools = fake.toolset()

    assert tools._mint_approval({"code": "print(1)"}) == "nonce-1"
    assert fake.posts != []


def test_the_policy_is_read_at_every_mint_not_cached() -> None:
    """Un /status lu une fois ne dit rien du serveur qui répond maintenant."""
    fake = _FakeUHB(uhb_status())
    tools = fake.toolset()

    assert tools._mint_approval({"code": "print(1)"}) == "nonce-1"
    assert tools._mint_approval({"code": "print(2)"}) == "nonce-1"

    assert fake.gets.count("/status") == 2, "une lecture par émission"


def test_the_refusal_phrase_carries_no_path_and_no_environment_name() -> None:
    """La phrase va au modèle : ni chemin, ni nom de variable, comme #119.

    Le détail (quel statut, quelle valeur) part au journal, jamais dans le texte que
    UH relaie. C'est la même règle que la table de phrases d'UHB, appliquée à un refus
    que UH produit lui-même.
    """
    missing = _FakeUHB(uhb_status(approval_policy=APPROVAL_POLICY_ABSENT)).toolset()
    unread = _FakeUHB(uhb_status(), status_code=503).toolset()

    assert missing._mint_approval({"code": "print(1)"}) is None
    assert unread._mint_approval({"code": "print(1)"}) is None

    phrases = missing._approval_error + "\n" + unread._approval_error
    for secret in ("C:\\", "/status", "UH_UHB", "UHB_OPERATOR", "operator-token", ".uhb"):
        assert secret not in phrases, (secret, phrases)
