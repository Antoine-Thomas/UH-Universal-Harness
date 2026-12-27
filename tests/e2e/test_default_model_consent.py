"""E2E: in the cockpit, the default model download waits for an explicit click."""

from __future__ import annotations

import json
import re

import pytest

pytestmark = pytest.mark.e2e


def _json_route(page, pattern: str, payload: dict) -> None:
    page.route(
        re.compile(pattern),
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=json.dumps(payload)
        ),
    )


def test_the_local_panel_never_downloads_before_the_explicit_click(browser, server) -> None:
    context = browser.new_context()
    page = context.new_page()
    pulls: list[dict] = []
    refusals: list[dict] = []

    def setup_payload() -> dict:
        return {
            "needed": False,
            "provider": "ollama",
            "model": "",
            "ollama": {"running": True, "installed": True, "models": []},
            "default_model": {
                "name": "qwen2.5:0.5b",
                "size": "~400 Mo",
                "refused": bool(refusals),
                "pulling": False,
            },
            "cloud": [],
            "huggingface_models": [],
        }

    _json_route(page, r".*/api/setup(\?.*)?$", setup_payload())
    _json_route(page, r".*/api/setup/default-model/refused$", {"remembered": True})
    _json_route(page, r".*/api/models/pull$", {"started": True, "name": "qwen2.5:0.5b"})

    def capture_refusal(route) -> None:
        refusals.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"remembered": True}),
        )

    def capture_pull(route) -> None:
        pulls.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"started": True, "name": "qwen2.5:0.5b"}),
        )

    page.route(re.compile(r".*/api/setup/default-model/refused$"), capture_refusal)
    page.route(re.compile(r".*/api/models/pull$"), capture_pull)
    try:
        page.goto(server.url + "&panel=local", wait_until="domcontentloaded")
        page.wait_for_selector("#input", timeout=30000)
        page.wait_for_selector("#splash", state="hidden", timeout=30000)
        card = page.locator('[data-consent="default-model"]')
        card.wait_for(state="visible", timeout=20000)
        text = card.inner_text()
        assert "qwen2.5:0.5b" in text and "~400 Mo" in text
        assert "Rien n'est téléchargé avant votre clic." in text

        page.wait_for_timeout(500)
        assert pulls == [], "aucun téléchargement ne doit partir sans clic"
        assert refusals == []

        card.locator("button", has_text="Pas maintenant").click()
        page.wait_for_function(
            "(el) => (el.innerText || '').includes('Refus mémorisé')",
            arg=card.element_handle(),
            timeout=10000,
        )
        assert len(refusals) == 1
        assert pulls == [], "refuser ne télécharge rien"

        card.locator("button", has_text="Télécharger qwen2.5:0.5b").click()
        deadline = 0
        while not pulls and deadline < 5000:
            page.wait_for_timeout(100)
            deadline += 100
        assert len(pulls) == 1
        assert pulls[0]["name"] == "qwen2.5:0.5b"
        assert pulls[0].get("consent") is True
    finally:
        context.close()
