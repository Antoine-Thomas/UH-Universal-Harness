"""Le suivi d'un téléchargement de modèle, prouvé à l'écran (P2-9, remarque Codex).

Un clic lançait le téléchargement et n'affichait qu'une URL de suivi : l'utilisateur
ne savait ni si ça avançait, ni si c'était fini, ni si ça avait échoué. Ces trois
tests passent par l'entrée réelle — le bouton du panneau, dans le navigateur — avec
les réponses de UHB simulées, et vérifient que l'écran atteint un état final.

La page ne doit lever **aucune** erreur JavaScript non attrapée : chacune de ces
vérifications est répétée en fin de test sur l'événement `pageerror`.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e

from .conftest import open_app  # noqa: E402

SCAN = {
    "profile": {
        "os": "Windows",
        "arch": "AMD64",
        "python": "3.10.0",
        "cpu": {"model": "test", "cores": 16},
        "ram": {"total_gb": 63.9, "free_gb": 38.4, "source": "test"},
        "disk": {"home_free_gb": 800.0},
        "gpu": {
            "vendor": "nvidia",
            "name": "NVIDIA GeForce RTX 3070 Ti",
            "vram_total_gb": 8.0,
            "vram_free_gb": 6.05,
            "source": "nvidia-smi",
        },
        "unknown": [],
    },
    "catalog": {"version": "1", "updated": "2026-11-27", "count": 2},
    "entry": {
        "id": "qwen2.5:7b",
        "mode": "vram",
        "warning": None,
        "default_checked": True,
        "verified": True,
        "license": "Apache-2.0",
        "file_gb": 4.7,
        "needs": {"vram_gb": 5.7, "ram_gb": 0.0, "disk_gb": 4.7},
    },
    "alternatives": [],
    "reasons": ["6.05 Go de VRAM libres : qwen2.5:7b tient avec la marge de 0.8 Go"],
}


def open_panel(page) -> None:
    if page.eval_on_selector("#providers-panel", "el => el.classList.contains('collapsed')"):
        page.click("#providers-open")
    page.wait_for_timeout(200)
    page.click("#group-models")
    page.wait_for_timeout(150)
    page.click("#tab-machine")


def prepare(page, statuses: list[dict]):
    """Scanne, accepte le téléchargement, puis sert `statuses` dans l'ordre."""
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    calls: list[str] = []

    page.route("**/api/machine/scan", lambda route: route.fulfill(status=200, json=SCAN))
    page.route(
        "**/api/machine/pull",
        lambda route: route.fulfill(status=202, json={"started": True, "id": "run-1"}),
    )

    def status_route(route):
        calls.append(route.request.url)
        index = min(len(calls) - 1, len(statuses) - 1)
        route.fulfill(status=200, json=statuses[index])

    page.route("**/api/machine/pull/run-1", status_route)
    open_panel(page)
    page.wait_for_selector(
        "#machine-panel .machine-entry button[data-machine-download]", timeout=20000
    )
    page.click(
        '#machine-panel .machine-entry[data-entry-id="qwen2.5:7b"] button[data-machine-download]'
    )
    return errors, calls


def test_a_download_shows_progress_then_success(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        errors, calls = prepare(
            page,
            [
                {"id": "run-1", "state": "downloading", "completed": 500, "total": 1000},
                {"id": "run-1", "state": "done", "result": {"status": "success"}},
            ],
        )
        progress = page.locator("#machine-panel .machine-progress")
        progress.wait_for(timeout=20000)
        assert "Préparation" in progress.inner_text() or "en cours" in progress.inner_text()

        page.wait_for_function(
            "() => document.querySelector('#machine-panel .machine-progress')"
            ".textContent.includes('terminé')",
            timeout=20000,
        )
        assert "terminé" in progress.inner_text()
        button = page.locator(
            '#machine-panel .machine-entry[data-entry-id="qwen2.5:7b"] button[data-machine-download]'
        )
        assert button.inner_text() == "Téléchargé"
        assert button.is_enabled(), "le bouton doit être réarmé : un modèle se télécharge à nouveau"
        assert len(calls) >= 2
        assert not errors, f"erreur JavaScript dans la page : {errors}"
    finally:
        context.close()


def test_a_failed_download_says_why_and_rearms_the_button(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        errors, _calls = prepare(
            page,
            [
                {"id": "run-1", "state": "starting"},
                {"id": "run-1", "state": "failed", "error": "espace disque insuffisant"},
            ],
        )
        page.wait_for_function(
            "() => { const el = document.querySelector('#machine-panel .machine-progress');"
            " return el && el.textContent.includes('échoué'); }",
            timeout=20000,
        )
        text = page.locator("#machine-panel .machine-progress").inner_text()
        assert "espace disque insuffisant" in text, text
        button = page.locator(
            '#machine-panel .machine-entry[data-entry-id="qwen2.5:7b"] button[data-machine-download]'
        )
        assert button.inner_text() == "Réessayer"
        assert button.is_enabled()
        assert not errors, f"erreur JavaScript dans la page : {errors}"
    finally:
        context.close()


def test_a_download_without_numbers_still_shows_it_is_running(browser, server) -> None:
    """UHB peut répondre sans `completed`/`total` : l'écran ne doit pas mentir pour autant."""
    context, page = open_app(browser, server)
    try:
        errors, calls = prepare(
            page, [{"id": "run-1", "state": "starting"}, {"id": "run-1", "state": "done"}]
        )
        progress = page.locator("#machine-panel .machine-progress")
        progress.wait_for(timeout=20000)
        assert "en cours" in progress.inner_text()
        button = page.locator(
            '#machine-panel .machine-entry[data-entry-id="qwen2.5:7b"] button[data-machine-download]'
        )
        assert button.is_disabled(), "tant que ça tourne, on ne relance pas"
        page.wait_for_function(
            "() => document.querySelector('#machine-panel .machine-progress').textContent.includes('terminé')",
            timeout=20000,
        )
        assert len(calls) >= 2, "le suivi doit interroger l'état plusieurs fois"
        assert not errors, f"erreur JavaScript dans la page : {errors}"
    finally:
        context.close()
