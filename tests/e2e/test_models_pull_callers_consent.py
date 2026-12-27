"""E2E: every cockpit caller of /api/models/pull sends the explicit consent."""

from __future__ import annotations

import json
import re

import pytest

pytestmark = pytest.mark.e2e


def test_the_hardware_capabilities_button_sends_consent_true(browser, server) -> None:
    context = browser.new_context()
    page = context.new_page()
    pulls: list[dict] = []

    page.route(
        re.compile(r".*/api/system/capabilities(\?.*)?$"),
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {
                    "sentence": "6 Go de RAM : un petit modèle local suffit.",
                    "recommended_model": "qwen2.5:1.5b",
                    "recommended_budget": 6000,
                    "ram_gb": 6.0,
                    "cpu_cores": 4,
                    "gpu": None,
                    "os": "Linux",
                    "arch": "x86_64",
                    "local_possible": True,
                }
            ),
        ),
    )
    page.route(
        re.compile(r".*/api/models(\?.*)?$"),
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {
                    "provider": "ollama",
                    "model": "qwen2.5:1.5b",
                    "current": None,
                    "choices": [],
                    "ollama": [],
                    "providers": [],
                    "pulling": [],
                    "pull_progress": {},
                    "pull_errors": {},
                }
            ),
        ),
    )
    page.route(
        re.compile(r".*/api/system/ollama$"),
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {
                    "boost": "unavailable",
                    "running": False,
                    "models": [],
                    "reason": "absent",
                }
            ),
        ),
    )

    def capture_pull(route) -> None:
        pulls.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"started": True, "name": "qwen2.5:1.5b"}),
        )

    page.route(re.compile(r".*/api/models/pull$"), capture_pull)
    try:
        page.goto(server.url + "&panel=models", wait_until="domcontentloaded")
        page.wait_for_selector("#input", timeout=30000)
        page.wait_for_selector("#splash", state="hidden", timeout=30000)
        button = page.locator("#hardware-card .hardware-pull")
        button.wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(400)
        assert pulls == [], "aucun téléchargement ne part sans clic"
        button.click()
        deadline = 0
        while not pulls and deadline < 5000:
            page.wait_for_timeout(100)
            deadline += 100
        assert len(pulls) == 1, f"un clic, un POST : {pulls}"
        assert pulls[0]["name"] == "qwen2.5:1.5b"
        assert pulls[0].get("consent") is True
    finally:
        context.close()
