"""Le bouton « Charger <tag> » : visible seulement sans .gguf, et il précharge.

Ce que ces tests mesurent, et rien d'autre :

* sans `.gguf` configuré (formulaire vide) mais avec Ollama qui répond et un tag
  local sélectionné, un bouton « Charger <tag> » apparaît — et « Démarrer le moteur
  local » reste **inactif**, parce qu'il ne démarre que llama-server ;
* le clic envoie `POST /api/engine/start` avec le tag du sélecteur, affiche
  « Chargement… » puis la durée mesurée, et ne rend jamais le bouton Démarrer actif ;
* avec un `.gguf` configuré, ce bouton n'existe pas : « Démarrer » reprend son rôle.

Le statut moteur est injecté (comme dans `test_engine_picker_ui.py`) : la CI n'a ni
GPU ni Ollama, et le rendu de ce panneau est précisément ce qu'on teste.
"""

from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.e2e

from .conftest import open_app  # noqa: E402
from .test_engine_picker_ui import SCAN, open_panel, status  # noqa: E402

TAG = "lfm3"

MODELS = {
    "choices": [{"id": TAG, "provider": "ollama", "local": True, "size": 1_100_000_000}],
    "current": {"id": TAG, "provider": "ollama", "local": True},
    "model": TAG,
    "provider": "ollama",
}


def mock_engine(page, payload: dict) -> None:
    page.route("**/api/machine/scan", lambda route: route.fulfill(status=200, json=SCAN))
    page.route("**/api/engine/status", lambda route: route.fulfill(status=200, json=payload))
    page.route("**/api/models", lambda route: route.fulfill(status=200, json=MODELS))


def select_tag(page) -> None:
    """Choisit le tag local **avant** d'ouvrir le panneau : le bouton se calcule au
    rendu, à partir de la valeur du sélecteur. Attendre une valeur précise ne marche
    pas, l'interface restaure le dernier choix mémorisé dans le navigateur."""
    page.wait_for_function(
        "() => Array.from(document.querySelectorAll('#model-select option'))"
        ".some(o => o.value.startsWith('ollama/'))",
        timeout=20000,
    )
    page.select_option("#model-select", f"ollama/{TAG}")
    page.wait_for_timeout(400)


def test_without_a_gguf_the_panel_offers_to_load_the_chosen_tag(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        mock_engine(page, status(False))
        select_tag(page)
        open_panel(page)

        section = page.locator("#machine-panel .engine-section")
        load = section.locator("button", has_text=f"Charger {TAG}")
        assert load.count() == 1, "aucun .gguf configuré : le préchargement est proposé"
        assert not load.first.is_disabled(), "il doit être utilisable tout de suite"
        assert section.locator("button", has_text="Démarrer le moteur local").is_disabled(), (
            "« Démarrer » reste réservé à llama-server"
        )
    finally:
        context.close()


def test_clicking_it_preloads_the_selected_tag(browser, server) -> None:
    context, page = open_app(browser, server)
    posts: list[str] = []
    try:
        mock_engine(page, status(False))

        def answer(route) -> None:
            posts.append(route.request.post_data or "")
            route.fulfill(
                status=200, json={"kind": "ollama", "model": TAG, "state": "already_up"}
            )

        page.route("**/api/engine/start", answer)
        select_tag(page)
        open_panel(page)

        section = page.locator("#machine-panel .engine-section")
        section.locator("button", has_text=f"Charger {TAG}").click()

        page.wait_for_function(
            "() => /chargé en [0-9.]+ s/.test(document.querySelector('#machine-panel').innerText)",
            timeout=30000,
        )
        assert posts, "aucun POST /api/engine/start n'est parti"
        assert json.loads(posts[-1]) == {"model": TAG, "provider": "ollama", "confirm": True}
        assert section.locator("button", has_text="Démarrer le moteur local").is_disabled(), (
            "le chargement ne déverrouille pas le moteur llama-server"
        )
    finally:
        context.close()


def test_with_a_configured_gguf_there_is_no_load_button(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        mock_engine(
            page, status(True, "C:/Models/llama/llama-server.exe", "C:/Models/x.gguf")
        )
        open_panel(page)
        page.wait_for_selector("#machine-panel .engine-section", timeout=20000)
        page.wait_for_timeout(800)

        section = page.locator("#machine-panel .engine-section")
        assert section.locator("button", has_text=f"Charger {TAG}").count() == 0
        assert not section.locator("button", has_text="Démarrer le moteur local").is_disabled()
    finally:
        context.close()
