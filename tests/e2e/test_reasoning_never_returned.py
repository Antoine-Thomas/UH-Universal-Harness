"""V2 — le raisonnement reste en base et ne sort pas par l'API.

Vrai serveur, vrai store : une session semée avec un ``reasoning_content`` est
relue par ``/api/sessions/{id}/messages``. Le texte du raisonnement ne doit pas
être dans la charge renvoyée — la page ne doit jamais recevoir un texte que
l'opérateur n'a pas vu — alors que le contenu visible, lui, reste intact.

Le rendu de la phrase nommée d'un 400 « reasoning_content » n'est **pas** prouvé
ici : le tour canné au niveau réseau n'a pas été pris en charge par le parseur de
la page, et un amont réel est hors de portée (un fournisseur ajouté par
``uh providers add`` n'entre pas dans la chaîne automatique, et l'URL de DeepSeek
n'est pas surchargeable par variable d'environnement). C'est un manque connu,
consigné dans le rapport, pas une couverture.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from .conftest import Server, open_app

pytestmark = pytest.mark.e2e

REASONING_TEXT = "je dois d'abord appeler get_date, puis répondre"


def _seed(home: Path) -> str:
    """Une session qui porte un raisonnement, dans le store du serveur."""
    from uh.store import Store

    with Store(home / "uh.db") as store:
        session_id = store.create_session(title="raisonnement")
        store.append_message(session_id, {"role": "user", "content": "quelle date ?"})
        store.append_message(
            session_id,
            {"role": "assistant", "content": "voilà", "reasoning_content": REASONING_TEXT},
        )
    return session_id


def test_the_api_never_returns_the_reasoning(browser, make_server) -> None:
    holder: dict[str, str] = {}

    def seed(home: Path) -> None:
        holder["session"] = _seed(home)

    server: Server = make_server("home-reasoning", seed=seed)
    context, page = open_app(browser, server)
    try:
        answer = page.request.get(
            f"{server.base}/api/sessions/{holder['session']}/messages?token={server.token}"
        )
        assert answer.ok, answer.text()
        payload = answer.text()
        assert REASONING_TEXT not in payload, "le raisonnement sort par l'API"
        assert "voilà" in payload, "le contenu visible, lui, doit rester"
    finally:
        context.close()
