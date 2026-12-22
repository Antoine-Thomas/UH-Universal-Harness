"""Fenêtres détachées : titres français, contenu rechargé, panneaux récupérables.

Trois défauts mesurés dans `app.js` avant le lot UX 2B-2 :

- les titres de fenêtres détachées restaient en anglais et l'onglet
  « Fournisseurs » s'appelait « Clé API » une fois détaché ;
- un panneau restauré après rechargement (keys, models, local) revenait vide :
  `restorePanes()` ne rechargeait que cinq consoles, à la main ;
- un rectangle hors écran et une entrée morte (« providers ») survivaient dans
  `uh.panes.v1`, et `#pane-detach` s'offrait sur les onglets sans titre.

    pytest -o addopts="" -m e2e tests/e2e/test_pane_restore.py -q
"""

from __future__ import annotations

import json

import pytest

from .conftest import Server, open_app

pytestmark = pytest.mark.e2e


def _pane_layout(page) -> dict:
    raw = page.evaluate("window.localStorage.getItem('uh.panes.v1')")
    return json.loads(raw) if raw else {}


def test_detaching_the_fournisseurs_tab_uses_its_french_title(browser, server: Server) -> None:
    context, page = open_app(browser, server)
    try:
        page.click("#pane-detach")
        page.wait_for_selector('.pane-window[data-view="keys"]', timeout=10000)
        title = page.inner_text('.pane-window[data-view="keys"] .pane-head strong')
        assert title == "Fournisseurs", f"titre de fenêtre détachée : {title!r}"
        assert page.locator('.pane-window[data-view="keys"] #keys-view').count() == 1
        assert page.locator('.pane-window[data-view="providers"]').count() == 0
    finally:
        context.close()


def test_a_restored_models_window_is_clamped_reloaded_and_dead_entries_dropped(
    browser, server: Server
) -> None:
    context, page = open_app(browser, server)
    try:
        layout = {
            "providers": {"left": 10, "top": 10, "width": 320, "height": 220},
            "models": {"left": 5000, "top": -900, "width": 420, "height": 360},
        }
        page.evaluate(
            "layout => window.localStorage.setItem('uh.panes.v1', JSON.stringify(layout))",
            layout,
        )
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector('.pane-window[data-view="models"]', timeout=15000)
        assert page.locator('.pane-window[data-view="providers"]').count() == 0
        title = page.inner_text('.pane-window[data-view="models"] .pane-head strong')
        assert title == "Modèles"

        box = page.locator('.pane-window[data-view="models"]').bounding_box()
        size = page.evaluate("() => ({w: window.innerWidth, h: window.innerHeight})")
        assert box is not None
        assert box["x"] >= 0 and box["y"] >= 0, f"fenêtre restaurée hors écran : {box}"
        assert box["x"] + box["width"] <= size["w"] and box["y"] + box["height"] <= size["h"], box

        # Le contenu de l'onglet est revenu : la carte matérielle n'est remplie que
        # par loadCapabilities(), appelé par le même chargeur partagé que l'onglet.
        page.wait_for_selector(
            '.pane-window[data-view="models"] #hardware-card .hardware-sentence', timeout=15000
        )

        stored = _pane_layout(page)
        assert "providers" not in stored, f"entrée morte conservée : {stored}"
        assert set(stored) == {"models"}
        assert stored["models"]["left"] == int(box["x"])
    finally:
        context.close()


def test_the_detach_button_is_disabled_for_a_tab_without_a_pane_title(
    browser, server: Server
) -> None:
    context, page = open_app(browser, server)
    try:
        page.click("#group-decision")
        page.click("#tab-role")
        assert page.is_disabled("#pane-detach")
        title = page.get_attribute("#pane-detach", "title") or ""
        assert "ne peut pas être détaché" in title, title

        # Retour sur un onglet détachable : le bouton redevient actif.
        page.click("#group-models")
        page.click("#tab-models")
        assert page.is_enabled("#pane-detach")
        assert "Détacher" in (page.get_attribute("#pane-detach", "title") or "")
    finally:
        context.close()
