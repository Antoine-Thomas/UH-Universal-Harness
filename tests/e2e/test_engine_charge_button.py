"""Le bouton « Charger <tag> » : visible seulement sans .gguf, et il précharge.

Rien n'est simulé dans la page : le serveur UH démarre avec `UH_OLLAMA_URL` pointé
sur un Ollama factice (`fake_ollama`), qui expose un vrai tag. Le sélecteur se peuple
donc par le chemin normal (`GET /api/tags` côté serveur), et le panneau Machine se
rend sans qu'on fabrique `/api/models` — c'est précisément ce qui cassait avant.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e

from .conftest import open_app  # noqa: E402

TAG = "lfm3"


def open_panel(page) -> None:
    if page.eval_on_selector("#providers-panel", "el => el.classList.contains('collapsed')"):
        page.click("#providers-open")
    page.wait_for_timeout(200)
    page.click("#group-models")
    page.wait_for_timeout(150)
    page.click("#tab-machine")
    page.wait_for_selector("#machine-panel .engine-section", timeout=20000)


def select_tag(page) -> None:
    """Choisit le tag local — après avoir déplié la liste.

    Mesuré en une requête (`GET /api/models` -> `('lfm3','ollama',True)`) : le modèle
    est bien exposé par le serveur. S'il n'apparaît pas dans le sélecteur, c'est
    `renderModels` qui masque tout sauf le modèle courant tant que « Avancé » est
    replié (`advanced || choice.id === current.id`). On déplie donc, comme le ferait
    un utilisateur qui cherche un autre modèle.
    """
    page.click("#model-advanced")
    page.wait_for_timeout(300)
    page.wait_for_function(
        "() => Array.from(document.querySelectorAll('#model-select option'))"
        ".some(o => o.value.startsWith('ollama/'))",
        timeout=20000,
    )
    page.select_option("#model-select", f"ollama/{TAG}")
    page.wait_for_timeout(600)


def test_without_a_gguf_the_panel_offers_to_load_the_chosen_tag(browser, make_server, fake_ollama) -> None:
    server = make_server(extra_env={"UH_OLLAMA_URL": fake_ollama.url})
    context, page = open_app(browser, server)
    try:
        select_tag(page)
        open_panel(page)

        section = page.locator("#machine-panel .engine-section")
        load = section.locator("button", has_text=f"Charger {TAG}")
        assert load.count() == 1, "aucun .gguf configuré : le préchargement est proposé"
        assert not load.first.is_disabled()
        assert section.locator("button", has_text="Démarrer le moteur local").is_disabled(), (
            "« Démarrer » reste réservé à llama-server"
        )
    finally:
        context.close()


def test_clicking_it_preloads_the_selected_tag(browser, make_server, fake_ollama) -> None:
    server = make_server(extra_env={"UH_OLLAMA_URL": fake_ollama.url})
    context, page = open_app(browser, server)
    try:
        select_tag(page)
        open_panel(page)

        section = page.locator("#machine-panel .engine-section")
        section.locator("button", has_text=f"Charger {TAG}").click()

        page.wait_for_function(
            "() => /chargé en [0-9.]+ s/.test(document.querySelector('#machine-panel').innerText)",
            timeout=60000,
        )
        assert fake_ollama.loads, "aucun chargement n'a été demandé à Ollama"
        assert fake_ollama.loads[-1].get("model") == TAG, fake_ollama.loads[-1]
        assert section.locator("button", has_text="Démarrer le moteur local").is_disabled(), (
            "le chargement ne déverrouille pas le moteur llama-server"
        )
    finally:
        context.close()
