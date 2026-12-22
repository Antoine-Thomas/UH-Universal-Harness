"""Le choix du binaire et du .gguf, prouvé à l'écran (U6b).

Ce que ces tests mesurent, et rien d'autre :

* sans choix enregistré, le panneau « Moteur local » montre **deux champs** et un
  « Parcourir… » par champ — plus de bouton grisé qui renvoie à une variable
  d'environnement ;
* « Parcourir… » remplit le champ avec ce que le dialogue a rendu ;
* « Enregistrer » envoie **un seul** POST avec `confirm: true` et les deux
  chemins, et l'écran affiche ensuite le modèle retenu ;
* avec un choix enregistré, « Démarrer le moteur local » est actif.
"""

from __future__ import annotations

import json
from typing import Any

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
        "disk": {"home_free_gb": None},
        "gpu": {
            "vendor": "nvidia",
            "name": "RTX 3070 Ti",
            "vram_total_gb": 8.0,
            "vram_free_gb": 6.05,
        },
        "unknown": ["disk_home_free_gb"],
    },
    "catalog": {"version": "1", "updated": "2026-11-27", "count": 0},
    "entry": None,
    "alternatives": [],
    "reasons": [],
}


def status(configured: bool, binary: str = "", model: str = "") -> dict:
    return {
        "llama": {
            "url": "http://127.0.0.1:8000",
            "port": 8000,
            "running": False,
            "managed": False,
            "pid": None,
            "configured": configured,
            "binary": binary,
            "model": model,
            "log": "C:/Users/x/.uh/engine.log",
        },
        "ollama": {"url": "http://127.0.0.1:11434", "running": True},
        "vram": {"measured": True, "total_gb": 8.0, "used_gb": 7.4, "free_gb": 0.4},
        "ghost": False,
        "sentence": (
            "Aucun moteur local ne répond : UH peut démarrer le modèle choisi."
            if configured
            else "Aucun moteur local ne répond, et aucun n'est choisi : choisissez le binaire "
            "llama-server et le fichier .gguf dans cette page."
        ),
    }


def open_panel(page) -> None:
    if page.eval_on_selector("#providers-panel", "el => el.classList.contains('collapsed')"):
        page.click("#providers-open")
    page.wait_for_timeout(200)
    page.click("#group-models")
    page.wait_for_timeout(150)
    page.click("#tab-machine")


def mock(page, payload: dict) -> None:
    page.route("**/api/machine/scan", lambda route: route.fulfill(status=200, json=SCAN))
    page.route("**/api/engine/status", lambda route: route.fulfill(status=200, json=payload))


def test_without_a_choice_the_panel_asks_for_both_files(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        mock(page, status(False))
        open_panel(page)
        page.wait_for_selector("#machine-panel .engine-picker", timeout=20000)

        section = page.locator("#machine-panel .engine-section")
        text = section.inner_text()
        assert "Binaire llama-server" in text
        assert "Modèle (.gguf)" in text
        assert "variables d'environnement" in text, "la phrase dit pourquoi ce formulaire existe"
        assert section.locator("input[type=text]").count() == 2
        assert section.locator("button", has_text="Parcourir…").count() == 2
        assert section.locator("button", has_text="Enregistrer").count() == 1
        assert section.locator("button", has_text="Démarrer le moteur local").is_disabled()
    finally:
        context.close()


def test_browsing_fills_the_field_and_saving_sends_one_post(browser, server) -> None:
    context, page = open_app(browser, server)
    posts: list[dict] = []
    # L'état que le serveur rend APRÈS l'enregistrement : la page relit /status,
    # donc le faux serveur doit changer d'avis, sinon on testerait un écran figé.
    state: dict[str, Any] = {"configured": False, "binary": "", "model": ""}
    try:
        page.route("**/api/machine/scan", lambda route: route.fulfill(status=200, json=SCAN))
        page.route(
            "**/api/engine/status",
            lambda route: route.fulfill(
                status=200,
                json=status(state["configured"], state["binary"], state["model"]),
            ),
        )
        page.route(
            "**/api/engine/browse",
            lambda route: route.fulfill(
                status=200,
                json={
                    "kind": json.loads(route.request.post_data or "{}").get("kind"),
                    "cancelled": False,
                    "path": "C:/models/qwen4-35b.gguf",
                },
            ),
        )

        def configure(route):
            body = json.loads(route.request.post_data or "{}")
            posts.append(body)
            state.update(
                configured=True, binary=body.get("binary", ""), model=body.get("model", "")
            )
            route.fulfill(status=200, json=status(True, state["binary"], state["model"]))

        page.route("**/api/engine/configure", configure)
        open_panel(page)
        page.wait_for_selector("#machine-panel .engine-picker", timeout=20000)

        section = page.locator("#machine-panel .engine-section")
        model_row = section.locator(".engine-field").nth(1)
        model_row.locator("button", has_text="Parcourir…").click()
        page.wait_for_function(
            "() => document.querySelectorAll('#machine-panel .engine-field input')[1].value"
            ".includes('qwen4-35b.gguf')",
            timeout=20000,
        )

        section.locator(".engine-field").nth(0).locator("input").fill("C:/llama/llama-server.exe")
        section.locator("button", has_text="Enregistrer").click()
        # Le formulaire disparaît quand l'état relu dit « choisi » : attendre un
        # `machine-entry-meta` ne prouverait rien, le formulaire en a déjà.
        page.wait_for_selector("#machine-panel .engine-picker", state="detached", timeout=20000)

        assert posts == [
            {
                "binary": "C:/llama/llama-server.exe",
                "model": "C:/models/qwen4-35b.gguf",
                "confirm": True,
            }
        ], posts

        # L'écran relu montre le modèle enregistré, et le démarrage devient possible.
        assert "qwen4-35b.gguf" in page.locator("#machine-panel").inner_text()
        assert page.locator(
            "#machine-panel button", has_text="Démarrer le moteur local"
        ).is_enabled()
    finally:
        context.close()
