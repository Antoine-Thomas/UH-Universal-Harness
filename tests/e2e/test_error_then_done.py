"""V3 — une erreur de flux suivie d'un `done` ne doit pas mentir.

Le flux peut envoyer `error` puis `done` (c'est écrit dans app.js:2948). La trame
`error` affiche la vraie raison ; le `done`, lui, réécrivait la bulle vide avec
« Le modèle n'a rien renvoyé. Réessayez, ou choisissez un autre modèle… ». Mesuré le
09/12 : deux bulles contradictoires dans le fil, la fausse au-dessus de la vraie.

Ce test canne le tour au niveau réseau (comme tests/e2e/test_p1_13_charts.py) :
c'est le seul moyen de produire exactement la séquence `error` -> `done` sans
attendre qu'un vrai fournisseur échoue.
"""

from __future__ import annotations

import json

import pytest

from .conftest import open_app

pytestmark = pytest.mark.e2e

PHRASE = "Ollama a refusé le tour : le modèle ne tient pas dans la mémoire vidéo."


def _frames() -> str:
    return (
        "event: open\ndata: {}\n\n"
        "event: error\ndata: " + json.dumps({"message": PHRASE}) + "\n\n"
        "event: done\ndata: {}\n\n"
    )


def test_an_error_frame_is_never_overwritten_by_the_empty_done_bubble(browser, make_server) -> None:
    server = make_server("home-v3")
    context, page = open_app(browser, server)
    page.route(
        "**/api/sessions/*/chat",
        lambda route: route.fulfill(
            status=200, headers={"Content-Type": "text/event-stream"}, body=_frames()
        ),
    )
    try:
        page.fill("#input", "quelle heure est-il ?")
        page.press("#input", "Enter")

        failed = page.locator("#messages .msg.failed")
        failed.first.wait_for(state="visible", timeout=20000)
        texts = [text.strip() for text in failed.all_inner_texts()]

        assert len(texts) == 1, f"une seule bulle en échec attendue, reçu : {texts}"
        assert PHRASE in texts[0], "la vraie raison doit rester affichée"
        assert "Le modèle n'a rien renvoyé" not in texts[0], "le `done` a réécrit la bulle d'erreur"
        assert "Le modèle n'a rien renvoyé" not in page.inner_text("#messages")
    finally:
        context.close()
